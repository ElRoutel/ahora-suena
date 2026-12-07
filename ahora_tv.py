#!/usr/bin/env python3
"""TV LG (webOS) por la red: ponerla en la entrada de la sala (HDMI 1) al despertar, y apagarla.

API local de webOS («SSAP», websocket en TCP 3001 cifrado o 3000 sin cifrar; los firmwares nuevos solo aceptan
3001, con certificado propio de la TV). La primera vez hay que **vincular**: la TV muestra un aviso
«¿Permitir que este dispositivo se conecte?» y se acepta con el control. La TV devuelve una clave
(client-key) que se guarda en ~/.local/share/ahora-suena/tv-lg.json (permisos 600, fuera del repo); las veces
siguientes ya no pregunta.

Lo usa ahora_despertar.py: tras el paquete mágico espera a que la TV conteste y, si no está ya en la entrada,
la cambia (AHORA_TV_ENTRADA, HDMI_1 por defecto; vacío = no tocar). Sin vincular, no hace nada (nunca lanza el
aviso de vinculación por su cuenta).

Uso a mano:
  ahora_tv.py vincular            # una vez: acepta el aviso en la TV
  ahora_tv.py estado              # app/entrada en primer plano
  ahora_tv.py entradas            # lista de entradas (HDMI_1, HDMI_2, …) con su nombre
  ahora_tv.py hdmi [HDMI_1]       # cambia de entrada (si no está ya)
  ahora_tv.py aviso "texto"       # mensaje emergente en la TV (prueba)
  ahora_tv.py apagar

El manifiesto de vinculación es el público de LG («LG Remote App», firmado por LG) que usan las bibliotecas
abiertas (aiowebostv de Home Assistant, Apache-2.0); sin la firma, la TV niega permisos como cambiar de entrada.
"""
import argparse
import json
import os
import socket
import ssl
import sys
import threading
import time

DIR = os.path.dirname(os.path.abspath(__file__))
RUTA_CLAVE = os.path.expanduser(os.environ.get("AHORA_TV_CLAVE", "~/.local/share/ahora-suena/tv-lg.json"))
PUERTOS = (("wss", 3001), ("ws", 3000))

_FIRMA = (
    "eyJhbGdvcml0aG0iOiJSU0EtU0hBMjU2Iiwia2V5SWQiOiJ0ZXN0LXNpZ25pbm"
    "ctY2VydCIsInNpZ25hdHVyZVZlcnNpb24iOjF9.hrVRgjCwXVvE2OOSpDZ58hR"
    "+59aFNwYDyjQgKk3auukd7pcegmE2CzPCa0bJ0ZsRAcKkCTJrWo5iDzNhMBWRy"
    "aMOv5zWSrthlf7G128qvIlpMT0YNY+n/FaOHE73uLrS/g7swl3/qH/BGFG2Hu4"
    "RlL48eb3lLKqTt2xKHdCs6Cd4RMfJPYnzgvI4BNrFUKsjkcu+WD4OO2A27Pq1n"
    "50cMchmcaXadJhGrOqH5YmHdOCj5NSHzJYrsW0HPlpuAx/ECMeIZYDh6RMqaFM"
    "2DXzdKX9NmmyqzJ3o/0lkk/N97gfVRLW5hA29yeAwaCViZNCP8iC9aO0q9fQoj"
    "oa7NQnAtw=="
)
MANIFIESTO = {
    "appVersion": "1.1",
    "manifestVersion": 1,
    "permissions": [
        "LAUNCH", "LAUNCH_WEBAPP", "APP_TO_APP", "CLOSE", "TEST_OPEN", "TEST_PROTECTED", "CONTROL_AUDIO",
        "CONTROL_DISPLAY", "CONTROL_INPUT_JOYSTICK", "CONTROL_INPUT_MEDIA_RECORDING",
        "CONTROL_INPUT_MEDIA_PLAYBACK", "CONTROL_INPUT_TV", "CONTROL_POWER", "CONTROL_TV_SCREEN",
        "READ_APP_STATUS", "READ_CURRENT_CHANNEL", "READ_INPUT_DEVICE_LIST", "READ_NETWORK_STATE",
        "READ_RUNNING_APPS", "READ_TV_CHANNEL_LIST", "WRITE_NOTIFICATION_TOAST", "READ_POWER_STATE",
        "READ_COUNTRY_INFO", "CONTROL_INPUT_TEXT", "CONTROL_MOUSE_AND_KEYBOARD", "READ_INSTALLED_APPS",
        "READ_SETTINGS",
    ],
    "signatures": [{"signature": _FIRMA, "signatureVersion": 1}],
    "signed": {
        "appId": "com.lge.test",
        "created": "20140509",
        "localizedAppNames": {"": "LG Remote App", "ko-KR": "리모컨 앱", "zxx-XX": "ЛГ Rэмotэ AПП"},
        "localizedVendorNames": {"": "LG Electronics"},
        "permissions": [
            "TEST_SECURE", "CONTROL_INPUT_TEXT", "CONTROL_MOUSE_AND_KEYBOARD", "READ_INSTALLED_APPS",
            "READ_LGE_SDX", "READ_NOTIFICATIONS", "SEARCH", "WRITE_SETTINGS", "WRITE_NOTIFICATION_ALERT",
            "CONTROL_POWER", "READ_CURRENT_CHANNEL", "READ_RUNNING_APPS", "READ_UPDATE_INFO",
            "UPDATE_FROM_REMOTE_APP", "READ_LGE_TV_INPUT_EVENTS", "READ_TV_CURRENT_TIME",
        ],
        "serial": "2f930e2d2cfe083771f68e4fe7bb07",
        "vendorId": "com.lge",
    },
}


def log(*a):
    print("[ahora-tv]", *a, file=sys.stderr, flush=True)


def cfg(k, d=""):
    return os.environ.get(k, d)


class SinVincular(Exception):
    pass


class ErrorTV(Exception):
    pass


# ---------------- clave ----------------
def leer_clave(host=None, ruta=None):
    try:
        with open(ruta or RUTA_CLAVE) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d.get("client-key") if isinstance(d, dict) else None


def guardar_clave(clave, ruta=None):
    ruta = ruta or RUTA_CLAVE
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    fd = os.open(ruta + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"client-key": clave, "guardada": time.strftime("%Y-%m-%d %H:%M")}, f)
    os.replace(ruta + ".tmp", ruta)


def vinculada():
    return bool(leer_clave())


# ---------------- conexión ----------------
def _ssl_tv():
    """La TV usa un certificado propio (y en modelos de 2019, cifrados viejos)."""
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    try:
        c.set_ciphers("DEFAULT:@SECLEVEL=0")
    except ssl.SSLError:
        pass
    return c


class WebOS:
    def __init__(self, host, clave=None, puertos=None, timeout=5.0):
        self.host, self.clave, self.puertos, self.timeout = host, clave, puertos or PUERTOS, timeout
        self.ws, self._cm, self.n = None, None, 0

    def __enter__(self):
        self.conectar()
        return self

    def __exit__(self, *a):
        self.cerrar()

    def conectar(self):
        from websockets.sync.client import connect  # solo aquí: ahora_despertar no depende de websockets
        ultimo = None
        for esquema, puerto in self.puertos:
            try:
                self._cm = connect(f"{esquema}://{self.host}:{puerto}", open_timeout=self.timeout,
                                   ssl=_ssl_tv() if esquema == "wss" else None, max_size=2 ** 22,
                                   compression=None)
                self.ws = self._cm.__enter__()
                return
            except Exception as e:  # noqa: BLE001 — se prueba el siguiente puerto
                ultimo = e
        raise ErrorTV(f"no conecta ({type(ultimo).__name__}: {ultimo})")

    def cerrar(self):
        if self.ws:
            try:
                self._cm.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
            self.ws = self._cm = None

    def _recv(self, limite):
        resto = limite - time.monotonic()
        if resto <= 0:
            raise ErrorTV("la TV no contestó a tiempo")
        try:
            return json.loads(self.ws.recv(timeout=resto))
        except TimeoutError:
            raise ErrorTV("la TV no contestó a tiempo") from None

    def registrar(self, permitir_aviso=False, espera_aviso=60.0):
        """Con clave: entra sin preguntar. Sin clave (o clave rechazada) y permitir_aviso: la TV muestra el aviso
        y se espera a que lo acepten. Devuelve la clave (nueva o la misma)."""
        if not self.clave and not permitir_aviso:
            raise SinVincular("TV sin vincular (ahora_tv.py vincular)")
        carga = {"forcePairing": False, "pairingType": "PROMPT", "manifest": MANIFIESTO}
        if self.clave:
            carga["client-key"] = self.clave
        self.ws.send(json.dumps({"type": "register", "id": "registro", "payload": carga}))
        limite = time.monotonic() + self.timeout
        while True:
            m = self._recv(limite)
            if m.get("id") != "registro":
                continue
            t = m.get("type")
            if t == "registered":
                self.clave = (m.get("payload") or {}).get("client-key") or self.clave
                return self.clave
            if t == "response" and (m.get("payload") or {}).get("pairingType") == "PROMPT":
                if not permitir_aviso:
                    raise SinVincular("la TV rechazó la clave guardada (¿se restableció?); vuelve a vincular")
                log("acepta el aviso en la TV con el control…")
                limite = time.monotonic() + espera_aviso
                continue
            if t == "error":
                raise ErrorTV(f"registro rechazado: {m.get('error')}")

    def pedir(self, uri, carga=None):
        self.n += 1
        mid = f"p{self.n}"
        msg = {"type": "request", "id": mid, "uri": uri}
        if carga is not None:
            msg["payload"] = carga
        self.ws.send(json.dumps(msg))
        limite = time.monotonic() + self.timeout
        while True:
            m = self._recv(limite)
            if m.get("id") != mid:
                continue
            p = m.get("payload") or {}
            if m.get("type") == "error" or p.get("returnValue") is False:
                raise ErrorTV(f"{uri}: {m.get('error') or p.get('errorText') or p}")
            return p

    # --- órdenes ---
    def app_actual(self):
        return self.pedir("ssap://com.webos.applicationManager/getForegroundAppInfo").get("appId", "")

    def entradas(self):
        return self.pedir("ssap://tv/getExternalInputList").get("devices", [])

    def cambiar_entrada(self, entrada):
        return self.pedir("ssap://tv/switchInput", {"inputId": entrada})

    def aviso(self, texto):
        return self.pedir("ssap://system.notifications/createToast", {"message": texto})

    def apagar(self):
        return self.pedir("ssap://system/turnOff")


def app_de_entrada(entrada):
    """HDMI_1 → com.webos.app.hdmi1 (la app que la TV muestra en primer plano para esa entrada)."""
    return "com.webos.app." + entrada.lower().replace("_", "")


def entrada_cfg():
    e = cfg("AHORA_TV_ENTRADA", "HDMI_1").strip().upper()
    return "" if e in ("", "0", "NO") else e


# ---------------- para ahora_despertar ----------------
def puerto_abierto(host, puerto, timeout=1.0):
    try:
        with socket.create_connection((host, int(puerto)), timeout=timeout):
            return True
    except OSError:
        return False


def poner_entrada(host=None, entrada=None, clave=None, puertos=PUERTOS):
    """Una vez: conecta, y cambia a `entrada` si no está ya. Devuelve 'ya' / 'cambiada'. Lanza si falla."""
    host = host or cfg("AHORA_TV_HOST")
    entrada = entrada or entrada_cfg()
    with WebOS(host, clave or leer_clave(), puertos) as tv:
        tv.registrar()
        if tv.app_actual() == app_de_entrada(entrada):
            return "ya"
        tv.cambiar_entrada(entrada)
        return "cambiada"


def asegurar_entrada(origen="", espera=None, paso=2.0, host=None, puertos=PUERTOS):
    """Espera a que la API de la TV conteste (recién despertada tarda) y la pone en AHORA_TV_ENTRADA.
    Reintenta hasta `espera` s (AHORA_TV_ESPERA, 60): webOS abre el puerto antes de aceptar órdenes.
    Nunca lanza. Devuelve 'ya' / 'cambiada' / None."""
    host = host or cfg("AHORA_TV_HOST")
    entrada = entrada_cfg()
    if not host or not entrada:
        return None
    clave = leer_clave()
    if not clave:
        log("TV sin vincular: no se cambia de entrada (ahora_tv.py vincular, una vez)")
        return None
    espera = float(espera if espera is not None else cfg("AHORA_TV_ESPERA", "60"))
    t0, ultimo = time.monotonic(), None
    while True:
        if any(puerto_abierto(host, p) for _, p in puertos):
            try:
                r = poner_entrada(host, entrada, clave, puertos)
                log(f"TV: {'ya estaba en' if r == 'ya' else 'cambiada a'} {entrada}"
                    f" ({time.monotonic() - t0:.0f} s; origen {origen or '?'})")
                return r
            except SinVincular as e:
                log("TV:", e)
                return None
            except Exception as e:  # noqa: BLE001
                ultimo = e
        if time.monotonic() - t0 >= espera:
            log(f"TV: no se pudo poner en {entrada} tras {espera:.0f} s"
                + (f" ({ultimo})" if ultimo else " (no contesta)"))
            return None
        time.sleep(paso)


def asegurar_entrada_en_hilo(origen=""):
    """Para quien no debe bloquearse. Devuelve el hilo (no daemon: un proceso corto lo espera al salir)."""
    h = threading.Thread(target=asegurar_entrada, args=(origen,), name="tv-entrada")
    h.start()
    return h


def apagar_tv():
    """Para el apagado automático de la sala. Nunca lanza. True si la TV aceptó."""
    host, clave = cfg("AHORA_TV_HOST"), leer_clave()
    if not host or not clave or not any(puerto_abierto(host, p) for _, p in PUERTOS):
        return False
    try:
        with WebOS(host, clave) as tv:
            tv.registrar()
            tv.apagar()
        return True
    except Exception as e:  # noqa: BLE001
        log("TV: no se pudo apagar:", e)
        return False


# ---------------- a mano ----------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="TV LG (webOS) por la red.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("vincular", help="una vez: la TV muestra un aviso, acéptalo con el control")
    sub.add_parser("estado", help="app o entrada en primer plano")
    sub.add_parser("entradas", help="entradas HDMI con su nombre")
    h = sub.add_parser("hdmi", help="cambia a la entrada (por defecto AHORA_TV_ENTRADA o HDMI_1)")
    h.add_argument("entrada", nargs="?")
    a = sub.add_parser("aviso", help="mensaje emergente en la TV")
    a.add_argument("texto")
    sub.add_parser("apagar")
    args = ap.parse_args(argv)

    sys.path.insert(0, DIR)
    import ahora_despertar  # mismo ahora.env que el resto
    ahora_despertar.cargar_env()
    host = cfg("AHORA_TV_HOST")
    if not host:
        print("falta AHORA_TV_HOST en ahora.env", file=sys.stderr)
        return 2
    if not any(puerto_abierto(host, p) for _, p in PUERTOS):
        print("la TV no contesta (¿apagada? enciéndela o usa ahora_despertar.py --forzar)", file=sys.stderr)
        return 1
    try:
        with WebOS(host, leer_clave(), timeout=8) as tv:
            if args.cmd == "vincular":
                antes = tv.clave
                clave = tv.registrar(permitir_aviso=True)
                if clave and clave != antes:
                    guardar_clave(clave)
                print("vinculada" + (" (ya lo estaba)" if clave == antes else f"; clave en {RUTA_CLAVE}"))
                return 0
            tv.registrar()
            if args.cmd == "estado":
                print(tv.app_actual())
            elif args.cmd == "entradas":
                for d in tv.entradas():
                    print(f"{d.get('id', '?'):8} {d.get('label', '')}  {'(conectada)' if d.get('connected') else ''}")
            elif args.cmd == "hdmi":
                e = (args.entrada or entrada_cfg() or "HDMI_1").upper()
                if tv.app_actual() == app_de_entrada(e):
                    print(f"ya está en {e}")
                else:
                    tv.cambiar_entrada(e)
                    print(f"cambiada a {e}")
            elif args.cmd == "aviso":
                tv.aviso(args.texto)
                print("enviado")
            elif args.cmd == "apagar":
                tv.apagar()
                print("apagada")
    except SinVincular as e:
        print(e, file=sys.stderr)
        return 1
    except ErrorTV as e:
        print("error:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
