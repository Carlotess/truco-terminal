"""Servidor con clientes de verdad en localhost: una mano con truco y envido, nada de cartas
ajenas, jugadas inválidas, abusos, desconexión y reconexión."""
import json
import os
import random
import socket
import sys
import threading
import time
import unittest

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)

import truco_red as red  # noqa: E402
import truco_servidor as srv  # noqa: E402

RAPIDO = dict(intervalo_ping=0.2, silencio_max=1.5, espera_reintento=0.05, rechazo_fatal=1.0)


def servidor(**opciones):
    datos = dict(host="127.0.0.1", puerto=0, sala_unica=True, pausa_mano=0.05,
                 rng=random.Random(11), meta=15)
    datos.update(opciones)
    s = srv.ServidorEnHilo(**datos)
    s.iniciar()
    return s


_CRUDOS = []


def cerrar_crudos():
    while _CRUDOS:
        _CRUDOS.pop().cerrar()


class Crudo:
    """Un cliente a mano: manda bytes y lee líneas tal cual llegan (para mirar el cable)."""

    def __init__(self, puerto):
        self.s = socket.create_connection(("127.0.0.1", puerto), timeout=3)
        self.buf = b""
        self.crudo = b""
        _CRUDOS.append(self)

    def mandar(self, msg):
        self.s.sendall(msg if isinstance(msg, bytes) else red.codificar(msg))

    def leer(self, espera=3.0):
        """El próximo mensaje (dict), o None si se cerró la conexión."""
        fin = time.monotonic() + espera
        while b"\n" not in self.buf:
            self.s.settimeout(max(0.01, fin - time.monotonic()))
            try:
                datos = self.s.recv(65536)
            except socket.timeout:
                raise AssertionError("no llegó nada") from None
            except OSError:
                return None
            if not datos:
                return None
            self.buf += datos
            self.crudo += datos
        linea, self.buf = self.buf.split(b"\n", 1)
        return json.loads(linea)

    def leer_tipo(self, t, espera=3.0):
        while True:
            m = self.leer(espera)
            if m is None or m["t"] == t:
                return m

    def cerrada(self, espera=3.0):
        try:
            while True:
                if self.leer(espera) is None:
                    return True
        except AssertionError:
            return False

    def cerrar(self):
        self.s.close()


class Proxy:
    """Proxy TCP entre cliente y servidor: `cortar()` corta en seco las conexiones y
    `congelar()` deja de pasar datos sin cerrar nada (como un wifi que se cae)."""

    def __init__(self, destino):
        self.destino = destino
        self.ls = socket.socket()
        self.ls.bind(("127.0.0.1", 0))
        self.ls.listen(8)
        self.puerto = self.ls.getsockname()[1]
        self.pares = []
        self.congelado = threading.Event()
        self.abierto = True
        threading.Thread(target=self._aceptar, daemon=True).start()

    def _aceptar(self):
        while self.abierto:
            try:
                c, _ = self.ls.accept()
            except OSError:
                return
            if not self.abierto:
                c.close()
                return
            d = socket.create_connection(("127.0.0.1", self.destino))
            self.pares.append((c, d))
            for a, b in ((c, d), (d, c)):
                threading.Thread(target=self._pasar, args=(a, b), daemon=True).start()

    def _pasar(self, a, b):
        try:
            while True:
                datos = a.recv(65536)
                if not datos:
                    break
                while self.congelado.is_set():
                    time.sleep(0.02)
                    if a.fileno() < 0:
                        return
                b.sendall(datos)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def cortar(self):
        for c, d in self.pares:
            for s in (c, d):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                s.close()
        self.pares = []

    def cerrar(self):
        self.abierto = False
        try:
            self.ls.shutdown(socket.SHUT_RDWR)      # despierta al accept() bloqueado
        except OSError:
            pass
        self.ls.close()
        self.cortar()


def elegir_con_cantos(vista, cantado):
    """Bot que fuerza envido y truco en la mano: canta los dos y los quiere."""
    acc = vista["acciones"]
    if vista["envido"] == "pendiente" or vista["truco_pendiente"]:
        return "quiero"
    if "envido" in acc and "envido" not in cantado:
        cantado.add("envido")
        return "envido"
    if "truco" in acc and "truco" not in cantado:
        cantado.add("truco")
        return "truco"
    return "jugar:0"


def jugar_hasta(clientes, elegir, hasta, espera=10.0):
    """Hace jugar a los clientes {nombre: ClienteRed}. Devuelve {nombre: [mensajes]}.
    `hasta(nombre, mensaje)` corta cuando devuelve True para todos."""
    recibidos = {n: [] for n in clientes}
    hechos = set()
    cantado = set()
    fin = time.monotonic() + espera
    while len(hechos) < len(clientes) and time.monotonic() < fin:
        for n, c in clientes.items():
            m = c.recibir(0.01)
            if m is None:
                continue
            recibidos[n].append(m)
            if hasta(n, m):
                hechos.add(n)
                continue
            if m["t"] == "estado" and n not in hechos:
                v = m["vista"]
                if v["terminada"]:
                    c.enviar({"t": "listo"})
                elif v["quien_actua"] == "J":
                    c.enviar({"t": "accion", "seq": v["seq"], "a": elegir(v, cantado)})
    if len(hechos) < len(clientes):
        raise AssertionError(f"no terminó a tiempo: {hechos}")
    return recibidos


def mano_terminada(n, m):
    return m["t"] == "estado" and m["vista"]["terminada"]


class TestSala(unittest.TestCase):
    def setUp(self):
        self.s = servidor()
        self.puerto = self.s.puerto
        self.clientes = []

    def tearDown(self):
        cerrar_crudos()
        for c in self.clientes:
            c.cerrar(chau=False)
        self.s.detener()

    def cliente(self, nombre, crear=False, puerto=None, **op):
        c = red.ClienteRed("127.0.0.1", puerto or self.puerto, nombre, crear=crear, **op)
        c.conectar()
        self.clientes.append(c)
        return c

    def test_mano_completa_con_truco_y_envido(self):
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto")
        r = jugar_hasta({"A": a, "B": b}, elegir_con_cantos, mano_terminada)
        self.assertEqual(r["A"][0], {"t": "sala", "estado": "esperando", "rival": ""})
        self.assertIn({"t": "sala", "estado": "lista", "rival": "Beto", "meta": 15}, r["A"])
        self.assertIn({"t": "sala", "estado": "lista", "rival": "Ana", "meta": 15}, r["B"])
        eventos = [e for m in r["A"] if m["t"] == "estado" for e in m["eventos"]]
        tipos = [e["tipo"] for e in eventos]
        cantos = [e["datos"]["canto"] for e in eventos if e["tipo"] == "canto"]
        self.assertEqual(cantos, ["envido", "truco"])
        for t in ("quiero", "tengo", "envido_ganado", "mano_ganada", "carta", "ronda"):
            self.assertIn(t, tipos)
        fa = [m for m in r["A"] if m["t"] == "estado"][-1]
        fb = [m for m in r["B"] if m["t"] == "estado"][-1]
        # envido querido (2) + truco querido (2): 4 puntos repartidos, vistos al revés
        self.assertEqual(sum(fa["vista"]["puntos"].values()), 4)
        self.assertEqual(fa["vista"]["puntos"]["J"], fb["vista"]["puntos"]["C"])
        self.assertEqual(fa["seq"], fb["seq"])
        self.assertEqual(fa["pausa"], 0.05)             # entre manos: pausa con tiempo
        # los dos ven el mismo partido; el que fue mano lo ven al revés
        self.assertEqual(fa["vista"]["mano"], {"J": "C", "C": "J"}[fb["vista"]["mano"]])

    def test_ningun_cliente_recibe_cartas_ajenas(self):
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto")
        r = jugar_hasta({"A": a, "B": b}, lambda v, c: "jugar:0" if "jugar:0" in v["acciones"]
                        else "quiero", mano_terminada)
        por_seq = {n: {m["seq"]: m for m in r[n] if m["t"] == "estado"} for n in r}
        self.assertTrue(por_seq["A"])
        for yo, otro in (("A", "B"), ("B", "A")):
            for seq, m in por_seq[yo].items():
                ajenas = por_seq[otro][seq]["vista"]["mis_cartas"]     # las que el otro tiene
                texto = json.dumps(m)
                for carta in ajenas:
                    self.assertNotIn(json.dumps(carta), texto, f"{yo} vio una carta de {otro}")
                v = m["vista"]
                self.assertLessEqual(set(v), set(red.validar_vista(dict(v))))
                self.assertNotIn("cartas", v)
                self.assertNotIn("envido_pts", v)

    def test_cable_sin_cartas_ajenas_ni_secretos(self):
        """Mirando los bytes: el que se une nunca recibe las 3 cartas del otro, ni el rng."""
        a = self.cliente("Ana", crear=True)
        b = Crudo(self.puerto)
        b.mandar({"t": "hola", "v": red.VERSION, "nombre": "Beto"})
        estado_b = b.leer_tipo("estado")
        m_a = None
        while m_a is None or m_a["t"] != "estado":
            m_a = a.recibir(2)
        cartas_a = m_a["vista"]["mis_cartas"]
        self.assertEqual(len(cartas_a), 3)
        for carta in cartas_a:
            self.assertNotIn(json.dumps(carta, separators=(",", ":")).encode(), b.crudo)
        self.assertNotIn(b"token\":\"" + a.token.encode(), b.crudo)
        self.assertEqual(estado_b["vista"]["cartas_rival"], 3)
        b.cerrar()

    def test_jugada_vieja_invalida_y_fuera_de_turno(self):
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto")
        vistas = {}
        fin = time.monotonic() + 3
        while len(vistas) < 2 and time.monotonic() < fin:
            for n, c in (("A", a), ("B", b)):
                m = c.recibir(0.01)
                if m and m["t"] == "estado":
                    vistas[n] = (c, m["vista"])
        (ca, va), (cb, vb) = vistas["A"], vistas["B"]
        actua, espera = ((ca, va), (cb, vb)) if va["quien_actua"] == "J" else ((cb, vb), (ca, va))

        def siguiente(c):
            while True:
                m = c.recibir(2)
                self.assertIsNotNone(m)
                if m["t"] in ("error", "estado"):
                    return m
        # el que no le toca
        espera[0].enviar({"t": "accion", "seq": espera[1]["seq"], "a": "jugar:0"})
        self.assertEqual(siguiente(espera[0]), {"t": "error", "codigo": "accion_invalida"})
        self.assertEqual(siguiente(espera[0])["tipo"], "completo")
        # una acción que no está entre las legales (subir sin truco pendiente)
        actua[0].enviar({"t": "accion", "seq": actua[1]["seq"], "a": "subir"})
        self.assertEqual(siguiente(actua[0]), {"t": "error", "codigo": "accion_invalida"})
        self.assertEqual(siguiente(actua[0])["tipo"], "completo")
        # número de jugada viejo: se descarta y se reenvía el estado
        actua[0].enviar({"t": "accion", "seq": actua[1]["seq"] + 5, "a": "jugar:0"})
        self.assertEqual(siguiente(actua[0]), {"t": "error", "codigo": "viejo"})
        completo = siguiente(actua[0])
        self.assertEqual((completo["tipo"], completo["seq"]), ("completo", actua[1]["seq"]))
        self.assertEqual(completo["vista"]["mis_cartas"], actua[1]["mis_cartas"])
        # y la buena sí
        actua[0].enviar({"t": "accion", "seq": actua[1]["seq"], "a": "jugar:0"})
        m = siguiente(actua[0])
        self.assertEqual((m["t"], m["tipo"], m["seq"]), ("estado", "accion", actua[1]["seq"] + 1))

    def test_nombre_malicioso_llega_limpio(self):
        a = self.cliente("Ana", crear=True)
        b = Crudo(self.puerto)
        b.mandar({"t": "hola", "v": red.VERSION,
                  "nombre": "\x1b]52;c;ZXZpbA==\x07Beto\x1b[2J‮\x9b1m"})
        while True:
            m = a.recibir(2)
            self.assertIsNotNone(m)
            if m["t"] == "sala" and m["estado"] == "lista":
                break
        self.assertEqual(m["rival"], "Beto")
        bienvenida = b.leer()
        self.assertEqual((bienvenida["t"], bienvenida["nombre"]), ("bienvenida", "Beto"))
        b.leer_tipo("estado")
        for prohibido in (b"\x1b", b"\x07", b"\\u001b", "\u202e".encode(), b"\\u202e", b"\xc2\x9b"):
            self.assertNotIn(prohibido, b.crudo)
        b.cerrar()

    def test_sala_llena_y_sin_sala(self):
        a = self.cliente("Ana", crear=True)
        self.cliente("Beto")
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Cacho"})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "sala_llena"})
        self.assertTrue(c.cerrada())
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Cacho", "crear": True})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "sala_ocupada"})
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Cacho", "sala": "ZZZZ22"})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "sala_inexistente"})
        with self.assertRaises(red.ErrorConexion) as e:
            red.ClienteRed("127.0.0.1", self.puerto, "Dora").conectar()
        self.assertEqual(e.exception.codigo, "sala_llena")
        self.assertTrue(a.conectado)

    def test_chau_avisa_al_rival(self):
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto")
        b.cerrar(chau=True)
        msgs = []
        while True:
            m = a.recibir(3)
            self.assertIsNotNone(m, msgs)
            msgs.append(m)
            if m["t"] == "rival":
                break
        self.assertEqual(m["estado"], "se_fue")


class TestReconexion(unittest.TestCase):
    def setUp(self):
        self.s = servidor()
        self.proxy = Proxy(self.s.puerto)
        self.clientes = []

    def tearDown(self):
        cerrar_crudos()
        for c in self.clientes:
            c.cerrar(chau=False)
        self.proxy.cerrar()
        self.s.detener()

    def cliente(self, nombre, crear=False, **op):
        puerto = self.s.puerto if crear else self.proxy.puerto
        c = red.ClienteRed("127.0.0.1", puerto, nombre, crear=crear, **dict(RAPIDO, **op))
        c.conectar()
        self.clientes.append(c)
        return c

    def esperar(self, c, cond, espera=5.0):
        vistos = []
        fin = time.monotonic() + espera
        while time.monotonic() < fin:
            m = c.recibir(0.05)
            if m is None:
                continue
            vistos.append(m)
            if cond(m):
                return m, vistos
        raise AssertionError(f"no llegó; vistos: {vistos}")

    def primera_vista(self, c):
        return self.esperar(c, lambda m: m["t"] == "estado")[0]["vista"]

    def _corte_y_vuelta(self, cortar):
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto")
        va, vb = self.primera_vista(a), self.primera_vista(b)
        # se juega una carta antes del corte
        c, v = (a, va) if va["quien_actua"] == "J" else (b, vb)
        c.enviar({"t": "accion", "seq": v["seq"], "a": "jugar:0"})
        self.esperar(b, lambda m: m["t"] == "estado" and m["seq"] == 1)
        self.esperar(a, lambda m: m["t"] == "estado" and m["seq"] == 1)
        cortar()
        self.esperar(b, lambda m: m["t"] == "_red" and m["estado"] == "reconectando")
        self.proxy.congelado.clear()
        m, vistos = self.esperar(b, lambda m: m["t"] == "estado" and m["tipo"] == "completo", 8)
        self.assertIn({"t": "_red", "estado": "reconectado"}, vistos)
        self.assertEqual(m["seq"], 1)                         # la partida sigue donde estaba
        self.assertTrue(any(e["tipo"] == "carta" for e in m["eventos"]))
        self.assertTrue(b.conectado)
        return a, b, m

    def test_corte_en_seco_y_reconexion(self):
        a, b, m = self._corte_y_vuelta(self.proxy.cortar)
        # el rival se enteró y después vio que volvió
        _, vistos = self.esperar(a, lambda m: m["t"] == "rival" and m["estado"] == "volvio")
        self.assertIn("desconectado", [x.get("estado") for x in vistos if x["t"] == "rival"])
        self._seguir_jugando(a, b, m)

    def _seguir_jugando(self, a, b, m):
        """Después de volver, el que tiene el turno juega y los dos ven la jugada 2."""
        if m["vista"]["quien_actua"] == "J":
            b.enviar({"t": "accion", "seq": m["seq"], "a": "jugar:0"})
        else:
            a.enviar({"t": "accion", "seq": m["seq"], "a": "jugar:0"})
        for c in (a, b):
            self.esperar(c, lambda x: x["t"] == "estado" and x["seq"] == 2)

    def test_wifi_colgado_se_detecta_por_silencio(self):
        a, b, m = self._corte_y_vuelta(self.proxy.congelado.set)
        self._seguir_jugando(a, b, m)

    def test_token_ajeno_no_entra(self):
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto")
        self.primera_vista(b)
        c = Crudo(self.s.puerto)
        c.mandar({"t": "volver", "v": red.VERSION, "sala": b.sala, "token": "f" * 32})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "token"})
        self.assertTrue(c.cerrada())
        c = Crudo(self.s.puerto)
        c.mandar({"t": "volver", "v": red.VERSION, "sala": "ZZZZ22", "token": b.token})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "sala_inexistente"})

    def test_si_no_vuelve_a_tiempo_el_rival_recibe_aviso(self):
        self.s.servidor.plazo_reconexion = 0.3
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto", plazo_reconexion=0.2)
        self.primera_vista(a)
        self.proxy.cerrar()                     # el proxy no vuelve: Beto no puede volver
        _, vistos = self.esperar(a, lambda m: m["t"] == "rival" and m["estado"] == "se_fue")
        self.assertIn({"t": "rival", "estado": "desconectado", "espera": 0.3}, vistos)
        m, _ = self.esperar(b, lambda m: m["t"] == "_red" and m["estado"] == "perdida")
        self.assertIn(m["motivo"], ("rechazada", "sin_respuesta"))

    def test_servidor_que_se_apaga(self):
        a = self.cliente("Ana", crear=True)
        b = self.cliente("Beto")
        self.primera_vista(b)
        self.s.detener()
        m, vistos = self.esperar(b, lambda m: m["t"] == "_red" and m["estado"] == "perdida")
        self.assertIn({"t": "cerrando"}, vistos)
        self.assertEqual(m["motivo"], "cerrando")


class TestAbusos(unittest.TestCase):
    def setUp(self):
        self.s = servidor(espera_hola=0.5)
        self.puerto = self.s.puerto

    def tearDown(self):
        cerrar_crudos()
        self.s.detener()

    def test_linea_gigante(self):
        c = Crudo(self.puerto)
        c.mandar(b"{" + b"a" * 5000)
        self.assertEqual(c.leer(), {"t": "error", "codigo": "linea_larga"})
        self.assertTrue(c.cerrada())

    def test_json_roto_y_errores_repetidos(self):
        c = Crudo(self.puerto)
        c.mandar(b"{no es json\n")
        self.assertEqual(c.leer(), {"t": "error", "codigo": "mensaje_invalido"})
        c.mandar(b'{"t":"hola","x":' + b"[" * 30 + b"]" * 30 + b"}\n")
        self.assertEqual(c.leer(), {"t": "error", "codigo": "mensaje_invalido"})
        for _ in range(srv.MAX_ERRORES):
            c.mandar(b"\xff\xfe\n")
        self.assertTrue(c.cerrada())

    def test_version_distinta(self):
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION + 1, "nombre": "Ana", "crear": True})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "version", "esperada": red.VERSION})
        self.assertTrue(c.cerrada())
        # del lado del cliente: un servidor de otra versión se informa con un texto fijo
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(1)

        def otra_version():
            c, _ = ls.accept()
            c.recv(1024)
            c.sendall(red.codificar({"t": "error", "codigo": "version",
                                     "esperada": red.VERSION + 1}))
            c.close()
        threading.Thread(target=otra_version, daemon=True).start()
        with self.assertRaises(red.ErrorConexion) as e:
            red.ClienteRed("127.0.0.1", ls.getsockname()[1], "Ana", crear=True).conectar()
        ls.close()
        # el otro lado es más nuevo: el que tiene que actualizar es este juego
        self.assertEqual(e.exception.codigo, "version_vieja")
        self.assertIn("actualizalo", red.texto_error("version_vieja"))

    def test_hay_que_saludar_primero_y_rapido(self):
        c = Crudo(self.puerto)
        c.mandar({"t": "accion", "seq": 0, "a": "truco"})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "falta_hola"})
        self.assertTrue(c.cerrada())
        c = Crudo(self.puerto)                  # no dice nada: se corta solo
        t0 = time.monotonic()
        self.assertTrue(c.cerrada(3))
        self.assertLess(time.monotonic() - t0, 2.5)

    def test_rafaga_de_mensajes(self):
        c = Crudo(self.puerto)
        c.mandar(b'{"t":"ping"}\n' * 200)
        vistos = []
        while True:
            m = c.leer()
            if m is None:
                break
            vistos.append(m["t"])
        self.assertIn("error", vistos)
        self.assertLess(vistos.count("pong"), 60)

    def test_conexiones_por_ip(self):
        self.s.servidor.max_por_ip = 2
        abiertas = [Crudo(self.puerto), Crudo(self.puerto)]
        time.sleep(0.1)
        c = Crudo(self.puerto)
        self.assertEqual(c.leer(), {"t": "error", "codigo": "lleno"})
        for x in abiertas:
            x.cerrar()

    def test_fuerza_bruta_de_tokens(self):
        for _ in range(srv.MAX_FALLOS_IP + 1):
            c = Crudo(self.puerto)
            c.mandar({"t": "volver", "v": red.VERSION, "sala": "ABCD23", "token": "0" * 32})
            c.leer()
            c.cerrar()
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Ana", "crear": True})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "muchos_intentos"})

    def test_una_excepcion_en_la_sala_no_tira_el_servidor(self):
        a = red.ClienteRed("127.0.0.1", self.puerto, "Ana", crear=True)
        a.conectar()
        b = red.ClienteRed("127.0.0.1", self.puerto, "Beto")
        b.conectar()
        sala = next(iter(self.s.servidor.salas.values()))
        original = sala.accion

        def rota(*args):
            raise RuntimeError("bug")
        sala.accion = rota
        a.enviar({"t": "accion", "seq": 0, "a": "mazo"})
        while True:
            m = a.recibir(2)
            self.assertIsNotNone(m)
            if m["t"] == "error":
                break
        self.assertEqual(m["codigo"], "interno")
        sala.accion = original
        self.assertTrue(a.conectado)
        c = Crudo(self.puerto)          # el servidor sigue atendiendo
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Cacho"})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "sala_llena"})
        a.cerrar(chau=False)
        b.cerrar(chau=False)


class TestDedicadoYAnuncio(unittest.TestCase):
    def test_salas_con_codigo(self):
        s = servidor(sala_unica=False)
        try:
            a = red.ClienteRed("127.0.0.1", s.puerto, "Ana", crear=True)
            ba = a.conectar()
            self.assertRegex(ba["sala"], r"^[2-9A-HJ-NP-Z]{6}$")
            c = Crudo(s.puerto)
            c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Beto"})
            self.assertEqual(c.leer(), {"t": "error", "codigo": "falta_sala"})
            b = red.ClienteRed("127.0.0.1", s.puerto, "Beto", sala=ba["sala"].lower())
            self.assertEqual(b.conectar()["sala"], ba["sala"])
            a.cerrar(chau=False)
            b.cerrar(chau=False)
        finally:
            cerrar_crudos()
            s.detener()

    def test_anuncia_solo_mientras_espera(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        puerto_udp = s.getsockname()[1]
        s.close()
        sv = servidor(anunciar=True, puerto_anuncio=puerto_udp, meta=18)
        try:
            buscar = lambda: red.buscar_salas(espera=0.4, puerto=puerto_udp, destinos=["127.0.0.1"])  # noqa: E731
            self.assertEqual(buscar(), [])
            a = red.ClienteRed("127.0.0.1", sv.puerto, "Ana", crear=True)
            a.conectar()
            salas = buscar()
            self.assertEqual([(x["nombre"], x["puerto"], x["sala"], x.get("meta")) for x in salas],
                             [("Ana", sv.puerto, a.sala, 18)])
            b = red.ClienteRed("127.0.0.1", sv.puerto, "Beto", sala=salas[0]["sala"])
            b.conectar()
            time.sleep(0.1)
            self.assertEqual(buscar(), [])
            a.cerrar(chau=False)
            b.cerrar(chau=False)
        finally:
            sv.detener()


class _RngManoFija:
    """RNG determinista para repartir manos exactas en tests de red."""

    def __init__(self, mano, cartas_j, cartas_c):
        self.mano = mano
        self.cartas_j = list(cartas_j)
        self.cartas_c = list(cartas_c)

    def choice(self, seq):
        return self.mano

    def shuffle(self, mazo):
        elegidas = self.cartas_j + self.cartas_c
        resto = [c for c in mazo if c not in elegidas]
        mazo[:] = resto + list(reversed(self.cartas_c)) + list(reversed(self.cartas_j))


class TestReglaDelCuatroEnRed(unittest.TestCase):
    def _esperar_estado(self, c, espera=3.0):
        fin = time.monotonic() + espera
        while time.monotonic() < fin:
            m = c.recibir(0.05)
            if m and m["t"] == "estado":
                return m
        raise AssertionError("no llegó estado")

    def _llegar_a_cuatro_en_tercera(self, ultima_b, meta=18, puntos_j=0, puntos_c=0):
        from truco_motor import Carta, texto_evento

        cartas_j = [Carta(5, "Copas"), Carta(3, "Espadas"), Carta(4, "Oros")]
        cartas_c = [Carta(12, "Bastos"), Carta(6, "Copas"), ultima_b]
        sv = servidor(rng=_RngManoFija("J", cartas_j, cartas_c), meta=meta)
        self.addCleanup(sv.detener)
        a = red.ClienteRed("127.0.0.1", sv.puerto, "Ana", crear=True)
        a.conectar()
        self.addCleanup(lambda: a.cerrar(chau=False))
        b = red.ClienteRed("127.0.0.1", sv.puerto, "Beto")
        b.conectar()
        self.addCleanup(lambda: b.cerrar(chau=False))

        ea, eb = self._esperar_estado(a), self._esperar_estado(b)
        if puntos_j or puntos_c:
            def fijar_puntos():
                sala = next(iter(sv.servidor.salas.values()))
                sala.mesa.partida.puntos["J"] = puntos_j
                sala.mesa.partida.puntos["C"] = puntos_c
            sv.llamar(fijar_puntos)

        # R1: Ana 5C, Beto 12B (gana Beto); R2: Beto 6C, Ana 3E (gana Ana); R3: Ana 4O
        for cliente, accion in ((a, "jugar:0"), (b, "jugar:0"),
                                (b, "jugar:0"), (a, "jugar:0"),
                                (a, "jugar:0")):
            seq = ea["seq"]
            cliente.enviar({"t": "accion", "seq": seq, "a": accion})
            ea, eb = self._esperar_estado(a), self._esperar_estado(b)
        return sv, a, b, ea, eb, texto_evento

    def test_falta_del_cuatro_sincroniza_puntos_mensaje_y_continua_mano(self):
        from truco_motor import Carta, Evento
        sv, a, b, ea, eb, texto_evento = self._llegar_a_cuatro_en_tercera(Carta(7, "Espadas"), meta=18)
        self.assertEqual(eb["vista"]["quien_actua"], "J")
        self.assertIn("truco", eb["vista"]["acciones"])

        # Beto canta Truco contra el 4 de Oros teniendo 7 de Espadas -> falta
        b.enviar({"t": "accion", "seq": eb["seq"], "a": "truco"})
        ea, eb = self._esperar_estado(a), self._esperar_estado(b)

        self.assertEqual(ea["vista"]["puntos"], {"J": 2, "C": 0})
        self.assertEqual(eb["vista"]["puntos"], {"J": 0, "C": 2})
        self.assertEqual(ea["vista"]["nivel"], 1)
        self.assertIsNone(ea["vista"]["truco_pendiente"])
        self.assertFalse(ea["vista"]["terminada"])
        self.assertEqual(eb["vista"]["acciones"], ["jugar:0", "mazo"])
        self.assertEqual(ea["eventos"][-1]["tipo"], "truco_al_cuatro")
        self.assertEqual(eb["eventos"][-1]["tipo"], "truco_al_cuatro")
        self.assertIn("+2 pts para Vos.", texto_evento(Evento.from_dict(ea["eventos"][-1]), "J", "Beto"))
        self.assertIn("+2 pts para Ana.", texto_evento(Evento.from_dict(eb["eventos"][-1]), "J", "Ana"))

        # Reintentar Truco desde el cliente es rechazado por el servidor sin sumar más puntos
        b.enviar({"t": "accion", "seq": eb["seq"], "a": "truco"})
        err = b.recibir(2)
        self.assertEqual(err, {"t": "error", "codigo": "accion_invalida"})
        eb = self._esperar_estado(b)
        self.assertEqual(eb["vista"]["puntos"], {"J": 0, "C": 2})

        # Beto juega su última carta (7E > 4O -> Beto gana la mano por 1 pt)
        b.enviar({"t": "accion", "seq": eb["seq"], "a": "jugar:0"})
        ea, eb = self._esperar_estado(a), self._esperar_estado(b)
        self.assertTrue(ea["vista"]["terminada"])
        self.assertFalse(ea["vista"]["partida_terminada"])
        self.assertEqual(ea["vista"]["puntos"], {"J": 2, "C": 1})
        self.assertEqual(eb["vista"]["puntos"], {"J": 1, "C": 2})

    def test_falta_del_cuatro_termina_partida_al_alcanzar_objetivo(self):
        from truco_motor import Carta
        sv, a, b, ea, eb, _ = self._llegar_a_cuatro_en_tercera(
            Carta(1, "Bastos"), meta=18, puntos_j=16, puntos_c=10)
        b.enviar({"t": "accion", "seq": eb["seq"], "a": "truco"})
        ea, eb = self._esperar_estado(a), self._esperar_estado(b)
        self.assertTrue(ea["vista"]["terminada"])
        self.assertTrue(ea["vista"]["partida_terminada"])
        self.assertTrue(eb["vista"]["partida_terminada"])
        self.assertEqual(ea["vista"]["partida_ganador"], "J")
        self.assertEqual(eb["vista"]["partida_ganador"], "C")
        self.assertEqual(ea["vista"]["puntos"], {"J": 18, "C": 10})
        self.assertEqual(eb["vista"]["puntos"], {"J": 10, "C": 18})

    def test_excepcion_otro_cuatro_y_uno_de_espadas_en_red(self):
        from truco_motor import Carta
        for carta in (Carta(4, "Bastos"), Carta(1, "Espadas")):
            with self.subTest(carta=str(carta)):
                _, a, b, ea, eb, _ = self._llegar_a_cuatro_en_tercera(carta, meta=18)
                b.enviar({"t": "accion", "seq": eb["seq"], "a": "truco"})
                ea, eb = self._esperar_estado(a), self._esperar_estado(b)
                self.assertEqual(ea["vista"]["puntos"], {"J": 0, "C": 0})
                self.assertEqual(ea["vista"]["truco_pendiente"], ["C", 2])
                self.assertEqual(eb["vista"]["truco_pendiente"], ["J", 2])
                self.assertEqual(ea["eventos"][-1]["tipo"], "canto")


class TestSinPantalla(unittest.TestCase):
    def test_servidor_no_importa_la_pantalla(self):
        import subprocess
        codigo = ("import sys; sys.path.insert(0, sys.argv[1]); import truco_servidor; "
                  "print(sorted(m for m in ('truco', 'cartas_imagen', 'anotador', 'termios', "
                  "'tty', 'msvcrt', 'winsound') if m in sys.modules))")
        r = subprocess.run([sys.executable, "-I", "-c", codigo, RAIZ], capture_output=True,
                           text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr)


if __name__ == "__main__":
    unittest.main()
