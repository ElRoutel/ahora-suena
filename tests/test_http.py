"""Servidor HTTP de la pantalla: rangos (video en bucle) y conexiones persistentes (túnel SSH)."""
import http.client
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ahora_suena as A  # noqa: E402

KEY = "0123456789abcdef"
DATOS = bytes(range(256)) * 40          # 10 240 bytes


class Rango(unittest.TestCase):
    """rango(cabecera, tamaño) → None (todo), (inicio, fin) o False (416)."""

    def test_sin_cabecera(self):
        self.assertIsNone(A.rango("", 100))
        self.assertIsNone(A.rango("items=0-1", 100))

    def test_validos(self):
        self.assertEqual(A.rango("bytes=0-", 100), (0, 99))
        self.assertEqual(A.rango("bytes=10-19", 100), (10, 19))
        self.assertEqual(A.rango("bytes=90-500", 100), (90, 99))     # fin de más: se recorta
        self.assertEqual(A.rango("bytes=-10", 100), (90, 99))
        self.assertEqual(A.rango("bytes=-500", 100), (0, 99))        # sufijo mayor que el archivo: todo

    def test_invalidos(self):
        for h in ("bytes=100-", "bytes=500-", "bytes=50-10", "bytes=-0", "bytes=-"):
            self.assertIs(A.rango(h, 100), False, h)


class Servidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        cls.tmp.write(DATOS); cls.tmp.close()
        cls.p = mock.patch.dict(A.S.extra, {KEY: {"cover": cls.tmp.name}})
        cls.p.start()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), A.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); cls.p.stop(); os.unlink(cls.tmp.name)

    def pedir(self, c, rng=None):
        c.request("GET", f"/cover?id={KEY}", headers={"Range": rng} if rng else {})
        r = c.getresponse()
        return r, r.read()

    def con(self):
        return http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)

    def test_completo(self):
        r, b = self.pedir(self.con())
        self.assertEqual((r.status, b), (200, DATOS))

    def test_rango(self):
        r, b = self.pedir(self.con(), "bytes=100-199")
        self.assertEqual(r.status, 206)
        self.assertEqual(b, DATOS[100:200])
        self.assertEqual(r.getheader("Content-Range"), f"bytes 100-199/{len(DATOS)}")

    def test_rango_invalido_da_416(self):
        for h in ("bytes=99999999-", "bytes=500-100", "bytes=-0"):
            r, b = self.pedir(self.con(), h)
            self.assertEqual(r.status, 416, h)
            self.assertEqual(r.getheader("Content-Range"), f"bytes */{len(DATOS)}")

    def test_conexion_persistente(self):
        c = self.con()
        self.pedir(c)
        sock = c.sock
        self.assertIsNotNone(sock, "el servidor cerró la conexión (HTTP/1.0)")
        r, _ = self.pedir(c, "bytes=0-9")
        self.assertEqual(r.status, 206)
        self.assertIs(c.sock, sock)                 # misma conexión TCP
        c.request("GET", "/status"); r = c.getresponse(); r.read()
        self.assertEqual(r.status, 200)
        self.assertIs(c.sock, sock)


if __name__ == "__main__":
    unittest.main()
