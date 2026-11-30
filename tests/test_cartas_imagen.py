"""Tests de las cartas con imagen (cartas_imagen.py) y su integración con el tablero."""
import io
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cartas_imagen as ci  # noqa: E402
import truco  # noqa: E402
from truco import Carta, Estado, ancho_visible, quitar_ansi  # noqa: E402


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


def motor(modo, **kw):
    kw.setdefault("celda", (8, 17))
    return ci.Motor(modo, baraja=BARAJA, cache_disco=False, sincronico=True, **kw)


def estado_mitad_de_mano():
    st = Estado()
    st.mano_cpu = [None, None]
    st.mano_jug = [Carta(1, "Espadas"), Carta(7, "Oros")]
    st.mesa_cpu = Carta(12, "Copas")
    st.mesa_jug = Carta(3, "Bastos")
    st.ganador_ronda = "J"
    st.rondas = ["J"]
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

    def test_bloques_ocupan_la_caja_y_muestran_la_esquina(self):
        for cols, filas in ((18, 12), (11, 7), (8, 5)):
            lineas = ci.bloques(BARAJA, "12C", cols, filas, ("12", "\033[38;5;124m", "C"))
            self.assertEqual(len(lineas), filas)
            for l in lineas:
                self.assertEqual(ancho_visible(l), cols, repr(l))
            self.assertTrue(quitar_ansi(lineas[0]).startswith("12C"))
            self.assertTrue(quitar_ansi(lineas[-1]).endswith("C12"))

    def test_cuartos_de_bloque(self):
        blanco, negro = (250, 250, 250), (5, 5, 5)
        self.assertEqual(ci._celda((negro, blanco, negro, blanco))[0], "▐")
        self.assertEqual(ci._celda((blanco, blanco, negro, negro))[0], "▀")
        ch, cf, cb = ci._celda((blanco, negro, negro, negro))
        self.assertEqual((ch, cf, cb), ("▘", blanco, negro))


class TestSeleccionDeModo(unittest.TestCase):
    def test_prioridad(self):
        env = {"TERM": "xterm-256color"}
        self.assertEqual(ci.elegir_modo(True, True, env)[0], "kitty")
        self.assertEqual(ci.elegir_modo(False, True, env)[0], "sixel")
        self.assertEqual(ci.elegir_modo(False, False, env)[0], "bloques")
        self.assertEqual(ci.elegir_modo(False, False, {"TERM": "linux"})[0], "ascii")

    def test_tmux_y_ssh_caen_a_bloques(self):
        for env in ({"TMUX": "/tmp/tmux-1000/default,1,0", "TERM": "tmux-256color"},
                    {"TERM": "screen-256color"},
                    {"SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22", "TERM": "foot"}):
            self.assertEqual(ci.elegir_modo(True, True, env)[0], "bloques", env)

    def test_detectar_con_respuestas_simuladas(self):
        casos = [(b"\033_Gi=31;OK\033\\\033[?62;22c", "kitty"),     # ghostty
                 (b"\033[?62;4;22;28;52c", "sixel"),                # foot
                 (b"\033[?62;22c", "bloques")]                      # sin imágenes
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

    def test_detectar_no_pregunta_en_tmux(self):
        salida = io.StringIO()
        modo, motivo = ci.detectar(0, salida, {"TMUX": "x"})
        self.assertEqual((modo, salida.getvalue()), ("bloques", ""))

    def test_rotar_solo_por_modos_disponibles(self):
        m = motor("sixel")
        self.assertEqual(m.disponibles, ["sixel", "bloques", "ascii"])
        self.assertEqual([m.rotar() for _ in range(3)], ["bloques", "ascii", "sixel"])


class TestTableroConImagenes(unittest.TestCase):
    def test_rectangular_y_proporcionado(self):
        for modo in ("bloques", "sixel", "kitty"):
            lineas, imagenes, (W, R, Wc, Rc) = truco.armar_tablero_img(
                estado_mitad_de_mano(), "pie", 84, 45, motor(modo))
            self.assertLessEqual(len(lineas), 45)
            for l in lineas:
                self.assertEqual(ancho_visible(l), 84, modo)
            # alto/ancho en píxeles cerca de la proporción del naipe (1.58)
            self.assertAlmostEqual(R * 17 / (W * 8), ci.ASPECTO_CARTA, delta=0.15)
            self.assertEqual(len(imagenes), 0 if modo == "bloques" else 6, modo)

    def test_achica_las_cartas_o_cae_al_ascii(self):
        m = motor("bloques")
        tamanos = [truco.armar_tablero_img(estado_mitad_de_mano(), "", 84, alto, m)[2][0]
                   for alto in (45, 38, 32)]
        self.assertEqual(tamanos, sorted(tamanos, reverse=True))
        self.assertIsNone(truco.armar_tablero_img(estado_mitad_de_mano(), "", 84, 20, m))

    def test_destaca_la_carta_ganadora(self):
        st = estado_mitad_de_mano()
        lineas, _, _ = truco.armar_tablero_img(st, "", 84, 45, motor("bloques"))
        texto = "\n".join(quitar_ansi(l) for l in lineas)
        self.assertIn("▲ GANA VOS", texto)
        st.ganador_ronda = "P"
        lineas, _, _ = truco.armar_tablero_img(st, "", 84, 45, motor("bloques"))
        self.assertIn("= PARDA =", "\n".join(quitar_ansi(l) for l in lineas))

    def test_sixel_pendiente_se_ve_en_bloques(self):
        m = ci.Motor("sixel", baraja=BARAJA, cache_disco=False, celda=(8, 17))   # asíncrono
        lineas, imagenes, _ = truco.armar_tablero_img(estado_mitad_de_mano(), "", 84, 45, m)
        self.assertEqual(imagenes, [])          # nada listo todavía: todo en bloques
        texto = "".join(lineas)
        self.assertIn("▀", texto)
        fin = time.monotonic() + 10
        while m.trabajo.ocupado() and time.monotonic() < fin:
            time.sleep(0.05)
        time.sleep(0.2)
        _, imagenes, _ = truco.armar_tablero_img(estado_mitad_de_mano(), "", 84, 45, m)
        self.assertEqual(len(imagenes), 6)


class TerminalFalsa(truco.Terminal):
    """Terminal interactiva simulada: guarda lo escrito y el tamaño se puede cambiar."""

    def __init__(self, cols=100, filas=48):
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


class TestLimpieza(unittest.TestCase):
    def interfaz(self, modo):
        t = TerminalFalsa()
        m = motor(modo)
        st = estado_mitad_de_mano()
        return t, m, truco.Interfaz(t, st, None, m)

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
        self.assertEqual(f2.count("a=p"), 6)
        # al jugar una carta hay una imagen menos y nada viejo queda colocado
        ui.st.mano_jug.pop()
        ui.dibujar("pie")
        f3 = t.escrito()
        self.assertEqual(f3.count("a=p"), 5)
        self.assertTrue(f3.index(ci.KITTY_BORRAR_COLOCACIONES) < f3.index("a=p"))

    def test_redimensionar_limpia_la_pantalla(self):
        for modo in ("kitty", "sixel", "bloques"):
            t, m, ui = self.interfaz(modo)
            ui.dibujar("pie")
            self.assertNotIn("\033[2J", t.escrito())
            ui.dibujar("pie")
            self.assertNotIn("\033[2J", t.escrito())
            t.cols, t.filas = 90, 40                         # SIGWINCH
            ui.dibujar("pie")
            f = t.escrito()
            self.assertIn("\033[2J", f, modo)
            if modo == "kitty":                              # se retransmiten tras limpiar
                self.assertTrue(f.index("\033[2J") < f.index("a=t") < f.index("a=p"))

    def test_cambiar_de_modo_limpia_y_quita_imagenes(self):
        t, m, ui = self.interfaz("kitty")
        ui.dibujar("pie")
        t.escrito()
        m.rotar()                                           # kitty -> bloques
        ui.dibujar("pie")
        f = t.escrito()
        self.assertIn("\033[2J", f)
        self.assertIn(ci.KITTY_BORRAR_COLOCACIONES, f)
        self.assertNotIn("a=p", f)

    def test_sixel_se_reescribe_en_cada_frame(self):
        t, m, ui = self.interfaz("sixel")
        ui.dibujar("pie")
        t.escrito()
        ui.dibujar("pie")
        f = t.escrito()
        self.assertEqual(f.count("\033P0;1;0q"), 6)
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


class TestTiempos(unittest.TestCase):
    def test_frame_en_caliente_rapido(self):
        for modo in ("bloques", "kitty", "sixel"):
            t = TerminalFalsa()
            ui = truco.Interfaz(t, estado_mitad_de_mano(), None, motor(modo))
            ui.dibujar("pie")
            t0 = time.perf_counter()
            for _ in range(10):
                ui.dibujar("pie")
            self.assertLess((time.perf_counter() - t0) * 100, 50, modo)


if __name__ == "__main__":
    unittest.main()
