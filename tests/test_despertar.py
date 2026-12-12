"""Pruebas del encendido automático (sin red real: todo con mocks o en 127.0.0.1).

    python3 -m unittest discover -s tests -v
"""
import asyncio
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AHORA_AV_HOST", "127.0.0.1")   # el puente lo exige al importarse

import ahora_despertar as D  # noqa: E402
import ahora_av_bridge as B  # noqa: E402

MAC = "AA:BB:CC:DD:EE:01"
ENV = {"AHORA_TV_HOST": "tv.prueba", "AHORA_TV_MAC": "aa:bb:cc:dd:ee:02", "AHORA_SALA_IP": "sala.prueba",
       "AHORA_SALA_MAC": "aa-bb-cc-dd-ee-03", "AHORA_AV_URL": "http://av.prueba/YamahaRemoteControl/ctrl",
       "AHORA_WOL_BROADCAST": "10.9.9.255", "AHORA_DESPERTAR": "1",
       "AHORA_TV_ENTRADA": ""}   # la entrada de la TV se prueba en test_tv.py (aquí nunca se conecta a la TV real)


def status(power):
    return ('<YAMAHA_AV rsp="GET" RC="0"><Main_Zone><Basic_Status><Power_Control><Power>%s</Power>'
            '<Sleep>Off</Sleep></Power_Control></Basic_Status></Main_Zone></YAMAHA_AV>' % power)


class PaqueteMagico(unittest.TestCase):
    def test_formato(self):
        p = D.paquete_magico(MAC)
        self.assertEqual(len(p), 102)
        self.assertEqual(p[:6], b"\xff" * 6)
        self.assertEqual(p[6:], bytes.fromhex("AABBCCDDEE01") * 16)

    def test_separadores_y_errores(self):
        self.assertEqual(D.paquete_magico("aa-bb-cc-dd-ee-01"), D.paquete_magico(MAC))
        with self.assertRaises(ValueError):
            D.paquete_magico("aa:bb:cc")
        self.assertEqual(D.macs("aa:bb:cc:dd:ee:01, 11-22-33-44-55-66 malo"), ["aabbccddee01", "112233445566"])

    def test_envio_broadcast_puerto_9_varias_veces(self):
        with mock.patch.object(D.socket, "socket") as fab, mock.patch.dict(os.environ, ENV):
            s = fab.return_value.__enter__.return_value
            D.enviar_wol(MAC, pausa=0)
        s.setsockopt.assert_called_with(D.socket.SOL_SOCKET, D.socket.SO_BROADCAST, 1)
        self.assertEqual(s.sendto.call_count, 3)
        for c in s.sendto.call_args_list:
            self.assertEqual(c.args, (D.paquete_magico(MAC), ("10.9.9.255", 9)))


class Antirrebote(unittest.TestCase):
    def test_una_vez_cada_pausa(self):
        with tempfile.TemporaryDirectory() as d:
            r = os.path.join(d, "marca.json")
            self.assertTrue(D.tomar_turno(120, r, ahora=1000))
            self.assertFalse(D.tomar_turno(120, r, ahora=1001))
            self.assertFalse(D.tomar_turno(120, r, ahora=1119))
            self.assertTrue(D.tomar_turno(120, r, ahora=1121))

    def test_marca_rota_no_bloquea(self):
        with tempfile.TemporaryDirectory() as d:
            r = os.path.join(d, "marca.json")
            open(r, "w").write("{basura")
            self.assertTrue(D.tomar_turno(120, r, ahora=1000))

    def test_despertar_respeta_la_pausa(self):
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "tomar_turno", return_value=False), \
                mock.patch.object(D, "comprobar") as comp, mock.patch.object(D, "enviar_wol") as wol:
            self.assertEqual(D.despertar("prueba", verificar=0), {})
        comp.assert_not_called()
        wol.assert_not_called()


class Yamaha(unittest.TestCase):
    def _ync(self, power):
        llamadas = []

        def ync(xml, timeout=2.0):
            llamadas.append(xml)
            return status(power) if 'cmd="GET"' in xml else '<YAMAHA_AV rsp="PUT" RC="0"></YAMAHA_AV>'
        return ync, llamadas

    def test_power_on_solo_si_standby(self):
        ync, ll = self._ync("Standby")
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "ync", ync):
            self.assertEqual(D.av_encender(), "Standby")
        self.assertEqual(len(ll), 2)
        self.assertIn('cmd="PUT"', ll[1])
        self.assertIn("<Power>On</Power>", ll[1])
        self.assertIn("<Main_Zone>", ll[1])

    def test_no_manda_nada_si_ya_esta_on(self):
        ync, ll = self._ync("On")
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "ync", ync):
            self.assertEqual(D.av_encender(), "On")
        self.assertTrue(all('cmd="GET"' in x for x in ll))

    def test_sin_respuesta(self):
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "ync", side_effect=OSError("sin ruta")):
            self.assertIsNone(D.av_encender())


class Flujo(unittest.TestCase):
    def correr(self, tv, sala, av):
        ync_ll = []

        def ync(xml, timeout=2.0):
            ync_ll.append(xml)
            return status(av)
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "tomar_turno", return_value=True), \
                mock.patch.object(D, "tv_encendida", return_value=tv), \
                mock.patch.object(D, "sala_encendida", return_value=sala), \
                mock.patch.object(D, "ync", ync), mock.patch.object(D, "enviar_wol") as wol:
            D.despertar("prueba", verificar=0)
        return [c.args[0] for c in wol.call_args_list], [x for x in ync_ll if 'cmd="PUT"' in x]

    def test_todo_encendido_no_hace_nada(self):
        self.assertEqual(self.correr(True, True, "On"), ([], []))

    def test_solo_despierta_lo_apagado(self):
        wol, puts = self.correr(False, True, "On")
        self.assertEqual(wol, ["aabbccddee02"])
        self.assertEqual(puts, [])
        wol, puts = self.correr(True, False, "Standby")
        self.assertEqual(wol, ["aabbccddee03"])
        self.assertEqual(len(puts), 1)

    def test_solo_comprobar_no_manda_nada(self):
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "tv_encendida", return_value=False), \
                mock.patch.object(D, "sala_encendida", return_value=False), \
                mock.patch.object(D, "ync", return_value=status("Standby")) as ync, \
                mock.patch.object(D, "enviar_wol") as wol, mock.patch.object(D, "tomar_turno") as turno:
            est = D.despertar("prueba", solo_comprobar=True)
        wol.assert_not_called()
        turno.assert_not_called()
        self.assertTrue(all('cmd="GET"' in c.args[0] for c in ync.call_args_list))
        self.assertEqual(est, {"tv": False, "sala": False, "av": False, "av_power": "Standby"})

    def test_nunca_lanza(self):
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "tomar_turno", side_effect=RuntimeError("x")):
            self.assertIsNone(D.despertar("prueba"))


class Puente(unittest.IsolatedAsyncioTestCase):
    """El relé RTSP debe seguir funcionando aunque el despertar falle, y reintentar si el Yamaha tarda."""

    async def _yamaha_falso(self, port=0):
        async def atender(r, w):
            try:
                while True:
                    first, raw, hdr, body = await B.read_msg(r)
                    w.write(b"RTSP/1.0 200 OK\r\nCSeq: " + hdr.get("cseq", "0").encode() + b"\r\nServer: Falso\r\n\r\n")
                    await w.drain()
            except Exception:
                w.close()
        return await asyncio.start_server(atender, "127.0.0.1", port)

    async def _options(self, port):
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(b"OPTIONS * RTSP/1.0\r\nCSeq: 7\r\n\r\n")
        await w.drain()
        resp = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 5)
        w.close()
        return resp

    async def test_rele_sigue_si_despertar_falla(self):
        av = await self._yamaha_falso()
        puente = await asyncio.start_server(B.handle, "127.0.0.1", 0)
        try:
            with mock.patch.object(B, "av_host", return_value="127.0.0.1"), \
                    mock.patch.object(B, "av_port", return_value=av.sockets[0].getsockname()[1]), \
                    mock.patch.object(B.ahora_despertar, "despertar_en_segundo_plano",
                                      side_effect=RuntimeError("se cayó el despertar")) as dsp:
                resp = await self._options(puente.sockets[0].getsockname()[1])
            dsp.assert_called_once_with("puente")
            self.assertIn(b"200 OK", resp)
            self.assertIn(b"CSeq: 7", resp)
        finally:
            puente.close()
            av.close()

    async def test_yamaha_apagado_se_enciende_y_reintenta(self):
        # un puerto libre donde todavía no escucha nadie
        tmp = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = tmp.sockets[0].getsockname()[1]
        tmp.close()
        await tmp.wait_closed()
        servidor = {}

        def encender():          # simula el Power On: el «Yamaha» empieza a escuchar un poco después
            servidor["pedido"] = True
            return "Standby"

        async def arrancar():
            await asyncio.sleep(1.5)
            servidor["av"] = await self._yamaha_falso(port)
        tarea = asyncio.create_task(arrancar())
        loop = asyncio.get_running_loop()
        busquedas = []

        def av_host(refrescar=False):
            busquedas.append(refrescar)
            return "127.0.0.1"
        with mock.patch.object(B, "av_host", av_host), mock.patch.object(B, "av_port", return_value=port), \
                mock.patch.object(B, "AV_ESPERA", 6), mock.patch.object(B, "av_encender", encender):
            r, w, ip = await B.conectar_av(loop)
        w.close()
        self.assertEqual(ip, "127.0.0.1")
        self.assertIn(True, busquedas)       # tras el fallo volvió a buscar la IP por mDNS
        await tarea
        servidor["av"].close()
        self.assertTrue(servidor.get("pedido"))

    async def test_yamaha_no_llega_se_rinde(self):
        tmp = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = tmp.sockets[0].getsockname()[1]
        tmp.close()
        await tmp.wait_closed()
        loop = asyncio.get_running_loop()
        with mock.patch.object(B, "av_host", return_value="127.0.0.1"), mock.patch.object(B, "av_port", return_value=port), \
                mock.patch.object(B, "AV_ESPERA", 2), mock.patch.object(B, "av_encender", return_value=None):
            with self.assertRaises(OSError):
                await B.conectar_av(loop)


    async def test_ip_nueva_del_av(self):
        """Si el AV cambió de IP, el reintento usa la que da mDNS."""
        av = await self._yamaha_falso()
        port = av.sockets[0].getsockname()[1]
        pedidas = []

        def abrir(h):
            pedidas.append(h)
            return asyncio.open_connection(h, port)
        loop = asyncio.get_running_loop()
        with mock.patch.object(B, "av_host", lambda refrescar=False: "127.0.0.1" if refrescar else "127.0.0.9"), \
                mock.patch.object(B, "AV_ESPERA", 4), mock.patch.object(B, "av_encender", return_value="On"):
            r, w, ip = await B.conectar_av(loop, abrir)
        w.close()
        av.close()
        self.assertEqual(ip, "127.0.0.1")
        self.assertEqual(pedidas[0], "127.0.0.9")


AVAHI = """+;enp2s0;IPv4;0011@Sala;_raop._tcp;local
=;enp2s0;IPv4;0A0B0C0D0E0F@Sala (Yamaha);_raop._tcp;local;pc.local;10.0.0.5;5200;"am=RX-V477" "ft=0x44F0A00"
=;enp2s0;IPv4;00A0DE000000@RX-V477;_raop._tcp;local;RX-V477.local;169.254.10.20;1024;"am=RX-V477" "vs=141.9"
=;enp2s0;IPv6;00A0DE000000@RX-V477;_raop._tcp;local;RX-V477.local;fe80::1;1024;"am=RX-V477"
=;enp2s0;IPv4;AABB@Otra;_raop._tcp;local;otra.local;10.0.0.7;7000;"am=AppleTV"
"""


class Mdns(unittest.TestCase):
    def setUp(self):
        D._AV.update(host=None, t=0.0, puerto=None)

    def test_encuentra_el_av_y_no_el_puente(self):
        with mock.patch.object(D.subprocess, "run") as run:
            run.return_value.stdout = AVAHI
            self.assertEqual(D.av_mdns(), "169.254.10.20")

    def test_sigue_el_puerto_del_yamaha_y_no_el_del_puente(self):
        anuncios = [{"ip": "10.0.0.5", "puerto": 5200, "txt": {"am": "RX-V477"}},   # el propio puente
                    {"ip": "10.0.0.8", "puerto": 1026, "txt": {"am": "RX-V477"}}]
        with mock.patch.dict(os.environ, ENV):
            self.assertEqual(D.av_mdns(anuncios), "10.0.0.8")
            self.assertEqual(D.av_puerto(), 1026)

    def test_puerto_por_defecto_sin_mdns(self):
        with mock.patch.dict(os.environ, ENV):
            self.assertEqual(D.av_puerto(), 1024)

    def test_prefiere_ip_normal_a_link_local(self):
        anuncios = [{"ip": "169.254.1.1", "puerto": 1024, "txt": {"am": "RX-V477"}},
                    {"ip": "10.0.0.8", "puerto": 1024, "txt": {"am": "RX-V477"}}]
        self.assertEqual(D.av_mdns(anuncios), "10.0.0.8")

    def test_respaldo_y_url(self):
        env = dict(ENV, AHORA_AV_HOST="10.0.0.2", AHORA_AV_URL="http://10.0.0.2/YamahaRemoteControl/ctrl")
        with mock.patch.dict(os.environ, env), mock.patch.object(D, "av_mdns", return_value=None):
            self.assertEqual(D.av_host(), "10.0.0.2")
        with mock.patch.dict(os.environ, env):
            self.assertEqual(D.av_url("10.0.0.3"), "http://10.0.0.3/YamahaRemoteControl/ctrl")

    def test_ync_vuelve_a_buscar_si_falla(self):
        env = dict(ENV, AHORA_AV_URL="http://10.0.0.2/YamahaRemoteControl/ctrl")
        urls = []

        def post(url, xml, timeout):
            urls.append(url)
            if "10.0.0.2" in url:
                raise OSError("sin ruta")
            return status("On")
        ips = iter(["10.0.0.2", "10.0.0.4"])
        with mock.patch.dict(os.environ, env), mock.patch.object(D, "av_mdns", lambda anuncios=None: next(ips)), \
                mock.patch.object(D, "_ync_post", post):
            self.assertEqual(D.av_estado(), "On")
        self.assertEqual(urls, ["http://10.0.0.2/YamahaRemoteControl/ctrl", "http://10.0.0.4/YamahaRemoteControl/ctrl"])


class TunelAlDespertar(unittest.TestCase):
    def test_reconecta_tunel_cuando_contesta_la_sala(self):
        llamadas = []
        fake = lambda cmd, **kw: llamadas.append(cmd) or mock.Mock(returncode=0, stderr="")
        with mock.patch.object(D, "sala_encendida", return_value=True), \
             mock.patch.object(D.subprocess, "run", side_effect=fake), mock.patch.object(D.time, "sleep"):
            D._verificar({"sala"}, espera=5)
        self.assertEqual(llamadas, [["systemctl", "--user", "restart", "ahora-sala-tunnel.service"]])

    def test_no_toca_el_tunel_si_solo_despierta_la_tv(self):
        with mock.patch.object(D, "tv_encendida", return_value=True), \
             mock.patch.object(D.subprocess, "run") as run, mock.patch.object(D.time, "sleep"):
            D._verificar({"tv"}, espera=5)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class TestElegirEquipos(unittest.TestCase):
    def test_numeros_nombres_y_combinaciones(self):
        todos = {"sala", "tv", "av"}
        self.assertEqual(D.elegir_equipos(None), todos)
        self.assertEqual(D.elegir_equipos(["1"]), {"sala"})
        self.assertEqual(D.elegir_equipos(["2"]), {"tv"})
        self.assertEqual(D.elegir_equipos(["3"]), {"av"})
        self.assertEqual(D.elegir_equipos(["1,3"]), {"sala", "av"})
        self.assertEqual(D.elegir_equipos(["pc", "Yamaha"]), {"sala", "av"})
        self.assertEqual(D.elegir_equipos(["todo"]), todos)
        with self.assertRaises(ValueError):
            D.elegir_equipos(["4"])

    def test_solo_la_pc(self):
        with mock.patch.dict(os.environ, ENV), mock.patch.object(D, "tomar_turno", return_value=True), \
                mock.patch.object(D, "comprobar", return_value={"tv": False, "sala": False, "av": False,
                                                                "av_power": "Standby"}), \
                mock.patch.object(D, "enviar_wol") as wol, mock.patch.object(D, "av_encender") as av, \
                mock.patch.object(D, "tv_entrada_en_hilo") as tv:
            D.despertar("prueba", verificar=0, equipos={"sala"})
        macs = {c.args[0] for c in wol.call_args_list}
        self.assertEqual(macs, set(D.macs(ENV["AHORA_SALA_MAC"])))
        av.assert_not_called()
        tv.assert_not_called()

    def test_cli_repetir_d_y_no_usa_antirrebote(self):
        with mock.patch.object(D, "cargar_env"), mock.patch.object(D, "despertar", return_value={}) as d:
            D.main(["--d", "pc", "--d", "3"])
        a = d.call_args.args
        self.assertTrue(a[2])  # forzar
        self.assertEqual(a[4], {"sala", "av"})


class TestHora(unittest.TestCase):
    def test_formato_24h(self):
        self.assertEqual(D.leer_hora("10:30"), (10, 30))
        self.assertEqual(D.leer_hora("7:05"), (7, 5))
        self.assertEqual(D.leer_hora("2359"), (23, 59))
        for mala in ("24:00", "10:60", "10:3", "10:30pm", ""):
            with self.assertRaises(ValueError):
                D.leer_hora(mala)

    def test_proxima_hoy_o_manana(self):
        import time as T
        base = T.mktime((2026, 12, 10, 8, 0, 0, 0, 0, -1))
        self.assertEqual(T.strftime("%d %H:%M", D.proxima(10, 30, base)), "10 10:30")
        self.assertEqual(T.strftime("%d %H:%M", D.proxima(7, 0, base)), "11 07:00")
