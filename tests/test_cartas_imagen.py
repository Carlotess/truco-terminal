"""Tests de las cartas ilustradas (cartas_imagen.py), la mesa 2x3 y ausencia de tecla C."""
import io
import os
import re
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cartas_imagen as ci  # noqa: E402
import truco  # noqa: E402
from truco import Carta, Estado, ManoTruco, Partida, ancho_visible, quitar_ansi  # noqa: E402


def decodificar_sixel(s, w, h):
    """Decodificador mínimo (lo que genera a_sixel) para verificar el resultado."""
    cuerpo = s[s.index("q") + 1:s.rindex("\033\\")]
    cuerpo = re.sub(r'^"[\d;]*', "", cuerpo)
    pix = [[None] * w for _ in range(h)]
    banda = x = 0
    color = None
    i = 0
    while i < len(cuerpo):
        ch = cuerpo[i]
        if ch == "#":
            m = re.match(r"#(\d+)(;2;\d+;\d+;\d+)?", cuerpo[i:])
            if not m.group(2):
                color = int(m.group(1))
            i += m.end()
            continue
        if ch == "$":
            x = 0
        elif ch == "-":
            banda += 1
            x = 0
        else:
            rep = 1
            if ch == "!":
                m = re.match(r"!(\d+)(.)", cuerpo[i:])
                rep, ch = int(m.group(1)), m.group(2)
                i += m.end() - 1
            bits = ord(ch) - 63
            for _ in range(rep):
                for k in range(6):
                    y = banda * 6 + k
                    if bits & (1 << k) and y < h:
                        pix[y][x] = color
                x += 1
        i += 1
    return pix


BARAJA = ci.Baraja()


def motor(modo="sixel", **kw):
    kw.setdefault("celda", (8, 17))
    return ci.Motor(modo, baraja=BARAJA, cache_disco=False, sincronico=True, **kw)


def estado_mitad_de_mano():
    st = Estado()
    st.mano_cpu = [None, None]
    st.mano_jug = [Carta(1, "Espadas"), Carta(7, "Oros")]
    st.mesa_cpu = [Carta(12, "Copas"), None, None]
    st.mesa_jug = [Carta(3, "Bastos"), None, None]
    st.ganador_ronda = "J"
    st.rondas = ["J"]
    st.num_ronda = 1
    st.mensaje = "¡Ganaste la ronda 1!"
    return st


class TestDatos(unittest.TestCase):
    def test_baraja_completa_y_liviana(self):
        claves = set(BARAJA.info["cartas"])
        esperadas = {f"{n}{p[0]}" for n in truco.NUMEROS for p in truco.PALOS} | {"dorso"}
        self.assertEqual(claves, esperadas)
        self.assertLess(os.path.getsize(ci.DATOS), 3 * 1024 * 1024)

    def test_sixel_reproduce_los_pixeles(self):
        w, h, idx = BARAJA.indices("7O")
        pw, ph = 50, 79
        chico = ci.escalar(w, h, idx, pw, ph)
        pix = decodificar_sixel(ci.a_sixel(pw, ph, chico, BARAJA.paleta), pw, ph)
        for y in range(ph):
            for x in range(pw):
                self.assertEqual(pix[y][x], chico[y * pw + x], (x, y))

    def test_modos_con_respaldo_de_texto(self):
        self.assertEqual(ci.MODOS, ["kitty", "sixel", "bloques", "ascii"])
        self.assertEqual(truco.MODOS_CARTAS, ci.MODOS)
        self.assertFalse(hasattr(ci.Motor, "rotar"))         # sin tecla C
        for modo in ci.MODOS:
            self.assertEqual(motor(modo).grafico, modo in ("kitty", "sixel"))
        for invalido in ("texto", "auto", ""):
            with self.assertRaises(ValueError):
                motor(invalido)

    def test_bloques_de_la_carta(self):
        m = motor("bloques")
        lineas = m.lineas_bloques(Carta(7, "Oros"), 12, 9, truco.COLOR_PALO["Oros"])
        self.assertEqual(len(lineas), 9)
        self.assertTrue(all(ancho_visible(l) == 12 for l in lineas))
        self.assertTrue(quitar_ansi(lineas[0]).startswith("7O"))       # índice legible
        self.assertTrue(quitar_ansi(lineas[-1]).endswith("O7"))
        self.assertIn("\033[38;2;", lineas[3])                          # truecolor
        self.assertIs(m.lineas_bloques(Carta(7, "Oros"), 12, 9), lineas)   # cacheada
        self.assertIsNone(m.imagen(Carta(7, "Oros"), 12, 9))
        self.assertIsNone(m.palitos((1,) * 5, 7, 3))


class TestSeleccionDeModo(unittest.TestCase):
    def test_prioridad_kitty_sixel_bloques(self):
        env = {"TERM": "xterm-256color"}
        self.assertEqual(ci.elegir_modo(True, True, env)[0], "kitty")
        self.assertEqual(ci.elegir_modo(False, True, env)[0], "sixel")
        self.assertEqual(ci.elegir_modo(False, False, env)[0], "bloques")
        self.assertEqual(ci.elegir_modo(False, False, {"TERM": "linux"})[0], "ascii")
        self.assertEqual(ci.elegir_modo(False, False, {"TERM": "dumb"})[0], "ascii")

    def test_tmux_screen_y_ssh_usan_bloques_sin_sonda(self):
        for env in ({"TMUX": "/tmp/tmux-1000/default,1,0", "TERM": "tmux-256color"},
                    {"STY": "1234.pts-0.host", "TERM": "xterm-256color"},
                    {"TERM": "screen-256color"},
                    {"SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22", "TERM": "foot"},
                    {"SSH_TTY": "/dev/pts/3", "TERM": "xterm-ghostty"}):
            self.assertEqual(ci.elegir_modo(True, True, env)[0], "bloques", env)
            salida = io.StringIO()
            modo, motivo = ci.detectar(0, salida, env)
            self.assertEqual((modo, salida.getvalue()), ("bloques", ""), env)  # ni una sonda
            self.assertIn("sin imágenes", motivo)

    def test_terminal_que_no_responde_usa_bloques(self):
        r, w = os.pipe()                 # nadie contesta: se vence la espera
        try:
            salida = io.StringIO()
            t0 = time.monotonic()
            modo, motivo = ci.detectar(r, salida, {"TERM": "xterm-256color"})
        finally:
            os.close(r)
            os.close(w)
        self.assertEqual(modo, "bloques")
        self.assertIn("no respondió", motivo)
        self.assertIn("a=q", salida.getvalue())
        self.assertLess(time.monotonic() - t0, 2)

    def test_crear_motor_auto_y_forzado(self):
        t = TerminalFalsa()
        t.entrada.fileno = lambda: 0
        with mock.patch.object(ci, "detectar", return_value=("bloques", "dentro de tmux/screen")):
            m = truco.crear_motor(t, "auto")
        self.assertEqual((m.modo, m.motivo), ("bloques", "dentro de tmux/screen"))
        self.assertEqual(t.al_salir, "")
        for modo in ci.MODOS:
            self.assertEqual(truco.crear_motor(TerminalFalsa(), modo).modo, modo)

    def test_detectar_con_respuestas_simuladas(self):
        casos = [(b"\033_Gi=31;OK\033\\\033[?62;22c", "kitty"),     # ghostty
                 (b"\033[?62;4;22;28;52c", "sixel"),                # foot / Windows Terminal
                 (b"\033[?62;22c", "bloques")]                      # sin imágenes: bloques
        for resp, esperado in casos:
            r, w = os.pipe()
            os.write(w, resp)
            salida = io.StringIO()
            modo, _ = ci.detectar(r, salida, {"TERM": "xterm-256color"})
            os.close(r)
            os.close(w)
            self.assertEqual(modo, esperado)
            self.assertIn("a=q", salida.getvalue())
            self.assertIn("\033[c", salida.getvalue())


class TestTableroConImagenes(unittest.TestCase):
    def test_rectangular_y_proporcionado(self):
        for modo in ("sixel", "kitty"):
            lineas, imagenes, (W, R) = truco.armar_tablero(
                estado_mitad_de_mano(), "pie", 96, 40, motor(modo))
            self.assertLessEqual(len(lineas), 40)
            for l in lineas:
                self.assertEqual(ancho_visible(l), 96, modo)
            # alto/ancho en píxeles cerca de la proporción del naipe (1.58)
            self.assertAlmostEqual(R * 17 / (W * 8), ci.ASPECTO_CARTA, delta=0.15)
            # 2 cartas en mesa (ronda 1) + 2 en tu mano = 4 imágenes
            self.assertEqual(len(imagenes), 4, modo)

    def test_entra_en_tamanos_windows_terminal_y_avisa_si_es_chica(self):
        m = motor("sixel", celda=(10, 20))
        st = estado_mitad_de_mano()
        for cols, filas in ((120, 30), (100, 35), (110, 40), (120, 45), (84, 35), (66, 35)):
            r = truco.armar_tablero(st, "pie", cols, filas, m)
            self.assertIsNotNone(r, (cols, filas))
            lineas, imgs, (W, R) = r
            self.assertLessEqual(len(lineas), filas, (cols, filas))
            ancho_esp = min(cols, truco.ANCHO_MAX)
            self.assertTrue(all(ancho_visible(l) == ancho_esp for l in lineas), (cols, filas))
            self.assertEqual(len(imgs), 4, (cols, filas))
        tamanos = [truco.armar_tablero(st, "", 96, alto, m)[2][0] for alto in (45, 38, 30)]
        self.assertEqual(tamanos, sorted(tamanos, reverse=True))
        self.assertIsNone(truco.armar_tablero(st, "", 96, 20, m))
        self.assertIsNone(truco.armar_tablero(st, "", 50, 40, m))

    def test_destaca_ganadores_de_ronda_en_grilla(self):
        st = estado_mitad_de_mano()
        lineas, _, _ = truco.armar_tablero(st, "", 96, 40, motor("sixel"))
        texto = "\n".join(quitar_ansi(l) for l in lineas)
        self.assertIn("▼ GANA VOS", texto)
        st.rondas = ["P"]
        st.ganador_ronda = "P"
        lineas, _, _ = truco.armar_tablero(st, "", 96, 40, motor("sixel"))
        self.assertIn("= PARDA =", "\n".join(quitar_ansi(l) for l in lineas))

    def test_sixel_asincrono_reserva_espacio_y_dibuja_al_terminar(self):
        m = ci.Motor("sixel", baraja=BARAJA, cache_disco=False, celda=(8, 17))   # asíncrono
        lineas, imagenes, _ = truco.armar_tablero(estado_mitad_de_mano(), "", 96, 40, m)
        self.assertEqual(imagenes, [])          # aún calculando: espacio limpio sin bloques
        self.assertNotIn("▀", "".join(lineas))
        fin = time.monotonic() + 10
        while m.trabajo.ocupado() and time.monotonic() < fin:
            time.sleep(0.05)
        time.sleep(0.2)
        _, imagenes, _ = truco.armar_tablero(estado_mitad_de_mano(), "", 96, 40, m)
        self.assertEqual(len(imagenes), 4)


class TestMesa2x3(unittest.TestCase):
    def test_slots_vacios_y_progresion_3_rondas_y_nueva_mano(self):
        m_img = motor("sixel", celda=(10, 20))
        p = Partida()
        cj = [Carta(3, "Espadas"), Carta(4, "Oros"), Carta(1, "Espadas")]
        cc = [Carta(12, "Copas"), Carta(7, "Espadas"), Carta(2, "Bastos")]
        mano = ManoTruco(p, "C", cj, cc)
        st = Estado()

        # Inicio de mano: los 6 lugares arrancan vacíos y se ven 3 cartas en mano
        truco._vista(st, p, mano)
        self.assertEqual(st.mesa_cpu, [None, None, None])
        self.assertEqual(st.mesa_jug, [None, None, None])
        lineas, imgs, (W, R) = truco.armar_tablero(st, "", 100, 35, m_img)
        texto = "\n".join(quitar_ansi(l) for l in lineas)
        for etiqueta in ("1ª RONDA", "2ª RONDA", "3ª RONDA", "CPU 1ª", "CPU 2ª", "CPU 3ª",
                         "VOS 1ª", "VOS 2ª", "VOS 3ª"):
            self.assertIn(etiqueta, texto)
        self.assertEqual(len(imgs), 3)  # solo las 3 cartas de TUS CARTAS

        # Ronda 1: CPU juega 12C, VOS juega 3E -> gana VOS
        mano.accion("C", "jugar:0")
        mano.accion("J", "jugar:0")
        truco._vista(st, p, mano, ultima_baza=True)
        self.assertEqual(st.mesa_cpu[0], cc[0])
        self.assertEqual(st.mesa_jug[0], cj[0])
        self.assertIsNone(st.mesa_cpu[1])
        self.assertIsNone(st.mesa_jug[1])
        _, imgs_r1, (W, R) = truco.armar_tablero(st, "", 100, 35, m_img)
        self.assertEqual(len(imgs_r1), 4)  # 2 en mesa + 2 en mano

        # Ronda 2: VOS juega 4O, CPU juega 7E -> gana CPU; ronda 1 sigue visible
        mano.accion("J", "jugar:0")
        mano.accion("C", "jugar:0")
        truco._vista(st, p, mano, ultima_baza=True)
        self.assertEqual(st.mesa_cpu[:2], [cc[0], cc[1]])
        self.assertEqual(st.mesa_jug[:2], [cj[0], cj[1]])
        _, imgs_r2, _ = truco.armar_tablero(st, "", 100, 35, m_img)
        self.assertEqual(len(imgs_r2), 5)  # 4 en mesa + 1 en mano

        # Ronda 3: CPU juega 2B, VOS juega 1E -> las 6 cartas visibles en 2x3
        mano.accion("C", "jugar:0")
        mano.accion("J", "jugar:0")
        truco._vista(st, p, mano, ultima_baza=True)
        self.assertEqual(st.mesa_cpu, cc)
        self.assertEqual(st.mesa_jug, cj)
        lineas_r3, imgs_r3, (W, R) = truco.armar_tablero(st, "", 100, 35, m_img)
        col_panel = truco._col_panel(min(100, truco.ANCHO_MAX))
        cartas_r3 = [(f, c, seq) for f, c, seq in imgs_r3 if c < col_panel]
        palitos_r3 = [(f, c, seq) for f, c, seq in imgs_r3 if c >= col_panel]
        self.assertEqual(len(cartas_r3), 6)  # las 6 cartas en la mesa (0 en mano)
        self.assertEqual(len(palitos_r3), 1)  # +1 punto en el anotador

        # Verificar disposición exacta 2 filas (CPU arriba, VOS abajo) x 3 columnas
        filas_unicas = sorted({f for f, _, _ in cartas_r3})
        self.assertEqual(len(filas_unicas), 2)
        f_cpu, f_vos = filas_unicas
        self.assertGreaterEqual(f_vos - f_cpu, R + 1)  # sin solapamiento vertical
        cols_cpu = sorted(c for f, c, _ in cartas_r3 if f == f_cpu)
        cols_vos = sorted(c for f, c, _ in cartas_r3 if f == f_vos)
        self.assertEqual(len(cols_cpu), 3)
        self.assertEqual(cols_cpu, cols_vos)           # 3 columnas alineadas
        for i in range(2):
            self.assertGreaterEqual(cols_cpu[i + 1] - cols_cpu[i], W + 2)
        self.assertTrue(all(c + W < col_panel for c in cols_cpu))

        # Nueva mano: limpia los 6 lugares
        mano2 = ManoTruco(p, "J", cj, cc)
        truco._vista(st, p, mano2)
        self.assertEqual(st.mesa_cpu, [None, None, None])
        self.assertEqual(st.mesa_jug, [None, None, None])


def estado_mesa_llena():
    """Fin de la tercera ronda: las 6 cartas en la mesa 2x3 y puntos en el anotador."""
    st = Estado()
    st.mano_cpu, st.mano_jug = [], []
    st.mesa_cpu = [Carta(12, "Copas"), Carta(7, "Espadas"), Carta(2, "Bastos")]
    st.mesa_jug = [Carta(3, "Espadas"), Carta(4, "Oros"), Carta(1, "Espadas")]
    st.rondas, st.num_ronda, st.ganador_ronda = ["J", "C", "J"], 3, "J"
    st.pts_jug, st.pts_cpu, st.prev_jug, st.prev_cpu = 7, 12, 5, 12
    return st


class TestMesa2x3Respaldo(unittest.TestCase):
    """La misma mesa 2x3 con las cartas en texto: bloques, ascii y sin motor (sin TTY)."""
    MOTORES = (("bloques", lambda: motor("bloques")), ("ascii", lambda: motor("ascii")),
               ("sin motor", lambda: None))

    def esquinas(self, lineas, regex):
        """{fila: [columnas]} donde empieza una carta (según su primera línea)."""
        out = {}
        for f, l in enumerate(lineas):
            cols = [m.start() for m in re.finditer(regex, quitar_ansi(l))]
            if cols:
                out[f] = cols
        return out

    def test_rectangular_sin_imagenes_en_varios_tamanos(self):
        st = estado_mitad_de_mano()
        for nombre, crear in self.MOTORES:
            for cols, filas in ((66, 35), (84, 30), (96, 40), (120, 45), (100, 35)):
                r = truco.armar_tablero(st, "pie", cols, filas, crear())
                self.assertIsNotNone(r, (nombre, cols, filas))
                lineas, imgs, (W, R) = r
                self.assertEqual(imgs, [], nombre)
                self.assertLessEqual(len(lineas), filas)
                for l in lineas:
                    self.assertEqual(ancho_visible(l), min(cols, truco.ANCHO_MAX), (nombre, cols, filas))
                texto = "\n".join(quitar_ansi(l) for l in lineas)
                self.assertNotIn("\033P", "".join(lineas))
                self.assertNotIn("\033_G", "".join(lineas))
                for etiqueta in ("1ª", "CPU 2ª", "VOS 3ª", "▼ GANA VOS", "TUS CARTAS"):
                    self.assertIn(etiqueta, texto, (nombre, cols, filas))

    def test_ascii_seis_cartas_en_dos_filas_y_tres_columnas(self):
        for crear in (lambda: motor("ascii"), lambda: None):
            lineas, _, (W, R) = truco.armar_tablero(estado_mesa_llena(), "", 100, 40, crear())
            col = truco._col_panel(96)
            cajas = {f: [c for c in cs if c < col]
                     for f, cs in self.esquinas(lineas, "[┌╔]").items()}
            cajas = {f: cs for f, cs in cajas.items() if cs}
            self.assertEqual(len(cajas), 2, cajas)                  # fila CPU y fila VOS
            f_cpu, f_vos = sorted(cajas)
            self.assertEqual(len(cajas[f_cpu]), 3)
            self.assertEqual(cajas[f_cpu], cajas[f_vos])             # columnas alineadas
            self.assertGreaterEqual(f_vos - f_cpu, R + 1)            # franja de ganadores
            self.assertTrue(all(c + W < col for c in cajas[f_cpu]))  # no pisa el anotador
            texto = "\n".join(quitar_ansi(l) for l in lineas)
            self.assertIn("▲ GANA CPU", texto)
            self.assertIn("╔", texto)                                # bravas: 7E y 1E

    def test_bloques_seis_cartas_en_dos_filas_y_tres_columnas(self):
        lineas, _, (W, R) = truco.armar_tablero(estado_mesa_llena(), "", 100, 40, motor("bloques"))
        indices = self.esquinas(lineas, r"(12C|7E|2B|3E|4O|1E)")
        self.assertEqual(len(indices), 2, indices)
        f_cpu, f_vos = sorted(indices)
        self.assertEqual(len(indices[f_cpu]), 3)
        self.assertEqual(indices[f_cpu], indices[f_vos])
        self.assertIn("12C", quitar_ansi(lineas[f_cpu]))
        self.assertIn("1E", quitar_ansi(lineas[f_vos]))
        for f in range(f_cpu, f_cpu + R):
            self.assertIn("\033[38;2;", lineas[f])

    def test_anotador_con_lineas_unicode(self):
        for nombre, crear in self.MOTORES:
            lineas, imgs, _ = truco.armar_tablero(estado_mesa_llena(), "", 100, 40, crear())
            self.assertEqual(imgs, [], nombre)
            col = truco._col_panel(96)
            panel = "\n".join(quitar_ansi(l)[col:] for l in lineas)
            self.assertIn("MALAS", panel, nombre)
            self.assertIn("╱", panel, nombre)       # cuadrado de 5 cerrado con la diagonal
            self.assertIn("│", panel, nombre)
        # angosto: la tira bajo el título, también con líneas
        lineas, _, _ = truco.armar_tablero(estado_mesa_llena(), "", 66, 45, motor("bloques"))
        self.assertIn("MALAS", quitar_ansi(lineas[1]))

    def test_cartas_de_texto_rectangulares_en_todos_los_tamanos(self):
        import unicodedata
        for cols, filas in ((6, 4), (8, 6), (9, 7), (13, 10), (17, 11), (18, 13)):
            for palo in truco.PALOS:
                for n in truco.NUMEROS:
                    c = Carta(n, palo)
                    lineas = truco.carta_texto(c, cols, filas)
                    self.assertEqual(len(lineas), filas, (c, cols))
                    for l in lineas:
                        self.assertEqual(ancho_visible(l), cols, (c, cols, quitar_ansi(l)))
                        for ch in quitar_ansi(l):
                            self.assertNotIn(unicodedata.east_asian_width(ch), ("W", "F"))
                    self.assertIn(str(n), quitar_ansi(lineas[1]), (c, cols))
        # grande: el dibujo completo del diseño anterior; las bravas con marco dorado
        grande = "\n".join(quitar_ansi(l) for l in truco.carta_texto(Carta(11, "Bastos"), 17, 11))
        self.assertIn("CABALLO", grande)
        self.assertTrue(truco.carta_texto(Carta(1, "Espadas"), 13, 10)[0].startswith(truco.BG_ORO))

    def test_interfaz_en_bloques_no_manda_imagenes(self):
        for modo in ("bloques", "ascii"):
            t = TerminalFalsa()
            ui = truco.Interfaz(t, estado_mitad_de_mano(), None, motor(modo))
            ui.dibujar("pie")
            f = t.escrito()
            self.assertNotIn("\033P", f, modo)
            self.assertNotIn("\033_G", f, modo)
            self.assertIn("TUS CARTAS", quitar_ansi(f))


class TerminalFalsa(truco.Terminal):
    """Terminal interactiva simulada: guarda lo escrito y el tamaño se puede cambiar."""

    def __init__(self, cols=100, filas=40):
        super().__init__(io.StringIO(""), io.StringIO())
        self.interactiva = True
        self.cols, self.filas = cols, filas

    def tamano(self):
        return self.cols, self.filas

    def celda(self):
        return (8, 17)

    def escrito(self):
        v = self.salida.getvalue()
        self.salida.seek(0)
        self.salida.truncate()
        return v


class TestLimpiezaYTeclaC(unittest.TestCase):
    def interfaz(self, modo="sixel"):
        t = TerminalFalsa()
        m = motor(modo)
        st = estado_mitad_de_mano()
        return t, m, truco.Interfaz(t, st, None, m)

    def test_tecla_c_no_existe_ni_aparece_en_hud(self):
        t, m, ui = self.interfaz("sixel")
        ui.dibujar("[1-2] Jugar  [M] Mazo")
        f = quitar_ansi(t.escrito())
        self.assertNotIn("[C]", f)
        self.assertNotIn("cartas sixel", f)
        # Pulsar 'C' en pedir() se ignora como tecla inválida sin cambiar modo ni romper render
        teclas = iter(["C", "1"])
        t.leer_tecla = lambda: next(teclas)
        elegida = ui.pedir("[1-2] Jugar  [M] Mazo", {"1", "2", "M"})
        self.assertEqual(elegida, "1")
        self.assertEqual(m.modo, "sixel")
        salida = quitar_ansi(t.escrito())
        self.assertNotIn("[C]", salida)
        self.assertIn("Tecla inválida (C)", salida)

    def test_cli_acepta_los_modos_de_respaldo_y_help_limpio(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf), self.assertRaises(SystemExit) as cm:
            truco.main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        ayuda = " ".join(buf.getvalue().lower().split())
        self.assertIn("auto,kitty,sixel,bloques,ascii", ayuda)
        self.assertNotIn("[c]", ayuda)
        for invalido in ("texto", "imagen"):
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                truco.main(["--cartas", invalido])

    def test_kitty_borra_antes_de_colocar_y_no_retransmite(self):
        t, m, ui = self.interfaz("kitty")
        ui.dibujar("pie")
        f1 = t.escrito()
        self.assertTrue(f1.index(ci.KITTY_BORRAR_COLOCACIONES) < f1.index("a=p"))
        self.assertIn("a=t", f1)
        ui.dibujar("pie")
        f2 = t.escrito()
        self.assertNotIn("a=t", f2)                         # ya transmitidas
        self.assertTrue(f2.index(ci.KITTY_BORRAR_COLOCACIONES) < f2.index("a=p"))
        self.assertEqual(f2.count("a=p"), 4)
        # al jugar una carta hay una imagen menos y nada viejo queda colocado
        ui.st.mano_jug.pop()
        ui.dibujar("pie")
        f3 = t.escrito()
        self.assertEqual(f3.count("a=p"), 3)
        self.assertTrue(f3.index(ci.KITTY_BORRAR_COLOCACIONES) < f3.index("a=p"))

    def test_redimensionar_limpia_la_pantalla(self):
        for modo in ("kitty", "sixel"):
            t, m, ui = self.interfaz(modo)
            ui.dibujar("pie")
            self.assertNotIn("\033[2J", t.escrito())
            ui.dibujar("pie")
            self.assertNotIn("\033[2J", t.escrito())
            t.cols, t.filas = 90, 34                         # resize
            ui.dibujar("pie")
            f = t.escrito()
            self.assertIn("\033[2J", f, modo)
            if modo == "kitty":                              # se retransmiten tras limpiar
                self.assertTrue(f.index("\033[2J") < f.index("a=t") < f.index("a=p"))

    def test_sixel_se_reescribe_en_cada_frame(self):
        t, m, ui = self.interfaz("sixel")
        ui.dibujar("pie")
        t.escrito()
        ui.dibujar("pie")
        f = t.escrito()
        self.assertEqual(f.count("\033P0;1;0q"), 4)
        self.assertTrue(f.index("\033[H") < f.index("\033P"))   # texto primero, imágenes encima

    def test_al_salir_borra_imagenes_kitty_y_la_pantalla_alternativa(self):
        t = TerminalFalsa()
        m = motor("kitty")
        t.al_salir = m.al_salir()
        t._activa = True
        t.restaurar()
        f = t.salida.getvalue()
        self.assertIn(ci.KITTY_BORRAR_TODO, f)
        self.assertTrue(f.index(ci.KITTY_BORRAR_TODO) < f.index("\033[?1049l"))
        self.assertIn("\033[2J", f)


def huerfanas_como_ghostty(texto):
    """Ids kitty colocados (a=p) sin datos en la terminal, con las reglas de ghostty:
    \033[2J y a=d,d=A descartan los datos de todas las imágenes ya transmitidas."""
    datos, huerfanas = set(), []
    for m in re.finditer(r"\033\[2J|\033_G([^;\033]*)", texto):
        if m.group(0) == "\033[2J":
            datos.clear()
            continue
        p = dict(kv.split("=", 1) for kv in m.group(1).split(",") if "=" in kv)
        a = p.get("a", "t")
        if a in ("t", "T") and "i" in p:
            datos.add(p["i"])
        elif a == "p" and p["i"] not in datos:
            huerfanas.append(p["i"])
        elif a == "d" and p.get("d") == "A":
            datos.clear()
    return huerfanas


class TestKittyComoGhostty(unittest.TestCase):
    """Ghostty borra los datos de las imágenes al limpiar la pantalla: después de cada
    \033[2J lo que se coloca tiene que volver a transmitirse."""

    def mesa_con_los_anchos(self):
        st = estado_mitad_de_mano()
        st.mano_jug = [Carta(4, "Copas")]
        st.mesa_cpu = [Carta(12, "Copas"), Carta(1, "Bastos"), None]
        st.mesa_jug = [Carta(1, "Espadas"), Carta(2, "Copas"), None]
        st.rondas = ["J", "C"]
        st.num_ronda = 2
        return st

    def test_los_anchos_del_menu_se_ven_en_la_mesa(self):
        t = TerminalFalsa()
        m = motor("kitty")
        truco.Pantalla(t, m).dibujar("MENÚ", truco.cuerpo_menu(0, "Ana"), "pie")
        menu = t.escrito()
        anchos = {m._kitty_ids["1E"], m._kitty_ids["1B"]}       # el menú los manda de adorno
        self.assertTrue(all(f"i={i}" in menu for i in anchos))
        # como correr_menu: otra pantalla (sala abierta), la partida y de vuelta al menú
        truco.Pantalla(t, m).dibujar("SALA ABIERTA", ["Esperando rival…"], "pie")
        ui = truco.Interfaz(t, self.mesa_con_los_anchos(), None, m)
        ui.dibujar("pie")
        ui.dibujar("pie")
        mesa = t.salida.getvalue()
        truco.Pantalla(t, m).dibujar("MENÚ", truco.cuerpo_menu(0, "Ana"), "pie")
        texto = menu + mesa + t.escrito()
        self.assertEqual(huerfanas_como_ghostty(texto), [])
        colocadas = set(re.findall(r"a=p,i=(\d+)", mesa))
        self.assertTrue({str(i) for i in anchos} <= colocadas)   # los dos anchos en la mesa

    def test_si_solo_cambian_las_medidas_tambien_se_retransmite(self):
        t = TerminalFalsa()
        m = motor("kitty")
        ui = truco.Interfaz(t, self.mesa_con_los_anchos(), None, m)
        ui.dibujar("pie")
        original = truco.disposicion_tablero

        def mas_chicas(*a, **k):
            (w, r), lugar = original(*a, **k)
            return (w - 2, r - 2), lugar
        with mock.patch.object(truco, "disposicion_tablero", mas_chicas):
            ui.dibujar("pie")
        f = t.salida.getvalue()
        self.assertEqual(f.count("\033[2J"), 1)
        self.assertEqual(huerfanas_como_ghostty(f), [])

    def test_sixel_bloques_y_ascii_no_dependen_de_lo_ya_mandado(self):
        for modo in ("sixel", "bloques", "ascii"):
            t = TerminalFalsa()
            m = motor(modo)
            truco.Pantalla(t, m).dibujar("MENÚ", truco.cuerpo_menu(0, "Ana"), "pie")
            truco.Pantalla(t, m).dibujar("SALA ABIERTA", ["Esperando rival…"], "pie")
            t.escrito()
            truco.Interfaz(t, self.mesa_con_los_anchos(), None, m).dibujar("pie")
            f = t.escrito()
            self.assertNotIn("\033_G", f, modo)
            if modo == "sixel":                 # cada carta va entera en cada frame
                self.assertEqual(f.count("\033P0;1;0q"), 5)


class TestTiempos(unittest.TestCase):
    def test_frame_en_caliente_rapido(self):
        for modo in ("kitty", "sixel"):
            t = TerminalFalsa()
            ui = truco.Interfaz(t, estado_mitad_de_mano(), None, motor(modo))
            ui.dibujar("pie")
            t0 = time.perf_counter()
            for _ in range(10):
                ui.dibujar("pie")
            self.assertLess((time.perf_counter() - t0) * 100, 50, modo)


if __name__ == "__main__":
    unittest.main()
