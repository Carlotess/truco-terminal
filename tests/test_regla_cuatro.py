"""Tests exhaustivos de la regla del 4 en la última jugada (motor, IA, UI local y protocolo)."""
import io
import json
import os
import random
import sys
import unittest

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.dirname(__file__))

import truco  # noqa: E402
import truco_red as red  # noqa: E402
from truco_motor import (  # noqa: E402
    AccionInvalida, Carta, Evento, Jugador, JugadorCPU, ManoTruco, ManoVista, Mesa, Partida,
    decidir_cpu, regla_del_cuatro_activa, seria_falta_truco_al_cuatro, texto_evento,
)
from test_reglas import C, jugar, mano  # noqa: E402


def llegar_a_ronda_3_con_cuatro(carta_cuatro_a, ultima_b, quien_tira_4="J", puntos=(0, 0), meta=30):
    """Prepara una mano en 3ª ronda sin Truco donde `quien_tira_4` acaba de jugar su 4
    y al rival le queda `ultima_b` en mano.

    Ronda 1 la gana `otro` (12B > 5C) y ronda 2 la gana `quien_tira_4` (3E > 6C),
    así la 3ª ronda empieza `quien_tira_4` y define la mano."""
    cartas_a = f"5C 3E {carta_cuatro_a}"
    cartas_b = f"12B 6C {ultima_b}"
    if quien_tira_4 == "J":
        m, p = mano(cartas_a, cartas_b, mano="J", puntos=puntos, meta=meta)
        jugar(m,
              ("J", "carta:5C"), ("C", "carta:12B"),     # R1: gana C
              ("C", "carta:6C"), ("J", "carta:3E"),      # R2: gana J -> sale J en R3
              ("J", f"carta:{carta_cuatro_a}"))
    else:
        m, p = mano(cartas_b, cartas_a, mano="C", puntos=puntos, meta=meta)
        jugar(m,
              ("C", "carta:5C"), ("J", "carta:12B"),     # R1: gana J
              ("J", "carta:6C"), ("C", "carta:3E"),      # R2: gana C -> sale C en R3
              ("C", f"carta:{carta_cuatro_a}"))
    return m, p


class TestReglaDelCuatroMotor(unittest.TestCase):
    def test_falta_con_todos_los_palos_de_cuatro_y_continuacion(self):
        """A tira un 4 de cualquier palo en 3ª sin Truco; B (sin 4 ni 1E) canta Truco ->
        Truco anulado, +2 pts para A, [T] deshabilitado, mano sigue hasta última carta (+1 pt)."""
        for palo_letra in ("E", "B", "O", "C"):
            for quien_tira_4 in ("J", "C"):
                rival = "C" if quien_tira_4 == "J" else "J"
                with self.subTest(cuatro=f"4{palo_letra}", quien_tira_4=quien_tira_4):
                    m, p = llegar_a_ronda_3_con_cuatro(
                        f"4{palo_letra}", "7E", quien_tira_4=quien_tira_4, puntos=(0, 0), meta=30)
                    self.assertEqual(m.ronda, 3)
                    self.assertEqual(m.nivel, 1)
                    self.assertEqual(m.quien_actua(), rival)
                    self.assertTrue(regla_del_cuatro_activa(m, rival))
                    self.assertTrue(seria_falta_truco_al_cuatro(m, rival))
                    # [T] Truco sigue habilitado antes de cometer la falta
                    self.assertIn("truco", m.acciones(rival))
                    if rival == "J":
                        pie, teclas = truco.opciones_jugador(m)
                        self.assertIn("[T] Truco", pie)
                        self.assertEqual(teclas["T"], "truco")

                    # B comete la falta
                    m.accion(rival, "truco")
                    self.assertFalse(m.terminada)
                    self.assertEqual(m.nivel, 1)
                    self.assertIsNone(m.truco_pendiente)
                    self.assertIsNone(m.quiero_de)
                    self.assertTrue(m.truco_anulado_cuatro)
                    self.assertEqual(p.puntos[quien_tira_4], 2)
                    self.assertEqual(p.puntos[rival], 0)
                    self.assertEqual(m.quien_actua(), rival)

                    # Evento de falta claro y sin evento de canto aceptado
                    ev = m.eventos[-1]
                    self.assertEqual(ev.tipo, "truco_al_cuatro")
                    self.assertEqual(ev.datos, {"ganador": quien_tira_4, "puntos": 2})
                    self.assertIsNone(ev.voz)
                    self.assertIn("¡Falta!", ev.texto)
                    self.assertIn("Truco anulado: +2 pts", ev.texto)

                    # Evitar doble falta: [T] queda deshabilitado el resto del turno
                    self.assertEqual(m.acciones(rival), ["jugar:0", "mazo"])
                    with self.assertRaises(AccionInvalida):
                        m.accion(rival, "truco")
                    if rival == "J":
                        pie2, teclas2 = truco.opciones_jugador(m)
                        self.assertNotIn("[T]", pie2)
                        self.assertNotIn("T", teclas2)

                    # La mano sigue normalmente hasta la última carta (7E > 4x -> B gana la mano: +1 pt)
                    m.accion(rival, "jugar:0")
                    self.assertTrue(m.terminada)
                    self.assertEqual(m.ganador, rival)
                    self.assertEqual(p.puntos[quien_tira_4], 2)
                    self.assertEqual(p.puntos[rival], 1)

    def test_falta_y_luego_irse_al_mazo(self):
        """Si tras la falta el infractor se va al mazo, A suma el +1 normal de la mano (total +3)."""
        m, p = llegar_a_ronda_3_con_cuatro("4O", "7O", quien_tira_4="C", puntos=(5, 4), meta=30)
        m.accion("J", "truco")
        self.assertEqual(p.puntos, {"J": 5, "C": 6})
        self.assertFalse(m.terminada)
        m.accion("J", "mazo")
        self.assertTrue(m.terminada)
        self.assertEqual(m.ganador, "C")
        self.assertEqual(p.puntos, {"J": 5, "C": 7})

    def test_falta_termina_partida_inmediatamente_en_metas_15_18_30(self):
        """Si los +2 pts alcanzan o superan la meta (15, 18 o 30), la partida termina de inmediato."""
        casos = [
            (15, 13, 15, "J"),
            (15, 14, 16, "C"),
            (18, 16, 18, "J"),
            (18, 17, 19, "C"),
            (30, 28, 30, "J"),
            (30, 29, 31, "C"),
        ]
        for meta, pts_a, esperado_a, quien_tira_4 in casos:
            rival = "C" if quien_tira_4 == "J" else "J"
            pts = (pts_a, 10) if quien_tira_4 == "J" else (10, pts_a)
            with self.subTest(meta=meta, pts_a=pts_a, quien_tira_4=quien_tira_4):
                m, p = llegar_a_ronda_3_con_cuatro(
                    "4E", "1B", quien_tira_4=quien_tira_4, puntos=pts, meta=meta)
                m.accion(rival, "truco")
                self.assertTrue(m.terminada)
                self.assertTrue(p.terminada())
                self.assertEqual(p.ganador(), quien_tira_4)
                self.assertEqual(p.puntos[quien_tira_4], esperado_a)
                self.assertEqual(m.acciones(rival), [])
                self.assertEqual(m.acciones(quien_tira_4), [])
                self.assertIsNone(m.quien_actua())
                self.assertEqual(m.eventos[-1].tipo, "truco_al_cuatro")

    def test_excepcion_otro_cuatro_permite_cantar_truco(self):
        """Si B tiene otro 4 de cualquier palo, puede cantar Truco normalmente sin penalización."""
        pares = [("4E", "4B"), ("4B", "4O"), ("4O", "4C"), ("4C", "4E")]
        for cuatro_a, cuatro_b in pares:
            with self.subTest(cuatro_a=cuatro_a, cuatro_b=cuatro_b):
                m, p = llegar_a_ronda_3_con_cuatro(cuatro_a, cuatro_b, quien_tira_4="J", meta=30)
                self.assertTrue(regla_del_cuatro_activa(m, "C"))
                self.assertFalse(seria_falta_truco_al_cuatro(m, "C"))
                m.accion("C", "truco")
                self.assertEqual(m.truco_pendiente, ("C", 2))
                self.assertEqual(p.puntos, {"J": 0, "C": 0})
                self.assertFalse(m.truco_anulado_cuatro)
                self.assertEqual(m.eventos[-1].tipo, "canto")
                self.assertEqual(m.eventos[-1].datos["canto"], "truco")
                # J quiere y B juega su 4 -> parda en 3ª, gana el de la 1ª (C) por 2 pts
                jugar(m, ("J", "quiero"), ("C", "jugar:0"))
                self.assertTrue(m.terminada)
                self.assertEqual(m.ganador, "C")
                self.assertEqual(p.puntos, {"J": 0, "C": 2})

    def test_excepcion_uno_de_espadas_permite_cantar_truco(self):
        """Si B tiene el 1 de Espadas, puede cantar Truco normalmente sin penalización."""
        for cuatro_a in ("4E", "4B", "4O", "4C"):
            with self.subTest(cuatro_a=cuatro_a):
                m, p = llegar_a_ronda_3_con_cuatro(cuatro_a, "1E", quien_tira_4="C", meta=30)
                self.assertTrue(regla_del_cuatro_activa(m, "J"))
                self.assertFalse(seria_falta_truco_al_cuatro(m, "J"))
                m.accion("J", "truco")
                self.assertEqual(m.truco_pendiente, ("J", 2))
                self.assertEqual(p.puntos, {"J": 0, "C": 0})
                self.assertFalse(m.truco_anulado_cuatro)
                jugar(m, ("C", "quiero"), ("J", "jugar:0"))
                self.assertTrue(m.terminada)
                self.assertEqual(m.ganador, "J")
                self.assertEqual(p.puntos, {"J": 2, "C": 0})

    def test_no_aplica_si_ya_se_canto_truco_en_ronda_1_o_2(self):
        """Con Truco querido en ronda 1 o 2, subir a Retruco contra un 4 en 3ª NO es falta."""
        # Caso 1: Truco cantado en ronda 1 por J, querido por C -> en 3ª J tira 4 y C canta Retruco
        m1, p1 = mano("5C 3E 4O", "12B 6C 7E", mano="J", meta=30)
        jugar(m1,
              ("J", "truco"), ("C", "quiero"),
              ("J", "carta:5C"), ("C", "carta:12B"),
              ("C", "carta:6C"), ("J", "carta:3E"),
              ("J", "carta:4O"))
        self.assertFalse(regla_del_cuatro_activa(m1, "C"))
        self.assertFalse(seria_falta_truco_al_cuatro(m1, "C"))
        m1.accion("C", "truco")  # Retruco
        self.assertEqual(m1.truco_pendiente, ("C", 3))
        self.assertEqual(p1.puntos, {"J": 0, "C": 0})

        # Caso 2: Truco cantado en ronda 2 por J, querido por C -> en 3ª J tira 4 y C canta Retruco
        m2, p2 = mano("5C 3E 4B", "12B 6C 1B", mano="J", meta=30)
        jugar(m2,
              ("J", "carta:5C"), ("C", "carta:12B"),
              ("C", "carta:6C"), ("J", "truco"), ("C", "quiero"), ("J", "carta:3E"),
              ("J", "carta:4B"))
        self.assertFalse(regla_del_cuatro_activa(m2, "C"))
        m2.accion("C", "truco")  # Retruco
        self.assertEqual(m2.truco_pendiente, ("C", 3))
        self.assertEqual(p2.puntos, {"J": 0, "C": 0})

    def test_no_aplica_si_el_cuatro_se_tiro_en_ronda_1_o_2(self):
        """Un 4 jugado en ronda 1 o ronda 2 no activa la regla."""
        # Ronda 1
        m1, p1 = mano("4E 3E 5C", "7E 12B 6C", mano="J", meta=30)
        jugar(m1, ("J", "carta:4E"))
        self.assertFalse(regla_del_cuatro_activa(m1, "C"))
        m1.accion("C", "truco")
        self.assertEqual(m1.truco_pendiente, ("C", 2))
        self.assertEqual(p1.puntos, {"J": 0, "C": 0})

        # Ronda 2
        m2, p2 = mano("12B 4B 3E", "5C 7O 6C", mano="J", meta=30)
        jugar(m2, ("J", "carta:12B"), ("C", "carta:5C"), ("J", "carta:4B"))
        self.assertEqual(m2.ronda, 2)
        self.assertFalse(regla_del_cuatro_activa(m2, "C"))
        m2.accion("C", "truco")
        self.assertEqual(m2.truco_pendiente, ("C", 2))
        self.assertEqual(p2.puntos, {"J": 0, "C": 0})

    def test_si_aplica_tras_dos_pardas_en_ronda_1_y_2(self):
        """Tras P, P en rondas 1 y 2, si el mano tira un 4 en 3ª, también aplica la regla."""
        m, p = mano("5E 6E 4C", "5B 6B 7O", mano="J", meta=30)
        jugar(m,
              ("J", "carta:5E"), ("C", "carta:5B"),
              ("J", "carta:6E"), ("C", "carta:6B"),
              ("J", "carta:4C"))
        self.assertEqual(m.rondas, ["P", "P"])
        self.assertTrue(seria_falta_truco_al_cuatro(m, "C"))
        m.accion("C", "truco")
        self.assertEqual(p.puntos, {"J": 2, "C": 0})
        self.assertEqual(m.acciones("C"), ["jugar:0", "mazo"])

    def test_serializacion_y_protocolo_red(self):
        """ManoTruco.to_dict/from_dict conserva truco_anulado_cuatro y red valida truco_al_cuatro."""
        m, p = llegar_a_ronda_3_con_cuatro("4B", "3O", quien_tira_4="C", meta=30)
        m.accion("J", "truco")
        copia = ManoTruco.from_dict(json.loads(json.dumps(m.to_dict())), Partida.from_dict(p.to_dict()))
        self.assertTrue(copia.truco_anulado_cuatro)
        self.assertEqual(copia.acciones("J"), ["jugar:0", "mazo"])
        with self.assertRaises(AccionInvalida):
            copia.accion("J", "truco")

        # Evento relativo + validación de protocolo
        ev = m.eventos[-1]
        self.assertEqual(ev.tipo, "truco_al_cuatro")
        self.assertIn("+2 pts para CPU.", texto_evento(ev, "J", "CPU"))
        self.assertIn("+2 pts para Ana.", texto_evento(ev, "J", "Ana"))
        self.assertIn("+2 pts para Vos.", texto_evento(ev.relativo("C"), "J", "Beto"))
        red.validar_evento(ev.to_dict())
        red.validar_evento(ev.relativo("C").to_dict())
        with self.assertRaises(red.ErrorProtocolo):
            red.validar_evento({"tipo": "truco_al_cuatro", "quien": None,
                                "datos": {"ganador": "J", "puntos": 99}})


class TestReglaDelCuatroCPU(unittest.TestCase):
    def test_cpu_no_canta_truco_ante_cuatro_sin_excepcion(self):
        """Contra un 4 en 3ª sin Truco, la CPU nunca canta Truco con 1B, 7E, 7O, 3O, 12C ni 5B."""
        for carta_cpu in ("1B", "7E", "7O", "3O", "12C", "5B"):
            m, _ = llegar_a_ronda_3_con_cuatro("4E", carta_cpu, quien_tira_4="J", meta=30)
            mv = ManoVista(m.vista_para("C"))
            with self.subTest(carta_cpu=carta_cpu):
                for semilla in range(200):
                    a_motor = decidir_cpu(m, random.Random(semilla), "C")
                    a_vista = decidir_cpu(mv, random.Random(semilla), "J")
                    self.assertEqual(a_motor, a_vista)
                    self.assertNotEqual(a_motor, "truco")
                    self.assertEqual(a_motor, "jugar:0")

    def test_cpu_si_puede_cantar_truco_con_uno_de_espadas_o_cuatro(self):
        """Con 1 de Espadas o con otro 4, la CPU sí puede cantar Truco normalmente."""
        for carta_cpu in ("1E", "4C"):
            m, _ = llegar_a_ronda_3_con_cuatro("4E", carta_cpu, quien_tira_4="J", meta=30)
            mv = ManoVista(m.vista_para("C"))
            elecciones = {decidir_cpu(mv, random.Random(s), "J") for s in range(300)}
            with self.subTest(carta_cpu=carta_cpu):
                self.assertIn("truco", elecciones)
                self.assertEqual(
                    decidir_cpu(m, random.Random(0), "C"),
                    decidir_cpu(mv, random.Random(0), "J"),
                )


class _TerminalGrabadora:
    interactiva = False

    def __init__(self, teclas):
        self.teclas = list(teclas)
        self.frames = []
        self.entrada = io.StringIO()
        self.salida = io.StringIO()

    def tamano(self):
        return (96, 40)

    def celda(self):
        return None

    def mostrar(self, lineas, antes="", despues=""):
        self.frames.append([truco.quitar_ansi(l) for l in lineas])

    def leer_tecla(self, espera=None, flechas=False, crudo=False):
        if not self.teclas:
            raise truco.FinEntrada()
        return self.teclas.pop(0)


class _CPUFija(Jugador):
    """CPU determinista que juega sus cartas en orden sin cantar."""

    def elegir(self, vista):
        return "jugar:0"


class TestReglaDelCuatroUILocal(unittest.TestCase):
    def _correr_mano_ui(self, puntos, meta, teclas):
        term = _TerminalGrabadora(teclas)
        st = truco.Estado()
        st.meta = meta
        ui = truco.Interfaz(term, st)
        ui.vistos = tuple(puntos)
        local = truco.JugadorLocal(ui, term)
        mesa = Mesa({"J": local, "C": _CPUFija()}, meta=meta, puntos=puntos, mano="C")
        # Armamos la mano directamente: C (mano) tira 5C, 3E, 4O; J tira 12B, 6C, 7E.
        mesa.m = ManoTruco(
            mesa.partida, "C",
            [C("12B"), C("6C"), C("7E")],
            [C("5C"), C("3E"), C("4O")],
        )
        mesa.m._ev("nueva_mano", mano="C")
        for q, j in mesa.jugadores.items():
            j.empezar_mano(mesa.eventos_para(q), mesa.vista_para(q))
        while not mesa.m.terminada:
            q = mesa.m.quien_actua()
            mesa.aplicar(q, mesa.jugadores[q].elegir(mesa.vista_para(q)))
        mesa.cerrar_mano()
        return mesa, term, st

    def test_ui_local_falta_actualiza_marcador_quita_T_y_continua_mano(self):
        # J juega 12B (1), Enter (ronda 1), 6C (1), Enter (ronda 2),
        # C tira 4O -> J aprieta T (falta), intenta T de nuevo (inválida), juega 7E (1), Enter (fin mano)
        mesa, term, st = self._correr_mano_ui(
            puntos=(4, 6), meta=30, teclas=["1", "\n", "1", "\n", "T", "T", "1", "\n"])
        self.assertEqual(mesa.partida.puntos, {"J": 5, "C": 8})
        self.assertFalse(mesa.partida.terminada())
        # Normalizamos saltos de línea del envoltorio de la barra de 2 líneas
        mensajes = [" ".join(" ".join(f[-3:-1]).split()) for f in term.frames]
        texto_falta = "¡Falta! No se puede cantar Truco al 4 en la última sin otro 4 o el 1 de Espadas. Truco anulado: +2 pts para CPU."
        self.assertIn(texto_falta, mensajes)
        # En el frame inmediatamente posterior a la falta, el marcador ya es CPU: 8/30 y no hay [T] Truco
        idx = mensajes.index(texto_falta)
        self.assertIn("CPU: 8/30", term.frames[idx][0])
        self.assertNotIn("[T] Truco", term.frames[idx][-1])
        self.assertIn("Tecla inválida (T).", mensajes[idx + 1])

    def test_ui_local_falta_que_gana_la_partida_muestra_cartel_ganador(self):
        # CPU tiene 16/18 -> con +2 llega a 18/18 y termina la partida de inmediato
        mesa, term, st = self._correr_mano_ui(
            puntos=(10, 16), meta=18, teclas=["1", "\n", "1", "\n", "T"])
        self.assertTrue(mesa.partida.terminada())
        self.assertEqual(mesa.partida.ganador(), "C")
        self.assertEqual(mesa.partida.puntos, {"J": 10, "C": 18})
        self.assertIn("Truco anulado: +2 pts para CPU.", st.mensaje)
        self.assertEqual(st.cartel, "LA CPU GANÓ EL PARTIDO")
        # Mostrar cartel final
        t_cartel = _TerminalGrabadora(["\n"])
        truco.mostrar_cartel_final(
            t_cartel, None, "GANÓ LA CPU", truco.FG_RED, "¡Fin del partido!",
            (mesa.partida.puntos["J"], mesa.partida.puntos["C"]), 18,
            rival="CPU", yo="VOS", detalle=st.mensaje)
        cartel_txt = "\n".join("\n".join(f) for f in t_cartel.frames)
        self.assertIn("GANÓ LA CPU", cartel_txt)
        self.assertIn("VOS  10  —  18  CPU", cartel_txt)


if __name__ == "__main__":
    unittest.main()
