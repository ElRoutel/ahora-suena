"""Pruebas de ahora_tv.py contra una TV webOS falsa (websocket en 127.0.0.1; nunca la TV real).

    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from websockets.sync.server import serve  # noqa: E402

import ahora_tv as T  # noqa: E402
import ahora_despertar as D  # noqa: E402


class TVFalsa:
    """Imita la API SSAP: registro (con aviso si la clave no es la suya), primer plano, cambio de entrada."""

    def __init__(self, clave="clave-buena", app="com.webos.app.netflix", aceptar=True):
        self.clave, self.app, self.aceptar = clave, app, aceptar
        self.pedidos, self.avisos = [], 0
        self.srv = serve(self._sesion, "127.0.0.1", 0)
        self.puerto = self.srv.socket.getsockname()[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cerrar(self):
        self.srv.shutdown()

    def _sesion(self, ws):
        for raw in ws:
            m = json.loads(raw)
            if m["type"] == "register":
                p = m["payload"]
                assert p["manifest"]["signatures"][0]["signature"] == T._FIRMA
                if p.get("client-key") != self.clave:
                    self.avisos += 1
                    ws.send(json.dumps({"type": "response", "id": m["id"], "payload": {"pairingType": "PROMPT"}}))
                    if not self.aceptar:
                        continue
                ws.send(json.dumps({"type": "registered", "id": m["id"], "payload": {"client-key": self.clave}}))
                continue
            self.pedidos.append((m["uri"], m.get("payload")))
            ws.send(json.dumps({"type": "response", "id": "otro", "payload": {}}))  # ruido: otro id
            if m["uri"].endswith("getForegroundAppInfo"):
                r = {"returnValue": True, "appId": self.app}
            elif m["uri"].endswith("switchInput"):
                self.app = T.app_de_entrada(m["payload"]["inputId"])
                r = {"returnValue": True}
            elif m["uri"].endswith("turnOff"):
                r = {"returnValue": True}
            else:
                r = {"returnValue": False, "errorText": "no soportado"}
            ws.send(json.dumps({"type": "response", "id": m["id"], "payload": r}))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta = os.path.join(self.tmp.name, "tv-lg.json")
        self.p_ruta = mock.patch.object(T, "RUTA_CLAVE", self.ruta)
        self.p_ruta.start()

    def tearDown(self):
        self.p_ruta.stop()
        self.tmp.cleanup()

    def tv(self, **kw):
        tv = TVFalsa(**kw)
        self.addCleanup(tv.cerrar)
        return tv, (("ws", tv.puerto),)


class Vincular(Base):
    def test_aviso_y_clave_guardada(self):
        tv, pu = self.tv()
        with T.WebOS("127.0.0.1", None, pu) as c:
            clave = c.registrar(permitir_aviso=True)
        T.guardar_clave(clave)
        self.assertEqual(tv.avisos, 1)
        self.assertEqual(T.leer_clave(), "clave-buena")
        self.assertEqual(os.stat(self.ruta).st_mode & 0o777, 0o600)

    def test_sin_clave_no_lanza_el_aviso(self):
        tv, pu = self.tv()
        with T.WebOS("127.0.0.1", None, pu) as c, self.assertRaises(T.SinVincular):
            c.registrar()
        self.assertEqual(tv.avisos, 0)

    def test_clave_rechazada_no_espera_al_aviso(self):
        tv, pu = self.tv(aceptar=False)
        with T.WebOS("127.0.0.1", "vieja", pu, timeout=2) as c, self.assertRaises(T.SinVincular):
            c.registrar()


class Entrada(Base):
    def test_cambia_si_no_esta(self):
        tv, pu = self.tv()
        self.assertEqual(T.poner_entrada("127.0.0.1", "HDMI_1", "clave-buena", pu), "cambiada")
        self.assertIn(("ssap://tv/switchInput", {"inputId": "HDMI_1"}), tv.pedidos)

    def test_no_toca_si_ya_esta(self):
        tv, pu = self.tv(app="com.webos.app.hdmi1")
        self.assertEqual(T.poner_entrada("127.0.0.1", "HDMI_1", "clave-buena", pu), "ya")
        self.assertFalse([u for u, _ in tv.pedidos if u.endswith("switchInput")])

    def test_asegurar_sin_vincular_no_conecta(self):
        tv, pu = self.tv()
        with mock.patch.dict(os.environ, {"AHORA_TV_HOST": "127.0.0.1", "AHORA_TV_ENTRADA": "HDMI_1"}):
            self.assertIsNone(T.asegurar_entrada("prueba", espera=1, puertos=pu))
        self.assertEqual((tv.avisos, tv.pedidos), (0, []))

    def test_asegurar_espera_a_que_conteste(self):
        T.guardar_clave("clave-buena")
        tv, pu = self.tv()
        abierto = iter([False, False, True, True, True])
        with mock.patch.dict(os.environ, {"AHORA_TV_HOST": "127.0.0.1", "AHORA_TV_ENTRADA": "hdmi_1"}), \
                mock.patch.object(T, "puerto_abierto", lambda h, p, timeout=1.0: next(abierto)):
            self.assertEqual(T.asegurar_entrada("prueba", espera=10, paso=0.01, puertos=pu), "cambiada")
        self.assertEqual(tv.app, "com.webos.app.hdmi1")

    def test_asegurar_se_rinde_sin_lanzar(self):
        T.guardar_clave("clave-buena")
        with mock.patch.dict(os.environ, {"AHORA_TV_HOST": "127.0.0.1"}), \
                mock.patch.object(T, "puerto_abierto", return_value=False):
            self.assertIsNone(T.asegurar_entrada("prueba", espera=0.05, paso=0.01))

    def test_entrada_vacia_no_hace_nada(self):
        with mock.patch.dict(os.environ, {"AHORA_TV_HOST": "127.0.0.1", "AHORA_TV_ENTRADA": ""}):
            self.assertIsNone(T.asegurar_entrada("prueba"))

    def test_apagar(self):
        T.guardar_clave("clave-buena")
        tv, pu = self.tv()
        with mock.patch.dict(os.environ, {"AHORA_TV_HOST": "127.0.0.1"}), \
                mock.patch.object(T, "PUERTOS", pu):
            self.assertTrue(T.apagar_tv())
        self.assertIn(("ssap://system/turnOff", None), tv.pedidos)


class EnElDespertar(unittest.TestCase):
    ENV = {"AHORA_TV_HOST": "tv.prueba", "AHORA_TV_MAC": "", "AHORA_SALA_IP": "", "AHORA_SALA_MAC": "",
           "AHORA_AV_URL": "", "AHORA_DESPERTAR": "1", "AHORA_TV_ENTRADA": "HDMI_1"}

    def test_pone_la_entrada_aunque_todo_este_encendido(self):
        h = mock.Mock()
        with mock.patch.dict(os.environ, self.ENV), mock.patch.object(D, "tomar_turno", return_value=True), \
                mock.patch.object(D, "comprobar", return_value={"tv": True, "sala": True, "av": None,
                                                                 "av_power": None}), \
                mock.patch.object(T, "asegurar_entrada_en_hilo", return_value=h) as a:
            D.despertar("prueba")
        a.assert_called_once_with("prueba")
        h.join.assert_called_once()

    def test_sin_entrada_no_llama(self):
        env = dict(self.ENV, AHORA_TV_ENTRADA="")
        with mock.patch.dict(os.environ, env), mock.patch.object(T, "asegurar_entrada_en_hilo") as a:
            self.assertIsNone(D.tv_entrada_en_hilo("prueba"))
        a.assert_not_called()


if __name__ == "__main__":
    unittest.main()
