#!/usr/bin/env python3
"""Receptor Yamaha (RX-V477) por la red: encender, apagar, volumen, mute, entrada y escenas.

API local YNC («Yamaha Network Control»): HTTP POST a http://<IP>/YamahaRemoteControl/ctrl con un XML
<YAMAHA_AV cmd="GET|PUT">…</YAMAHA_AV>. No pide vinculación ni contraseña. Apagado (Standby) solo contesta si en el
AV está Setup → Network → «Network Standby» en On. La lista completa de funciones la publica el propio AV en
http://<IP>/YamahaRemoteControl/desc.xml (`ahora_av.py desc` la baja y la resume). Ver docs/yamaha-av.md.

La IP no se fija: igual que ahora_despertar.py y el puente, se busca por mDNS (anuncio AirPlay del modelo
AHORA_AV_MODEL) con AHORA_AV_HOST / AHORA_AV_URL de ahora.env de respaldo; --host la impone a mano.

Uso a mano:
  ahora_av.py estado               # encendido, entrada, volumen, mute, programa de sonido
  ahora_av.py encender             # Standby → On (si ya está encendido no hace nada)
  ahora_av.py apagar               # → Standby
  ahora_av.py volumen              # volumen actual en dB
  ahora_av.py volumen -35          # pone −35.0 dB (pasos de 0.5; tope AHORA_AV_VOL_MAX, −10 por defecto)
  ahora_av.py volumen subir [2]    # +2 dB (1 por defecto); «bajar» igual
  ahora_av.py mute [on|off]        # sin argumento alterna
  ahora_av.py entradas             # entradas que ofrece el AV (HDMI1, AirPlay, TUNER…) con su nombre
  ahora_av.py entrada [HDMI1]      # sin argumento dice la actual
  ahora_av.py escenas              # escenas (botones SCENE del control)
  ahora_av.py escena 1             # carga la escena 1 (o por nombre: «escena TV»)
  ahora_av.py info                 # modelo, versión y red del AV
  ahora_av.py standby-red [on|off] # «Network Standby»: con On el AV contesta YNC apagado y se prende solo
                                   # al recibir AirPlay (de la PC 1, del puente o del iPhone); con Off, no
  ahora_av.py ip                   # dónde está (mDNS o ahora.env)
  ahora_av.py salida [on|off]      # switch del audio de la PC 1 al AV por AirPlay (sin argumento alterna):
                                   #   on  = carga el AirPlay de PipeWire, enciende el AV y lo pone de salida
                                   #   off = vuelve a la salida de la PC, descarga el AirPlay de PipeWire, AV a Standby
  ahora_av.py salida estado [--json]   # qué salida usa la PC 1 y si el AV está encendido
  ahora_av.py desc [archivo]       # baja desc.xml del AV, lo guarda y lista sus rutas YNC
  ahora_av.py ync GET Main_Zone/Basic_Status          # petición cruda (para explorar)
  ahora_av.py ync PUT Main_Zone/Power_Control/Power On

Solo biblioteca estándar. Para otros scripts: estado(), apagar_av() (nunca lanzan).
"""
import argparse
import subprocess
import time
import contextlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import ahora_despertar as desp  # noqa: E402  mismo ahora.env y misma búsqueda de la IP por mDNS

RUTA_CTRL = "/YamahaRemoteControl/ctrl"
RUTA_DESC = "/YamahaRemoteControl/desc.xml"
VOL_MIN, VOL_MAX = -80.0, 16.5          # RX-V477 (HALLAZGOS: de −80 a +16.5 dB)


def log(*a):
    print("[ahora-av]", *a, file=sys.stderr, flush=True)


def cfg(k, d=""):
    return os.environ.get(k, d).strip()


class ErrorAV(Exception):
    pass


# ---------------- dónde está ----------------
_HOST_FORZADO = {"host": None}


def host_av(refrescar=False):
    """IP del AV: --host si se dio; si no, mDNS con la de ahora.env de respaldo (como el puente).
    ahora_despertar escribe su bitácora en stdout: aquí se manda a stderr para no ensuciar la salida."""
    if _HOST_FORZADO["host"]:
        return _HOST_FORZADO["host"]
    with contextlib.redirect_stdout(sys.stderr):
        return desp.av_host(refrescar=refrescar)


def url_ctrl(host):
    """AHORA_AV_URL con la IP actual; sin AHORA_AV_URL, la ruta estándar de YNC en el puerto 80."""
    if cfg("AHORA_AV_URL"):
        return desp.av_url(host)
    return f"http://{host}{RUTA_CTRL}"


def url_desc(host):
    p = urllib.parse.urlsplit(url_ctrl(host))
    return urllib.parse.urlunsplit(p._replace(path=RUTA_DESC, query="", fragment=""))


# ---------------- XML ----------------
def armar(cmd, ruta, valor=None, crudo=False):
    """('GET', 'Main_Zone/Basic_Status') → <YAMAHA_AV cmd="GET"><Main_Zone><Basic_Status>GetParam</…>.
    PUT con `valor` (texto, se escapa) o `crudo=True` (fragmento XML tal cual, p. ej. el <Lvl> del volumen)."""
    cmd = cmd.upper()
    if cmd not in ("GET", "PUT"):
        raise ValueError("cmd debe ser GET o PUT")
    partes = [p for p in re.split(r"[/,]", ruta) if p]
    if not partes or not all(re.fullmatch(r"[A-Za-z0-9_]+", p) for p in partes):
        raise ValueError(f"ruta YNC inválida: {ruta!r} (p. ej. Main_Zone/Basic_Status)")
    if cmd == "GET":
        dentro = "GetParam"
    elif valor is None:
        raise ValueError("PUT necesita un valor")
    else:
        dentro = valor if crudo else escape(str(valor))
    abre = "".join(f"<{p}>" for p in partes)
    cierra = "".join(f"</{p}>" for p in reversed(partes))
    return f'<YAMAHA_AV cmd="{cmd}">{abre}{dentro}{cierra}</YAMAHA_AV>'


def leer(texto):
    """Respuesta → Element de <YAMAHA_AV>. Lanza ErrorAV si no es XML o si RC ≠ 0."""
    try:
        raiz = ET.fromstring(texto)
    except ET.ParseError as e:
        raise ErrorAV(f"respuesta no es XML ({e}): {texto[:120]!r}") from None
    rc = raiz.get("RC", "0")
    if rc != "0":
        raise ErrorAV(f"el AV rechazó la orden (RC={rc}; 2–4 suelen ser «no existe aquí» o «valor no válido»)")
    return raiz


def nivel_xml(db):
    """−35.0 → <Lvl><Val>-350</Val><Exp>1</Exp><Unit>dB</Unit></Lvl> (décimas de dB, múltiplos de 5)."""
    return f"<Lvl><Val>{int(round(db * 10))}</Val><Exp>1</Exp><Unit>dB</Unit></Lvl>"


def redondear_db(db):
    """Al paso del AV (0.5 dB) y dentro de su rango."""
    return min(VOL_MAX, max(VOL_MIN, round(float(db) * 2) / 2))


def lvl_a_db(el):
    """<Lvl><Val>-370</Val><Exp>1</Exp> → −37.0 (None si no viene)."""
    if el is None:
        return None
    try:
        return int(el.findtext("Val")) / 10 ** int(el.findtext("Exp") or 0)
    except (TypeError, ValueError):
        return None


# ---------------- petición ----------------
def _post(url, cuerpo, timeout):
    req = urllib.request.Request(url, data=cuerpo.encode(), headers={"Content-Type": "text/xml"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")


def ync(cmd, ruta, valor=None, crudo=False, timeout=3.0):
    """GET/PUT a la API YNC. Si no contesta, vuelve a buscar la IP por mDNS y reintenta una vez si cambió
    (el AV a veces cae a 169.254: ver HALLAZGOS). Devuelve el Element de la respuesta. Lanza ErrorAV."""
    cuerpo = armar(cmd, ruta, valor, crudo)
    host = host_av()
    if not host:
        raise ErrorAV("no sé dónde está el AV: no aparece por mDNS y falta AHORA_AV_HOST/AHORA_AV_URL en ahora.env")
    try:
        return leer(_post(url_ctrl(host), cuerpo, timeout))
    except ErrorAV:
        raise
    except Exception as e:  # noqa: BLE001 — red: se reintenta con la IP nueva si cambió
        nuevo = None if _HOST_FORZADO["host"] else host_av(refrescar=True)
        if not nuevo or nuevo == host:
            raise ErrorAV(f"el AV no contesta en {host} ({type(e).__name__}: {e})") from None
        log(f"el AV cambió de IP: {host} → {nuevo}")
        try:
            return leer(_post(url_ctrl(nuevo), cuerpo, timeout))
        except ErrorAV:
            raise
        except Exception as e2:  # noqa: BLE001
            raise ErrorAV(f"el AV no contesta en {nuevo} ({type(e2).__name__}: {e2})") from None


# ---------------- órdenes ----------------
def leer_estado():
    """Main_Zone/Basic_Status → dict. Lanza ErrorAV."""
    r = ync("GET", "Main_Zone/Basic_Status")
    b = r.find(".//Basic_Status")
    if b is None:
        raise ErrorAV("Basic_Status vino vacío")
    vol = b.find("Volume")
    return {
        "power": b.findtext("Power_Control/Power"),
        "sleep": b.findtext("Power_Control/Sleep"),
        "volumen_db": lvl_a_db(vol.find("Lvl") if vol is not None else None),
        "mute": (b.findtext("Volume/Mute") or "").lower() == "on" if b.findtext("Volume/Mute") else None,
        "entrada": b.findtext("Input/Input_Sel"),
        "entrada_nombre": b.findtext("Input/Input_Sel_Item_Info/Title"),
        "programa": b.findtext("Surround/Program_Sel/Current/Sound_Program"),
        "straight": b.findtext("Surround/Program_Sel/Current/Straight"),
        "pure_direct": b.findtext("Sound_Video/Pure_Direct/Mode"),
    }


def estado():
    """Para otros scripts: el dict de leer_estado() o None si no contesta. Nunca lanza."""
    try:
        return leer_estado()
    except Exception as e:  # noqa: BLE001
        log("no se pudo leer el estado:", e)
        return None


def poner_power(valor):
    ync("PUT", "Main_Zone/Power_Control/Power", valor)


def apagar_av():
    """Para otros scripts (p. ej. el apagado de la sala). True si quedó en Standby. Nunca lanza."""
    try:
        if (leer_estado().get("power") or "") == "Standby":
            return True
        poner_power("Standby")
        return True
    except Exception as e:  # noqa: BLE001
        log("no se pudo apagar:", e)
        return False


def poner_volumen(db, forzar=False):
    db = redondear_db(db)
    tope = float(cfg("AHORA_AV_VOL_MAX", "-10"))
    if db > tope and not forzar:
        raise ErrorAV(f"{db:+.1f} dB pasa del tope AHORA_AV_VOL_MAX ({tope:+.1f} dB); usa --forzar si de verdad lo quieres")
    ync("PUT", "Main_Zone/Volume/Lvl", nivel_xml(db), crudo=True)
    return db


def poner_mute(on):
    ync("PUT", "Main_Zone/Volume/Mute", "On" if on else "Off")


def lista_items(ruta):
    """Input_Sel_Item / Scene_Sel_Item → [{'param', 'titulo', 'rw'}] en orden (Item_1, Item_2…)."""
    r = ync("GET", ruta)
    base = r.find(".//" + ruta.rsplit("/", 1)[-1])
    out = []
    for it in (list(base) if base is not None else []):
        if not it.tag.startswith("Item_"):
            continue
        out.append({"param": it.findtext("Param") or "", "titulo": it.findtext("Title") or "",
                    "rw": it.findtext("RW") or "", "n": int(re.sub(r"\D", "", it.tag) or 0)})
    return sorted(out, key=lambda d: d["n"])


def _norm(t):
    return re.sub(r"[\s_\-]+", "", (t or "").lower())


def buscar(items, pedido):
    """Encuentra lo pedido por Param o por nombre (sin mayúsculas, espacios ni guiones). None si no hay."""
    n = _norm(pedido)
    for it in items:
        if n in (_norm(it["param"]), _norm(it["titulo"])):
            return it
    return None


def poner_entrada(pedido):
    """Cambia la entrada. Busca el nombre exacto en la lista del AV; si no la puede leer, manda lo escrito."""
    try:
        it = buscar(lista_items("Main_Zone/Input/Input_Sel_Item"), pedido)
    except ErrorAV:
        it = None
    param = it["param"] if it else pedido
    ync("PUT", "Main_Zone/Input/Input_Sel", param)
    return param


def cargar_escena(pedido):
    """«1» → «Scene 1»; también por nombre («TV», «BD/DVD») si la lista del AV lo trae."""
    p = str(pedido).strip()
    try:
        it = buscar(lista_items("Main_Zone/Scene/Scene_Sel_Item"), p)
    except ErrorAV:
        it = None
    param = it["param"] if it else (f"Scene {p}" if p.isdigit() else p)
    ync("PUT", "Main_Zone/Scene/Scene_Load", param)
    return param


def info():
    """Modelo, versión y red. Cada parte por separado: si una no existe en este modelo, sigue con la otra."""
    out = {}
    try:
        c = ync("GET", "System/Config")
        out["modelo"] = c.findtext(".//Model_Name")
        out["version"] = c.findtext(".//Version")
        out["nombre"] = c.findtext(".//Name/Zone/Main_Zone") or c.findtext(".//Name")
    except ErrorAV as e:
        out["config_error"] = str(e)
    try:
        n = ync("GET", "System/Misc/Network/Info")
        i = n.find(".//Info")
        out["red"] = {h.tag: (h.text or "").strip() for h in (i if i is not None else []) if (h.text or "").strip()}
    except ErrorAV as e:
        out["red_error"] = str(e)
    return out


def standby_red(valor=None):
    """Lee (valor None) o cambia System/Misc/Network/Network_Standby. Devuelve el valor que quedó."""
    ruta = "System/Misc/Network/Network_Standby"
    if valor is not None:
        ync("PUT", ruta, "On" if valor else "Off")
    return ync("GET", ruta).findtext(".//Network_Standby")


# ---------------- switch: audio de la PC 1 al AV por AirPlay (PipeWire) ----------------
# PipeWire crea una salida («sink») por cada bocina AirPlay de la red con module-raop-discover. Si la del Yamaha
# existe, cualquier programa (o la salida por defecto) puede abrirle una sesión AirPlay, y el AV, con Network
# Standby, se prende solo. El switch:
#   off: salida por defecto = la de la PC (la de antes, o AHORA_PC_SINK), mueve lo que suena, suspende la salida del
#        Yamaha (cierra la sesión), descarga module-raop-discover (ya nadie en la PC 1 ve ni prende el AV) y, si no
#        se pide --sin-apagar, manda el AV a Standby.
#   on:  carga module-raop-discover, espera a que aparezca la salida del Yamaha, enciende el AV por YNC, intenta
#        ponerlo en la entrada AirPlay y deja esa salida por defecto (moviendo lo que suena).
# Ojo: si module-raop-discover se carga desde un archivo de ~/.config/pipewire/pipewire.conf.d/ (o /etc), pactl no
# lo puede descargar: hay que quitarlo de ahí para que solo lo cargue el switch (docs/yamaha-av.md §5).
# Usa pactl (paquete libpulse; habla con pipewire-pulse). La salida de antes se guarda para volver a ella.
RUTA_SALIDA = os.path.expanduser(os.environ.get("AHORA_PC_SALIDA_ESTADO", "~/.local/share/ahora-suena/salida-pc.json"))
MODULO_RAOP = "module-raop-discover"
_ANUNCIO = {}


def _pactl(*args, timeout=5):
    try:
        # LC_ALL=C: con el sistema en español pactl escribe «Nombre:» en vez de «Name:»
        r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "LC_ALL": "C"})
    except FileNotFoundError:
        raise ErrorAV("falta pactl (sudo pacman -S libpulse)") from None
    except subprocess.TimeoutExpired:
        raise ErrorAV(f"pactl {' '.join(args)} no contestó") from None
    if r.returncode != 0:
        raise ErrorAV(f"pactl {' '.join(args)}: {r.stderr.strip() or r.returncode}")
    return r.stdout


def salidas():
    """[{'nombre', 'desc'}] de las salidas de PipeWire (pactl list sinks)."""
    out, cur = [], None
    for ln in _pactl("list", "sinks").splitlines():
        t = ln.strip()
        if t.startswith("Name:"):
            cur = {"nombre": t.split(":", 1)[1].strip(), "desc": ""}
            out.append(cur)
        elif cur is not None and t.startswith("Description:"):
            cur["desc"] = t.split(":", 1)[1].strip()
    return out


def es_raop(s):
    return "raop" in (s["nombre"] + " " + s["desc"]).lower()


def salida_av(lista=None):
    """Nombre de la salida AirPlay del Yamaha: AHORA_PC_AV_SINK si está; si no, una salida RAOP cuyo nombre o
    descripción mencione el modelo (AHORA_AV_MODEL), «yamaha», o el nombre o la IP que el AV anuncia por mDNS.
    El puente «Sala (Yamaha)» no cuenta: no es el AV directo."""
    lista = salidas() if lista is None else lista
    fija = cfg("AHORA_PC_AV_SINK")
    if fija:
        return fija if any(s["nombre"] == fija for s in lista) else None
    claves = {cfg("AHORA_AV_MODEL", "RX-V477").lower(), "yamaha"}
    if "a" not in _ANUNCIO:                 # avahi-browse tarda ~1 s: una vez por ejecución basta
        with contextlib.redirect_stdout(sys.stderr):
            _ANUNCIO["a"] = desp.av_mdns_anuncio()
    a = _ANUNCIO["a"]
    if a:
        claves |= {a["nombre"].split("@", 1)[-1].lower(), a["ip"]}
    puente = cfg("AHORA_BRIDGE_NAME", "Sala (Yamaha)").lower()
    for s in lista:
        texto = (s["nombre"] + " " + s["desc"]).lower()
        if not es_raop(s) or puente in texto:
            continue
        if any(c and c in texto for c in claves):
            return s["nombre"]
    return None


def salida_actual():
    return _pactl("get-default-sink").strip()


def modulos_raop():
    """Índices de module-raop-discover cargados (por pactl o por configuración)."""
    out = []
    for ln in _pactl("list", "short", "modules").splitlines():
        f = ln.split("\t")
        if len(f) > 1 and f[1].strip() == MODULO_RAOP:
            out.append(f[0].strip())
    return out


def _mover_todo(destino):
    for ln in _pactl("list", "short", "sink-inputs").splitlines():
        sid = ln.split("\t", 1)[0].strip()
        if sid.isdigit():
            try:
                _pactl("move-sink-input", sid, destino)
            except ErrorAV as e:
                log("no se pudo mover un sonido:", e)


def _guardar_anterior(nombre):
    os.makedirs(os.path.dirname(RUTA_SALIDA), exist_ok=True)
    with open(RUTA_SALIDA, "w") as f:
        json.dump({"anterior": nombre, "t": time.strftime("%Y-%m-%d %H:%M")}, f)


def _leer_anterior():
    try:
        with open(RUTA_SALIDA) as f:
            return json.load(f).get("anterior")
    except (OSError, ValueError):
        return None


def _salida_pc_local(lista, av_sink):
    destino = _leer_anterior()
    nombres = [s["nombre"] for s in lista]
    if destino and destino in nombres and destino != av_sink:
        return destino
    fija = cfg("AHORA_PC_SINK")
    if fija:
        return fija
    return next((s["nombre"] for s in lista if not es_raop(s)), None)


def salida_estado():
    lista = salidas()
    av_sink, actual = salida_av(lista), salida_actual()
    e = estado()
    activa = "av" if av_sink and actual == av_sink else "pc"
    pw = e["power"] if e else None
    # text/class/tooltip: para un módulo custom de Waybar (return-type json) sin más herramientas
    return {"activa": activa, "salida": actual, "salida_av": av_sink, "raop_cargado": bool(modulos_raop()),
            "av_power": pw, "text": "AV" if activa == "av" else "PC", "class": activa,
            "tooltip": f"salida: {actual}\nAV: {pw or 'no contesta'}"}


def salida_on(espera=None):
    """Prende la ruta PC 1 → AV. Devuelve el texto para mostrar. Lanza ErrorAV."""
    actual = salida_actual()
    if not modulos_raop():
        _pactl("load-module", MODULO_RAOP)
    espera = float(espera if espera is not None else cfg("AHORA_PC_AV_ESPERA", "15"))
    fin, av_sink = time.monotonic() + espera, None
    try:
        if (leer_estado().get("power") or "") != "On":
            poner_power("On")
    except ErrorAV as e:
        log("no pude encender el AV por YNC (lo prenderá el AirPlay si tiene Network Standby):", e)
    while True:
        lista = salidas()
        av_sink = salida_av(lista)
        if av_sink or time.monotonic() >= fin:
            break
        time.sleep(1)
    if not av_sink:
        raise ErrorAV(f"la salida AirPlay del Yamaha no apareció en {espera:.0f} s (`pactl list short sinks`; "
                      "si tiene otro nombre, ponlo en AHORA_PC_AV_SINK)")
    if actual != av_sink:
        _guardar_anterior(actual)
    try:
        poner_entrada("AirPlay")        # normalmente el AV se pasa solo a AirPlay al recibir audio; esto lo adelanta
    except ErrorAV as e:
        log("no pude poner la entrada AirPlay (se pasa sola al sonar):", e)
    _pactl("suspend-sink", av_sink, "0")
    _pactl("set-default-sink", av_sink)
    _mover_todo(av_sink)
    return f"salida: AV por AirPlay ({av_sink})"


def salida_off(apagar=True):
    """Apaga la ruta PC 1 → AV. Devuelve el texto para mostrar. Lanza ErrorAV si no hay a dónde volver."""
    lista = salidas()
    av_sink = salida_av(lista)
    destino = _salida_pc_local(lista, av_sink)
    if not destino:
        raise ErrorAV("no encuentro una salida de la PC a la cual volver; ponla en AHORA_PC_SINK")
    if salida_actual() != destino:
        _pactl("set-default-sink", destino)
    _mover_todo(destino)
    if av_sink:
        try:
            _pactl("suspend-sink", av_sink, "1")      # cierra la sesión AirPlay
        except ErrorAV as e:
            log(e)
    txt = [f"salida: PC ({destino})"]
    quedan = []
    for idx in modulos_raop():
        try:
            _pactl("unload-module", idx)
        except ErrorAV:
            quedan.append(idx)
    if quedan or modulos_raop():
        txt.append(f"ojo: {MODULO_RAOP} sigue cargado (viene de un archivo de configuración de PipeWire); "
                   "quítalo de ahí para que el switch lo controle (docs/yamaha-av.md §5)")
    if apagar:
        time.sleep(1)
        txt.append("AV en standby" if apagar_av() else "el AV no contestó para apagarlo")
    return "\n".join(txt)


# ---------------- desc.xml ----------------
# El XML viene del propio AV en la LAN. ElementTree no resuelve entidades externas y el expat de Python ≥ 3.9
# limita la expansión de entidades, así que no hace falta defusedxml (y se queda en la biblioteca estándar).
def bajar_desc(host, timeout=8.0):
    return urllib.request.urlopen(url_desc(host), timeout=timeout).read().decode("utf-8", "replace")


def rutas_desc(texto):
    """Rutas YNC que anuncia desc.xml. Junta dos formas (el formato no está documentado por Yamaha):
    los <Define> de cada <Cmd_List> («Main_Zone,Volume,Lvl») y los atributos YNC_Tag anidados de los <Menu>."""
    raiz = ET.fromstring(texto)
    rutas = set()
    for d in raiz.iter("Define"):
        t = (d.text or "").strip()
        if t and "," in t:
            rutas.add(t.replace(",", "/"))

    def bajar(el, pre):
        tag = el.get("YNC_Tag")
        ruta = pre + [tag] if tag else pre
        if tag and el.find("Cmd_List") is not None:
            rutas.add("/".join(ruta))
        for h in el:
            bajar(h, ruta)

    bajar(raiz, [])
    return sorted(rutas)


# ---------------- a mano ----------------
def pretty(el):
    ET.indent(el)
    return ET.tostring(el, encoding="unicode")


def fmt_estado(e):
    vol = "—" if e["volumen_db"] is None else f"{e['volumen_db']:+.1f} dB"
    mute = {True: " (mute)", False: "", None: ""}[e["mute"]]
    ent = e["entrada"] or "?"
    if e["entrada_nombre"] and e["entrada_nombre"].strip() != ent:
        ent += f" «{e['entrada_nombre'].strip()}»"
    prog = "Straight" if (e["straight"] or "").lower() == "on" else (e["programa"] or "?")
    if (e["pure_direct"] or "").lower() == "on":
        prog = "Pure Direct"
    lineas = [f"power    {e['power'] or '?'}", f"volumen  {vol}{mute}", f"entrada  {ent}", f"sonido   {prog}"]
    if e["sleep"] and e["sleep"] != "Off":
        lineas.append(f"sleep    {e['sleep']}")
    return "\n".join(lineas)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Receptor Yamaha (YNC) por la red.",
                                 epilog="Más en docs/yamaha-av.md.")
    ap.add_argument("--host", help="IP del AV (se salta mDNS y ahora.env)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("estado", help="encendido, entrada, volumen, mute, sonido")
    e.add_argument("--json", action="store_true")
    sub.add_parser("encender", help="Standby → On")
    sub.add_parser("apagar", help="→ Standby")
    v = sub.add_parser("volumen", help="sin valor: lo dice; «-35» pone dB; «subir 2» / «bajar 2»")
    v.add_argument("valor", nargs="?")
    v.add_argument("paso", nargs="?", type=float, default=1.0)
    v.add_argument("--forzar", action="store_true", help="permite pasar de AHORA_AV_VOL_MAX")
    m = sub.add_parser("mute", help="on / off; sin argumento alterna")
    m.add_argument("valor", nargs="?", choices=["on", "off"])
    sub.add_parser("entradas", help="entradas del AV con su nombre")
    en = sub.add_parser("entrada", help="sin argumento dice la actual; con él la cambia (HDMI1, AirPlay…)")
    en.add_argument("nombre", nargs="?")
    sub.add_parser("escenas", help="escenas del AV")
    es = sub.add_parser("escena", help="carga una escena: número (1–4) o nombre")
    es.add_argument("cual")
    sub.add_parser("info", help="modelo, versión y red")
    sr = sub.add_parser("standby-red", help="«Network Standby» on/off; sin argumento lo dice")
    sr.add_argument("valor", nargs="?", choices=["on", "off"])
    sub.add_parser("ip", help="dónde está el AV")
    sp = sub.add_parser("salida", aliases=["salida-pc"],
                        help="switch del audio de la PC 1 al AV por AirPlay: on / off / estado (sin argumento alterna)")
    sp.add_argument("modo", nargs="?", choices=["on", "off", "estado"])
    sp.add_argument("--sin-apagar", action="store_true", help="con off: no manda el AV a standby")
    sp.add_argument("--json", action="store_true", help="con estado: en JSON (para Waybar)")
    d = sub.add_parser("desc", help="baja desc.xml del AV, lo guarda y lista sus rutas YNC")
    d.add_argument("archivo", nargs="?", default=os.path.join(DIR, "docs", "yamaha-rx-v477-desc.xml"))
    y = sub.add_parser("ync", help="petición cruda: ync GET Main_Zone/Basic_Status | ync PUT ruta valor")
    y.add_argument("metodo", choices=["GET", "PUT", "get", "put"])
    y.add_argument("ruta")
    y.add_argument("valor", nargs="?")
    args = ap.parse_args(argv)

    desp.cargar_env()
    _HOST_FORZADO["host"] = args.host
    try:
        if args.cmd == "ip":
            h = host_av(refrescar=True)
            if not h:
                print("no aparece por mDNS y no hay AHORA_AV_HOST/AHORA_AV_URL en ahora.env", file=sys.stderr)
                return 1
            print(h + ("  (link-local: el AV perdió su DHCP, ver docs/yamaha-av.md)" if h.startswith("169.254.") else ""))
        elif args.cmd == "estado":
            est = leer_estado()
            print(json.dumps(est, ensure_ascii=False) if args.json else fmt_estado(est))
        elif args.cmd == "encender":
            p = leer_estado().get("power")
            if p == "On":
                print("ya estaba encendido")
            else:
                poner_power("On")
                print("encendido")
        elif args.cmd == "apagar":
            p = leer_estado().get("power")
            if p == "Standby":
                print("ya estaba en standby")
            else:
                poner_power("Standby")
                print("standby")
        elif args.cmd == "volumen":
            actual = leer_estado()["volumen_db"]
            if args.valor is None:
                print("—" if actual is None else f"{actual:+.1f} dB")
                return 0
            pal = args.valor.lower()
            if pal in ("subir", "sube", "up", "+"):
                if actual is None:
                    raise ErrorAV("no sé el volumen actual (¿AV en standby?)")
                db = actual + abs(args.paso)
            elif pal in ("bajar", "baja", "down"):
                if actual is None:
                    raise ErrorAV("no sé el volumen actual (¿AV en standby?)")
                db = actual - abs(args.paso)
            else:
                try:
                    db = float(args.valor.replace(",", "."))
                except ValueError:
                    ap.error(f"volumen: {args.valor!r} no es un número de dB ni subir/bajar")
            puesto = poner_volumen(db, args.forzar)
            print(f"{puesto:+.1f} dB")
        elif args.cmd == "mute":
            on = {"on": True, "off": False}.get(args.valor)
            if on is None:
                on = not leer_estado()["mute"]
            poner_mute(on)
            print("mute" if on else "sin mute")
        elif args.cmd == "entradas":
            actual = leer_estado().get("entrada")
            for it in lista_items("Main_Zone/Input/Input_Sel_Item"):
                marca = "*" if it["param"] == actual else " "
                nombre = it["titulo"].strip()
                print(f"{marca} {it['param']:12} {nombre if nombre != it['param'] else ''}".rstrip())
        elif args.cmd == "entrada":
            if not args.nombre:
                est = leer_estado()
                print(est["entrada"] + (f" «{est['entrada_nombre'].strip()}»" if est["entrada_nombre"]
                                        and est["entrada_nombre"].strip() != est["entrada"] else ""))
            else:
                print("entrada:", poner_entrada(args.nombre))
        elif args.cmd == "escenas":
            for it in lista_items("Main_Zone/Scene/Scene_Sel_Item"):
                print(f"{it['param']:9} {it['titulo'].strip()}")
        elif args.cmd == "escena":
            print("escena:", cargar_escena(args.cual))
        elif args.cmd == "info":
            i = info()
            print(json.dumps(i, ensure_ascii=False, indent=2))
        elif args.cmd in ("salida", "salida-pc"):
            modo = args.modo
            if modo is None:
                modo = "off" if salida_estado()["activa"] == "av" else "on"
            if modo == "estado":
                e = salida_estado()
                if args.json:
                    print(json.dumps(e, ensure_ascii=False))
                else:
                    print(f"salida  {'AV por AirPlay' if e['activa'] == 'av' else 'PC'} ({e['salida']})")
                    print(f"AirPlay en PipeWire  {'cargado' if e['raop_cargado'] else 'descargado'}"
                          + (f"; salida del AV: {e['salida_av']}" if e["salida_av"] else ""))
                    print(f"AV      {e['av_power'] or 'no contesta'}")
            elif modo == "on":
                print(salida_on())
            else:
                print(salida_off(apagar=not args.sin_apagar))
        elif args.cmd == "standby-red":
            quedo = standby_red({"on": True, "off": False}.get(args.valor))
            print(f"Network Standby: {quedo}")
            if args.valor == "off":
                print("  ojo: así el AV ya no contesta YNC en standby ni se prende con AirPlay; "
                      "para volver: encenderlo con el control y `ahora_av.py standby-red on`", file=sys.stderr)
        elif args.cmd == "desc":
            h = host_av()
            if not h:
                raise ErrorAV("no sé dónde está el AV")
            try:
                texto = bajar_desc(h)
            except Exception as e:  # noqa: BLE001
                raise ErrorAV(f"no se pudo bajar {url_desc(h)} ({e})") from None
            os.makedirs(os.path.dirname(os.path.abspath(args.archivo)), exist_ok=True)
            with open(args.archivo, "w", encoding="utf-8") as f:
                f.write(texto)
            rutas = rutas_desc(texto)
            print("\n".join(rutas))
            log(f"{len(rutas)} rutas; desc.xml guardado en {args.archivo}")
        elif args.cmd == "ync":
            r = ync(args.metodo, args.ruta, args.valor)
            print(pretty(r))
    except ErrorAV as e:
        print("error:", e, file=sys.stderr)
        if "no contesta" in str(e):
            print("  ¿AV desenchufado, «Network Standby» en Off, o caído a 169.254? prueba: ahora_av.py ip",
                  file=sys.stderr)
        return 1
    except ValueError as e:
        print("error:", e, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
