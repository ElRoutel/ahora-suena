"""Efectos estilo Apple Music de la página (?fx=…): el bloque puro FX de web/index.html, corrido con node."""
import json
import os
import shutil
import subprocess
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node") or ("/usr/bin/node" if os.path.exists("/usr/bin/node") else None)


def bloque_fx():
    with open(os.path.join(RAIZ, "web", "index.html"), encoding="utf-8") as f:
        html = f.read()
    ini = html.index("// ---8<--- FX")
    fin = html.index("// ---8<--- fin FX")
    return html[ini:fin]


def js(expr):
    """Evalúa `expr` con FX definido y devuelve el resultado (JSON)."""
    src = bloque_fx() + f"\nprocess.stdout.write(JSON.stringify({expr}));\n"
    r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=20)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "sin node")
class Efectos(unittest.TestCase):
    def test_resorte_rebota_y_se_asienta(self):
        r = js("FX.resorte()")
        n = r["n"]
        self.assertEqual(n[0], 1)
        self.assertEqual(n[-1], 0)
        self.assertLess(min(n), -0.005)              # se pasa (asentamiento) …
        self.assertGreater(min(n), -0.03)            # … apenas (0.62 daba −8 %: exagerado en la TV)
        self.assertTrue(800 <= r["dur"] <= 1400, r["dur"])
        self.assertTrue(all(abs(x) < 0.02 for x in n[-8:]))

    def test_resorte_sin_rebote_si_esta_muy_amortiguado(self):
        n = js("FX.resorte(0.99, 1.4).n")
        self.assertGreater(min(n), -0.01)

    def test_retraso_escalonado(self):
        d = js("[0,1,2,3,4,5,6,20].map(j => FX.retraso(j, 3))")
        self.assertEqual(d[:3], [0, 0, 0])            # las de arriba salen juntas
        self.assertEqual(d[3], 30)                     # la actual
        self.assertEqual(d[4:7], [60, 90, 120])        # las de abajo, cada vez más tarde
        self.assertEqual(d[7], 180)                    # con tope

    def test_palabra_larga(self):
        self.assertEqual(js("[FX.esLarga(10, 10.5), FX.esLarga(10, 10.9), FX.esLarga(3, 5)]"), [False, True, True])

    def test_envolvente(self):
        g = js("[9, 10, 10.5, 11, 11.25, 11.5, 13].map(p => FX.envolvente(p, 10, 11))")
        self.assertEqual(g[0], 0)
        self.assertEqual(g[1], 0)
        self.assertAlmostEqual(g[2], 0.5)
        self.assertEqual(g[3], 1)
        self.assertAlmostEqual(g[4], 0.5)
        self.assertEqual(g[5], 0)
        self.assertEqual(g[6], 0)

    def test_banderas(self):
        b = js("['', '?fx=1', '?fx=2', '?fx=muelle,brillo', '?fx=1,crece', '?fx=nada', '?ritmo=0&fx=2']"
               ".map(s => [...FX.banderas(s)].sort())")
        self.assertEqual(b[0], [])
        self.assertEqual(b[1], ["desenfoque"])
        self.assertEqual(b[2], ["brillo", "crece", "muelle"])
        self.assertEqual(b[3], ["brillo", "muelle"])
        self.assertEqual(b[4], ["crece", "desenfoque"])
        self.assertEqual(b[5], [])
        self.assertEqual(b[6], ["brillo", "crece", "muelle"])


if __name__ == "__main__":
    unittest.main()
