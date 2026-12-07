"""Motor del truco argentino 1 vs 1: reglas, IA de la CPU, eventos y mesa.

Sin terminal, audio, teclado ni nada de Windows: solo la biblioteca estándar (`random`).
Se puede importar en un servidor sin pantalla. La pantalla, el teclado y el sonido viven
en `truco.py`.

Asientos: "J" y "C". En el juego local "J" es quien está frente a la terminal y "C" la
CPU, pero el motor no lo supone: `vista_para(asiento)` y `Evento.relativo(asiento)`
devuelven todo visto desde ese asiento, que siempre aparece como "J" (y el rival como "C").
"""
import random

# ==========================================
# BARAJA ESPAÑOLA (40 CARTAS)
# ==========================================
PALOS = ["Espadas", "Bastos", "Oros", "Copas"]
NUMEROS = [1, 2, 3, 4, 5, 6, 7, 10, 11, 12]

JERARQUIA = {
    (1, "Espadas"): 14,
    (1, "Bastos"): 13,
    (7, "Espadas"): 12,
    (7, "Oros"): 11,
    (3, "Espadas"): 10, (3, "Bastos"): 10, (3, "Oros"): 10, (3, "Copas"): 10,
    (2, "Espadas"): 9,  (2, "Bastos"): 9,  (2, "Oros"): 9,  (2, "Copas"): 9,
    (1, "Oros"): 8,     (1, "Copas"): 8,
    (12, "Espadas"): 7, (12, "Bastos"): 7, (12, "Oros"): 7, (12, "Copas"): 7,
    (11, "Espadas"): 6, (11, "Bastos"): 6, (11, "Oros"): 6, (11, "Copas"): 6,
    (10, "Espadas"): 5, (10, "Bastos"): 5, (10, "Oros"): 5, (10, "Copas"): 5,
    (7, "Bastos"): 4,   (7, "Copas"): 4,
    (6, "Espadas"): 3,  (6, "Bastos"): 3,  (6, "Oros"): 3,  (6, "Copas"): 3,
    (5, "Espadas"): 2,  (5, "Bastos"): 2,  (5, "Oros"): 2,  (5, "Copas"): 2,
    (4, "Espadas"): 1,  (4, "Bastos"): 1,  (4, "Oros"): 1,  (4, "Copas"): 1,
}


class Carta:
    def __init__(self, numero, palo):
        self.numero = numero
        self.palo = palo
        self.poder = JERARQUIA[(numero, palo)]
        self.valor_envido = 0 if numero >= 10 else numero

    def nombre_corto(self):
        if self.numero == 1:
            return f"Ancho de {self.palo}"
        elif self.numero == 10:
            return f"Sota de {self.palo}"
        elif self.numero == 11:
            return f"Caballo de {self.palo}"
        elif self.numero == 12:
            return f"Rey de {self.palo}"
        return f"{self.numero} de {self.palo}"

    def __str__(self):
        return self.nombre_corto()

    def __repr__(self):
        return f"Carta({self.numero}, {self.palo!r})"

    # una carta es su número y su palo (en el mazo no hay dos iguales)
    def __eq__(self, otra):
        if not isinstance(otra, Carta):
            return NotImplemented
        return (self.numero, self.palo) == (otra.numero, otra.palo)

    def __hash__(self):
        return hash((self.numero, self.palo))

    def to_dict(self):
        return [self.numero, self.palo]

    @classmethod
    def from_dict(cls, d):
        numero, palo = d
        if (numero, palo) not in JERARQUIA:
            raise ValueError(f"carta inválida: {d!r}")
        return cls(numero, palo)


def _carta(d):
    return None if d is None else Carta.from_dict(d)


def crear_mazo(rng=random):
    mazo = [Carta(n, p) for p in PALOS for n in NUMEROS]
    rng.shuffle(mazo)
    return mazo


def calcular_envido(mano):
    por_palo = {}
    for c in mano:
        por_palo.setdefault(c.palo, []).append(c.valor_envido)
    max_envido = 0
    for valores in por_palo.values():
        if len(valores) >= 2:
            valores.sort(reverse=True)
            max_envido = max(max_envido, 20 + valores[0] + valores[1])
        else:
            max_envido = max(max_envido, valores[0])
    return max_envido


def ganador_de_mano(rondas, mano):
    """Ganador de la mano según el reglamento del truco argentino.

    rondas: lista con "J", "C" o "P" (parda) por ronda jugada.
    mano:   "J" o "C", quien es mano (desempata cuando las tres son pardas).
    Devuelve "J", "C" o None si la mano sigue.

    - Dos rondas ganadas: gana.
    - Parda en 1ª: define la 2ª; si también es parda, define la 3ª.
    - Ganó la 1ª y empata la 2ª: gana el de la 1ª.
    - 1ª y 2ª repartidas y parda en 3ª: gana el de la 1ª.
    - Tres pardas: gana el mano.
    """
    for quien in ("J", "C"):
        if rondas.count(quien) >= 2:
            return quien
    if len(rondas) >= 2:
        r1, r2 = rondas[0], rondas[1]
        if r1 == "P" and r2 != "P":
            return r2
        if r1 != "P" and r2 == "P":
            return r1
    if len(rondas) >= 3:
        r1, r3 = rondas[0], rondas[2]
        if r3 != "P":
            return r3          # P, P, X
        if r1 != "P":
            return r1          # J, C, P  /  C, J, P
        return mano            # P, P, P
    return None


# ==========================================
# REGLAS DE LA MANO
# ==========================================
# Reglas implementadas (truco argentino 1 vs 1, sin flor):
# - La mano alterna en cada reparto. La 1ª ronda la empieza el mano; las siguientes,
#   el que ganó la ronda anterior; si fue parda, el mano.
# - Envido: solo en la 1ª ronda, por el jugador al que le toca actuar y antes de haber
#   jugado su carta, y solo mientras no se haya querido un truco. "El envido está
#   primero": a quien le cantan truco en la 1ª ronda puede cantar envido (o real o
#   falta) antes de responder (si todavía no jugó su carta). Cadena: envido (2), envido
#   envido (4), real envido (3), envido + real (5), envido envido + real (7), y
#   cualquiera de ellas seguida de falta envido. El que contesta puede querer, no querer
#   o subir con lo que siga en la cadena. Querido: el mano dice sus puntos primero y el
#   pie dice los suyos solo si son mejores (si no, "son buenas"); el empate lo gana el
#   mano. No querido: el que cantó último suma lo acumulado antes de su canto (1 si fue
#   el primero). Falta envido querida: el ganador suma lo que le falta al que va ganando
#   el partido para llegar a la meta.
# - Truco (2) -> retruco (3) -> vale cuatro (4). Cualquiera canta truco; subir solo
#   puede quien aceptó el canto anterior ("tiene el quiero"), en su turno y en cualquier
#   ronda. Se puede responder "quiero retruco"/"quiero vale cuatro" directamente (acepta
#   y sube). No querido: quien cantó suma lo que valía antes del canto (1, 2 o 3).
# - Regla del 4 en la última jugada: si en la 3ª ronda, sin truco cantado, quien juega
#   primero tira un 4 (de cualquier palo), el rival solo puede cantar truco si su última
#   carta es otro 4 o el ancho de espadas. Si canta truco igual, el truco se anula (no
#   puede volver a cantarlo en ese turno), quien tiró el 4 suma 2 puntos al instante (si
#   alcanza o supera la meta termina el partido) y, si sigue, la mano continúa normal.
# - Irse al mazo: el rival suma lo que vale la mano en ese momento (1 sin truco, o el
#   truco querido). Si se va en la 1ª ronda con el envido todavía disponible (sin cantar
#   y sin truco querido), el rival suma además 1 punto por el envido.
# - La mano termina apenas está decidida, y el partido apenas alguien llega a la meta
#   (aunque sea por el envido en mitad de una mano).
META = 30            # partida por defecto: 15 malas y 15 buenas (--a 15 para la corta)
ASIENTOS = ("J", "C")
OTRO = {"J": "C", "C": "J"}
QUIEN = {"J": "Vos", "C": "CPU"}
CANTO_TRUCO = {2: "¡Truco!", 3: "¡Retruco!", 4: "¡Vale cuatro!"}          # en tu turno
VOZ_TRUCO = {2: "truco", 3: "retruco", 4: "vale_cuatro"}
CANTO_SUBIR = {3: "¡Quiero retruco!", 4: "¡Quiero vale cuatro!"}        # al contestar
VOZ_SUBIR = {3: "quiero_retruco", 4: "quiero_vale_cuatro"}
NOMBRE_NIVEL = {2: "TRUCO", 3: "RETRUCO", 4: "VALE CUATRO"}

# Envido: cada canto de la cadena es también el nombre de la acción y de su voz.
CANTOS_ENVIDO = ("envido", "real_envido", "falta_envido")
CANTO_ENVIDO = {"envido": "¡Envido!", "real_envido": "¡Real envido!", "falta_envido": "¡Falta envido!"}
NOMBRE_ENVIDO = {"envido": "ENVIDO", "real_envido": "REAL ENVIDO", "falta_envido": "FALTA ENVIDO"}
VALOR_ENVIDO = {"envido": 2, "real_envido": 3}


def subidas_envido(cantos):
    """Qué se puede cantar después de `cantos` (lista ya cantada, quizá vacía).
    Secuencias válidas: E, EE, R, ER, EER y cualquiera de ellas (o nada) + F."""
    if "falta_envido" in cantos:
        return []
    if "real_envido" in cantos:
        return ["falta_envido"]
    if cantos.count("envido") >= 2:
        return ["real_envido", "falta_envido"]
    return ["envido", "real_envido", "falta_envido"]


def valor_falta(puntos, meta):
    """Falta envido: lo que le falta al que va ganando el partido para llegar a la meta."""
    return meta - max(puntos.values())


def puntos_envido(cantos, querido, falta):
    """Puntos que se lleva el ganador del envido (querido) o el último que cantó (no
    querido). `falta` es lo que vale la falta envido en ese momento."""
    if querido:
        if "falta_envido" in cantos:
            return falta
        return sum(VALOR_ENVIDO[c] for c in cantos)
    previos = cantos[:-1]
    return sum(VALOR_ENVIDO[c] for c in previos) if previos else 1


NUMEROS_TEXTO = {
    0: "cero", 1: "uno", 2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis",
    7: "siete", 20: "veinte", 21: "veintiuno", 22: "veintidós", 23: "veintitrés",
    24: "veinticuatro", 25: "veinticinco", 26: "veintiséis", 27: "veintisiete",
    28: "veintiocho", 29: "veintinueve", 30: "treinta", 31: "treinta y uno",
    32: "treinta y dos", 33: "treinta y tres",
}


# Lo que dice cada voz (clave -> texto hablado). tools/generar_voces.py genera
# assets/voces/<vos|cpu>/<clave>.wav a partir de esta tabla.
FRASES = {
    "envido": "¡Envido!",
    "truco": "¡Truco!",
    "retruco": "¡Retruco!",
    "vale_cuatro": "¡Vale cuatro!",
    "real_envido": "¡Real envido!",
    "falta_envido": "¡Falta envido!",
    "quiero_retruco": "¡Quiero retruco!",
    "quiero_vale_cuatro": "¡Quiero vale cuatro!",
    "quiero": "¡Quiero!",
    "no_quiero": "¡No quiero!",
    "mazo": "Me voy al mazo.",
    "son_buenas": "Son buenas.",
}
for _n, _t in NUMEROS_TEXTO.items():
    FRASES[f"tengo_{_n}"] = f"Tengo {_t}."
    FRASES[f"num_{_n}"] = f"¡{_t.capitalize()} son mejores!"


# ==========================================
# EVENTOS (qué pasó, con asientos; el texto se arma al mostrarlo)
# ==========================================
# tipo            quien    datos                                     voz
# nueva_mano      None     mano                                      -
# canto           q        canto (envido, real_envido, falta_envido,  = canto
#                          truco, retruco, vale_cuatro,
#                          quiero_retruco, quiero_vale_cuatro)
# quiero          q        -                                         quiero
# no_quiero       q        -                                         no_quiero
# mazo            q        -                                         mazo
# tengo           q        puntos                                    tengo_<puntos>
# son_mejores     q        puntos                                    num_<puntos>
# son_buenas      q        -                                         son_buenas
# carta           q        carta                                     -
# ronda           None     n, resultado (J/C/P), cartas {asiento: c}  -
# mano_ganada     None     ganador, puntos                           -
# truco_no_querido None    ganador, puntos, nivel                    -
# truco_al_cuatro None     ganador, puntos                           -
# envido_no_querido None   ganador, puntos, canto                    -
# falta_vale      None     puntos                                    -
# envido_ganado   None     ganador, puntos, canto                    -
# mazo_suma       None     ganador, puntos, extra (bool: +1 envido)  -
# fin_partido     None     -                                         -
#
# En `datos`, los valores de "mano", "ganador" y "resultado" y las claves de "cartas"
# son asientos: `relativo()` los da vuelta junto con `quien`.
_DATOS_ASIENTO = ("mano", "ganador", "resultado")


def _rel(q, asiento):
    """El asiento `q` visto desde `asiento` (que siempre se ve como "J")."""
    if asiento == "C" and q in OTRO:
        return OTRO[q]
    return q


class Evento:
    """Algo que pasó en la mano: quién (asiento o None si lo anuncia el juego), qué
    (`tipo` y `datos`, todo serializable) y, si corresponde, la voz que lo canta."""

    def __init__(self, tipo, quien=None, datos=None, voz=None):
        self.tipo = tipo
        self.quien = quien      # "J", "C" o None (anuncio del juego)
        self.datos = dict(datos or {})
        self.voz = voz          # clave del audio en assets/voces/<voz>/<clave>.wav

    @property
    def carta(self):
        """True: una carta llegó a la mesa."""
        return self.tipo == "carta"

    @property
    def texto(self):
        """El texto visto desde el asiento "J" (el de la pantalla local)."""
        return texto_evento(self)

    def relativo(self, asiento):
        """El mismo evento visto desde `asiento` (que pasa a ser "J")."""
        if asiento == "J":
            return Evento(self.tipo, self.quien, self.datos, self.voz)
        datos = dict(self.datos)
        for k in _DATOS_ASIENTO:
            if k in datos:
                datos[k] = _rel(datos[k], asiento)
        if "cartas" in datos:
            datos["cartas"] = {_rel(q, asiento): c for q, c in datos["cartas"].items()}
        return Evento(self.tipo, _rel(self.quien, asiento), datos, self.voz)

    def to_dict(self):
        d = {"tipo": self.tipo, "quien": self.quien, "datos": self.datos}
        if self.voz:
            d["voz"] = self.voz
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(d["tipo"], d.get("quien"), d.get("datos"), d.get("voz"))

    def __eq__(self, otro):
        if not isinstance(otro, Evento):
            return NotImplemented
        return self.to_dict() == otro.to_dict()

    def __repr__(self):
        return f"Evento({self.tipo!r}, {self.quien!r}, {self.datos!r}, {self.voz!r})"


def _la(rival):
    return "La CPU" if rival == "CPU" else rival


def texto_evento(e, yo="J", rival="CPU"):
    """El texto de la barra para el evento `e`, visto desde el asiento `yo` (el rival se
    llama `rival`). Con los valores por defecto es exactamente el texto del juego local."""
    d = e.datos
    t = e.tipo

    def nombre(q):
        return QUIEN["J"] if q == yo else rival

    def carta(c):
        return Carta.from_dict(c).nombre_corto()

    if t == "canto":
        return FRASES[d["canto"]]
    if t in ("quiero", "no_quiero", "mazo", "son_buenas"):
        return FRASES[t]
    if t == "tengo":
        return f"Tengo {d['puntos']}."
    if t == "son_mejores":
        return f"¡{d['puntos']} son mejores!"
    if t == "carta":
        if e.quien == yo:
            return f"Jugaste {carta(d['carta'])}."
        return f"{rival} jugó {carta(d['carta'])}."
    if t == "nueva_mano":
        return "¡Nueva mano! " + ("Sos mano." if d["mano"] == yo else f"{_la(rival)} es mano.")
    if t == "ronda":
        n, r = d["n"], d["resultado"]
        if r == "P":
            return f"¡Parda en la ronda {n}!"
        otro = next(q for q in d["cartas"] if q != r)
        gana, pierde = carta(d["cartas"][r]), carta(d["cartas"][otro])
        if r == yo:
            return f"¡Ganaste la ronda {n}! ({gana} > {pierde})"
        return f"{_la(rival)} ganó la ronda {n} ({gana} > {pierde})."
    if t == "mano_ganada":
        inicio = "¡GANASTE LA MANO!" if d["ganador"] == yo else f"{_la(rival)} ganó la mano."
        return inicio + f" +{d['puntos']} pt(s)."
    if t == "truco_no_querido":
        return (f"{nombre(d['ganador'])} suma {d['puntos']} pt(s) por el "
                f"{NOMBRE_NIVEL[d['nivel']]} no querido.")
    if t == "truco_al_cuatro":
        return (f"¡Falta! No se puede cantar Truco al 4 en la última sin otro 4 o el 1 de Espadas. "
                f"Truco anulado: +{d['puntos']} pts para {nombre(d['ganador'])}.")
    if t == "envido_no_querido":
        art, no_q = ("la", "no querida") if d["canto"] == "falta_envido" else ("el", "no querido")
        return (f"{nombre(d['ganador'])} suma {d['puntos']} pt(s) por {art} "
                f"{NOMBRE_ENVIDO[d['canto']].lower()} {no_q}.")
    if t == "falta_vale":
        return f"La falta vale {d['puntos']} pt(s)."
    if t == "envido_ganado":
        art = "la" if d["canto"] == "falta_envido" else "el"
        return (f"{nombre(d['ganador'])} gana {art} {NOMBRE_ENVIDO[d['canto']].lower()}: "
                f"+{d['puntos']} pt(s).")
    if t == "mazo_suma":
        detalle = " (+1 por el envido sin cantar)" if d["extra"] else ""
        return f"{nombre(d['ganador'])} suma {d['puntos']} pt(s){detalle}."
    if t == "fin_partido":
        return "¡Fin del partido!"
    raise ValueError(f"evento desconocido: {t!r}")


# ==========================================
# PARTIDA Y MANO
# ==========================================
class Partida:
    def __init__(self, meta=META):
        self.meta = meta
        self.puntos = {"J": 0, "C": 0}

    def terminada(self):
        return max(self.puntos.values()) >= self.meta

    def ganador(self):
        if not self.terminada():
            return None
        return "J" if self.puntos["J"] >= self.meta else "C"

    def to_dict(self):
        return {"meta": self.meta, "puntos": dict(self.puntos)}

    @classmethod
    def from_dict(cls, d):
        p = cls(d["meta"])
        p.puntos = {q: int(d["puntos"][q]) for q in ASIENTOS}
        return p


class AccionInvalida(Exception):
    pass


def carta_habilita_truco_al_cuatro(carta):
    """True si `carta` habilita cantar Truco ante un 4 en la 3ª ronda (otro 4 o 1 de Espadas)."""
    return carta.numero == 4 or (carta.numero == 1 and carta.palo == "Espadas")


def regla_del_cuatro_activa(m, q):
    """True si es la 3ª ronda sin Truco cantado, el rival tiró un 4 y `q` aún tiene su carta."""
    if m.ronda != 3 or m.nivel != 1 or m.truco_pendiente is not None or m.envido == "pendiente":
        return False
    baza = m.bazas[-1]
    rival = OTRO[q]
    carta_rival = baza.get(rival)
    return (carta_rival is not None and carta_rival.numero == 4
            and q not in baza and len(m.cartas[q]) == 1)


def seria_falta_truco_al_cuatro(m, q):
    """True si cantar Truco ahora cometería falta por la regla del 4 en la última jugada."""
    return (regla_del_cuatro_activa(m, q)
            and not any(carta_habilita_truco_al_cuatro(c) for c in m.cartas[q]))


class ManoTruco:
    """Una mano (un reparto) de truco. Toda la lógica de reglas vive acá.

    Tiene las cartas de los dos: es el estado del que reparte (o del servidor). A cada
    jugador se le muestra solo `vista_para(asiento)`."""

    def __init__(self, partida, mano, cartas_j, cartas_c):
        self.partida = partida
        self.mano = mano
        self.cartas = {"J": list(cartas_j), "C": list(cartas_c)}
        self.envido_pts = {q: calcular_envido(self.cartas[q]) for q in "JC"}
        self.bazas = [{}]               # cartas jugadas por ronda: [{"J": c, "C": c}, ...]
        self.rondas = []                # resultado por ronda: "J", "C" o "P"
        self.turno = mano
        self.nivel = 1                  # lo que vale la mano (truco querido)
        self.quiero_de = None           # quien puede subir el truco
        self.truco_pendiente = None     # (cantor, nivel propuesto)
        self.truco_anulado_cuatro = False  # True si ya cometió falta al 4 en la 3ª ronda
        self.envido = "libre"           # "libre", "pendiente" o "cerrado"
        self.envido_cantor = None       # el último que cantó en la cadena del envido
        self.envido_cantos = []         # ej. ["envido", "real_envido"]
        self.terminada = False
        self.ganador = None             # ganador de la mano (None si cortó el partido)
        self.eventos = []

    # ---------- consultas ----------
    @property
    def ronda(self):
        return len(self.bazas)

    def jugo_en_ronda(self, q):
        return q in self.bazas[-1]

    def quien_actua(self):
        if self.terminada:
            return None
        if self.envido == "pendiente":
            return OTRO[self.envido_cantor]
        if self.truco_pendiente:
            return OTRO[self.truco_pendiente[0]]
        return self.turno

    def puede_envido(self, q):
        return (self.quien_actua() == q and self.envido == "libre" and self.ronda == 1
                and not self.jugo_en_ronda(q) and self.nivel == 1)

    def cantos_envido(self, q):
        """Cantos del envido que `q` puede hacer ahora (para empezar o para subir)."""
        if self.quien_actua() != q:
            return []
        if self.envido == "pendiente":
            return subidas_envido(self.envido_cantos)
        if self.puede_envido(q):
            return subidas_envido([])
        return []

    def puede_truco(self, q):
        return (self.quien_actua() == q and self.truco_pendiente is None
                and self.envido != "pendiente" and self.nivel < 4
                and self.quiero_de in (None, q)
                and not self.truco_anulado_cuatro)

    def acciones(self, q):
        """Acciones legales de `q` ahora: "jugar:i", "envido", "real_envido",
        "falta_envido", "truco", "mazo", "quiero", "no_quiero", "subir" (truco)."""
        if self.quien_actua() != q:
            return []
        if self.envido == "pendiente":
            return ["quiero", "no_quiero"] + self.cantos_envido(q)
        if self.truco_pendiente:
            acc = ["quiero", "no_quiero"]
            if self.truco_pendiente[1] < 4:
                acc.append("subir")
            return acc + self.cantos_envido(q)      # "el envido está primero"
        acc = [f"jugar:{i}" for i in range(len(self.cartas[q]))]
        acc += self.cantos_envido(q)
        if self.puede_truco(q):
            acc.append("truco")
        acc.append("mazo")
        return acc

    def valor_falta(self):
        return valor_falta(self.partida.puntos, self.partida.meta)

    def nombre_envido(self):
        """La cadena cantada, para mostrar: "ENVIDO ENVIDO REAL ENVIDO"."""
        return " ".join(NOMBRE_ENVIDO[c] for c in self.envido_cantos)

    def vista_para(self, asiento):
        """Lo que `asiento` puede ver, como dict JSON, relativo: quien mira es "J" y el
        rival "C". Del rival solo viaja cuántas cartas tiene, nunca cuáles."""
        r = lambda q: _rel(q, asiento)      # noqa: E731
        rival = OTRO[asiento]
        p = self.partida
        tp = self.truco_pendiente
        return {
            "meta": p.meta,
            "puntos": {"J": p.puntos[asiento], "C": p.puntos[rival]},
            "mano": r(self.mano),
            "mis_cartas": [c.to_dict() for c in self.cartas[asiento]],
            "cartas_rival": len(self.cartas[rival]),
            "mi_envido": self.envido_pts[asiento],
            "bazas": [{r(q): c.to_dict() for q, c in b.items()} for b in self.bazas],
            "rondas": [r(x) for x in self.rondas],
            "turno": r(self.turno),
            "nivel": self.nivel,
            "quiero_de": r(self.quiero_de),
            "truco_pendiente": [r(tp[0]), tp[1]] if tp else None,
            "envido": self.envido,
            "envido_cantor": r(self.envido_cantor),
            "envido_cantos": list(self.envido_cantos),
            "terminada": self.terminada,
            "ganador": r(self.ganador),
            "partida_terminada": p.terminada(),
            "partida_ganador": r(p.ganador()),
            "quien_actua": r(self.quien_actua()),
            "acciones": self.acciones(asiento),
        }

    # ---------- acciones ----------
    def accion(self, q, a):
        if a not in self.acciones(q):
            raise AccionInvalida(f"{q} no puede '{a}' ahora (válidas: {self.acciones(q)})")
        if a.startswith("jugar:"):
            self._jugar(q, int(a.split(":")[1]))
        elif a in CANTOS_ENVIDO:
            self.envido, self.envido_cantor = "pendiente", q
            self.envido_cantos.append(a)
            self._ev("canto", q, a, canto=a)
        elif a == "truco":
            if seria_falta_truco_al_cuatro(self, q):
                self._falta_truco_cuatro(q)
            else:
                self._cantar_truco(q, self.nivel + 1)
        elif a == "mazo":
            self._mazo(q)
        elif self.envido == "pendiente":
            self._responder_envido(q, a == "quiero")
        else:
            self._responder_truco(q, a)

    def _ev(self, tipo, quien=None, voz=None, **datos):
        self.eventos.append(Evento(tipo, quien, datos, voz))

    def _sumar(self, q, n):
        self.partida.puntos[q] += n
        if self.partida.terminada():
            self.terminada = True
            self.truco_pendiente = None
            return True
        return False

    def _terminar(self, ganador, puntos):
        self.ganador = ganador
        self.terminada = True
        self.truco_pendiente = None
        self.partida.puntos[ganador] += puntos

    def _cantar_truco(self, q, nivel, contestando=False):
        self.truco_pendiente = (q, nivel)
        voz = VOZ_SUBIR[nivel] if contestando else VOZ_TRUCO[nivel]
        self._ev("canto", q, voz, canto=voz)

    def _falta_truco_cuatro(self, q):
        rival = OTRO[q]
        self.truco_anulado_cuatro = True
        self._ev("truco_al_cuatro", ganador=rival, puntos=2)
        self._sumar(rival, 2)

    def _responder_truco(self, q, a):
        cantor, propuesto = self.truco_pendiente
        if a == "no_quiero":
            self._ev("no_quiero", q, "no_quiero")
            self._ev("truco_no_querido", ganador=cantor, puntos=self.nivel, nivel=propuesto)
            self._terminar(cantor, self.nivel)
            return
        self.nivel = propuesto
        self.quiero_de = q
        self.truco_pendiente = None
        if self.envido == "libre":
            self.envido = "cerrado"     # con el truco querido ya no se puede cantar envido
        if a == "quiero":
            self._ev("quiero", q, "quiero")
        else:                           # "subir": quiero retruco / quiero vale cuatro
            self._cantar_truco(q, propuesto + 1, contestando=True)

    def _responder_envido(self, q, quiere):
        cantor = self.envido_cantor
        self.envido = "cerrado"
        cantos = self.envido_cantos
        falta = self.valor_falta()
        pts = puntos_envido(cantos, quiere, falta)
        if not quiere:
            self._ev("no_quiero", q, "no_quiero")
            self._ev("envido_no_querido", ganador=cantor, puntos=pts, canto=cantos[-1])
            self._sumar(cantor, pts)
            return
        self._ev("quiero", q, "quiero")
        if "falta_envido" in cantos:
            self._ev("falta_vale", puntos=pts)
        mano, pie = self.mano, OTRO[self.mano]
        pm, pp = self.envido_pts[mano], self.envido_pts[pie]
        self._ev("tengo", mano, f"tengo_{pm}", puntos=pm)
        if pp > pm:
            self._ev("son_mejores", pie, f"num_{pp}", puntos=pp)
            ganador = pie
        else:
            self._ev("son_buenas", pie, "son_buenas")
            ganador = mano
        self._ev("envido_ganado", ganador=ganador, puntos=pts, canto=cantos[-1])
        self._sumar(ganador, pts)

    def _mazo(self, q):
        rival = OTRO[q]
        pts = self.nivel
        extra = self.ronda == 1 and self.envido == "libre" and self.nivel == 1
        self._ev("mazo", q, "mazo")
        self._ev("mazo_suma", ganador=rival, puntos=pts + extra, extra=extra)
        self._terminar(rival, pts + extra)

    def _jugar(self, q, i):
        carta = self.cartas[q].pop(i)
        baza = self.bazas[-1]
        baza[q] = carta
        self._ev("carta", q, carta=carta.to_dict())
        if OTRO[q] not in baza:
            self.turno = OTRO[q]
            return
        n = self.ronda
        cj, cc = baza["J"], baza["C"]
        r = "J" if cj.poder > cc.poder else "C" if cc.poder > cj.poder else "P"
        self.rondas.append(r)
        self._ev("ronda", n=n, resultado=r, cartas={"J": cj.to_dict(), "C": cc.to_dict()})
        g = ganador_de_mano(self.rondas, self.mano)
        if g:
            self._ev("mano_ganada", ganador=g, puntos=self.nivel)
            self._terminar(g, self.nivel)
            return
        self.turno = r if r != "P" else self.mano
        self.bazas.append({})

    # ---------- serialización (estado completo: solo para quien reparte) ----------
    def to_dict(self):
        tp = self.truco_pendiente
        return {
            "mano": self.mano,
            "cartas": {q: [c.to_dict() for c in self.cartas[q]] for q in ASIENTOS},
            "envido_pts": dict(self.envido_pts),
            "bazas": [{q: c.to_dict() for q, c in b.items()} for b in self.bazas],
            "rondas": list(self.rondas),
            "turno": self.turno,
            "nivel": self.nivel,
            "quiero_de": self.quiero_de,
            "truco_pendiente": [tp[0], tp[1]] if tp else None,
            "truco_anulado_cuatro": self.truco_anulado_cuatro,
            "envido": self.envido,
            "envido_cantor": self.envido_cantor,
            "envido_cantos": list(self.envido_cantos),
            "terminada": self.terminada,
            "ganador": self.ganador,
            "eventos": [e.to_dict() for e in self.eventos],
        }

    @classmethod
    def from_dict(cls, d, partida):
        m = cls(partida, d["mano"], [], [])
        m.cartas = {q: [Carta.from_dict(c) for c in d["cartas"][q]] for q in ASIENTOS}
        m.envido_pts = {q: int(d["envido_pts"][q]) for q in ASIENTOS}
        m.bazas = [{q: Carta.from_dict(c) for q, c in b.items()} for b in d["bazas"]]
        m.rondas = list(d["rondas"])
        m.turno = d["turno"]
        m.nivel = d["nivel"]
        m.quiero_de = d["quiero_de"]
        tp = d["truco_pendiente"]
        m.truco_pendiente = (tp[0], tp[1]) if tp else None
        m.truco_anulado_cuatro = bool(d.get("truco_anulado_cuatro", False))
        m.envido = d["envido"]
        m.envido_cantor = d["envido_cantor"]
        m.envido_cantos = list(d["envido_cantos"])
        m.terminada = d["terminada"]
        m.ganador = d["ganador"]
        m.eventos = [Evento.from_dict(e) for e in d["eventos"]]
        return m


class ManoVista:
    """Una mano reconstruida desde `vista_para()`: la misma interfaz de consulta que
    ManoTruco (lo que usan la IA y las opciones del jugador), pero solo con lo que ese
    asiento puede ver. Quien mira es "J"; las cartas del rival no están."""

    def __init__(self, vista):
        v = vista
        self.vista = v
        self.partida = Partida(v["meta"])
        self.partida.puntos = dict(v["puntos"])
        self.mano = v["mano"]
        self.cartas = {"J": [Carta.from_dict(c) for c in v["mis_cartas"]],
                       "C": [None] * v["cartas_rival"]}
        self.envido_pts = {"J": v["mi_envido"]}      # el del rival no se conoce
        self.bazas = [{q: Carta.from_dict(c) for q, c in b.items()} for b in v["bazas"]]
        self.rondas = list(v["rondas"])
        self.turno = v["turno"]
        self.nivel = v["nivel"]
        self.quiero_de = v["quiero_de"]
        tp = v["truco_pendiente"]
        self.truco_pendiente = (tp[0], tp[1]) if tp else None
        self.envido = v["envido"]
        self.envido_cantor = v["envido_cantor"]
        self.envido_cantos = list(v["envido_cantos"])
        self.terminada = v["terminada"]
        self.ganador = v["ganador"]
        self._acciones = list(v["acciones"])
        self._quien_actua = v["quien_actua"]

    @property
    def ronda(self):
        return len(self.bazas)

    def jugo_en_ronda(self, q):
        return q in self.bazas[-1]

    def quien_actua(self):
        return self._quien_actua

    def acciones(self, q):
        return list(self._acciones) if q == "J" else []

    def valor_falta(self):
        return valor_falta(self.partida.puntos, self.partida.meta)

    def nombre_envido(self):
        return " ".join(NOMBRE_ENVIDO[c] for c in self.envido_cantos)


# ==========================================
# IA DE LA CPU (elige solo entre acciones legales y no mira las cartas del rival)
# ==========================================
def _prob_carta(carta):
    """Probabilidad de que `carta` le gane a una carta cualquiera del mazo (parda = 1/2)."""
    if not _PODERES:
        _PODERES.extend(JERARQUIA.values())
    menores = sum(p < carta.poder for p in _PODERES)
    iguales = sum(p == carta.poder for p in _PODERES) - 1
    return (menores + iguales / 2) / (len(_PODERES) - 1)


_PODERES = []


def _prob_truco(m, q="C"):
    """Estimación de la chance de `q` de ganar la mano con sus cartas y lo ya jugado."""
    rival = OTRO[q]
    baza = m.bazas[-1]
    cartas = list(m.cartas[q])
    probs = sorted((_prob_carta(c) for c in cartas), reverse=True)
    if q in baza:                       # su carta ya está en la mesa
        if rival in baza:
            p_ronda = 1.0 if baza[q].poder > baza[rival].poder else 0.0
        else:
            p_ronda = _prob_carta(baza[q])
    elif rival in baza:                 # le toca contestar una carta del rival
        ganan = [c for c in cartas if c.poder > baza[rival].poder]
        p_ronda = 1.0 if ganan else 0.0
        if ganan:                       # usa la más baja que gana; quedan las otras
            cartas.remove(min(ganan, key=lambda c: c.poder))
        else:
            cartas.remove(min(cartas, key=lambda c: c.poder))
        probs = sorted((_prob_carta(c) for c in cartas), reverse=True)
    else:
        p_ronda = probs.pop(0) if probs else 0.5
    resto = probs                       # para las rondas que siguen

    def chance(rondas, p_actual, siguientes):
        gana = rondas + [q]
        pierde = rondas + [rival]
        total = 0.0
        for res, pr in ((gana, p_actual), (pierde, 1 - p_actual)):
            if pr == 0:
                continue
            fin = ganador_de_mano(res, m.mano)
            if fin:
                total += pr * (fin == q)
            elif siguientes:
                total += pr * chance(res, siguientes[0], siguientes[1:])
            else:
                total += pr * 0.5
        return total

    return chance(list(m.rondas), p_ronda, resto)


def _prob_envido(m, q="C"):
    """Chance de que el tanto de `q` le gane al del rival, según lo cantado."""
    env = m.envido_pts[q]
    if env < 20:
        p = 0.04 * env
    else:
        p = min(0.98, 0.42 + (env - 20) * 0.045)
    if m.mano == q:
        p = min(0.99, p + 0.03)         # los empates los gana el mano
    # el rival que canta o sube suele tener tanto: se desconfía un poco más por canto
    if m.envido == "pendiente" and m.envido_cantor == OTRO[q]:
        p *= 0.88 ** len(m.envido_cantos)
    return p


def _decidir_envido(m, rng, acc, q="C"):
    """La CPU (asiento `q`) elige un canto del envido para empezar o subir, o None."""
    cantos = [a for a in acc if a in CANTOS_ENVIDO]
    if not cantos:
        return None
    p = _prob_envido(m, q)
    pts, meta = m.partida.puntos, m.partida.meta
    falta = m.valor_falta()
    # falta envido: si gana, ¿le alcanza para el partido o le da mucho?
    gana_partido = pts[q] + falta >= meta
    rival_cerca = meta - pts[OTRO[q]] <= 3      # el rival está por ganar: jugarse
    quiere_falta = "falta_envido" in cantos and (
        (p >= 0.82 and (gana_partido or falta >= 6) and rng.random() < 0.6)
        or (rival_cerca and p >= 0.6 and rng.random() < 0.7))
    if quiere_falta:
        return "falta_envido"
    r = rng.random()
    if p >= 0.8:
        if "real_envido" in cantos and r < 0.45:
            return "real_envido"
        if "envido" in cantos and r < 0.85:
            return "envido"
        return cantos[0] if cantos[0] != "falta_envido" or falta <= 6 else None
    if p >= 0.62:
        if "envido" in cantos and r < 0.6:
            return "envido"
        if "real_envido" in cantos and r < 0.7 and m.envido == "libre":
            return "real_envido"
        return None
    if p >= 0.5 and m.envido == "libre" and "envido" in cantos and r < 0.35:
        return "envido"
    # mentir un poco: cantar sin nada, solo para empezar
    if m.envido == "libre" and "envido" in cantos and r < 0.07:
        return "envido"
    return None


def _responder_envido_cpu(m, rng, acc, q="C"):
    subir = _decidir_envido(m, rng, acc, q)
    p = _prob_envido(m, q)
    if subir and p >= 0.7:
        return subir
    pts, meta = m.partida.puntos, m.partida.meta
    gana = puntos_envido(m.envido_cantos, True, m.valor_falta())
    pierde_no = puntos_envido(m.envido_cantos, False, m.valor_falta())
    rival = OTRO[q]
    perder_partido = pts[rival] + gana >= meta    # si pierde, el rival gana el partido
    ganar_partido = pts[q] + gana >= meta
    ev_quiero = p * gana - (1 - p) * gana * (2.0 if perder_partido else 1.0)
    ev_quiero += p * 3 if ganar_partido else 0
    ev_no = -pierde_no * (3.0 if pts[rival] + pierde_no >= meta else 1.0)
    ev_quiero += rng.uniform(-0.6, 0.6)
    return "quiero" if ev_quiero >= ev_no else "no_quiero"


def _responder_truco_cpu(m, rng, acc, q="C"):
    cantor, propuesto = m.truco_pendiente
    p = _prob_truco(m, q) * 0.85        # el que canta suele tener con qué
    pts, meta = m.partida.puntos, m.partida.meta
    rival = OTRO[q]
    if "subir" in acc and p >= 0.62 and rng.random() < 0.7:
        return "subir"
    if "subir" in acc and p < 0.25 and rng.random() < 0.04:
        return "subir"                  # mentira
    ev_quiero = p * propuesto - (1 - p) * propuesto
    if pts[rival] + propuesto >= meta:
        ev_quiero -= (1 - p) * propuesto      # perder es perder el partido
    if pts[rival] + m.nivel >= meta:
        return "quiero"                 # no querer ya es perder: jugarla
    ev_no = -m.nivel
    return "quiero" if ev_quiero + rng.uniform(-0.5, 0.5) >= ev_no else "no_quiero"


def decidir_cpu(m, rng=random, q="C"):
    """La jugada de la CPU sentada en `q`. `m` puede ser la ManoTruco o una ManoVista
    (desde la vista la CPU es "J"); solo se mira lo que ese asiento puede ver."""
    acc = m.acciones(q)
    if m.envido == "pendiente":
        return _responder_envido_cpu(m, rng, acc, q)
    if m.truco_pendiente:
        canto = _decidir_envido(m, rng, acc, q)     # el envido está primero
        if canto and _prob_envido(m, q) >= 0.62:
            return canto
        return _responder_truco_cpu(m, rng, acc, q)
    canto = _decidir_envido(m, rng, acc, q)
    if canto:
        return canto
    if "truco" in acc and not seria_falta_truco_al_cuatro(m, q):
        p = _prob_truco(m, q)
        r = rng.random()
        if (p >= 0.72 and r < 0.75) or (p >= 0.55 and r < 0.3) or (p < 0.3 and r < 0.06):
            return "truco"
    cartas = m.cartas[q]
    orden = sorted(range(len(cartas)), key=lambda i: cartas[i].poder)
    rival = m.bazas[-1].get(OTRO[q])
    if rival is not None:
        ganadoras = [i for i in orden if cartas[i].poder > rival.poder]
        i = ganadoras[0] if ganadoras else orden[0]
    else:
        i = orden[-1] if m.ronda == 1 else orden[0]
    return f"jugar:{i}"


# ==========================================
# JUGADORES Y MESA
# ==========================================
class Jugador:
    """Quien se sienta en un asiento. Todo lo que recibe ya viene relativo: el jugador
    siempre es "J" y el rival "C", en las vistas y en los eventos."""

    def empezar_mano(self, eventos, vista):
        """Se repartió: `eventos` son los primeros de la mano (el anuncio)."""

    def elegir(self, vista):
        """Le toca: devuelve una de `vista["acciones"]`."""
        raise NotImplementedError

    def antes_de_accion(self, quien, accion):
        """Una acción ya elegida y válida está por aplicarse (para pausar la mesa)."""

    def notificar(self, eventos, vista):
        """Lo que pasó con la última acción y cómo quedó la mesa."""

    def terminar_mano(self, vista):
        """La mano terminó (y quizá el partido: `vista["partida_terminada"]`)."""


class JugadorCPU(Jugador):
    """La IA. Decide solo con su vista: nunca ve las cartas del rival."""

    def __init__(self, rng=None):
        self.rng = rng if rng is not None else random.Random()

    def elegir(self, vista):
        return decidir_cpu(ManoVista(vista), self.rng, "J")


class Mesa:
    """Reparte, le pide la acción a quien le toca, la aplica y avisa a los dos.

    `jugadores` es {"J": Jugador, "C": Jugador}. El `rng` mezcla el mazo y nunca sale
    de la mesa."""

    def __init__(self, jugadores, meta=META, rng=None, puntos=(0, 0), mano="J"):
        self.jugadores = dict(jugadores)
        self.partida = Partida(meta)
        self.partida.puntos["J"], self.partida.puntos["C"] = puntos
        self.rng = rng if rng is not None else random.Random()
        self.mano_de = mano             # quién es mano en el próximo reparto
        self.m = None
        self.seq = 0                    # cuántas acciones se aplicaron en el partido

    def vista_para(self, asiento):
        v = self.m.vista_para(asiento)
        v["seq"] = self.seq
        return v

    def eventos_para(self, asiento, desde=0):
        return [e.relativo(asiento) for e in self.m.eventos[desde:]]

    def repartir(self):
        mazo = crear_mazo(self.rng)
        cj = [mazo.pop() for _ in range(3)]
        cc = [mazo.pop() for _ in range(3)]
        self.m = ManoTruco(self.partida, self.mano_de, cj, cc)
        self.m._ev("nueva_mano", mano=self.mano_de)
        for q, j in self.jugadores.items():
            j.empezar_mano(self.eventos_para(q), self.vista_para(q))

    def aplicar(self, q, a):
        m = self.m
        if a not in m.acciones(q):
            raise AccionInvalida(f"{q} no puede '{a}' ahora (válidas: {m.acciones(q)})")
        for p, j in self.jugadores.items():
            j.antes_de_accion(_rel(q, p), a)
        n = len(m.eventos)
        m.accion(q, a)
        self.seq += 1
        for p, j in self.jugadores.items():
            j.notificar(self.eventos_para(p, n), self.vista_para(p))

    def cerrar_mano(self):
        """La mano terminó: avisa a los dos y el próximo reparto lo es el otro."""
        for q, j in self.jugadores.items():
            j.terminar_mano(self.vista_para(q))
        self.mano_de = OTRO[self.mano_de]

    def jugar_mano(self):
        self.repartir()
        while not self.m.terminada:
            q = self.m.quien_actua()
            self.aplicar(q, self.jugadores[q].elegir(self.vista_para(q)))
        self.cerrar_mano()

    def jugar(self):
        while not self.partida.terminada():
            self.jugar_mano()
        return self.partida

    # estado de la mesa (sin jugadores ni rng), para guardar o pasar entre procesos
    def to_dict(self):
        return {"partida": self.partida.to_dict(), "mano_de": self.mano_de, "seq": self.seq,
                "m": self.m.to_dict() if self.m else None}

    @classmethod
    def from_dict(cls, d, jugadores, rng=None):
        p = Partida.from_dict(d["partida"])
        mesa = cls(jugadores, p.meta, rng, (p.puntos["J"], p.puntos["C"]), d["mano_de"])
        mesa.partida = p
        mesa.seq = d["seq"]
        mesa.m = ManoTruco.from_dict(d["m"], p) if d["m"] else None
        return mesa
