"""Títulos del Yamaha con entidades dobles y anuncio mDNS que se relanza."""
import asyncio
import os
import sys
import time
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


class AvSigueLaIp(unittest.TestCase):
    def test_url_con_ip_de_mdns(self):
        with mock.patch.object(A, "AV_URL", "http://10.0.0.2/YamahaRemoteControl/ctrl"), \
                mock.patch.dict(A.DESP._AV, {"host": "10.0.0.9", "t": time.time()}):
            self.assertEqual(A.av_url_actual(), "http://10.0.0.9/YamahaRemoteControl/ctrl")

    def test_tres_fallos_vuelven_a_buscar(self):
        A._AV_FALLOS.update(n=0, buscado=0.0, hilo=None)
        with mock.patch.object(A.DESP, "av_host") as busca:
            for _ in range(3):
                A.av_fallo(False)
            A._AV_FALLOS["hilo"].join(2)            # se busca en segundo plano (avahi-browse tarda)
            busca.assert_called_once_with(refrescar=True)
            A.av_fallo(False)                       # no más de una vez por minuto
            busca.assert_called_once()
        A.av_fallo(True)
        self.assertEqual(A._AV_FALLOS["n"], 0)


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


class AbrirUdp(unittest.TestCase):
    """Tras el SETUP el puente manda un datagrama vacío desde los relés de control y tiempo al Yamaha, para que el
    cortafuegos deje entrar lo que el Yamaha inicia (sus preguntas de tiempo) aunque esté en 169.254.x.x."""

    def test_vacio_a_control_y_tiempo(self):
        import socket

        async def correr():
            loop = asyncio.get_running_loop()
            av = {ch: socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for ch in ("server", "control", "timing")}
            for s in av.values():
                s.bind(("127.0.0.1", 0))
                s.setblocking(False)
            relays = {}
            for ch in av:
                _, p = await loop.create_datagram_endpoint(lambda ch=ch: B.UdpRelay(ch, "127.0.0.2", "127.0.0.1"),
                                                           local_addr=("127.0.0.1", 0))
                p.av_port = av[ch].getsockname()[1]
                relays[ch] = p
            B.abrir_udp(relays)
            await asyncio.sleep(0.1)
            got = {}
            for ch, s in av.items():
                try:
                    data, addr = s.recvfrom(100)
                    got[ch] = (data, addr[1])
                except BlockingIOError:
                    pass
            for p in relays.values():
                p.transport.close()
            for s in av.values():
                s.close()
            return got, {ch: p.port for ch, p in relays.items()}

        got, puertos = asyncio.run(correr())
        self.assertEqual(set(got), {"control", "timing"})      # el canal de audio no se toca
        for ch in ("control", "timing"):
            self.assertEqual(got[ch], (b"", puertos[ch]))         # vacío y desde el puerto del relé (el del flujo)

    def test_sin_puerto_no_lanza(self):
        B.abrir_udp({})
        B.abrir_udp({"timing": B.UdpRelay("timing", "x", "y")})


if __name__ == "__main__":
    unittest.main()
