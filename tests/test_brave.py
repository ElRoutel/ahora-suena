"""Fuente «brave»: Apple Music web en Brave, leída del now.json de la extensión."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ahora_suena as a


class Brave(unittest.TestCase):
    def setUp(self):
        self.f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        a.BRAVE_NOW, a.BRAVE = self.f.name, True
        a._brave.update(key=None, pos=0.0, at=0.0)

    def tearDown(self):
        os.unlink(self.f.name)

    def escribe(self, t, pos, playing=True, title="X"):
        with open(self.f.name, "w") as f:
            json.dump({"title": title, "artist": "A", "album": "B", "songId": "1", "durationMs": 200000,
                       "positionSec": pos, "isPlaying": playing, "rate": 1.0, "ts": t * 1000, "at": t * 1000}, f)

    def test_extrapola_desde_ts(self):
        self.escribe(1000.0, 50.0)
        meta, playing, pos, dur = a.brave_get(1002.5)
        self.assertEqual((meta["title"], playing, dur), ("X", True, 200.0))
        self.assertAlmostEqual(pos, 52.5)

    def test_suaviza_segundos_enteros(self):
        self.escribe(1000.0, 50.0)
        a.brave_get(1000.3)                       # 50.3
        self.escribe(1001.9, 51.0)                # MusicKit redondeó: diría 51.1
        self.assertAlmostEqual(a.brave_get(1002.0)[2], 52.0)   # 50.3 + 1.7 s, no 51.1

    def test_salto_real_se_respeta(self):
        self.escribe(1000.0, 50.0)
        a.brave_get(1000.0)
        self.escribe(1001.0, 120.0)               # el usuario adelantó
        self.assertAlmostEqual(a.brave_get(1001.0)[2], 120.0)

    def test_viejo_o_apagado(self):
        self.escribe(1000.0, 50.0)
        self.assertIsNone(a.brave_get(1020.0))
        a.BRAVE = False
        self.assertIsNone(a.brave_get(1000.0))

    def test_pausado_no_avanza(self):
        self.escribe(1000.0, 50.0, playing=False)
        self.assertEqual(a.brave_get(1005.0)[1:3], (False, 50.0))


if __name__ == "__main__":
    unittest.main()
