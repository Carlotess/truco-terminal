import io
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

DESLICES = tuple(n for e in truco.ESTILOS_DESLIZ for n in truco.variantes_desliz(e))
NOMBRES = DESLICES + (truco.REPARTO,)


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
                self.assertTrue(3000 < pico < 17000, pico)      # audible y por debajo de las voces
                # entra y sale sin clics, y no arranca de golpe
                self.assertLess(max(abs(v) for v in muestras[:48] + muestras[-48:]), pico * 0.03)
                self.assertLess(max(abs(v) for v in muestras[:480]), pico * 0.35)
                if nombre == truco.REPARTO:
                    self.assertTrue(0.8 < dur < 1.3, dur)
                else:
                    minimo, maximo = {"A": (0.35, 0.5), "B": (0.4, 0.6), "C": (0.6, 0.95)}[nombre.split("_")[1]]
                    self.assertTrue(minimo <= dur <= maximo, dur)


class TestEleccion(unittest.TestCase):
    def test_alterna_todas_las_variantes_sin_repetir_seguido(self):
        e = Anota(mudas(), rng=random.Random(1))
        for _ in range(200):
            e.desliz()
        self.assertEqual(set(e.sonidos), set(truco.variantes_desliz("B")))
        self.assertTrue(all(a != b for a, b in zip(e.sonidos, e.sonidos[1:])))

    def test_cada_estilo_usa_sus_sonidos(self):
        for estilo in truco.ESTILOS_DESLIZ:
            e = Anota(mudas(), estilo=estilo, rng=random.Random(2))
            for _ in range(30):
                e.desliz()
            self.assertEqual(set(e.sonidos), set(truco.variantes_desliz(estilo)))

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


class TestReproduccion(unittest.TestCase):
    def test_no_bloquea_suena_en_paralelo_a_la_voz_y_con_cola(self):
        with tempfile.TemporaryDirectory() as d:
            registro = os.path.join(d, "reg.txt")
            espia = [sys.executable, "-c",
                     "import sys, time, wave; w = wave.open(sys.argv[1]); "
                     f"open({registro!r}, 'a').write('%.2f\\n' % (w.getnframes() / w.getframerate())); "
                     "time.sleep(1)"]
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
            lineas = open(registro).read().split()
            self.assertEqual(len(lineas), 2, lineas)    # y no esperó a que terminara
            self.assertGreater(float(lineas[1]), 1.2 + 0.4)
            e.esperar()
            v.esperar()

    def test_sin_reproductor_en_silencio(self):
        e = Efectos(mudas())
        e.desliz()
        if os.name != "nt":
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
        self.assertEqual(sum(s in DESLICES for s in e.sonidos), len(jugadas))
        self.assertEqual(e.sonidos.count(truco.REPARTO), len(manos))


if __name__ == "__main__":
    unittest.main()
