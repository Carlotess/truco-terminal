"""Protocolo de red: codificación, límites, validación, nombres ajenos y descubrimiento LAN."""
import json
import os
import socket
import sys
import threading
import time
import unittest
import unittest.mock

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)

import truco_red as red  # noqa: E402
from truco_motor import Carta, Mesa, Jugador  # noqa: E402

MALICIOSO = ("\x1b]0;titulo\x07\x1b]52;c;ZXZpbA==\x07\x1b[2J\x1b[31mAna\x1b[0m\x00\x08\x7f"
             "\x9b2J\x9d8;;http://x\x9c\u202e\u200b\u2028\ufeff\x1bP+q\x1b\\")


def sin_control(texto):
    return not any(ord(c) < 32 or 0x7f <= ord(c) < 0xa0 for c in texto)


def puerto_udp_libre():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def vista_ejemplo():
    class Mudo(Jugador):
        pass
    import random
    mesa = Mesa({"J": Mudo(), "C": Mudo()}, rng=random.Random(4))
    mesa.repartir()
    return mesa.vista_para("J"), [e.to_dict() for e in mesa.eventos_para("J")]


class TestCodificacion(unittest.TestCase):
    def test_ida_y_vuelta(self):
        msg = {"t": "accion", "seq": 3, "a": "jugar:1"}
        linea = red.codificar(msg)
        self.assertTrue(linea.endswith(b"\n"))
        self.assertEqual(linea.count(b"\n"), 1)
        self.assertEqual(red.decodificar(linea, red.MAX_LINEA_CLIENTE), msg)

    def test_texto_con_salto_de_linea_no_rompe_el_framing(self):
        linea = red.codificar({"t": "hola", "nombre": "a\nb"})
        self.assertEqual(linea.count(b"\n"), 1)        # json escapa el \n

    def test_linea_larga(self):
        with self.assertRaises(red.ErrorProtocolo):
            red.decodificar(b'{"t":"x","a":"' + b"a" * 5000 + b'"}', red.MAX_LINEA_CLIENTE)

    def test_rechaza_lo_que_no_es_un_objeto_con_tipo(self):
        for malo in (b"no json", b"[1,2]", b'"t"', b'{"x":1}', b'{"t":3}', b"\xff\xfe",
                     b'{"t":"x","n":NaN}', b'{"t":"x","n":Infinity}', b""):
            with self.subTest(malo=malo), self.assertRaises(red.ErrorProtocolo):
                red.decodificar(malo, red.MAX_LINEA_CLIENTE)

    def test_anidamiento(self):
        hondo = b'{"t":"x","a":' + b"[" * 50 + b"]" * 50 + b"}"
        with self.assertRaises(red.ErrorProtocolo):
            red.decodificar(hondo, red.MAX_LINEA_SERVIDOR)
        # muy hondo no puede romper el parser (RecursionError) aunque entre en el límite
        with self.assertRaises(red.ErrorProtocolo):
            red.decodificar(b"[" * 60000, 10 ** 6)
        # corchetes dentro de un string no cuentan
        ok = red.decodificar(b'{"t":"x","a":"[[[[[[[[[[[["}', red.MAX_LINEA_CLIENTE)
        self.assertEqual(ok["a"], "[[[[[[[[[[[[")


class TestValidarCliente(unittest.TestCase):
    def test_validos(self):
        v = red.validar_cliente
        self.assertEqual(v({"t": "hola", "v": 1, "nombre": "Ana", "crear": True})["crear"], True)
        self.assertEqual(v({"t": "hola", "v": 1, "nombre": "Ana", "sala": "k7qm2p"})["sala"], "K7QM2P")
        self.assertEqual(v({"t": "accion", "seq": 0, "a": "falta_envido"})["a"], "falta_envido")
        self.assertEqual(v({"t": "volver", "v": 1, "sala": "ABCD23", "token": "0" * 32})["t"], "volver")
        for t in ("listo", "ping", "pong", "chau"):
            self.assertEqual(v({"t": t}), {"t": t})

    def test_invalidos(self):
        malos = [
            {"t": "nada"},
            {"t": "hola", "nombre": "Ana"},                       # sin versión
            {"t": "hola", "v": True, "nombre": "Ana"},            # bool no es versión
            {"t": "hola", "v": 1, "nombre": ["A"]},               # no plano
            {"t": "hola", "v": 1, "nombre": "A", "x": {"y": 1}},  # no plano
            {"t": "hola", "v": 1, "nombre": "A" * 300},           # texto largo
            {"t": "hola", "v": 1, "nombre": "A", "sala": "../../"},
            {"t": "hola", "v": 1, "nombre": "A", "crear": "si"},
            {"t": "accion", "seq": -1, "a": "truco"},
            {"t": "accion", "seq": 1.5, "a": "truco"},
            {"t": "accion", "seq": 1, "a": "jugar:7"},
            {"t": "accion", "seq": 1, "a": "sumar_30_puntos"},
            {"t": "accion", "seq": 1},
            {"t": "volver", "v": 1, "sala": "ABCD23", "token": "corto"},
            {"t": "volver", "v": 1, "sala": "ABCD23", "token": "G" * 32},
            dict({"t": "ping"}, **{f"k{i}": 1 for i in range(10)}),
        ]
        for m in malos:
            with self.subTest(m=str(m)[:60]), self.assertRaises(red.ErrorProtocolo):
                red.validar_cliente(m)


class TestValidarServidor(unittest.TestCase):
    """Un host malicioso no puede meter texto ni rutas: todo se valida campo por campo."""

    def estado(self, **cambios):
        vista, eventos = vista_ejemplo()
        m = {"t": "estado", "tipo": "mano", "seq": 0, "vista": vista, "eventos": eventos}
        m.update(cambios)
        return m

    def test_estado_valido(self):
        m = red.validar_servidor(self.estado())
        self.assertEqual(m["tipo"], "mano")
        self.assertEqual(len(m["vista"]["mis_cartas"]), 3)

    def test_vista_rechaza_campos_raros(self):
        vista, _ = vista_ejemplo()
        cambios = [("mis_cartas", [[99, "Espadas"]]), ("mis_cartas", [[1, "Espadas\x1b[2J"]]),
                   ("puntos", {"J": "\x1b]0;x\x07", "C": 0}), ("mano", "X"), ("nivel", 9),
                   ("acciones", ["rm -rf"]), ("envido_cantos", ["flor"]), ("cartas_rival", 7),
                   ("extra", 1)]
        for k, valor in cambios:
            v = dict(vista)
            v[k] = valor
            with self.subTest(k=k), self.assertRaises(red.ErrorProtocolo):
                red.validar_vista(v)
        sin_clave = dict(vista)
        del sin_clave["turno"]
        with self.assertRaises(red.ErrorProtocolo):
            red.validar_vista(sin_clave)

    def test_eventos_con_texto_o_rutas_maliciosas(self):
        malos = [
            {"tipo": "tengo", "quien": "C", "datos": {"puntos": "\x1b]52;c;eA==\x07"}, "voz": "tengo_20"},
            {"tipo": "canto", "quien": "C", "datos": {"canto": "truco"}, "voz": "../../../etc/passwd"},
            {"tipo": "canto", "quien": "C", "datos": {"canto": "\x1b[2J"}, "voz": None},
            {"tipo": "carta", "quien": "C", "datos": {"carta": [1, "Copas\x07"]}},
            {"tipo": "inventado", "quien": None, "datos": {}},
            {"tipo": "mazo", "quien": "Z", "datos": {}},
            {"tipo": "mazo", "quien": "C", "datos": {"extra": 1}},
            {"tipo": "ronda", "quien": None, "datos": {"n": 1, "resultado": "J",
                                                      "cartas": {"J": [1, "Oros"]}}},
        ]
        for e in malos:
            with self.subTest(e=e["tipo"]), self.assertRaises(red.ErrorProtocolo):
                red.validar_evento(e)

    def test_nombres_y_errores_se_limpian(self):
        b = red.validar_servidor({"t": "bienvenida", "v": 1, "sala": "ABCD23", "token": "a" * 32,
                                  "nombre": MALICIOSO})
        self.assertEqual(b["nombre"], "Ana")
        s = red.validar_servidor({"t": "sala", "estado": "lista", "rival": MALICIOSO})
        self.assertEqual(s["rival"], "Ana")
        with self.assertRaises(red.ErrorProtocolo):
            red.validar_servidor({"t": "error", "codigo": "\x1b[2J"})
        self.assertEqual(red.validar_servidor({"t": "error", "codigo": "sala_llena", "x": "\x1b"}),
                         {"t": "error", "codigo": "sala_llena"})
        self.assertIn("completa", red.texto_error("sala_llena"))
        self.assertEqual(red.texto_error("cualquier_cosa"), "No se pudo conectar.")


class TestLimpiarNombre(unittest.TestCase):
    def test_escapes_y_controles(self):
        self.assertEqual(red.limpiar_nombre(MALICIOSO), "Ana")
        for texto in (MALICIOSO, "\x1b", "\x1b[", "\x1b]8;;", "a\x1bb", "\x9b31m", "ok\x1b[?1049h"):
            limpio = red.limpiar_nombre(texto)
            self.assertTrue(sin_control(limpio), repr(limpio))
            self.assertNotIn("\x1b", limpio)

    def test_unicode_peligroso(self):
        self.assertEqual(red.limpiar_nombre("Ma\u202eria"), "Maria")       # bidi
        self.assertEqual(red.limpiar_nombre("Jo\u200bse"), "Jose")         # ancho cero
        # zalgo: NFC compone la primera tilde (Ź) y las otras 49 se descartan
        self.assertEqual(red.limpiar_nombre("Z" + "\u0301" * 50), "\u0179")
        self.assertEqual(red.limpiar_nombre("Ñoño"), "Ñoño")
        self.assertEqual(red.limpiar_nombre("a\u2028b\nc\td"), "a b c d")

    def test_largo_y_vacios(self):
        self.assertEqual(len(red.limpiar_nombre("x" * 500)), red.MAX_NOMBRE)
        for vacio in ("", "   ", "\x1b[31m", None, 42, ["Ana"]):
            self.assertEqual(red.limpiar_nombre(vacio), "")
        self.assertEqual(red.limpiar_nombre("  Ana   María  "), "Ana María")


class TestDirecciones(unittest.TestCase):
    def test_separar(self):
        s = red.separar_direccion
        self.assertEqual(s("192.168.1.20"), ("192.168.1.20", red.PUERTO))
        self.assertEqual(s(" 192.168.1.20:5000 "), ("192.168.1.20", 5000))
        self.assertEqual(s("mi-pc.local:4747"), ("mi-pc.local", 4747))
        self.assertEqual(s("[fe80::1]:4800"), ("fe80::1", 4800))
        self.assertEqual(s("fe80::1"), ("fe80::1", red.PUERTO))
        for malo in ("", "1.2.3.4:0", "1.2.3.4:99999", "1.2.3.4:x", "a b", "[::1", "$(rm)"):
            with self.subTest(malo=malo), self.assertRaises(red.ErrorConexion):
                s(malo)

    def test_ips_locales_sin_loopback(self):
        for ip in red.ips_locales():
            self.assertFalse(ip.startswith("127."))


class SocketFalso:
    """Un socket UDP que devuelve datagramas preparados (para buscar_salas)."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.enviados = []

    def setsockopt(self, *a):
        pass

    def settimeout(self, t):
        pass

    def sendto(self, datos, destino):
        self.enviados.append((datos, destino))

    def recvfrom(self, n):
        if not self.respuestas:
            raise socket.timeout()
        datos, ip = self.respuestas.pop(0)
        return datos[:n], (ip, 4748)

    def close(self):
        pass


def anuncio(**campos):
    m = {"t": "anuncio", "v": red.VERSION, "nombre": "Ana", "puerto": 4747, "sala": "ABCD23"}
    m.update(campos)
    return red.codificar(m)


class TestDescubrimiento(unittest.TestCase):
    def test_buscar_con_respuestas_falsas(self):
        falso = SocketFalso([
            (anuncio(nombre=MALICIOSO, ip="10.9.9.9"), "192.168.1.30"),
            (anuncio(v=99, sala="ZZZZ22"), "192.168.1.31"),        # otra versión
            (b"basura", "192.168.1.32"),
            (anuncio(sala="QQQQ22", nombre="x" * 600), "192.168.1.33"),  # datagrama gigante
            (anuncio(puerto=70000, sala="PPPP22"), "192.168.1.34"),
        ])
        salas = red.buscar_salas(espera=0.2, destinos=["255.255.255.255"], crear_socket=lambda: falso)
        self.assertEqual(salas, [{"nombre": "Ana", "puerto": 4747, "sala": "ABCD23",
                                  "ip": "192.168.1.30"}])         # la IP es la de quien contestó
        consulta = json.loads(falso.enviados[0][0])
        self.assertEqual(consulta, {"t": "buscar", "v": red.VERSION})

    def test_la_misma_sala_por_varias_interfaces(self):
        falso = SocketFalso([
            (anuncio(ip="192.168.1.30"), "127.0.0.1"),
            (anuncio(ip="192.168.1.30"), "192.168.122.1"),     # puente virtual
            (anuncio(ip="192.168.1.30"), "192.168.1.30"),      # la principal
            (anuncio(ip="192.168.1.30"), "172.17.0.1"),
        ])
        salas = red.buscar_salas(espera=0.2, destinos=["x"], crear_socket=lambda: falso)
        self.assertEqual([s["ip"] for s in salas], ["192.168.1.30"])
        # la IP "principal" del mensaje solo elige entre las que contestaron
        falso = SocketFalso([(anuncio(ip="8.8.8.8"), "192.168.1.40")])
        salas = red.buscar_salas(espera=0.2, destinos=["x"], crear_socket=lambda: falso)
        self.assertEqual([s["ip"] for s in salas], ["192.168.1.40"])

    def test_anunciador_y_busqueda_reales_en_localhost(self):
        puerto = puerto_udp_libre()
        info = {"nombre": "Ana\x1b[31m", "puerto": 4747, "sala": "ABCD23", "ip": "127.0.0.1"}
        a = red.Anunciador(lambda: info, puerto=puerto, host="127.0.0.1")
        self.assertTrue(a.iniciar())
        try:
            salas = red.buscar_salas(espera=0.5, puerto=puerto, destinos=["127.0.0.1"])
            self.assertEqual(salas, [{"nombre": "Ana", "puerto": 4747, "sala": "ABCD23",
                                      "ip": "127.0.0.1"}])
            info = None             # la sala ya no espera rival: no contesta
            self.assertEqual(red.buscar_salas(espera=0.3, puerto=puerto, destinos=["127.0.0.1"]), [])
            # mensajes que no son búsquedas no se contestan
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.3)
            s.sendto(b'{"t":"anuncio","v":1}\n', ("127.0.0.1", puerto))
            with self.assertRaises(socket.timeout):
                s.recvfrom(1024)
            s.close()
        finally:
            a.detener()

    def test_anunciador_limita_respuestas(self):
        puerto = puerto_udp_libre()
        a = red.Anunciador(lambda: {"nombre": "A", "puerto": 1, "sala": "ABCD23"}, puerto=puerto,
                           host="127.0.0.1")
        self.assertTrue(a.iniciar())
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.3)
            for _ in range(60):
                s.sendto(red.codificar({"t": "buscar", "v": red.VERSION}), ("127.0.0.1", puerto))
            n = 0
            try:
                while True:
                    s.recvfrom(1024)
                    n += 1
            except socket.timeout:
                pass
            s.close()
            self.assertLessEqual(n, red.Anunciador.MAX_RESPUESTAS * 2)
            self.assertGreater(n, 0)
        finally:
            a.detener()


class TestFirewall(unittest.TestCase):
    def test_ayudas(self):
        win = "\n".join(red.ayuda_firewall(4747, 4748, sistema="nt"))
        self.assertIn("Redes privadas", win)
        self.assertIn("Privada", win)
        self.assertIn("protocol=TCP localport=4747 profile=private", win)
        self.assertIn("protocol=UDP localport=4748 profile=private", win)
        fw = "\n".join(red.ayuda_firewall(4747, 4748, sistema="posix",
                                          hay=lambda n: n == "firewall-cmd", firewalld_activo=True))
        self.assertIn("sudo firewall-cmd --add-port=4747/tcp --add-port=4748/udp", fw)
        ufw = "\n".join(red.ayuda_firewall(4800, 4748, sistema="posix",
                                           hay=lambda n: n in ("ufw", "firewall-cmd"),
                                           firewalld_activo=False))
        self.assertIn("sudo ufw allow 4800/tcp", ufw)
        otro = "\n".join(red.ayuda_firewall(4747, sistema="posix", hay=lambda n: False))
        self.assertIn("iptables", otro)


class ServidorFalso:
    """Un "host" malicioso: manda lo que se le pida y anota lo que recibe."""

    def __init__(self, lineas):
        self.lineas = lineas
        self.s = socket.socket()
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(1)
        self.puerto = self.s.getsockname()[1]
        self.hilo = threading.Thread(target=self._atender, daemon=True)
        self.hilo.start()

    def _atender(self):
        c, _ = self.s.accept()
        c.recv(4096)
        for l in self.lineas:
            c.sendall(l)
        time.sleep(1.0)
        c.close()
        self.s.close()


class TestWindowsUDP(unittest.TestCase):
    def test_desactiva_el_reset_de_udp_en_windows(self):
        llamadas = []

        class Sock:
            def ioctl(self, flag, valor):
                llamadas.append((flag, valor))
        with unittest.mock.patch.object(socket, "SIO_UDP_CONNRESET", 0x9800000C, create=True):
            red._udp_sin_reset(Sock())
        self.assertEqual(llamadas, [(0x9800000C, False)])
        red._udp_sin_reset(object())            # sin ioctl (Linux): no hace nada


class TestClienteNoConfia(unittest.TestCase):
    def test_host_malicioso(self):
        vista, eventos = vista_ejemplo()
        bueno = red.codificar({"t": "estado", "tipo": "mano", "seq": 0, "vista": vista,
                               "eventos": eventos})
        malo = dict(json.loads(bueno))
        malo["eventos"] = [{"tipo": "tengo", "quien": "C", "datos": {"puntos": "\x1b]0;x\x07"},
                            "voz": "../x"}]
        srv = ServidorFalso([
            red.codificar({"t": "bienvenida", "v": red.VERSION, "sala": "ABCD23", "token": "b" * 32,
                           "nombre": "\x1b[2JYo"}),
            red.codificar({"t": "sala", "estado": "lista", "rival": MALICIOSO}),
            red.codificar(malo),
            b'{"t":"estado","x":' + b"[" * 20 + b"]" * 20 + b"}\n",
            b"\xff\xfe\n",
            bueno,
        ])
        c = red.ClienteRed("127.0.0.1", srv.puerto, "Beto", plazo_reconexion=0.5,
                           rechazo_fatal=0.2, espera_reintento=0.05)
        b = c.conectar()
        self.assertEqual(b["nombre"], "Yo")
        recibidos = []
        fin = time.monotonic() + 3
        while time.monotonic() < fin:
            m = c.recibir(0.1)
            if m:
                recibidos.append(m)
                if m["t"] == "_red" and m["estado"] == "perdida":
                    break
        c.cerrar(chau=False)
        tipos = [m["t"] for m in recibidos]
        self.assertEqual(recibidos[0], {"t": "sala", "estado": "lista", "rival": "Ana"})
        self.assertEqual(tipos.count("estado"), 1)          # solo pasó el estado bueno
        self.assertEqual(c.invalidos, 3)
        self.assertNotIn("\x1b", repr(recibidos))


if __name__ == "__main__":
    unittest.main()
