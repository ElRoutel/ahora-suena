"""Pruebas de ahora_av.py contra un Yamaha falso (servidor HTTP local que contesta YNC como el RX-V477).

python3 -m unittest tests.test_ahora_av -v
Lo que se simula es lo que documenta docs/yamaha-av.md; no sustituye probarlo con el AV real.
"""
import contextlib
import io
import os
import re
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ahora_av  # noqa: E402

ITEMS_ENTRADA = [("HDMI1", "PC Sala"), ("HDMI2", "HDMI2"), ("AV1", "AV1"), ("TUNER", "TUNER"),
                 ("AirPlay", "AirPlay"), ("NET RADIO", "NET RADIO")]
ITEMS_ESCENA = [("Scene 1", "BD/DVD"), ("Scene 2", "TV"), ("Scene 3", "NET"), ("Scene 4", "RADIO")]
DESC = """<?xml version="1.0" encoding="utf-8"?>
<Unit_Description Version="1.2" Unit_Name="RX-V477">
 <Menu Func="Unit" YNC_Tag="System">
  <Menu Func="Config" YNC_Tag="Config"><Cmd_List><Define ID="G1">System,Config</Define></Cmd_List></Menu>
 </Menu>
 <Menu Func="Subunit" YNC_Tag="Main_Zone">
  <Cmd_List><Define ID="P1">Main_Zone,Power_Control,Power</Define><Define ID="P2">Main_Zone,Volume,Lvl</Define></Cmd_List>
 </Menu>
</Unit_Description>"""


class AVFalso:
    def __init__(self):
        self.power, self.vol, self.mute, self.entrada, self.netsb = "On", -370, "Off", "AirPlay", "On"
        self.puts = []


def respuesta(av, cuerpo):
    cmd = re.search(r'cmd="(\w+)"', cuerpo).group(1)
    ok = lambda dentro="": f'<YAMAHA_AV rsp="{cmd}" RC="0">{dentro}</YAMAHA_AV>'  # noqa: E731
    if cmd == "PUT":
        av.puts.append(cuerpo)
        if m := re.search(r"<Power>(\w+)</Power>", cuerpo):
            av.power = m.group(1)
        elif m := re.search(r"<Lvl><Val>(-?\d+)</Val>", cuerpo):
            av.vol = int(m.group(1))
        elif m := re.search(r"<Mute>(\w+)</Mute>", cuerpo):
            av.mute = m.group(1)
        elif m := re.search(r"<Input_Sel>([^<]+)</Input_Sel>", cuerpo):
            if m.group(1) not in [p for p, _ in ITEMS_ENTRADA]:
                return '<YAMAHA_AV rsp="PUT" RC="4"></YAMAHA_AV>'
            av.entrada = m.group(1)
        elif m := re.search(r"<Network_Standby>(\w+)</Network_Standby>", cuerpo):
            av.netsb = m.group(1)
        elif "<Scene_Load>" not in cuerpo:
            return '<YAMAHA_AV rsp="PUT" RC="3"></YAMAHA_AV>'
        return ok()
    if "<Basic_Status>" in cuerpo:
        return ok(f"<Main_Zone><Basic_Status><Power_Control><Power>{av.power}</Power><Sleep>Off</Sleep>"
                  f"</Power_Control><Volume><Lvl><Val>{av.vol}</Val><Exp>1</Exp><Unit>dB</Unit></Lvl>"
                  f"<Mute>{av.mute}</Mute></Volume><Input><Input_Sel>{av.entrada}</Input_Sel>"
                  f"<Input_Sel_Item_Info><Param>{av.entrada}</Param><Title>{av.entrada}</Title>"
                  f"</Input_Sel_Item_Info></Input><Surround><Program_Sel><Current><Straight>On</Straight>"
                  f"<Sound_Program>Standard</Sound_Program></Current></Program_Sel></Surround>"
                  f"</Basic_Status></Main_Zone>")
    if "<Input_Sel_Item>" in cuerpo:
        its = "".join(f"<Item_{i}><Param>{p}</Param><RW>RW</RW><Title>{t}</Title></Item_{i}>"
                      for i, (p, t) in enumerate(ITEMS_ENTRADA, 1))
        return ok(f"<Main_Zone><Input><Input_Sel_Item>{its}</Input_Sel_Item></Input></Main_Zone>")
    if "<Scene_Sel_Item>" in cuerpo:
        its = "".join(f"<Item_{i}><Param>{p}</Param><RW>W</RW><Title>{t}</Title></Item_{i}>"
                      for i, (p, t) in enumerate(ITEMS_ESCENA, 1))
        return ok(f"<Main_Zone><Scene><Scene_Sel_Item>{its}</Scene_Sel_Item></Scene></Main_Zone>")
    if "<Network_Standby>" in cuerpo:
        return ok(f"<System><Misc><Network><Network_Standby>{av.netsb}</Network_Standby></Network></Misc></System>")
    return '<YAMAHA_AV rsp="GET" RC="2"></YAMAHA_AV>'


class BaseAV(unittest.TestCase):
    def setUp(self):
        av = self.av = AVFalso()

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                cuerpo = respuesta(av, self.rfile.read(n).decode())
                self._mandar(cuerpo)

            def do_GET(self):
                self._mandar(DESC if self.path.endswith("desc.xml") else "", 200 if "desc" in self.path else 404)

            def _mandar(self, cuerpo, codigo=200):
                b = cuerpo.encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "text/xml")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self.srv.server_port}"
        self.env = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("AHORA_AV")}

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        os.environ.update(self.env)
        ahora_av._HOST_FORZADO["host"] = None

    def correr(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ahora_av.main(["--host", self.host, *args])
        return rc, out.getvalue(), err.getvalue()


class Prueba(BaseAV):
    # --- XML ---
    def test_armar(self):
        self.assertEqual(ahora_av.armar("GET", "Main_Zone/Basic_Status"),
                         '<YAMAHA_AV cmd="GET"><Main_Zone><Basic_Status>GetParam</Basic_Status></Main_Zone></YAMAHA_AV>')
        self.assertIn("<Input_Sel>NET RADIO</Input_Sel>", ahora_av.armar("PUT", "Main_Zone/Input/Input_Sel", "NET RADIO"))
        self.assertIn("&lt;x&gt;", ahora_av.armar("PUT", "Main_Zone/X", "<x>"))
        with self.assertRaises(ValueError):
            ahora_av.armar("PUT", "Main_Zone/<b>", "x")

    def test_nivel_y_redondeo(self):
        self.assertEqual(ahora_av.nivel_xml(-35.5), "<Lvl><Val>-355</Val><Exp>1</Exp><Unit>dB</Unit></Lvl>")
        self.assertEqual(ahora_av.redondear_db(-35.3), -35.5)
        self.assertEqual(ahora_av.redondear_db(-200), -80.0)
        self.assertEqual(ahora_av.redondear_db(40), 16.5)

    # --- órdenes contra el AV falso ---
    def test_estado(self):
        rc, out, _ = self.correr("estado")
        self.assertEqual(rc, 0)
        self.assertIn("power    On", out)
        self.assertIn("-37.0 dB", out)
        self.assertIn("Straight", out)

    def test_apagar_y_encender(self):
        self.assertEqual(self.correr("apagar")[1].strip(), "standby")
        self.assertEqual(self.av.power, "Standby")
        self.assertEqual(self.correr("apagar")[1].strip(), "ya estaba en standby")
        self.assertEqual(self.correr("encender")[1].strip(), "encendido")
        self.assertEqual(self.av.power, "On")

    def test_volumen(self):
        self.assertEqual(self.correr("volumen", "-40")[1].strip(), "-40.0 dB")
        self.assertEqual(self.av.vol, -400)
        self.assertEqual(self.correr("volumen", "subir", "2.5")[1].strip(), "-37.5 dB")
        self.assertEqual(self.correr("volumen", "bajar")[1].strip(), "-38.5 dB")

    def test_volumen_tope(self):
        rc, _, err = self.correr("volumen", "-5")
        self.assertEqual(rc, 1)
        self.assertIn("AHORA_AV_VOL_MAX", err)
        self.assertEqual(self.av.vol, -370)
        self.assertEqual(self.correr("volumen", "-5", "--forzar")[1].strip(), "-5.0 dB")

    def test_mute_alterna(self):
        self.assertEqual(self.correr("mute")[1].strip(), "mute")
        self.assertEqual(self.correr("mute")[1].strip(), "sin mute")
        self.assertEqual(self.correr("mute", "on")[1].strip(), "mute")

    def test_entradas(self):
        rc, out, _ = self.correr("entradas")
        self.assertIn("HDMI1", out)
        self.assertIn("PC Sala", out)
        self.assertRegex(out, r"\* AirPlay")
        self.assertEqual(self.correr("entrada", "hdmi 1")[1].strip(), "entrada: HDMI1")
        self.assertEqual(self.correr("entrada", "pc sala")[1].strip(), "entrada: HDMI1")
        self.assertEqual(self.correr("entrada", "net_radio")[1].strip(), "entrada: NET RADIO")
        rc, _, err = self.correr("entrada", "HDMI9")
        self.assertEqual(rc, 1)
        self.assertIn("RC=4", err)

    def test_escena(self):
        self.correr("escena", "2")
        self.assertIn("<Scene_Load>Scene 2</Scene_Load>", self.av.puts[-1])
        self.correr("escena", "bd/dvd")
        self.assertIn("<Scene_Load>Scene 1</Scene_Load>", self.av.puts[-1])

    def test_standby_red(self):
        self.assertIn("On", self.correr("standby-red")[1])
        self.assertIn("Off", self.correr("standby-red", "off")[1])
        self.assertEqual(self.av.netsb, "Off")

    def test_ync_crudo(self):
        rc, out, _ = self.correr("ync", "GET", "Main_Zone/Basic_Status")
        self.assertEqual(rc, 0)
        self.assertIn("<Power>On</Power>", out)

    def test_desc(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "desc.xml")
            rc, out, _ = self.correr("desc", ruta)
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.exists(ruta))
        for r in ("Main_Zone/Power_Control/Power", "Main_Zone/Volume/Lvl", "System/Config"):
            self.assertIn(r, out.split())

    def test_no_contesta(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = ahora_av.main(["--host", "127.0.0.1:1", "estado"])
        self.assertEqual(rc, 1)
        self.assertIn("no contesta", err.getvalue())


PACTL_FALSO = r"""#!/usr/bin/env python3
import json, os, sys
ruta = os.environ["PACTL_FALSO"]
e = json.load(open(ruta))
a = sys.argv[1:]
def guardar(): json.dump(e, open(ruta, "w"))
sinks = [("alsa_output.pci-0000_0c_00.4.analog-stereo", "Bocinas PC")]
if e["raop"]:
    sinks += [("raop_sink.RX-V477.local.192.168.1.141.1026", "RAOP: Sala RX-V477"),
              ("raop_sink.archlinux.local.192.168.1.136.5200", "RAOP: Sala (Yamaha)")]
if a == ["list", "sinks"]:
    for n, d in sinks: print(f"Sink #1\n\tState: IDLE\n\tName: {n}\n\tDescription: {d}\n")
elif a == ["get-default-sink"]: print(e["default"])
elif a == ["list", "short", "modules"]:
    print("536870912\tlibpipewire-module-rt\t\t")
    if e["raop"]: print(f"{e['raop']}\tmodule-raop-discover\t\t")
elif a == ["list", "short", "sink-inputs"]: print("77\t53\t-\tPipeWire\tfloat32le 2ch 48000Hz")
elif a[:1] == ["load-module"]: e["raop"] = "4242"; guardar(); print("4242")
elif a[:1] == ["unload-module"]:
    if e.get("fijo"): print("Failure: No such entity", file=sys.stderr); sys.exit(1)
    e["raop"] = None; guardar()
elif a[:1] == ["set-default-sink"]: e["default"] = a[1]; guardar()
elif a[:1] == ["move-sink-input"]: e["movido"] = a[2]; guardar()
elif a[:1] == ["suspend-sink"]: e["suspend"] = a[1:]; guardar()
else: print("?", a, file=sys.stderr); sys.exit(1)
"""


class SalidaPC(BaseAV):
    """El switch PC 1 → AV con un pactl falso (PipeWire) y el Yamaha falso."""

    def setUp(self):
        super().setUp()
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        bin_ = os.path.join(self.tmp.name, "bin")
        os.makedirs(bin_)
        with open(os.path.join(bin_, "pactl"), "w") as f:
            f.write(PACTL_FALSO)
        os.chmod(os.path.join(bin_, "pactl"), 0o755)
        self.est = os.path.join(self.tmp.name, "pactl.json")
        self.poner({"raop": None, "default": "alsa_output.pci-0000_0c_00.4.analog-stereo"})
        self.viejo = {k: os.environ.get(k) for k in ("PATH", "PACTL_FALSO")}
        os.environ["PATH"] = bin_ + os.pathsep + os.environ["PATH"]
        os.environ["PACTL_FALSO"] = self.est
        ahora_av.RUTA_SALIDA = os.path.join(self.tmp.name, "salida.json")
        ahora_av._ANUNCIO["a"] = None
        self.sleep_orig = ahora_av.time.sleep
        ahora_av.time.sleep = lambda s: None

    def tearDown(self):
        ahora_av.time.sleep = self.sleep_orig
        for k, v in self.viejo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()
        super().tearDown()

    def poner(self, d):
        import json
        with open(self.est, "w") as f:
            json.dump(d, f)

    def leer(self):
        import json
        with open(self.est) as f:
            return json.load(f)

    def test_on_y_off(self):
        self.av.power, self.av.entrada = "Standby", "HDMI1"
        rc, out, err = self.correr("salida", "on")
        self.assertEqual(rc, 0, err)
        e = self.leer()
        self.assertEqual(e["default"], "raop_sink.RX-V477.local.192.168.1.141.1026")  # no el puente
        self.assertEqual(e["movido"], e["default"])
        self.assertEqual(self.av.power, "On")
        self.assertEqual(self.av.entrada, "AirPlay")
        self.assertIn("AV en standby", self.correr("salida")[1])                    # sin argumento alterna
        e = self.leer()
        self.assertEqual(e["default"], "alsa_output.pci-0000_0c_00.4.analog-stereo")
        self.assertIsNone(e["raop"])
        self.assertEqual(self.av.power, "Standby")

    def test_estado_json(self):
        import json
        d = json.loads(self.correr("salida", "estado", "--json")[1])
        self.assertEqual(d["activa"], "pc")
        self.assertFalse(d["raop_cargado"])

    def test_modulo_fijo_en_config(self):
        self.poner({"raop": "99", "fijo": True, "default": "raop_sink.RX-V477.local.192.168.1.141.1026"})
        rc, out, _ = self.correr("salida", "off", "--sin-apagar")
        self.assertEqual(rc, 0)
        self.assertIn("sigue cargado", out)
        self.assertEqual(self.leer()["default"], "alsa_output.pci-0000_0c_00.4.analog-stereo")
        self.assertEqual(self.av.power, "On")


if __name__ == "__main__":
    unittest.main()
