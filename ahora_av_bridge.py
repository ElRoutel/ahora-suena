#!/usr/bin/env python3
"""Puente AirPlay 1 hacia el Yamaha que sí da el tiempo.

El Yamaha (RX-V477) es AirPlay 1 certificado: con él el iPhone ofrece SharePlay, pero su API no reporta la posición.
Este puente se anuncia por mDNS como otra bocina con los mismos datos que el Yamaha y reenvía TODO lo que manda el
iPhone (RTSP por TCP; audio, control y tiempo por UDP) al Yamaha, sin tocar el audio. La autenticación (auth-setup)
la contesta el propio Yamaha, así que el iPhone sigue viendo un receptor certificado y conserva SharePlay.

De paso lee lo que en AirPlay 1 va en claro:
  - SET_PARAMETER `progress: inicio/actual/fin` (marcas RTP de la canción) y la metadata DMAP (título, artista...),
  - los paquetes de sincronía (control, cada ~1 s): marca RTP que está sonando en ese instante,
  - FLUSH (pausa / adelantar) y TEARDOWN.
Posición = (RTP sonando - inicio) / 44100. La sirve en JSON en http://127.0.0.1:8791/status para ahora_suena.py.

El audio va cifrado (MFi-SAP, no se puede abrir), pero el tamaño de cada paquete sigue a la música: ahora_ritmo.py lo
convierte en nivel/golpe ~31 veces por segundo, DESPUÉS de reenviar cada paquete. /ritmo?desde=N da los cuadros con
`en` = segundos hasta que suenan (marca RTP del cuadro − RTP que suena ahora). AHORA_RITMO=0 lo apaga.
"""
import asyncio
import json
import os
import re
import signal
import socket
import struct
import subprocess
import time

try:                    # encendido automático de la sala (TV, AV, PC); si falta o falla, el relé sigue igual
    import ahora_despertar
except Exception as e:  # pragma: no cover
    ahora_despertar = None
    print("sin ahora_despertar:", e, flush=True)

try:                    # ritmo (tamaño de los paquetes de audio) para los orbes; si falta o falla, el relé sigue igual
    import ahora_ritmo
except Exception as e:  # pragma: no cover
    ahora_ritmo = None
    print("sin ahora_ritmo:", e, flush=True)

# IP del Yamaha de respaldo (ahora.env). La de verdad se busca por mDNS (su anuncio AirPlay): el AV puede perder el
# DHCP y cambiar de IP (169.254.x). Se vuelve a buscar cada vez que la conexión con él falla.
AV_HOST = os.environ.get("AHORA_AV_HOST", "")
AV_PORT = int(os.environ.get("AHORA_AV_RTSP_PORT", "1024"))
NAME = os.environ.get("AHORA_BRIDGE_NAME", "Sala (Yamaha)")
RTSP_PORT = int(os.environ.get("AHORA_BRIDGE_PORT", "5200"))
ANUNCIO_REVISAR = 5.0          # cada cuántos segundos se comprueba que el anuncio mDNS siga vivo
HTTP_PORT = int(os.environ.get("AHORA_BRIDGE_HTTP", "8791"))
IFACE = os.environ.get("AHORA_BRIDGE_IFACE", "enp2s0")
SR = 44100
# TXT del Yamaha por si avahi-browse no lo encuentra al arrancar
TXT_FALLBACK = ["txtvers=1", "ch=2", "cn=0,1", "da=true", "et=0,4", "ft=0x44F0A00", "md=0,2", "pw=false",
                "sv=false", "sr=44100", "ss=16", "tp=UDP", "vn=65537", "vs=141.9", "am=RX-V477", "fv=s9575.1028.0"]
VERBOSE = os.environ.get("AHORA_BRIDGE_VERBOSE", "") == "1"
# si el Yamaha no acepta la conexión (apagado): se enciende por YNC y se reintenta hasta estos segundos
AV_ESPERA = float(os.environ.get("AHORA_AV_ESPERA", "20"))
RITMO = os.environ.get("AHORA_RITMO", "1") != "0"
# keepalive de TCP en las conexiones RTSP: si el iPhone desaparece sin cerrar (Wi-Fi caído, se apagó), sin esto la
# lectura esperaba para siempre y la TV seguía mostrando la canción «en pausa». Con estos valores se nota en
# ~30 + 10 × 3 = 60 s, sin cortar una pausa larga de verdad (el iPhone contesta los sondeos aunque no mande nada).
KEEPALIVE_IDLE, KEEPALIVE_INTVL, KEEPALIVE_CNT = 30, 10, 3


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def keepalive(sock):
    """Activa el keepalive de TCP (ver KEEPALIVE_*). Nunca lanza."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for op, v in (("TCP_KEEPIDLE", KEEPALIVE_IDLE), ("TCP_KEEPINTVL", KEEPALIVE_INTVL),
                      ("TCP_KEEPCNT", KEEPALIVE_CNT)):
            if hasattr(socket, op):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, op), v)
    except Exception:
        pass


# ---------------- estado de reproducción ----------------
class Clock:
    def __init__(self):
        self.reset()

    def reset(self):
        self.connected = False
        self.start = self.end = None       # marcas RTP de la canción (progress)
        self.prev_end = None               # fin de la canción anterior (para medir la mezcla de AutoMix)
        self.mezcla = 0.0                  # s que la canción actual se solapa con la anterior (AutoMix); 0 = no
        self.play_rtp, self.play_at = None, 0.0   # última sincronía: RTP que suena y cuándo llegó
        self.frozen = None                 # posición congelada (pausa / FLUSH)
        self.meta = {}
        self.latency = None
        self.changed = time.time()

    def pos(self):
        if self.start is None:
            return None
        if self.frozen is not None or self.play_rtp is None:
            return self.frozen
        d = ((self.play_rtp - self.start) & 0xFFFFFFFF)
        if d > 0x80000000:                # todavía suena el final de la canción anterior
            d -= 0x100000000
        return max(0.0, d / SR + (time.time() - self.play_at))

    def playing(self):
        return self.connected and self.frozen is None and self.play_rtp is not None and time.time() - self.play_at < 2.5

    def duration(self):
        if self.start is None or self.end is None:
            return 0
        return ((self.end - self.start) & 0xFFFFFFFF) / SR

    def snapshot(self):
        p = self.pos()
        return {"connected": self.connected, "playing": self.playing(), "pos": None if p is None else round(p, 3),
                "duration": round(self.duration(), 3), "latency": self.latency, "mezcla": self.mezcla, **self.meta,
                "server_time": time.time()}


C = Clock()
R = ahora_ritmo.Ritmo() if (ahora_ritmo and RITMO) else None


def rtp_ahora():
    """Marca RTP que suena en este instante (de la última sincronía); None en pausa o sin sincronía."""
    if C.play_rtp is None or C.frozen is not None or time.time() - C.play_at > 2.5:
        return None
    return (C.play_rtp + int((time.time() - C.play_at) * SR)) & 0xFFFFFFFF


def on_audio(data):
    """Paquete de audio del iPhone, YA reenviado al Yamaha: solo se mide su tamaño. Nunca lanza."""
    try:
        if R is not None and len(data) > 12 and (data[1] & 0x7F) == 0x60:
            R.paquete(struct.unpack(">I", data[4:8])[0], len(data) - 12)
    except Exception as e:  # pragma: no cover
        log("ritmo: paquete ignorado:", repr(e))


def ritmo_json(desde):
    if R is None:
        return {"ok": False, "n": 0, "f": []}
    ahora = rtp_ahora()
    if ahora is None:
        return {"ok": True, "n": R.n, "f": []}
    return {"ok": True, **R.desde(desde, ahora)}


def dmap_items(b):
    i = 0
    while i + 8 <= len(b):
        tag, n = b[i:i + 4].decode("latin-1"), struct.unpack(">I", b[i + 4:i + 8])[0]
        yield tag, b[i + 8:i + 8 + n]
        i += 8 + n


def parse_dmap(b):
    out = {}
    for tag, v in dmap_items(b):
        if tag == "mlit":
            out.update(parse_dmap(v))
        elif tag in ("minm", "asar", "asal"):
            out[{"minm": "title", "asar": "artist", "asal": "album"}[tag]] = v.decode("utf-8", "replace")
    return out


MEZCLA_MAX = 15.0       # más solape que esto = saltaste de canción, no es una mezcla


def solape(fin_anterior, inicio_nuevo):
    """Segundos que la canción nueva empieza antes de que acabe la anterior (marcas RTP, con vuelta de 32 bits).
    AutoMix no avisa de que mezcla: solo cambia de pista antes de tiempo. 0 si no se solapan, si es menos de 0.3 s
    (álbum continuo) o si es más de MEZCLA_MAX (un salto)."""
    d = (fin_anterior - inicio_nuevo) & 0xFFFFFFFF
    if d > 0x80000000:
        return 0.0
    s = d / SR
    return round(s, 2) if 0.3 <= s <= MEZCLA_MAX else 0.0


def on_request(method, headers, body):
    """Lo que manda el iPhone al Yamaha."""
    ct = headers.get("content-type", "")
    if method == "SET_PARAMETER" and ct.startswith("text/parameters"):
        m = re.search(rb"progress:\s*(\d+)/(\d+)/(\d+)", body)
        if m:
            s, c, e = (int(x) for x in m.groups())
            new = C.start != s
            C.start, C.end = s, e
            if C.frozen is not None and C.play_rtp is None:
                C.frozen = ((c - s) & 0xFFFFFFFF) / SR    # en pausa / tras un salto: lo que dice el iPhone
            if new:
                log(f"progress: inicio={s} actual={c} fin={e} ({((e - s) & 0xFFFFFFFF) / SR:.1f} s)")
                if C.prev_end is not None:
                    C.mezcla = solape(C.prev_end, s)
                    if C.mezcla:
                        log(f"AutoMix: mezcla de {C.mezcla:.1f} s con la anterior")
                    C.prev_end = None
    elif method == "SET_PARAMETER" and "dmap" in ct:
        meta = parse_dmap(body)
        # el iPhone manda primero un «Cargando…» sin artista: no es una canción
        if meta.get("title") and meta.get("artist") and meta != C.meta:
            if C.meta.get("title") and (meta.get("title"), meta.get("artist")) != (C.meta.get("title"), C.meta.get("artist")):
                # canción nueva: su `progress` llega ~2 s después; hasta entonces no hay posición ni duración
                # (si no, se reportaría la duración de la anterior y la búsqueda en Apple elige otra versión)
                C.prev_end, C.mezcla = C.end, 0.0
                C.start = C.end = None
            C.meta = meta
            log("pista:", meta.get("artist"), "—", meta.get("title"))
    elif method == "ANNOUNCE":
        try:
            if ahora_ritmo:
                a = ahora_ritmo.resumen_announce(body)     # sin valores: códec y tipo de cifrado
                log(f"ANNOUNCE: {a.get('codec')} {a.get('bits', '?')} bit {a.get('tasa', '?')} Hz, cifrado {a['cifrado']}")
            if R is not None:
                R.reset()
        except Exception as e:  # pragma: no cover
            log("ANNOUNCE ilegible:", repr(e))
    elif method == "FLUSH":
        if R is not None:
            R.flush()
        p = C.pos()
        C.frozen = p
        C.play_rtp = None
        log("FLUSH (pausa o salto) en", None if p is None else round(p, 1))
    elif method == "RECORD":
        C.connected = True
    elif method == "TEARDOWN":
        log("TEARDOWN")
        C.reset()


def on_sync(data):
    """Paquete de sincronía (control, iPhone -> Yamaha): RTP que suena en este instante."""
    if len(data) >= 20 and (data[1] & 0x7F) == 0x54:
        C.play_rtp = struct.unpack(">I", data[4:8])[0]
        C.play_at = time.time()
        if C.frozen is not None:
            C.frozen = None
        C.connected = True


# ---------------- UDP: un socket por canal, despacha según quién manda ----------------
class UdpRelay(asyncio.DatagramProtocol):
    def __init__(self, name, iphone_ip, av_ip, on_from_iphone=None, after_iphone=None):
        self.name, self.iphone_ip, self.av_ip = name, iphone_ip, av_ip
        self.iphone_port = None     # puerto del iPhone para este canal (del SETUP)
        self.av_port = None         # puerto del Yamaha para este canal (de la respuesta al SETUP)
        self.av_last_src = None
        self.on_from_iphone = on_from_iphone
        self.after_iphone = after_iphone     # se llama DESPUÉS de reenviar (no retrasa el audio)
        self.transport = None

    def connection_made(self, t):
        self.transport = t

    def datagram_received(self, data, addr):
        if VERBOSE:             # los primeros datagramas de cada sentido: ¿llegan el tiempo/control del AV?
            k = "av" if addr[0] == self.av_ip else "otro"
            self.vistos = getattr(self, "vistos", {})
            self.vistos[k] = self.vistos.get(k, 0) + 1
            if self.vistos[k] <= 3:
                log(f"udp {self.name}: {len(data)} B de {k} {addr} tipo 0x{data[1] & 0x7F:02x}"
                    if len(data) > 1 else f"udp {self.name}: {len(data)} B de {k} {addr}")
        if addr[0] == self.av_ip:
            self.av_last_src = addr[1]
            if self.iphone_port:
                self.transport.sendto(data, (self.iphone_ip, self.iphone_port))
        elif addr[0] != self.iphone_ip:
            # ni el Yamaha ni el iPhone de esta sesión: se tira (antes se trataba como del iPhone y un paquete de
            # cualquier equipo de la LAN se reenviaba al Yamaha y movía el reloj de la letra)
            self.extranos = getattr(self, "extranos", 0) + 1
            if self.extranos in (1, 100, 10000):
                log(f"udp {self.name}: datagrama de {addr[0]} (no es el iPhone ni el Yamaha) ignorado ×{self.extranos}")
        else:
            if self.on_from_iphone:
                self.on_from_iphone(data)
            # en el canal de tiempo el Yamaha pregunta desde su puerto: la respuesta va a ese puerto
            port = self.av_last_src if (self.name == "timing" and self.av_last_src) else self.av_port
            if port:
                self.transport.sendto(data, (self.av_ip, port))
            if self.after_iphone:
                self.after_iphone(data)

    @property
    def port(self):
        return self.transport.get_extra_info("sockname")[1]


def abrir_udp(relays):
    """Un datagrama vacío desde cada relé al puerto de control y de tiempo del Yamaha, justo tras el SETUP.
    El Yamaha INICIA el canal de tiempo (pregunta desde su timing_port al del puente) y no contesta RECORD hasta
    sincronizar: si el cortafuegos de la PC tira esas preguntas, RECORD tarda ~32 s, da 500 y el iPhone se rinde.
    ufw solo deja entrar a la subred de la LAN, así que con el AV en 169.254.x.x pasaba eso. Con este paquete de
    salida conntrack ya conoce el flujo y lo que manda el Yamaha entra como respuesta (ESTABLISHED), sin depender
    de las reglas. El Yamaha ignora los datagramas vacíos (probado: RECORD 200 igual). Nunca lanza."""
    for ch in ("control", "timing"):
        rl = relays.get(ch)
        try:
            if rl and rl.av_port:
                rl.transport.sendto(b"", (rl.av_ip, rl.av_port))
        except Exception as e:  # pragma: no cover
            log(f"no se pudo abrir el canal {ch} hacia el Yamaha:", repr(e))


# ---------------- RTSP ----------------
async def read_msg(reader):
    """Un mensaje RTSP completo: (primera línea, cabeceras crudas, dict de cabeceras, cuerpo); None al cerrar."""
    head = await reader.readuntil(b"\r\n\r\n")
    lines = head[:-4].split(b"\r\n")
    hdr = {}
    for ln in lines[1:]:
        if b":" in ln:
            k, v = ln.split(b":", 1)
            hdr[k.decode("latin-1").strip().lower()] = v.decode("latin-1").strip()
    n = int(hdr.get("content-length", "0") or 0)
    body = await reader.readexactly(n) if n else b""
    return lines[0].decode("latin-1"), lines[1:], hdr, body


def rebuild(first, raw_lines, body, transport=None):
    out = [first.encode("latin-1")]
    for ln in raw_lines:
        if transport is not None and ln.lower().startswith(b"transport:"):
            ln = b"Transport: " + transport.encode("latin-1")
        out.append(ln)
    return b"\r\n".join(out) + b"\r\n\r\n" + body


def set_port(transport, key, port):
    return re.sub(rf"(^|;){key}=\d+", rf"\g<1>{key}={port}", transport)


def get_port(transport, key):
    m = re.search(rf"(?:^|;){key}=(\d+)", transport)
    return int(m.group(1)) if m else None


def despertar(origen):
    try:
        if ahora_despertar:
            ahora_despertar.despertar_en_segundo_plano(origen)
    except Exception as e:
        log("despertar falló (el relé sigue):", e)


def av_host(refrescar=False):
    """IP actual del Yamaha (mDNS en caché; `refrescar` la vuelve a buscar). Nunca lanza."""
    try:
        if ahora_despertar:
            return ahora_despertar.av_host(refrescar, ttl=float("inf")) or AV_HOST
    except Exception as e:
        log("no se pudo buscar el AV por mDNS:", e)
    return AV_HOST


def av_port():
    """Puerto AirPlay actual del Yamaha (mDNS; cambia al reiniciarse). Nunca lanza."""
    try:
        if ahora_despertar:
            return ahora_despertar.av_puerto()
    except Exception:
        pass
    return AV_PORT


def av_encender():
    """En un hilo del executor: Power On por YNC si el AV está en Standby. Nunca lanza."""
    try:
        return ahora_despertar.av_encender("puente: el Yamaha no aceptó la conexión") if ahora_despertar else None
    except Exception as e:
        log("no se pudo encender el AV:", e)
        return None


async def conectar_av(loop, abrir=None):
    """Conexión RTSP con el Yamaha → (reader, writer, ip). Si no la acepta: vuelve a buscar su IP por mDNS (pudo
    cambiar), lo enciende por YNC (solo si está en Standby) y reintenta cada segundo hasta AV_ESPERA (cada 5 intentos
    vuelve a buscar la IP); si no, se rinde con la última excepción."""
    abrir = abrir or (lambda h: asyncio.open_connection(h, av_port()))
    host = await loop.run_in_executor(None, av_host)
    try:
        return (*await asyncio.wait_for(abrir(host), 5), host)
    except Exception as e:
        primero = e
    log(f"el Yamaha ({host}) no acepta la conexión ({primero!r}); lo busco, intento encenderlo y reintento "
        f"{AV_ESPERA:.0f} s")
    host = await loop.run_in_executor(None, av_host, True)
    await loop.run_in_executor(None, av_encender)
    fin, ultimo, n = time.monotonic() + AV_ESPERA, primero, 0
    while time.monotonic() < fin:
        await asyncio.sleep(1)
        n += 1
        if n % 5 == 0:
            host = await loop.run_in_executor(None, av_host, True)
        try:
            r, w = await asyncio.wait_for(abrir(host), min(5, max(0.5, fin - time.monotonic())))
            log(f"el Yamaha ({host}) ya acepta la conexión")
            return r, w, host
        except Exception as e:
            ultimo = e
    raise ultimo


async def handle(r_ip, w_ip):
    iphone_ip = w_ip.get_extra_info("peername")[0]
    keepalive(w_ip.get_extra_info("socket"))
    loop = asyncio.get_running_loop()
    # elegir la bocina = abrir esta conexión: despertar TV, AV y PC de la sala en otro hilo (no detiene el relé)
    despertar("puente")
    try:
        r_av, w_av, av_ip = await conectar_av(loop)
    except Exception as e:
        log("no se pudo conectar al Yamaha:", e)
        w_ip.close()
        return
    keepalive(w_av.get_extra_info("socket"))
    log("iPhone conectado desde", iphone_ip)
    relays = {}
    pending = asyncio.Queue()    # métodos de las peticiones, para emparejar respuestas

    async def up():
        while True:
            first, raw, hdr, body = await read_msg(r_ip)
            method = first.split(" ", 1)[0]
            if VERBOSE:
                log(">>", first, {k: v for k, v in hdr.items() if k not in ("user-agent",)}, len(body))
            on_request(method, hdr, body)
            tr = None
            if method == "SETUP" and "transport" in hdr:
                tr = hdr["transport"]
                for ch in ("server", "control", "timing"):
                    if ch not in relays:
                        _, proto = await loop.create_datagram_endpoint(
                            lambda ch=ch: UdpRelay(ch, iphone_ip, av_ip, on_sync if ch == "control" else None,
                                                   on_audio if ch == "server" else None),
                            local_addr=("0.0.0.0", 0))
                        relays[ch] = proto
                for ch in ("control", "timing"):
                    p = get_port(tr, f"{ch}_port")
                    if p:
                        relays[ch].iphone_port = p
                        tr = set_port(tr, f"{ch}_port", relays[ch].port)
            await pending.put(method)
            w_av.write(rebuild(first, raw, body, tr))
            await w_av.drain()

    async def down():
        while True:
            first, raw, hdr, body = await read_msg(r_av)
            method = await pending.get() if not pending.empty() else "?"
            if VERBOSE:
                log("<<", method, first, {k: v for k, v in hdr.items()}, len(body))
            tr = None
            if method == "SETUP" and "transport" in hdr:
                tr = hdr["transport"]
                for ch in ("server", "control", "timing"):
                    p = get_port(tr, f"{ch}_port")
                    if p and ch in relays:
                        relays[ch].av_port = p
                        tr = set_port(tr, f"{ch}_port", relays[ch].port)
                abrir_udp(relays)
                log("SETUP: puertos del Yamaha", {k: v.av_port for k, v in relays.items()},
                    "→ puente", {k: v.port for k, v in relays.items()})
            if method == "RECORD" and "audio-latency" in hdr:
                C.latency = int(hdr["audio-latency"])
            w_ip.write(rebuild(first, raw, body, tr))
            await w_ip.drain()

    tasks = [asyncio.create_task(up()), asyncio.create_task(down())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            e = t.exception()
            if e and not isinstance(e, (asyncio.IncompleteReadError, ConnectionError)):
                log("error en la conexión:", repr(e))
    finally:
        for t in tasks:
            t.cancel()
        for p in relays.values():
            p.transport.close()
        for w in (w_ip, w_av):
            w.close()
        log("conexión cerrada", iphone_ip)
        if relays:              # era la sesión de audio
            C.reset()


# ---------------- HTTP de estado ----------------
ANUNCIO = {"p": None}                     # proceso avahi-publish-service del anuncio «Sala (Yamaha)»
INICIO = time.time()


def salud():
    """GET /salud: lo que no se ve en /status, para ahora-doctor (sin datos de la canción)."""
    p = ANUNCIO["p"]
    codigo = max(os.path.getmtime(os.path.join(os.path.dirname(os.path.abspath(__file__)), f))
                 for f in ("ahora_av_bridge.py", "ahora_despertar.py", "ahora_ritmo.py")
                 if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), f)))
    return {"av_host": av_host(), "av_port": av_port(), "anuncio_vivo": bool(p and p.poll() is None),
            "inicio": INICIO, "codigo_mtime": codigo, "codigo_nuevo": codigo > INICIO}


async def http(reader, writer):
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
        path = head.split(b" ", 2)[1].decode("latin-1") if head.count(b" ") >= 2 else "/"
        m = re.match(r"/ritmo(?:\?desde=(\d+))?$", path)
        if path.startswith("/salud"):
            body = json.dumps(await asyncio.get_running_loop().run_in_executor(None, salud)).encode()
        else:
            body = json.dumps(ritmo_json(int(m.group(1) or 0)) if m else C.snapshot()).encode()
        writer.write(b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nCache-Control: no-store\r\n"
                     b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()


# ---------------- mDNS ----------------
def own_mac():
    try:
        b = bytes.fromhex(open(f"/sys/class/net/{IFACE}/address").read().strip().replace(":", ""))
        # distinta de la de shairport («Routel Desktop» usa la MAC real): el iPhone agrupa por esa MAC
        return (bytes([b[0] | 0x02]) + b[1:5] + bytes([b[5] ^ 0x01])).hex().upper()
    except OSError:
        return "0A0B0C0D0E0F"


def yamaha_txt():
    """TXT del anuncio AirPlay del Yamaha (y de paso fija su IP actual por mDNS)."""
    try:
        if ahora_despertar:
            anuncios = ahora_despertar.raop_mdns()
            ip = ahora_despertar.av_host(anuncios=anuncios, ttl=float("inf"))
            for a in anuncios:
                if a["ip"] == ip and a["puerto"] == av_port():
                    return a["txt_lista"]
    except Exception:
        pass
    return TXT_FALLBACK


async def main():
    srv = await asyncio.start_server(handle, "0.0.0.0", RTSP_PORT)
    hsrv = await asyncio.start_server(http, "127.0.0.1", HTTP_PORT)
    mac = os.environ.get("AHORA_BRIDGE_MAC") or own_mac()
    txt = yamaha_txt()
    pub = ANUNCIO

    def publicar():
        pub["p"] = subprocess.Popen(["avahi-publish-service", f"{mac}@{NAME}", "_raop._tcp", str(RTSP_PORT), *txt])

    async def vigilar_anuncio():
        """Si avahi-publish-service muere (p. ej. avahi-daemon se reinició), el iPhone deja de ver la bocina aunque
        el servicio siga activo: se relanza en cuanto se nota."""
        loop, buscado = asyncio.get_running_loop(), 0.0
        while True:
            await asyncio.sleep(ANUNCIO_REVISAR)
            # si al arrancar el Yamaha no apareció por mDNS, su puerto (cambia al reiniciarse) sigue sin saberse:
            # buscarlo cada 30 s para que la primera conexión no pierda tiempo con el puerto de respaldo
            if ahora_despertar and not ahora_despertar._AV.get("puerto") and time.time() - buscado > 30:
                buscado = time.time()
                await loop.run_in_executor(None, av_host, True)
            if pub["p"].poll() is not None:
                log(f"anuncio mDNS caído (código {pub['p'].returncode}): lo vuelvo a publicar")
                publicar()

    publicar()
    vigia = asyncio.create_task(vigilar_anuncio())
    log(f"puente «{NAME}» en :{RTSP_PORT} → Yamaha {av_host()}:{av_port()}; estado en 127.0.0.1:{HTTP_PORT}/status")
    stop = asyncio.Event()
    for s in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(s, stop.set)
    try:
        await stop.wait()
    finally:
        vigia.cancel()
        pub["p"].terminate()
        srv.close()
        hsrv.close()


if __name__ == "__main__":
    asyncio.run(main())
