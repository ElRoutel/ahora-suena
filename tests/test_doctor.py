"""ahora-doctor: lectura de ahora.env, puente viejo sin /salud, receptor sin IP y esperar antes de reiniciar."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ahora_doctor as D  # noqa: E402

ANUNCIOS = [{"nombre": "AA@Sala (Yamaha)", "ip": "10.0.0.5", "puerto": 5200, "txt": {"am": "RX-V477"}},
            {"nombre": "BB@RX-V477 X", "ip": "10.0.0.8", "puerto": 1026, "txt": {"am": "RX-V477"}}]
ENV = {"AHORA_BRIDGE_NAME": "Sala (Yamaha)", "AHORA_AV_MODEL": "RX-V477", "AHORA_AV_URL": "http://10.0.0.8/x"}


def revisar(salud, anuncios=ANUNCIOS, env=ENV):
    def gj(url, timeout=3):
        if url.endswith("/salud"):
            return salud
        return {"connected": False, "active": False}
    inf = D.Informe()
    with mock.patch.object(D, "get_json", gj), mock.patch.object(D, "raop", return_value=anuncios), \
            mock.patch.object(D, "unidad", return_value=("active", None)), \
            mock.patch.object(D, "run", return_value=(0, "1\n", "")):
        D.revisar_pc(inf, env)
    return inf


def sintomas(inf):
    return {i["sintoma"] for i in inf.items if i["estado"] in ("aviso", "falla")}


class Doctor(unittest.TestCase):
    def test_env_con_comillas(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write('A="Sala (Yamaha)"\nB=simple\n# C=no\n')
        try:
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(D.leer_env(f.name), {"A": "Sala (Yamaha)", "B": "simple"})
        finally:
            os.unlink(f.name)

    def test_todo_bien(self):
        inf = revisar({"av_host": "10.0.0.8", "av_port": 1026, "anuncio_vivo": True, "codigo_nuevo": False})
        self.assertNotIn("S03", sintomas(inf))
        self.assertNotIn("S18", sintomas(inf))

    def test_puente_viejo_sin_salud(self):
        inf = revisar({"connected": True})          # contesta /status a cualquier ruta
        self.assertIn("S22", sintomas(inf))
        self.assertNotIn("S03", sintomas(inf))

    def test_puerto_distinto_y_anuncio_caido(self):
        inf = revisar({"av_host": "10.0.0.8", "av_port": 1024, "anuncio_vivo": False, "codigo_nuevo": False})
        self.assertTrue({"S03", "S18"} <= sintomas(inf))

    def test_receptor_link_local(self):
        an = [ANUNCIOS[0], dict(ANUNCIOS[1], ip="169.254.3.4")]
        inf = revisar({"av_host": "169.254.3.4", "av_port": 1026, "anuncio_vivo": True}, anuncios=an)
        self.assertIn("S03", sintomas(inf))
        self.assertFalse(any("169.254" in i["detalle"] for i in inf.items))   # no imprime IPs

    def test_no_reinicia_con_musica(self):
        with mock.patch.object(D, "sin_musica", return_value=False), mock.patch.object(D, "run") as run, \
                mock.patch.object(D.time, "sleep"):
            self.assertEqual(D.esperar_y_reiniciar(["x"], max_espera=-1), 3)
            run.assert_not_called()

    def test_reinicia_sin_musica(self):
        with mock.patch.object(D, "sin_musica", return_value=True), \
                mock.patch.object(D, "run", return_value=(0, "", "")) as run, \
                mock.patch.object(D, "unidad", return_value=("active", None)), mock.patch.object(D.time, "sleep"):
            self.assertEqual(D.esperar_y_reiniciar(["ahora-suena"]), 0)
            run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
