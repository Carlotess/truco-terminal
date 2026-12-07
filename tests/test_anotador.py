"""Tests del anotador de fósforos, la meta de la partida (30 o 15) y el fin de partida."""
import io
import os
import random
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import anotador  # noqa: E402
import cartas_imagen as ci  # noqa: E402
import truco  # noqa: E402
from truco import Terminal, ancho_visible, quitar_ansi  # noqa: E402
from test_cartas_imagen import TerminalFalsa, estado_mitad_de_mano, motor  # noqa: E402
from test_reglas import jugar, mano  # noqa: E402

PALO = re.compile("(%s|%s)(─+|│|╱)" % (re.escape(anotador.PALITO), re.escape(anotador.NUEVO)))


def palitos_de(lineas):
    """[(es_nuevo, trazo)] de los fósforos dibujados."""
    return [(c == anotador.NUEVO, t[0]) for l in lineas for c, t in PALO.findall(l)]


def columnas(lineas):
    """Las líneas del panel partidas en la mitad de VOS y la de CPU (conservando colores)."""
    corte = anotador.RAYA + "│"
    filas = [l.split(corte) for l in lineas[1:] if corte in l]
    return [f[0] for f in filas], [f[1] for f in filas]


class TestCuadrado(unittest.TestCase):
    def test_orden_de_los_palitos(self):
        dibujos = [[quitar_ansi(l) for l in anotador.cuadrado(anotador.estados(p, 0))] for p in range(6)]
        self.assertEqual(dibujos, [
            ["     ", "  ·  ", "     "],
            ["     ", "│    ", "     "],             # izquierda
            [" ─── ", "│    ", "     "],             # arriba
            [" ─── ", "│   │", "     "],             # derecha
            [" ─── ", "│   │", " ─── "],             # abajo
            [" ─── ", "│ ╱ │", " ─── "],             # la diagonal cierra
        ])

    def test_compacto_de_tres_columnas(self):
        lineas = [quitar_ansi(l) for l in anotador.cuadrado((1,) * 5, 3)]
        self.assertEqual(lineas, [" ─ ", "│╱│", " ─ "])


class TestPanel(unittest.TestCase):
    def test_de_0_a_30_cada_punto_es_un_palito(self):
        for meta in (30, 18, 15):
            for p in range(meta + 1):
                otro = meta - p
                for alto in (anotador.alto_minimo(meta), 40):
                    lineas, imagenes = anotador.panel((p, otro), (p, otro), meta, alto)
                    self.assertEqual(imagenes, [])
                    self.assertLessEqual(len(lineas), alto)
                    for l in lineas:
                        self.assertEqual(ancho_visible(l), anotador.ANCHO, quitar_ansi(l))
                    for pts, col in zip((p, otro), columnas(lineas)):
                        palos = palitos_de(col)
                        self.assertEqual(len(palos), pts, (meta, p))
                        if meta == 18:
                            espera_diag = (1 if pts >= 5 else 0) + (1 if pts >= 14 else 0)
                        else:
                            espera_diag = pts // 5
                        self.assertEqual([t for _, t in palos].count("╱"), espera_diag, (meta, p))
                        self.assertFalse(any(nuevo for nuevo, _ in palos))
                    self.assertIn(f"VOS {p}", quitar_ansi(lineas[0]))
                    self.assertIn(f"CPU {otro}", quitar_ansi(lineas[0]))

    def test_malas_y_buenas_a_18_son_9_y_9(self):
        self.assertEqual(anotador.cuadrados_por_jugador(18), 4)
        self.assertEqual(anotador.alto_minimo(18), 15)
        # Con 9 puntos: 9 malas (1 cuadrado completo + 4 palitos sin diagonal) y 0 buenas
        lineas_9 = anotador.panel((9, 10), (9, 8), 18, 30)[0]
        planas = [quitar_ansi(l) for l in lineas_9]
        malas = next(i for i, l in enumerate(planas) if "MALAS" in l)
        buenas = next(i for i, l in enumerate(planas) if "BUENAS" in l)
        self.assertLess(malas, buenas)
        vos_m, cpu_m = columnas(lineas_9[:buenas])
        vos_b, cpu_b = columnas([lineas_9[0]] + lineas_9[buenas:])
        self.assertEqual(len(palitos_de(vos_m)), 9)
        self.assertEqual(len(palitos_de(vos_b)), 0)
        self.assertEqual([t for _, t in palitos_de(vos_m)].count("╱"), 1)
        # CPU pasó de 8 a 10: 9 en malas (1 nuevo) y 1 en buenas (1 nuevo)
        self.assertEqual(len(palitos_de(cpu_m)), 9)
        self.assertEqual(len(palitos_de(cpu_b)), 1)
        self.assertEqual(sum(n for n, _ in palitos_de(cpu_m)), 1)
        self.assertEqual(sum(n for n, _ in palitos_de(cpu_b)), 1)
        # No dibuja más allá de 18
        lineas_20 = anotador.panel((20, 18), (20, 18), 18, 30)[0]
        self.assertEqual(len(palitos_de(lineas_20)), 36)
        self.assertIn("VOS 20", quitar_ansi(lineas_20[0]))

    def test_malas_y_buenas(self):
        lineas = [quitar_ansi(l) for l in anotador.panel((17, 30), (17, 30), 30, 30)[0]]
        malas = next(i for i, l in enumerate(lineas) if "MALAS" in l)
        buenas = next(i for i, l in enumerate(lineas) if "BUENAS" in l)
        self.assertEqual("".join(lineas[:buenas]).count("╱"), 3 + 3)      # 15 malas cada uno
        self.assertEqual("".join(lineas[buenas:]).count("╱"), 0 + 3)      # 2 buenas / 15 buenas
        self.assertLess(malas, buenas)
        corto = "\n".join(quitar_ansi(l) for l in anotador.panel((15, 15), (15, 15), 15, 30)[0])
        self.assertNotIn("MALAS", corto)
        self.assertNotIn("BUENAS", corto)
        self.assertEqual(corto.count("╱"), 6)

    def test_no_dibuja_mas_alla_de_la_meta(self):
        lineas = anotador.panel((33, 31), (33, 31), 30, 30)[0]
        self.assertEqual(len(palitos_de(lineas)), 60)
        self.assertIn("VOS 33", quitar_ansi(lineas[0]))

    def test_resalta_solo_lo_recien_sumado(self):
        lineas = anotador.panel((9, 4), (6, 4), 30, 30)[0]
        vos, cpu = columnas(lineas)
        # 6 ya estaban (cuadrado entero y 1 del segundo), 3 son nuevos
        self.assertEqual(sorted(n for n, _ in palitos_de(vos)), [False] * 6 + [True] * 3)
        self.assertEqual([n for n, _ in palitos_de(cpu)], [False] * 4)

    def test_no_entra_en_poco_alto(self):
        self.assertIsNone(anotador.panel((0, 0), (0, 0), 30, anotador.alto_minimo(30) - 1))

    def test_con_imagenes_deja_el_lugar_en_blanco(self):
        lineas, imagenes = anotador.panel((7, 0), (7, 0), 30, 25, imagen=lambda e: "IMG")
        self.assertEqual([seq for _, _, seq in imagenes], ["IMG", "IMG"])    # solo cuadrados con puntos
        self.assertEqual(palitos_de(lineas), [])
        for fila, col, _ in imagenes:
            for f in range(fila, fila + anotador.ALTO_CUADRADO):
                self.assertEqual(quitar_ansi(lineas[f])[col:col + anotador.SLOT], " " * anotador.SLOT)


class TestTira(unittest.TestCase):
    def test_de_0_a_30_y_ancho_constante(self):
        for meta in (30, 18, 15):
            for ancho in (truco.ANCHO_MIN, truco.ANCHO_MAX):
                for p in range(meta + 1):
                    lineas = anotador.tira((p, meta - p), (p, meta - p), meta, ancho)
                    self.assertEqual(len(lineas), 4)
                    for l in lineas:
                        self.assertEqual(ancho_visible(l), ancho, quitar_ansi(l))
                    palos = palitos_de(lineas)
                    self.assertEqual(len(palos), meta, (meta, p))
                    if meta == 18:
                        diag = lambda v: (1 if v >= 5 else 0) + (1 if v >= 14 else 0)  # noqa: E731
                        self.assertEqual([t for _, t in palos].count("╱"), diag(p) + diag(meta - p))
                        self.assertIn("MALAS", quitar_ansi(lineas[0]))
                        self.assertIn("BUENAS", quitar_ansi(lineas[0]))
                    else:
                        self.assertEqual([t for _, t in palos].count("╱"), p // 5 + (meta - p) // 5)


class TestImagenPalitos(unittest.TestCase):
    def test_cada_palito_suma_pixeles(self):
        anteriores = 0
        for p in range(6):
            pix = ci.palitos(anotador.estados(p, 0), 49, 48)
            pintados = sum(1 for v in pix if v)
            self.assertEqual(len(pix), 49 * 48)
            if p:
                self.assertGreater(pintados, anteriores)
                self.assertIn(3, pix)                         # cabeza roja
            else:
                self.assertEqual(pintados, 0)
            anteriores = pintados
        self.assertIn(4, ci.palitos((1, 2, 0, 0, 0), 49, 48))  # el nuevo, en otro color

    def test_sixel_transparente_y_kitty_sin_retransmitir(self):
        seq = motor("sixel", celda=(7, 17)).palitos((1, 1, 0, 0, 0), 7, 3)
        self.assertTrue(seq.startswith('\033P0;1;0q"1;1;49;48'))
        self.assertNotIn("#0;2;", seq)                         # el fondo no se pinta
        m = motor("kitty", celda=(7, 17))
        uno, dos = m.palitos((1,) * 5, 7, 3), m.palitos((1,) * 5, 7, 3)
        self.assertIn("a=t,f=32", uno)
        self.assertNotIn("a=t", dos)
        m.kitty_olvidar()
        self.assertIn("a=t,f=32", m.palitos((1,) * 5, 7, 3))
        for modo in ("bloques", "ascii"):                    # respaldo: líneas Unicode
            self.assertIsNone(motor(modo).palitos((1,) * 5, 7, 3))


def con_puntos(j=7, c=18, meta=30):
    st = estado_mitad_de_mano()
    st.pts_jug, st.pts_cpu, st.meta = j, c, meta
    return st


class TestTableroConAnotador(unittest.TestCase):
    def assertTablero(self, lineas, ancho, alto):
        self.assertLessEqual(len(lineas), alto)
        for l in lineas:
            self.assertEqual(ancho_visible(l), ancho, quitar_ansi(l))
        texto = "\n".join(quitar_ansi(l) for l in lineas)
        self.assertIn("MALAS", texto)
        self.assertIn("BUENAS", texto)
        self.assertIn("VOS: 7/30", texto)

    def test_panel_al_costado_sin_achicar_las_cartas(self):
        for celda in ((7, 16), (7, 17), (8, 17), (10, 20)):
            for alto in (30, 35, 41, 45):
                m = motor("sixel", celda=celda)
                medidas, lugar = truco.disposicion_tablero(m, 96, alto, 30)
                self.assertEqual(lugar, "panel", (celda, alto))
                sin = truco.medidas_tablero(m, 96, alto)
                self.assertGreaterEqual(medidas[0], sin[0] - 1, (celda, alto))
                lineas = truco.armar_tablero(con_puntos(), "", 96, alto, m)[0]
                self.assertTablero(lineas, 96, alto)

    def test_las_imagenes_no_se_pisan(self):
        for modo in ("sixel", "kitty"):
            st = con_puntos(30, 30)
            lineas, imagenes, (W, R) = truco.armar_tablero(
                st, "", 96, 40, motor(modo, celda=(7, 17)))
            self.assertEqual(len(imagenes), 4 + 12)             # 4 cartas + 12 cuadrados
            col = truco._col_panel(96)
            cartas = [(f, c) for f, c, _ in imagenes if c < col]
            self.assertEqual(len(cartas), 4)
            self.assertTrue(all(c + W < col for _, c in cartas))

    def test_angosto_usa_la_tira_bajo_el_titulo(self):
        m = motor("sixel", celda=(7, 17))
        self.assertEqual(truco.disposicion_tablero(m, 66, 45, 30)[1], "tira")
        lineas, imagenes, _ = truco.armar_tablero(con_puntos(), "", 66, 45, m)
        self.assertLessEqual(len(lineas), 45)
        self.assertIn("MALAS", quitar_ansi(lineas[1]))
        self.assertTrue(all(f >= 5 for f, _, _ in imagenes))     # las cartas bajan con la tira
        self.assertTrue(all(ancho_visible(l) == 66 for l in lineas))

    def test_tablero_sin_motor_headless(self):
        lineas, imgs, _ = truco.armar_tablero(con_puntos(), "", 96, 40)
        self.assertTablero(lineas, 96, 40)
        self.assertEqual(imgs, [])
        # muy bajo: el tablero sigue entrando, solo con los números en la cabecera
        bajo = truco.armar_tablero(con_puntos(), "", 96, truco.ALTO_MINIMO[1])
        self.assertIsNotNone(bajo)
        self.assertIn("VOS: 7/30", quitar_ansi(bajo[0][0]))

    def test_resaltado_hasta_la_proxima_tecla(self):
        t = TerminalFalsa()
        st = con_puntos(0, 0)
        ui = truco.Interfaz(t, st, None, None)
        ui.dibujar()
        t.escrito()
        st.pts_jug = 2
        ui.dibujar()
        self.assertIn(anotador.NUEVO, t.escrito())
        ui.dibujar()                                   # redibujo (resize, imagen lista)
        self.assertIn(anotador.NUEVO, t.escrito())
        t.leer_tecla = lambda: "1"
        ui.pedir("pie", {"1"})
        t.escrito()
        ui.dibujar()
        f = t.escrito()
        self.assertNotIn(anotador.NUEVO, f)
        self.assertIn(anotador.PALITO, f)


class TestMeta(unittest.TestCase):
    def test_por_defecto_a_30(self):
        self.assertEqual(truco.Partida().meta, 30)
        self.assertEqual(truco.Estado().meta, 30)

    def test_fin_de_partida(self):
        for meta in (15, 18, 30):
            m, p = mano("7E 6E 4O", "1B 2O 3C", puntos=(meta - 3, 0), meta=meta)
            jugar(m, ("J", "envido"), ("C", "quiero"))            # +2: falta 1
            self.assertEqual((p.puntos["J"], p.terminada(), m.terminada), (meta - 1, False, False))
            m, p = mano("7E 6E 4O", "1B 2O 3C", puntos=(meta - 2, 0), meta=meta)
            jugar(m, ("J", "envido"), ("C", "quiero"))
            self.assertEqual((p.ganador(), m.terminada), ("J", True))

    def test_partidas_completas_a_15_y_a_30(self):
        for meta in (15, 18, 30):
            rng = random.Random(5)
            teclas = "".join(rng.choice("1231SNEMT") + "\n" for _ in range(40000))
            salida = io.StringIO()
            p = truco.jugar_truco(Terminal(io.StringIO(teclas), salida), random.Random(3), meta=meta)
            self.assertTrue(p.terminada())
            self.assertGreaterEqual(max(p.puntos.values()), meta)
            texto = quitar_ansi(salida.getvalue())
            self.assertIn(f"/{meta} │ CPU", texto)
            self.assertIn("¡Fin del partido!", " ".join(texto.split()))
            self.assertIn(f"Partido a {meta} puntos", texto)

    def test_opciones_de_linea_de_comandos(self):
        for argv, meta, puntos in (([], 30, (0, 0)), (["--a", "15"], 15, (0, 0)),
                                   (["--a", "18"], 18, (0, 0)),
                                   (["--a", "18", "--puntos", "17,12"], 18, (17, 12)),
                                   (["--puntos", "28,23"], 30, (28, 23))):
            with mock.patch.object(truco, "jugar_truco", return_value=None) as j, \
                    mock.patch.object(truco, "abrir_salida_tty", return_value=None), \
                    mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stdin", io.StringIO()):
                truco.main(argv + ["--sin-voz"])
            self.assertEqual((j.call_args.kwargs["meta"], j.call_args.kwargs["puntos"]), (meta, puntos))
        for argv in (["--a", "20"], ["--a", "15", "--puntos", "15,0"],
                     ["--a", "18", "--puntos", "18,0"], ["--puntos", "x"]):
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                truco.main(argv)


if __name__ == "__main__":
    unittest.main()
