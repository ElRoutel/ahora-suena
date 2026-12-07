"""Pruebas de los orbes al ritmo: ANNOUNCE, cálculo de nivel/golpe, retardo (RTP → segundos hasta que suena),
el gancho en el puente (después de reenviar) y el paso por ahora_suena.

    python3 -m unittest discover -s tests -v
"""
import asyncio
import json
import os
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AHORA_AV_HOST", "127.0.0.1")
os.environ.setdefault("AHORA_STOREFRONT", "us")

import ahora_ritmo as R  # noqa: E402
import ahora_av_bridge as B  # noqa: E402
import ahora_suena as A  # noqa: E402

# SDP con la forma de la sesión real (valores inventados)
SDP_MFI = ("v=0\r\no=iTunes 1 0 IN IP4 10.0.0.2\r\ns=iTunes\r\nc=IN IP4 10.0.0.3\r\nt=0 0\r\n"
           "m=audio 0 RTP/AVP 96\r\na=rtpmap:96 AppleLossless\r\n"
           "a=fmtp:96 352 0 16 40 10 14 2 255 0 0 44100\r\n"
           "a=mfiaeskey:QUFBQUFBQUFBQUFBQUFBQQ\r\na=aesiv:QkJCQkJCQkJCQkJCQkJCQg\r\n"
           "a=min-latency:11025\r\na=max-latency:88200\r\n")


def paquete_rtp(rtp, tam, seq=1):
    return struct.pack(">BBHII", 0x80, 0x60, seq, rtp, 0) + bytes(tam)


class Announce(unittest.TestCase):
    def test_mfi(self):
        a = R.resumen_announce(SDP_MFI.encode())
        self.assertEqual(a["cifrado"], "mfi")
        self.assertEqual(a["codec"], "AppleLossless")
        self.assertEqual((a["muestras_por_paquete"], a["bits"], a["canales"], a["tasa"]), (352, 16, 2, 44100))
        self.assertIn("aesiv", a["campos"])
        self.assertNotIn("QUFB", json.dumps(a))          # nunca saca los valores de las llaves

    def test_rsa_fairplay_ninguno(self):
        rsa = SDP_MFI.replace("mfiaeskey", "rsaaeskey")
        fp = SDP_MFI.replace("mfiaeskey", "fpaeskey")
        claro = "\r\n".join(l for l in SDP_MFI.split("\r\n") if "aeskey" not in l and "aesiv" not in l)
        self.assertEqual(R.resumen_announce(rsa)["cifrado"], "rsa")
        self.assertEqual(R.resumen_announce(fp)["cifrado"], "fairplay")
        self.assertEqual(R.resumen_announce(claro)["cifrado"], "ninguno")

    def test_pcm_sin_fmtp_alac(self):
        a = R.resumen_announce("m=audio 0 RTP/AVP 96\na=rtpmap:96 L16/44100/2\n")
        self.assertEqual(a["codec"], "L16/44100/2")
        self.assertNotIn("bits", a)


class RtpDif(unittest.TestCase):
    def test_vuelta(self):
        self.assertEqual(R.rtp_dif(10, 0xFFFFFFF0), 26)
        self.assertEqual(R.rtp_dif(0xFFFFFFF0, 10), -26)
        self.assertEqual(R.rtp_dif(5000, 1000), 4000)


def alimentar(r, tams, rtp0=1000):
    for i, t in enumerate(tams):
        r.paquete((rtp0 + i * R.PAQ) & 0xFFFFFFFF, t)


class Intensidad(unittest.TestCase):
    def test_cuadros_por_segundo(self):
        r = R.Ritmo(guarda_s=10)
        alimentar(r, [800] * 125 * 4)                     # 4 s
        self.assertAlmostEqual(r.n / 4, 31.25, delta=0.5)

    def test_constante_sin_golpes(self):
        r = R.Ritmo(guarda_s=10)
        alimentar(r, [800] * 125 * 4)
        ultimos = list(r.cuadros)[-30:]
        self.assertTrue(all(c[3] < 0.05 for c in ultimos))
        self.assertTrue(all(abs(c[2] - 0.5) < 0.05 for c in ultimos))

    def test_golpes_periodicos(self):
        """Paquetes más grandes cada 0.5 s (como un bombo): el golpe sube ahí y baja entre golpes."""
        r = R.Ritmo(guarda_s=20)
        periodo = 62                                      # ≈ 0.495 s
        tams = [800 + (250 if (i % periodo) < 3 else 0) + (i * 37 % 23) for i in range(125 * 10)]
        alimentar(r, tams)
        cuadros = list(r.cuadros)[-150:]                  # los últimos ~5 s, ya con la media aprendida
        picos = [c for c in cuadros if c[3] > 0.6]
        valles = [c for c in cuadros if c[3] < 0.15]
        self.assertGreaterEqual(len(picos), 9)
        self.assertGreater(len(valles), 40)
        # cada pico cae cerca de un golpe (rtp del centro del cuadro a < 3 cuadros del inicio de un golpe)
        for c in picos:
            i = R.rtp_dif(c[1], 1000) // R.PAQ
            self.assertLess(min(i % periodo, periodo - i % periodo), 12)

    def test_repetidos_y_atrasados_no_cuentan(self):
        r = R.Ritmo()
        r.paquete(1000, 800)
        r.paquete(1000, 9999)
        r.paquete(1000 - R.PAQ, 9999)
        self.assertEqual(r.paquetes, 1)

    def test_vuelta_de_rtp(self):
        r = R.Ritmo()
        alimentar(r, [800] * 40, rtp0=0xFFFFFFFF - 10 * R.PAQ)
        self.assertEqual(r.paquetes, 40)
        self.assertEqual(r.n, 10)

    def test_flush_y_reset(self):
        r = R.Ritmo()
        alimentar(r, [800] * 40)
        n = r.n
        r.flush()
        self.assertEqual(len(r.cuadros), 0)
        self.assertEqual(r.n, n)                          # el contador sigue (cursor de la página)
        alimentar(r, [800] * 8, rtp0=9_000_000)
        self.assertEqual(r.n, n + 2)
        r.reset()
        self.assertIsNone(r.media)


class Retardo(unittest.TestCase):
    def test_en_y_cursor(self):
        r = R.Ritmo()
        alimentar(r, [800] * 125 * 3)                     # 3 s de audio desde rtp 1000
        ahora = 1000 + R.SR                               # suena el segundo 1
        d = r.desde(0, ahora)
        self.assertEqual(d["n"], r.n)
        ens = [f[1] for f in d["f"]]
        self.assertGreaterEqual(min(ens), -0.25)          # lo que ya sonó hace más de 0.25 s no se manda
        self.assertAlmostEqual(max(ens), 2.0, delta=0.05) # lo último que llegó suena en ~2 s
        self.assertEqual(ens, sorted(ens))
        n_medio = d["f"][len(d["f"]) // 2][0]
        self.assertTrue(all(f[0] > n_medio for f in r.desde(n_medio, ahora)["f"]))

    def test_en_con_vuelta(self):
        r = R.Ritmo()
        alimentar(r, [800] * 8, rtp0=0xFFFFFFFF - 2 * R.PAQ)
        ahora = (0xFFFFFFFF - 2 * R.PAQ) & 0xFFFFFFFF
        ens = [f[1] for f in r.desde(0, ahora)["f"]]
        self.assertTrue(all(0 <= e < 0.2 for e in ens), ens)


class Puente(unittest.TestCase):
    def setUp(self):
        B.C.reset()
        B.R.reset()

    def test_reenvia_antes_de_medir(self):
        orden = []
        t = mock.Mock()
        t.sendto.side_effect = lambda data, addr: orden.append("reenviado")
        u = B.UdpRelay("server", "10.0.0.2", "10.0.0.3", after_iphone=lambda d: orden.append("medido"))
        u.connection_made(t)
        u.av_port = 6000
        u.datagram_received(paquete_rtp(1000, 500), ("10.0.0.2", 50000))
        self.assertEqual(orden, ["reenviado", "medido"])

    def test_error_del_analizador_no_toca_el_relé(self):
        with mock.patch.object(B.R, "paquete", side_effect=RuntimeError("x")):
            B.on_audio(paquete_rtp(1000, 500))            # no lanza

    def test_on_audio_mide_el_tamaño(self):
        antes = B.R.paquetes
        B.on_audio(paquete_rtp(1000, 500))
        self.assertEqual(B.R.ultimo_rtp, 1000)
        self.assertAlmostEqual(B.R.media, 500)
        B.on_audio(b"\x80\xd4" + bytes(18))               # sincronía: no es audio
        self.assertEqual(B.R.paquetes, antes + 1)

    def test_announce_reinicia_y_flush_vacia(self):
        alimentar(B.R, [800] * 40)
        B.on_request("FLUSH", {}, b"")
        self.assertEqual(len(B.R.cuadros), 0)
        B.on_request("ANNOUNCE", {"content-type": "application/sdp"}, SDP_MFI.encode())
        self.assertIsNone(B.R.media)

    def test_ritmo_json_sin_reloj_y_con_reloj(self):
        alimentar(B.R, [800] * 125 * 3)
        self.assertEqual(B.ritmo_json(0)["f"], [])        # sin sincronía todavía
        B.on_sync(struct.pack(">BBHI", 0x80, 0xd4, 7, 1000 + B.SR) + bytes(12))
        j = B.ritmo_json(0)
        self.assertTrue(j["ok"])
        self.assertAlmostEqual(max(f[1] for f in j["f"]), 2.0, delta=0.06)
        B.on_request("FLUSH", {}, b"")                    # pausa
        self.assertEqual(B.ritmo_json(0)["f"], [])

    def test_http_rutas(self):
        async def pedir(path):
            srv = await asyncio.start_server(B.http, "127.0.0.1", 0)
            port = srv.sockets[0].getsockname()[1]
            r, w = await asyncio.open_connection("127.0.0.1", port)
            w.write(f"GET {path} HTTP/1.0\r\n\r\n".encode())
            data = await r.read()
            w.close()
            srv.close()
            return json.loads(data.split(b"\r\n\r\n", 1)[1])
        self.assertIn("connected", asyncio.run(pedir("/status")))
        j = asyncio.run(pedir("/ritmo?desde=5"))
        self.assertIn("f", j)
        self.assertNotIn("connected", j)


class Servidor(unittest.TestCase):
    def test_ajuste_del_desfase(self):
        j = {"ok": True, "n": 9, "f": [[9, 1.5, 0.5, 0.8]]}
        self.assertEqual(A.ritmo_ajustar(j, desfase_lyr=0, desfase=0)["f"][0][1], 1.5)
        # letra con -0.5 (el audio se oye 0.5 s más tarde) → el pulso también 0.5 s más tarde
        self.assertEqual(A.ritmo_ajustar(j, desfase_lyr=-0.5, desfase=0)["f"][0][1], 2.0)
        self.assertEqual(A.ritmo_ajustar(j, desfase_lyr=0, desfase=0.1)["f"][0][1], 1.6)

    def test_interruptor_y_status(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, "RITMO_APAGADO", os.path.join(d, "off")), \
                mock.patch.dict(os.environ, {"AHORA_RITMO": "1"}):
            self.assertTrue(A.ritmo_on())
            open(A.RITMO_APAGADO, "w").close()
            self.assertFalse(A.ritmo_on())
            os.remove(A.RITMO_APAGADO)
            with mock.patch.object(A.S, "source", "avb"):
                self.assertEqual(A.S.snapshot()["ritmo"], {"fuerza": A.RITMO_FUERZA})
            with mock.patch.object(A.S, "source", "bt"):
                self.assertIsNone(A.S.snapshot()["ritmo"])
            with mock.patch.dict(os.environ, {"AHORA_RITMO": "0"}):
                self.assertFalse(A.ritmo_on())

    def test_puente_caido(self):
        with mock.patch.object(A, "RITMO_URL", "http://127.0.0.1:9/ritmo"):
            self.assertEqual(A.ritmo_get(0), {"ok": False, "n": 0, "f": []})


if __name__ == "__main__":
    unittest.main()
