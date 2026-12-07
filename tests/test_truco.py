import io
import os
import random
import sys
import time
import unicodedata
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import truco  # noqa: E402
from truco import (  # noqa: E402
    CARTA_ALTO, CARTA_ANCHO, NUMEROS, PALOS, Carta, Estado, Terminal,
    ancho_visible, armar_tablero, ganador_de_mano, quitar_ansi, render_carta,
)

TODAS = [Carta(n, p) for p in PALOS for n in NUMEROS]


class TestAnchoVisible(unittest.TestCase):
    def test_ignora_ansi(self):
        self.assertEqual(ancho_visible("\033[38;5;19m\033[1mabc\033[0m"), 3)
        self.assertEqual(ancho_visible("┌─┐"), 3)

    def test_doble_ancho(self):
        self.assertEqual(ancho_visible("漢"), 2)


class TestCartas(unittest.TestCase):
    def assertRectangular(self, lineas, nombre):
        self.assertEqual(len(lineas), CARTA_ALTO, nombre)
        for i, l in enumerate(lineas):
            self.assertEqual(ancho_visible(l), CARTA_ANCHO, f"{nombre}, línea {i}: {quitar_ansi(l)!r}")
            for ch in quitar_ansi(l):
                self.assertNotIn(unicodedata.east_asian_width(ch), ("W", "F"),
                                 f"{nombre}: carácter de ancho doble {ch!r}")

    def test_las_40_cartas_tienen_ancho_uniforme(self):
        self.assertEqual(len(TODAS), 40)
        for c in TODAS:
            self.assertRectangular(render_carta(c), c.nombre_corto())

    def test_dorso_y_ranura(self):
        self.assertRectangular(render_carta(None, oculta=True), "dorso")
        self.assertRectangular(render_carta(None, vacia=True), "ranura vacía")

    def test_sin_dibujos_repetidos_por_palo(self):
        for palo in PALOS:
            dibujos = {}
            for n in NUMEROS:
                d = tuple(quitar_ansi(l) for l in render_carta(Carta(n, palo)))
                self.assertNotIn(d, dibujos, f"{n} y {dibujos.get(d)} de {palo} tienen el mismo dibujo")
                dibujos[d] = n
            # y el arte central (sin las esquinas) también difiere
            artes = {tuple(truco.arte_carta(n, palo)) for n in NUMEROS}
            self.assertEqual(len(artes), len(NUMEROS), palo)

    def test_cantidad_de_pips(self):
        for palo in PALOS:
            pip = truco.PIP[palo]
            for n in range(2, 8):
                if n not in NUMEROS:
                    continue
                arte = "\n".join(truco.arte_carta(n, palo))
                self.assertEqual(arte.count(pip), n, f"{n} de {palo}")


class TestCartasRonda2(unittest.TestCase):
    def interior(self, carta):
        """Las CARTA_ALTO-2 filas interiores, sin ANSI ni marco."""
        return [quitar_ansi(l)[1:-1] for l in render_carta(carta)[1:-1]]

    def test_esquinas_no_se_superponen_con_el_dibujo(self):
        for c in TODAS:
            pip = truco.PIP[c.palo]
            filas = self.interior(c)
            sup, arte, inf = filas[0], filas[1:-1], filas[-1]
            num = str(c.numero)
            # las filas de esquina solo tienen el número y el símbolo del palo
            self.assertEqual(sup.split(), [num, pip], c)
            self.assertEqual(inf.split(), [pip, num], c)
            self.assertTrue(sup.startswith(" " + num) and sup.endswith(pip + " "), c)
            # el dibujo no toca el marco (margen de 1 columna)
            for f in arte:
                self.assertEqual((f[0], f[-1]), (" ", " "), f"{c}: {f!r}")
            if c.numero in (10, 11, 12):
                # las figuras no repiten el símbolo de la esquina pegado al dibujo
                self.assertNotIn(pip, "\n".join(arte), c)
            else:
                # cada pip está separado por espacios de cualquier otro trazo
                for f in arte:
                    i = f.find(pip)
                    while i != -1:
                        self.assertEqual(f[i - 1], " ", f"{c}: {f!r}")
                        self.assertEqual(f[i + len(pip)], " ", f"{c}: {f!r}")
                        i = f.find(pip, i + 1)

    def test_figuras_llevan_el_objeto_de_su_palo(self):
        for n in (10, 11, 12):
            dibujos = {tuple(truco.arte_carta(n, p)) for p in PALOS}
            self.assertEqual(len(dibujos), 4, f"la figura {n} se repite entre palos")
            for p in PALOS:
                arte = "\n".join(truco.arte_carta(n, p))
                for linea in truco.OBJETOS[p][1]:
                    self.assertIn(linea.strip(), arte, (n, p))

    def test_cartas_bravas_con_marco_dorado(self):
        bravas = {(1, "Espadas"), (1, "Bastos"), (7, "Espadas"), (7, "Oros")}
        for c in TODAS:
            r = render_carta(c)
            dorada = r[0].startswith(truco.BG_ORO) and quitar_ansi(r[0])[0] == "╔"
            self.assertEqual(dorada, (c.numero, c.palo) in bravas, c)


class TestTablero(unittest.TestCase):
    def estado(self):
        st = Estado()
        st.mano_cpu = [None, None]
        st.mano_jug = [Carta(11, "Espadas"), Carta(7, "Oros"), Carta(1, "Bastos")]
        st.mesa_cpu = Carta(12, "Copas")
        st.rondas = ["J", "P"]
        st.mensaje = "x" * 200
        return st

    def test_frame_completo_rectangular(self):
        frame = armar_tablero(self.estado(), "Acciones", 84, 45)
        self.assertIsNotNone(frame)
        self.assertLessEqual(len(frame), 45)
        for l in frame:
            self.assertEqual(ancho_visible(l), 84, quitar_ansi(l))

    def test_tres_cartas_entran_en_90_columnas(self):
        self.assertLessEqual(3 * CARTA_ANCHO + 2 * 4, 90)

    def test_se_adapta_o_avisa(self):
        st = self.estado()
        chico = armar_tablero(st, "", 70, 32)
        self.assertIsNotNone(chico)
        self.assertLessEqual(len(chico), 32)
        for l in chico:
            self.assertEqual(ancho_visible(l), 70)
        self.assertIsNone(armar_tablero(st, "", 40, 45))
        self.assertIsNone(armar_tablero(st, "", 84, 15))


class TestGanadorDeMano(unittest.TestCase):
    CASOS = [
        # (rondas, mano, esperado)
        (["J"], "J", None),
        (["J", "J"], "C", "J"),
        (["C", "C"], "J", "C"),
        (["J", "C"], "J", None),
        (["J", "C", "J"], "C", "J"),
        (["C", "J", "C"], "J", "C"),
        # parda en 1ª: define la 2ª
        (["P", "J"], "C", "J"),
        (["P", "C"], "J", "C"),
        # parda en 2ª: gana el de la 1ª
        (["J", "P"], "C", "J"),
        (["C", "P"], "J", "C"),
        # parda en 3ª: gana el de la 1ª (no el mano)
        (["J", "C", "P"], "C", "J"),
        (["C", "J", "P"], "J", "C"),
        # parda en 1ª y 2ª: define la 3ª
        (["P", "P"], "J", None),
        (["P", "P", "J"], "C", "J"),
        (["P", "P", "C"], "J", "C"),
        # tres pardas: gana el mano
        (["P", "P", "P"], "J", "J"),
        (["P", "P", "P"], "C", "C"),
    ]

    def test_casos(self):
        for rondas, mano, esperado in self.CASOS:
            with self.subTest(rondas=rondas, mano=mano):
                self.assertEqual(ganador_de_mano(rondas, mano), esperado)


class TestVoces(unittest.TestCase):
    def test_hay_un_audio_por_frase_y_por_voz(self):
        for carpeta in ("vos", "cpu"):
            for clave in truco.FRASES:
                ruta = os.path.join(truco.CARPETA_VOCES, carpeta, clave + ".wav")
                self.assertTrue(os.path.isfile(ruta), ruta)

    def test_todas_las_voces_del_motor_tienen_frase(self):
        claves = set(truco.VOZ_TRUCO.values()) | {"envido", "quiero", "no_quiero", "mazo", "son_buenas"}
        claves |= {f"tengo_{n}" for n in truco.NUMEROS_TEXTO} | {f"num_{n}" for n in truco.NUMEROS_TEXTO}
        self.assertLessEqual(claves, set(truco.FRASES))

    def test_assets_livianos(self):
        total = sum(os.path.getsize(os.path.join(r, f))
                    for r, _, fs in os.walk(truco.CARPETA_VOCES) for f in fs)
        self.assertLess(total, 5 * 1024 * 1024)

    def test_decir_no_bloquea_y_callar_corta(self):
        lento = [sys.executable, "-c", "import time; time.sleep(3)"]
        v = truco.Voces(reproductor=lento, log=None)
        t0 = time.perf_counter()
        for _ in range(3):
            v.decir("C", "truco")
        self.assertLess(time.perf_counter() - t0, 0.05)
        time.sleep(0.3)
        self.assertIsNotNone(v._proc)
        v.alternar()                     # silenciar: vacía la cola y corta lo que suena
        time.sleep(0.3)
        self.assertIsNone(v._proc)
        self.assertFalse(v.activa)

    def test_tanda_con_silencio_de_cola(self):
        import tempfile
        import wave
        rutas = [os.path.join(truco.CARPETA_VOCES, "vos", "envido.wav"),
                 os.path.join(truco.CARPETA_VOCES, "cpu", "quiero.wav")]
        durs = []
        for r in rutas:
            with wave.open(r) as w:
                durs.append(w.getnframes() / w.getframerate())
        with tempfile.TemporaryDirectory() as d:
            salida = os.path.join(d, "t.wav")
            util, total = truco.armar_tanda(rutas, salida, silencio_ini=0.15, pausa=0.15, cola=1.2)
            with wave.open(salida) as w:
                real = w.getnframes() / w.getframerate()
        self.assertAlmostEqual(util, sum(durs) + 0.15, delta=0.01)
        self.assertAlmostEqual(total, util + 1.35, delta=0.01)
        self.assertAlmostEqual(real, total, delta=0.01)

    def test_cantos_seguidos_suenan_en_una_sola_tanda(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            registro = os.path.join(d, "reg.txt")
            espia = [sys.executable, "-c",
                     "import sys, wave\n"
                     "with wave.open(sys.argv[1]) as w:\n"
                     "    dur = w.getnframes() / w.getframerate()\n"
                     f"with open({registro!r}, 'a') as f:\n"
                     "    f.write('%.2f\\n' % dur)\n"]
            v = truco.Voces(reproductor=espia, log=None, cola=1.2)
            for q, k in (("J", "envido"), ("C", "quiero"), ("C", "tengo_28"), ("J", "son_buenas")):
                v.decir(q, k)
            time.sleep(0.2)
            v.esperar(5)
            with open(registro) as f:
                lineas = f.read().split()
        self.assertEqual(len(lineas), 1, lineas)          # una sola tanda, sin pisarse
        self.assertGreater(float(lineas[0]), 1.2 + 4 * 0.3)

    def test_sin_reproductor_o_sin_archivo_en_silencio(self):
        v = truco.Voces(reproductor=None, log=None)
        self.assertFalse(v.disponible)
        v.decir("J", "envido")           # no hace nada ni falla
        v2 = truco.Voces(carpeta="/no/existe", reproductor=["true"], log=None)
        v2.decir("J", "envido")
        self.assertIsNone(v2._hilo)

    def test_la_partida_llama_a_las_voces_con_la_voz_de_cada_uno(self):
        dichas = []

        class Falsa:
            activa = True
            disponible = True

            def decir(self, quien, clave):
                dichas.append((quien, clave))

            def alternar(self):
                self.activa = not self.activa

        rng = random.Random(7)
        teclas = "".join(rng.choice("123SNETMV") + "\n" for _ in range(20000))
        out = io.StringIO()
        truco.jugar_truco(Terminal(io.StringIO(teclas), out), random.Random(4), voces=Falsa())
        self.assertTrue(dichas)
        self.assertTrue({q for q, _ in dichas} <= {"J", "C"})
        self.assertIn("[V] sonido", quitar_ansi(out.getvalue()))


class TestPartidaNoInteractiva(unittest.TestCase):
    def test_partida_completa_rapida_y_sin_sleep(self):
        rng = random.Random(1234)
        teclas = "".join(rng.choice("1231SNEMTX") + "\n" for _ in range(20000))
        terminal = Terminal(io.StringIO(teclas), io.StringIO())
        self.assertFalse(terminal.interactiva)
        original = time.sleep
        time.sleep = lambda s: self.fail(f"time.sleep({s}) llamado")
        try:
            t0 = time.perf_counter()
            st = truco.jugar_truco(terminal, random.Random(99))
            dur = time.perf_counter() - t0
        finally:
            time.sleep = original
        self.assertTrue(st.terminada())
        self.assertLess(dur, 5)


if __name__ == "__main__":
    unittest.main()
