#!/usr/bin/env python3
"""Despertar la sala: enciende la TV LG, el receptor Yamaha y la PC de la sala cuando se elige la bocina.

Lo llaman:
  - ahora_av_bridge.py, cuando el iPhone abre la conexión RTSP con «Sala (Yamaha)» (en un hilo aparte: nunca
    detiene el relé), y además si el Yamaha no acepta la conexión TCP (apagado): lo enciende por YNC y el puente
    reintenta unos segundos;
  - shairport-sync («Routel Desktop» / AirPlay 1), con `-B` (= run_this_before_play_begins) en los servicios.

Primero comprueba qué ya está encendido y solo despierta lo apagado:
  - TV LG (webOS): puerto TCP 3000 (API de la TV; cerrado en reposo). Se despierta con paquete mágico (WoL) a su
    MAC; en la TV: «Encender por red / LAN».
  - PC de la sala: puerto TCP 22 (SSH). Paquete mágico a la MAC del cable (requiere WoL en la BIOS y en la tarjeta).
  - Yamaha: API YNC (Basic_Status). `Power` = Standby → PUT Power On. Solo responde apagado con «Network Standby».
    Su IP se busca por mDNS (anuncio AirPlay del AV; puede perder el DHCP y cambiar) con la de ahora.env de respaldo.
La entrada de la TV se pone en AHORA_TV_ENTRADA (HDMI_1) con ahora_tv.py si está vinculada; la del AV no se
toca (ver README, «Encendido automático»).

Antirrebote: no repite el encendido más de una vez cada AHORA_DESPERTAR_PAUSA segundos (120), compartido entre
procesos con un archivo con candado. Solo biblioteca estándar (la entrada de la TV, en ahora_tv.py, usa websockets).

Uso a mano:
  ahora_despertar.py --solo-comprobar     # dice qué está encendido, no manda nada
  ahora_despertar.py                       # despierta lo apagado (respeta el antirrebote)
  ahora_despertar.py --forzar              # ignora el antirrebote
"""
import argparse
import fcntl
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

DIR = os.path.dirname(os.path.abspath(__file__))


def cargar_env(path=os.path.join(DIR, "ahora.env")):
    """A mano (fuera de systemd) las variables no vienen puestas: se leen de ahora.env sin pisar las que ya hay."""
    try:
        for ln in open(path, encoding="utf-8"):
            m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$", ln)
            if m and not ln.lstrip().startswith("#"):
                v = m.group(2).strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                os.environ.setdefault(m.group(1), v)
    except OSError:
        pass


def cfg(k, d=""):
    return os.environ.get(k, d).strip()


def macs(v):
    """«aa:bb:...,11:22:...» → lista de MACs normalizadas (se ignoran las mal escritas)."""
    out = []
    for m in re.split(r"[,\s]+", v or ""):
        h = re.sub(r"[^0-9a-fA-F]", "", m)
        if len(h) == 12:
            out.append(h.lower())
    return out


def log(*a):
    print(time.strftime("%H:%M:%S"), "despertar:", *a, flush=True)


# ---------------- Wake-on-LAN ----------------
def paquete_magico(mac):
    """6 × FF + 16 × la MAC (102 bytes)."""
    h = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(h) != 12:
        raise ValueError(f"MAC inválida: {mac!r}")
    return b"\xff" * 6 + bytes.fromhex(h) * 16


def enviar_wol(mac, broadcast=None, puerto=None, veces=3, pausa=0.15):
    """Manda el paquete mágico por broadcast de la LAN (UDP, puerto 9) varias veces: es UDP y se puede perder.
    A un equipo ya encendido no le hace nada."""
    broadcast = broadcast or cfg("AHORA_WOL_BROADCAST", "255.255.255.255")
    puerto = int(puerto or cfg("AHORA_WOL_PORT", "9"))
    pkt = paquete_magico(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for i in range(veces):
            s.sendto(pkt, (broadcast, puerto))
            if i < veces - 1:
                time.sleep(pausa)


# ---------------- comprobaciones ----------------
def puerto_abierto(host, puerto, timeout=1.0):
    if not host:
        return None
    try:
        with socket.create_connection((host, int(puerto)), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------- dónde está el Yamaha (mDNS, con la IP de ahora.env de respaldo) ----------------
# El AV puede perder el DHCP y quedarse en 169.254.x (link-local): no se depende de una IP fija. Se busca su anuncio
# AirPlay (_raop._tcp, puerto 1024, TXT am=<modelo>); el puente se anuncia con el mismo TXT pero en otro puerto.
_AV = {"host": None, "t": 0.0, "puerto": None}
_AV_LOCK = threading.Lock()


def raop_mdns(timeout=8):
    """Anuncios _raop._tcp IPv4 resueltos: [{'nombre', 'ip', 'puerto', 'txt': {...}}]."""
    try:
        out = subprocess.run(["avahi-browse", "-rtp", "_raop._tcp"], capture_output=True, text=True,
                             timeout=timeout).stdout
    except Exception:
        return []
    res = []
    for ln in out.splitlines():
        f = ln.split(";")
        if ln.startswith("=") and len(f) > 9 and f[2] == "IPv4":
            txt = re.findall(r'"([^"]*)"', f[9])
            res.append({"nombre": f[3], "ip": f[7], "puerto": int(f[8] or 0), "txt_lista": txt,
                        "txt": dict(t.split("=", 1) for t in txt if "=" in t)})
    return res


def av_mdns_anuncio(anuncios=None):
    """Anuncio AirPlay del Yamaha según mDNS (None si no aparece). Prefiere una IP normal a una link-local
    (169.254). El puerto no es fijo: el Yamaha lo cambia al reiniciarse (1024, 1026…); se descarta el anuncio del
    propio puente, que copia el TXT del Yamaha pero escucha en AHORA_BRIDGE_PORT."""
    modelo = cfg("AHORA_AV_MODEL", "RX-V477")
    puente = int(cfg("AHORA_BRIDGE_PORT", "5200"))
    cand = [a for a in (raop_mdns() if anuncios is None else anuncios)
            if a["txt"].get("am") == modelo and a["puerto"] != puente]
    cand.sort(key=lambda a: a["ip"].startswith("169.254."))
    return cand[0] if cand else None


def av_mdns(anuncios=None):
    """IP del Yamaha según mDNS (None si no aparece); de paso guarda su puerto AirPlay actual."""
    a = av_mdns_anuncio(anuncios)
    if a and a["puerto"] != _AV["puerto"]:
        if _AV["puerto"]:
            log(f"AV: AirPlay cambió de puerto {_AV['puerto']} → {a['puerto']}")
        _AV["puerto"] = a["puerto"]
    return a["ip"] if a else None


def av_puerto():
    """Puerto RTSP del Yamaha: el último visto por mDNS; si no, AHORA_AV_RTSP_PORT (1024)."""
    return _AV["puerto"] or int(cfg("AHORA_AV_RTSP_PORT", "1024"))


def av_host_respaldo():
    return cfg("AHORA_AV_HOST") or (urllib.parse.urlsplit(cfg("AHORA_AV_URL")).hostname or "")


def av_host(refrescar=False, ttl=600, anuncios=None):
    """IP del Yamaha: mDNS (en caché `ttl` s; `refrescar` la vuelve a buscar), si no, la de ahora.env.
    `anuncios`: resultado de raop_mdns() ya obtenido (para no volver a preguntar)."""
    with _AV_LOCK:
        if refrescar or anuncios is not None or not _AV["host"] or time.time() - _AV["t"] > ttl:
            ip = av_mdns(anuncios)
            antes = _AV["host"]
            _AV["host"], _AV["t"] = ip or av_host_respaldo(), time.time()
            if _AV["host"] != antes:
                log(f"AV en {_AV['host']} ({'mDNS' if ip else 'ahora.env: no apareció por mDNS'})")
        return _AV["host"]


def av_url(host=None):
    """AHORA_AV_URL con la IP actual del Yamaha."""
    url = cfg("AHORA_AV_URL")
    if not url:
        return ""
    host = host or av_host()
    p = urllib.parse.urlsplit(url)
    if not host or not p.hostname:
        return url
    netloc = host + (f":{p.port}" if p.port else "")
    return urllib.parse.urlunsplit(p._replace(netloc=netloc))


def _ync_post(url, xml, timeout):
    req = urllib.request.Request(url, data=xml.encode(), headers={"Content-Type": "text/xml"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")


def ync(xml, timeout=2.0):
    """Petición a la API YNC. Si falla, vuelve a buscar la IP del AV por mDNS y reintenta una vez si cambió."""
    if not cfg("AHORA_AV_URL"):
        return None
    host = av_host()
    try:
        return _ync_post(av_url(host), xml, timeout)
    except Exception:
        nuevo = av_host(refrescar=True)
        if not nuevo or nuevo == host:
            raise
        return _ync_post(av_url(nuevo), xml, timeout)


def av_estado():
    """'On', 'Standby' o None (sin AHORA_AV_URL o no responde: apagado del todo o sin Network Standby)."""
    try:
        x = ync('<YAMAHA_AV cmd="GET"><Main_Zone><Basic_Status>GetParam</Basic_Status></Main_Zone></YAMAHA_AV>')
    except Exception:
        return None
    m = re.search(r"<Power_Control><Power>([^<]+)</Power>", x or "")
    return m.group(1) if m else None


def av_encender(motivo=""):
    """Enciende el Yamaha por YNC solo si dice Standby. Devuelve el estado que encontró ('On', 'Standby', None)."""
    est = av_estado()
    if est == "Standby":
        try:
            ync('<YAMAHA_AV cmd="PUT"><Main_Zone><Power_Control><Power>On</Power></Power_Control></Main_Zone></YAMAHA_AV>')
            log(f"AV en Standby → Power On{' (' + motivo + ')' if motivo else ''}")
        except Exception as e:
            log("AV: no se pudo mandar Power On:", e)
    elif est is None and cfg("AHORA_AV_URL"):
        log("AV: no responde la API YNC (¿apagado del todo o sin «Network Standby»?)")
    return est


def tv_encendida():
    return puerto_abierto(cfg("AHORA_TV_HOST"), cfg("AHORA_TV_PORT", "3000"))


def sala_encendida():
    return puerto_abierto(cfg("AHORA_SALA_IP"), cfg("AHORA_SALA_PORT", "22"))


def comprobar():
    """Qué está encendido: True / False / None (sin configurar o no se puede saber)."""
    av = av_estado() if cfg("AHORA_AV_URL") else None
    return {"tv": tv_encendida(), "sala": sala_encendida(),
            "av": None if av is None else av == "On", "av_power": av}


# ---------------- antirrebote (entre procesos) ----------------
def _ruta_marca():
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache/ahora-suena")
    return os.path.join(base, "ahora-despertar.json")


def tomar_turno(pausa=None, ruta=None, ahora=None):
    """True si toca despertar (y deja la marca); False si ya se hizo hace menos de `pausa` segundos."""
    pausa = float(pausa if pausa is not None else cfg("AHORA_DESPERTAR_PAUSA", "120"))
    ruta = ruta or _ruta_marca()
    ahora = time.time() if ahora is None else ahora
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            ultimo = float(json.loads(f.read() or "{}").get("t", 0))
        except (ValueError, AttributeError):
            ultimo = 0.0
        if 0 <= ahora - ultimo < pausa:
            return False
        f.seek(0)
        f.truncate()
        f.write(json.dumps({"t": ahora, "pid": os.getpid()}))
        return True


# ---------------- el flujo ----------------
def despertar(origen="manual", solo_comprobar=False, forzar=False, verificar=None):
    """Comprueba y despierta lo apagado. Nunca lanza excepciones (lo llaman el puente y shairport)."""
    try:
        return _despertar(origen, solo_comprobar, forzar, verificar)
    except Exception as e:
        log("error:", repr(e))
        return None


def _despertar(origen, solo_comprobar, forzar, verificar):
    if cfg("AHORA_DESPERTAR", "1") == "0" and not solo_comprobar:
        log(f"desactivado (AHORA_DESPERTAR=0); origen {origen}")
        return {}
    if not solo_comprobar and not forzar and not tomar_turno():
        log(f"ya se despertó hace poco; no se repite (origen {origen})")
        return {}
    est = comprobar()
    txt = {True: "encendida", False: "apagada", None: "sin configurar / no se sabe"}
    log(f"origen {origen}: TV {txt[est['tv']]}, PC de la sala {txt[est['sala']]}, "
        f"AV {est['av_power'] or ('no responde' if cfg('AHORA_AV_URL') else 'sin configurar')}")
    if solo_comprobar:
        return est
    hecho = []
    for clave, nombre, var in (("tv", "TV", "AHORA_TV_MAC"), ("sala", "PC de la sala", "AHORA_SALA_MAC")):
        lista = macs(cfg(var))
        if est[clave] is True:
            continue
        if not lista:
            log(f"{nombre}: sin {var} en ahora.env; no se puede despertar")
            continue
        for m in lista:
            try:
                enviar_wol(m)
            except OSError as e:
                log(f"{nombre}: falló el paquete mágico:", e)
                break
        else:
            hecho.append(clave)
            log(f"{nombre}: paquete mágico enviado ({len(lista)} MAC × 3)")
    if est["av_power"] == "Standby":
        av_encender(origen)
        hecho.append("av")
    elif est["av_power"] is None and cfg("AHORA_AV_URL"):
        log("AV: no responde la API YNC (¿apagado del todo o sin «Network Standby»?); no se puede encender")
    tv = tv_entrada_en_hilo(origen)
    if not hecho:
        log("todo estaba encendido: nada que hacer")
    else:
        espera = float(verificar if verificar is not None else cfg("AHORA_DESPERTAR_VERIFICAR", "90"))
        if espera > 0:
            _verificar(hecho, espera)
    if tv:
        tv.join()
    return est


def tv_entrada_en_hilo(origen):
    """Pone la TV en la entrada de la sala (AHORA_TV_ENTRADA) en cuanto su API conteste: ahora_tv.py, que
    necesita la TV vinculada una vez. Hilo aparte (la TV tarda unos segundos en aceptar órdenes)."""
    if not cfg("AHORA_TV_HOST") or cfg("AHORA_TV_ENTRADA", "HDMI_1").strip() in ("", "0"):
        return None
    try:
        import ahora_tv
        return ahora_tv.asegurar_entrada_en_hilo(origen)
    except Exception as e:  # sin websockets, etc.: el resto del despertar sigue
        log("TV: no se puede cambiar de entrada:", repr(e))
        return None


def reconectar_tunel():
    """La sala acaba de contestar: reconectar ya el túnel SSH (si no, espera su reintento de hasta 10 s y el
    kiosco no ve la página)."""
    unidad = cfg("AHORA_TUNEL_UNIT", "ahora-sala-tunnel.service")
    if not unidad:
        return
    try:
        r = subprocess.run(["systemctl", "--user", "restart", unidad], capture_output=True, text=True, timeout=10)
        log("túnel a la sala reconectado" if r.returncode == 0 else f"túnel: {r.stderr.strip()[:120]}")
    except Exception as e:
        log("túnel:", e)


def _verificar(hecho, espera):
    """Para la bitácora: cuánto tardó cada equipo en contestar (o si no despertó). Cuando contesta la sala,
    reconecta el túnel para que la página aparezca cuanto antes."""
    t0, falta = time.time(), set(hecho)
    prueba = {"tv": tv_encendida, "sala": sala_encendida, "av": lambda: av_estado() == "On"}
    nombre = {"tv": "TV", "sala": "PC de la sala", "av": "AV"}
    while falta and time.time() - t0 < espera:
        time.sleep(1)
        for k in sorted(falta):
            if prueba[k]():
                falta.discard(k)
                log(f"{nombre[k]} encendida a los {time.time() - t0:.0f} s")
                if k == "sala":
                    reconectar_tunel()
    for k in sorted(falta):
        log(f"{nombre[k]}: sigue sin contestar tras {espera:.0f} s"
            + (" (¿WoL activado en la BIOS y en la tarjeta?)" if k == "sala" else ""))


def despertar_en_segundo_plano(origen):
    """Para el puente: un hilo aparte, nunca bloquea ni lanza."""
    try:
        threading.Thread(target=despertar, args=(origen,), name="despertar", daemon=True).start()
    except Exception as e:
        log("no se pudo lanzar el hilo:", e)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Despierta la TV, el Yamaha y la PC de la sala (solo lo apagado).")
    ap.add_argument("--solo-comprobar", "-n", action="store_true", help="solo dice qué está encendido; no manda nada")
    ap.add_argument("--forzar", action="store_true", help="ignora el antirrebote")
    ap.add_argument("--origen", default="manual", help="quién lo llama (para la bitácora)")
    ap.add_argument("--verificar", type=float, default=None, help="segundos para esperar a que contesten (0 = no)")
    ap.add_argument("--json", action="store_true", help="imprime el estado en JSON")
    a = ap.parse_args(argv)
    if a.origen.startswith("airplay"):
        # lanzado por shairport-sync: su stdout es la tubería de audio hacia la sala. Nada de escribir ahí:
        # stdout → stderr (que va al journal del servicio).
        os.dup2(2, 1)
    cargar_env()
    est = despertar(a.origen, a.solo_comprobar, a.forzar, a.verificar)
    if a.json:
        print(json.dumps(est))
    return 0


if __name__ == "__main__":
    sys.exit(main())
