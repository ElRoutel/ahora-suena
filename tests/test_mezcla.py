"""AutoMix: el puente mide la mezcla con el solape entre el fin de la anterior y el inicio de la nueva."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AHORA_AV_HOST", "127.0.0.1")
import ahora_av_bridge as B  # noqa: E402


def dmap(titulo, artista):
    def item(tag, v):
        v = v.encode()
        return tag.encode() + len(v).to_bytes(4, "big") + v
    cuerpo = item("minm", titulo) + item("asar", artista)
    return b"mlit" + len(cuerpo).to_bytes(4, "big") + cuerpo


def progress(s, c, e):
    B.on_request("SET_PARAMETER", {"content-type": "text/parameters"}, f"progress: {s}/{c}/{e}\r\n".encode())


def pista(t, a="X"):
    B.on_request("SET_PARAMETER", {"content-type": "application/x-dmap-tagged"}, dmap(t, a))


class Solape(unittest.TestCase):
    def test_valores_medidos(self):
        self.assertEqual(B.solape(497918529, 497713987), 4.64)       # Candy → LA INOCENTE
        self.assertEqual(B.solape(484941977, 484878859), 1.43)       # SACRIFICIO → ALMAS GEMELAS
        self.assertEqual(B.solape(456907191, 456905796), 0.0)        # álbum continuo (0.03 s)
        self.assertEqual(B.solape(495264673, 488714170), 0.0)        # salto (148 s)
        self.assertEqual(B.solape(100, 200), 0.0)                    # la nueva empieza después

    def test_vuelta_del_contador(self):
        self.assertEqual(B.solape(1000, (1000 - 2 * 44100) & 0xFFFFFFFF), 2.0)


class Puente(unittest.TestCase):
    def setUp(self):
        B.C.reset()

    def test_mezcla_por_pista(self):
        pista("A")
        progress(1000, 1000, 1000 + 200 * 44100)
        self.assertEqual(B.C.snapshot()["mezcla"], 0.0)
        pista("B")                                                    # AutoMix: 3 s antes del fin de A
        self.assertEqual(B.C.snapshot()["mezcla"], 0.0)               # hasta que llega su progress
        progress(1000 + 197 * 44100, 1000 + 197 * 44100, 1000 + 400 * 44100)
        self.assertEqual(B.C.snapshot()["mezcla"], 3.0)
        pista("C")                                                    # salto a mitad de B
        progress(1000 + 250 * 44100, 1000 + 250 * 44100, 1000 + 500 * 44100)
        self.assertEqual(B.C.snapshot()["mezcla"], 0.0)


if __name__ == "__main__":
    unittest.main()
