"""Caché: letras de LRCLIB en disco, tope de tamaño en PC1 y portadas/videos guardados por la TV (immutable)."""
import http.client
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ahora_suena as A  # noqa: E402

META = {"title": "Canción", "artist": "Alguien", "album": "Disco"}
LETRA = {"synced": "[00:01.00] hola", "plain": "hola", "provider": "lrclib"}
NADA = {"synced": None, "plain": None, "provider": None}


class LrclibEnDisco(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.p = mock.patch.object(A, "CACHE", self.d.name)
        self.p.start()

    def tearDown(self):
        self.p.stop(); self.d.cleanup()

    def test_segunda_vez_no_pide(self):
        with mock.patch.object(A, "lrclib", return_value=dict(LETRA)) as red:
            self.assertEqual(A.lrclib_guardada("k1", META, 200)["synced"], LETRA["synced"])
            self.assertEqual(A.lrclib_guardada("k1", META, 200)["synced"], LETRA["synced"])
        red.assert_called_once()

    def test_no_encontrada_vale_una_semana(self):
        with mock.patch.object(A, "lrclib", return_value=dict(NADA)) as red:
            A.lrclib_guardada("k2", META, 200)
            A.lrclib_guardada("k2", META, 200)
            self.assertEqual(red.call_count, 1)
            p = os.path.join(self.d.name, "k2.lrc.json")
            viejo = time.time() - A.NOTFOUND_TTL - 10
            os.utime(p, (viejo, viejo))
            A.lrclib_guardada("k2", META, 200)
            self.assertEqual(red.call_count, 2)

    def test_error_de_red_no_se_guarda(self):
        with mock.patch.object(A, "lrclib", side_effect=lambda *a: dict(NADA, error=True)) as red:
            r = A.lrclib_guardada("k3", META, 200)
            A.lrclib_guardada("k3", META, 200)
        self.assertEqual(red.call_count, 2)
        self.assertNotIn("error", r)
        self.assertFalse(os.path.exists(os.path.join(self.d.name, "k3.lrc.json")))


class Tope(unittest.TestCase):
    def test_borra_lo_mas_viejo_hasta_caber(self):
        with tempfile.TemporaryDirectory() as d:
            rutas = []
            for i in range(5):                                  # 5 archivos de 100 bytes, del más viejo al más nuevo
                p = os.path.join(d, f"am-{i}-640.mp4")
                open(p, "wb").write(b"x" * 100)
                os.utime(p, (1000 + i, 1000 + i))
                rutas.append(p)
            otro = os.path.join(d, "am-9-cover.jpg")            # no es de ahora-suena: no se toca
            open(otro, "wb").write(b"x" * 1000)
            os.utime(otro, (1, 1))
            borrados = A.podar([(d, r"am-\d+-640\.mp4")], 250, proteger={rutas[0]})
            self.assertEqual(borrados, 3)
            self.assertTrue(os.path.exists(rutas[0]))           # protegido (suena ahora) aunque sea el más viejo
            self.assertEqual([os.path.exists(p) for p in rutas[1:]], [False, False, False, True])
            self.assertTrue(os.path.exists(otro))

    def test_bajo_el_tope_no_borra(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "a.pict"), "wb").write(b"x" * 10)
            self.assertEqual(A.podar([(d, r".*\.pict")], 100), 0)


class GuardadoEnLaTv(unittest.TestCase):
    KEY = "0123456789abcdef"

    @classmethod
    def setUpClass(cls):
        cls.f = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        cls.f.write(b"\xff\xd8" + b"x" * 2000); cls.f.close()
        cls.p = mock.patch.dict(A.S.extra, {cls.KEY: {"cover": cls.f.name, "video": cls.f.name}})
        cls.p.start()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), A.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); cls.p.stop(); os.unlink(cls.f.name)

    def cache(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        c.request("GET", path); r = c.getresponse(); r.read()
        return r.getheader("Cache-Control")

    def test_con_version_en_la_url_es_inmutable(self):
        self.assertIn("immutable", self.cache(f"/cover?id={self.KEY}&s=apple-123&t=0"))
        self.assertIn("immutable", self.cache(f"/motion?id={self.KEY}&a=123&s=640"))

    def test_sin_version_no(self):
        self.assertNotIn("immutable", self.cache(f"/cover?id={self.KEY}"))
        self.assertNotIn("immutable", self.cache(f"/cover?id={self.KEY}&s="))


if __name__ == "__main__":
    unittest.main()
