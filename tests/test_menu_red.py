"""Menú, teclado con tiempo, nombres en la mesa y la partida en red vista desde la pantalla."""
import argparse
import io
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)

import truco  # noqa: E402
import truco_red as red  # noqa: E402
import truco_servidor as srv  # noqa: E402
from truco import quitar_ansi  # noqa: E402


class TerminalBot:
    """Terminal sin TTY que contesta las teclas mirando el pie de la última pantalla."""

    interactiva = False

    def __init__(self, elegir=None, teclas=None):
        self.frames = []
        self.elegir = elegir
        self.teclas = list(teclas or [])
        self.despertares = 0
        self.entrada = io.StringIO()
        self.salida = io.StringIO()

    def tamano(self):
        return (100, 40)

    def celda(self):
        return None

    def mostrar(self, lineas, antes="", despues=""):
        self.frames.append([quitar_ansi(l) for l in lineas])

    def despertar(self):
        self.despertares += 1

    def pie(self):
        return self.frames[-1][-1] if self.frames else ""

    def texto(self):
        return "\n".join("\n".join(f) for f in self.frames)

    def leer_tecla(self, espera=None, flechas=False, crudo=False):
        if self.teclas:
            return self.teclas.pop(0)
        if espera is not None:
            time.sleep(min(espera, 0.01))
            return truco.SIN_TECLA
        if self.elegir is None:
            raise truco.FinEntrada()
        return self.elegir(self.pie())


def jugador_pie(pie):
    """Elige como lo haría alguien mirando el pie: quiere, juega la primera, sigue."""
    if "[S] Quiero" in pie:
        return "S"
    if "Jugar" in pie:
        return "1"
    return "\n"


def bot_cliente(c, parar, eleccion=None, rng=None, chau_en=None):
    """El otro jugador: acciones legales al azar, en un hilo. chau_en: se va en esa jugada."""
    rng = rng or random.Random(5)
    jugadas = 0
    while not parar.is_set():
        m = c.recibir(0.05)
        if m is None:
            continue
        if m["t"] == "_red" and m["estado"] == "perdida":
            return
        if m["t"] != "estado":
            continue
        v = m["vista"]
        if v["partida_terminada"]:
            return
        if v["terminada"]:
            c.enviar({"t": "listo"})
        elif v["quien_actua"] == "J":
            jugadas += 1
            if chau_en is not None and jugadas >= chau_en:
                c.cerrar(chau=True)
                return
            a = eleccion(v) if eleccion else rng.choice(v["acciones"])
            c.enviar({"t": "accion", "seq": v["seq"], "a": a})


def args_red(**k):
    d = dict(nombre="Ana", puerto=0, escuchar="127.0.0.1", meta=15, semilla=3, unirse=None)
    d.update(k)
    return argparse.Namespace(**d)


class TestTeclado(unittest.TestCase):
    def test_sin_tty_la_espera_no_bloquea(self):
        t = truco.Terminal(io.StringIO("1\n"), io.StringIO())
        t0 = time.monotonic()
        self.assertEqual(t.leer_tecla(espera=2.0), truco.SIN_TECLA)
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertEqual(t.leer_tecla(), "1")
        t = truco.Terminal(io.StringIO("Carlos\n"), io.StringIO())
        self.assertEqual(t.leer_tecla(crudo=True), "Carlos\n")

    @unittest.skipIf(os.name == "nt", "pty de Linux")
    def test_pty_flechas_crudo_y_espera(self):
        import tty
        maestro, esclavo = os.openpty()
        tty.setcbreak(esclavo)              # como Terminal.__enter__
        try:
            entrada = os.fdopen(esclavo, "r", closefd=False)
            t = truco.Terminal(entrada, io.StringIO())
            t.interactiva = True
            self.assertEqual(t.leer_tecla(espera=0.05), truco.SIN_TECLA)
            for enviado, kw, esperado in ((b"\x1b[A", {"flechas": True}, truco.ARRIBA),
                                          (b"\x1b[B", {"flechas": True}, truco.ABAJO),
                                          (b"\x1b", {"flechas": True}, truco.ESC),
                                          (b"\x1b[A", {}, ""),
                                          (b"a", {}, "A"),
                                          (b"\xc3\xb1o", {"crudo": True}, "ño"),
                                          (b"\r", {"crudo": True}, "\n")):
                os.write(maestro, enviado)
                time.sleep(0.02)
                self.assertEqual(t.leer_tecla(espera=1.0, **kw), esperado, enviado)
        finally:
            os.close(maestro)
            os.close(esclavo)

    def test_windows_flechas_crudo_y_espera(self):
        cola = []
        msvcrt = types.SimpleNamespace(kbhit=lambda: bool(cola), getwch=lambda: cola.pop(0))
        t = truco.Terminal(io.StringIO(), io.StringIO())
        t.interactiva = True
        t.tamano = lambda: (84, 45)
        with mock.patch.dict(sys.modules, {"msvcrt": msvcrt}), mock.patch.object(truco.os, "name", "nt"):
            cola[:] = ["\xe0", "H"]
            self.assertEqual(t.leer_tecla(flechas=True), truco.ARRIBA)
            cola[:] = ["\xe0", "P"]
            self.assertEqual(t.leer_tecla(flechas=True), truco.ABAJO)
            cola[:] = ["\x1b"]
            self.assertEqual(t.leer_tecla(flechas=True), truco.ESC)
            cola[:] = ["\x1b", "[", "A"]
            self.assertEqual(t.leer_tecla(flechas=True), truco.ARRIBA)
            cola[:] = ["a"]
            self.assertEqual(t.leer_tecla(crudo=True), "a")
            t0 = time.monotonic()
            self.assertEqual(t.leer_tecla(espera=0.1), truco.SIN_TECLA)
            self.assertLess(time.monotonic() - t0, 0.5)
            threading.Timer(0.05, t.despertar).start()
            self.assertEqual(t.leer_tecla(espera=2.0), truco.REDIBUJAR)


class TerminalPausa(TerminalBot):
    interactiva = True


class TestPausaConTiempo(unittest.TestCase):
    def test_sigue_sola(self):
        t = TerminalPausa()
        ui = truco.Interfaz(t, truco.Estado())
        t0 = time.monotonic()
        ui.pausa(0.3, "seguimos en {s} s")
        self.assertGreaterEqual(time.monotonic() - t0, 0.29)
        self.assertIn("seguimos en 1 s", t.pie())

    def test_una_tecla_la_corta_y_la_red_no(self):
        t = TerminalPausa(teclas=[truco.REDIBUJAR, "\n"])
        ui = truco.Interfaz(t, truco.Estado())
        llamadas = []
        ui.al_despertar = lambda: llamadas.append(1) or True
        t0 = time.monotonic()
        ui.pausa(5, "{s}")
        self.assertLess(time.monotonic() - t0, 1)
        self.assertEqual(llamadas, [1])          # lo de la red se guarda para después

    def test_sin_terminal_no_espera(self):
        t = TerminalBot()
        t0 = time.monotonic()
        truco.Interfaz(t, truco.Estado()).pausa(5, "{s}")
        self.assertLess(time.monotonic() - t0, 0.1)

    def test_pedir_se_corta_si_llega_algo_urgente(self):
        t = TerminalPausa(teclas=[truco.REDIBUJAR])
        ui = truco.Interfaz(t, truco.Estado())
        ui.al_despertar = lambda: True
        with self.assertRaises(truco.Interrumpir):
            ui.pedir("pie", {"1"})

    def test_pausa_captura_interrumpir_al_cancelar_menu(self):
        t = TerminalPausa(teclas=["Q", truco.REDIBUJAR, "N"])
        ui = truco.Interfaz(t, truco.Estado())
        ui.permitir_menu = True
        llamadas = []
        ui.al_despertar = lambda: llamadas.append(1) or True
        ui.pausa(0.15, "{s}")
        self.assertEqual(llamadas, [1])
        self.assertTrue(ui.permitir_menu)


class TestNombreEnLaMesa(unittest.TestCase):
    def estado(self, rival):
        st = truco.Estado()
        st.rival = rival
        st.mano_cpu = [None] * 3
        st.mano_jug = [truco.Carta(1, "Espadas")] * 3
        st.rondas = ["C"]
        st.mesa_cpu = [truco.Carta(3, "Oros"), None, None]
        st.mesa_jug = [truco.Carta(4, "Copas"), None, None]
        st.es_mano = False
        return st

    def test_tablero_con_el_nombre_del_rival(self):
        for ancho, alto in ((96, 40), (70, 30), (96, truco.ALTO_MINIMO[1])):
            r = truco.armar_tablero(self.estado("Ana"), "", ancho, alto)
            texto = quitar_ansi("\n".join(r[0]))
            self.assertIn("ANA", texto)
            self.assertNotIn("CPU", texto, (ancho, alto))
            for linea in r[0]:
                self.assertLessEqual(truco.ancho_visible(linea), ancho)
        texto = quitar_ansi("\n".join(truco.armar_tablero(self.estado("CPU"), "", 96, 40)[0]))
        self.assertIn("MANO: CPU", texto)
        self.assertIn("GANA CPU", texto)

    def test_nombre_entero_al_costado_de_la_mesa(self):
        rotulo = re.compile(r"(\S+) +┆")         # el rótulo de la fila, antes de la 1ª ranura
        st = self.estado("Pedro")
        st.mesa_cpu = [None, None, None]
        for ancho in (80, 96):
            lineas = [quitar_ansi(l) for l in truco.armar_tablero(st, "", ancho, 40)[0]]
            nombres = [m.group(1) for l in lineas for m in [rotulo.match(l.strip())] if m]
            self.assertIn("PEDRO", nombres, ancho)
        # "CPU" y los nombres cortos quedan centrados en su columna, como antes
        self.assertEqual(truco._rotulo_fila("CPU", 10), (10, "CPU  "))
        self.assertEqual(truco._rotulo_fila("ANA", 10), (10, "ANA  "))
        # más largo: usa el margen izquierdo y termina donde termina "VOS"
        self.assertEqual(truco._rotulo_fila("PEDRO", 10), (9, "PEDRO "))
        # sin margen, se abrevia con "…" y no se sale de la pantalla
        self.assertEqual(truco._rotulo_fila("PEDRO", 0), (0, "PED… "))
        self.assertEqual(truco._rotulo_fila("MAXIMILIANO", 3), (0, "MAXIMI… "))

    def test_nombres_largos_no_desarman_la_mesa(self):
        st = self.estado("Maximiliano Ex")
        for ancho in (66, 80, 96):
            r = truco.armar_tablero(st, "", ancho, 40)
            for linea in r[0]:
                self.assertLessEqual(truco.ancho_visible(linea), min(ancho, truco.ANCHO_MAX))

    def test_textos_y_cartel(self):
        e = truco.Evento("canto", "C", {"canto": "truco"}, "truco")
        self.assertEqual(truco._texto_evento(e, "Ana"), "Ana: ¡Truco!")
        self.assertEqual(truco._texto_evento(e), "CPU: ¡Truco!")
        e = truco.Evento("carta", "C", {"carta": [1, "Oros"]})
        self.assertEqual(truco._texto_evento(e, "Ana"), "Ana jugó Ancho de Oros.")
        st = truco.Estado()
        st.rival = "Ana"
        v = dict(TestCartel.vista(), terminada=True, ganador="C")
        truco._vista_de(st, v)
        self.assertEqual(st.cartel, "ANA GANÓ LA MANO")
        st.rival = "CPU"
        truco._vista_de(st, v)
        self.assertEqual(st.cartel, "LA CPU GANÓ LA MANO")

    def test_aviso_de_red_en_la_barra(self):
        st = self.estado("Ana")
        st.mensaje = "Jugaste 4 de Copas."
        st.aviso = "Ana se desconectó"
        texto = quitar_ansi("\n".join(truco.armar_tablero(st, "pie", 96, 40)[0]))
        self.assertIn("Ana se desconectó", texto)
        self.assertIn("Jugaste 4 de Copas.", texto)


class TestCartel(unittest.TestCase):
    @staticmethod
    def vista():
        class Mudo(truco.Jugador):
            pass
        mesa = truco.Mesa({"J": Mudo(), "C": Mudo()}, rng=random.Random(2))
        mesa.repartir()
        return mesa.vista_para("J")


class TestConfigYMenu(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.ruta = os.path.join(self.dir.name, "sub", "config.json")
        self.env = mock.patch.dict(os.environ, {"TRUCO_CONFIG": self.ruta})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def test_ruta_de_config_en_windows_y_linux(self):
        with mock.patch.dict(os.environ, {"APPDATA": r"C:\Users\x\AppData\Roaming"}), \
                mock.patch.object(truco.os, "name", "nt"):
            del os.environ["TRUCO_CONFIG"]
            self.assertTrue(truco.ruta_config().startswith(r"C:\Users\x\AppData\Roaming"))
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp/xdg"}):
            os.environ.pop("TRUCO_CONFIG", None)
            self.assertEqual(truco.ruta_config(), os.path.join("/tmp/xdg", "truco", "config.json"))

    def test_config_ida_y_vuelta_y_archivo_malicioso(self):
        self.assertEqual(truco.leer_config(), {})
        self.assertTrue(truco.guardar_config({"nombre": "Ana", "ultima_direccion": "1.2.3.4:4747"}))
        self.assertEqual(truco.leer_config(), {"nombre": "Ana", "ultima_direccion": "1.2.3.4:4747"})
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({"nombre": "\x1b]0;x\x07Ana\x1b[2J", "otra": [1]}, f)
        self.assertEqual(truco.leer_config(), {"nombre": "Ana"})
        with open(self.ruta, "w", encoding="utf-8") as f:
            f.write("[no es un objeto")
        self.assertEqual(truco.leer_config(), {})

    def test_menu_con_flechas_numeros_y_salir(self):
        cfg = {"nombre": "Ana"}
        t = TerminalBot(teclas=[truco.ABAJO, truco.ABAJO, "\n"])
        self.assertEqual(truco.menu_inicial(truco.Pantalla(t), cfg), "unirse")
        t = TerminalBot(teclas=[truco.ARRIBA, "\n"])           # da la vuelta: la 4
        self.assertEqual(truco.menu_inicial(truco.Pantalla(t), cfg), "servidor")
        t = TerminalBot(teclas=["2"])
        self.assertEqual(truco.menu_inicial(truco.Pantalla(t), cfg), "hostear")
        t = TerminalBot(teclas=["4"])
        self.assertEqual(truco.menu_inicial(truco.Pantalla(t), cfg), "servidor")
        t = TerminalBot(teclas=["Q"])
        self.assertIsNone(truco.menu_inicial(truco.Pantalla(t), cfg))
        texto = t.texto()
        self.assertIn("Buscar un servidor", texto)
        self.assertNotIn("próximamente", texto)
        self.assertIn("1-4 directo", texto)
        self.assertIn("Jugás como: Ana", texto)
        for frase in ("Jugar contra la CPU", "Hostear una sala", "Unirse a una sala"):
            self.assertIn(frase, texto)

    def test_cambiar_nombre_se_guarda_limpio(self):
        cfg = {}
        t = TerminalBot(teclas=["N", "Car", "l\x1b]0;x\x07", "x\x7fos", "\n", "1"])
        self.assertEqual(truco.menu_inicial(truco.Pantalla(t), cfg), "cpu")
        self.assertEqual(cfg["nombre"], "Carlos")
        self.assertEqual(truco.leer_config()["nombre"], "Carlos")
        # vacío no vale; Esc vuelve sin cambiar
        t = TerminalBot(teclas=["   \n", truco.ESC])
        self.assertIsNone(truco.pedir_texto(truco.Pantalla(t), "T", "P", "A"))
        self.assertIn("Escribí algo.", t.texto())

    def test_pantallas_entran_en_la_terminal(self):
        for cols, filas in ((100, 40), (66, 20), (40, 12)):
            lineas, _ = truco.armar_pantalla(cols, filas, "MENÚ", truco.cuerpo_menu(1, "Ana", "x"), "pie")
            self.assertEqual(len(lineas), max(5, filas))
            for l in lineas:
                self.assertLessEqual(truco.ancho_visible(l), max(24, min(cols, truco.ANCHO_MAX)))


class TestOpciones(unittest.TestCase):
    """Sin opciones se abre el menú; --cpu, --crear-sala y --unirse lo saltean."""

    def correr(self, argv, interactiva=True):
        llamadas = {}

        class TerminalFalsa(truco.Terminal):
            def __init__(self, entrada=None, salida=None):
                super().__init__(io.StringIO(), io.StringIO())
                self.interactiva = interactiva

            def __enter__(self):
                return self

        def menu(terminal, motor, voces, efectos, args, cfg, inicial=None):
            llamadas["menu"] = (inicial, args.unirse)

        def cpu(*a, **k):
            llamadas["cpu"] = k.get("rng")
            return None

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"TRUCO_CONFIG": os.path.join(d, "c.json")}), \
                mock.patch.object(truco, "Terminal", TerminalFalsa), \
                mock.patch.object(truco, "correr_menu", menu), \
                mock.patch.object(truco, "jugar_truco", cpu), \
                mock.patch.object(truco, "abrir_salida_tty", return_value=None), \
                mock.patch.object(truco, "crear_motor", return_value=None), \
                mock.patch("sys.stdout", io.StringIO()):
            truco.main(argv + ["--sin-voz", "--sin-efectos"])
            llamadas["cfg"] = truco.leer_config()
        return llamadas

    def test_rutas(self):
        self.assertEqual(self.correr([])["menu"], (None, None))
        self.assertIn("cpu", self.correr([], interactiva=False))      # sin TTY: como antes
        self.assertIn("cpu", self.correr(["--cpu"]))
        self.assertIn("cpu", self.correr(["--semilla", "4"]))          # opciones de la CPU
        self.assertEqual(self.correr(["--crear-sala"])["menu"], ("hostear", None))
        self.assertEqual(self.correr(["--unirse"])["menu"], ("unirse", ""))
        self.assertEqual(self.correr(["--unirse", "10.0.0.5:5000"])["menu"], ("unirse", "10.0.0.5:5000"))
        r = self.correr(["--crear-sala", "--nombre", "\x1b[31mAna\x1b[0m"])
        self.assertEqual(r["cfg"]["nombre"], "Ana")

    def test_errores(self):
        for argv in (["--cpu", "--crear-sala"], ["--puerto", "0"], ["--nombre", "\x1b[2J"]):
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                self.correr(argv)


class VocesFalsas:
    activa = True
    disponible = True

    def __init__(self):
        self.dichas = []

    def decir(self, quien, clave):
        self.dichas.append((quien, clave))


class TestPartidaRedEnPantalla(unittest.TestCase):
    """La partida en red jugada por la pantalla de verdad (Interfaz, JugadorLocal)."""

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.p_cache = mock.patch.object(truco, "CARPETA_CACHE", self.cache.name)
        self.p_cache.start()
        self.p_cfg = mock.patch.dict(os.environ, {"TRUCO_CONFIG": os.path.join(self.cache.name, "c.json")})
        self.p_cfg.start()
        self.parar = threading.Event()

    def tearDown(self):
        self.parar.set()
        self.p_cfg.stop()
        self.p_cache.stop()
        self.cache.cleanup()

    def servidor(self, **k):
        s = srv.ServidorEnHilo(host="127.0.0.1", puerto=0, sala_unica=True, pausa_mano=0.05,
                               rng=random.Random(7), meta=15, **k)
        s.iniciar()
        self.addCleanup(s.detener)
        return s

    def test_hostear_y_jugar_hasta_el_final(self):
        creados = []
        original = srv.ServidorEnHilo

        class Registrado(original):
            def __init__(self, **k):
                k["pausa_mano"] = 0.05
                super().__init__(**k)
                creados.append(self)

        def invitado():
            while not creados or not creados[-1].puerto:
                time.sleep(0.01)
            time.sleep(0.2)
            c = red.ClienteRed("127.0.0.1", creados[-1].puerto, "Beto\x1b[31m")
            c.conectar()
            bot_cliente(c, self.parar)
            c.cerrar(chau=False)

        threading.Thread(target=invitado, daemon=True).start()
        t = TerminalBot(jugador_pie)
        voces = VocesFalsas()
        with mock.patch.object(srv, "ServidorEnHilo", Registrado):
            aviso = truco.hostear(t, truco.Pantalla(t), {}, args_red(), voces=voces)
        texto = t.texto()
        self.assertIn("Sala de Ana abierta", texto)
        self.assertIn("BETO", texto)                         # el rival por su nombre
        self.assertNotIn("CPU", texto)
        self.assertIn("Fin del partido", texto)
        self.assertRegex(aviso, r"^Última partida: ")
        # cada uno oye lo suyo: el rival con la voz de la CPU ("C"), uno con la propia
        quienes = {q for q, _ in voces.dichas}
        self.assertLessEqual(quienes, {"J", "C"})
        self.assertTrue(voces.dichas)
        self.assertFalse(creados[-1].loop.is_running())       # la sala se cerró al terminar

    def test_unirse_por_ip_y_el_rival_se_va(self):
        s = self.servidor()
        anfitrion = red.ClienteRed("127.0.0.1", s.puerto, "Ana", crear=True)
        anfitrion.conectar()
        hilo = threading.Thread(target=bot_cliente, args=(anfitrion, self.parar),
                                kwargs={"chau_en": 2}, daemon=True)
        hilo.start()
        t = TerminalBot(jugador_pie)
        aviso = truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"),
                             destino=f"127.0.0.1:{s.puerto}")
        self.assertEqual(aviso[:3], "Ana")
        self.assertIn("se fue de la partida", aviso)
        self.assertIn("ANA SE FUE", t.texto())
        self.assertEqual(truco.leer_config().get("ultima_direccion"), f"127.0.0.1:{s.puerto}")

    def test_lo_propio_se_ve_sin_esperar_al_rival(self):
        s = self.servidor()
        anfitrion = red.ClienteRed("127.0.0.1", s.puerto, "Ana", crear=True)
        anfitrion.conectar()

        def lenta(v):                   # el rival tarda en contestar
            time.sleep(0.3)
            if "quiero" in v["acciones"]:
                return "quiero"
            return next(a for a in v["acciones"] if a.startswith("jugar:"))

        threading.Thread(target=bot_cliente, args=(anfitrion, self.parar),
                         kwargs={"eleccion": lenta, "chau_en": 3}, daemon=True).start()
        cantado = []

        def elegir(pie):
            if "[T] Truco" in pie and not cantado:
                cantado.append(True)
                return "T"
            return jugador_pie(pie)

        t = TerminalBot(elegir)
        truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"),
                     destino=f"127.0.0.1:{s.puerto}")
        self.assertTrue(cantado)
        esperando = ["\n".join(f) for f in t.frames if "Juega Ana" in f[-1]]
        # mientras Ana piensa, ya se ve el truco propio en la barra y en el encabezado
        self.assertTrue(any("Vos: ¡Truco!" in f and "¿TRUCO?" in f for f in esperando))

    def test_ip_a_mano_empezando_por_un_numero(self):
        s = self.servidor()
        anfitrion = red.ClienteRed("127.0.0.1", s.puerto, "Ana", crear=True)
        anfitrion.conectar()
        threading.Thread(target=bot_cliente, args=(anfitrion, self.parar), kwargs={"chau_en": 1},
                         daemon=True).start()
        t = TerminalBot(jugador_pie, teclas=["1", f"27.0.0.1:{s.puerto}", "\n"])
        with mock.patch.object(red, "buscar_salas", lambda espera=0.8: []):
            aviso = truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"))
        self.assertIn("Todavía no hay ninguna sala", t.texto())
        self.assertIn("se fue", aviso)

    def test_unirse_a_una_direccion_sin_sala(self):
        t = TerminalBot(jugador_pie)
        import socket
        x = socket.socket()
        x.bind(("127.0.0.1", 0))
        puerto = x.getsockname()[1]
        x.close()
        aviso = truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"),
                             destino=f"127.0.0.1:{puerto}")
        self.assertEqual(aviso, red.texto_error("rechazada"))
        self.assertEqual(truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"),
                                      destino="no es una ip"), red.texto_error("direccion"))

    def test_lista_de_salas_de_la_red(self):
        s = self.servidor()
        anfitrion = red.ClienteRed("127.0.0.1", s.puerto, "Ana", crear=True)
        anfitrion.conectar()
        threading.Thread(target=bot_cliente, args=(anfitrion, self.parar), kwargs={"chau_en": 1},
                         daemon=True).start()
        salas = [{"nombre": "Ana", "ip": "127.0.0.1", "puerto": s.puerto, "sala": anfitrion.sala}]
        t = TerminalBot(jugador_pie, teclas=[truco.REDIBUJAR, "\n"])
        with mock.patch.object(red, "buscar_salas", lambda espera=0.8: salas):
            aviso = truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"))
        self.assertIn("Salas en la red local", t.texto())
        self.assertIn(f"127.0.0.1:{s.puerto}", t.texto())
        self.assertIn("se fue", aviso)


class TestMejorasMenuYPartida(unittest.TestCase):
    """Tests para selector 18/30, salida limpia al menú y cartel final de ganador."""

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.p_cache = mock.patch.object(truco, "CARPETA_CACHE", self.cache.name)
        self.p_cache.start()
        self.p_cfg = mock.patch.dict(os.environ, {"TRUCO_CONFIG": os.path.join(self.cache.name, "c.json")})
        self.p_cfg.start()
        self.parar = threading.Event()

    def tearDown(self):
        self.parar.set()
        self.p_cfg.stop()
        self.p_cache.stop()
        self.cache.cleanup()

    def test_elegir_meta_con_flechas_numeros_y_esc(self):
        # Por defecto 30: Enter elige 30
        t = TerminalBot(teclas=["\n"])
        self.assertEqual(truco.elegir_meta(truco.Pantalla(t), "Contra la CPU", 30), 30)
        # Arriba/Abajo/Izquierda/Derecha alternan a 18
        for flecha in (truco.ARRIBA, truco.ABAJO, truco.IZQUIERDA, truco.DERECHA):
            t = TerminalBot(teclas=[flecha, "\n"])
            self.assertEqual(truco.elegir_meta(truco.Pantalla(t), "Contra la CPU", 30), 18)
        # Números directos 1 y 2
        self.assertEqual(truco.elegir_meta(truco.Pantalla(TerminalBot(teclas=["1"])), "Hostear", 30), 18)
        self.assertEqual(truco.elegir_meta(truco.Pantalla(TerminalBot(teclas=["2"])), "Hostear", 18), 30)
        # Esc cancela
        self.assertIsNone(truco.elegir_meta(truco.Pantalla(TerminalBot(teclas=[truco.ESC])), "Hostear", 30))

    def test_salir_al_menu_en_cpu_calla_audio_y_permite_reiniciar(self):
        class AudioEspia:
            activa = True
            disponible = True
            activos = True
            deshabilitados = False

            def __init__(self):
                self.callados = 0

            def decir(self, *a):
                pass

            def desliz(self):
                pass

            def repartir(self):
                pass

            def callar(self):
                self.callados += 1

        voces = AudioEspia()
        efectos = AudioEspia()
        # Menú -> 1 (CPU) -> 1 (18 pts) -> Q (confirmar) -> N (cancelar) -> Q -> S (volver al menú)
        # -> 1 (CPU otra vez) -> 2 (30 pts) -> Q -> S (volver al menú) -> Q (salir)
        t = TerminalBot(teclas=["1", "1", "Q", "N", "Q", "S", "1", "2", "Q", "S", "Q"])
        args = args_red(meta=30, semilla=3)
        truco.correr_menu(t, None, voces, efectos, args, {"nombre": "Ana"})
        texto = t.texto()
        self.assertIn("[Q] Menú", texto)
        self.assertIn("¿Salir de la partida y volver al menú principal?", texto)
        self.assertIn("VOS: 0/18", texto)
        self.assertIn("VOS: 0/30", texto)
        self.assertIn("Saliste de la partida.", texto)
        self.assertGreaterEqual(voces.callados, 2)
        self.assertGreaterEqual(efectos.callados, 2)

    def test_salir_al_menu_en_host_online_cierra_servidor_y_log(self):
        creados = []
        original = srv.ServidorEnHilo

        class Registrado(original):
            def __init__(self, **k):
                k["pausa_mano"] = 0.05
                super().__init__(**k)
                creados.append(self)

        eventos_rival = []

        def invitado():
            while not creados or not creados[-1].puerto:
                time.sleep(0.01)
            time.sleep(0.15)
            c = red.ClienteRed("127.0.0.1", creados[-1].puerto, "Beto")
            c.conectar()
            fin = time.monotonic() + 5
            while time.monotonic() < fin and not self.parar.is_set():
                m = c.recibir(0.05)
                if m:
                    eventos_rival.append(m)
                    if m["t"] == "rival" and m["estado"] == "se_fue":
                        break
                    if m["t"] == "estado" and m["vista"]["quien_actua"] == "J":
                        c.enviar({"t": "accion", "seq": m["vista"]["seq"], "a": m["vista"]["acciones"][0]})
            c.cerrar(chau=False)

        hilo = threading.Thread(target=invitado, daemon=True)
        hilo.start()

        voces = mock.MagicMock(activa=True, disponible=True)
        efectos = mock.MagicMock(activos=True, deshabilitados=False)
        # Menú -> 2 (Hostear) -> 1 (18 pts) -> al llegar la mesa: Q -> S -> vuelve al menú -> Q salir
        salio = [False]

        def elegir_host(pie):
            if "Sí, volver al menú" in pie:
                salio[0] = True
                return "S"
            if "[Q] Menú" in pie or "Juega" in pie or "Jugar" in pie:
                return "Q"
            return "\n"

        t = TerminalBot(elegir_host, teclas=["2", "1"])
        # Después de volver al menú principal, salir con Q
        orig_leer = t.leer_tecla

        def leer_con_cierre(espera=None, flechas=False, crudo=False):
            if salio[0] and "Elegí cómo jugar" in "\n".join(t.frames[-1]):
                return "Q"
            return orig_leer(espera=espera, flechas=flechas, crudo=crudo)

        t.leer_tecla = leer_con_cierre
        with mock.patch.object(srv, "ServidorEnHilo", Registrado):
            truco.correr_menu(t, None, voces, efectos, args_red(meta=30), {"nombre": "Ana"})
        hilo.join(3)
        self.assertTrue(creados)
        self.assertEqual(creados[-1].servidor.meta, 18)
        self.assertFalse(creados[-1].loop.is_running())
        self.assertGreaterEqual(voces.callar.call_count, 1)
        self.assertGreaterEqual(efectos.callar.call_count, 1)
        # El archivo servidor.log se cerró sin quedar bloqueado en Windows
        log_path = os.path.join(self.cache.name, "servidor.log")
        if os.path.exists(log_path):
            os.unlink(log_path)
        self.assertIn("Partido a 18 puntos", t.texto())
        self.assertTrue(any(m.get("t") == "estado" and m["vista"]["meta"] == 18 for m in eventos_rival))

    def test_hostear_anuncia_y_juega_a_18_puntos_en_red(self):
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        puerto_udp = s.getsockname()[1]
        s.close()
        sv = srv.ServidorEnHilo(host="127.0.0.1", puerto=0, sala_unica=True, meta=18,
                                anunciar=True, puerto_anuncio=puerto_udp, pausa_mano=0.05,
                                rng=random.Random(7))
        sv.iniciar()
        self.addCleanup(sv.detener)
        host_cli = red.ClienteRed("127.0.0.1", sv.puerto, "Ana", crear=True)
        host_cli.conectar()
        self.addCleanup(lambda: host_cli.cerrar(chau=False))
        salas = red.buscar_salas(espera=0.4, puerto=puerto_udp, destinos=["127.0.0.1"])
        self.assertEqual(len(salas), 1)
        self.assertEqual(salas[0]["meta"], 18)
        self.assertIn("(18 pts)", quitar_ansi(truco._opcion_sala(salas[0], 56, True)))
        # Jugar hasta el final a 18 puntos desde el cliente
        threading.Thread(target=bot_cliente, args=(host_cli, self.parar), daemon=True).start()
        t = TerminalBot(jugador_pie)
        aviso = truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"),
                             destino=f"127.0.0.1:{sv.puerto}")
        texto = t.texto()
        self.assertIn("/18 │ ANA", texto)
        self.assertIn("Partido a 18 puntos", texto)
        self.assertIn("╔", texto)
        self.assertIn("╚", texto)
        self.assertRegex(aviso, r"^Última partida: ")

    def test_cartel_ganador_interactivo_resize_y_todos_los_modos(self):
        import cartas_imagen as ci
        # Teclas accidentales ('1', 'X') no cierran el cartel en terminal interactiva;
        # REDIBUJAR adapta tamaño (incluso chica 40x12 sin cortar ╚═══╝) y Enter cierra.
        tamanos = iter([(96, 40), (40, 12), (96, 40), (96, 40)])

        class TermResize(TerminalPausa):
            def __init__(self):
                super().__init__(teclas=["1", truco.REDIBUJAR, "J"])
                self._tam = (96, 40)

            def tamano(self):
                self._tam = next(tamanos, self._tam)
                return self._tam

        t = TermResize()
        accion = truco.mostrar_cartel_final(
            t, None, "★ ¡GANASTE LA PARTIDA! ★", truco.FG_GREEN, "¡Fin del partido!",
            (18, 12), 18, rival="CPU", yo="VOS", detalle="¡GANASTE LA MANO! +2 pt(s).",
            permitir_revancha=True)
        self.assertEqual(accion, "jugar")
        # Todos los frames tienen marco completo arriba y abajo
        for frame in t.frames:
            unido = "\n".join(frame)
            self.assertIn("╔", unido)
            self.assertIn("╚", unido)
            self.assertIn("¡GANASTE LA PARTIDA!", unido)
            self.assertIn("Partido a 18 puntos", unido)
        # Probar render del cartel en los 4 modos de cartas (sixel, kitty, bloques, ascii)
        for modo in truco.MODOS_CARTAS:
            motor = ci.Motor(modo, celda=(8, 17), cache_disco=False, sincronico=True)
            cuerpo = truco.cuerpo_cartel_final(
                "GANÓ BETO", truco.FG_RED, "¡Fin del partido!", (21, 30), 30,
                rival="Beto", yo="Ana", detalle="Beto ganó la mano. +2 pt(s).")
            lineas, imgs = truco.armar_pantalla(96, 40, "FIN DEL PARTIDO", cuerpo,
                                                "[Enter]/[Esc] Volver al menú principal", motor=motor)
            texto = "\n".join(quitar_ansi(l) for l in lineas)
            self.assertIn("GANÓ BETO", texto)
            self.assertIn("ANA  21  —  30  BETO", texto)
            self.assertIn("Partido a 30 puntos", texto)
            if modo in ("sixel", "kitty"):
                self.assertEqual(len(imgs), 2)
            else:
                self.assertEqual(imgs, [])

    def test_salir_al_menu_en_cliente_online(self):
        sv = srv.ServidorEnHilo(host="127.0.0.1", puerto=0, sala_unica=True, meta=18,
                                pausa_mano=0.05, rng=random.Random(7))
        sv.iniciar()
        self.addCleanup(sv.detener)
        host_cli = red.ClienteRed("127.0.0.1", sv.puerto, "Ana", crear=True)
        host_cli.conectar()
        self.addCleanup(lambda: host_cli.cerrar(chau=False))
        recibidos_host = []

        def leer_host():
            fin = time.monotonic() + 5
            while time.monotonic() < fin and not self.parar.is_set():
                m = host_cli.recibir(0.05)
                if m:
                    recibidos_host.append(m)
                    if m["t"] == "rival" and m["estado"] == "se_fue":
                        return
                    if m["t"] == "estado" and m["vista"]["quien_actua"] == "J":
                        host_cli.enviar({"t": "accion", "seq": m["vista"]["seq"],
                                         "a": m["vista"]["acciones"][0]})

        hilo = threading.Thread(target=leer_host, daemon=True)
        hilo.start()
        voces = mock.MagicMock(activa=True, disponible=True)
        efectos = mock.MagicMock(activos=True, deshabilitados=False)

        def elegir_cliente(pie):
            if "Sí, volver al menú" in pie:
                return "S"
            return "Q"

        t = TerminalBot(elegir_cliente)
        aviso = truco.unirse(t, truco.Pantalla(t), {}, args_red(nombre="Beto"),
                             destino=f"127.0.0.1:{sv.puerto}", voces=voces, efectos=efectos)
        hilo.join(3)
        self.assertEqual(aviso, "Saliste de la partida.")
        self.assertGreaterEqual(voces.callar.call_count, 1)
        self.assertGreaterEqual(efectos.callar.call_count, 1)
        self.assertTrue(any(m.get("t") == "rival" and m.get("estado") == "se_fue"
                            for m in recibidos_host))

    def test_servidor_cli_acepta_meta_18(self):
        con_args = {}

        async def fake_servir(args):
            con_args["meta"] = args.meta

        with mock.patch.object(srv, "_servir", fake_servir):
            rc = srv.main(["--a", "18"])
        self.assertEqual(rc, 0)
        self.assertEqual(con_args["meta"], 18)

    def test_partida_red_falta_cuatro_actualiza_pantalla_y_cartel_final(self):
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
        sv = srv.ServidorEnHilo(host="127.0.0.1", puerto=0, sala_unica=True, meta=18,
                                pausa_mano=0.05, rng=RngFijo(cj, cc))
        sv.iniciar()
        self.addCleanup(sv.detener)

        host_cli = red.ClienteRed("127.0.0.1", sv.puerto, "Ana", crear=True)
        host_cli.conectar()
        self.addCleanup(lambda: host_cli.cerrar(chau=False))

        # Cliente Beto se conecta y juega con PartidaRed sobre TerminalBot
        t = TerminalBot()
        cli_beto = red.ClienteRed("127.0.0.1", sv.puerto, "Beto", al_llegar=t.despertar)
        cli_beto.conectar()
        self.addCleanup(lambda: cli_beto.cerrar(chau=False))

        # Fijamos Ana=16, Beto=10 para que la falta de Beto termine la partida (16->18)
        def fijar():
            sala = next(iter(sv.servidor.salas.values()))
            sala.mesa.partida.puntos["J"] = 16
            sala.mesa.partida.puntos["C"] = 10

        # Esperar sala lista en host y fijar puntos antes de empezar jugadas
        fin = time.monotonic() + 3
        estado_host = None
        while time.monotonic() < fin:
            m = host_cli.recibir(0.05)
            if m and m["t"] == "estado":
                estado_host = m
                break
        self.assertIsNotNone(estado_host)
        sv.llamar(fijar)

        # Hilo del host (Ana): juega sus cartas en orden (5C, 3E, 4O)
        def correr_host():
            m = estado_host
            while True:
                if m and m["t"] == "estado":
                    v = m["vista"]
                    if v["partida_terminada"]:
                        return
                    if v["quien_actua"] == "J":
                        host_cli.enviar({"t": "accion", "seq": v["seq"], "a": "jugar:0"})
                m = host_cli.recibir(0.5)
                if m is None:
                    return

        hilo = threading.Thread(target=correr_host, daemon=True)
        hilo.start()

        # Beto juega R1 (1), R2 (1), y en R3 ante el 4O canta Truco (T) -> falta y fin de partida
        acciones_beto = ["1", "1", "T", "\n"]

        def elegir_beto(pie):
            if "Volver al menú principal" in pie:
                return "\n"
            return acciones_beto.pop(0)

        t.elegir = elegir_beto
        motivo, puntos = truco.PartidaRed(t, cli_beto, "Ana", pausa_ronda=0.01,
                                          yo="Beto", meta=18).jugar()
        hilo.join(3)
        self.assertEqual(motivo, "fin")
        self.assertEqual(puntos, (10, 18))
        mensajes = [" ".join(" ".join(f[-3:-1]).split()) for f in t.frames]
        self.assertTrue(any(
            "¡Falta! No se puede cantar Truco al 4 en la última sin otro 4 o el 1 de Espadas. "
            "Truco anulado: +2 pts para Ana." in m for m in mensajes))
        self.assertIn("GANÓ ANA", t.texto())

    def test_partida_red_falta_cuatro_continua_mano_y_actualiza_ambas_pantallas(self):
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
        sv = srv.ServidorEnHilo(host="127.0.0.1", puerto=0, sala_unica=True, meta=18,
                                pausa_mano=0.05, rng=RngFijo(cj, cc))
        sv.iniciar()
        self.addCleanup(sv.detener)

        t_ana = TerminalBot()
        t_beto = TerminalBot()
        cli_ana = red.ClienteRed("127.0.0.1", sv.puerto, "Ana", crear=True, al_llegar=t_ana.despertar)
        cli_ana.conectar()
        self.addCleanup(lambda: cli_ana.cerrar(chau=False))
        cli_beto = red.ClienteRed("127.0.0.1", sv.puerto, "Beto", al_llegar=t_beto.despertar)
        cli_beto.conectar()
        self.addCleanup(lambda: cli_beto.cerrar(chau=False))

        # Ana tira 5C (1), 3E (1), 4O (1) y luego en la 2ª mano se va al menú para cortar limpio
        pasos_ana = ["1", "1", "1", "Q", "S"]
        pasos_beto = ["1", "1", "T", "1"]

        def elegir_ana(pie):
            if "Sí, volver al menú" in pie:
                return "S"
            if "Volver al menú principal" in pie:
                return "\n"
            return pasos_ana.pop(0) if pasos_ana else "Q"

        def elegir_beto(pie):
            if "Volver al menú principal" in pie:
                return "\n"
            return pasos_beto.pop(0) if pasos_beto else "1"

        t_ana.elegir = elegir_ana
        t_beto.elegir = elegir_beto

        res_ana = {}

        def correr_ana():
            res_ana["r"] = truco.PartidaRed(t_ana, cli_ana, "Beto", pausa_ronda=0.01,
                                            yo="Ana", meta=18).jugar()

        hilo = threading.Thread(target=correr_ana, daemon=True)
        hilo.start()
        motivo_b, puntos_b = truco.PartidaRed(t_beto, cli_beto, "Ana", pausa_ronda=0.01,
                                              yo="Beto", meta=18).jugar()
        hilo.join(5)

        self.assertEqual(motivo_b, "se_fue")
        self.assertEqual(puntos_b, (1, 2))
        self.assertEqual(res_ana["r"], ("abandono", (2, 1)))

        msgs_ana = [" ".join(" ".join(f[-3:-1]).split()) for f in t_ana.frames]
        msgs_beto = [" ".join(" ".join(f[-3:-1]).split()) for f in t_beto.frames]
        esperado_ana = ("¡Falta! No se puede cantar Truco al 4 en la última sin otro 4 o el 1 de Espadas. "
                        "Truco anulado: +2 pts para Vos.")
        esperado_beto = ("¡Falta! No se puede cantar Truco al 4 en la última sin otro 4 o el 1 de Espadas. "
                         "Truco anulado: +2 pts para Ana.")
        self.assertTrue(any(esperado_ana in m for m in msgs_ana))
        idx_b = next(i for i, m in enumerate(msgs_beto) if esperado_beto in m)
        self.assertIn("ANA: 2/18", t_beto.frames[idx_b][0])
        self.assertNotIn("[T] Truco", t_beto.frames[idx_b][-1])


if __name__ == "__main__":
    unittest.main()
