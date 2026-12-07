import io
import itertools
import os
import random
import sys
import tempfile
import time
import unittest
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import truco  # noqa: E402
from truco import Efectos, Terminal, Voces  # noqa: E402

DESLICES = tuple(sorted({n for e in truco.ESTILOS_DESLIZ for v in truco.variantes_desliz(e)
                         for n in v.split("+")}))
REPARTOS = tuple(sorted({truco.nombre_reparto(e) for e in truco.ESTILOS_DESLIZ}))
NOMBRES = DESLICES + REPARTOS


class Anota(Efectos):
    """Efectos sin reproductor: solo anota qué habría sonado."""

    def __init__(self, voces, **kw):
        super().__init__(voces, **kw)
        self.sonidos = []

    def sonar(self, nombre):
        self.sonidos.append(nombre)


def mudas(activa=True):
    return Voces(activa=activa, reproductor=None, log=None)


class TestArchivos(unittest.TestCase):
    def test_duracion_formato_y_sin_saturar(self):
        import array
        for nombre in NOMBRES:
            with self.subTest(nombre), wave.open(os.path.join(truco.CARPETA_EFECTOS, nombre + ".wav")) as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth()), (1, 2))
                dur = w.getnframes() / w.getframerate()
                muestras = array.array("h", w.readframes(w.getnframes()))
                if sys.byteorder == "big":
                    muestras.byteswap()
                pico = max(abs(v) for v in muestras)
                self.assertTrue(1000 < pico < 20000, pico)      # audible y por debajo de las voces
                # entra y sale sin clics
                self.assertLess(max(abs(v) for v in muestras[:48] + muestras[-48:]), pico * 0.05)
                if nombre in REPARTOS:
                    self.assertTrue(0.4 < dur < 1.3, dur)
                else:
                    self.assertTrue(0.1 <= dur <= 0.6, dur)


class TestEleccion(unittest.TestCase):
    def sonidos(self, estilo, n=200):
        e = Anota(mudas(), estilo=estilo, rng=random.Random(1))
        for _ in range(n):
            e.desliz()
        return e

    def test_por_defecto_roce_y_apoyo_al_azar_sin_repetir_seguido(self):
        e = Anota(mudas(), rng=random.Random(1))
        self.assertEqual(e.estilo, "combinado")
        for _ in range(200):
            e.desliz()
        roces, apoyos = zip(*(s.split("+") for s in e.sonidos))
        self.assertEqual(set(roces), set(truco.variantes_desliz("real3")))
        self.assertEqual(set(apoyos), set(truco.variantes_desliz("real2")))
        for lista in (roces, apoyos):
            self.assertTrue(all(a != b for a, b in zip(lista, lista[1:])))
        self.assertEqual(len(set(e.sonidos)), 16)       # todas las combinaciones

    def test_alterna_roce_y_apoyo_entre_cartas(self):
        e = self.sonidos("alterna")
        self.assertEqual([s.split("_")[1] for s in e.sonidos[:6]], ["real3", "real2"] * 3)
        self.assertEqual(set(e.sonidos), set(truco.variantes_desliz("alterna")))

    def test_cada_estilo_simple_usa_sus_sonidos(self):
        for estilo in ("real1", "real2", "real3", "B"):
            e = self.sonidos(estilo)
            self.assertEqual(set(e.sonidos), set(truco.variantes_desliz(estilo)))
            self.assertTrue(all(a != b for a, b in zip(e.sonidos, e.sonidos[1:])))

    def test_reparto_segun_el_estilo(self):
        for estilo in truco.ESTILOS_DESLIZ:
            e = Anota(mudas(), estilo=estilo)
            e.repartir()
            self.assertEqual(e.sonidos, [truco.nombre_reparto(estilo)])

    def test_apagados_no_suenan(self):
        e = Anota(mudas(), activos=False)
        e.desliz()
        e.repartir()
        self.assertEqual(e.sonidos, [])

    def test_tecla_v_rota_todo_efectos_nada(self):
        v = mudas()
        e = Efectos(v)
        vistos = []
        for _ in range(4):
            vistos.append(truco.nombre_sonido(v, e))
            truco.rotar_sonido(v, e)
        self.assertEqual(vistos, ["todo", "efectos", "nada", "todo"])

    def test_sin_voz_arranca_en_efectos(self):
        v = mudas(activa=False)
        e = Efectos(v)
        self.assertEqual(truco.nombre_sonido(v, e), "efectos")

    def test_sin_efectos_v_solo_alterna_la_voz(self):
        v = mudas()
        e = Efectos(v, activos=False)
        vistos = []
        for _ in range(3):
            vistos.append(truco.nombre_sonido(v, e))
            truco.rotar_sonido(v, e)
        self.assertEqual(vistos, ["voz", "nada", "voz"])


class TestGesto(unittest.TestCase):
    def leer(self, ruta):
        import array
        with wave.open(ruta) as w:
            x = array.array("h", w.readframes(w.getnframes()))
            tasa = w.getframerate()
        if sys.byteorder == "big":
            x.byteswap()
        return x, tasa

    def test_roce_y_apoyo_en_un_solo_gesto_sin_clics(self):
        ruta = Efectos(mudas()).ruta
        with tempfile.TemporaryDirectory() as d:
            salida = os.path.join(d, "g.wav")
            for roce in truco.variantes_desliz("real3"):
                for apoyo in truco.variantes_desliz("real2"):
                    with self.subTest(roce=roce, apoyo=apoyo):
                        truco.armar_gesto(ruta(roce), ruta(apoyo), salida)
                        y, tasa = self.leer(salida)
                        a, _ = self.leer(ruta(roce))
                        self.assertTrue(0.1 < len(y) / tasa < 0.35, len(y) / tasa)
                        # el segundo golpe llega SEPARACION_GESTO después del primero
                        p1 = max(range(len(a)), key=lambda i: abs(a[i]))
                        desde = p1 + int(tasa * 0.05)
                        p2 = max(range(desde, len(y)), key=lambda i: abs(y[i]))
                        self.assertAlmostEqual((p2 - p1) / tasa, truco.SEPARACION_GESTO, delta=0.012)
                        pico = max(map(abs, y))
                        self.assertLess(pico, 20000)
                        self.assertLess(max(abs(y[0]), abs(y[-1])), pico * 0.05)
                        saltos = max(abs(u - v) for u, v in zip(y, y[1:]))
                        originales = [self.leer(ruta(n))[0] for n in (roce, apoyo)]
                        self.assertLessEqual(saltos, 1.2 * max(abs(u - v) for x in originales
                                                              for u, v in zip(x, x[1:])))


class TestJugadasRapidas(unittest.TestCase):
    def test_dos_cartas_nunca_se_pisan(self):
        """Terminal "interactiva" que contesta al instante: las pausas separan las cartas."""
        class Basta(Exception):
            pass

        momentos = []

        class Reloj(Anota):
            def desliz(self):
                momentos.append(time.monotonic())
                if len(momentos) >= 6:
                    raise Basta

        class Veloz(Terminal):
            def tamano(self):
                return truco.ANCHO_MAX, 45

        t = Veloz(io.StringIO(), io.StringIO())
        t.interactiva = True
        t.mostrar = lambda *a, **k: None
        # alterna "1" (jugar) y "N" (no quiero) por si la CPU canta algo
        teclas = itertools.cycle(["1", "N"])
        t.leer_tecla = lambda: next(teclas)
        v = mudas()
        with self.assertRaises(Basta):
            truco.jugar_truco(t, random.Random(14), voces=v, efectos=Reloj(v))
        gaps = [b - a for a, b in zip(momentos, momentos[1:])]
        self.assertGreaterEqual(min(gaps), truco.ENTRE_CARTAS - 0.02, gaps)


class TestReproduccion(unittest.TestCase):
    def test_no_bloquea_suena_en_paralelo_a_la_voz_y_con_cola(self):
        with tempfile.TemporaryDirectory() as d:
            registro = os.path.join(d, "reg.txt")
            espia = [sys.executable, "-c",
                     "import sys, time, wave\n"
                     "with wave.open(sys.argv[1]) as w:\n"
                     "    dur = w.getnframes() / w.getframerate()\n"
                     f"with open({registro!r}, 'a') as f:\n"
                     "    f.write('%.2f\\n' % dur)\n"
                     "time.sleep(1)\n"]
            v = Voces(reproductor=espia, log=None, cola=1.2)
            e = Efectos(v)
            v.decir("J", "envido")
            time.sleep(0.3)                     # el canto está sonando
            proc_voz = v._proc
            t0 = time.perf_counter()
            e.desliz()
            self.assertLess(time.perf_counter() - t0, 0.05)
            time.sleep(0.5)
            self.assertIsNone(proc_voz.poll())  # el desliz no cortó la voz
            with open(registro) as f:
                lineas = f.read().split()
            self.assertEqual(len(lineas), 2, lineas)    # y no esperó a que terminara
            self.assertGreater(float(lineas[1]), 1.2 + 0.2)
            e.esperar()
            v.esperar()

    def test_sin_reproductor_en_silencio(self):
        e = Efectos(mudas())
        e.desliz()
        self.assertEqual(e._hilos, [])


class TestEnLaPartida(unittest.TestCase):
    def test_un_desliz_por_carta_jugada_y_un_reparto_por_mano(self):
        jugadas, manos = [], []
        jugar, iniciar = truco.ManoTruco._jugar, truco.ManoTruco.__init__

        def contar_jugada(m, q, i):
            jugadas.append(q)
            jugar(m, q, i)

        def contar_mano(m, *a):
            manos.append(1)
            iniciar(m, *a)

        truco.ManoTruco._jugar, truco.ManoTruco.__init__ = contar_jugada, contar_mano
        try:
            rng = random.Random(7)
            teclas = "".join(rng.choice("123SNETM") + "\n" for _ in range(20000))
            v = mudas()
            e = Anota(v)
            truco.jugar_truco(Terminal(io.StringIO(teclas), io.StringIO()), random.Random(4),
                              voces=v, efectos=e)
        finally:
            truco.ManoTruco._jugar, truco.ManoTruco.__init__ = jugar, iniciar
        self.assertEqual({"J", "C"}, set(jugadas))
        self.assertEqual(sum(s.split("+")[0] in DESLICES for s in e.sonidos), len(jugadas))
        self.assertEqual(e.sonidos.count(e.reparto), len(manos))


if __name__ == "__main__":
    unittest.main()
