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
        self.assertEqual(d[3], 50)                     # la actual
        self.assertEqual(d[4:7], [97, 143, 185])       # las de abajo: +50, +47.5, +45… (paso −5 % por línea)
        self.assertEqual(d[7], 337)                    # tope a las 8 líneas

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
        self.assertEqual(b[2], ["brillo", "crece", "escala", "muelle"])
        self.assertEqual(b[3], ["brillo", "muelle"])
        self.assertEqual(b[4], ["crece", "desenfoque"])
        self.assertEqual(b[5], [])
        self.assertEqual(b[6], ["brillo", "crece", "escala", "muelle"])

    def test_adelanto_segun_hueco(self):
        ls = "[{t:0,e:2},{t:2.05,e:4},{t:4.3,e:6},{t:9,e:10},{t:12}]"
        a = js(f"[0,1,2,3,4].map(i => FX.adelanto({ls}, i))")
        self.assertEqual(a[0], 0.12)                   # primera línea: lo de antes
        self.assertEqual(a[1], 0.12)                   # hueco 0.05 s: mínimo
        self.assertAlmostEqual(a[2], 0.3)              # hueco 0.3 s: todo el hueco (no pisa la anterior)
        self.assertEqual(a[3], 0.5)                    # hueco largo: tope 0.5 s
        self.assertEqual(a[4], 0.5)

    def test_linea_actual_anticipada(self):
        ls = "[{t:1,e:3},{t:5,e:7},{t:7.1,e:9}]"
        r = js(f"[0, 0.9, 2.9, 4.49, 4.5, 6.95, 6.98, 20].map(p => FX.lineaActual({ls}, p))")
        self.assertEqual(r, [-1, 0, 0, 0, 1, 1, 2, 2])

    def test_relleno_empieza_antes_y_termina_al_final(self):
        r = js("[0.85, 0.9, 1.0, 1.5, 2.0, 2.5].map(p => +FX.relleno(p, 1, 2).toFixed(3))")
        self.assertEqual(r[0], 0)                      # antes del 10 % previo: vacío
        self.assertEqual(r[1], 0)                      # justo al 10 % previo
        self.assertAlmostEqual(r[2], 0.091, places=3)  # al cantarse ya va entrando
        self.assertEqual(r[4], 1)                      # lleno al terminar la palabra
        self.assertEqual(r[5], 1)


if __name__ == "__main__":
    unittest.main()
