"""PROXY protocol (v1 y v2) del túnel: la IP real del jugador es la que cuenta para los
límites, y desde la red del túnel el encabezado es obligatorio."""
import asyncio
import ipaddress
import os
import random
import socket
import struct
import sys
import time
import unittest
from unittest import mock

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.dirname(__file__))

import truco_red as red  # noqa: E402
import truco_servidor as srv  # noqa: E402

TUNEL = "127.0.0.2"         # hace de agente de playit (Linux acepta todo 127/8)
OTRA = "127.0.0.3"          # una IP que no es del túnel


def v1(ip, familia="TCP4", destino=None, puertos="40000 4747"):
    destino = destino or ("10.0.0.1" if familia == "TCP4" else "fd00::1")
    return f"PROXY {familia} {ip} {destino} {puertos}\r\n".encode()


def v2(ip, comando=1, familia=None, tlv=b""):
    a = ipaddress.ip_address(ip)
    if a.version == 4:
        familia = 0x11 if familia is None else familia
        datos = a.packed + ipaddress.IPv4Address("10.0.0.1").packed + struct.pack("!HH", 40000, 4747)
    else:
        familia = 0x21 if familia is None else familia
        datos = a.packed + ipaddress.IPv6Address("fd00::1").packed + struct.pack("!HH", 40000, 4747)
    datos += tlv
    return srv.FIRMA_PROXY_V2 + bytes([0x20 | comando, familia]) + struct.pack("!H", len(datos)) + datos


def hola_crear(nombre="Ana"):
    return red.codificar({"t": "hola", "v": red.VERSION, "nombre": nombre, "crear": True})


def leer_proxy(datos, eof=True):
    """leer_proxy sobre bytes fijos (sin red)."""
    async def correr():
        r = asyncio.StreamReader()
        r.feed_data(datos)
        if eof:
            r.feed_eof()
        ip = await asyncio.wait_for(srv.leer_proxy(r), 1.0)
        return ip, await r.read()
    return asyncio.run(correr())


def puede_ligar(ip):
    s = socket.socket()
    try:
        s.bind((ip, 0))
        return True
    except OSError:
        return False
    finally:
        s.close()


class TestLeerEncabezado(unittest.TestCase):
    def test_v1_y_v2_validos_dejan_el_resto_intacto(self):
        self.assertEqual(leer_proxy(v1("203.0.113.7") + b"{hola}\n"), ("203.0.113.7", b"{hola}\n"))
        self.assertEqual(leer_proxy(v1("2001:db8::5", "TCP6") + b"x"), ("2001:db8::5", b"x"))
        self.assertEqual(leer_proxy(v2("198.51.100.9") + b"{hola}\n"), ("198.51.100.9", b"{hola}\n"))
        self.assertEqual(leer_proxy(v2("2001:db8::7", tlv=b"\x04\x00\x02ab") + b"y"),
                         ("2001:db8::7", b"y"))
        # IPv6 que es una IPv4 disfrazada: cuenta como la IPv4
        self.assertEqual(leer_proxy(v2("::ffff:203.0.113.8"))[0], "203.0.113.8")

    def test_falsos(self):
        malos = [
            b'{"t":"hola","v":2,"nombre":"x"}\n',                 # sin encabezado
            v1("999.1.1.1"),                                      # IP imposible
            v1("2001:db8::1"),                                    # familia que no coincide
            v1("203.0.113.7", puertos="40000 99999"),             # puerto fuera de rango
            v1("203.0.113.7", puertos="040000 4747"),             # ceros a la izquierda
            b"PROXY UNKNOWN\r\n" + b"x" * 20,                     # sin cliente
            b"PROXY TCP4 1.2.3.4 5.6.7.8 1 2 3\r\n",              # campos de más
            b"PROXY TCP4 " + b"1" * 200 + b"\r\n",                # línea larga
            b"PROXY TCP4 \xff\xfe.1.1.1 1.1.1.1 1 2\r\n",         # no ASCII
            v2("203.0.113.7", comando=0),                         # LOCAL
            v2("203.0.113.7", familia=0x12),                      # UDP
            v2("203.0.113.7", familia=0x31),                      # UNIX
            srv.FIRMA_PROXY_V2 + b"\x11\x11\x00\x0c" + b"\x00" * 12,   # versión 1 en v2
            srv.FIRMA_PROXY_V2 + b"\x21\x11\xff\xff" + b"\x00" * 64,   # largo enorme
            srv.FIRMA_PROXY_V2 + b"\x21\x11\x00\x04" + b"\x00" * 4,    # direcciones cortas
        ]
        for datos in malos:
            with self.assertRaises(srv.ErrorProxy, msg=datos[:40]):
                leer_proxy(datos)

    def test_truncados(self):
        for datos in (v1("203.0.113.7")[:20], v2("203.0.113.7")[:20], b"PROXY", b""):
            with self.assertRaises(srv.ErrorProxy, msg=datos):
                leer_proxy(datos)
        # incompleto y sin cerrar: espera (el servidor le pone plazo)
        with self.assertRaises(asyncio.TimeoutError):
            leer_proxy(v1("203.0.113.7")[:20], eof=False)

    def test_v2_invalido_rechaza_sin_esperar_payload(self):
        # solo los 16 bytes de cabecera (eof=False, sin payload): debe fallar al instante
        casos = [
            srv.FIRMA_PROXY_V2 + bytes([0x20, 0x11]) + struct.pack("!H", 200),  # LOCAL
            srv.FIRMA_PROXY_V2 + bytes([0x21, 0x12]) + struct.pack("!H", 200),  # UDP4
            srv.FIRMA_PROXY_V2 + bytes([0x21, 0x31]) + struct.pack("!H", 200),  # UNIX
            srv.FIRMA_PROXY_V2 + bytes([0x21, 0x11]) + struct.pack("!H", 4),    # IPv4 corto
            srv.FIRMA_PROXY_V2 + bytes([0x21, 0x21]) + struct.pack("!H", 12),   # IPv6 corto
        ]
        for cabecera in casos:
            with self.assertRaises(srv.ErrorProxy, msg=cabecera[12:]):
                leer_proxy(cabecera, eof=False)

    def test_redes(self):
        self.assertEqual(srv.redes_proxy(" 172.30.98.10 , fd00::/8"),
                         [ipaddress.ip_network("172.30.98.10/32"), ipaddress.ip_network("fd00::/8")])
        self.assertEqual(srv.redes_proxy(""), [])
        with self.assertRaises(ValueError):
            srv.redes_proxy("no-es-ip")


@unittest.skipUnless(puede_ligar(TUNEL) and puede_ligar(OTRA), "hace falta 127.0.0.2 y .3")
class TestServidorDetrasDelTunel(unittest.TestCase):
    def setUp(self):
        self.s = srv.ServidorEnHilo(host="0.0.0.0", puerto=0, pausa_mano=0.05,
                                    rng=random.Random(3), meta=15, proxy_de=TUNEL + "/32",
                                    espera_proxy=0.4, max_salas_ip=2)
        self.s.iniciar()
        self.socks = []

    def tearDown(self):
        for x in self.socks:
            x.close()
        self.s.detener()

    def conectar(self, desde=TUNEL):
        x = socket.socket()
        x.bind((desde, 0))
        x.settimeout(3)
        x.connect(("127.0.0.1", self.s.puerto))
        self.socks.append(x)
        return x

    def leer(self, x):
        datos = b""
        while b"\n" not in datos:
            try:
                d = x.recv(4096)
            except (ConnectionResetError, socket.timeout):
                return None
            if not d:
                return None
            datos += d
        return red.decodificar(datos.split(b"\n")[0], 1 << 16)

    def cerrada(self, x, espera=3.0):
        x.settimeout(espera)
        try:
            return x.recv(4096) == b""
        except ConnectionResetError:
            return True
        except socket.timeout:
            return False

    def test_v1_y_v2_la_ip_real_es_la_que_cuenta(self):
        for encabezado, ip in ((v1("203.0.113.7"), "203.0.113.7"),
                               (v2("198.51.100.9"), "198.51.100.9"),
                               (v2("2001:db8::7"), "2001:db8::7")):
            x = self.conectar()
            x.sendall(encabezado + hola_crear())
            b = self.leer(x)
            self.assertEqual(b["t"], "bienvenida", ip)
            sala = self.s.servidor.salas[b["sala"]]
            self.assertEqual(sala.ip, ip)

    def test_limites_por_ip_real_y_no_por_la_del_tunel(self):
        # cada jugador real tiene sus 2 salas; los dos pasan por el mismo túnel
        for ip in ("203.0.113.1", "203.0.113.2"):
            for _ in range(2):
                x = self.conectar()
                x.sendall(v1(ip) + hola_crear())
                self.assertEqual(self.leer(x)["t"], "bienvenida")
            x = self.conectar()
            x.sendall(v1(ip) + hola_crear())
            self.assertEqual(self.leer(x), {"t": "error", "codigo": "muchas_salas"})
        # el que prueba códigos falsos se bloquea solo a sí mismo
        with mock.patch.object(srv, "MAX_FALLOS_IP", 3):
            for _ in range(5):
                x = self.conectar()
                x.sendall(v2("203.0.113.66") + red.codificar(
                    {"t": "hola", "v": red.VERSION, "nombre": "X", "sala": "ZZZZZZ"}))
                self.leer(x)
            x = self.conectar()
            x.sendall(v2("203.0.113.66") + red.codificar(
                {"t": "hola", "v": red.VERSION, "nombre": "X", "sala": "ZZZZZZ"}))
            self.assertEqual(self.leer(x), {"t": "error", "codigo": "muchos_intentos"})
            x = self.conectar()
            x.sendall(v2("203.0.113.3") + hola_crear("Otro"))
            self.assertEqual(self.leer(x)["t"], "bienvenida")

    def test_sin_encabezado_falso_o_truncado_se_corta(self):
        casos = [hola_crear(),                                  # ausente
                 v1("999.0.0.1") + hola_crear(),                # falso
                 b"PROXY UNKNOWN\r\n" + hola_crear(),           # sin cliente
                 v2("203.0.113.7", comando=0) + hola_crear()]   # LOCAL
        for datos in casos:
            x = self.conectar()
            x.sendall(datos)
            self.assertTrue(self.cerrada(x), datos[:30])
        # truncado: llega medio encabezado y nada más; se corta al vencer el plazo
        x = self.conectar()
        x.sendall(v1("203.0.113.7")[:15])
        t0 = time.monotonic()
        self.assertTrue(self.cerrada(x))
        self.assertLess(time.monotonic() - t0, 2.0)
        x = self.conectar()                                     # y sin mandar nada
        self.assertTrue(self.cerrada(x))
        self.assertEqual(self.s.servidor.salas, {})

    def test_desde_fuera_de_la_red_del_tunel_el_encabezado_no_vale(self):
        x = self.conectar(OTRA)
        x.sendall(v1("203.0.113.7") + hola_crear())
        self.assertEqual(self.leer(x), {"t": "error", "codigo": "mensaje_invalido"})
        x = self.conectar(OTRA)
        x.sendall(hola_crear())
        b = self.leer(x)
        self.assertEqual(b["t"], "bienvenida")
        self.assertEqual(self.s.servidor.salas[b["sala"]].ip, OTRA)

    def test_healthcheck_desde_127_0_0_1_sin_encabezado(self):
        self.s.servidor.proxy_de = srv.redes_proxy("127.0.0.0/8")    # aunque esté en la red
        self.assertTrue(red.consultar_servidor("127.0.0.1", self.s.puerto)["dedicado"])
        with mock.patch("sys.stdout"):
            self.assertEqual(srv.main(["--chequear", "--puerto", str(self.s.puerto)]), 0)
        x = self.conectar(TUNEL)                    # 127.0.0.2 sí lo necesita
        x.sendall(hola_crear())
        self.assertTrue(self.cerrada(x))

    def _esperar_en_proxy(self, esperado, limite=2.0):
        t0 = time.monotonic()
        while time.monotonic() - t0 < limite:
            if self.s.llamar(lambda: self.s.servidor._en_proxy) == esperado:
                return True
            time.sleep(0.02)
        return False

    def test_max_conexiones_cuenta_esperando_proxy(self):
        self.s.llamar(lambda: setattr(self.s.servidor, "max_conexiones", 2))
        muda1 = self.conectar()
        muda2 = self.conectar()
        self.assertTrue(self._esperar_en_proxy(2))
        # con las 2 plazas ocupadas esperando PROXY, la tercera se corta de inmediato
        extra = self.conectar()
        extra.sendall(v1("203.0.113.9") + hola_crear())
        self.assertTrue(self.cerrada(extra, espera=1.0))
        self.assertEqual(self.s.llamar(lambda: len(self.s.servidor.salas)), 0)
        # si una se corta y la otra vence por plazo, _en_proxy vuelve a 0
        muda1.close()
        self.assertTrue(self._esperar_en_proxy(1))
        self.assertTrue(self.cerrada(muda2, espera=2.0))
        self.assertTrue(self._esperar_en_proxy(0))
        # liberadas las plazas, vuelve a aceptar conexiones normalmente
        ok = self.conectar()
        ok.sendall(v1("203.0.113.9") + hola_crear())
        self.assertEqual(self.leer(ok)["t"], "bienvenida")


class TestOpcion(unittest.TestCase):
    def test_proxy_de_invalido_y_por_entorno(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            srv.main(["--proxy-de", "300.1.1.1"])
        s = srv.Servidor(proxy_de="172.30.98.10")
        self.assertTrue(s.requiere_proxy("172.30.98.10"))
        self.assertTrue(s.requiere_proxy("::ffff:172.30.98.10"))
        self.assertFalse(s.requiere_proxy("172.30.98.11"))
        self.assertFalse(s.requiere_proxy("127.0.0.1"))
        self.assertFalse(srv.Servidor().requiere_proxy("172.30.98.10"))
        capturado = {}

        async def falso(args):
            capturado["proxy"] = args.proxy_de

        with mock.patch.dict(os.environ, {"TRUCO_PROXY_DE": "172.30.98.0/24"}), \
                mock.patch.object(srv, "_servir", falso), mock.patch("logging.basicConfig"):
            self.assertEqual(srv.main([]), 0)
        self.assertEqual(capturado["proxy"], [ipaddress.ip_network("172.30.98.0/24")])

    def test_cancelacion_en_proxy_cierra_y_libera_contador(self):
        async def correr():
            s = srv.Servidor(proxy_de="172.30.98.10", espera_proxy=5.0)
            r = asyncio.StreamReader()
            w = mock.Mock()
            w.get_extra_info.return_value = ("172.30.98.10", 40000)
            tarea = asyncio.create_task(s._atender(r, w))
            await asyncio.sleep(0)
            self.assertEqual(s._en_proxy, 1)
            tarea.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await tarea
            self.assertEqual(s._en_proxy, 0)
            w.close.assert_called_once()
        asyncio.run(correr())


if __name__ == "__main__":
    unittest.main()
