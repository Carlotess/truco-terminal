"""Servidor dedicado: salas por código, vencimientos, límites, versión del protocolo,
la consulta, el healthcheck y la opción 4 del menú («Buscar un servidor»)."""
import os
import random
import socket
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
from test_menu_red import TerminalBot, args_red, bot_cliente, jugador_pie  # noqa: E402
from test_servidor import Crudo, cerrar_crudos, jugar_hasta, mano_terminada  # noqa: E402

RAPIDO = dict(intervalo_ping=0.2, silencio_max=1.5, espera_reintento=0.05, rechazo_fatal=0.5,
              plazo_reconexion=1.0)


def dedicado(**opciones):
    datos = dict(host="127.0.0.1", puerto=0, pausa_mano=0.05, rng=random.Random(11), meta=15)
    datos.update(opciones)
    s = srv.ServidorEnHilo(**datos)
    s.iniciar()
    return s


def puerto_libre():
    x = socket.socket()
    x.bind(("127.0.0.1", 0))
    p = x.getsockname()[1]
    x.close()
    return p


class Base(unittest.TestCase):
    opciones = {}

    def setUp(self):
        self.s = dedicado(**self.opciones)
        self.puerto = self.s.puerto
        self.clientes = []

    def tearDown(self):
        for c in self.clientes:
            c.cerrar(chau=False)
        cerrar_crudos()
        self.s.detener()

    def cliente(self, nombre, **k):
        c = red.ClienteRed("127.0.0.1", self.puerto, nombre, **dict(RAPIDO, **k))
        self.clientes.append(c)
        return c

    def esperar(self, c, t, espera=3.0, **campos):
        fin = time.monotonic() + espera
        while time.monotonic() < fin:
            m = c.recibir(0.05)
            if m and m["t"] == t and all(m.get(k) == v for k, v in campos.items()):
                return m
        raise AssertionError(f"no llegó {t} {campos}")


class TestCodigos(Base):
    def test_codigo_corto_sin_letras_confusas(self):
        codigos = set()
        for i in range(3):
            c = self.cliente(f"Ana{i}", crear=True)
            b = c.conectar()
            self.assertEqual(len(b["sala"]), 6)
            self.assertTrue(set(b["sala"]) <= set(red.ALFABETO_SALA))
            codigos.add(b["sala"])
        self.assertEqual(len(codigos), 3)
        for confusa in "0O1I":
            self.assertNotIn(confusa, red.ALFABETO_SALA)

    def test_normalizar_y_mostrar_codigo(self):
        self.assertEqual(red.normalizar_codigo(" k7q-m2p "), "K7QM2P")
        self.assertEqual(red.normalizar_codigo("K7Q M2P"), "K7QM2P")
        self.assertIsNone(red.normalizar_codigo("K7QM2"))        # corto
        self.assertIsNone(red.normalizar_codigo("K7QM2P9"))      # largo
        self.assertIsNone(red.normalizar_codigo("K0QM2P"))       # 0 no existe
        self.assertIsNone(red.normalizar_codigo("\x1b[2JABCDEF"))
        self.assertIsNone(red.normalizar_codigo(None))
        self.assertEqual(red.mostrar_codigo("K7QM2P"), "K7Q M2P")

    def test_varias_salas_a_la_vez_cada_una_por_su_codigo(self):
        ana = self.cliente("Ana", crear=True)
        cod_a = ana.conectar()["sala"]
        caro = self.cliente("Caro", crear=True)
        cod_c = caro.conectar()["sala"]
        beto = self.cliente("Beto", sala=cod_c)
        beto.conectar()
        self.assertEqual(self.esperar(caro, "sala", estado="lista")["rival"], "Beto")
        dani = self.cliente("Dani", sala=cod_a)
        dani.conectar()
        self.assertEqual(self.esperar(ana, "sala", estado="lista")["rival"], "Dani")
        self.assertEqual(self.esperar(dani, "sala", estado="lista")["rival"], "Ana")
        # las dos mesas juegan una mano completa, cada una por su lado
        jugar_hasta({"ana": ana, "dani": dani, "caro": caro, "beto": beto},
                    lambda v, _: "jugar:0", mano_terminada)

    def test_sin_codigo_o_con_codigo_equivocado(self):
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Beto"})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "falta_sala"})
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Beto", "sala": "ZZZZZZ"})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "sala_codigo"})
        self.assertIn("código", red.texto_error("sala_codigo"))

    def test_sala_completa(self):
        ana = self.cliente("Ana", crear=True)
        cod = ana.conectar()["sala"]
        self.cliente("Beto", sala=cod).conectar()
        with self.assertRaises(red.ErrorConexion) as e:
            self.cliente("Caro", sala=cod).conectar()
        self.assertEqual(e.exception.codigo, "sala_llena")

    def test_fuerza_bruta_de_codigos(self):
        with mock.patch.object(srv, "MAX_FALLOS_IP", 3):
            for _ in range(4):
                c = Crudo(self.puerto)
                c.mandar({"t": "hola", "v": red.VERSION, "nombre": "X", "sala": "ZZZZZZ"})
                c.leer()
            c = Crudo(self.puerto)
            c.mandar({"t": "hola", "v": red.VERSION, "nombre": "X", "sala": "ZZZZZZ"})
            self.assertEqual(c.leer(), {"t": "error", "codigo": "muchos_intentos"})


class TestConsulta(Base):
    opciones = dict(lista_publica=True)

    def test_info_y_lista_con_nombres_limpios(self):
        info = red.consultar_servidor("127.0.0.1", self.puerto)
        self.assertTrue(info["dedicado"])
        self.assertTrue(info["publica"])
        self.assertEqual(info["lista"], [])
        ana = self.cliente("\x1b]0;hack\x07Ana\x1b[31m", crear=True)
        cod = ana.conectar()["sala"]
        info = red.consultar_servidor("127.0.0.1", self.puerto)
        self.assertEqual(info["lista"], [{"sala": cod, "nombre": "Ana"}])
        # la que ya empezó no aparece
        self.cliente("Beto", sala=cod).conectar()
        self.esperar(ana, "sala", estado="lista")
        self.assertEqual(red.consultar_servidor("127.0.0.1", self.puerto)["lista"], [])

    def test_la_consulta_no_deja_la_conexion_abierta(self):
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "consulta": True})
        m = c.leer()
        self.assertEqual(m["t"], "info")
        self.assertTrue(c.cerrada())

    def test_cliente_desconfia_de_la_lista(self):
        malo = {"t": "info", "v": red.VERSION, "dedicado": True,
                "lista": [{"sala": "ABCDEF", "nombre": "\x1b[2J" + "x" * 50}]}
        info = red.validar_servidor(malo)
        self.assertEqual(info["lista"][0]["nombre"], "x" * red.MAX_NOMBRE)
        with self.assertRaises(red.ErrorProtocolo):
            red.validar_servidor(dict(malo, lista=[{"sala": "no!"}]))
        with self.assertRaises(red.ErrorProtocolo):
            red.validar_servidor(dict(malo, lista=[{"sala": "ABCDEF"}] * 50))


class TestListaPrivadaPorDefecto(Base):
    def test_sin_lista(self):
        self.cliente("Ana", crear=True).conectar()
        info = red.consultar_servidor("127.0.0.1", self.puerto)
        self.assertFalse(info["publica"])
        self.assertEqual(info["lista"], [])

    def test_sala_unica_no_es_dedicado(self):
        s = dedicado(sala_unica=True)
        try:
            self.assertFalse(red.consultar_servidor("127.0.0.1", s.puerto)["dedicado"])
            self.assertIsNone(s.servidor.espera_sala)       # autohost: no vence
        finally:
            s.detener()


class TestVencimientos(Base):
    opciones = dict(espera_sala=0.3, inactividad_sala=0.5, barrido=0.05)

    def test_sala_sin_rival_vence(self):
        ana = self.cliente("Ana", crear=True)
        cod = ana.conectar()["sala"]
        self.assertEqual(self.esperar(ana, "error")["codigo"], "sala_vencida")
        self.assertEqual(self.esperar(ana, "_red", estado="perdida")["motivo"], "cerrando")
        time.sleep(0.7)
        self.assertNotIn(cod, self.s.servidor.salas)
        with self.assertRaises(red.ErrorConexion) as e:
            self.cliente("Beto", sala=cod).conectar()
        self.assertEqual(e.exception.codigo, "sala_codigo")

    def test_partida_abandonada_se_cierra(self):
        ana = self.cliente("Ana", crear=True)
        cod = ana.conectar()["sala"]
        beto = self.cliente("Beto", sala=cod)
        beto.conectar()
        # nadie juega: a los 0,5 s se cierra para los dos
        self.assertEqual(self.esperar(ana, "error", codigo="sala_inactiva")["codigo"],
                         "sala_inactiva")
        self.esperar(beto, "error", codigo="sala_inactiva")
        time.sleep(1.0)
        self.assertEqual(self.s.servidor.salas, {})

    def test_jugando_no_vence(self):
        ana = self.cliente("Ana", crear=True)
        cod = ana.conectar()["sala"]
        beto = self.cliente("Beto", sala=cod)
        beto.conectar()
        # una partida que se juega dura más que la espera y la inactividad
        jugar_hasta({"ana": ana, "beto": beto}, lambda v, _: time.sleep(0.1) or "jugar:0",
                    lambda n, m: m["t"] == "estado" and m["vista"]["puntos"]["J"]
                    + m["vista"]["puntos"]["C"] >= 6, espera=10)
        self.assertIn(cod, self.s.servidor.salas)


class TestBarrer(unittest.TestCase):
    def test_vida_maxima_y_limpieza_de_contadores(self):
        s = dedicado(vida_sala=100.0, barrido=0)
        try:
            c = red.ClienteRed("127.0.0.1", s.puerto, "Ana", crear=True, **RAPIDO)
            cod = c.conectar()["sala"]
            sala = s.servidor.salas[cod]
            sala.estado = "jugando"         # como si estuviera en una partida
            s.servidor._fallos["1.2.3.4"].append(time.monotonic() - 120)
            s.servidor._nuevas["1.2.3.4"].append(time.monotonic() - 120)
            s.llamar(lambda: s.servidor.barrer(sala.creada + 50))
            self.assertNotEqual(sala.estado, "terminada")
            self.assertNotIn("1.2.3.4", s.servidor._fallos)    # no crecen para siempre
            self.assertNotIn("1.2.3.4", s.servidor._nuevas)
            s.llamar(lambda: s.servidor.barrer(sala.creada + 101))
            self.assertEqual(sala.estado, "terminada")
            c.cerrar(chau=False)
        finally:
            s.detener()


class TestLimites(Base):
    opciones = dict(max_salas=3, max_salas_ip=2, max_nuevas_ip=200)

    def test_salas_por_ip_y_maximo_de_salas(self):
        for i in range(2):
            self.cliente(f"A{i}", crear=True).conectar()
        with self.assertRaises(red.ErrorConexion) as e:
            self.cliente("A3", crear=True).conectar()
        self.assertEqual(e.exception.codigo, "muchas_salas")
        self.s.servidor.max_salas_ip = 10
        self.cliente("A4", crear=True).conectar()
        with self.assertRaises(red.ErrorConexion) as e:
            self.cliente("A5", crear=True).conectar()
        self.assertEqual(e.exception.codigo, "lleno")
        self.assertTrue(red.consultar_servidor("127.0.0.1", self.puerto)["lleno"])

    def test_conexiones_nuevas_por_minuto(self):
        self.s.servidor.max_nuevas_ip = 3
        for _ in range(3):
            c = Crudo(self.puerto)
            c.mandar({"t": "hola", "v": red.VERSION, "consulta": True})
            self.assertEqual(c.leer()["t"], "info")
        c = Crudo(self.puerto)
        self.assertTrue(c.cerrada())            # cortada sin contestar

    def test_linea_y_json_y_rafaga(self):
        c = Crudo(self.puerto)
        c.mandar(b"x" * (red.MAX_LINEA_CLIENTE + 10) + b"\n")
        self.assertEqual(c.leer(), {"t": "error", "codigo": "linea_larga"})
        c = Crudo(self.puerto)
        c.mandar(b'{"t":"hola","v":2,"x":' + b"[" * 30 + b"]" * 30 + b"}\n")
        self.assertEqual(c.leer(), {"t": "error", "codigo": "mensaje_invalido"})
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": red.VERSION, "nombre": "Ana", "crear": True})
        c.leer_tipo("sala")
        c.mandar(red.codificar({"t": "ping"}) * 200)
        self.assertIsNotNone(c.leer_tipo("error"))
        self.assertTrue(c.cerrada())

    def test_nombre_con_escapes_llega_limpio_al_rival(self):
        ana = self.cliente("\x1b]52;c;aGFjaw==\x07Ana‮", crear=True)
        cod = ana.conectar()["sala"]
        beto = red.ClienteRed("127.0.0.1", self.puerto, "x", sala=cod, **RAPIDO)
        self.clientes.append(beto)
        beto.nombre = "\x1b[2J\x9b31mBeto"      # como un cliente modificado: sin limpiar
        beto.conectar()
        self.assertEqual(self.esperar(beto, "sala", estado="lista")["rival"], "Ana")
        self.assertEqual(self.esperar(ana, "sala", estado="lista")["rival"], "Beto")


class TestVersion(Base):
    def test_cliente_viejo_recibe_error_de_version(self):
        c = Crudo(self.puerto)
        c.mandar({"t": "hola", "v": 1, "nombre": "Ana", "crear": True})
        self.assertEqual(c.leer(), {"t": "error", "codigo": "version", "esperada": red.VERSION})
        self.assertTrue(c.cerrada())
        # el juego viejo (v1) muestra su texto fijo de "versión": se le pide actualizar
        self.assertIn("git pull", red.texto_error("version"))
        # y uno nuevo frente a uno más nuevo sabe que el que tiene que actualizar es él
        self.assertEqual(red.codigo_rechazo({"codigo": "version", "esperada": red.VERSION + 1}),
                         "version_vieja")
        self.assertEqual(red.codigo_rechazo({"codigo": "version", "esperada": 1}),
                         "version_servidor")

    def test_consulta_a_un_servidor_viejo(self):
        for respuesta in (b'{"t":"error","codigo":"version","esperada":1}\n',
                          b'{"t":"error","codigo":"mensaje_invalido"}\n'):
            ls = socket.socket()
            ls.bind(("127.0.0.1", 0))
            ls.listen(1)

            def viejo():
                c, _ = ls.accept()
                c.recv(1024)
                c.sendall(respuesta)
                c.close()
            threading.Thread(target=viejo, daemon=True).start()
            with self.assertRaises(red.ErrorConexion) as e:
                red.consultar_servidor("127.0.0.1", ls.getsockname()[1])
            ls.close()
            self.assertEqual(e.exception.codigo, "version_servidor")
            self.assertIn("actualizarlo", red.texto_error("version_servidor"))


class TestLineaDeComandos(unittest.TestCase):
    def test_chequear(self):
        s = dedicado()
        try:
            with mock.patch("sys.stdout"):
                self.assertEqual(srv.main(["--chequear", "--puerto", str(s.puerto)]), 0)
        finally:
            s.detener()
        with mock.patch("sys.stderr"):
            self.assertEqual(srv.main(["--chequear", "--puerto", str(puerto_libre())]), 1)

    def test_opciones_invalidas(self):
        for malas in (["--max-salas", "0"], ["--puerto", "70000"], ["--espera-sala", "-1"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                srv.main(malas)


class TestMenuServidor(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.p_cache = mock.patch.object(truco, "CARPETA_CACHE", self.cache.name)
        self.p_cache.start()
        self.p_cfg = mock.patch.dict(os.environ, {"TRUCO_CONFIG": os.path.join(self.cache.name, "c.json")})
        self.p_cfg.start()
        self.parar = threading.Event()
        self.s = dedicado(lista_publica=True)
        self.dir = f"127.0.0.1:{self.s.puerto}"

    def tearDown(self):
        self.parar.set()
        self.s.detener()
        self.p_cfg.stop()
        self.p_cache.stop()
        self.cache.cleanup()

    def test_crear_sala_y_el_otro_entra_con_el_codigo(self):
        def invitado():
            while not self.s.servidor.salas:
                time.sleep(0.02)
            cod = next(iter(self.s.servidor.salas))
            c = red.ClienteRed("127.0.0.1", self.s.puerto, "Beto",
                               sala=red.normalizar_codigo(red.mostrar_codigo(cod).lower()))
            c.conectar()
            bot_cliente(c, self.parar, chau_en=2)
            c.cerrar(chau=False)

        threading.Thread(target=invitado, daemon=True).start()
        t = TerminalBot(jugador_pie, teclas=[self.dir, "\n", "C"])
        cfg = {}
        aviso = truco.buscar_servidor(t, truco.Pantalla(t), cfg, args_red())
        texto = t.texto()
        self.assertIn("Dirección del servidor", texto)
        self.assertIn("Código de la sala", texto)
        cod = [ln for ln in texto.splitlines() if "│" in ln and "  " in ln]
        self.assertTrue(cod)
        self.assertIn("BETO", texto)
        self.assertIn("Beto se fue", aviso)
        self.assertEqual(cfg["ultimo_servidor"], self.dir)
        self.assertEqual(truco.leer_config()["ultimo_servidor"], self.dir)

    def test_unirse_escribiendo_el_codigo(self):
        ana = red.ClienteRed("127.0.0.1", self.s.puerto, "Ana", crear=True)
        cod = ana.conectar()["sala"]
        threading.Thread(target=bot_cliente, args=(ana, self.parar), kwargs={"chau_en": 2},
                         daemon=True).start()
        escrito = red.mostrar_codigo(cod).lower()           # "k7q m2p": se acepta igual
        t = TerminalBot(jugador_pie, teclas=["U", "zz", "\n", "\x15", escrito, "\n"])
        aviso = truco.buscar_servidor(t, truco.Pantalla(t), {"ultimo_servidor": self.dir},
                                      args_red(nombre="Beto"), destino=self.dir)
        texto = t.texto()
        self.assertIn("Salas esperando rival", texto)
        self.assertIn("Ana", texto)
        self.assertIn("El código tiene 6 letras", texto)     # "zz" no es un código
        self.assertIn("ANA", texto)
        self.assertIn("Ana se fue", aviso)

    def test_elegir_de_la_lista(self):
        ana = red.ClienteRed("127.0.0.1", self.s.puerto, "Ana", crear=True)
        ana.conectar()
        threading.Thread(target=bot_cliente, args=(ana, self.parar), kwargs={"chau_en": 1},
                         daemon=True).start()
        t = TerminalBot(jugador_pie, teclas=["\n"])
        aviso = truco.buscar_servidor(t, truco.Pantalla(t), {}, args_red(nombre="Beto"),
                                      destino=self.dir)
        self.assertIn("se fue", aviso)

    def test_direccion_sin_servidor_y_volver(self):
        nadie = f"127.0.0.1:{puerto_libre()}"
        t = TerminalBot(teclas=[truco.ESC])
        aviso = truco.buscar_servidor(t, truco.Pantalla(t), {}, args_red(), destino=nadie)
        self.assertEqual(aviso, "")
        self.assertIn("nadie atiende", t.texto())
        # una sala de la red local no es un servidor dedicado
        lan = dedicado(sala_unica=True)
        try:
            t = TerminalBot(teclas=[truco.ESC])
            truco.buscar_servidor(t, truco.Pantalla(t), {}, args_red(),
                                  destino=f"127.0.0.1:{lan.puerto}")
            self.assertIn("red local", t.texto())
        finally:
            lan.detener()

    def test_codigo_equivocado_avisa_y_sigue_en_el_servidor(self):
        t = TerminalBot(teclas=["U", "ZZZ ZZZ", "\n", truco.ESC, truco.ESC])
        truco.buscar_servidor(t, truco.Pantalla(t), {}, args_red(), destino=self.dir)
        self.assertIn("No hay ninguna sala abierta con ese", t.texto())

    def test_cancelar_la_sala_creada_la_cierra(self):
        t = TerminalBot(teclas=["C", truco.ESC, truco.ESC, truco.ESC])
        truco.buscar_servidor(t, truco.Pantalla(t), {}, args_red(), destino=self.dir)
        self.assertIn("Cerraste la sala.", t.texto())
        fin = time.monotonic() + 3
        while self.s.servidor.salas and time.monotonic() < fin:
            time.sleep(0.05)
        self.assertEqual(self.s.servidor.salas, {})

    def test_regla_cuatro_en_servidor_dedicado(self):
        """La regla del 4 funciona en sala por código (protocolo v2) y manda meta en sala lista."""
        class RngFijo:
            def __init__(self, cj, cc):
                self.cj, self.cc = list(cj), list(cc)

            def choice(self, seq):
                return "J"

            def shuffle(self, mazo):
                elegidas = self.cj + self.cc
                resto = [c for c in mazo if c not in elegidas]
                mazo[:] = resto + list(reversed(self.cc)) + list(reversed(self.cj))

        cj = [truco.Carta(5, "Copas"), truco.Carta(3, "Espadas"), truco.Carta(4, "Oros")]
        cc = [truco.Carta(12, "Bastos"), truco.Carta(6, "Copas"), truco.Carta(7, "Espadas")]
        sv = dedicado(meta=18, rng=RngFijo(cj, cc))
        self.addCleanup(sv.detener)
        ana = red.ClienteRed("127.0.0.1", sv.puerto, "Ana", crear=True, **RAPIDO)
        self.addCleanup(lambda: ana.cerrar(chau=False))
        cod = ana.conectar()["sala"]
        beto = red.ClienteRed("127.0.0.1", sv.puerto, "Beto", sala=cod, **RAPIDO)
        self.addCleanup(lambda: beto.cerrar(chau=False))
        beto.conectar()

        def elegir(v, cantado):
            if ("truco" not in cantado and len(v["bazas"]) == 3
                    and "C" in v["bazas"][2] and "truco" in v["acciones"]):
                cantado.add("truco")
                return "truco"
            return "jugar:0"

        r = jugar_hasta({"A": ana, "B": beto}, elegir, mano_terminada)
        self.assertIn({"t": "sala", "estado": "lista", "rival": "Beto", "meta": 18}, r["A"])
        self.assertIn({"t": "sala", "estado": "lista", "rival": "Ana", "meta": 18}, r["B"])
        eventos_a = [e for m in r["A"] if m["t"] == "estado" for e in m["eventos"]]
        eventos_b = [e for m in r["B"] if m["t"] == "estado" for e in m["eventos"]]
        falta_a = [e for e in eventos_a if e["tipo"] == "truco_al_cuatro"]
        falta_b = [e for e in eventos_b if e["tipo"] == "truco_al_cuatro"]
        self.assertEqual(len(falta_a), 1)
        self.assertEqual(falta_a[0]["datos"], {"ganador": "J", "puntos": 2})
        self.assertEqual(len(falta_b), 1)
        self.assertEqual(falta_b[0]["datos"], {"ganador": "C", "puntos": 2})
        final_a = [m for m in r["A"] if m["t"] == "estado"][-1]["vista"]
        self.assertEqual(final_a["meta"], 18)
        self.assertEqual(final_a["puntos"], {"J": 2, "C": 1})


if __name__ == "__main__":
    unittest.main()
