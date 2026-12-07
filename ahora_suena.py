#!/usr/bin/env python3
"""Ahora suena: pantalla «Now Playing» para lo que el iPhone manda por AirPlay a esta PC.

Fuente: el MPRIS de shairport-sync (org.mpris.MediaPlayer2.ShairportSync): canción, estado y posición
reales. (La tubería de metadata se quedaba con la canción anterior y en AirPlay 2 no trae la posición.)

Se completa con el catálogo de Apple Music usando lo de MacLock (~/.config/quickshell/MacLock):
  applemusic-motion.py  token público del reproductor web, búsqueda, portada en alta y portada animada
  applemusic-host.py    (extensión de Brave, v1.3) letra palabra por palabra de Apple: se pide dejando
                        want/<songId> y llega como lyrics/<songId>.ttml
  applemusic-lyrics.py  TTML → líneas con tiempos por palabra
Si Apple no tiene letra sincronizada: LRCLIB.

  GET /               pantalla (web/index.html)
  GET /status         estado (JSON)
  GET /cover?id=K     portada (alta de Apple, o la que mandó el iPhone)
  GET /motion?id=K    portada animada (mp4 en bucle) si el álbum la tiene
  GET /lyrics?id=K    {"apple": [...], "timing": "Word"|"Line"} o {"synced", "plain"} (LRCLIB)

Variables: AHORA_HOST/AHORA_PORT (127.0.0.1:8780), AHORA_OFFSET (s que se suman a la posición:
negativo = el audio llega tarde a la sala, p. ej. por el SSH), AHORA_STOREFRONT (us), AHORA_AIRPLAY_NAME
(se muestra en la pantalla de espera). Los valores propios van en ahora.env (ver ahora.env.example).
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("AHORA_HOST", "127.0.0.1")
PORT = int(os.environ.get("AHORA_PORT", "8780"))
OFFSET = float(os.environ.get("AHORA_OFFSET", "-0.5"))          # AirPlay: el audio va por SSH a la sala
OFFSET_BT = float(os.environ.get("AHORA_OFFSET_BT", "-0.2"))    # Bluetooth: el audio ya está en la sala
BT_URL = os.environ.get("AHORA_BT_URL", "http://127.0.0.1:8790/bt")
# receptor Yamaha (AirPlay 1 certificado: con él el iPhone ofrece SharePlay); su API da canción y play/pausa, no el
# tiempo: la posición se cuenta desde que cambia la canción. Vacío = no se consulta.
AV_URL = os.environ.get("AHORA_AV_URL", "")
OFFSET_AV = float(os.environ.get("AHORA_OFFSET_AV", "-2.0"))    # búfer de AirPlay 1 en el receptor (~2 s)
# puente AirPlay hacia el Yamaha (ahora_av_bridge.py): da la posición real a partir de la sincronía RTP
BRIDGE_URL = os.environ.get("AHORA_BRIDGE_URL", "http://127.0.0.1:8791/status")
OFFSET_AVB = float(os.environ.get("AHORA_OFFSET_AVB", "0"))
STOREFRONT = os.environ.get("AHORA_STOREFRONT", "us")
AIRPLAY_NAME = os.environ.get("AHORA_AIRPLAY_NAME", "")
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
CACHE = os.path.expanduser("~/.cache/ahora-suena")
MACLOCK = os.path.expanduser("~/.config/quickshell/MacLock")
AM_STATE = os.path.expanduser("~/.cache/maclock/applemusic")
os.makedirs(CACHE, exist_ok=True)
UA = {"User-Agent": "ahora-suena (uso personal)"}
MPRIS = ["org.mpris.MediaPlayer2.ShairportSync", "/org/mpris/MediaPlayer2"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_module(name, file):
    try:
        spec = importlib.util.spec_from_file_location(name, os.path.join(MACLOCK, file))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    except Exception as ex:
        log("no pude cargar", file, ex)
        return None


AM = load_module("am_motion", "applemusic-motion.py")
AL = load_module("am_lyrics", "applemusic-lyrics.py")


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
                "pos": round(max(0.0, self.now_pos() + {"bt": OFFSET_BT, "av": OFFSET_AV, "avb": OFFSET_AVB}.get(self.source, OFFSET)), 3),
                "source": self.source,
                "duration": ex.get("duration") or self.duration or 0,
                "has_cover": bool(k) and (bool(ex.get("cover")) or os.path.exists(os.path.join(CACHE, k + ".pict"))),
                # con el álbum: si la canción se corrige a otra versión cambia la URL y la TV no usa la portada guardada
                "cover_src": f"apple-{ex.get('album_id')}" if ex.get("cover") else ("iphone" if k and os.path.exists(os.path.join(CACHE, k + ".pict")) else None),
                "motion": f"/motion?id={k}&a={ex.get('album_id')}" if ex.get("video") else None,
                "lyrics_ready": "lyrics" in ex,
                "lyrics_v": ex.get("lyrics_v", 0),
                "airplay_name": AIRPLAY_NAME,
                "server_time": time.time(),
            }


S = State()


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
    return "avb", meta, "Playing" if j.get("playing") else "Paused", j["pos"], j.get("duration") or 0, ""


def av_get():
    """Lo que el iPhone manda por AirPlay al Yamaha (API YNC); None si no está sonando ahí."""
    if not AV_URL or time.time() < AVC.fail_until:
        return None
    body = b'<YAMAHA_AV cmd="GET"><AirPlay><Play_Info>GetParam</Play_Info></AirPlay></YAMAHA_AV>'
    try:
        req = urllib.request.Request(AV_URL, data=body, headers={"Content-Type": "text/xml"})
        x = urllib.request.urlopen(req, timeout=1.5).read().decode("utf-8", "replace")
    except Exception:
        AVC.fail_until = time.time() + 10            # apagado o fuera de la red: no insistir cada medio segundo
        return None
    g = {k: (r.search(x).group(1).strip() if r.search(x) else "") for k, r in _AV_RE.items()}
    if g["Feature_Availability"] != "Ready" or g["Playback_Info"] not in ("Play", "Pause") or not g["Song"]:
        return None
    unesc = lambda t: t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'")
    meta = {"title": unesc(g["Song"]), "artist": unesc(g["Artist"]), "album": unesc(g["Album"])}
    playing = g["Playback_Info"] == "Play"
    AVC.update(track_key(meta), playing)
    return "av", meta, "Playing" if playing else "Paused", AVC.pos(), 0, ""


def read_source():
    """(fuente, meta, estado, posición, duración, portada) — manda lo que esté sonando, en este orden:
    Bluetooth de la sala (SharePlay), AirPlay a la PC (MPRIS de shairport-sync), AirPlay al Yamaha (SharePlay):
    primero por el puente (posición real), si no directo (posición estimada)."""
    b = bt_get()
    if b:
        meta = {"title": b["title"], "artist": b.get("artist", ""), "album": b.get("album", "")}
        return "bt", meta, "Playing" if b["status"] == "playing" else "Paused", b.get("position", 0), b.get("duration", 0), ""
    p = mpris_get()
    if not p or p.get("PlaybackStatus") not in ("Playing", "Paused"):
        a = bridge_get() or av_get()
        if a:
            return a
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
        if r:
            src, meta, status, pos, length, art = r
            with S.lock:
                if meta["title"] and meta["artist"]:
                    k = track_key(meta)
                    if k != S.key:
                        log(f"pista ({src}):", meta["artist"], "—", meta["title"])
                        S.key, S.meta = k, meta
                        S.duration = 0.0
                        threading.Thread(target=enrich, args=(k, dict(meta), length), daemon=True).start()
                    if src != S.source: log("fuente:", src); S.source = src
                    if 0 < length < 3600: S.duration = length
                    S.active = status in ("Playing", "Paused")
                    S.paused = status != "Playing"
                    S.pos, S.pos_at = pos, now
                    last_seen = now
                    if art.startswith("file://"):
                        save_pict(k, urllib.parse.unquote(art[7:]))
                elif status == "Stopped" or now - last_seen > 30:
                    S.active = False
        else:
            with S.lock:
                S.active = False
        time.sleep(0.5)


_pict_done = set()


def save_pict(key, path):
    """La portada que mandó el iPhone (respaldo si Apple no da la buena). Con S.lock tomado."""
    if key in _pict_done or not os.path.isfile(path):
        return
    try:
        shutil.copyfile(path, os.path.join(CACHE, key + ".pict"))
        _pict_done.add(key)
    except OSError:
        pass


# ---------------- catálogo de Apple (MacLock) ----------------
def norm(s):
    return AM.norm(s) if AM else (s or "").lower()


def apple_song(meta, length):
    """La canción en el catálogo de Apple: {"song_id", "album_id", "duration"} o None."""
    if not AM:
        return None
    token = AM.get_token()
    if not token:
        return None
    title, artist, album = meta["title"], meta["artist"], meta.get("album", "")
    first = re.split(r",|&| x | feat\.? ", artist, flags=re.I)[0].strip()
    best, best_score = None, -1e9
    for term in (f"{artist} {title}", f"{first} {title}", title):
        try:
            d = AM.api("search?types=songs&limit=25&term=" + urllib.parse.quote(term), token, STOREFRONT)
        except Exception as ex:
            log("búsqueda Apple:", ex); return None
        for s in d.get("results", {}).get("songs", {}).get("data", []):
            a = s.get("attributes", {})
            if not AM.same_track(first, title, a.get("artistName", ""), a.get("name", "")):
                continue
            score = (3 if norm(a.get("name")) == norm(title) else 0) + (5 if album and norm(a.get("albumName")) == norm(album) else 0)
            if length:
                score -= abs(a.get("durationInMillis", 0) / 1000 - length) / 5
            if score > best_score:
                m = re.search(r"/album/[^/]+/(\d+)", a.get("url", ""))
                best, best_score = {"song_id": s.get("id"), "album_id": m.group(1) if m else None,
                                    "duration": a.get("durationInMillis", 0) / 1000,
                                    "explicit": a.get("contentRating") == "explicit"}, score
        if best and best_score >= 3:
            break
    return best


def apple_art(ex):
    """Portada en alta y animada del álbum (mismos archivos en caché que MacLock)."""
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
        ex["video"] = AM.fetch_video(ex["album_id"], meta.get("video"))
    except Exception as e:
        log("portada animada:", e)


def apple_lyrics(song_id, wait=20):
    """Pide la letra de Apple a la extensión de Brave (MacLock) y espera el TTML."""
    if not (AL and song_id):
        return None
    d = os.path.join(AM_STATE, "lyrics")
    ttml, none = os.path.join(d, f"{song_id}.ttml"), os.path.join(d, f"{song_id}.none")
    if not os.path.exists(ttml) and not os.path.exists(none):
        want = os.path.join(AM_STATE, "want")
        os.makedirs(want, exist_ok=True)
        end = time.time() + wait
        while time.time() < end and not os.path.exists(ttml) and not os.path.exists(none):
            open(os.path.join(want, song_id), "w").close()   # el host lo toma y lo borra; se repite por si Brave tarda
            for _ in range(16):
                if os.path.exists(ttml) or os.path.exists(none): break
                time.sleep(0.25)
    if not os.path.exists(ttml):
        return None
    try:
        return AL.parse(ttml)
    except Exception as ex:
        log("TTML:", ex); return None


def get_json(url, timeout=8):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout))


def lrclib(meta, duration):
    base = {"track_name": meta.get("title", ""), "artist_name": re.split(r",|&", meta.get("artist") or "")[0].strip()}
    if duration:
        for q in ({**base, "album_name": meta.get("album", ""), "duration": round(duration)}, {**base, "duration": round(duration)}):
            try:
                j = get_json("https://lrclib.net/api/get?" + urllib.parse.urlencode(q))
                if j.get("syncedLyrics") or j.get("plainLyrics"):
                    return {"synced": j.get("syncedLyrics"), "plain": j.get("plainLyrics"), "provider": "lrclib"}
            except Exception:
                pass
    try:
        res = get_json("https://lrclib.net/api/search?" + urllib.parse.urlencode(base))
        res = [r for r in res if r.get("syncedLyrics")] or res
        if duration: res.sort(key=lambda r: abs((r.get("duration") or 0) - duration))
        if res:
            return {"synced": res[0].get("syncedLyrics"), "plain": res[0].get("plainLyrics"), "provider": "lrclib"}
    except Exception as ex:
        log("lrclib:", ex)
    return {"synced": None, "plain": None, "provider": None}


def enrich(key, meta, length):
    p = os.path.join(CACHE, key + ".am.json")
    try:
        ex = json.load(open(p))
    except (OSError, ValueError):
        if not length and S.source == "avb":
            # por el puente la duración llega ~2 s después del título: con ella se elige la versión correcta
            end = time.time() + 5
            while time.time() < end and not length:
                time.sleep(0.25)
                with S.lock:
                    if S.key != key: return
                    length = S.duration
        ex = apple_song(meta, length) or {}
    if ex.get("song_id") and "explicit" not in ex and AM:          # cachés de antes de la etiqueta «E»
        try:
            d = AM.api("songs/" + ex["song_id"], AM.get_token(), STOREFRONT)
            ex["explicit"] = d["data"][0]["attributes"].get("contentRating") == "explicit"
        except Exception as e:
            log("explícita:", e)
    with S.lock: S.extra[key] = dict(ex, **{k: v for k, v in S.extra.get(key, {}).items() if k == "lyrics"})
    apple_art(ex)                                             # portada primero: es lo que más se nota
    with S.lock: S.extra[key].update(cover=ex.get("cover"), video=ex.get("video"))
    # LRCLIB primero (rápido); si luego llega la de Apple (palabra por palabra), la reemplaza: la página
    # ve cambiar lyrics_v y la vuelve a pedir
    sid = ex.get("song_id")
    ttml = sid and os.path.exists(os.path.join(AM_STATE, "lyrics", f"{sid}.ttml"))
    lyr = None if ttml else lrclib(meta, ex.get("duration") or length)
    if lyr:
        with S.lock: S.extra[key]["lyrics"] = lyr; S.extra[key]["lyrics_v"] = 1
    am = apple_lyrics(sid)
    if am and am.get("apple"):
        lyr = am
        with S.lock: S.extra[key]["lyrics"] = lyr; S.extra[key]["lyrics_v"] = 2
    elif not lyr:
        lyr = lrclib(meta, ex.get("duration") or length)
        with S.lock: S.extra[key]["lyrics"] = lyr; S.extra[key]["lyrics_v"] = 1
    try:
        json.dump({k: ex.get(k) for k in ("song_id", "album_id", "duration", "explicit")}, open(p, "w"))
    except OSError:
        pass
    kind = (f"Apple ({lyr['timing']})" if lyr.get("apple") else
            "LRCLIB sincronizada" if lyr.get("synced") else "texto" if lyr.get("plain") else "no")
    log("listo:", meta["title"], "| canción Apple:", ex.get("song_id") or "no encontrada", "| letra:", kind,
        "| animada:", "sí" if ex.get("video") else "no")


# ---------------- HTTP ----------------
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
        ".woff2": "font/woff2", ".png": "image/png", ".txt": "text/plain; charset=utf-8"}


class H(BaseHTTPRequestHandler):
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
            pass                                  # Firefox corta descargas del video a propósito (Range)

    def send_file(self, path, ctype):
        """Con soporte de Range (Firefox lo usa para el video en bucle)."""
        size = os.path.getsize(path)
        rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        start, end = 0, size - 1
        if rng and (rng.group(1) or rng.group(2)):
            if rng.group(1): start = int(rng.group(1)); end = int(rng.group(2)) if rng.group(2) else size - 1
            else: start = size - int(rng.group(2))
            end = min(end, size - 1)
        with open(path, "rb") as f:
            f.seek(start); data = f.read(end - start + 1)
        if rng:
            return self.send(206, data, ctype, "max-age=86400",
                             {"Content-Range": f"bytes {start}-{end}/{size}", "Accept-Ranges": "bytes"})
        self.send(200, data, ctype, "max-age=86400", {"Accept-Ranges": "bytes"})

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        key = (urllib.parse.parse_qs(u.query).get("id") or [""])[0]
        ok_key = re.fullmatch(r"[0-9a-f]{16}", key)
        with S.lock: ex = dict(S.extra.get(key, {})) if ok_key else {}
        if u.path == "/status":
            return self.send(200, S.snapshot())
        if u.path == "/cover":
            if not ok_key: return self.send(404, b"", "text/plain")
            if ex.get("cover") and os.path.exists(ex["cover"]): return self.send_file(ex["cover"], "image/jpeg")
            pict = os.path.join(CACHE, key + ".pict")
            if os.path.exists(pict):
                data = open(pict, "rb").read()
                return self.send(200, data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
            return self.send(404, b"", "text/plain")
        if u.path == "/motion":
            if ex.get("video") and os.path.exists(ex["video"]): return self.send_file(ex["video"], "video/mp4")
            return self.send(404, b"", "text/plain")
        if u.path == "/lyrics":
            if not ok_key or "lyrics" not in ex: return self.send(202, {"pending": True})
            return self.send(200, ex["lyrics"] or {})
        path = "/index.html" if u.path in ("/", "/sala") else u.path
        f = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
        if f.startswith(WEB + os.sep) and os.path.isfile(f):
            return self.send(200, open(f, "rb").read(), MIME.get(os.path.splitext(f)[1], "application/octet-stream"),
                             "max-age=3600" if "/fonts/" in f else "no-cache")
        self.send(404, b"no", "text/plain")


def lyrics_watch():
    """Si la letra de Apple no llegó a tiempo (Brave cerrado, página sin recargar…), seguir pidiéndola para la
    canción actual cada 15 s y cambiarla en cuanto llegue."""
    asked = {}
    while True:
        time.sleep(1)
        with S.lock:
            k = S.key; ex = S.extra.get(k, {})
            sid, v = ex.get("song_id"), ex.get("lyrics_v", 0)
        if not (k and sid) or v >= 2 or "lyrics" not in ex:
            continue
        d = os.path.join(AM_STATE, "lyrics")
        ttml, none = os.path.join(d, f"{sid}.ttml"), os.path.join(d, f"{sid}.none")
        if os.path.exists(ttml):
            try:
                lyr = AL.parse(ttml) if AL else None
            except Exception:
                lyr = None
            if lyr and lyr.get("apple"):
                with S.lock:
                    if S.key == k: S.extra[k]["lyrics"] = lyr; S.extra[k]["lyrics_v"] = 2
                log("letra de Apple (tarde):", sid, lyr["timing"])
            asked[sid] = float("inf")
        elif not os.path.exists(none) and time.time() - asked.get(sid, 0) > 15:
            asked[sid] = time.time()
            want = os.path.join(AM_STATE, "want"); os.makedirs(want, exist_ok=True)
            open(os.path.join(want, sid), "w").close()


def main():
    log("MacLock:", "ok" if AM and AL else "sin módulos (solo LRCLIB y portada del iPhone)")
    threading.Thread(target=poll_mpris, daemon=True).start()
    threading.Thread(target=lyrics_watch, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    log(f"ahora-suena en http://{HOST}:{PORT}/  (desfase {OFFSET:+.2f} s)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
