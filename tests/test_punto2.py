"""Auditoría, punto 2: bucle sin música, mDNS que no bloquea, memoria acotada, puente con keepalive, relé UDP
filtrado y búfer de la sala con tope."""
import collections
import importlib.machinery
import importlib.util
import os
import socket
import sys
import threading
import time
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
os.environ.setdefault("AHORA_AV_HOST", "127.0.0.1")
import ahora_suena as A  # noqa: E402
import ahora_av_bridge as B  # noqa: E402


def cargar_sala_play():
    ruta = os.path.join(RAIZ, "sala", "ahora-sala-play")
    loader = importlib.machinery.SourceFileLoader("ahora_sala_play", ruta)
    spec = importlib.util.spec_from_loader("ahora_sala_play", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


class MdnsNoBloquea(unittest.TestCase):
    def test_url_sale_de_la_cache_sin_esperar(self):
        lento = lambda *a, **k: time.sleep(2) or "10.0.0.9"
        with mock.patch.object(A, "AV_URL", "http://10.0.0.2/YamahaRemoteControl/ctrl"), \
                mock.patch.object(A.DESP, "av_host", side_effect=lento), \
                mock.patch.dict(A.DESP._AV, {"host": "10.0.0.7"}):
            t = time.monotonic()
            url = A.av_url_actual()
            self.assertLess(time.monotonic() - t, 0.2)
            self.assertIn("10.0.0.7", url)

    def test_sin_cache_usa_la_del_archivo(self):
        with mock.patch.object(A, "AV_URL", "http://10.0.0.2/x"), mock.patch.dict(A.DESP._AV, {"host": None}):
            self.assertEqual(A.av_url_actual(), "http://10.0.0.2/x")

    def test_refresco_en_otro_hilo(self):
        A._AV_FALLOS.update(n=0, buscado=0.0, hilo=None)
        lento = lambda *a, **k: time.sleep(0.5)
        with mock.patch.object(A.DESP, "av_host", side_effect=lento) as busca:
            t = time.monotonic()
            for _ in range(3):
                A.av_fallo(False)
            self.assertLess(time.monotonic() - t, 0.2)          # no esperó al avahi-browse
            A._AV_FALLOS["hilo"].join(2)
            busca.assert_called_once_with(refrescar=True)
        A.av_fallo(True)


class Espaciado(unittest.TestCase):
    def test_sin_resultado_espera_el_intervalo(self):
        reloj = [0.0]
        fn = mock.Mock(return_value=None)
        e = A.Espaciado(fn, 2.0, reloj=lambda: reloj[0])
        for t in (0, 0.5, 1.0, 1.5):
            reloj[0] = t
            self.assertIsNone(e())
        self.assertEqual(fn.call_count, 1)
        reloj[0] = 2.1
        e()
        self.assertEqual(fn.call_count, 2)

    def test_con_resultado_pregunta_siempre(self):
        fn = mock.Mock(return_value={"x": 1})
        e = A.Espaciado(fn, 2.0, reloj=lambda: 0.0)
        for _ in range(4):
            self.assertEqual(e(), {"x": 1})
        self.assertEqual(fn.call_count, 4)


class MemoriaAcotada(unittest.TestCase):
    def test_extra_conserva_las_ultimas_y_la_actual(self):
        extra = {f"{i:016x}": {"lyrics": "x"} for i in range(120)}
        actual = f"{0:016x}"                                    # la más vieja, pero suena ahora
        with mock.patch.object(A.S, "extra", extra), mock.patch.object(A.S, "key", actual), \
                mock.patch.dict(A._transient, {"a": 0, "b": time.time() + 999}, clear=True):
            A.recortar_memoria(guardar=50)
            self.assertLessEqual(len(A.S.extra), 50)
            self.assertIn(actual, A.S.extra)
            self.assertIn(f"{119:016x}", A.S.extra)             # la más reciente
            self.assertEqual(set(A._transient), {"b"})          # las vencidas se van


class Keepalive(unittest.TestCase):
    def test_activa_keepalive(self):
        with socket.socket() as s:
            B.keepalive(s)
            self.assertEqual(s.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE), 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                self.assertEqual(s.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE), B.KEEPALIVE_IDLE)

    def test_no_lanza_sin_socket(self):
        B.keepalive(None)


class ReleFiltrado(unittest.TestCase):
    def relay(self):
        visto = []
        r = B.UdpRelay("control", "10.0.0.5", "10.0.0.9", on_from_iphone=visto.append)
        r.transport = mock.Mock()
        r.av_port = 6001
        return r, visto

    def test_del_iphone_pasa(self):
        r, visto = self.relay()
        r.datagram_received(b"\x80\xd4" + b"\0" * 18, ("10.0.0.5", 50000))
        self.assertEqual(len(visto), 1)
        r.transport.sendto.assert_called_once()

    def test_de_un_extrano_se_tira(self):
        r, visto = self.relay()
        r.datagram_received(b"\x80\xd4" + b"\0" * 18, ("10.0.0.66", 50000))
        self.assertEqual(visto, [])
        r.transport.sendto.assert_not_called()


class BuferDeLaSala(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch("subprocess.Popen"):
            cls.P = cargar_sala_play()

    def test_recorta_a_lo_objetivo(self):
        buf = collections.deque([b"a" * 400, b"b" * 400, b"c" * 400])
        quedan, tirados = self.P.recortar(buf, 1200, max_bytes=1000, objetivo=500)
        self.assertEqual((quedan, tirados), (500, 700))
        self.assertEqual(b"".join(buf), b"b" * 100 + b"c" * 400)    # se tira lo más viejo

    def test_bajo_el_tope_no_toca(self):
        buf = collections.deque([b"a" * 400])
        self.assertEqual(self.P.recortar(buf, 400, max_bytes=1000, objetivo=500), (400, 0))

    def test_respeta_cuadros(self):
        buf = collections.deque([b"x" * 1003])
        quedan, _ = self.P.recortar(buf, 1003, max_bytes=1000, objetivo=501)
        self.assertEqual(quedan % self.P.FRAME, 0)


if __name__ == "__main__":
    unittest.main()
