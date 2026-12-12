#!/usr/bin/env python3
"""Ahora suena: pantalla «Now Playing» para lo que el iPhone manda por AirPlay a esta PC.

Fuente: el MPRIS de shairport-sync (org.mpris.MediaPlayer2.ShairportSync): canción, estado y posición
reales. (La tubería de metadata se quedaba con la canción anterior y en AirPlay 2 no trae la posición.)

Se completa con el catálogo de Apple Music usando applemusic-puente (~/Projects/applemusic-puente, compartido con MacLock):
  applemusic-motion.py  token público del reproductor web, búsqueda, portada en alta y portada animada
  applemusic-host.py    (extensión de Brave, v1.4) letra palabra por palabra de Apple: se pide dejando
                        want/<songId> y llega como lyrics/<songId>.ttml
  applemusic-lyrics.py  TTML → líneas con tiempos por palabra
Si Apple no tiene letra sincronizada: LRCLIB.

Con cuidado con Apple (ver HALLAZGOS.md): un solo hilo para el catálogo y solo la pista más reciente (antirrebote
~3 s); el ritmo (~1 petición/s, ráfaga 3) y la pausa compartida tras errores (cooldown) los pone http() de
applemusic-motion.py, común a MacLock; la letra de Apple se pide una vez por canción tras ~10 s sonando.

  GET /               pantalla (web/index.html)
  GET /status         estado (JSON)
  GET /cover?id=K     portada (alta de Apple, o la que mandó el iPhone)
  GET /motion?id=K    portada animada (mp4 en bucle) si el álbum la tiene
  GET /lyrics?id=K    {"apple": [...], "timing": "Word"|"Line"} o {"synced", "plain"} (LRCLIB)
  GET /ritmo?desde=N  orbes al ritmo: cuadros [n, en, nivel, golpe] del puente (`en` = s hasta que suenan, ya con el
                      desfase); POST /ritmo con «on»/«off» lo prende/apaga sin reiniciar (se recuerda)

Variables: AHORA_HOST/AHORA_PORT (127.0.0.1:8780), AHORA_OFFSET (s que se suman a la posición:
negativo = el audio llega tarde a la sala, p. ej. por el SSH), AHORA_STOREFRONT (la de la cuenta, o us), AHORA_AIRPLAY_NAME
(se muestra en la pantalla de espera). Los valores propios van en ahora.env (ver ahora.env.example).
"""
import hashlib
import html
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ahora_pedidos

HOST = os.environ.get("AHORA_HOST", "127.0.0.1")
PORT = int(os.environ.get("AHORA_PORT", "8780"))
OFFSET = float(os.environ.get("AHORA_OFFSET", "-0.5"))          # AirPlay: el audio va por SSH a la sala
OFFSET_BT = float(os.environ.get("AHORA_OFFSET_BT", "-0.2"))    # Bluetooth: el audio ya está en la sala
OFFSET_BRAVE = float(os.environ.get("AHORA_OFFSET_BRAVE", "0"))  # Apple Music web en Brave: suena en esta PC
BT_URL = os.environ.get("AHORA_BT_URL", "http://127.0.0.1:8790/bt")
# receptor Yamaha (AirPlay 1 certificado: con él el iPhone ofrece SharePlay); su API da canción y play/pausa, no el
# tiempo: la posición se cuenta desde que cambia la canción. Vacío = no se consulta.
AV_URL = os.environ.get("AHORA_AV_URL", "")
try:                                     # la IP del Yamaha por mDNS (la de AHORA_AV_URL puede quedar vieja)
    import ahora_despertar as DESP
except Exception:
    DESP = None
_AV_FALLOS = {"n": 0, "buscado": 0.0, "hilo": None}
AV_MDNS_TTL = 600                        # la IP del Yamaha se vuelve a buscar cada 10 min (en segundo plano)


def av_refrescar_en_hilo():
    """Busca la IP del Yamaha por mDNS en otro hilo (avahi-browse tarda hasta 8 s y toma el candado de
    ahora_despertar): el bucle de sondeo y /status no la esperan. Uno a la vez."""
    h = _AV_FALLOS.get("hilo")
    if not DESP or (h and h.is_alive()):
        return
    def buscar():
        try:
            DESP.av_host(refrescar=True)
        except Exception:
            pass
    _AV_FALLOS["hilo"] = threading.Thread(target=buscar, name="av-mdns", daemon=True)
    _AV_FALLOS["hilo"].start()


def av_url_actual():
    """AHORA_AV_URL con la IP del Yamaha que ya se conoce (mDNS, en caché); si aún no se sabe, la del archivo.
    Nunca espera a mDNS: si la caché está vieja, la renueva en segundo plano."""
    if not AV_URL:
        return ""
    try:
        if not DESP:
            return AV_URL
        host, t = DESP._AV.get("host"), DESP._AV.get("t") or 0
        if not host or time.time() - t > AV_MDNS_TTL:
            av_refrescar_en_hilo()
        if not host:
            return AV_URL
        u = urllib.parse.urlsplit(AV_URL)
        return urllib.parse.urlunsplit(u._replace(netloc=host + (f":{u.port}" if u.port else "")))
    except Exception:
        return AV_URL


def av_fallo(ok):
    """Tras 3 fallos seguidos de la API YNC, vuelve a buscar la IP por mDNS (como mucho una vez por minuto, en
    segundo plano)."""
    if ok:
        _AV_FALLOS["n"] = 0
        return
    _AV_FALLOS["n"] += 1
    if DESP and _AV_FALLOS["n"] >= 3 and time.time() - _AV_FALLOS["buscado"] > 60:
        _AV_FALLOS["buscado"] = time.time()
        av_refrescar_en_hilo()
OFFSET_AV = float(os.environ.get("AHORA_OFFSET_AV", "-2.0"))    # búfer de AirPlay 1 en el receptor (~2 s)
# puente AirPlay hacia el Yamaha (ahora_av_bridge.py): da la posición real a partir de la sincronía RTP
BRIDGE_URL = os.environ.get("AHORA_BRIDGE_URL", "http://127.0.0.1:8791/status")
OFFSET_AVB = float(os.environ.get("AHORA_OFFSET_AVB", "0"))
# orbes al ritmo (tamaño de los paquetes de audio que ve el puente): AHORA_RITMO=0 lo apaga de entrada;
# AHORA_RITMO_DESFASE: segundos extra (+ = el pulso más tarde) para ajustarlo al oído
RITMO_URL = os.environ.get("AHORA_RITMO_URL") or BRIDGE_URL.rsplit("/", 1)[0] + "/ritmo"
RITMO_DESFASE = float(os.environ.get("AHORA_RITMO_DESFASE", "0"))
RITMO_FUERZA = float(os.environ.get("AHORA_RITMO_FUERZA", "1"))
# la bocina que la pantalla recomienda elegir: la del puente al Yamaha (conserva SharePlay y enciende todo)
AIRPLAY_NAME = (os.environ.get("AHORA_PANTALLA_BOCINA") or os.environ.get("AHORA_BRIDGE_NAME")
                or os.environ.get("AHORA_AIRPLAY_NAME", ""))
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
CACHE = os.path.expanduser("~/.cache/ahora-suena")
# piezas de Apple Music compartidas con MacLock (repo propio: applemusic-puente)
APPLEMUSIC_DIR = os.path.expanduser(os.environ.get("AHORA_APPLEMUSIC_DIR", "~/Projects/applemusic-puente"))
AM_STATE = os.path.expanduser("~/.cache/maclock/applemusic")
os.makedirs(CACHE, exist_ok=True)
RITMO_APAGADO = os.path.join(CACHE, "ritmo-apagado")     # existe = apagado (POST /ritmo off)
UA = {"User-Agent": "ahora-suena/1.4 (Python-urllib; uso personal)"}    # el mismo para LRCLIB y Apple
NOTFOUND_TTL = 7 * 86400        # canción que no está en Apple: se vuelve a buscar a la semana
TRANSIENT_WAIT = 3600           # error pasajero de Apple: no se guarda; esa pista no se reintenta antes de 1 h
DEBOUNCE = 3                    # antirrebote: solo cuenta la pista que lleva ~3 s (saltar canciones no pide nada)
LYR_AFTER = 10                  # pedir la letra de Apple cuando la pista lleva ~10 s sonando
LYR_RETRY = (15, 60, 300)       # reintentos si no llega (máx. 3)
MPRIS = ["org.mpris.MediaPlayer2.ShairportSync", "/org/mpris/MediaPlayer2"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_module(name, file):
    try:
        spec = importlib.util.spec_from_file_location(name, os.path.join(APPLEMUSIC_DIR, file))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    except Exception as ex:
        log("no pude cargar", file, ex)
        return None


AM = load_module("am_motion", "applemusic-motion.py")
AL = load_module("am_lyrics", "applemusic-lyrics.py")
if AM:
    AM.UA = UA["User-Agent"]
STOREFRONT = os.environ.get("AHORA_STOREFRONT") or (AM.storefront() if AM and hasattr(AM, "storefront") else "us")


def ritmo_on():
    return os.environ.get("AHORA_RITMO", "1") != "0" and not os.path.exists(RITMO_APAGADO)


def ritmo_ajustar(j, desfase_lyr=OFFSET_AVB, desfase=RITMO_DESFASE):
    """Cuadros del puente → para la página: `en` corre igual que la letra (el desfase de la letra negativo = el audio
    se oye más tarde) más el desfase propio del ritmo."""
    extra = desfase - desfase_lyr
    f = [[n, round(en + extra, 3), nivel, golpe] for n, en, nivel, golpe in j.get("f", [])]
    return {"ok": bool(j.get("ok")), "n": j.get("n", 0), "f": f}


def ritmo_get(desde):
    try:
        j = json.load(urllib.request.urlopen(f"{RITMO_URL}?desde={int(desde)}", timeout=0.5))
    except Exception:
        return {"ok": False, "n": 0, "f": []}
    return ritmo_ajustar(j)


def track_key(m):
    raw = "\x1f".join((m.get("title") or "", m.get("artist") or "", m.get("album") or "")).lower()
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = False
        self.paused = True
        self.key = None
        self.meta = {}
        self.pos = 0.0
        self.pos_at = time.time()
        self.duration = 0.0
        self.extra = {}              # key -> {"song_id", "cover", "video", "lyrics", ...}
        self.source = None           # "bt" (iPhone por Bluetooth a la sala) o "airplay"

    def now_pos(self):
        return max(0.0, self.pos + (0 if self.paused else time.time() - self.pos_at))

    def snapshot(self):
        with self.lock:
            k, m = self.key, self.meta
            ex = self.extra.get(k, {})
            return {
                "active": self.active and bool(k),
                "paused": self.paused,
                "id": k,
                "title": m.get("title"), "artist": m.get("artist"), "album": m.get("album"),
                "explicit": bool(ex.get("explicit")),
                "pos": round(max(0.0, self.now_pos() + {"bt": OFFSET_BT, "av": OFFSET_AV, "avb": OFFSET_AVB, "brave": OFFSET_BRAVE}.get(self.source, OFFSET)), 3),
                "source": self.source,
                "duration": ex.get("duration") or self.duration or 0,
                "has_cover": bool(k) and (bool(ex.get("cover")) or os.path.exists(os.path.join(CACHE, k + ".pict"))),
                # con el álbum: si la canción se corrige a otra versión cambia la URL y la TV no usa la portada guardada
                "cover_src": f"apple-{ex.get('album_id')}" if ex.get("cover") else ("iphone" if k and os.path.exists(os.path.join(CACHE, k + ".pict")) else None),
                "motion": f"/motion?id={k}&a={ex.get('album_id')}&s={VIDEO_SIDE or 0}" if ex.get("video") else None,
                "lyrics_ready": "lyrics" in ex,
                "lyrics_v": ex.get("lyrics_v", 0),
                "airplay_name": AIRPLAY_NAME,
                "av_volume": AVV.get() if AV_URL else None,
                # aviso en la TV: suena algo, su letra no es de Apple y la página de Apple Music está cerrada
                "apple_page": apple_page_open() if (self.active and k and ex.get("lyrics_v") != 2) else None,
                # pulso de los orbes: solo por el puente (es el que ve los paquetes de audio)
                "ritmo": {"fuerza": RITMO_FUERZA} if (self.source == "avb" and ritmo_on()) else None,
                # AutoMix: segundos de mezcla con la canción anterior (la página funde portada y última línea)
                "mezcla": MEZCLA["s"] if (self.source == "avb" and MEZCLA["key"] == k) else 0,
                "server_time": time.time(),
            }


S = State()


class AvVolume:
    """Volumen del receptor Yamaha (API YNC, solo red local): cada 1 s mientras suena algo, cada 10 s si no."""
    _RE = re.compile(r"<Power>(\w+)</Power>.*?<Volume><Lvl><Val>(-?\d+)</Val><Exp>(\d)</Exp>.*?<Mute>(\w+)</Mute>", re.S)

    def __init__(self):
        self.val, self.at = None, 0.0

    def get(self):
        return self.val if time.time() - self.at < 6 else None

    def poll(self):
        body = b'<YAMAHA_AV cmd="GET"><Main_Zone><Basic_Status>GetParam</Basic_Status></Main_Zone></YAMAHA_AV>'
        while True:
            try:
                req = urllib.request.Request(av_url_actual(), data=body, headers={"Content-Type": "text/xml"})
                x = urllib.request.urlopen(req, timeout=1.5).read().decode("utf-8", "replace")
                av_fallo(True)
                m = self._RE.search(x)
                if m:
                    on = m.group(1) == "On"
                    self.val = {"db": int(m.group(2)) / 10 ** int(m.group(3)), "mute": m.group(4) != "Off"} if on else None
                    self.at = time.time()
            except Exception:
                av_fallo(False)
            time.sleep(1 if S.active else 10)


AVV = AvVolume()


# ---------------- MPRIS de shairport-sync ----------------
def mpris_get():
    """Propiedades del reproductor (busctl en JSON); None si shairport-sync no está en el bus."""
    try:
        out = subprocess.run(["busctl", "--user", "--json=short", "call", *MPRIS, "org.freedesktop.DBus.Properties",
                              "GetAll", "s", "org.mpris.MediaPlayer2.Player"],
                             capture_output=True, text=True, timeout=3)
        if out.returncode != 0:
            return None
        props = json.loads(out.stdout)["data"][0]
        return {k: v.get("data") for k, v in props.items()}
    except Exception:
        return None


BRAVE = os.environ.get("AHORA_BRAVE", "1") != "0"   # Apple Music web en Brave de esta PC, como última fuente
BRAVE_NOW = os.path.expanduser("~/.cache/maclock/applemusic/now.json")   # lo escribe la extensión cada ~2.5 s
_brave = {"key": None, "pos": 0.0, "at": 0.0}


def brave_get(ahora=None):
    """Lo que suena en Apple Music web (Brave), según la extensión: (meta, playing, pos, duración) o None.
    No se usa el MPRIS de Brave: su posición suma toda la cola. MusicKit da segundos enteros, así que se
    extrapola desde `ts` y se conserva la estimación anterior mientras no se aleje más de 1.2 s."""
    if not BRAVE:
        return None
    ahora = ahora or time.time()
    try:
        with open(BRAVE_NOW) as f:
            d = json.load(f)
    except Exception:
        return None
    if not d.get("title") or ahora - (d.get("at") or 0) / 1000 > 15:
        return None
    playing = bool(d.get("isPlaying"))
    pos = float(d.get("positionSec") or 0)
    if playing:
        pos += max(0.0, ahora - (d.get("ts") or d.get("at")) / 1000) * float(d.get("rate") or 1)
    key = (d.get("songId"), d["title"])
    if playing and _brave["key"] == key:
        previa = _brave["pos"] + (ahora - _brave["at"])
        if abs(previa - pos) < 1.2:
            pos = previa
    _brave.update(key=key, pos=pos, at=ahora)
    meta = {"title": d["title"], "artist": d.get("artist") or "", "album": d.get("album") or ""}
    return meta, playing, pos, (d.get("durationMs") or 0) / 1000


def bt_get():
    """El iPhone conectado por Bluetooth a la sala (ahora-bt, por el túnel en :8790); None si no hay."""
    try:
        j = json.load(urllib.request.urlopen(BT_URL, timeout=1.5))
    except Exception:
        return None
    if not (j.get("connected") and j.get("title") and j.get("status") in ("playing", "paused")):
        return None
    return j


class AvClock:
    """Posición estimada para el Yamaha: 0 cuando cambia la canción, se congela en pausa."""
    def __init__(self):
        self.key, self.base, self.since, self.playing = None, 0.0, time.time(), False
        self.fail_until = 0.0

    def pos(self):
        return self.base + (time.time() - self.since if self.playing else 0)

    def update(self, key, playing):
        now = time.time()
        if key != self.key:
            self.key, self.base, self.since, self.playing = key, 0.0, now, playing
        elif playing != self.playing:
            self.base, self.since, self.playing = self.pos(), now, playing


AVC = AvClock()
_AV_RE = {k: re.compile(rf"<{k}>(.*?)</{k}>", re.S) for k in ("Feature_Availability", "Playback_Info", "Artist", "Album", "Song")}


MEZCLA = {"key": None, "s": 0.0}         # AutoMix: cuánto se solapa la canción actual con la anterior (puente)


def bridge_get():
    """El iPhone por el puente hacia el Yamaha: metadata y posición exacta; None si no hay sesión."""
    try:
        j = json.load(urllib.request.urlopen(BRIDGE_URL, timeout=1))
    except Exception:
        return None
    if not j.get("connected"):
        return None
    if j.get("pos") is None:                   # canción nueva, todavía sin `progress`: posición 0, duración desconocida
        j["pos"], j["duration"] = 0.0, 0
    meta = {"title": j.get("title", ""), "artist": j.get("artist", ""), "album": j.get("album", "")}
    if not meta["title"]:                      # sin DMAP todavía: los nombres del Yamaha
        a = av_get()
        if not a:
            return None
        meta = a[1]
    MEZCLA.update(key=track_key(meta), s=float(j.get("mezcla") or 0))
    return "avb", meta, "Playing" if j.get("playing") else "Paused", j["pos"], j.get("duration") or 0, ""


def desescapar(t):
    """Entidades XML del Yamaha: a veces vienen escapadas dos veces («&amp;amp;»), así que se deshacen hasta que el
    texto ya no cambia (máx. 3 vueltas)."""
    for _ in range(3):
        u = html.unescape(t)
        if u == t:
            break
        t = u
    return t


def av_get():
    """Lo que el iPhone manda por AirPlay al Yamaha (API YNC); None si no está sonando ahí."""
    if not AV_URL or time.time() < AVC.fail_until:
        return None
    body = b'<YAMAHA_AV cmd="GET"><AirPlay><Play_Info>GetParam</Play_Info></AirPlay></YAMAHA_AV>'
    try:
        req = urllib.request.Request(av_url_actual(), data=body, headers={"Content-Type": "text/xml"})
        x = urllib.request.urlopen(req, timeout=1.5).read().decode("utf-8", "replace")
        av_fallo(True)
    except Exception:
        av_fallo(False)
        AVC.fail_until = time.time() + 10            # apagado o fuera de la red: no insistir cada medio segundo
        return None
    g = {k: (r.search(x).group(1).strip() if r.search(x) else "") for k, r in _AV_RE.items()}
    if g["Feature_Availability"] != "Ready" or g["Playback_Info"] not in ("Play", "Pause") or not g["Song"]:
        return None
    meta = {"title": desescapar(g["Song"]), "artist": desescapar(g["Artist"]), "album": desescapar(g["Album"])}
    playing = g["Playback_Info"] == "Play"
    AVC.update(track_key(meta), playing)
    return "av", meta, "Playing" if playing else "Paused", AVC.pos(), 0, ""


class Espaciado:
    """Envuelve una consulta remota: mientras no devuelva nada (no suena por ahí), no se repite antes de `intervalo`
    s; en cuanto devuelve algo, se pregunta en cada vuelta. Sin música, el bucle de 0.5 s ya no pide al Bluetooth de
    la sala (túnel) ni al Yamaha (YNC) dos veces por segundo."""
    def __init__(self, fn, intervalo, reloj=time.monotonic):
        self.fn, self.intervalo, self.reloj = fn, intervalo, reloj
        self.vacio_hasta = None

    def __call__(self):
        ahora = self.reloj()
        if self.vacio_hasta is not None and ahora < self.vacio_hasta:
            return None
        r = self.fn()
        self.vacio_hasta = None if r else ahora + self.intervalo
        return r


_BT = Espaciado(lambda: bt_get(), 2.0)
_AVG = Espaciado(lambda: av_get(), 3.0)


def read_source():
    """(fuente, meta, estado, posición, duración, portada) — manda lo que esté sonando, en este orden:
    Bluetooth de la sala (SharePlay), AirPlay a la PC (MPRIS de shairport-sync), AirPlay al Yamaha (SharePlay):
    primero por el puente (posición real), si no directo (posición estimada); y, si nada de eso suena,
    Apple Music web en Brave de esta PC (now.json de la extensión)."""
    b = _BT()
    if b:
        meta = {"title": b["title"], "artist": b.get("artist", ""), "album": b.get("album", "")}
        return "bt", meta, "Playing" if b["status"] == "playing" else "Paused", b.get("position", 0), b.get("duration", 0), ""
    p = mpris_get()
    if not p or p.get("PlaybackStatus") not in ("Playing", "Paused"):
        a = bridge_get() or _AVG()
        if a:
            return a
        w = brave_get()
        if w:
            meta, playing, pos, dur = w
            return "brave", meta, "Playing" if playing else "Paused", pos, dur, ""
    if not p:
        return None
    md = p.get("Metadata") or {}
    val = lambda k: (md.get(k) or {}).get("data")
    artist = val("xesam:artist")
    meta = {"title": val("xesam:title") or "", "album": val("xesam:album") or "",
            "artist": ", ".join(artist) if isinstance(artist, list) else (artist or "")}
    return ("airplay", meta, p.get("PlaybackStatus") or "Stopped", (p.get("Position") or 0) / 1e6,
            (val("mpris:length") or 0) / 1e6, val("mpris:artUrl") or "")


def poll_mpris():
    last_seen = 0
    while True:
        r = read_source()
        now = time.time()
        pict, nueva = None, False
        if r:
            src, meta, status, pos, length, art = r
            with S.lock:
                if meta["title"] and meta["artist"]:
                    k = track_key(meta)
                    if k != S.key:
                        log(f"pista ({src}):", meta["artist"], "—", meta["title"])
                        S.key, S.meta = k, meta
                        S.duration = 0.0
                        want_enrich(k, dict(meta), length)
                        nueva = True
                    if src != S.source: log("fuente:", src); S.source = src
                    if 0 < length < 3600: S.duration = length
                    S.active = status in ("Playing", "Paused")
                    S.paused = status != "Playing"
                    S.pos, S.pos_at = pos, now
                    last_seen = now
                    if art.startswith("file://"):
                        pict = (k, urllib.parse.unquote(art[7:]))
                elif status == "Stopped" or now - last_seen > 30:
                    S.active = False
        else:
            with S.lock:
                S.active = False
        if pict:
            save_pict(*pict)                          # fuera del candado: copiar un archivo no frena a /status
        if nueva:
            recortar_memoria()
        time.sleep(0.5)


_pict_done = set()
MEMORIA_PISTAS = 50             # pistas con letra/portada en memoria (lo demás ya está en disco)


def recortar_memoria(guardar=MEMORIA_PISTAS):
    """Lo que vive en memoria crecía con cada canción nueva y nunca bajaba: deja las `guardar` pistas más recientes
    de S.extra (y siempre la actual) y tira las pausas de Apple ya vencidas. Lo borrado se vuelve a leer del disco."""
    with S.lock:
        if len(S.extra) > guardar:
            otras = [k for k in S.extra if k != S.key]
            quedan = set(otras[len(otras) - (guardar - (S.key in S.extra)):]) | {S.key}
            for k in otras:
                if k not in quedan:
                    del S.extra[k]
    ahora = time.time()
    for k in [k for k, t in list(_transient.items()) if t <= ahora]:
        _transient.pop(k, None)
    if len(_pict_done) > 1000:
        _pict_done.clear()                        # solo evita recopiar: si se vacía, se copia una vez más


def save_pict(key, path):
    """La portada que mandó el iPhone (respaldo si Apple no da la buena)."""
    if key in _pict_done or not os.path.isfile(path):
        return
    try:
        shutil.copyfile(path, os.path.join(CACHE, key + ".pict"))
        _pict_done.add(key)
    except OSError:
        pass


# ---------------- catálogo de Apple (applemusic-puente) ----------------
def norm(s):
    return AM.norm(s) if AM else (s or "").lower()


def cooldown_left():
    try:
        return AM.cooldown_left() if AM and hasattr(AM, "cooldown_left") else 0.0
    except Exception:
        return 0.0


def apple_song(meta, length):
    """La canción en el catálogo de Apple: {"song_id", "album_id", "duration", "explicit"}; None = no está.
    Un error pasajero (red, pausa, 403/429/5xx) sale como excepción: no se guarda como «no encontrada».
    Caché por título y primer artista normalizados (applemusic-motion.py: find_song, compartida con MacLock)."""
    if not AM:
        return None
    return AM.find_song(meta["artist"], meta["title"], meta.get("album", ""), length, STOREFRONT)


def read_am(path):
    """La canción guardada (.am.json): dict; {} = no encontrada hace menos de 7 días; None = hay que buscar."""
    try:
        ex = json.load(open(path))
    except (OSError, ValueError):
        return None
    if ex.get("song_id"):
        return ex
    try:
        at = ex.get("nf_at") or os.path.getmtime(path)
    except OSError:
        return None
    return {} if time.time() - at < NOTFOUND_TTL else None


def save_am(path, ex):
    data = {k: ex.get(k) for k in ("song_id", "album_id", "duration", "explicit")}
    if not ex.get("song_id"):
        data["nf_at"] = int(time.time())               # caché negativa con fecha (7 días)
    try:
        json.dump(data, open(path, "w"))
    except OSError:
        pass


def apple_art(ex):
    """Portada en alta y animada del álbum (mismos archivos en caché que MacLock; candado por álbum allá)."""
    if not (AM and ex.get("album_id")):
        return
    try:
        meta = AM.album_meta(ex["album_id"], AM.get_token(), STOREFRONT)
    except Exception as e:
        log("álbum:", e); return
    try:
        ex["cover"] = AM.fetch_cover(ex["album_id"], meta.get("artwork"))
    except Exception as e:
        log("portada:", e)
    try:
        ex["video"] = AM.fetch_video(ex["album_id"], meta.get("video"), VIDEO_SIDE)
    except Exception as e:
        log("portada animada:", e)


def none_fresh(path):
    """«Sin letra» de Apple vale una semana (puede agregarla después)."""
    try:
        return time.time() - os.path.getmtime(path) < NOTFOUND_TTL
    except OSError:
        return False


def tipo_agente(agentes, a):
    """person | group | other; si el TTML no lo declara, v1000 es group y v2000 other (convención de Apple)."""
    t = (agentes.get(a) or {}).get("type")
    return t or ("group" if a == "v1000" else "other" if a == "v2000" else "person")


def lados_duo(lyr):
    """Lados como la app de Apple Music (iPhone): se ALTERNA cada vez que cambia quien canta. La primera voz va a
    la izquierda, salvo que sea «other» (intro, sample, tag del productor), que empieza a la derecha; los coros
    («group», cantan todos) van a la izquierda y no cuentan para alternar. Con 3+ cantantes no hay «principal
    fijo»: cada cambio de voz cambia de lado. Solo si cantan al menos dos voces que no sean coro. El coro de
    fondo (x-bg) va dentro de su línea y la sigue. Sale del TTML guardado: no pide nada a Apple."""
    agentes = lyr.get("agents") or {}
    voz = lambda l: l.get("agent") or "v1"                       # sin agente = v1 (como el reproductor de Apple)
    if len({voz(l) for l in lyr["apple"] if tipo_agente(agentes, voz(l)) != "group"}) < 2:
        return lyr
    anterior, derecha = None, False
    for l in lyr["apple"]:
        a = voz(l)
        if tipo_agente(agentes, a) == "group":
            continue
        if anterior is None:
            derecha = tipo_agente(agentes, a) == "other"
        elif a != anterior:
            derecha = not derecha
        anterior = a
        if derecha:
            l["side"] = "r"
    return lyr


def apple_ttml(song_id):
    """La letra de Apple ya guardada (no pide nada); None si no está."""
    if not (AL and song_id):
        return None
    ttml = os.path.join(AM_STATE, "lyrics", f"{song_id}.ttml")
    if not os.path.exists(ttml):
        return None
    try:
        lyr = AL.parse(ttml)
    except Exception as ex:
        log("TTML:", ex); return None
    return lados_duo(lyr) if lyr and lyr.get("apple") else None


# portada animada: la sala sale a 1080p y la portada mide 55u ≈ 594 px → la variante de 768 basta (la de 1080 son
# ~2× píxeles y hasta ~4× bitrate para decodificar en la sala). Con salida 4K subirlo a 1080 (o 0 = la más grande).
VIDEO_SIDE = int(os.environ.get("AHORA_VIDEO_SIDE", "640")) or None
APPLE_PAGE_MAX = 120    # hello cada 20 s (extensión v1.5; medido también oculta en special:music); margen por si Chromium la frena


def apple_page_open():
    """¿Está abierta la página de Apple Music (la extensión pide ahí la letra de Apple)?
    None = no se sabe (sin módulos de Apple: no hay nada que avisar)."""
    if not (AM and AL): return None
    try:
        return time.time() - os.path.getmtime(os.path.join(AM_STATE, "page.alive")) < APPLE_PAGE_MAX
    except OSError:
        return False


def get_json(url, timeout=8):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout))


def lrc_cabe(r, duration):
    """LRCLIB a veces trae la letra de otra canción homónima (p. ej. Canserbero «Epílogo» 3:17 con la letra
    del «Epílogo» de 7 min). Si la última marca pasa de la duración real, no es esta canción."""
    if not duration or not r.get("syncedLyrics"): return True
    marcas = re.findall(r"^\[(\d+):(\d+(?:\.\d+)?)\]", r["syncedLyrics"], re.M)
    return not marcas or int(marcas[-1][0]) * 60 + float(marcas[-1][1]) <= duration + 5


def lrclib(meta, duration):
    base = {"track_name": meta.get("title", ""), "artist_name": re.split(r",|&", meta.get("artist") or "")[0].strip()}
    if duration:
        for q in ({**base, "album_name": meta.get("album", ""), "duration": round(duration)}, {**base, "duration": round(duration)}):
            try:
                j = get_json("https://lrclib.net/api/get?" + urllib.parse.urlencode(q))
                if (j.get("syncedLyrics") or j.get("plainLyrics")) and lrc_cabe(j, duration):
                    return {"synced": j.get("syncedLyrics"), "plain": j.get("plainLyrics"), "provider": "lrclib"}
            except Exception:
                pass
    try:
        res = get_json("https://lrclib.net/api/search?" + urllib.parse.urlencode(base))
        malas = {(r.get("plainLyrics") or "")[:60] for r in res if not lrc_cabe(r, duration)}
        res = [r for r in res if lrc_cabe(r, duration) and (r.get("plainLyrics") or "")[:60] not in malas - {""}]
        res = [r for r in res if r.get("syncedLyrics")] or res
        if duration: res.sort(key=lambda r: abs((r.get("duration") or 0) - duration))
        if res:
            return {"synced": res[0].get("syncedLyrics"), "plain": res[0].get("plainLyrics"), "provider": "lrclib"}
    except Exception as ex:
        log("lrclib:", ex)
        return {"synced": None, "plain": None, "provider": None, "error": True}   # pasajero: no se guarda
    return {"synced": None, "plain": None, "provider": None}


def lrclib_guardada(key, meta, duration):
    """LRCLIB con caché en disco (<key>.lrc.json, ~14 KB): una letra encontrada se guarda para siempre; «no hay»
    vale una semana (pueden subirla después); un error de red no se guarda."""
    path = os.path.join(CACHE, key + ".lrc.json")
    try:
        with open(path) as f:
            r = json.load(f)
        if r.get("provider") or time.time() - os.path.getmtime(path) < NOTFOUND_TTL:
            return r
    except (OSError, ValueError):
        pass
    r = lrclib(meta, duration)
    if r.pop("error", False):
        return r
    try:
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(r, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass
    return r


def set_lyrics(key, lyr, v):
    """Pone la letra si no hay una mejor (la de Apple, v2, no la pisa LRCLIB)."""
    with S.lock:
        e = S.extra.setdefault(key, {})
        if e.get("lyrics_v", 0) <= v:
            e["lyrics"] = lyr; e["lyrics_v"] = v


def first_lyrics(key, meta, sid, duration):
    """Letra inicial: la de Apple si ya está guardada; si no, LRCLIB (no es Apple). La de Apple la pide
    lyrics_watch cuando la pista lleva un rato sonando."""
    am = apple_ttml(sid)
    if am:
        set_lyrics(key, am, 2)
    else:
        set_lyrics(key, lrclib_guardada(key, meta, duration), 1)
    with S.lock: lyr = S.extra.get(key, {}).get("lyrics") or {}
    kind = (f"Apple ({lyr['timing']})" if lyr.get("apple") else
            "LRCLIB sincronizada" if lyr.get("synced") else "texto" if lyr.get("plain") else "no")
    log("letra:", meta["title"], "|", kind)


_transient = {}                 # pista → hora desde la que se puede volver a buscar en Apple (error pasajero)


def enrich(key, meta, length):
    p = os.path.join(CACHE, key + ".am.json")
    ex = read_am(p)
    fallo = None
    if ex is None and AM and time.time() >= _transient.get(key, 0):
        if not length and S.source == "avb":
            # por el puente la duración llega ~2 s después del título: con ella se elige la versión correcta
            end = time.time() + 5
            while time.time() < end and not length:
                time.sleep(0.25)
                with S.lock:
                    if S.key != key: return
                    length = S.duration
        try:
            ex = apple_song(meta, length) or {}
            save_am(p, ex)                                   # en cuanto se sabe (también «no encontrada»)
        except Exception as e:
            log("búsqueda Apple (pasajero, no se guarda; reintento en ≥ 1 h):", e)
            _transient[key] = time.time() + TRANSIENT_WAIT
            ex, fallo = {}, "error pasajero"
    ex = dict(ex or {})
    if ex.get("song_id") and "explicit" not in ex and AM and cooldown_left() <= 0:   # cachés de antes de la «E»
        try:
            d = AM.api("songs/" + ex["song_id"], AM.get_token(), STOREFRONT)
            ex["explicit"] = d["data"][0]["attributes"].get("contentRating") == "explicit"
            save_am(p, ex)
        except Exception as e:
            log("explícita:", e)
    with S.lock:
        S.extra[key] = dict(ex, **{k: v for k, v in S.extra.get(key, {}).items() if k in ("lyrics", "lyrics_v")})
        current = S.key == key
    sid = ex.get("song_id")
    threading.Thread(target=first_lyrics, args=(key, meta, sid, ex.get("duration") or length), daemon=True).start()
    if not current:
        return                                                # ya cambió: la portada de esta no hace falta
    apple_art(ex)                                             # portada primero: es lo que más se nota
    with S.lock: S.extra[key].update(cover=ex.get("cover"), video=ex.get("video"))
    log("listo:", meta["title"], "| canción Apple:", sid or fallo or "no encontrada", "| animada:", "sí" if ex.get("video") else "no")


# Un solo trabajador para el catálogo: solo cuenta la pista más reciente; las que se saltan antes de ~3 s
# no piden nada. Si ya está en caché (.am.json) va sin esperar.
_job = {"next": None}
_job_cv = threading.Condition()


def want_enrich(key, meta, length):
    with _job_cv:
        _job["next"] = (key, meta, length, time.time())
        _job_cv.notify()


def enrich_worker():
    while True:
        with _job_cv:
            while not _job["next"]:
                _job_cv.wait()
            key, meta, length, at = _job["next"]
            cached = read_am(os.path.join(CACHE, key + ".am.json")) is not None
            wait = 0 if cached else at + DEBOUNCE - time.time()
            if wait > 0:
                _job_cv.wait(wait)                   # puede llegar otra pista mientras tanto
                continue
            _job["next"] = None
        with S.lock:
            if S.key != key: continue
            length = length or S.duration
        try:
            enrich(key, meta, length)
        except Exception as e:
            log("enrich:", e)
            threading.Thread(target=first_lyrics, args=(key, meta, None, length), daemon=True).start()


# ---------------- caché: tope en PC1, la TV guarda lo que muestra ----------------
# Portadas y videos llevan en la URL de dónde salieron (álbum / iPhone): el mismo URL siempre es el mismo archivo, así
# que el Brave de la sala lo guarda en su disco un año y no lo vuelve a pedir por el túnel.
GUARDAR_EN_TV = "public, max-age=31536000, immutable"
CANVAS = getattr(AM, "CACHE_DIR", None) or os.path.expanduser("~/.cache/maclock/canvas")
CACHE_MAX_MB = float(os.environ.get("AHORA_CACHE_MAX_MB", "300"))
# solo lo que es de ahora-suena: portadas del iPhone, letras de LRCLIB y videos a la medida de la TV
# (am-<álbum>-<lado>.mp4). Los videos de 1080 de MacLock (am-<álbum>.mp4), las portadas de Apple (compartidas) y
# los .am.json (pocos KB; evitan volver a buscar en Apple) no se tocan.
PODABLE = [(CACHE, r"[0-9a-f]{16}\.(pict|lrc\.json)"), (CANVAS, r"am-\d+-\d+\.mp4")]


def usado(path):
    """Marca un archivo como usado (la poda borra primero lo que lleva más tiempo sin usarse). Como mucho 1 vez al día."""
    try:
        if time.time() - os.path.getmtime(path) > 86400:
            os.utime(path)
    except OSError:
        pass


def podar(reglas, max_bytes, proteger=()):
    """Borra lo que lleva más tiempo sin usarse hasta que lo de `reglas` [(carpeta, regex)] quepa en `max_bytes`.
    Nunca borra lo de `proteger`. Devuelve cuántos borró."""
    archivos = []
    for d, rx in reglas:
        try:
            nombres = os.listdir(d)
        except OSError:
            continue
        for n in nombres:
            if re.fullmatch(rx, n):
                p = os.path.join(d, n)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                archivos.append((st.st_mtime, st.st_size, p))
    total = sum(a[1] for a in archivos)
    borrados = 0
    for _, size, p in sorted(archivos):
        if total <= max_bytes:
            break
        if p in proteger:
            continue
        try:
            os.remove(p)
            total -= size; borrados += 1
        except OSError:
            pass
    return borrados


def poda_periodica():
    while True:
        with S.lock:
            k, ex = S.key, dict(S.extra.get(S.key, {}))
        proteger = {ex.get("video"), ex.get("cover")}
        if k:
            proteger |= {os.path.join(CACHE, k + ".pict"), os.path.join(CACHE, k + ".lrc.json")}
        n = podar(PODABLE, CACHE_MAX_MB * 1e6, proteger)
        if n:
            log(f"caché: {n} archivos viejos borrados (tope {CACHE_MAX_MB:g} MB)")
        time.sleep(3600)


# ---------------- HTTP ----------------
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
        ".woff2": "font/woff2", ".png": "image/png", ".txt": "text/plain; charset=utf-8"}


def rango(cabecera, size):
    """Cabecera Range → None (archivo entero), (inicio, fin) inclusivos, o False (no se puede servir: 416)."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", cabecera or "")
    if not m or not (m.group(1) or m.group(2)):
        return None if not m else False
    if m.group(1):
        start = int(m.group(1))
        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    else:                                         # sufijo: los últimos N bytes
        n = int(m.group(2))
        if n == 0:
            return False
        start, end = max(0, size - n), size - 1
    return (start, end) if start <= end else False


class H(BaseHTTPRequestHandler):
    # HTTP/1.1: la TV pide /status y /ritmo varias veces por segundo por el túnel SSH; con 1.0 cada petición era
    # una conexión TCP (y un canal SSH) nueva. Todas las respuestas llevan Content-Length.
    protocol_version = "HTTP/1.1"
    timeout = 60                                  # conexión inactiva: se cierra (no deja hilos colgados)

    def log_message(self, *a): pass

    def send(self, code, body, ctype="application/json", cache="no-store", extra=None):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str): body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True          # el navegador cortó la conexión

    def send_file(self, path, ctype, cache="max-age=86400"):
        """Con soporte de Range (el <video> en bucle pide trozos). Se manda por partes: no carga el video a RAM."""
        try:
            f = open(path, "rb")
        except OSError:
            return self.send(404, b"", "text/plain")
        with f:
            size = os.fstat(f.fileno()).st_size
            r = rango(self.headers.get("Range"), size)
            if r is False:
                return self.send(416, b"", "text/plain", extra={"Content-Range": f"bytes */{size}"})
            start, end = r or (0, size - 1)
            self.send_response(206 if r else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Cache-Control", cache)
            self.send_header("Accept-Ranges", "bytes")
            if r:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            f.seek(start)
            falta = end - start + 1
            try:
                while falta > 0:
                    trozo = f.read(min(65536, falta))
                    if not trozo:
                        break
                    self.wfile.write(trozo)
                    falta -= len(trozo)
                if falta:
                    self.close_connection = True   # el archivo se acortó: la longitud anunciada ya no cuadra
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True       # el navegador cortó la descarga a propósito

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        key = (q.get("id") or [""])[0]
        ok_key = re.fullmatch(r"[0-9a-f]{16}", key)
        with S.lock: ex = dict(S.extra.get(key, {})) if ok_key else {}
        if u.path == "/status":
            return self.send(200, S.snapshot())
        if u.path == "/pedidos/siguiente":          # el atajo «Pedido de Claude» del iPhone: entrega uno
            p, quedan = ahora_pedidos.siguiente()
            if p: log(f'pedido entregado al iPhone: {p["titulo"]} — {p["artista"]} (quedan {quedan})')
            return self.send(200, ahora_pedidos.para_atajo(p, quedan))
        if u.path == "/pedidos":                    # solo mirar (no entrega nada)
            return self.send(200, {"pendientes": ahora_pedidos.pendientes()})
        if u.path == "/cover":
            if not ok_key: return self.send(404, b"", "text/plain")
            cache = GUARDAR_EN_TV if (q.get("s") or [""])[0] else "max-age=86400"   # s = de dónde salió (versión)
            if ex.get("cover") and os.path.exists(ex["cover"]): return self.send_file(ex["cover"], "image/jpeg", cache)
            pict = os.path.join(CACHE, key + ".pict")
            if os.path.exists(pict):
                usado(pict)
                with open(pict, "rb") as f:
                    data = f.read()
                return self.send(200, data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg", cache)
            return self.send(404, b"", "text/plain")
        if u.path == "/motion":
            if ex.get("video") and os.path.exists(ex["video"]):
                usado(ex["video"])
                a = (q.get("a") or [""])[0]
                return self.send_file(ex["video"], "video/mp4",
                                      GUARDAR_EN_TV if a and a != "None" else "max-age=86400")
            return self.send(404, b"", "text/plain")
        if u.path == "/ritmo":
            if not ritmo_on(): return self.send(200, {"ok": False, "n": 0, "f": []})
            desde = (urllib.parse.parse_qs(u.query).get("desde") or ["0"])[0]
            return self.send(200, ritmo_get(desde if desde.isdigit() else 0))
        if u.path == "/lyrics":
            if not ok_key or "lyrics" not in ex: return self.send(202, {"pending": True})
            return self.send(200, ex["lyrics"] or {})
        path = "/index.html" if u.path in ("/", "/sala") else u.path
        f = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
        if f.startswith(WEB + os.sep) and os.path.isfile(f):
            with open(f, "rb") as fh:
                data = fh.read()
            return self.send(200, data, MIME.get(os.path.splitext(f)[1], "application/octet-stream"),
                             "max-age=3600" if "/fonts/" in f else "no-cache")
        self.send(404, b"no", "text/plain")


    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path != "/ritmo":
            return self.send(404, b"no", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 <= n <= 1024:                    # con conexión persistente hay que leer el cuerpo entero
            self.close_connection = True
            return self.send(413, {"error": "cuerpo demasiado grande"})
        v = self.rfile.read(n).decode("latin-1").strip().lower() if n else ""
        if v not in ("on", "off"):
            return self.send(400, {"error": "manda on u off"})
        if v == "off":
            open(RITMO_APAGADO, "w").close()
        elif os.path.exists(RITMO_APAGADO):
            os.remove(RITMO_APAGADO)
        log("orbes al ritmo:", "prendido" if ritmo_on() else "apagado")
        return self.send(200, {"ritmo": ritmo_on()})


def lyrics_watch():
    """Letra de Apple de la canción actual: se pide (want/<songId>) UNA vez, cuando lleva ~10 s sonando, y si no
    llega (Brave cerrado, página sin recargar…) se reintenta como máximo 3 veces (15 s → 60 s → 300 s), solo
    mientras suena y sin pausa compartida. En cuanto llega, reemplaza la de LRCLIB."""
    asked = {}                       # songId → {"n": reintentos, "at": último pedido, "next": siguiente}
    skip = set()                     # TTML guardado pero sin tiempos: no hay nada mejor que pedir
    played, last_k = 0, None
    while True:
        time.sleep(1)
        with S.lock:
            k = S.key; ex = S.extra.get(k, {})
            sid, v = ex.get("song_id"), ex.get("lyrics_v", 0)
            playing = S.active and not S.paused
        if k != last_k:
            played, last_k = 0, k
            if len(asked) > 200:                      # memoria acotada: lo pedido hace más de 1 h ya no cuenta
                for s_ in [s_ for s_, a_ in asked.items() if time.time() - a_["at"] > 3600]:
                    del asked[s_]
        if playing:
            played += 1
        if not (k and sid) or v >= 2 or sid in skip:
            continue
        d = os.path.join(AM_STATE, "lyrics")
        if os.path.exists(os.path.join(d, f"{sid}.ttml")):
            lyr = apple_ttml(sid)
            if lyr:
                set_lyrics(k, lyr, 2)
                log("letra de Apple:", sid, lyr["timing"])
            else:
                skip.add(sid)
            continue
        if none_fresh(os.path.join(d, f"{sid}.none")):
            continue
        if not playing or played < LYR_AFTER or cooldown_left() > 0:
            continue
        now = time.time()
        a = asked.get(sid)
        if a and now - a["at"] > 3600:
            a = None                                  # la misma canción otra vez, 1 h después: de nuevo
        want = os.path.join(AM_STATE, "want", sid)
        if a is None:
            asked[sid] = {"n": 0, "at": now, "next": now + LYR_RETRY[0]}
        elif a["n"] < len(LYR_RETRY) and now >= a["next"]:
            if os.path.exists(want):                  # nadie lo recogió (Brave cerrado): no cuenta como intento
                a["next"] = now + LYR_RETRY[0]
                continue
            a["n"] += 1; a["at"] = now
            a["next"] = now + (LYR_RETRY[a["n"]] if a["n"] < len(LYR_RETRY) else float("inf"))
            log("letra de Apple: reintento", a["n"], "de", len(LYR_RETRY), sid)
        else:
            continue
        try:
            os.makedirs(os.path.dirname(want), exist_ok=True)
            open(want, "w").close()                   # el host lo toma, lo filtra y lo borra
        except OSError:
            pass


# ---------------- apagado automático de la sala ----------------
APAGAR_MIN = float(os.environ.get("AHORA_SALA_APAGAR_MIN", "10"))   # 0 = nunca


def sala_arriba():
    host = os.environ.get("AHORA_SALA_IP", "")
    if not host:
        return False
    try:
        with socket.create_connection((host, int(os.environ.get("AHORA_SALA_PORT", "22"))), timeout=1.5):
            return True
    except OSError:
        return False


def apagar_sala():
    """Apaga la PC de la sala desde su sesión gráfica (por SSH, systemctl poweroff pide contraseña; la sesión
    de MATE puede apagar sin preguntar). Al elegir la bocina, ahora_despertar la vuelve a encender por red."""
    cmd = ("export DISPLAY=:0 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus; "
           "dbus-send --session --print-reply --dest=org.gnome.SessionManager /org/gnome/SessionManager "
           "org.gnome.SessionManager.RequestShutdown >/dev/null")
    r = subprocess.run(["ssh", "-F", os.environ.get("AHORA_SSH_CONFIG", ""), "-o", "BatchMode=yes",
                        "-o", "ConnectTimeout=5", os.environ.get("AHORA_SALA_HOST", ""), cmd],
                       capture_output=True, text=True, timeout=20)
    return r.returncode == 0, r.stderr.strip()[:160]


def sala_auto_apagado():
    """Si la sala lleva AHORA_SALA_APAGAR_MIN minutos encendida sin música, se apaga (silencio y consumo). Se
    cuenta desde lo último que pasó: música sonando o la sala recién encendida."""
    if APAGAR_MIN <= 0 or not (os.environ.get("AHORA_SALA_HOST") and os.environ.get("AHORA_SSH_CONFIG")):
        return
    ultimo, arriba_antes = time.time(), False
    while True:
        time.sleep(30)
        arriba = sala_arriba()
        with S.lock:
            sonando = S.active and not S.paused
        if sonando or (arriba and not arriba_antes):
            ultimo = time.time()
        arriba_antes = arriba
        if arriba and time.time() - ultimo >= APAGAR_MIN * 60:
            ok, err = apagar_sala()
            log(f"sala: {APAGAR_MIN:g} min sin música → apagada" if ok else f"sala: no se pudo apagar ({err})")
            if ok and os.environ.get("AHORA_TV_APAGAR", "0") == "1":
                try:
                    import ahora_tv
                    log("TV: apagada" if ahora_tv.apagar_tv() else "TV: no se pudo apagar (¿sin vincular?)")
                except Exception as e:
                    log("TV: no se pudo apagar:", repr(e))
            ultimo, arriba_antes = time.time(), False


def main():
    log("applemusic-puente:", "ok" if AM and AL else "sin módulos (solo LRCLIB y portada del iPhone)")
    if AV_URL:
        av_refrescar_en_hilo()                    # la IP del Yamaha por mDNS, sin frenar el arranque
    threading.Thread(target=enrich_worker, daemon=True).start()
    threading.Thread(target=poll_mpris, daemon=True).start()
    threading.Thread(target=lyrics_watch, daemon=True).start()
    threading.Thread(target=sala_auto_apagado, daemon=True).start()
    if CACHE_MAX_MB > 0:
        threading.Thread(target=poda_periodica, daemon=True).start()
    if AV_URL:
        threading.Thread(target=AVV.poll, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    log(f"ahora-suena en http://{HOST}:{PORT}/  (desfase {OFFSET:+.2f} s)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
