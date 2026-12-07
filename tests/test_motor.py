"""Tests del motor solo (truco_motor): sin pantalla, teclado ni audio."""
import hashlib
import json
import os
import random
import subprocess
import sys
import unittest

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)

from truco_motor import (  # noqa: E402
    AccionInvalida, Carta, Evento, Jugador, JugadorCPU, ManoTruco, ManoVista, Mesa, OTRO,
    Partida, crear_mazo, decidir_cpu, texto_evento,
)


class JugadorAzar(Jugador):
    """Elige cualquier acción legal; anota todo lo que le llega."""

    def __init__(self, rng):
        self.rng = rng
        self.vistas = []
        self.eventos = []

    def empezar_mano(self, eventos, vista):
        self.eventos += eventos
        self.vistas.append(vista)

    def elegir(self, vista):
        self.vistas.append(vista)
        return self.rng.choice(vista["acciones"])

    def notificar(self, eventos, vista):
        self.eventos += eventos
        self.vistas.append(vista)


class Testigo(JugadorCPU):
    """La CPU, anotando lo que recibe."""

    def __init__(self, rng):
        super().__init__(rng)
        self.vistas = []
        self.eventos = []

    def empezar_mano(self, eventos, vista):
        self.eventos += eventos
        self.vistas.append(vista)

    def elegir(self, vista):
        self.vistas.append(vista)
        return super().elegir(vista)

    def notificar(self, eventos, vista):
        self.eventos += eventos
        self.vistas.append(vista)


def manos_al_azar(semilla, n=40):
    """Recorre `n` manos con acciones al azar y entrega (mano, partida) en cada paso."""
    rng = random.Random(semilla)
    p = Partida(30)
    for _ in range(n):
        if p.terminada():
            p = Partida(30)
        mazo = crear_mazo(rng)
        m = ManoTruco(p, rng.choice("JC"), mazo[:3], mazo[3:6])
        yield m
        while not m.terminada:
            q = m.quien_actua()
            m.accion(q, rng.choice(m.acciones(q)))
            yield m


class TestImportable(unittest.TestCase):
    def test_el_motor_no_trae_terminal_audio_ni_windows(self):
        codigo = ("import sys; sys.path.insert(0, sys.argv[1]); import truco_motor; "
                  "print(','.join(sorted(m for m in sys.modules if m in {"
                  "'truco', 'cartas_imagen', 'anotador', 'termios', 'tty', 'curses', 'msvcrt', "
                  "'winsound', 'ctypes', 'select', 'signal', 'subprocess', 'threading', "
                  "'shutil'})))")
        r = subprocess.run([sys.executable, "-I", "-c", codigo, RAIZ], capture_output=True,
                           text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")


class TestSerializacion(unittest.TestCase):
    def test_carta_ida_y_vuelta(self):
        for c in crear_mazo(random.Random(1)):
            self.assertEqual(Carta.from_dict(json.loads(json.dumps(c.to_dict()))), c)
        with self.assertRaises(ValueError):
            Carta.from_dict([8, "Oros"])

    def test_partida_ida_y_vuelta(self):
        p = Partida(15)
        p.puntos = {"J": 4, "C": 11}
        q = Partida.from_dict(json.loads(json.dumps(p.to_dict())))
        self.assertEqual((q.meta, q.puntos), (15, {"J": 4, "C": 11}))

    def test_mano_ida_y_vuelta_en_cualquier_momento(self):
        for paso, m in enumerate(manos_al_azar(3)):
            d = json.loads(json.dumps(m.to_dict()))
            copia = ManoTruco.from_dict(d, Partida.from_dict(m.partida.to_dict()))
            self.assertEqual(copia.to_dict(), m.to_dict())
            for q in "JC":
                self.assertEqual(copia.vista_para(q), m.vista_para(q))
            if paso % 7 == 0 and not m.terminada:
                # la copia sigue la mano igual que el original
                original = ManoTruco.from_dict(m.to_dict(), Partida.from_dict(m.partida.to_dict()))
                r1, r2 = random.Random(paso), random.Random(paso)
                while not original.terminada:
                    q = original.quien_actua()
                    original.accion(q, r1.choice(original.acciones(q)))
                    copia.accion(q, r2.choice(copia.acciones(q)))
                self.assertEqual(copia.to_dict(), original.to_dict())
                self.assertEqual(copia.partida.puntos, original.partida.puntos)

    def test_eventos_ida_y_vuelta(self):
        vistos = set()
        for m in manos_al_azar(5, 80):
            for e in m.eventos:
                vistos.add(e.tipo)
                for asiento in "JC":
                    r = e.relativo(asiento)
                    otra = Evento.from_dict(json.loads(json.dumps(r.to_dict())))
                    self.assertEqual(otra, r)
                    self.assertEqual(texto_evento(otra), texto_evento(r))
        self.assertGreaterEqual(len(vistos), 14, vistos)

    def test_mesa_ida_y_vuelta(self):
        mesa = Mesa({"J": JugadorCPU(random.Random(1)), "C": JugadorCPU(random.Random(2))},
                    meta=15, rng=random.Random(3))
        mesa.repartir()
        q = mesa.m.quien_actua()
        mesa.aplicar(q, mesa.m.acciones(q)[0])
        d = json.loads(json.dumps(mesa.to_dict()))
        otra = Mesa.from_dict(d, mesa.jugadores)
        self.assertEqual(otra.to_dict(), mesa.to_dict())
        self.assertEqual(otra.vista_para("C"), mesa.vista_para("C"))


class TestVistaPara(unittest.TestCase):
    def test_la_vista_nunca_trae_las_cartas_ocultas_del_rival(self):
        pasos = 0
        for m in manos_al_azar(11, 200):
            for asiento in "JC":
                rival = OTRO[asiento]
                v = m.vista_para(asiento)
                texto = json.dumps(v, ensure_ascii=False)
                for c in m.cartas[rival]:          # las que todavía tiene en la mano
                    self.assertNotIn(json.dumps(c.to_dict(), ensure_ascii=False), texto)
                self.assertEqual(v["cartas_rival"], len(m.cartas[rival]))
                self.assertEqual(v["mis_cartas"], [c.to_dict() for c in m.cartas[asiento]])
                self.assertEqual(v["mi_envido"], m.envido_pts[asiento])
                self.assertNotIn("envido_pts", v)
                self.assertNotIn("cartas", v)
                pasos += 1
        self.assertGreater(pasos, 1000)

    def test_la_vista_es_relativa(self):
        p = Partida(30)
        p.puntos = {"J": 3, "C": 9}
        cj = [Carta(1, "Espadas"), Carta(7, "Oros"), Carta(4, "Copas")]
        cc = [Carta(3, "Bastos"), Carta(12, "Espadas"), Carta(5, "Oros")]
        m = ManoTruco(p, "C", cj, cc)
        m.accion("C", "jugar:0")
        m.accion("J", "truco")
        vj, vc = m.vista_para("J"), m.vista_para("C")
        self.assertEqual((vj["puntos"], vc["puntos"]), ({"J": 3, "C": 9}, {"J": 9, "C": 3}))
        self.assertEqual((vj["mano"], vc["mano"]), ("C", "J"))
        self.assertEqual(vj["bazas"], [{"C": [3, "Bastos"]}])
        self.assertEqual(vc["bazas"], [{"J": [3, "Bastos"]}])
        self.assertEqual(vc["truco_pendiente"], ["C", 2])     # para la CPU, el rival cantó
        self.assertEqual(vc["quien_actua"], "J")
        self.assertEqual(vc["acciones"], m.acciones("C"))
        self.assertEqual(vj["acciones"], [])

    def test_la_cpu_decide_igual_con_su_vista_que_con_todo(self):
        """La IA nunca miró las cartas del rival: con solo la vista decide lo mismo."""
        n = 0
        for i, m in enumerate(manos_al_azar(21, 150)):
            q = m.quien_actua()
            if q is None:
                continue
            con_todo = decidir_cpu(m, random.Random(i), q)
            con_vista = decidir_cpu(ManoVista(m.vista_para(q)), random.Random(i), "J")
            self.assertEqual(con_todo, con_vista)
            n += 1
        self.assertGreater(n, 500)

    def test_mano_vista_no_sabe_lo_del_rival(self):
        m = next(manos_al_azar(2))
        mv = ManoVista(m.vista_para("C"))
        self.assertEqual(mv.cartas["J"], m.cartas["C"])
        self.assertEqual(mv.cartas["C"], [None, None, None])
        with self.assertRaises(KeyError):
            mv.envido_pts["C"]


class TestTextoEvento(unittest.TestCase):
    def test_desde_los_dos_asientos(self):
        p = Partida(30)
        m = ManoTruco(p, "J", [Carta(1, "Espadas"), Carta(4, "Oros"), Carta(5, "Oros")],
                      [Carta(3, "Bastos"), Carta(12, "Espadas"), Carta(6, "Copas")])
        m._ev("nueva_mano", mano="J")
        m.accion("J", "envido")
        m.accion("C", "quiero")
        m.accion("J", "jugar:0")
        m.accion("C", "jugar:0")
        j = [texto_evento(e) for e in m.eventos]
        c = [texto_evento(e.relativo("C"), rival="Ana") for e in m.eventos]
        self.assertEqual(j, [
            "¡Nueva mano! Sos mano.", "¡Envido!", "¡Quiero!", "Tengo 29.", "Son buenas.",
            "Vos gana el envido: +2 pt(s).", "Jugaste Ancho de Espadas.", "CPU jugó 3 de Bastos.",
            "¡Ganaste la ronda 1! (Ancho de Espadas > 3 de Bastos)",
        ])
        self.assertEqual(c, [
            "¡Nueva mano! Ana es mano.", "¡Envido!", "¡Quiero!", "Tengo 29.", "Son buenas.",
            "Ana gana el envido: +2 pt(s).", "Ana jugó Ancho de Espadas.", "Jugaste 3 de Bastos.",
            "Ana ganó la ronda 1 (Ancho de Espadas > 3 de Bastos).",
        ])
        # quien habla: en la vista de la CPU, el envido lo cantó el rival
        self.assertEqual([e.quien for e in m.eventos[1:3]], ["J", "C"])
        self.assertEqual([e.relativo("C").quien for e in m.eventos[1:3]], ["C", "J"])

    def test_el_texto_del_evento_no_esta_guardado(self):
        m = next(manos_al_azar(4))
        m.accion(m.quien_actua(), "mazo")
        for e in m.eventos:
            self.assertNotIn("texto", e.to_dict())
            self.assertNotIn("Vos", json.dumps(e.to_dict()))


class TestMesa(unittest.TestCase):
    def test_partida_cpu_contra_cpu_con_semilla(self):
        def jugar():
            a, b = Testigo(random.Random(10)), Testigo(random.Random(20))
            mesa = Mesa({"J": a, "C": b}, meta=30, rng=random.Random(4))
            p = mesa.jugar()
            return p, mesa, a, b
        p, mesa, a, b = jugar()
        self.assertTrue(p.terminada())
        self.assertEqual(p.puntos, {"J": 31, "C": 17})
        self.assertEqual(mesa.seq, 138)
        # determinista: la misma semilla da la misma partida
        p2, _, a2, _ = jugar()
        self.assertEqual(p2.puntos, p.puntos)
        self.assertEqual([e.to_dict() for e in a2.eventos], [e.to_dict() for e in a.eventos])
        # cada uno vio la partida desde su lado: los mismos eventos, dados vuelta
        self.assertEqual([e.relativo("C").to_dict() for e in a.eventos],
                         [e.to_dict() for e in b.eventos])
        self.assertEqual(a.vistas[-1]["puntos"], {"J": 31, "C": 17})
        self.assertEqual(b.vistas[-1]["puntos"], {"J": 17, "C": 31})
        self.assertEqual((a.vistas[-1]["partida_ganador"], b.vistas[-1]["partida_ganador"]),
                         ("J", "C"))

    def test_igual_al_juego_de_antes(self):
        """Vos al azar contra la CPU, con la misma semilla para mazo y CPU que usa
        jugar_truco: los textos y las voces son los del código anterior a truco_motor
        (huella tomada de main en 0f3af94)."""
        todo = []
        for s in range(8):
            local = JugadorAzar(random.Random(s + 1000))
            rng = random.Random(s)
            p = Mesa({"J": local, "C": JugadorCPU(rng)}, meta=30 if s % 2 else 15, rng=rng).jugar()
            for e in local.eventos:
                texto = texto_evento(e)
                if e.quien is not None and e.voz is not None:
                    texto = {"J": "Vos", "C": "CPU"}[e.quien] + ": " + texto
                todo.append(texto + (f" [{e.quien}:{e.voz}]" if e.voz else ""))
            todo.append(f"{p.puntos['J']}-{p.puntos['C']}")
        huella = hashlib.sha256("\n".join(todo).encode()).hexdigest()
        self.assertEqual(len(todo), 439)
        self.assertEqual(huella, "cc28e160cb7c33b0fe6fbcc7bbda46729eb63ee504225f871adf0bb0757c17fa")

    def test_rechaza_acciones_invalidas_o_de_quien_no_le_toca(self):
        mesa = Mesa({"J": JugadorCPU(), "C": JugadorCPU()}, rng=random.Random(1))
        mesa.repartir()
        q = mesa.m.quien_actua()
        with self.assertRaises(AccionInvalida):
            mesa.aplicar(OTRO[q], "mazo")
        with self.assertRaises(AccionInvalida):
            mesa.aplicar(q, "quiero")
        self.assertEqual(mesa.seq, 0)


if __name__ == "__main__":
    unittest.main()
