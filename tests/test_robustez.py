"""Títulos del Yamaha con entidades dobles y anuncio mDNS que se relanza."""
import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AHORA_AV_HOST", "127.0.0.1")
import ahora_suena as A  # noqa: E402
import ahora_av_bridge as B  # noqa: E402


class Desescapar(unittest.TestCase):
    def test_entidad_doble(self):
        self.assertEqual(A.desescapar("Omar Courtz &amp;amp; Arca"), "Omar Courtz & Arca")

    def test_simple_y_limpio(self):
        self.assertEqual(A.desescapar("A &amp; B &lt;3"), "A & B <3")
        self.assertEqual(A.desescapar("Rock & Roll"), "Rock & Roll")


class Anuncio(unittest.TestCase):
    def test_se_relanza_si_muere(self):
        lanzados = []

        class Falso:
            def __init__(self, *a, **k):
                lanzados.append(self)
                self.returncode = None if len(lanzados) > 1 else 1

            def poll(self):
                return self.returncode

            def terminate(self):
                pass

        async def correr():
            with mock.patch.object(B.subprocess, "Popen", Falso), mock.patch.object(B, "ANUNCIO_REVISAR", 0.05), \
                    mock.patch.object(B, "RTSP_PORT", 0), mock.patch.object(B, "HTTP_PORT", 0), \
                    mock.patch.object(B, "yamaha_txt", return_value=[]), \
                    mock.patch.object(B, "av_host", return_value="127.0.0.1"), \
                    mock.patch.object(B, "av_port", return_value=1):
                t = asyncio.create_task(B.main())
                await asyncio.sleep(0.3)
                os.kill(os.getpid(), __import__("signal").SIGTERM)
                await asyncio.wait_for(t, 2)

        asyncio.run(correr())
        self.assertEqual(len(lanzados), 2)       # el primero murió, el segundo quedó vivo


if __name__ == "__main__":
    unittest.main()
