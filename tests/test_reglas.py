"""Tests del motor de reglas (ManoTruco) contra el reglamento del truco argentino 1 vs 1."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from truco import (  # noqa: E402
    AccionInvalida, Carta, ManoTruco, Partida, calcular_envido, decidir_cpu, ganador_de_mano,
)


def C(texto):
    """'1E' -> ancho de espadas; palos E, B, O, C."""
    palos = {"E": "Espadas", "B": "Bastos", "O": "Oros", "C": "Copas"}
    return Carta(int(texto[:-1]), palos[texto[-1]])


def mano(j, c, mano="J", puntos=(0, 0), meta=15):
    p = Partida(meta)
    p.puntos = {"J": puntos[0], "C": puntos[1]}
    return ManoTruco(p, mano, [C(x) for x in j.split()], [C(x) for x in c.split()]), p


def jugar(m, *secuencia):
    """secuencia de (quien, accion); 'jugar:X' con X = carta en texto ('7O')."""
    for quien, accion in secuencia:
        if accion.startswith("carta:"):
            objetivo = C(accion.split(":")[1])
            i = next(i for i, c in enumerate(m.cartas[quien])
                     if (c.numero, c.palo) == (objetivo.numero, objetivo.palo))
            accion = f"jugar:{i}"
        m.accion(quien, accion)


class TestEnvidoCalculo(unittest.TestCase):
    def test_calculo(self):
        casos = [
            ("7E 6E 1B", 33), ("12E 11E 1B", 20), ("7E 12E 4O", 27), ("1E 2B 3O", 3),
            ("12E 11B 10O", 0), ("4C 5C 6C", 31), ("10C 7O 1E", 7),
        ]
        for cartas, esperado in casos:
            with self.subTest(cartas=cartas):
                self.assertEqual(calcular_envido([C(x) for x in cartas.split()]), esperado)


class TestTurnos(unittest.TestCase):
    def test_empieza_el_mano_y_sigue_el_ganador(self):
        m, _ = mano("4E 5E 6E", "7B 1O 3C", mano="C")
        self.assertEqual(m.quien_actua(), "C")
        jugar(m, ("C", "carta:7B"), ("J", "carta:6E"))   # 6E (3) < 7B (4): gana CPU
        self.assertEqual(m.rondas, ["C"])
        self.assertEqual(m.quien_actua(), "C")
        jugar(m, ("C", "carta:1O"))
        self.assertEqual(m.quien_actua(), "J")

    def test_tras_parda_empieza_el_mano(self):
        m, _ = mano("3E 4E 5E", "3B 4B 5B", mano="C")
        jugar(m, ("C", "carta:4B"), ("J", "carta:4E"))
        self.assertEqual(m.rondas, ["P"])
        self.assertEqual(m.quien_actua(), "C")
        m2, _ = mano("3E 4E 5E", "3B 4B 5B", mano="J")
        jugar(m2, ("J", "carta:4E"), ("C", "carta:4B"))
        self.assertEqual(m2.quien_actua(), "J")

    def test_no_se_juega_fuera_de_turno(self):
        m, _ = mano("3E 4E 5E", "3B 4B 5B", mano="J")
        self.assertEqual(m.acciones("C"), [])
        with self.assertRaises(AccionInvalida):
            m.accion("C", "jugar:0")

    def test_la_mano_termina_apenas_esta_decidida(self):
        m, p = mano("1E 1B 4O", "4E 5E 6E")
        jugar(m, ("J", "carta:1E"), ("C", "carta:4E"), ("J", "carta:1B"), ("C", "carta:5E"))
        self.assertTrue(m.terminada)
        self.assertEqual(m.ganador, "J")
        self.assertEqual(p.puntos, {"J": 1, "C": 0})
        self.assertEqual(len(m.cartas["J"]), 1)   # no se jugó la 3ª

    def test_ganar_primera_y_parda_en_segunda(self):
        m, p = mano("1E 3O 4O", "4E 3B 6E", mano="C")
        jugar(m, ("C", "carta:4E"), ("J", "carta:1E"), ("J", "carta:3O"), ("C", "carta:3B"))
        self.assertEqual((m.terminada, m.ganador), (True, "J"))

    def test_parda_en_tercera_gana_el_de_la_primera(self):
        # J gana 1ª, C gana 2ª, parda 3ª -> J (aunque el mano sea C)
        m, p = mano("1E 4O 5O", "4E 1B 5C", mano="C")
        jugar(m, ("C", "carta:4E"), ("J", "carta:1E"),
              ("J", "carta:4O"), ("C", "carta:1B"),
              ("C", "carta:5C"), ("J", "carta:5O"))
        self.assertEqual(m.rondas, ["J", "C", "P"])
        self.assertEqual(m.ganador, "J")
        self.assertEqual(p.puntos["J"], 1)

    def test_tres_pardas_gana_el_mano(self):
        m, _ = mano("4E 5E 6E", "4B 5B 6B", mano="C")
        jugar(m, ("C", "carta:4B"), ("J", "carta:4E"), ("C", "carta:5B"), ("J", "carta:5E"),
              ("C", "carta:6B"), ("J", "carta:6E"))
        self.assertEqual(m.ganador, "C")

    def test_ganador_de_mano_pura(self):
        self.assertEqual(ganador_de_mano(["J", "C", "P"], "C"), "J")
        self.assertEqual(ganador_de_mano(["C", "J", "P"], "J"), "C")
        self.assertEqual(ganador_de_mano(["P", "P", "P"], "C"), "C")


class TestEnvido(unittest.TestCase):
    def test_querido_gana_el_mayor(self):
        m, p = mano("7E 6E 4O", "1B 2O 3C", mano="C")   # J 33, C 3
        jugar(m, ("C", "envido"), ("J", "quiero"))
        self.assertEqual(p.puntos, {"J": 2, "C": 0})
        voces = [(e.quien, e.voz) for e in m.eventos if e.voz]
        self.assertEqual(voces, [("C", "envido"), ("J", "quiero"), ("C", "tengo_3"), ("J", "num_33")])

    def test_empate_gana_el_mano(self):
        m, p = mano("7E 6E 4O", "7B 6B 4C", mano="C")   # 33 vs 33
        jugar(m, ("C", "carta:4C"), ("J", "envido"), ("C", "quiero"))
        self.assertEqual(p.puntos, {"J": 0, "C": 2})
        self.assertIn(("J", "son_buenas"), [(e.quien, e.voz) for e in m.eventos])

    def test_no_querido_da_un_punto(self):
        m, p = mano("7E 6E 4O", "1B 2O 3C")
        jugar(m, ("J", "envido"), ("C", "no_quiero"))
        self.assertEqual(p.puntos, {"J": 1, "C": 0})

    def test_solo_en_primera_y_antes_de_jugar(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "carta:4O"))
        self.assertIn("envido", m.acciones("C"))        # el pie todavía no jugó
        jugar(m, ("C", "carta:3C"))                      # 3C gana la 1ª
        self.assertNotIn("envido", m.acciones("C"))     # 2ª ronda
        m2, _ = mano("7E 6E 4O", "1B 2O 3C", mano="J")
        jugar(m2, ("J", "carta:4O"), ("C", "truco"))
        # J ya jugó su carta: no puede usar "el envido está primero"
        self.assertNotIn("envido", m2.acciones("J"))

    def test_una_sola_vez(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C")
        jugar(m, ("J", "envido"), ("C", "quiero"))
        self.assertNotIn("envido", m.acciones("J"))

    def test_el_envido_esta_primero(self):
        m, p = mano("7E 6E 4O", "1B 2O 3C", mano="C")
        jugar(m, ("C", "truco"))
        self.assertIn("envido", m.acciones("J"))
        jugar(m, ("J", "envido"))
        self.assertEqual(m.quien_actua(), "C")          # la CPU responde el envido
        jugar(m, ("C", "quiero"))
        self.assertEqual(p.puntos, {"J": 2, "C": 0})
        self.assertEqual(m.quien_actua(), "J")          # y ahora J contesta el truco
        self.assertEqual(set(m.acciones("J")), {"quiero", "no_quiero", "subir"})
        jugar(m, ("J", "quiero"))
        self.assertEqual(m.nivel, 2)

    def test_con_truco_querido_ya_no_hay_envido(self):
        m, _ = mano("7E 6E 4O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "truco"), ("C", "quiero"))
        self.assertNotIn("envido", m.acciones("J"))

    def test_partido_termina_por_envido_en_mitad_de_mano(self):
        m, p = mano("7E 6E 4O", "1B 2O 3C", puntos=(13, 10))
        jugar(m, ("J", "envido"), ("C", "quiero"))
        self.assertTrue(m.terminada)
        self.assertTrue(p.terminada())
        self.assertEqual(p.ganador(), "J")
        self.assertEqual(m.acciones("J"), [])


class TestTruco(unittest.TestCase):
    def test_solo_sube_quien_acepto(self):
        m, _ = mano("1E 2E 3E", "4B 5B 6B", mano="J")
        jugar(m, ("J", "truco"), ("C", "quiero"))
        self.assertNotIn("truco", m.acciones("J"))      # J cantó: no puede subir
        jugar(m, ("J", "carta:3E"))
        self.assertIn("truco", m.acciones("C"))         # C aceptó: puede cantar retruco
        jugar(m, ("C", "truco"))
        self.assertEqual(m.truco_pendiente, ("C", 3))

    def test_quiero_retruco_directo_y_vale_cuatro(self):
        m, p = mano("1E 2E 3E", "4B 5B 6B", mano="J")
        jugar(m, ("J", "truco"), ("C", "subir"))
        self.assertEqual((m.nivel, m.truco_pendiente, m.quiero_de), (2, ("C", 3), "C"))
        jugar(m, ("J", "subir"))
        self.assertEqual((m.nivel, m.truco_pendiente, m.quiero_de), (3, ("J", 4), "J"))
        self.assertEqual(m.acciones("C"), ["quiero", "no_quiero"])   # no hay más que vale cuatro
        jugar(m, ("C", "quiero"))
        self.assertEqual(m.nivel, 4)
        self.assertNotIn("truco", m.acciones("J"))
        voces = [e.voz for e in m.eventos if e.voz]
        self.assertEqual(voces, ["truco", "quiero_retruco", "quiero_vale_cuatro", "quiero"])

    def test_no_querido_vale_el_nivel_anterior(self):
        for subidas, esperado in ((0, 1), (1, 2), (2, 3)):
            with self.subTest(subidas=subidas):
                m, p = mano("1E 2E 3E", "4B 5B 6B", mano="J")
                jugar(m, ("J", "truco"))
                quien = "C"
                for _ in range(subidas):
                    jugar(m, (quien, "subir"))
                    quien = "J" if quien == "C" else "C"
                jugar(m, (quien, "no_quiero"))
                cantor = "J" if quien == "C" else "C"
                self.assertEqual(p.puntos[cantor], esperado)
                self.assertTrue(m.terminada)

    def test_no_se_canta_dos_veces_lo_mismo(self):
        m, _ = mano("1E 2E 3E", "4B 5B 6B", mano="J")
        jugar(m, ("J", "truco"))
        self.assertEqual(m.acciones("J"), [])           # espera la respuesta
        jugar(m, ("C", "quiero"))
        self.assertNotIn("truco", m.acciones("J"))

    def test_ganar_con_truco_querido(self):
        m, p = mano("1E 1B 4O", "4E 5E 6E", mano="J")
        jugar(m, ("J", "truco"), ("C", "quiero"), ("J", "carta:1E"), ("C", "carta:4E"),
              ("J", "carta:1B"), ("C", "carta:5E"))
        self.assertEqual(p.puntos, {"J": 2, "C": 0})


class TestMazo(unittest.TestCase):
    def test_mazo_en_primera_con_envido_disponible(self):
        m, p = mano("4E 5E 6O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "mazo"))
        self.assertEqual(p.puntos, {"J": 0, "C": 2})

    def test_mazo_con_envido_ya_cantado(self):
        m, p = mano("4E 5E 6O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "envido"), ("C", "no_quiero"), ("J", "mazo"))
        self.assertEqual(p.puntos, {"J": 1, "C": 1})

    def test_mazo_en_segunda_con_truco_querido(self):
        m, p = mano("4E 5E 6O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "carta:4E"), ("C", "carta:3C"), ("C", "truco"), ("J", "quiero"), ("C", "carta:1B"))
        jugar(m, ("J", "mazo"))
        self.assertEqual(p.puntos, {"J": 0, "C": 2})

    def test_mazo_con_truco_querido_en_primera(self):
        m, p = mano("4E 5E 6O", "1B 2O 3C", mano="J")
        jugar(m, ("J", "truco"), ("C", "quiero"), ("J", "mazo"))
        self.assertEqual(p.puntos, {"J": 0, "C": 2})     # sin extra: el envido se cerró


class TestIA(unittest.TestCase):
    def test_la_cpu_nunca_hace_jugadas_ilegales(self):
        """Miles de manos al azar: la CPU solo elige acciones legales y todo termina."""
        rng = random.Random(42)
        from truco import crear_mazo
        for _ in range(3000):
            p = Partida()
            p.puntos = {"J": rng.randrange(15), "C": rng.randrange(15)}
            mazo = crear_mazo(rng)
            m = ManoTruco(p, rng.choice("JC"), mazo[:3], mazo[3:6])
            pasos = 0
            while not m.terminada:
                q = m.quien_actua()
                a = decidir_cpu(m, rng) if q == "C" else rng.choice(m.acciones("J"))
                self.assertIn(a, m.acciones(q))
                if q == "C" and a == "envido":
                    self.assertEqual(m.ronda, 1)
                    self.assertNotIn("C", m.bazas[0])
                if q == "C" and a == "truco":
                    self.assertIn(m.quiero_de, (None, "C"))
                m.accion(q, a)
                pasos += 1
                self.assertLess(pasos, 40)


if __name__ == "__main__":
    unittest.main()
