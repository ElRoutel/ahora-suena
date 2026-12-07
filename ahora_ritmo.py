"""Ritmo de lo que suena por el puente, sin descifrar el audio.

Con el Yamaha (MFi) el iPhone cifra el audio con una llave envuelta por MFi-SAP (`a=mfiaeskey` en el ANNOUNCE): el
puente no la puede abrir (ver HALLAZGOS.md). Lo que sí ve es el TAMAÑO de cada paquete: ALAC comprime cada 352
muestras (8 ms) con predicción lineal y lo que no se adivina (volumen, golpes, transitorios) cuesta más bits. El
cifrado por bloques conserva el tamaño, así que la serie de tamaños es una envolvente real de la canción (~125
valores por segundo).

De ahí salen, cada 4 paquetes (~31 veces por segundo), dos valores de 0 a 1:
  nivel  cuánto «pasa» respecto a lo normal de la canción (≈ volumen/densidad, suavizado ~80 ms)
  golpe  aumentos bruscos (ataques: bombo, caja, palmas), con caída de ~180 ms
y la marca RTP del centro del cuadro, para aplicarlo justo cuando suena (RTP que suena ahora: paquetes de sincronía).

Solo biblioteca estándar; todo O(1) por paquete. Lo usa ahora_av_bridge.py después de reenviar cada paquete.
"""
import math
from collections import deque

SR = 44100
PAQ = 352                 # muestras por paquete (fmtp del ANNOUNCE)
POR_CUADRO = 4            # paquetes por cuadro → 1408 muestras ≈ 31.9 ms ≈ 31 por segundo
GUARDA_S = 6.0            # segundos de cuadros que se guardan (el audio llega ~1.8 s antes de sonar)


def rtp_dif(a, b):
    """a − b en marcas RTP de 32 bits (con vuelta)."""
    d = (a - b) & 0xFFFFFFFF
    return d - 0x100000000 if d >= 0x80000000 else d


def resumen_announce(sdp):
    """Lo que importa del SDP del ANNOUNCE, SIN valores secretos: códec, formato y qué cifrado usa.
    cifrado: "ninguno" | "rsa" (rsaaeskey: llave RSA de AirPort, legible) | "fairplay" (fpaeskey) | "mfi" (mfiaeskey)."""
    if isinstance(sdp, bytes):
        sdp = sdp.decode("latin-1")
    campos, codec, fmtp = [], None, None
    for ln in sdp.splitlines():
        ln = ln.strip()
        if not ln.startswith("a="):
            continue
        nombre, _, valor = ln[2:].partition(":")
        campos.append(nombre)
        if nombre == "rtpmap":
            codec = valor.split(" ", 1)[1].strip() if " " in valor else valor.strip()
        elif nombre == "fmtp":
            fmtp = valor.split()[1:]
    if "mfiaeskey" in campos:
        cifrado = "mfi"
    elif "fpaeskey" in campos:
        cifrado = "fairplay"
    elif "rsaaeskey" in campos:
        cifrado = "rsa"
    else:
        cifrado = "ninguno"
    out = {"codec": codec, "cifrado": cifrado, "campos": campos}
    if fmtp and codec and codec.lower().startswith("applelossless") and len(fmtp) >= 11:
        try:
            out.update(muestras_por_paquete=int(fmtp[0]), bits=int(fmtp[2]), canales=int(fmtp[6]), tasa=int(fmtp[10]))
        except ValueError:
            pass
    return out


def _alfa(tau_s, dt_s):
    return 1.0 - math.exp(-dt_s / tau_s)


class Ritmo:
    """Analizador incremental de tamaños de paquete → cuadros (n, rtp, nivel, golpe)."""

    def __init__(self, paq=PAQ, sr=SR, por_cuadro=POR_CUADRO, guarda_s=GUARDA_S):
        self.paq, self.sr, self.por_cuadro = paq, sr, por_cuadro
        dt = paq / sr
        self.a_media = _alfa(8.0, dt)      # lo normal de la canción
        self.a_rapida = _alfa(0.024, dt)   # envolvente rápida (~3 paquetes)
        self.a_lenta = _alfa(0.25, dt)     # referencia para los ataques
        self.a_nivel = _alfa(0.08, dt)
        self.caida = math.exp(-dt / 0.18)  # caída del golpe
        self.cuadros = deque(maxlen=max(8, int(guarda_s * sr / (paq * por_cuadro))))
        self.n = 0                         # contador de cuadros (nunca se reinicia: cursor para la página)
        self.paquetes = 0
        self.reset()

    def reset(self):
        """Sesión nueva: se olvida lo aprendido de la canción."""
        self.media = self.var = None
        self.rapida = self.lenta = self.niv = 0.0
        self.golpe = 0.0
        self.ultimo_rtp = None
        self._acum = []                    # (rtp, nivel, golpe) del cuadro en curso
        self.cuadros.clear()

    def flush(self):
        """Pausa o salto: lo que estaba en el búfer del receptor ya no va a sonar."""
        self.cuadros.clear()
        self._acum = []
        self.ultimo_rtp = None
        self.golpe = 0.0

    def paquete(self, rtp, tam):
        """Un paquete de audio del iPhone: marca RTP y tamaño del contenido (sin la cabecera RTP de 12 bytes)."""
        if self.ultimo_rtp is not None:
            d = rtp_dif(rtp, self.ultimo_rtp)
            if d <= 0:                     # repetido o atrasado: ya contado
                return
            if d > self.paq * 200:         # salto grande (canción nueva sin FLUSH): empezar el cuadro de nuevo
                self._acum = []
                self.rapida = self.lenta = self.niv = 0.0 if self.media is None else self.media
        self.ultimo_rtp = rtp
        self.paquetes += 1
        x = float(tam)
        if self.media is None:
            self.media, self.var = x, 30.0 ** 2
            self.rapida = self.lenta = self.niv = x
        self.media += self.a_media * (x - self.media)
        self.var += self.a_media * ((x - self.media) ** 2 - self.var)
        de = max(8.0, math.sqrt(self.var))
        self.rapida += self.a_rapida * (x - self.rapida)
        self.lenta += self.a_lenta * (x - self.lenta)
        self.niv += self.a_nivel * (x - self.niv)
        ataque = max(0.0, self.rapida - self.lenta) / de
        self.golpe = max(1.0 - math.exp(-ataque / 0.9), self.golpe * self.caida)
        nivel = min(1.0, max(0.0, 0.5 + (self.niv - self.media) / (4.0 * de)))
        self._acum.append((rtp, nivel, self.golpe))
        if len(self._acum) >= self.por_cuadro:
            r0 = self._acum[0][0]
            k = len(self._acum)
            self.n += 1
            self.cuadros.append((self.n, (r0 + (k * self.paq) // 2) & 0xFFFFFFFF,
                                 round(sum(a[1] for a in self._acum) / k, 3),
                                 round(max(a[2] for a in self._acum), 3)))
            self._acum = []

    def desde(self, n, rtp_ahora, max_atras_s=0.25):
        """Cuadros con número > n que todavía no sonaron (o hace < max_atras_s), con `en` = segundos hasta que suenan
        (negativo = ya sonó). rtp_ahora: la marca RTP que suena en este instante (de la sincronía)."""
        out = []
        for (i, rtp, nivel, golpe) in self.cuadros:
            if i <= n:
                continue
            en = rtp_dif(rtp, rtp_ahora) / self.sr
            if en < -max_atras_s:
                continue
            out.append([i, round(en, 3), nivel, golpe])
        return {"n": self.n, "f": out}
