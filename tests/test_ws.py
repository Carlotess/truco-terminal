"""WebSockets RFC 6455 (handshake, framing, CF-Connecting-IP, keepalive), integración con
truco_servidor/truco_red/truco y parseo de direcciones ws:// / wss:// / https://."""
import asyncio
import base64
import ipaddress
import os
import random
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.dirname(__file__))

import truco  # noqa: E402
import truco_red as red  # noqa: E402
import truco_servidor as srv  # noqa: E402
import truco_ws as ws  # noqa: E402
from test_menu_red import TerminalBot, args_red, bot_cliente, jugador_pie  # noqa: E402
from test_proxy import OTRA, TUNEL, puede_ligar  # noqa: E402
from test_servidor import jugar_hasta, mano_terminada  # noqa: E402

CLAVE_RFC = "dGhlIHNhbXBsZSBub25jZQ=="
ACCEPT_RFC = "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
RAPIDO = dict(intervalo_ping=0.2, silencio_max=1.5, espera_reintento=0.05, rechazo_fatal=0.5,
              plazo_reconexion=1.5)


def peticion_ws(ruta="/", clave=CLAVE_RFC, version="13", upgrade="websocket",
                connection="Upgrade", host="ejemplo.test", extras=()):
    lineas = [f"GET {ruta} HTTP/1.1"]
    if host is not None:
        lineas.append(f"Host: {host}")
    if upgrade is not None:
        lineas.append(f"Upgrade: {upgrade}")
    if connection is not None:
        lineas.append(f"Connection: {connection}")
    if clave is not None:
        lineas.append(f"Sec-WebSocket-Key: {clave}")
    if version is not None:
        lineas.append(f"Sec-WebSocket-Version: {version}")
    lineas.extend(extras)
    return ("\r\n".join(lineas) + "\r\n\r\n").encode("latin-1")


def leer_handshake(datos, *, exigir_cf_ip=False, espera=0.5, eof=True):
    async def correr():
        r = asyncio.StreamReader()
        r.feed_data(datos)
        if eof:
            r.feed_eof()
        return await ws.leer_handshake_servidor(r, exigir_cf_ip=exigir_cf_ip, espera=espera)
    return asyncio.run(correr())


def leer_msg_ws(datos, *, max_payload=ws.MAX_PAYLOAD, exigir_mascara=True, eof=True,
                on_ping=None, on_pong=None, on_close=None):
    async def correr():
        r = asyncio.StreamReader()
        r.feed_data(datos)
        if eof:
            r.feed_eof()
        lector = ws.LectorWSAsync(r, max_payload=max_payload, exigir_mascara=exigir_mascara)
        return await asyncio.wait_for(
            lector.leer_mensaje(on_ping=on_ping, on_pong=on_pong, on_close=on_close),
            1.0,
        )
    return asyncio.run(correr())


class TestHandshakeWS(unittest.TestCase):
    def test_vector_rfc6455_y_rutas_validas(self):
        self.assertEqual(ws.clave_accept(CLAVE_RFC), ACCEPT_RFC)
        for ruta in ("/", "/ws", "/ws?x=1"):
            resp, cf_ip, ruta_out, resto = leer_handshake(
                peticion_ws(ruta=ruta, upgrade="WebSocket", connection="keep-alive, Upgrade")
                + b"PIPED"
            )
            self.assertIn(b"HTTP/1.1 101 Switching Protocols\r\n", resp)
            self.assertIn(f"Sec-WebSocket-Accept: {ACCEPT_RFC}\r\n".encode(), resp)
            self.assertIsNone(cf_ip)
            self.assertEqual(ruta_out, ruta.split("?")[0])
            self.assertEqual(resto, b"PIPED")

    def test_cf_connecting_ip_valida_e_invalida(self):
        for cruda, esperada in (
            ("203.0.113.7", "203.0.113.7"),
            ("2001:db8::5", "2001:db8::5"),
            ("::ffff:198.51.100.9", "198.51.100.9"),
        ):
            _, ip, _, _ = leer_handshake(
                peticion_ws(extras=[f"CF-Connecting-IP: {cruda}"]), exigir_cf_ip=True
            )
            self.assertEqual(ip, esperada)
        # si no se exige CF, se ignora totalmente
        _, ip_ign, _, _ = leer_handshake(
            peticion_ws(extras=["CF-Connecting-IP: 203.0.113.7", "X-Forwarded-For: 1.2.3.4"]),
            exigir_cf_ip=False,
        )
        self.assertIsNone(ip_ign)
        # inválida, ausente, múltiple o con coma cuando se exige
        malas = [
            [],
            ["CF-Connecting-IP: "],
            ["CF-Connecting-IP: no-es-ip"],
            ["CF-Connecting-IP: 203.0.113.1, 203.0.113.2"],
            ["CF-Connecting-IP: 203.0.113.1", "CF-Connecting-IP: 203.0.113.2"],
            ["CF-Connecting-IP: fe80::1%eth0"],
        ]
        for extras in malas:
            with self.subTest(extras=extras), self.assertRaises(ws.ErrorHandshake) as e:
                leer_handshake(peticion_ws(extras=extras), exigir_cf_ip=True)
            self.assertEqual(e.exception.status, 400)

    def test_handshakes_invalidos_y_limites(self):
        casos_400 = [
            b"POST / HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Key: " + CLAVE_RFC.encode() + b"\r\nSec-WebSocket-Version: 13\r\n\r\n",
            b"GET / HTTP/1.0\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Key: " + CLAVE_RFC.encode() + b"\r\nSec-WebSocket-Version: 13\r\n\r\n",
            peticion_ws(ruta="/otro"),
            peticion_ws(host=None),
            peticion_ws(upgrade=None),
            peticion_ws(upgrade="h2c"),
            peticion_ws(connection=None),
            peticion_ws(connection="keep-alive"),
            peticion_ws(clave=None),
            peticion_ws(clave="corta=="),
            peticion_ws(clave=base64.b64encode(b"15bytes_solamen").decode()),
            peticion_ws(extras=[f"X-Grande: {'a' * (ws.MAX_CABECERA_HTTP + 10)}"]),
            peticion_ws(extras=[f"X-L{i}: 1" for i in range(ws.MAX_LINEAS_HTTP + 5)]),
            b"GET / HTTP/1.1\nHost: x\n\n",  # LF sin CR
        ]
        for datos in casos_400:
            with self.subTest(datos=datos[:50]), self.assertRaises(ws.ErrorHandshake) as e:
                leer_handshake(datos)
            self.assertEqual(e.exception.status, 400)

        # versión != 13 -> 426 Upgrade Required con Sec-WebSocket-Version: 13
        with self.assertRaises(ws.ErrorHandshake) as e:
            leer_handshake(peticion_ws(version="8"))
        self.assertEqual(e.exception.status, 426)
        self.assertIn(b"426 Upgrade Required", ws.respuesta_error_http(e.exception))
        self.assertIn(b"Sec-WebSocket-Version: 13", ws.respuesta_error_http(e.exception))

        # timeout en handshake incompleto
        with self.assertRaises(asyncio.TimeoutError):
            leer_handshake(b"GET / HTTP/1.1\r\nHost: x\r\n", espera=0.1, eof=False)

    def test_rechaza_origin_con_403_y_cliente_no_envia_origin(self):
        for hdr in (
            "Origin: https://evil.example",
            "origin: https://evil.example",
            "ORIGIN: null",
            "Origin: ",
        ):
            with self.subTest(hdr=hdr), self.assertRaises(ws.ErrorHandshake) as e:
                leer_handshake(peticion_ws(extras=[hdr]))
            self.assertEqual(e.exception.status, 403)
            resp = ws.respuesta_error_http(e.exception)
            self.assertTrue(resp.startswith(b"HTTP/1.1 403 Forbidden\r\n"))
            self.assertIn(b"Content-Length: 0\r\n", resp)
            self.assertNotIn(b"evil.example", resp)

        # confirmar que handshake_cliente nunca envía cabecera Origin
        cli_s, srv_s = socket.socketpair()
        capturada = {}

        def responder():
            buf = b""
            while b"\r\n\r\n" not in buf:
                d = srv_s.recv(4096)
                if not d:
                    break
                buf += d
            capturada["req"] = buf
            crudo = buf.split(b"\r\n\r\n", 1)[0]
            resp_101, _, _ = ws.validar_peticion_handshake(crudo)
            srv_s.sendall(resp_101)

        hilo = threading.Thread(target=responder, daemon=True)
        hilo.start()
        try:
            ws.handshake_cliente(cli_s, "ejemplo.test", 80, "/")
            hilo.join(2.0)
        finally:
            cli_s.close()
            srv_s.close()
        self.assertIn("req", capturada)
        self.assertNotIn(b"\r\norigin:", capturada["req"].lower())


class TestFramingRFC6455(unittest.TestCase):
    def test_mascara_cliente_y_sin_mascara_servidor(self):
        # cliente -> servidor siempre enmascarado (máscara aleatoria)
        f1 = ws.frame_texto(b'{"t":"ping"}', enmascarar=True)
        f2 = ws.frame_texto(b'{"t":"ping"}', enmascarar=True)
        self.assertTrue(f1[1] & 0x80)
        self.assertNotEqual(f1[2:6], f2[2:6])
        self.assertEqual(leer_msg_ws(f1, exigir_mascara=True), b'{"t":"ping"}')
        # servidor -> cliente sin máscara
        fs = ws.frame_texto(b'{"t":"pong"}', enmascarar=False)
        self.assertFalse(fs[1] & 0x80)
        self.assertEqual(leer_msg_ws(fs, exigir_mascara=False), b'{"t":"pong"}')

    def test_payload_mediano_126_y_mascara(self):
        grande = ("á" * 300).encode("utf-8")
        f = ws.frame_texto(grande, enmascarar=True)
        self.assertEqual(f[1] & 0x7F, 126)
        self.assertEqual(leer_msg_ws(f, max_payload=2048, exigir_mascara=True), grande)

    def test_rechazos_estrictos_en_servidor(self):
        # sin máscara desde cliente -> 1002
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(ws.frame_texto(b"hola", enmascarar=False), exigir_mascara=True)
        self.assertEqual(e.exception.codigo_cierre, 1002)

        # RSV1, RSV2, RSV3 != 0 -> 1002
        for rsv in (1, 2, 4):
            with self.subTest(rsv=rsv), self.assertRaises(ws.ErrorWS) as e:
                leer_msg_ws(ws.codificar_frame(ws.OP_TEXTO, b"x", enmascarar=True, rsv=rsv))
            self.assertEqual(e.exception.codigo_cierre, 1002)

        # binario (0x2) -> 1003
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(ws.codificar_frame(ws.OP_BINARIO, b"\x00\x01", enmascarar=True))
        self.assertEqual(e.exception.codigo_cierre, 1003)

        # opcode reservado -> 1002
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(ws.codificar_frame(0x5, b"x", enmascarar=True))
        self.assertEqual(e.exception.codigo_cierre, 1002)

        # UTF-8 inválido -> 1007
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(ws.codificar_frame(ws.OP_TEXTO, b"\xff\xfe", enmascarar=True))
        self.assertEqual(e.exception.codigo_cierre, 1007)

    def test_rechaza_payload_gigante_antes_de_leer_cuerpo(self):
        # solo cabecera declarando 10 MB, sin mandar cuerpo ni EOF: falla al instante (1009)
        cabecera_10mb = struct.pack("!BBQ", 0x81, 0x80 | 127, 10 * 1024 * 1024)
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(cabecera_10mb, max_payload=1024, exigir_mascara=True, eof=False)
        self.assertEqual(e.exception.codigo_cierre, 1009)

    def test_fragmentacion_y_control_intercalado(self):
        pongs = []
        trama = (
            ws.codificar_frame(ws.OP_TEXTO, b'{"t":', fin=False, enmascarar=True)
            + ws.frame_ping(b"eco", enmascarar=True)
            + ws.codificar_frame(ws.OP_CONT, b'"ping"', fin=False, enmascarar=True)
            + ws.frame_pong(b"ok", enmascarar=True)
            + ws.codificar_frame(ws.OP_CONT, b"}", fin=True, enmascarar=True)
        )
        msg = leer_msg_ws(trama, on_ping=pongs.append)
        self.assertEqual(msg, b'{"t":"ping"}')
        self.assertEqual(pongs, [b"eco"])

        # límite acumulado en fragmentos -> 1009
        exceso = (
            ws.codificar_frame(ws.OP_TEXTO, b"a" * 60, fin=False, enmascarar=True)
            + ws.codificar_frame(ws.OP_CONT, b"b" * 60, fin=True, enmascarar=True)
        )
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(exceso, max_payload=100)
        self.assertEqual(e.exception.codigo_cierre, 1009)

        # continuación inesperada sin inicio -> 1002
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(ws.codificar_frame(ws.OP_CONT, b"x", fin=True, enmascarar=True))
        self.assertEqual(e.exception.codigo_cierre, 1002)

        # texto intercalado dentro de fragmento -> 1002
        intercalado = (
            ws.codificar_frame(ws.OP_TEXTO, b"a", fin=False, enmascarar=True)
            + ws.codificar_frame(ws.OP_TEXTO, b"b", fin=True, enmascarar=True)
        )
        with self.assertRaises(ws.ErrorWS) as e:
            leer_msg_ws(intercalado)
        self.assertEqual(e.exception.codigo_cierre, 1002)

    def test_close_frame(self):
        cerrados = []
        with self.assertRaises(ws.CierreWS) as e:
            leer_msg_ws(ws.frame_close(1001, "chau", enmascarar=True), on_close=cerrados.append)
        self.assertEqual(e.exception.codigo, 1001)
        self.assertEqual(cerrados, [1001])

    def test_lector_sync_rechaza_mascara_y_payload_largo(self):
        a, b = socket.socketpair()
        try:
            # servidor manda frame enmascarado: el cliente debe rechazar con 1002
            lector = ws.LectorWSSync(a, maximo=128)
            b.sendall(ws.frame_texto(b"hola", enmascarar=True))
            with self.assertRaises(ws.ErrorWS) as e:
                lector.linea(1.0)
            self.assertEqual(e.exception.codigo_cierre, 1002)

            # servidor anuncia payload > maximo sin mandar el cuerpo: rechaza al instante (1009)
            a2, b2 = socket.socketpair()
            try:
                lector2 = ws.LectorWSSync(a2, maximo=64)
                b2.sendall(struct.pack("!BBH", 0x81, 126, 500))
                with self.assertRaises(ws.ErrorWS) as e:
                    lector2.linea(1.0)
                self.assertEqual(e.exception.codigo_cierre, 1009)
            finally:
                a2.close()
                b2.close()
        finally:
            a.close()
            b.close()


class TestParseoDirecciones(unittest.TestCase):
    def test_esquemas_y_atajos(self):
        p = red.parsear_destino
        self.assertEqual(p("wss://truco.ejemplo.com"),
                         red.Destino("wss", "truco.ejemplo.com", 443, "/"))
        self.assertEqual(p("wss://truco.ejemplo.com:8443/ws"),
                         red.Destino("wss", "truco.ejemplo.com", 8443, "/ws"))
        self.assertEqual(p("ws://127.0.0.1:4747/ws"),
                         red.Destino("ws", "127.0.0.1", 4747, "/ws"))
        self.assertEqual(p("ws://localhost"),
                         red.Destino("ws", "localhost", 80, "/"))
        self.assertEqual(p("https://algo-lindo.trycloudflare.com"),
                         red.Destino("wss", "algo-lindo.trycloudflare.com", 443, "/"))
        self.assertEqual(p("https://algo-lindo.trycloudflare.com/"),
                         red.Destino("wss", "algo-lindo.trycloudflare.com", 443, "/"))
        self.assertEqual(p("http://127.0.0.1:4747"),
                         red.Destino("ws", "127.0.0.1", 4747, "/"))
        self.assertEqual(p("algo-lindo.trycloudflare.com"),
                         red.Destino("wss", "algo-lindo.trycloudflare.com", 443, "/"))
        self.assertEqual(p("algo-lindo.trycloudflare.com/ws"),
                         red.Destino("wss", "algo-lindo.trycloudflare.com", 443, "/ws"))
        # TCP clásico intacto
        self.assertEqual(p("192.168.1.50:4747"), red.Destino("tcp", "192.168.1.50", 4747, ""))
        self.assertEqual(p("192.168.1.50"), red.Destino("tcp", "192.168.1.50", red.PUERTO, ""))
        self.assertEqual(p("127.0.0.1:4747"), red.Destino("tcp", "127.0.0.1", 4747, ""))
        self.assertEqual(p("localhost:4747"), red.Destino("tcp", "localhost", 4747, ""))
        self.assertEqual(p("localhost"), red.Destino("tcp", "localhost", red.PUERTO, ""))
        self.assertEqual(p("mi-pc.local"), red.Destino("tcp", "mi-pc.local", red.PUERTO, ""))
        self.assertEqual(p("[::1]:4747"), red.Destino("tcp", "::1", 4747, ""))
        self.assertEqual(p("fe80::1"), red.Destino("tcp", "fe80::1", red.PUERTO, ""))
        self.assertEqual(p("truco.ejemplo.net:4747"),
                         red.Destino("tcp", "truco.ejemplo.net", 4747, ""))

    def test_formatear_destino(self):
        f = red.formatear_destino
        self.assertEqual(f(red.Destino("wss", "a.trycloudflare.com", 443, "/")),
                         "wss://a.trycloudflare.com")
        self.assertEqual(f(red.Destino("wss", "a.trycloudflare.com", 8443, "/ws")),
                         "wss://a.trycloudflare.com:8443/ws")
        self.assertEqual(f(red.Destino("ws", "127.0.0.1", 4747, "/")),
                         "ws://127.0.0.1:4747")
        self.assertEqual(f(red.Destino("tcp", "192.168.1.50", red.PUERTO, "")),
                         "192.168.1.50")
        self.assertEqual(f(red.Destino("tcp", "192.168.1.50", 5000, "")),
                         "192.168.1.50:5000")

    def test_entradas_invalidas_y_ansi(self):
        malas = [
            "", "   ", None,
            "\x1b[31malgo.trycloudflare.com",
            "algo.trycloudflare.com\r\nX-Inject: 1",
            "ftp://ejemplo.com",
            "wss://",
            "wss://ejemplo.com:0",
            "wss://ejemplo.com:99999",
            "wss://user@ejemplo.com",
            "wss://ejemplo.com/ruta?q=1",
            "wss://ejemplo.com/#frag",
            "a b",
            "$(rm -rf /)",
            "https://" + "a" * 260 + ".com",
        ]
        for malo in malas:
            with self.subTest(malo=malo), self.assertRaises(red.ErrorConexion) as e:
                red.parsear_destino(malo)
            self.assertEqual(e.exception.codigo, "direccion")


@unittest.skipUnless(puede_ligar(TUNEL) and puede_ligar(OTRA), "hace falta 127.0.0.2 y .3")
class TestServidorCloudflare(unittest.TestCase):
    def setUp(self):
        self.s = srv.ServidorEnHilo(host="0.0.0.0", puerto=0, pausa_mano=0.05,
                                    rng=random.Random(7), meta=15, cf_de=TUNEL + "/32",
                                    espera_ws=0.4, max_salas_ip=2, aceptar_ws=True)
        self.s.iniciar()
        self.socks = []

    def tearDown(self):
        for x in self.socks:
            x.close()
        self.s.detener()

    def conectar_crudo(self, desde=TUNEL):
        x = socket.socket()
        x.bind((desde, 0))
        x.settimeout(3.0)
        x.connect(("127.0.0.1", self.s.puerto))
        self.socks.append(x)
        return x

    def abrir_ws(self, desde=TUNEL, cf_ip="203.0.113.10", extras=()):
        x = self.conectar_crudo(desde)
        hdrs = list(extras)
        if cf_ip is not None:
            hdrs.append(f"CF-Connecting-IP: {cf_ip}")
        x.sendall(peticion_ws(extras=hdrs))
        resp = b""
        while b"\r\n\r\n" not in resp:
            d = x.recv(4096)
            if not d:
                break
            resp += d
        cabeza, _, resto = resp.partition(b"\r\n\r\n")
        return x, cabeza, resto

    def cerrada(self, x, espera=2.0):
        x.settimeout(espera)
        try:
            while True:
                d = x.recv(4096)
                if not d:
                    return True
        except ConnectionResetError:
            return True
        except socket.timeout:
            return False

    def test_cf_ip_real_v4_v6_y_mapeada(self):
        for enviada, esperada in (
            ("203.0.113.7", "203.0.113.7"),
            ("2001:db8::9", "2001:db8::9"),
            ("::ffff:198.51.100.4", "198.51.100.4"),
        ):
            x, cabeza, resto = self.abrir_ws(cf_ip=enviada)
            self.assertIn(b"101 Switching Protocols", cabeza)
            lector = ws.LectorWSSync(x, inicial=resto)
            x.sendall(ws.frame_texto(
                red.codificar({"t": "hola", "v": red.VERSION, "nombre": "Ana", "crear": True})
                .rstrip(b"\n"),
                enmascarar=True,
            ))
            msg = red.decodificar(lector.linea(2.0), red.MAX_LINEA_SERVIDOR)
            self.assertEqual(msg["t"], "bienvenida")
            self.assertEqual(self.s.servidor.salas[msg["sala"]].ip, esperada)

    def test_cf_sin_ip_multiple_invalida_o_tcp_plano_se_rechaza(self):
        # TCP plano desde --cf-de -> rechazado
        x = self.conectar_crudo(TUNEL)
        x.sendall(red.codificar({"t": "hola", "v": red.VERSION, "nombre": "Ana", "crear": True}))
        resp = x.recv(4096)
        self.assertIn(b"400 Bad Request", resp)
        self.assertTrue(self.cerrada(x))

        # sin CF-Connecting-IP, múltiple, con coma, inválida -> 400
        for hdrs in (
            [],
            ["CF-Connecting-IP: 203.0.113.1", "CF-Connecting-IP: 203.0.113.2"],
            ["CF-Connecting-IP: 203.0.113.1, 203.0.113.2"],
            ["CF-Connecting-IP: basura"],
        ):
            with self.subTest(hdrs=hdrs):
                x, cabeza, _ = self.abrir_ws(cf_ip=None, extras=hdrs)
                self.assertIn(b"400 Bad Request", cabeza)
                self.assertTrue(self.cerrada(x))

    def test_fuera_de_cf_de_ignora_cf_connecting_ip(self):
        # desde OTRA (fuera de --cf-de) con --ws activo: CF-Connecting-IP se ignora
        x, cabeza, resto = self.abrir_ws(
            desde=OTRA, cf_ip="203.0.113.99", extras=["X-Forwarded-For: 1.2.3.4"]
        )
        self.assertIn(b"101 Switching Protocols", cabeza)
        lector = ws.LectorWSSync(x, inicial=resto)
        x.sendall(ws.frame_texto(
            red.codificar({"t": "hola", "v": red.VERSION, "nombre": "Beto", "crear": True})
            .rstrip(b"\n"),
            enmascarar=True,
        ))
        msg = red.decodificar(lector.linea(2.0), red.MAX_LINEA_SERVIDOR)
        self.assertEqual(msg["t"], "bienvenida")
        self.assertEqual(self.s.servidor.salas[msg["sala"]].ip, OTRA)

    def test_limites_salas_y_fallos_por_ip_real_cf(self):
        for ip in ("203.0.113.1", "203.0.113.2"):
            for _ in range(2):
                x, cabeza, resto = self.abrir_ws(cf_ip=ip)
                self.assertIn(b"101", cabeza)
                lector = ws.LectorWSSync(x, inicial=resto)
                x.sendall(ws.frame_texto(
                    red.codificar({"t": "hola", "v": red.VERSION, "nombre": "A", "crear": True})
                    .rstrip(b"\n"),
                    enmascarar=True,
                ))
                self.assertEqual(red.decodificar(lector.linea(2.0), 65536)["t"], "bienvenida")
            x, cabeza, resto = self.abrir_ws(cf_ip=ip)
            lector = ws.LectorWSSync(x, inicial=resto)
            x.sendall(ws.frame_texto(
                red.codificar({"t": "hola", "v": red.VERSION, "nombre": "A", "crear": True})
                .rstrip(b"\n"),
                enmascarar=True,
            ))
            self.assertEqual(red.decodificar(lector.linea(2.0), 65536),
                             {"t": "error", "codigo": "muchas_salas"})

        with mock.patch.object(srv, "MAX_FALLOS_IP", 3):
            for _ in range(4):
                x, _, resto = self.abrir_ws(cf_ip="203.0.113.66")
                lector = ws.LectorWSSync(x, inicial=resto)
                x.sendall(ws.frame_texto(
                    red.codificar({"t": "hola", "v": red.VERSION, "nombre": "X", "sala": "ZZZZZZ"})
                    .rstrip(b"\n"),
                    enmascarar=True,
                ))
                lector.linea(2.0)
            x, _, resto = self.abrir_ws(cf_ip="203.0.113.66")
            lector = ws.LectorWSSync(x, inicial=resto)
            x.sendall(ws.frame_texto(
                red.codificar({"t": "hola", "v": red.VERSION, "nombre": "X", "sala": "ZZZZZZ"})
                .rstrip(b"\n"),
                enmascarar=True,
            ))
            self.assertEqual(red.decodificar(lector.linea(2.0), 65536),
                             {"t": "error", "codigo": "muchos_intentos"})
            # otro jugador con distinta IP real entra sin problema
            x, _, resto = self.abrir_ws(cf_ip="203.0.113.77")
            lector = ws.LectorWSSync(x, inicial=resto)
            x.sendall(ws.frame_texto(
                red.codificar({"t": "hola", "v": red.VERSION, "nombre": "Ok", "crear": True})
                .rstrip(b"\n"),
                enmascarar=True,
            ))
            self.assertEqual(red.decodificar(lector.linea(2.0), 65536)["t"], "bienvenida")

    def test_healthcheck_loopback_exento_de_cf_de(self):
        self.s.llamar(lambda: setattr(self.s.servidor, "cf_de", srv.redes_proxy("127.0.0.0/8")))
        self.assertTrue(red.consultar_servidor("127.0.0.1", self.s.puerto)["dedicado"])
        with mock.patch("sys.stdout"):
            self.assertEqual(srv.main(["--chequear", "--puerto", str(self.s.puerto)]), 0)
        # 127.0.0.2 sigue exigiendo WS + CF-Connecting-IP
        x = self.conectar_crudo(TUNEL)
        x.sendall(red.codificar({"t": "hola", "v": red.VERSION, "consulta": True}))
        self.assertIn(b"400 Bad Request", x.recv(4096))

    def _esperar_en_ws(self, esperado, limite=2.0):
        t0 = time.monotonic()
        while time.monotonic() - t0 < limite:
            if self.s.llamar(lambda: self.s.servidor._en_ws) == esperado:
                return True
            time.sleep(0.02)
        return False

    def test_max_conexiones_cuenta_handshakes_ws_lentos(self):
        self.s.llamar(lambda: setattr(self.s.servidor, "max_conexiones", 2))
        muda1 = self.conectar_crudo(TUNEL)
        muda2 = self.conectar_crudo(TUNEL)
        self.assertTrue(self._esperar_en_ws(2))
        extra = self.conectar_crudo(TUNEL)
        extra.sendall(peticion_ws(extras=["CF-Connecting-IP: 203.0.113.9"]))
        self.assertTrue(self.cerrada(extra, espera=1.0))
        muda1.close()
        self.assertTrue(self._esperar_en_ws(1))
        self.assertTrue(self.cerrada(muda2, espera=2.0))
        self.assertTrue(self._esperar_en_ws(0))
        x, cabeza, _ = self.abrir_ws(cf_ip="203.0.113.9")
        self.assertIn(b"101", cabeza)

    def test_servidor_envia_close_1002_sin_mascara_y_responde_ping(self):
        x, cabeza, resto = self.abrir_ws(cf_ip="203.0.113.20")
        self.assertIn(b"101", cabeza)
        # Ping WS -> servidor responde Pong con mismo payload
        x.sendall(ws.frame_ping(b"hola-ping", enmascarar=True))
        datos = resto + x.recv(4096)
        self.assertEqual(datos[0], 0x80 | ws.OP_PONG)
        self.assertEqual(datos[2:2 + len(b"hola-ping")], b"hola-ping")
        # ahora un frame sin máscara -> servidor devuelve Close 1002 y cierra
        x.sendall(ws.frame_texto(b'{"t":"ping"}', enmascarar=False))
        cierre = x.recv(4096)
        self.assertEqual(cierre[0], 0x80 | ws.OP_CLOSE)
        self.assertEqual(struct.unpack("!H", cierre[2:4])[0], 1002)
        self.assertTrue(self.cerrada(x))

    def test_cf_rechaza_origin_con_403_y_cierra(self):
        x, cabeza, _ = self.abrir_ws(
            cf_ip="203.0.113.21", extras=["Origin: https://evil.example"]
        )
        self.assertTrue(cabeza.startswith(b"HTTP/1.1 403 Forbidden"))
        self.assertNotIn(b"evil.example", cabeza)
        self.assertTrue(self.cerrada(x))


class TestClienteYServidorWS(unittest.TestCase):
    def setUp(self):
        self.s = srv.ServidorEnHilo(host="127.0.0.1", puerto=0, pausa_mano=0.05,
                                    rng=random.Random(19), meta=15, aceptar_ws=True,
                                    keepalive_ws=0.15, silencio_max=1.2)
        self.s.iniciar()
        self.clientes = []

    def tearDown(self):
        for c in self.clientes:
            c.cerrar(chau=False)
        self.s.detener()

    def cliente_ws(self, nombre, **k):
        c = red.ClienteRed("127.0.0.1", self.s.puerto, nombre, esquema="ws", ruta="/ws",
                           **dict(RAPIDO, **k))
        self.clientes.append(c)
        return c

    def test_flujo_completo_crear_unirse_jugar_y_reconectar_por_ws(self):
        info = red.consultar_servidor("127.0.0.1", self.s.puerto, esquema="ws", ruta="/")
        self.assertTrue(info["dedicado"])

        ana = self.cliente_ws("Ana", crear=True)
        cod = ana.conectar()["sala"]
        beto = self.cliente_ws("Beto", sala=cod)
        beto.conectar()

        # simular corte de red de Beto: reconecta solo por WebSocket con el mismo token
        with beto._lock:
            beto._sock.shutdown(socket.SHUT_RDWR)
        recon = None
        fin = time.monotonic() + 4.0
        while time.monotonic() < fin:
            m = beto.recibir(0.05)
            if m and m["t"] == "_red" and m["estado"] == "reconectado":
                recon = m
                break
        self.assertIsNotNone(recon)

        # jugar una mano completa sobre WebSocket
        jugar_hasta({"ana": ana, "beto": beto}, lambda v, _: "jugar:0", mano_terminada)

    def test_keepalive_ws_mantiene_sala_viva_sin_pings_de_aplicacion(self):
        # silencio_max=1.2 y keepalive_ws=0.15; cliente con intervalo_ping muy alto (10s)
        # sobrevive gracias a Ping/Pong de WebSocket
        ana = red.ClienteRed("127.0.0.1", self.s.puerto, "Ana", crear=True,
                             esquema="ws", intervalo_ping=10.0, silencio_max=10.0)
        self.clientes.append(ana)
        cod = ana.conectar()["sala"]
        time.sleep(1.5)
        self.assertTrue(ana.conectado)
        self.assertIn(cod, self.s.servidor.salas)

    def test_menu_buscar_servidor_por_ws_y_guarda_config(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        p_cache = mock.patch.object(truco, "CARPETA_CACHE", cache.name)
        p_cfg = mock.patch.dict(os.environ, {"TRUCO_CONFIG": os.path.join(cache.name, "c.json")})
        p_cache.start()
        p_cfg.start()
        self.addCleanup(p_cfg.stop)
        self.addCleanup(p_cache.stop)
        parar = threading.Event()
        self.addCleanup(parar.set)

        def invitado():
            while not self.s.servidor.salas:
                time.sleep(0.02)
            cod = next(iter(self.s.servidor.salas))
            c = self.cliente_ws("Beto", sala=cod)
            c.conectar()
            bot_cliente(c, parar, chau_en=2)
            c.cerrar(chau=False)

        threading.Thread(target=invitado, daemon=True).start()
        url = f"http://127.0.0.1:{self.s.puerto}"
        t = TerminalBot(jugador_pie, teclas=[url, "\n", "C"])
        cfg = {}
        aviso = truco.buscar_servidor(t, truco.Pantalla(t), cfg, args_red())
        self.assertIn("Beto se fue", aviso)
        esperada = f"ws://127.0.0.1:{self.s.puerto}"
        self.assertEqual(cfg["ultimo_servidor"], esperada)
        self.assertEqual(truco.leer_config()["ultimo_servidor"], esperada)

    def _abrir_crudo_ws(self, extras=()):
        x = socket.create_connection(("127.0.0.1", self.s.puerto), timeout=3.0)
        self.addCleanup(x.close)
        x.settimeout(3.0)
        x.sendall(peticion_ws(extras=extras))
        resp = b""
        while b"\r\n\r\n" not in resp:
            d = x.recv(4096)
            if not d:
                break
            resp += d
        cabeza, _, resto = resp.partition(b"\r\n\r\n")
        return x, cabeza, resto

    def _cerrada(self, x, espera=2.0):
        x.settimeout(espera)
        try:
            while True:
                d = x.recv(4096)
                if not d:
                    return True
        except ConnectionResetError:
            return True
        except socket.timeout:
            return False

    def test_handshake_con_origin_devuelve_403_y_cierra(self):
        x, cabeza, _ = self._abrir_crudo_ws(extras=["Origin: https://evil.example"])
        self.assertTrue(cabeza.startswith(b"HTTP/1.1 403 Forbidden"))
        self.assertNotIn(b"evil.example", cabeza)
        self.assertTrue(self._cerrada(x))

    def test_rafaga_control_ping_y_pong_cierra_con_1008(self):
        cantidad = srv.MAX_MENSAJES + 5
        # 1) ráfaga de Ping (sin datos de aplicación): cierra con 1008 y sin Pong extra
        x, cabeza, resto = self._abrir_crudo_ws()
        self.assertIn(b"101 Switching Protocols", cabeza)
        pongs = []
        lector = ws.LectorWSSync(x, inicial=resto, on_pong=pongs.append)
        with self.assertLogs("truco.servidor", level="WARNING") as logs:
            x.sendall(b"".join(ws.frame_ping(b"p", enmascarar=True) for _ in range(cantidad)))
            with self.assertRaises(ws.CierreWS) as e:
                lector.linea(2.0)
        self.assertEqual(e.exception.codigo, 1008)
        self.assertLessEqual(len(pongs), srv.MAX_MENSAJES)
        self.assertTrue(any("control WebSocket" in m for m in logs.output))
        self.assertTrue(self._cerrada(x))

        # 2) ráfaga de Pong (sin datos de aplicación): también cierra con 1008
        x2, cabeza2, resto2 = self._abrir_crudo_ws()
        self.assertIn(b"101 Switching Protocols", cabeza2)
        lector2 = ws.LectorWSSync(x2, inicial=resto2)
        x2.sendall(b"".join(ws.frame_pong(b"q", enmascarar=True) for _ in range(cantidad)))
        with self.assertRaises(ws.CierreWS) as e2:
            lector2.linea(2.0)
        self.assertEqual(e2.exception.codigo, 1008)
        self.assertTrue(self._cerrada(x2))

        # 3) ráfaga de Ping intercalados dentro de un mensaje fragmentado sin terminar
        x3, cabeza3, resto3 = self._abrir_crudo_ws()
        self.assertIn(b"101 Switching Protocols", cabeza3)
        pongs3 = []
        lector3 = ws.LectorWSSync(x3, inicial=resto3, on_pong=pongs3.append)
        trama = ws.codificar_frame(ws.OP_TEXTO, b'{"t":', fin=False, enmascarar=True) + b"".join(
            ws.frame_ping(b"i", enmascarar=True) for _ in range(cantidad)
        )
        x3.sendall(trama)
        with self.assertRaises(ws.CierreWS) as e3:
            lector3.linea(2.0)
        self.assertEqual(e3.exception.codigo, 1008)
        self.assertLessEqual(len(pongs3), srv.MAX_MENSAJES)
        self.assertTrue(self._cerrada(x3))


class TestOpcionesYErroresTLS(unittest.TestCase):
    def test_cli_cf_de_y_ws_y_cancelacion(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            srv.main(["--cf-de", "999.1.1.1"])
        capturado = {}

        async def falso(args):
            capturado["cf"] = args.cf_de
            capturado["ws"] = args.ws

        with mock.patch.dict(os.environ, {"TRUCO_CF_DE": "172.30.98.10"}), \
                mock.patch.object(srv, "_servir", falso), mock.patch("logging.basicConfig"):
            self.assertEqual(srv.main(["--ws"]), 0)
        self.assertEqual(capturado["cf"], [ipaddress.ip_network("172.30.98.10/32")])
        self.assertTrue(capturado["ws"])

        # cancelación durante handshake WS cierra writer y libera _en_ws
        async def correr():
            s = srv.Servidor(cf_de="172.30.98.10", espera_ws=5.0)
            r = asyncio.StreamReader()
            w = mock.Mock()
            w.get_extra_info.return_value = ("172.30.98.10", 40000)
            tarea = asyncio.create_task(s._atender(r, w))
            await asyncio.sleep(0)
            self.assertEqual(s._en_ws, 1)
            tarea.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await tarea
            self.assertEqual(s._en_ws, 0)
            w.close.assert_called_once()
        asyncio.run(correr())

    def test_wss_usa_tls_verificado_y_errores_claros(self):
        # TLS: verifica que usa ssl.create_default_context() con server_hostname=host
        ctx_falso = mock.Mock()
        ctx_falso.wrap_socket.side_effect = ssl.SSLCertVerificationError("bad cert")
        sock_falso = mock.Mock()
        with mock.patch("socket.create_connection", return_value=sock_falso), \
                mock.patch("ssl.create_default_context", return_value=ctx_falso) as crear_ctx:
            cli = red.ClienteRed("ejemplo.trycloudflare.com", 443, esquema="wss")
            with self.assertRaises(red.ErrorConexion) as e:
                cli._abrir(2.0)
            self.assertEqual(e.exception.codigo, "tls")
            crear_ctx.assert_called_once_with()
            ctx_falso.wrap_socket.assert_called_once_with(
                sock_falso, server_hostname="ejemplo.trycloudflare.com"
            )
            sock_falso.close.assert_called_once()

        # DNS error -> codigo "dns"
        with mock.patch("socket.create_connection", side_effect=socket.gaierror("nxdomain")):
            cli = red.ClienteRed("no-existe.invalid", 443, esquema="wss")
            with self.assertRaises(red.ErrorConexion) as e:
                cli._abrir(2.0)
            self.assertEqual(e.exception.codigo, "dns")
            self.assertIn("túnel", red.texto_error("dns"))

        # Túnel apagado (HTTP 530 de Cloudflare) -> codigo "tunel"
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(1)
        puerto = ls.getsockname()[1]

        def responder_530():
            c, _ = ls.accept()
            c.recv(4096)
            c.sendall(b"HTTP/1.1 530 Origin DNS Error\r\nContent-Length: 0\r\n\r\n")
            c.close()

        threading.Thread(target=responder_530, daemon=True).start()
        try:
            with self.assertRaises(red.ErrorConexion) as e:
                red.consultar_servidor("127.0.0.1", puerto, esquema="ws")
            self.assertEqual(e.exception.codigo, "tunel")
            self.assertIn("URL", red.texto_error("tunel"))
        finally:
            ls.close()


if __name__ == "__main__":
    unittest.main()
