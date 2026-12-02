"""Tests de la cadena del envido (envido, real, falta), del truco hasta vale cuatro, de
la CPU y de los controles del jugador."""
import os
import random
import sys
import unittest
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import truco  # noqa: E402
from truco import (  # noqa: E402
    AccionInvalida, ManoTruco, Partida, crear_mazo, decidir_cpu, opciones_jugador,
    puntos_envido, subidas_envido, valor_falta,
)
from test_reglas import C, jugar, mano  # noqa: E402

E, R, F = "envido", "real_envido", "falta_envido"


class TestPuntosEnvido(unittest.TestCase):
    """Tabla del reglamento: (cadena, querido, no querido); la falta vale 9 acá."""
    TABLA = [
        ([E], 2, 1), ([E, E], 4, 2), ([R], 3, 1), ([E, R], 5, 2), ([E, E, R], 7, 4),
        ([F], 9, 1), ([E, F], 9, 2), ([E, E, F], 9, 4), ([R, F], 9, 3), ([E, R, F], 9, 5),
        ([E, E, R, F], 9, 7),
    ]

    def test_tabla(self):
        for cantos, querido, no_querido in self.TABLA:
            with self.subTest(cantos=cantos):
                self.assertEqual(puntos_envido(cantos, True, 9), querido)
                self.assertEqual(puntos_envido(cantos, False, 9), no_querido)

    def test_subidas_validas(self):
        self.assertEqual(subidas_envido([]), [E, R, F])
        self.assertEqual(subidas_envido([E]), [E, R, F])
        self.assertEqual(subidas_envido([E, E]), [R, F])
        self.assertEqual(subidas_envido([R]), [F])
        self.assertEqual(subidas_envido([E, R]), [F])
        self.assertEqual(subidas_envido([E, E, R]), [F])
        self.assertEqual(subidas_envido([F]), [])
        self.assertEqual(subidas_envido([E, E, R, F]), [])

    def test_valor_de_la_falta(self):
        self.assertEqual(valor_falta({"J": 0, "C": 0}, 30), 30)
        self.assertEqual(valor_falta({"J": 22, "C": 12}, 30), 8)     # va ganando J
        self.assertEqual(valor_falta({"J": 5, "C": 27}, 30), 3)      # va ganando C
        self.assertEqual(valor_falta({"J": 10, "C": 10}, 15), 5)


class TestCadenaEnvido(unittest.TestCase):
    # J: 7E 6E -> 33; C: 1B 2O 3C -> 3. J es mano salvo que se diga.
    J33, C3 = "7E 6E 4O", "1B 2O 3C"

    def _cadena(self, cantos, quiere, mano_de="J", puntos=(0, 0), meta=30):
        m, p = mano(self.J33, self.C3, mano=mano_de, puntos=puntos, meta=meta)
        quien = mano_de
        for c in cantos:
            jugar(m, (quien, c))
            quien = truco.OTRO[quien]
        jugar(m, (quien, "quiero" if quiere else "no_quiero"))
        return m, p, truco.OTRO[quien]      # el último que cantó

    def test_todas_las_secuencias_queridas_y_no_queridas(self):
        for cantos, querido, no_querido in TestPuntosEnvido.TABLA:
            for quiere in (True, False):
                with self.subTest(cantos=cantos, quiere=quiere):
                    m, p, ultimo = self._cadena(cantos, quiere)
                    if quiere:     # gana J (33 contra 3); la falta a 0-0 vale 30
                        esperado = 30 if F in cantos else querido
                        self.assertEqual(p.puntos, {"J": esperado, "C": 0})
                    else:
                        esperado = {"J": 0, "C": 0}
                        esperado[ultimo] = no_querido
                        self.assertEqual(p.puntos, esperado)
                    self.assertEqual(m.envido, "cerrado")

    def test_las_voces_de_la_cadena(self):
        m, _, _ = self._cadena([E, E, R, F], False)
        voces = [(e.quien, e.voz) for e in m.eventos if e.voz]
        self.assertEqual(voces, [("J", E), ("C", E), ("J", R), ("C", F), ("J", "no_quiero")])
        for _, voz in voces:
            self.assertIn(voz, truco.FRASES)

    def test_quien_responde_y_sube(self):
        m, _ = mano(self.J33, self.C3, mano="J")
        jugar(m, ("J", E))
        self.assertEqual(m.quien_actua(), "C")
        self.assertEqual(m.acciones("J"), [])                 # el que cantó espera
        self.assertEqual(m.acciones("C"), ["quiero", "no_quiero", E, R, F])
        jugar(m, ("C", R))
        self.assertEqual(m.acciones("J"), ["quiero", "no_quiero", F])
        with self.assertRaises(AccionInvalida):
            m.accion("J", E)                                  # después del real, envido no
        jugar(m, ("J", F))
        self.assertEqual(m.acciones("C"), ["quiero", "no_quiero"])

    def test_no_se_puede_cantar_despues_de_jugar(self):
        m, _ = mano(self.J33, self.C3, mano="J")
        jugar(m, ("J", "carta:4O"))
        self.assertIn(R, m.acciones("C"))                     # el pie todavía no jugó
        jugar(m, ("C", "carta:1B"))
        for c in (E, R, F):
            self.assertNotIn(c, m.acciones("C"))
            self.assertNotIn(c, m.acciones("J"))

    def test_una_sola_cadena_por_mano(self):
        m, _, _ = self._cadena([R], True)
        self.assertEqual(m.cantos_envido("J"), [])

    def test_falta_querida_con_marcador(self):
        # 22 a 12 a favor de la CPU: la falta vale 8
        m, p, _ = self._cadena([F], True, puntos=(12, 22))
        self.assertEqual(p.puntos, {"J": 20, "C": 22})       # J (33) gana la falta
        self.assertIn("La falta vale 8 pt(s).", [e.texto for e in m.eventos])
        self.assertFalse(p.terminada())

    def test_falta_querida_da_el_partido_al_que_va_ganando(self):
        m, p, _ = self._cadena([E, F], True, puntos=(25, 10))
        self.assertEqual(p.puntos["J"], 30)
        self.assertTrue(p.terminada() and m.terminada)
        self.assertEqual(p.ganador(), "J")

    def test_falta_a_15(self):
        _, p, _ = self._cadena([F], True, puntos=(4, 9), meta=15)
        self.assertEqual(p.puntos, {"J": 10, "C": 9})         # la falta valía 15 - 9 = 6

    def test_falta_la_gana_el_mano_en_empate(self):
        m, p = mano("7E 6E 4O", "7B 6B 4C", mano="C", puntos=(3, 1), meta=30)   # 33 vs 33
        jugar(m, ("C", F), ("J", "quiero"))
        self.assertEqual(p.puntos, {"J": 3, "C": 28})        # falta = 30 - 3 = 27


class TestEnvidoEstaPrimero(unittest.TestCase):
    def test_real_envido_antes_del_truco(self):
        m, p = mano("7E 6E 4O", "1B 2O 3C", mano="C")
        jugar(m, ("C", "truco"))
        self.assertEqual(m.acciones("J"), ["quiero", "no_quiero", "subir", E, R, F])
        jugar(m, ("J", R))
        self.assertEqual(m.quien_actua(), "C")                # la CPU contesta el envido
        self.assertEqual(m.acciones("C"), ["quiero", "no_quiero", F])
        jugar(m, ("C", "quiero"))
        self.assertEqual(p.puntos, {"J": 3, "C": 0})
        self.assertEqual(m.truco_pendiente, ("C", 2))         # el truco sigue en pie
        self.assertEqual(m.acciones("J"), ["quiero", "no_quiero", "subir"])
        jugar(m, ("J", "subir"))                              # quiero retruco
        self.assertEqual((m.nivel, m.truco_pendiente), (2, ("J", 3)))

    def test_falta_no_querida_y_despues_no_quiero_el_truco(self):
        m, p = mano("7E 6E 4O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "truco"), ("C", E), ("J", F), ("C", "no_quiero"))
        self.assertEqual(p.puntos, {"J": 2, "C": 0})          # lo acumulado: el envido
        jugar(m, ("C", "no_quiero"))                          # ahora el truco
        self.assertEqual(p.puntos, {"J": 3, "C": 0})
        self.assertTrue(m.terminada)

    def test_no_hay_envido_primero_ante_el_retruco(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "truco"), ("C", "quiero"), ("J", "carta:4O"), ("C", "truco"))
        self.assertEqual(m.acciones("J"), ["quiero", "no_quiero", "subir"])


class TestTrucoCadena(unittest.TestCase):
    def test_retruco_y_vale_cuatro_en_rondas_posteriores(self):
        m, p = mano("1E 7E 4O", "4B 5B 6B", mano="J")
        jugar(m, ("J", "truco"), ("C", "quiero"))
        self.assertNotIn("truco", m.acciones("J"))            # J cantó: no sube
        jugar(m, ("J", "carta:1E"), ("C", "carta:4B"))
        self.assertNotIn("truco", m.acciones("J"))            # ni en la 2ª ronda
        jugar(m, ("J", "carta:4O"))
        self.assertIn("truco", m.acciones("C"))               # C aceptó: tiene la palabra
        jugar(m, ("C", "truco"))
        self.assertEqual(m.eventos[-1].voz, "retruco")
        self.assertEqual(m.eventos[-1].texto, "¡Retruco!")
        jugar(m, ("J", "quiero"), ("C", "carta:5B"))          # C gana la 2ª y sale
        self.assertNotIn("truco", m.acciones("C"))            # C cantó el retruco: no sube
        jugar(m, ("C", "carta:6B"))
        self.assertIn("truco", m.acciones("J"))               # J aceptó el retruco
        jugar(m, ("J", "truco"))
        self.assertEqual((m.eventos[-1].texto, m.eventos[-1].voz), ("¡Vale cuatro!", "vale_cuatro"))
        jugar(m, ("C", "quiero"))
        self.assertEqual(m.nivel, 4)
        self.assertNotIn("truco", m.acciones("J") + m.acciones("C"))
        jugar(m, ("J", "carta:7E"))
        self.assertEqual(m.ganador, "J")
        self.assertEqual(p.puntos, {"J": 4, "C": 0})

    def test_valores_queridos_y_no_queridos(self):
        # (subidas en la respuesta, quien termina, quiere) -> puntos del ganador
        m, p = mano("1E 2E 3E", "4B 5B 6B", mano="J")
        jugar(m, ("J", "truco"), ("C", "subir"), ("J", "no_quiero"))
        self.assertEqual(p.puntos, {"J": 0, "C": 2})          # retruco no querido: 2
        m, p = mano("1E 2E 3E", "4B 5B 6B", mano="J")
        jugar(m, ("J", "truco"), ("C", "subir"), ("J", "subir"), ("C", "no_quiero"))
        self.assertEqual(p.puntos, {"J": 3, "C": 0})          # vale cuatro no querido: 3


class TestOpcionesJugador(unittest.TestCase):
    def test_en_tu_turno(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C", mano="J")
        pie, teclas = opciones_jugador(m)
        self.assertEqual(teclas, {"1": "jugar:0", "2": "jugar:1", "3": "jugar:2", "E": E,
                                  "R": R, "F": F, "T": "truco", "M": "mazo"})
        for texto in ("[E] Envido", "[R] Real envido", "[F] Falta envido", "[T] Truco"):
            self.assertIn(texto, pie)
        self.assertLessEqual(len(pie), 82)

    def test_respondiendo_un_real_envido(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C", mano="C")
        jugar(m, ("C", R))
        pie, teclas = opciones_jugador(m)
        self.assertEqual(teclas, {"S": "quiero", "N": "no_quiero", "F": F})
        self.assertNotIn("[E]", pie)

    def test_envido_primero_ante_el_truco(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C", mano="C")
        jugar(m, ("C", "truco"))
        pie, teclas = opciones_jugador(m)
        self.assertEqual(set(teclas), {"S", "N", "T", "E", "R", "F"})
        self.assertIn("[T] Quiero retruco", pie)
        self.assertLessEqual(len(pie), 82)

    def test_retruco_en_tu_turno(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C", mano="C")
        jugar(m, ("C", "truco"), ("J", "quiero"), ("C", "carta:3C"))
        pie, teclas = opciones_jugador(m)
        self.assertEqual(teclas["T"], "truco")
        self.assertIn("[T] Retruco", pie)
        self.assertNotIn("E", teclas)                         # con truco querido, sin envido


class TestCPU(unittest.TestCase):
    def _jugar_manos(self, n, seed=7):
        rng = random.Random(seed)
        acciones = Counter()
        for _ in range(n):
            p = Partida()
            p.puntos = {"J": rng.randrange(30), "C": rng.randrange(30)}
            mazo = crear_mazo(rng)
            m = ManoTruco(p, rng.choice("JC"), mazo[:3], mazo[3:6])
            pasos = 0
            while not m.terminada:
                q = m.quien_actua()
                if q == "C":
                    a = decidir_cpu(m, rng)
                    acciones[a] += 1
                else:
                    a = rng.choice(m.acciones("J"))
                self.assertIn(a, m.acciones(q))
                m.accion(q, a)
                pasos += 1
                self.assertLess(pasos, 40)
        return acciones

    def test_usa_todos_los_cantos(self):
        acc = self._jugar_manos(3000)
        for a in ("envido", "real_envido", "falta_envido", "truco", "subir", "quiero", "no_quiero"):
            self.assertGreater(acc[a], 0, a)

    def _cpu(self, j, c, mano_de, *previas, puntos=(0, 0), n=200):
        cuenta = Counter()
        for s in range(n):
            m, _ = mano(j, c, mano=mano_de, puntos=puntos, meta=30)
            jugar(m, *previas)
            cuenta[decidir_cpu(m, random.Random(s))] += 1
        return cuenta

    def test_con_33_de_tanto_canta_o_sube(self):
        cuenta = self._cpu("1B 2O 3C", "7E 6E 4O", "C")
        cantos = cuenta[E] + cuenta[R] + cuenta[F]
        self.assertGreater(cantos, 150)
        self.assertGreater(len([k for k in (E, R, F) if cuenta[k]]), 1)   # no siempre lo mismo

    def test_sin_tanto_casi_nunca_canta_y_no_quiere_la_falta(self):
        cuenta = self._cpu("1B 2O 3C", "4E 11B 12O", "C")
        self.assertLess(cuenta[E] + cuenta[R] + cuenta[F], 40)
        cuenta = self._cpu("7E 6E 4O", "4B 11E 12O", "J", ("J", F), puntos=(5, 5))
        self.assertGreater(cuenta["no_quiero"], 180)

    def test_falta_con_el_partido_en_juego(self):
        # la CPU con 33 y 26 puntos: si gana la falta gana el partido
        cuenta = self._cpu("1B 2O 3C", "7E 6E 4O", "C", puntos=(10, 26))
        self.assertGreater(cuenta[F], 50)

    def test_truco_con_buenas_cartas_y_no_quiere_con_malas(self):
        cuenta = self._cpu("4B 5O 6C", "1E 1B 7E", "C", ("C", "carta:7E"), ("J", "carta:4B"))
        self.assertGreater(cuenta["truco"], 100)
        cuenta = self._cpu("1E 1B 7E", "4B 5O 6C", "J", ("J", "carta:7E"), ("C", "carta:4B"),
                           ("J", "truco"))
        self.assertGreater(cuenta["no_quiero"], 150)


class TestVocesNuevas(unittest.TestCase):
    def test_hay_audio_de_los_cantos_nuevos(self):
        for clave in ("retruco", "vale_cuatro", "real_envido", "falta_envido",
                      "quiero_retruco", "quiero_vale_cuatro"):
            for carpeta in ("vos", "cpu"):
                ruta = os.path.join(truco.CARPETA_VOCES, carpeta, clave + ".wav")
                self.assertTrue(os.path.isfile(ruta), ruta)


if __name__ == "__main__":
    unittest.main()
