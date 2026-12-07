"""Truco argentino 1 vs CPU en la terminal (Python estándar, colores ANSI)."""
import os
import random
import re
import shutil
import sys
import textwrap
import threading
import time
import unicodedata

import anotador

try:
    import cartas_imagen
except ImportError:          # sin el módulo de imágenes: cartas de texto (ascii)
    cartas_imagen = None

# ==========================================
# COLORES ANSI Y ESTILOS DE TERMINAL
# ==========================================
RESET = "\033[0m"
BOLD = "\033[1m"

# Fondos
BG_FELT = "\033[48;5;22m"       # Verde paño oscuro
BG_HEADER = "\033[48;5;234m"    # Gris carbón

# Textos
FG_WHITE = "\033[38;5;255m"
FG_GOLD = "\033[38;5;220m"
FG_RED = "\033[38;5;203m"
FG_GREEN = "\033[38;5;84m"
FG_CYAN = "\033[38;5;51m"
FG_GRAY = "\033[38;5;250m"

# Cartas de texto (modo ascii)
BG_CARD = "\033[48;5;230m"      # Marfil / Crema naipe español
FG_MARCO = "\033[38;5;94m"      # Marco marrón de la carta
BG_ORO = "\033[48;5;178m"        # Marco dorado de las cartas bravas
FG_MARCO_BRAVA = "\033[38;5;52m"  # Líneas del marco bravo (granate oscuro)

# Colores por palo (todos con contraste >= 4.5:1 sobre el marfil 230)
COLOR_PALO = {
    "Espadas": "\033[38;5;19m",   # Azul cobalto (#0000af)
    "Bastos":  "\033[38;5;22m",   # Verde bosque (#005f00)
    "Oros":    "\033[38;5;130m",  # Ámbar oscuro (#af5f00)
    "Copas":   "\033[38;5;124m",  # Rojo carmesí (#af0000)
}

# ==========================================
# ANCHO VISIBLE (sin códigos ANSI)
# ==========================================
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def quitar_ansi(texto):
    return _ANSI_RE.sub("", texto)


def ancho_visible(texto):
    """Columnas que ocupa `texto` en la terminal, ignorando secuencias ANSI."""
    ancho = 0
    for ch in quitar_ansi(texto):
        if unicodedata.combining(ch):
            continue
        ancho += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return ancho


def rellenar(texto, ancho, alinear="izq"):
    """Rellena con espacios hasta `ancho` columnas visibles."""
    falta = max(0, ancho - ancho_visible(texto))
    if alinear == "centro":
        izq = falta // 2
        return " " * izq + texto + " " * (falta - izq)
    if alinear == "der":
        return " " * falta + texto
    return texto + " " * falta


def recortar(texto, ancho):
    """Recorta texto plano (sin ANSI) a `ancho` columnas, con '…' si sobra."""
    if ancho_visible(texto) <= ancho:
        return texto
    salida = ""
    for ch in texto:
        if ancho_visible(salida + ch) > ancho - 1:
            break
        salida += ch
    return salida + "…"


# ==========================================
# REGLAS Y BARAJA ESPAÑOLA (40 CARTAS)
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


# ==========================================
# CARTAS DE TEXTO (modo ascii, del tamaño que pida la mesa)
# ==========================================
ARTE_ANCHO = 15            # dibujo completo: entra en una carta de 17 x 11 o más
ARTE_ALTO = 7

# Símbolo chico (pip) de cada palo, 3 columnas.
PIP = {
    "Espadas": "+=>",   # empuñadura, hoja, punta
    "Bastos":  "o=O",   # mango fino y cabeza nudosa
    "Oros":    "(@)",   # moneda
    "Copas":   "\\_/",  # copa
}

# Columnas (dentro de las 15 interiores) donde empieza cada pip.
_COL = {"I": 2, "C": 6, "D": 10}

# Disposición de pips por número: fila del arte -> columnas ocupadas.
# Inspirada en la baraja española: dos columnas laterales y la central.
DISPOSICION = {
    2: {1: "C", 5: "C"},
    3: {0: "C", 3: "C", 6: "C"},
    4: {1: "ID", 5: "ID"},
    5: {0: "ID", 3: "C", 6: "ID"},
    6: {0: "ID", 3: "ID", 6: "ID"},
    7: {0: "ID", 2: "C", 4: "ID", 6: "ID"},
}

# Anchos (1): dibujos grandes y distintivos.
ANCHOS = {
    "Espadas": [
        "/\\",
        "/##\\",
        "|##|",
        "|##|",
        "o===####===o",
        "|##|",
        "(())",
    ],
    "Bastos": [
        ".-^^-.",
        "( o  o )",
        "\\ oo /",
        "|o |",
        "| o|",
        "|o |",
        "\\__/",
    ],
    "Oros": [
        ".-----.",
        ".'  ___  '.",
        "|  /   \\  |",
        "| | (@) | |",
        "|  \\___/  |",
        "'.       .'",
        "'-----'",
    ],
    "Copas": [
        ".---------.",
        "\\ ~~~~~~~ /",
        "\\       /",
        "'-._.-'",
        "| |",
        "_| |_",
        "[_____]",
    ],
}

# Figuras: sota (10), caballo (11), rey (12).
# Cada figura es un cuerpo de 9 columnas (filas 0-5) que extiende el brazo
# hacia la derecha y sostiene el objeto de su palo (5 columnas + 1 de margen). La fila 6
# lleva el nombre. El pip de la esquina nunca se repite dentro del dibujo.
CUERPOS = {
    10: (3, [                # (fila del brazo, líneas)
        "   .~~.  ",
        "  (o o)  ",
        "   \\-/   ",
        "  /|=|\\__",
        "   |=|   ",
        "   / \\   ",
    ]),
    11: (1, [
        "    (o)  ",
        "    /|\\__",
        "  _/_|_\\ ",
        " <o\\____)",
        "   || || ",
        "   ^^ ^^ ",
    ]),
    12: (3, [
        "  |\\/\\/| ",
        "  (o o)  ",
        "  \\|||/  ",
        "  /|=|\\__",
        "  || ||  ",
        "  /___\\  ",
    ]),
}
NOMBRE_FIGURA = {10: "SOTA", 11: "CABALLO", 12: "REY"}

# Objeto que sostiene cada figura: (fila por donde se agarra, líneas de 5 cols)
OBJETOS = {
    "Espadas": (3, ["  ^  ", "  |  ", "  |  ", "-=+=-", "  o  "]),
    "Bastos":  (3, [" .-. ", "(o o)", " \\o/ ", " |o| ", " | | ", " '-' "]),
    "Oros":    (1, [" .-. ", "( @ )", " '-' "]),
    "Copas":   (2, ["\\~~~/", " \\ / ", "  Y  ", " _|_ "]),
}

# Cartas bravas: llevan marco doble dorado.
BRAVAS = {(1, "Espadas"), (1, "Bastos"), (7, "Espadas"), (7, "Oros")}


def figura(numero, palo):
    fila_brazo, cuerpo = CUERPOS[numero]
    agarre, objeto = OBJETOS[palo]
    desde = min(max(0, fila_brazo - agarre), len(cuerpo) - len(objeto))
    filas = []
    for f, linea in enumerate(cuerpo):
        o = f - desde
        filas.append(linea + (objeto[o] if 0 <= o < len(objeto) else " " * 5) + " ")
    filas.append(NOMBRE_FIGURA[numero].center(ARTE_ANCHO))
    return filas


def _centrar_cada(lineas, ancho=ARTE_ANCHO):
    return [rellenar(l, ancho, "centro") for l in lineas]


def arte_carta(numero, palo):
    """Devuelve ARTE_ALTO líneas de exactamente ARTE_ANCHO columnas visibles."""
    pip = PIP[palo]
    if numero == 1:
        return _centrar_cada(ANCHOS[palo])
    if numero in CUERPOS:
        return figura(numero, palo)
    filas = []
    disposicion = DISPOSICION[numero]
    for f in range(ARTE_ALTO):
        fila = [" "] * ARTE_ANCHO
        for pos in disposicion.get(f, ""):
            c = _COL[pos]
            fila[c:c + len(pip)] = list(pip)
        filas.append("".join(fila))
    return filas


NOMBRE_CORTO = {1: "ANCHO", 10: "SOTA", 11: "CABALLO", 12: "REY"}


def _pips_medianos(numero, palo, ancho, alto):
    """Los pips de 2 a 7 repartidos en `alto` filas de `ancho` columnas, o None si no
    entran sin pisarse (hacen falta 11 columnas para tres pips separados)."""
    if ancho < 11 or alto < 4:
        return None
    pip = PIP[palo]
    x0 = (ancho - 11) // 2
    col = {"I": x0, "C": x0 + 4, "D": x0 + 8}
    disp = DISPOSICION[numero]
    filas_destino = {f: round(f * (alto - 1) / (ARTE_ALTO - 1)) for f in disp}
    if len(set(filas_destino.values())) != len(disp):
        return None
    filas = [[" "] * ancho for _ in range(alto)]
    for f, posiciones in disp.items():
        for pos in posiciones:
            c = col[pos]
            filas[filas_destino[f]][c:c + 3] = list(pip)
    return ["".join(f) for f in filas]


def _centro_carta(carta, ancho, alto):
    """Las `alto` filas del medio de una carta de texto, de `ancho` columnas."""
    if alto <= 0:
        return []
    if ancho >= ARTE_ANCHO and alto >= ARTE_ALTO:
        lineas = arte_carta(carta.numero, carta.palo)
    else:
        lineas = None
        if carta.numero in DISPOSICION:
            lineas = _pips_medianos(carta.numero, carta.palo, ancho, alto)
        if lineas is None:
            nombre = NOMBRE_CORTO.get(carta.numero, str(carta.numero))
            palo = carta.palo.upper()
            lineas = [PIP[carta.palo]] if alto < 2 else [PIP[carta.palo], nombre[:ancho]]
            if alto >= 3:
                lineas = [PIP[carta.palo], "", nombre if len(nombre) <= ancho else nombre[:ancho]]
            if alto >= 5 and len(palo) + 3 <= ancho:
                lineas.append("de " + palo if len(palo) + 3 <= ancho else palo)
    lineas = [rellenar(l, ancho, "centro") for l in lineas[:alto]]
    arriba = (alto - len(lineas)) // 2
    return [" " * ancho] * arriba + lineas + [" " * ancho] * (alto - len(lineas) - arriba)


def carta_texto(carta, cols, filas):
    """Carta dibujada con caracteres en `filas` líneas de `cols` columnas visibles:
    número y palo en las esquinas, dibujo o pips en el medio y marco dorado para las
    bravas. Es el modo ascii y también lo que se ve sin terminal gráfica (sin TTY)."""
    cols, filas = max(cols, 4), max(filas, 3)
    interior = cols - 2
    marco, v, h = BG_CARD + FG_MARCO, "│", "─"
    esquinas = "┌┐└┘"
    if (carta.numero, carta.palo) in BRAVAS:
        marco, v, h = BG_ORO + FG_MARCO_BRAVA + BOLD, "║", "═"
        esquinas = "╔╗╚╝"
    tinta = BG_CARD + COLOR_PALO[carta.palo] + BOLD
    num = str(carta.numero)
    pip = PIP[carta.palo] if interior >= len(num) + 6 else carta.palo[0]
    margen = 1 if interior >= len(num) + len(pip) + 3 else 0
    hueco = max(0, interior - len(num) - len(pip) - 2 * margen)
    sup = (" " * margen + num + " " * hueco + pip)[:interior].ljust(interior)
    inf = (pip + " " * hueco + num + " " * margen).rjust(interior)[-interior:]
    medio = [sup] + _centro_carta(carta, interior, filas - 4) + [inf] if filas >= 4 else [sup]
    lineas = [f"{marco}{esquinas[0]}{h * interior}{esquinas[1]}{RESET}"]
    for texto in medio:
        lineas.append(f"{marco}{v}{RESET}{tinta}{rellenar(texto, interior)}{RESET}{marco}{v}{RESET}")
    lineas.append(f"{marco}{esquinas[2]}{h * interior}{esquinas[3]}{RESET}")
    return lineas


# ==========================================
# LÓGICA DEL JUEGO
# ==========================================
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

    rondas: lista con "J" (jugador), "C" (CPU) o "P" (parda) por ronda jugada.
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
# ESTADO Y DIBUJO DEL TABLERO (MESA 2x3 + SKIN ILUSTRADO)
# ==========================================
ANCHO_MAX = 96
ANCHO_MIN = 66
META = 30            # partida por defecto: 15 malas y 15 buenas (--a 15 para la corta)
NOMBRES_APUESTA = {1: "1 pt (Simple)", 2: "2 pts (TRUCO)", 3: "3 pts (RETRUCO)", 4: "4 pts (VALE 4)"}

FG_ORO = "\033[38;5;220m"
BG_ORO_BARRA = "\033[48;5;178m"
FG_TINTA = "\033[38;5;16m"
MODOS_CARTAS = ["kitty", "sixel", "bloques", "ascii"]
LABEL_MESA = 5               # columnas para la etiqueta de fila ("MESA" / "CPU" / "VOS")
ASPECTO_DEFECTO = 17 / 8     # proporción alto/ancho de celda cuando no hay motor gráfico
ASPECTO_CARTA_DEFECTO = cartas_imagen.ASPECTO_CARTA if cartas_imagen is not None else 1.58


class Estado:
    def __init__(self):
        self.pts_jug = 0
        self.pts_cpu = 0
        self.meta = META
        self.prev_jug = None         # puntos antes de lo recién sumado (se resalta)
        self.prev_cpu = None
        self.es_mano = True          # True: el jugador es mano
        self.num_ronda = 1
        self.rondas = []
        self.nivel_truco = 1
        self.envido_jug = 0
        self.mano_cpu = []
        self.mano_jug = []
        self.mesa_cpu = [None, None, None]   # 3 lugares (rondas 1, 2, 3) fila superior
        self.mesa_jug = [None, None, None]   # 3 lugares (rondas 1, 2, 3) fila inferior
        self.mensaje = ""
        self.cantado = ""            # canto esperando respuesta (ej. "¿RETRUCO?")
        self.ganador_ronda = None    # "J", "C" o "P" cuando la mesa acaba de cerrar una ronda
        self.cartel = ""             # aviso grande de fin de mano / partido


def _fila(contenido, bg, ancho, alinear="izq", fg=""):
    """Una fila de pantalla de `ancho` columnas exactas con fondo `bg`."""
    contenido = contenido.replace(RESET, RESET + bg + fg)
    return f"{bg}{fg}{rellenar(contenido, ancho, alinear)}{RESET}"


def _fila_titulo(st, ancho):
    mano_txt = "VOS" if st.es_mano else "CPU"
    header = (f" TRUCO ARGENTINO │ VOS: {st.pts_jug}/{st.meta} │ CPU: {st.pts_cpu}/{st.meta}"
              f" │ MANO: {mano_txt} │ {NOMBRES_APUESTA[st.nivel_truco]}"
              + (f" │ {st.cantado}" if st.cantado else "") + " ")
    if ancho_visible(header) > ancho:
        header = header.replace(" TRUCO ARGENTINO │", "", 1)   # que el canto se lea entero
    return _fila(recortar(header, ancho), BG_HEADER, ancho, "centro", FG_GOLD + BOLD)


def _fila_rondas_y_cpu(st, ancho):
    """Barra compacta de rondas y cartas restantes de la CPU, ajustada a `ancho`."""
    badges = []
    badges_cortos = []
    for i in range(3):
        if i < len(st.rondas):
            r = st.rondas[i]
            if r == "J":
                badges.append(f"{FG_GREEN}[R{i+1}: VOS]")
                badges_cortos.append(f"{FG_GREEN}[{i+1}:V]")
            elif r == "C":
                badges.append(f"{FG_RED}[R{i+1}: CPU]")
                badges_cortos.append(f"{FG_RED}[{i+1}:C]")
            else:
                badges.append(f"{FG_GOLD}[R{i+1}: PARDA]")
                badges_cortos.append(f"{FG_GOLD}[{i+1}:P]")
        else:
            badges.append(f"{FG_GRAY}[R{i+1}: ---]")
            badges_cortos.append(f"{FG_GRAY}[{i+1}:-]")
    n_cpu = len(st.mano_cpu)
    fichas = " ".join(["▪"] * n_cpu) if n_cpu else "—"
    largo = f"  Ronda {st.num_ronda}/3 │ " + " ".join(badges) + f" {FG_WHITE}│ {FG_CYAN}{BOLD}CPU: {fichas}{RESET}"
    if ancho_visible(largo) <= ancho:
        return _fila(largo, BG_FELT, ancho, "izq", FG_WHITE)
    corto = f" R{st.num_ronda}/3 │ " + " ".join(badges_cortos) + f" {FG_WHITE}│ {FG_CYAN}{BOLD}CPU:{n_cpu}{RESET}"
    return _fila(corto, BG_FELT, ancho, "izq", FG_WHITE)


def _filas_pie(st, pie, ancho):
    """Barra de eventos (2 líneas) y pie de acciones."""
    envuelto = textwrap.wrap(st.mensaje, ancho - 2)
    msg = ((envuelto or [""]) + [""])[:2]
    if len(envuelto) > 2:
        msg[1] = recortar(msg[1] + " ...", ancho - 2)
    abajo = [_fila(" " + m, BG_HEADER, ancho, "izq", FG_WHITE + BOLD) for m in msg]
    abajo.append(_fila(" " + recortar(pie, ancho - 2), BG_HEADER, ancho, "izq", FG_CYAN + BOLD))
    return abajo


def _anotado(st):
    """(puntos, previos) de (vos, cpu) para el anotador."""
    pts = (st.pts_jug, st.pts_cpu)
    previos = tuple(p if a is None else a for p, a in zip(pts, (st.prev_jug, st.prev_cpu)))
    return pts, previos


def _tira_anotador(st, ancho):
    pts, previos = _anotado(st)
    return anotador.tira(pts, previos, st.meta, ancho)


def _componer(ancho, piezas, fondo=BG_FELT):
    """Una fila: piezas [(columna, texto)] sobre el paño, sin superponerse."""
    salida = []
    x = 0
    for col, texto in sorted(piezas, key=lambda p: p[0]):
        if col > x:
            salida.append(fondo + " " * (col - x))
        salida.append(fondo + texto.replace(RESET, RESET + fondo))
        x = max(x, col) + ancho_visible(texto)
    if x < ancho:
        salida.append(fondo + " " * (ancho - x))
    return "".join(salida) + RESET


def _ranura(cols, filas, etiqueta=""):
    """Lugar vacío de la mesa 2x3: contorno punteado sutil con etiqueta centrada."""
    c = FG_GRAY
    interior = cols - 2
    sup = c + "╭" + "╌" * interior + "╮" + RESET
    inf = c + "╰" + "╌" * interior + "╯" + RESET
    medio = [c + "┆" + " " * interior + "┆" + RESET for _ in range(filas - 2)]
    if medio and etiqueta:
        txt = etiqueta if ancho_visible(etiqueta) <= interior else recortar(etiqueta, interior)
        medio[len(medio) // 2] = c + "┆" + txt.center(interior) + "┆" + RESET
    return [sup] + medio + [inf]


def _col_panel(ancho):
    return ancho - anotador.ANCHO - 1


def _filas_para(motor, cols):
    if motor is not None:
        return motor.filas_para(cols)
    return max(3, round(cols * ASPECTO_CARTA_DEFECTO / ASPECTO_DEFECTO))


def _sep_mesa(ancho_juego, w):
    """Separación horizontal entre las 3 columnas de la mesa, o None si no entra."""
    for sep in (4, 3, 2):
        if LABEL_MESA + 3 * w + 2 * sep <= ancho_juego:
            return sep
    return None


def medidas_tablero(motor, ancho_juego, alto):
    """(cols, filas) de la carta más grande que entra en la mesa 2x3 + tu mano."""
    for w in range(18, 5, -1):
        r = _filas_para(motor, w)
        if r < 4:
            continue
        if _sep_mesa(ancho_juego, w) is None:
            continue
        # 9 filas fijas (cabecera, rondas/CPU, títulos mesa, separador mesa, título mano,
        # etiquetas mano, 3 de pie) + 3 filas de cartas (CPU mesa, VOS mesa, tus cartas).
        if 9 + 3 * r <= alto:
            return w, r
    return None


def disposicion_tablero(motor, ancho, alto, meta):
    """(medidas, dónde va el anotador: "panel", "tira" o None), o (None, None).

    Se prefiere el panel al costado salvo que obligue a achicar las cartas más que la tira."""
    alto_panel_min = anotador.alto_minimo(meta) + 4
    lado = None
    ancho_juego_panel = _col_panel(ancho) - 1
    if alto >= alto_panel_min and ancho_juego_panel >= 30:
        lado = medidas_tablero(motor, ancho_juego_panel, alto)
    tira = medidas_tablero(motor, ancho, alto - 4)
    if lado and (not tira or lado[0] >= tira[0]):
        return lado, "panel"
    if tira:
        return tira, "tira"
    return medidas_tablero(motor, ancho, alto), None


def _etiqueta_ronda_mesa(resultado, ancho, reciente=False):
    """Indicador entre la fila CPU (arriba) y la fila VOS (abajo) para una ronda cerrada."""
    if resultado == "C":
        txt = "▲ GANA CPU" if ancho >= 10 else "▲ CPU"
        color = BG_ORO_BARRA + FG_TINTA + BOLD if reciente else FG_RED + BOLD
    elif resultado == "J":
        txt = "▼ GANA VOS" if ancho >= 10 else "▼ VOS"
        color = BG_ORO_BARRA + FG_TINTA + BOLD if reciente else FG_GREEN + BOLD
    else:
        txt = "= PARDA =" if ancho >= 9 else ("= PARDA" if ancho >= 7 else "PARDA")
        color = BG_ORO_BARRA + FG_TINTA + BOLD if reciente else FG_GOLD + BOLD
    return color + txt.center(ancho) + RESET


def armar_tablero(st, pie="", ancho=ANCHO_MAX, alto=45, motor=None):
    """Tablero unificado con mesa 2x3 (CPU arriba, VOS abajo, 3 rondas en columnas).

    Devuelve (líneas, imágenes, medidas) o None si la terminal es demasiado chica.
    imágenes: [(fila, columna, secuencia)] a escribir después del texto (kitty/sixel).
    Las cartas van como imagen (kitty, sixel), con cuartos de bloque (bloques) o dibujadas
    con caracteres (ascii, o sin motor); la mesa y el resto del tablero son iguales."""
    if ancho < ANCHO_MIN:
        return None
    ancho = min(ancho, ANCHO_MAX)
    medidas, lugar = disposicion_tablero(motor, ancho, alto, st.meta)
    if medidas is None:
        return None
    W, R = medidas
    col_panel = _col_panel(ancho)
    ancho_juego = col_panel - 1 if lugar == "panel" else ancho
    alto_disp = alto - (4 if lugar == "tira" else 0)
    hueco_mano = 1 if alto_disp >= 10 + 3 * R else 0

    filas = [_fila_titulo(st, ancho)]
    filas.append(_fila_rondas_y_cpu(st, ancho_juego))
    imagenes = []

    def carta_en(fila, col, carta, cols, rows):
        """Líneas de la caja de la carta. En kitty/sixel reserva el lugar y, si la imagen
        está lista, la coloca; en bloques y ascii la carta es el texto mismo."""
        if motor is None or motor.modo == "ascii":
            return carta_texto(carta, cols, rows)
        if motor.modo == "bloques":
            return motor.lineas_bloques(carta, cols, rows, COLOR_PALO[carta.palo])
        seq = motor.imagen(carta, cols, rows)
        if seq:
            imagenes.append((fila, col, seq))
        return [" " * cols] * rows

    # --- Mesa 2x3: 2 filas (CPU arriba, VOS abajo) x 3 columnas (1ª, 2ª, 3ª ronda) ---
    sep_mesa = _sep_mesa(ancho_juego, W)
    ancho_mesa = LABEL_MESA + 3 * W + 2 * sep_mesa
    x_mesa = (ancho_juego - ancho_mesa) // 2
    cols_x = [x_mesa + LABEL_MESA + i * (W + sep_mesa) for i in range(3)]

    encabezados = [(x_mesa, FG_GOLD + BOLD + "MESA".ljust(LABEL_MESA) + RESET)]
    for i in range(3):
        titulo_col = f"{i + 1}ª RONDA" if W >= 8 else f"{i + 1}ª"
        activa = (i + 1 == st.num_ronda) and (i >= len(st.rondas))
        color_col = FG_GOLD + BOLD if activa else (FG_WHITE if i < len(st.rondas) else FG_GRAY)
        encabezados.append((cols_x[i], color_col + titulo_col.center(W) + RESET))
    filas.append(_componer(ancho_juego, encabezados))

    mesa_cpu = list(st.mesa_cpu) if isinstance(st.mesa_cpu, (list, tuple)) else [st.mesa_cpu, None, None]
    mesa_jug = list(st.mesa_jug) if isinstance(st.mesa_jug, (list, tuple)) else [st.mesa_jug, None, None]
    mesa_cpu = (mesa_cpu + [None, None, None])[:3]
    mesa_jug = (mesa_jug + [None, None, None])[:3]

    # Fila superior: CPU
    f_cpu = len(filas)
    cajas_cpu = []
    for i in range(3):
        carta = mesa_cpu[i]
        if carta is not None:
            cajas_cpu.append((cols_x[i], carta_en(f_cpu, cols_x[i], carta, W, R)))
        else:
            etq = f"CPU {i + 1}ª" if W - 2 >= 6 else f"{i + 1}ª"
            cajas_cpu.append((cols_x[i], _ranura(W, R, etq)))
    for fila_rel in range(R):
        piezas = [(c, l[fila_rel]) for c, l in cajas_cpu]
        if fila_rel == R // 2:
            piezas.append((x_mesa, FG_CYAN + BOLD + "CPU".center(LABEL_MESA - 1) + " " + RESET))
        filas.append(_componer(ancho_juego, piezas))

    # Franja intermedia entre CPU y VOS: ganador de cada ronda o indicador en juego
    inter = []
    for i in range(3):
        if i < len(st.rondas):
            reciente = st.ganador_ronda is not None and i == len(st.rondas) - 1
            inter.append((cols_x[i], _etiqueta_ronda_mesa(st.rondas[i], W, reciente=reciente)))
        elif (mesa_cpu[i] is not None) != (mesa_jug[i] is not None):
            inter.append((cols_x[i], FG_GRAY + "vs".center(W) + RESET))
    filas.append(_componer(ancho_juego, inter))

    # Fila inferior: VOS
    f_vos = len(filas)
    cajas_vos = []
    for i in range(3):
        carta = mesa_jug[i]
        if carta is not None:
            cajas_vos.append((cols_x[i], carta_en(f_vos, cols_x[i], carta, W, R)))
        else:
            etq = f"VOS {i + 1}ª" if W - 2 >= 6 else f"{i + 1}ª"
            cajas_vos.append((cols_x[i], _ranura(W, R, etq)))
    for fila_rel in range(R):
        piezas = [(c, l[fila_rel]) for c, l in cajas_vos]
        if fila_rel == R // 2:
            piezas.append((x_mesa, FG_GREEN + BOLD + "VOS".center(LABEL_MESA - 1) + " " + RESET))
        filas.append(_componer(ancho_juego, piezas))

    if hueco_mano:
        filas.append(_fila("", BG_FELT, ancho_juego))

    # --- Tu mano ---
    filas.append(_fila(f"TUS CARTAS  (Envido: {st.envido_jug} pts)", BG_FELT, ancho_juego, "centro",
                       FG_WHITE + BOLD))
    n = len(st.mano_jug)
    sep_mano = min(10, max(2, (ancho_juego - n * W) // (n + 1))) if n > 0 else 4
    ancho_mano = n * W + max(0, n - 1) * sep_mano
    x0 = (ancho_juego - ancho_mano) // 2
    f_mano = len(filas)
    cajas_mano = [(x0 + i * (W + sep_mano), carta_en(f_mano, x0 + i * (W + sep_mano), c, W, R))
                  for i, c in enumerate(st.mano_jug)]
    filas += [_componer(ancho_juego, [(c, l[i]) for c, l in cajas_mano]) for i in range(R)]
    if not st.mano_jug and st.cartel:
        texto = f"  {st.cartel}  "
        if ancho_visible(texto) > ancho_juego:
            texto = recortar(texto, ancho_juego)
        filas[f_mano + R // 2] = _componer(ancho_juego, [
            ((ancho_juego - ancho_visible(texto)) // 2,
             BG_ORO_BARRA + FG_TINTA + BOLD + texto + RESET)])
    if n == 1:
        etq_w = min(max(W + 10, 24), ancho_juego)
        col_etq = max(0, min(ancho_juego - etq_w, x0 + (W - etq_w) // 2))
        etiquetas = [(col_etq,
                      FG_GOLD + BOLD + recortar(f"[1] {st.mano_jug[0].nombre_corto()}", etq_w).center(etq_w) + RESET)]
    elif n > 1:
        margen_der = ancho_juego - (x0 + ancho_mano)
        extra_lado = max(0, min(sep_mano // 2, x0, margen_der))
        etq_w = W + 2 * extra_lado
        max_txt = max(1, etq_w - 1)
        etiquetas = [
            (x0 + i * (W + sep_mano) - extra_lado,
             FG_GOLD + BOLD + recortar(f"[{i + 1}] {c.nombre_corto()}", max_txt).center(etq_w) + RESET)
            for i, c in enumerate(st.mano_jug)]
    else:
        etiquetas = []
    filas.append(_componer(ancho_juego, etiquetas))

    # --- Anotador lateral (panel) ---
    if lugar == "panel":
        pts, previos = _anotado(st)
        faltan = anotador.alto_minimo(st.meta) - (len(filas) - 1)
        if faltan > 0:
            filas += [_fila("", BG_FELT, ancho_juego)] * faltan
        panel, palitos = anotador.panel(
            pts, previos, st.meta, len(filas) - 1,
            (lambda e: motor.palitos(e, anotador.SLOT, anotador.ALTO_CUADRADO)) if motor is not None else None)
        for i in range(1, len(filas)):
            if i - 1 < len(panel):
                filas[i] = filas[i] + BG_FELT + " " + RESET + panel[i - 1] + BG_FELT + " " + RESET
            else:
                filas[i] = filas[i] + BG_FELT + " " * (ancho - ancho_juego) + RESET
        imagenes += [(f + 1, c + col_panel, seq) for f, c, seq in palitos]

    filas += _filas_pie(st, pie, ancho)
    if lugar == "tira":
        tira = _tira_anotador(st, ancho)
        filas[1:1] = tira
        imagenes = [(f + len(tira), c, seq) for f, c, seq in imagenes]
    return filas, imagenes, medidas


def pantalla_chica(cols, filas, motor=None):
    alto_min = _alto_minimo(motor)[1]
    texto = [
        "La terminal es demasiado chica para el tablero.",
        f"Actual: {cols}x{filas}.  Mínimo: {ANCHO_MIN}x{alto_min}  (ideal {ANCHO_MAX}x38).",
        "Agrandá la ventana y tocá una tecla.",
    ]
    ancho = max(10, min(cols, 64))
    return [recortar(t, ancho) for t in texto]


def _alto_minimo(motor=None):
    st = Estado()
    st.mano_cpu = [None] * 3
    st.mano_jug = [Carta(1, "Espadas")] * 3
    for alto in range(10, 80):
        if armar_tablero(st, "", ANCHO_MAX, alto, motor):
            return ANCHO_MIN, alto
    return ANCHO_MIN, 80


ALTO_MINIMO = _alto_minimo()


# ==========================================
# TERMINAL: frames de una sola escritura y teclas sin Enter
# ==========================================
class FinEntrada(Exception):
    """stdin se terminó (modo no interactivo)."""


REDIBUJAR = "\x00REDIBUJAR"   # "tecla" especial: la terminal cambió de tamaño


def _entero_env(nombre):
    try:
        return max(0, int(os.environ.get(nombre, 0)))
    except ValueError:
        return 0


def abrir_salida_tty(entrada=None, salida=None, forzar=False, ruta="/dev/tty"):
    """La terminal abierta para escribir, si hay que dibujar ahí en vez de en stdout; si no, None.

    Algunos hooks del shell capturan la salida de cada comando (`exec > >(tee ...)`): stdin
    sigue siendo la terminal pero stdout es un pipe. En ese caso (stdin TTY y stdout no) se
    dibuja en /dev/tty. TRUCO_SALIDA_TTY=1 lo fuerza (como --salida-tty) y =0 lo desactiva.
    En Windows no se hace nada."""
    entrada = entrada or sys.stdin
    salida = salida or sys.stdout
    pedido = os.environ.get("TRUCO_SALIDA_TTY", "")
    if os.name == "nt" or (pedido == "0" and not forzar):
        return None
    if not (forzar or pedido == "1"):
        try:
            if not entrada.isatty() or salida.isatty():
                return None
        except (AttributeError, ValueError):
            return None
    try:
        return open(ruta, "w", encoding="utf-8", errors="replace")
    except OSError:             # sin terminal de control
        return None


_WIN_STD_OUTPUT_HANDLE = -11
_WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
_WIN_KERNEL32 = None


def _kernel32_terminal_windows():
    global _WIN_KERNEL32
    if _WIN_KERNEL32 is None:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.argtypes = [wintypes.DWORD]
        k32.GetStdHandle.restype = wintypes.HANDLE
        k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetConsoleMode.restype = wintypes.BOOL
        k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.SetConsoleMode.restype = wintypes.BOOL
        _WIN_KERNEL32 = k32
    return _WIN_KERNEL32


class Terminal:
    def __init__(self, entrada=None, salida=None):
        self.entrada = entrada or sys.stdin
        self.salida = salida or sys.stdout
        try:
            self.interactiva = self.entrada.isatty() and self.salida.isatty()
        except (AttributeError, ValueError):
            self.interactiva = False
        self._termios_prev = None
        self._activa = False
        self._aviso_r = self._aviso_w = None   # self-pipe para SIGWINCH
        self._sigwinch_prev = None
        self._despertar_ev = threading.Event()
        self._vt_ok = False
        self._win_out_handle = None
        self._win_out_mode_prev = None
        self._ultimo_tamano = None
        self.al_salir = ""                     # se escribe antes de dejar la pantalla alternativa

    def _habilitar_vt_windows(self):
        """Habilita secuencias VT en STD_OUTPUT_HANDLE y guarda el modo previo."""
        import ctypes
        from ctypes import wintypes

        try:
            k32 = _kernel32_terminal_windows()
            handle = k32.GetStdHandle(wintypes.DWORD(_WIN_STD_OUTPUT_HANDLE))
            invalid = ctypes.c_void_p(-1).value
            if not handle or handle == invalid:
                return False
            modo = wintypes.DWORD(0)
            if not k32.GetConsoleMode(handle, ctypes.byref(modo)):
                return False
            self._win_out_handle = handle
            self._win_out_mode_prev = modo.value
            if modo.value & _WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING:
                return True
            if k32.SetConsoleMode(handle, modo.value | _WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING):
                return True
            self._win_out_handle = None
            self._win_out_mode_prev = None
            return False
        except Exception:
            self._win_out_handle = None
            self._win_out_mode_prev = None
            return False

    def _restaurar_vt_windows(self):
        if self._win_out_handle is not None and self._win_out_mode_prev is not None:
            try:
                _kernel32_terminal_windows().SetConsoleMode(self._win_out_handle, self._win_out_mode_prev)
            except Exception:
                pass
        self._win_out_handle = None
        self._win_out_mode_prev = None
        self._vt_ok = False

    # --- ciclo de vida ---
    def __enter__(self):
        if self.interactiva:
            if os.name == "nt":
                self._vt_ok = self._habilitar_vt_windows()
                self._ultimo_tamano = self.tamano()
            else:
                try:
                    import termios
                    import tty
                    fd = self.entrada.fileno()
                    self._termios_prev = termios.tcgetattr(fd)
                    tty.setcbreak(fd)
                except Exception:
                    self._termios_prev = None
                self._instalar_sigwinch()
            self.salida.write("\033[?1049h\033[?25l\033[H\033[2J")
            self.salida.flush()
            self._activa = True
        return self

    def __exit__(self, *exc):
        self.restaurar()
        return False

    def _instalar_sigwinch(self):
        """Al cambiar el tamaño, despierta a leer_tecla() para redibujar."""
        import signal
        if not hasattr(signal, "SIGWINCH"):
            return
        try:
            self._aviso_r, self._aviso_w = os.pipe()
            os.set_blocking(self._aviso_r, False)
            os.set_blocking(self._aviso_w, False)

            def _al_redimensionar(signum, frame):
                try:
                    os.write(self._aviso_w, b"w")
                except OSError:
                    pass

            self._sigwinch_prev = signal.signal(signal.SIGWINCH, _al_redimensionar)
        except (OSError, ValueError):   # ValueError: no estamos en el hilo principal
            self._aviso_r = self._aviso_w = None

    def celda(self):
        """Píxeles por celda (ancho, alto) si la terminal los informa."""
        if self.interactiva and cartas_imagen is not None:
            try:
                return cartas_imagen.tamano_celda(self.salida.fileno())
            except (AttributeError, OSError, ValueError):
                return None
        return None

    def despertar(self):
        """Hace que leer_tecla() devuelva REDIBUJAR (desde otro hilo). Seguro sin TTY."""
        if os.name == "nt":
            self._despertar_ev.set()
            return
        if self._aviso_w is not None:
            try:
                os.write(self._aviso_w, b"d")
            except OSError:
                pass

    def restaurar(self):
        if self._sigwinch_prev is not None:
            import signal
            signal.signal(signal.SIGWINCH, self._sigwinch_prev)
            self._sigwinch_prev = None
        for fd in (self._aviso_r, self._aviso_w):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self._aviso_r = self._aviso_w = None
        if self._termios_prev is not None:
            import termios
            try:
                termios.tcsetattr(self.entrada.fileno(), termios.TCSADRAIN, self._termios_prev)
            except Exception:
                pass
            self._termios_prev = None
        if self._activa:
            self.salida.write(self.al_salir + RESET + "\033[2J\033[?25h\033[?1049l")
            self.salida.flush()
            self._activa = False
        self._restaurar_vt_windows()

    # --- dibujo ---
    def tamano(self):
        if not self.interactiva:
            return ANCHO_MAX, 45
        # el tamaño se le pregunta a la terminal donde se dibuja (TIOCGWINSZ sobre ese fd):
        # shutil.get_terminal_size mira stdout, que puede estar capturado
        try:
            real = os.get_terminal_size(self.salida.fileno())
        except (AttributeError, ValueError, OSError):
            real = shutil.get_terminal_size((ANCHO_MAX, 45))
        cols, filas = (_entero_env("COLUMNS") or real.columns, _entero_env("LINES") or real.lines)
        return cols or ANCHO_MAX, filas or 45

    def mostrar(self, lineas, antes="", despues=""):
        """Escribe el frame entero de una vez, en modo sincronizado (sin parpadeo):
        `antes` (borrados), cursor a home + texto + borrar resto, y `despues` (imágenes)."""
        if self.interactiva:
            frame = ("\033[?2026h" + antes + "\033[H" + "\033[K\n".join(lineas) + "\033[K\033[J"
                     + despues + "\033[?2026l")
        else:
            frame = "\n".join(lineas) + "\n"
        self.salida.write(frame)
        self.salida.flush()

    # --- teclado ---
    def _leer_tecla_windows(self):
        import msvcrt
        if self._ultimo_tamano is None:
            self._ultimo_tamano = self.tamano()
        while True:
            if self._despertar_ev.is_set():
                self._despertar_ev.clear()
                return REDIBUJAR
            actual = self.tamano()
            if actual != self._ultimo_tamano:
                self._ultimo_tamano = actual
                return REDIBUJAR
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):   # tecla especial: descartar el segundo código
                    if msvcrt.kbhit():
                        msvcrt.getwch()
                    return ""
                if ch == "\x1b":             # Esc o secuencia VT: drenar brevemente y descartar
                    ahora = time.monotonic()
                    limite = ahora + 0.025
                    tope = ahora + 0.10
                    while time.monotonic() < min(limite, tope):
                        if msvcrt.kbhit():
                            msvcrt.getwch()
                            limite = time.monotonic() + 0.01
                        else:
                            time.sleep(0.002)
                    return ""
                if ch == "\x03":
                    raise KeyboardInterrupt
                return "\n" if ch == "\r" else ch.upper()
            if self._despertar_ev.wait(timeout=0.04):
                self._despertar_ev.clear()
                return REDIBUJAR

    def leer_tecla(self):
        """Una tecla en mayúscula. Sin TTY lee una línea completa con input()."""
        if not self.interactiva:
            try:
                linea = self.entrada.readline()
            except EOFError:
                raise FinEntrada()
            if not linea:
                raise FinEntrada()
            linea = linea.strip().upper()
            return linea if linea else "\n"
        if os.name == "nt":
            return self._leer_tecla_windows()
        fd = self.entrada.fileno()
        if self._aviso_r is not None:
            import select
            listos, _, _ = select.select([fd, self._aviso_r], [], [])
            if self._aviso_r in listos:
                try:
                    while os.read(self._aviso_r, 64):
                        pass
                except (BlockingIOError, OSError):
                    pass
                return REDIBUJAR
        datos = os.read(fd, 32).decode("utf-8", "ignore")
        if not datos:
            raise FinEntrada()
        if datos.startswith("\x1b"):     # flechas y otras secuencias: ignorar
            return ""
        ch = datos[0]
        return "\n" if ch in ("\r", "\n") else ch.upper()


# ==========================================
# VOCES (reproduce archivos pregenerados sin bloquear el juego)
# ==========================================
# Problema conocido: con salidas de audio que tienen buffer grande (por ejemplo un
# sink de red de PulseAudio/PipeWire), cuando el
# reproductor termina se descarta lo que todavía no salió por los parlantes: los clips de
# menos de ~0,8 s no se oyen y los más largos pierden el final. Por eso cada tanda de
# cantos se reproduce como UN solo WAV con silencio al principio y una cola de silencio
# al final (TRUCO_VOZ_COLA segundos, 1.2 por defecto) que "empuja" el audio real.
CARPETA_VOCES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "voces")
CARPETA_DE = {"J": "vos", "C": "cpu"}
CARPETA_CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "truco")
LOG_VOCES = os.path.join(CARPETA_CACHE, "voces.log")


def _float_env(nombre, defecto):
    try:
        return max(0.0, float(os.environ.get(nombre, defecto)))
    except ValueError:
        return defecto


REPRODUCTORES = {
    "pw-play": ["pw-play"],
    "paplay": ["paplay"],
    "aplay": ["aplay", "-q"],
    "ffplay": ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error"],
    "mpv": ["mpv", "--no-video", "--really-quiet"],
    "afplay": ["afplay"],
}


def _buscar_reproductor(preferido=None):
    """Primer reproductor disponible como lista de argumentos, o None."""
    orden = ["pw-play", "paplay", "aplay", "ffplay", "mpv"]
    if sys.platform == "darwin":
        orden.insert(0, "afplay")
    if preferido:
        orden = [preferido]
    for nombre in orden:
        cmd = REPRODUCTORES.get(nombre, [nombre])
        if shutil.which(cmd[0]):
            return list(cmd)
    return None


def _leer_wav(ruta):
    import wave
    with wave.open(ruta, "rb") as w:
        return (w.getnchannels(), w.getsampwidth(), w.getframerate()), w.readframes(w.getnframes())


def armar_tanda(rutas, ruta_salida, silencio_ini=0.15, pausa=0.15, cola=1.2):
    """Une varios WAV (mismo formato) en uno, con silencios. Devuelve la duración del audio
    útil y la total, en segundos."""
    import wave
    params = None
    partes = []
    for r in rutas:
        p, datos = _leer_wav(r)
        if params is None:
            params = p
        elif p != params:
            continue            # formato distinto: no se mezcla (no debería pasar)
        partes.append(datos)
    if params is None:
        raise ValueError("sin audios")
    canales, ancho, tasa = params
    bloque = canales * ancho

    def silencio(seg):
        return b"\x00" * (int(tasa * seg) * bloque)

    cuerpo = silencio(pausa).join(partes)
    with wave.open(ruta_salida, "wb") as w:
        w.setnchannels(canales)
        w.setsampwidth(ancho)
        w.setframerate(tasa)
        w.writeframes(silencio(silencio_ini) + cuerpo + silencio(cola))
    util = len(cuerpo) / (bloque * tasa)
    return util, util + silencio_ini + cola


_WINSOUND_LOCK = threading.Lock()


def _popen_audio_kwargs():
    """Opciones de aislamiento de proceso para reproductores externos."""
    import subprocess
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _duracion_wav(ruta):
    import wave
    with wave.open(ruta, "rb") as w:
        tasa = w.getframerate()
        return (w.getnframes() / tasa) if tasa else 0.0


def _detener_winsound():
    try:
        import winsound
        winsound.PlaySound(None, 0)
    except (ImportError, RuntimeError):
        pass


class Voces:
    """Cola de cantos que suena en un hilo aparte: decir() vuelve al instante.

    Los cantos que llegan juntos (ej. "¡Envido!" "¡Quiero!" "Tengo 28." "Son buenas.")
    se reproducen en una sola tanda, en orden, sin pisarse.
    """

    MAX_EN_COLA = 8

    def __init__(self, carpeta=CARPETA_VOCES, activa=True, reproductor="auto",
                 cola=None, log=LOG_VOCES, registrar_todo=False):
        import queue
        self.carpeta = carpeta
        self.activa = activa
        self._windows = os.name == "nt" and reproductor in ("auto", "winsound")
        cola_defecto = 0.05 if self._windows else 1.2
        self.cola_silencio = _float_env("TRUCO_VOZ_COLA", cola_defecto) if cola is None else cola
        self.log = log
        self.registrar_todo = registrar_todo
        self._cola = queue.Queue()
        self._hilo = None
        self._proc = None
        self._ocupado = threading.Event()
        self.reproductor = None
        if not self._windows:
            if reproductor == "auto":
                self.reproductor = _buscar_reproductor()
            elif isinstance(reproductor, str):
                self.reproductor = _buscar_reproductor(reproductor)
            else:
                self.reproductor = reproductor

    @property
    def disponible(self):
        return self._windows or bool(self.reproductor)

    @property
    def ocupado(self):
        return self._ocupado.is_set()

    @property
    def nombre_reproductor(self):
        if self._windows:
            return "winsound"
        return " ".join(self.reproductor) if self.reproductor else "(ninguno)"

    def ruta(self, quien, clave):
        return os.path.join(self.carpeta, CARPETA_DE.get(quien, "cpu"), clave + ".wav")

    # --- registro ---
    def anotar(self, texto):
        if not self.log:
            return
        try:
            os.makedirs(os.path.dirname(self.log), exist_ok=True)
            if os.path.exists(self.log) and os.path.getsize(self.log) > 256 * 1024:
                os.replace(self.log, self.log + ".1")
            import time
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + texto + "\n")
        except OSError:
            pass

    # --- API del juego ---
    def decir(self, quien, clave):
        if not (self.activa and self.disponible):
            return
        ruta = self.ruta(quien, clave)
        if not os.path.isfile(ruta):
            self.anotar(f"FALTA {ruta}")
            return
        if self._cola.qsize() >= self.MAX_EN_COLA:
            self.anotar(f"DESCARTADO (cola llena) {ruta}")
            return
        self._cola.put(ruta)
        if self._hilo is None:
            import threading
            self._hilo = threading.Thread(target=self._bucle, name="voces", daemon=True)
            self._hilo.start()

    def alternar(self):
        self.activa = not self.activa
        if not self.activa:
            self.callar()
        return self.activa

    def callar(self):
        import queue
        try:
            while True:
                self._cola.get_nowait()
        except queue.Empty:
            pass
        if self._windows:
            _detener_winsound()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def esperar(self, maximo=5.0):
        """Espera (como mucho `maximo` s) a que terminen de sonar los cantos pendientes."""
        import time
        fin = time.monotonic() + maximo
        while time.monotonic() < fin and (not self._cola.empty() or self._ocupado.is_set()):
            time.sleep(0.05)

    # --- reproducción ---
    def reproducir(self, rutas):
        """Reproduce `rutas` como una tanda y espera a que termine.

        Devuelve (código, mensaje de error, duración útil, duración total)."""
        import subprocess
        import tempfile
        os.makedirs(CARPETA_CACHE, exist_ok=True)
        fd, tanda = tempfile.mkstemp(prefix="tanda-", suffix=".wav", dir=CARPETA_CACHE)
        os.close(fd)
        try:
            util, total = armar_tanda(rutas, tanda, cola=self.cola_silencio)
            if self._windows:
                import winsound
                with _WINSOUND_LOCK:
                    winsound.PlaySound(tanda, winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                return 0, "", util, total
            self._proc = subprocess.Popen(
                self.reproductor + [tanda], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                **_popen_audio_kwargs())       # fuera del grupo de la terminal: sin SIGINT/SIGWINCH
            _, err = self._proc.communicate()
            return self._proc.returncode, err.decode("utf-8", "replace").strip(), util, total
        finally:
            self._proc = None
            try:
                os.unlink(tanda)
            except OSError:
                pass

    def _bucle(self):
        import queue
        while True:
            rutas = [self._cola.get()]
            self._ocupado.set()
            try:
                while True:                    # juntar lo que llegó en la misma jugada
                    try:
                        rutas.append(self._cola.get(timeout=0.06))
                    except queue.Empty:
                        break
                if not self.activa:
                    continue
                nombres = ", ".join(os.path.relpath(r, self.carpeta) for r in rutas)
                try:
                    rc, err, util, total = self.reproducir(rutas)
                except Exception as e:     # noqa: BLE001 - el audio nunca rompe el juego
                    self.anotar(f"ERROR {type(e).__name__}: {e} [{nombres}]")
                    continue
                if rc not in (0, None) and rc >= 0:
                    self.anotar(f"ERROR {self.nombre_reproductor} rc={rc} [{nombres}] {err}")
                elif self.registrar_todo:
                    self.anotar(f"ok {self.nombre_reproductor} rc={rc} [{nombres}] "
                                f"{util:.2f}s de voz + {total - util:.2f}s de silencio")
            finally:
                self._ocupado.clear()


# ==========================================
# EFECTOS DE NAIPES (deslices y reparto)
# ==========================================
# Van por un canal aparte de las voces: cada efecto lanza su propio reproductor en un hilo,
# así suena justo cuando aparece la carta, sin esperar la tanda de cantos ni cortarla (el
# servidor de audio mezcla los dos). Llevan la misma cola de silencio que las voces.
CARPETA_EFECTOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "efectos")
# --desliz: "combinado" es roce corto (real3) y enseguida apoyo amortiguado (real2), como una
# carta que se desliza y se asienta; "alterna" usa uno u otro en cartas sucesivas; además,
# cada grabación sola (real1 arrastre, real2, real3) y el sintético de respaldo (B).
ESTILOS_DESLIZ = ("combinado", "alterna", "real1", "real2", "real3", "B")
ESTILO_DEFECTO = "combinado"
SEPARACION_GESTO = 0.085    # s entre el pico del roce y el del apoyo: un solo gesto
ENTRE_CARTAS = 0.35         # s mínimos entre dos cartas, aunque se juegue muy rápido
PAUSA_CARTA = 0.55      # entre una carta y la siguiente de la CPU, para verlas llegar
PAUSA_REPARTO = 0.95    # después de repartir, antes de que la CPU juegue


def variantes_desliz(estilo):
    """Los sonidos de un estilo. "a+b" es un gesto: `a` y `b` mezclados al reproducir."""
    if estilo == "combinado":
        return tuple(f"{r}+{a}" for r, a in zip(variantes_desliz("real3"), variantes_desliz("real2")))
    if estilo == "alterna":
        return variantes_desliz("real3") + variantes_desliz("real2")
    return tuple(f"desliz_{estilo}_{i}" for i in range(1, 4 if estilo == "B" else 5))


def nombre_reparto(estilo):
    return "reparto_B" if estilo == "B" else "reparto_real"


def armar_gesto(roce, apoyo, salida, separacion=SEPARACION_GESTO):
    """Mezcla en un WAV el roce y, `separacion` s después (de pico a pico), el apoyo.

    Del apoyo se saltea lo anterior a su golpe (cada toma lo tiene en un momento distinto y
    sonaría como un tercer toque), con un fundido corto para que no haga clic."""
    import array
    import wave
    partes = []
    for ruta in (roce, apoyo):
        params, datos = _leer_wav(ruta)
        if params[:2] != (1, 2):
            raise ValueError(f"se esperaba WAV mono de 16 bits: {ruta}")
        x = array.array("h", datos)
        if sys.byteorder == "big":
            x.byteswap()
        partes.append((params[2], x))
    (tasa, a), (tasa_b, b) = partes
    if tasa != tasa_b:
        raise ValueError("el roce y el apoyo tienen distinta frecuencia de muestreo")
    pico = lambda x: max(range(len(x)), key=lambda i: abs(x[i]))  # noqa: E731
    b = b[max(0, pico(b) - int(tasa * 0.015)):]
    rampa = min(len(b), int(tasa * 0.010))
    for i in range(rampa):
        b[i] = int(b[i] * i / rampa)
    desde = max(0, pico(a) + int(tasa * separacion) - pico(b))
    y = array.array("h", a)
    y.extend([0] * max(0, desde + len(b) - len(y)))
    for i, v in enumerate(b):
        y[desde + i] = max(-32768, min(32767, y[desde + i] + v))
    if sys.byteorder == "big":
        y.byteswap()
    with wave.open(salida, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(tasa)
        w.writeframes(y.tobytes())


class Efectos:
    """Sonidos cortos de cartas. desliz() y repartir() vuelven al instante."""

    MAX_A_LA_VEZ = 6

    def __init__(self, voces, activos=True, carpeta=CARPETA_EFECTOS, rng=None,
                 estilo=ESTILO_DEFECTO):
        self.estilo = estilo
        self.variantes = variantes_desliz(estilo)
        self.reparto = nombre_reparto(estilo)
        self.voces = voces              # de acá salen el reproductor, la cola y el log
        self.activos = activos
        self.deshabilitados = not activos       # --sin-efectos: [V] no los vuelve a prender
        self.carpeta = carpeta
        self._rng = rng or random.Random()      # propio: no altera el mazo con --semilla
        self._ultimos = {}              # última variante usada de cada grabación
        self._cartas = 0
        self._hilos = []
        self._procs = set()

    def ruta(self, nombre):
        return os.path.join(self.carpeta, nombre + ".wav")

    def _al_azar(self, estilo):
        """Una variante de `estilo` al azar, distinta de la anterior."""
        previa = self._ultimos.get(estilo)
        self._ultimos[estilo] = self._rng.choice([d for d in variantes_desliz(estilo) if d != previa])
        return self._ultimos[estilo]

    def elegir(self):
        """El sonido de la próxima carta."""
        self._cartas += 1
        if self.estilo == "combinado":
            return self._al_azar("real3") + "+" + self._al_azar("real2")
        if self.estilo == "alterna":
            return self._al_azar("real3" if self._cartas % 2 else "real2")
        return self._al_azar(self.estilo)

    def desliz(self):
        if self.activos:
            self.sonar(self.elegir())

    def repartir(self):
        if self.activos:
            self.sonar(self.reparto)

    def sonar(self, nombre):
        import threading
        v = self.voces
        rutas = [self.ruta(n) for n in nombre.split("+")]
        self._hilos = [h for h in self._hilos if h.is_alive()]
        if not v.disponible or len(self._hilos) >= self.MAX_A_LA_VEZ:
            return
        for ruta in rutas:
            if not os.path.isfile(ruta):
                v.anotar(f"FALTA {ruta}")
                return
        h = threading.Thread(target=self._tocar, args=(nombre,), name="efecto", daemon=True)
        self._hilos.append(h)
        h.start()

    def reproducir(self, nombre):
        """Reproduce `nombre` y espera. Devuelve lo mismo que Voces.reproducir()."""
        import subprocess
        import tempfile
        v = self.voces
        if v._windows and v.ocupado:        # winsound no mezcla: con un canto sonando se omite
            return 0, "", 0.0, 0.0
        os.makedirs(CARPETA_CACHE, exist_ok=True)
        temporales = []

        def temporal(prefijo):
            fd, ruta = tempfile.mkstemp(prefix=prefijo, suffix=".wav", dir=CARPETA_CACHE)
            os.close(fd)
            temporales.append(ruta)
            return ruta

        proc = None
        try:
            partes = [self.ruta(n) for n in nombre.split("+")]
            if len(partes) > 1:
                gesto = temporal("gesto-")
                armar_gesto(partes[0], partes[1], gesto)
                partes = [gesto]
            if v._windows:
                import winsound
                dur = _duracion_wav(partes[0])
                if not _WINSOUND_LOCK.acquire(blocking=False):
                    return 0, "", 0.0, 0.0
                try:
                    if v.ocupado:
                        return 0, "", 0.0, 0.0
                    winsound.PlaySound(partes[0], winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                finally:
                    _WINSOUND_LOCK.release()
                return 0, "", dur, dur
            tanda = temporal("efecto-")
            util, total = armar_tanda(partes, tanda, silencio_ini=0.03, cola=v.cola_silencio)
            proc = subprocess.Popen(
                v.reproductor + [tanda], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, **_popen_audio_kwargs())
            self._procs.add(proc)
            _, err = proc.communicate()
            return proc.returncode, err.decode("utf-8", "replace").strip(), util, total
        finally:
            self._procs.discard(proc)
            for ruta in temporales:
                try:
                    os.unlink(ruta)
                except OSError:
                    pass

    def _tocar(self, nombre):
        v = self.voces
        try:
            rc, err, _, _ = self.reproducir(nombre)
        except Exception as e:      # noqa: BLE001 - el audio nunca rompe el juego
            v.anotar(f"ERROR {type(e).__name__}: {e} [{nombre}]")
            return
        if rc not in (0, None) and rc >= 0:
            v.anotar(f"ERROR {v.nombre_reproductor} rc={rc} [{nombre}] {err}")

    def callar(self):
        if self.voces._windows:
            _detener_winsound()
        for proc in list(self._procs):
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass

    def esperar(self, maximo=3.0):
        fin = time.monotonic() + maximo
        for h in list(self._hilos):
            h.join(max(0.0, fin - time.monotonic()))


def rotar_sonido(voces, efectos):
    """La tecla [V]: todo -> solo efectos -> nada -> todo. Con --sin-efectos: voz sí / no."""
    if efectos is None or efectos.deshabilitados:
        voces.alternar()
    elif voces.activa:
        voces.alternar()            # solo efectos
        efectos.activos = True
    elif efectos.activos:
        efectos.activos = False     # nada
        efectos.callar()
    else:
        voces.alternar()            # todo
        efectos.activos = True


def nombre_sonido(voces, efectos):
    fx = efectos is not None and efectos.activos
    if voces.activa:
        return "todo" if fx else "voz"
    return "efectos" if fx else "nada"


def _salida_de_audio():
    """Descripción de la salida por defecto (PulseAudio/PipeWire), si se puede saber."""
    import subprocess
    if not shutil.which("pactl"):
        return ""
    try:
        sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True,
                              timeout=2).stdout.strip()
        modulos = subprocess.run(["pactl", "list", "short", "modules"], capture_output=True,
                                 text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    texto = f"salida por defecto: {sink or '?'}"
    for linea in modulos.splitlines():
        if "module-tunnel-sink" in linea and sink and sink in linea:
            texto += f"  (sink de red: {linea.split(None, 2)[-1].strip()})"
    return texto


def probar_voces(voces, todas=False, salida=sys.stdout, efectos=None):
    """--probar-voces: reproduce cada canto en orden, mostrando texto, archivo y reproductor,
    y al final los efectos de cartas."""
    import time
    claves = ["envido", "real_envido", "falta_envido", "truco", "retruco", "vale_cuatro",
              "quiero_retruco", "quiero_vale_cuatro", "quiero",
              "no_quiero", "mazo", "son_buenas", "tengo_28", "num_33", "tengo_7", "num_20"]
    if todas:
        claves = claves + [k for k in sorted(FRASES) if k not in claves]
    p = lambda t="": (salida.write(t + "\n"), salida.flush())  # noqa: E731
    p(f"{BOLD}Prueba de voces del truco{RESET}")
    p(f"  reproductor: {voces.nombre_reproductor}")
    p(f"  cola de silencio: {voces.cola_silencio:.2f} s (TRUCO_VOZ_COLA)")
    info = _salida_de_audio()
    if info:
        p(f"  {info}")
    if os.name != "nt":
        for var in ("XDG_RUNTIME_DIR", "PIPEWIRE_RUNTIME_DIR", "PULSE_SERVER"):
            p(f"  {var}={os.environ.get(var, '(no definida)')}")
    p(f"  log: {voces.log}")
    p()
    if not voces.disponible:
        if os.name == "nt":
            p(f"{FG_RED}No hay reproductor de audio (winsound, ffplay o mpv).{RESET}")
        else:
            p(f"{FG_RED}No hay reproductor de audio (pw-play, paplay, aplay, ffplay o mpv).{RESET}")
        voces.anotar("PRUEBA sin reproductor disponible")
        return 1
    voces.anotar(f"PRUEBA inicio: reproductor={voces.nombre_reproductor} cola={voces.cola_silencio}s {info}")
    fallos = 0
    total = len(claves) * 2
    n = 0
    for quien, carpeta in (("J", "vos"), ("C", "cpu")):
        for clave in claves:
            n += 1
            ruta = voces.ruta(quien, clave)
            rel = os.path.relpath(ruta, os.path.dirname(voces.carpeta))
            p(f"[{n:3}/{total}] {carpeta:3}  {FRASES.get(clave, '?'):32} {rel}")
            if not os.path.isfile(ruta):
                p(f"        {FG_RED}FALTA el archivo{RESET}")
                voces.anotar(f"PRUEBA FALTA {ruta}")
                fallos += 1
                continue
            t0 = time.monotonic()
            try:
                rc, err, util, dur = voces.reproducir([ruta])
            except Exception as e:  # noqa: BLE001
                rc, err, util, dur = -1, f"{type(e).__name__}: {e}", 0, 0
            tardo = time.monotonic() - t0
            ok = rc == 0
            fallos += not ok
            estado = f"{FG_GREEN}ok{RESET}" if ok else f"{FG_RED}FALLÓ rc={rc}{RESET}"
            p(f"        {estado}  voz {util:.2f}s, reproductor vivo {tardo:.2f}s"
              + (f"  {err}" if err else ""))
            voces.anotar(f"PRUEBA {'ok' if ok else 'ERROR'} {carpeta}/{clave}.wav rc={rc} "
                         f"voz={util:.2f}s vivo={tardo:.2f}s {err}")
    if efectos is not None:
        p()
        p("Efectos de cartas:")
        for nombre in efectos.variantes + (efectos.reparto,):
            total += 1
            try:
                rc, err, util, _ = efectos.reproducir(nombre)
            except Exception as e:  # noqa: BLE001
                rc, err, util = -1, f"{type(e).__name__}: {e}", 0
            fallos += rc != 0
            estado = f"{FG_GREEN}ok{RESET}" if rc == 0 else f"{FG_RED}FALLÓ rc={rc}{RESET}"
            p(f"  {nombre:30} {estado}  {util:.2f}s" + (f"  {err}" if err else ""))
            voces.anotar(f"PRUEBA {'ok' if rc == 0 else 'ERROR'} efectos/{nombre}.wav rc={rc} {err}")
    p()
    p(f"Listo: {total - fallos}/{total} sin error del reproductor. "
      "Si alguno no se oyó, o se oyó cortado, anotá su número.")
    p(f"Detalle en {voces.log}")
    return 1 if fallos else 0


class Interfaz:
    """Une el estado del juego con la terminal."""

    def __init__(self, terminal, estado, voces=None, motor=None, efectos=None):
        self.efectos = efectos
        self.t = terminal
        self.st = estado
        self.voces = voces
        self.motor = motor
        self._previo = None          # (cols, filas, modo, medidas) del frame anterior
        self._t_tecla = None
        self.vistos = None           # puntos que ya se mostraron antes de la última tecla
        self._log_medir = os.environ.get("TRUCO_MEDIR")

    def _anotar(self, texto):
        if self._log_medir:
            try:
                with open(self._log_medir, "a", encoding="utf-8") as f:
                    f.write(texto + "\n")
            except OSError:
                pass

    def dibujar(self, pie=""):
        t0 = time.perf_counter()
        pie_original = pie
        if self.vistos is None:
            self.vistos = (self.st.pts_jug, self.st.pts_cpu)
        self.st.prev_jug, self.st.prev_cpu = self.vistos
        extra = ""
        if self.voces is not None:
            estado = nombre_sonido(self.voces, self.efectos)
            if not self.voces.disponible:
                estado = "sin reproductor"
            extra = f"  [V] sonido {estado}"
        modo = self.motor.modo if self.motor else "ascii"
        cols, filas = self.t.tamano()
        if len(pie) + len(extra) > min(cols, ANCHO_MAX) - 2:
            # con muchos cantos disponibles no entra todo: la tecla de sonido corta
            extra = "  [V]" if self.voces is not None else ""
            if len(pie) + len(extra) > min(cols, ANCHO_MAX) - 2:
                extra = ""
        pie += extra
        if self.motor and self._previo is not None and (cols, filas, modo) != self._previo[:3]:
            # tras limpiar la pantalla algunas terminales (ghostty) descartan los datos de
            # las imágenes kitty: se vuelven a transmitir
            self.motor.kitty_olvidar()
        r = armar_tablero(self.st, pie, cols, filas, self.motor)
        if r:
            lineas, imagenes, medidas = r
        else:
            lineas, imagenes, medidas = None, [], None
        actual = (cols, filas, modo, medidas)
        if self.motor and self._previo and self._previo[:2] != (cols, filas):
            celda = None
            if getattr(self.motor, "_celda_por_vt", False):
                try:
                    celda = cartas_imagen.consultar_tamano_celda(
                        self.t.entrada.fileno(), self.t.salida, espera=0.1)
                except (AttributeError, OSError, ValueError):
                    celda = None
            else:
                celda = self.t.celda()          # el tamaño de letra pudo cambiar (zoom)
            if celda and celda != self.motor.celda:
                self.motor.celda = celda
                return self.dibujar(pie_original)
        # cambió el tamaño o las medidas: limpiar todo (sin restos de imágenes)
        antes = "\033[2J" if self._previo is not None and actual != self._previo else ""
        if self.motor:
            antes += self.motor.antes_de_dibujar()
            if medidas and (self._previo is None or self._previo[3] != medidas):
                W, R = medidas
                self.motor.precalentar(W, R, primero=self.st.mano_jug)
        self._previo = actual
        if lineas is None:
            self.t.mostrar(pantalla_chica(cols, filas, self.motor), antes)
            return False
        # centrar el tablero en la ventana
        ancho_t = ancho_visible(lineas[0]) if lineas else 0
        mx = max(0, (cols - ancho_t) // 2)
        my = max(0, (filas - len(lineas)) // 2)
        if mx:
            lineas = [f"\033[{mx}C" + l for l in lineas]
        lineas = [""] * my + lineas
        despues = "".join(f"\033[{f + 1 + my};{c + 1 + mx}H{seq}" for f, c, seq in imagenes)
        self.t.mostrar(lineas, antes, despues)
        ms = (time.perf_counter() - t0) * 1000
        if self._t_tecla is not None:
            self._anotar(f"jugada modo={modo} ms={(time.perf_counter() - self._t_tecla) * 1000:.1f} "
                         f"frame_ms={ms:.1f} imagenes={len(imagenes)} bytes={sum(len(x[2]) for x in imagenes)}")
            self._t_tecla = None
        else:
            self._anotar(f"frame modo={modo} ms={ms:.1f} imagenes={len(imagenes)}")
        return True

    def pedir(self, pie, validas=None):
        """Dibuja y espera una tecla de `validas` (None = cualquiera)."""
        while True:
            entra = self.dibujar(pie)
            tecla = self.t.leer_tecla()
            if tecla == REDIBUJAR or not entra:
                continue        # cambió el tamaño, llegó una imagen o la terminal es chica
            self._t_tecla = time.perf_counter()
            if tecla == "V" and self.voces is not None:
                rotar_sonido(self.voces, self.efectos)
                continue
            if validas is None or tecla in validas:
                # los puntos nuevos quedan resaltados hasta esta tecla
                self.vistos = (self.st.pts_jug, self.st.pts_cpu)
                return tecla
            if tecla:
                self.st.mensaje = f"Tecla inválida ({tecla.strip() or 'Enter'}). Elegí una opción disponible."

    def seguir(self):
        self.pedir("Enter (o cualquier tecla) para seguir")


# ==========================================
# MOTOR DE REGLAS (lógica pura, sin dibujo ni teclado)
# ==========================================
# Jugadores: "J" (vos) y "C" (CPU).
#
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
# - Irse al mazo: el rival suma lo que vale la mano en ese momento (1 sin truco, o el
#   truco querido). Si se va en la 1ª ronda con el envido todavía disponible (sin cantar
#   y sin truco querido), el rival suma además 1 punto por el envido.
# - La mano termina apenas está decidida, y el partido apenas alguien llega a la meta
#   (aunque sea por el envido en mitad de una mano).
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


class Evento:
    """Algo que pasó en la mano: texto para la barra y, si corresponde, una voz."""

    def __init__(self, quien, texto, voz=None, carta=False):
        self.carta = carta      # True: una carta llegó a la mesa
        self.quien = quien      # "J", "C" o None (anuncio del juego)
        self.texto = texto
        self.voz = voz          # clave del audio en assets/voces/<voz>/<clave>.wav

    def __repr__(self):
        return f"Evento({self.quien!r}, {self.texto!r}, {self.voz!r})"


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


class AccionInvalida(Exception):
    pass


class ManoTruco:
    """Una mano (un reparto) de truco. Toda la lógica de reglas vive acá."""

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
                and self.quiero_de in (None, q))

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

    # ---------- acciones ----------
    def accion(self, q, a):
        if a not in self.acciones(q):
            raise AccionInvalida(f"{q} no puede '{a}' ahora (válidas: {self.acciones(q)})")
        if a.startswith("jugar:"):
            self._jugar(q, int(a.split(":")[1]))
        elif a in CANTOS_ENVIDO:
            self.envido, self.envido_cantor = "pendiente", q
            self.envido_cantos.append(a)
            self._ev(q, CANTO_ENVIDO[a], a)
        elif a == "truco":
            self._cantar_truco(q, self.nivel + 1)
        elif a == "mazo":
            self._mazo(q)
        elif self.envido == "pendiente":
            self._responder_envido(q, a == "quiero")
        else:
            self._responder_truco(q, a)

    def _ev(self, quien, texto, voz=None, carta=False):
        self.eventos.append(Evento(quien, texto, voz, carta))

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
        if contestando:
            self._ev(q, CANTO_SUBIR[nivel], VOZ_SUBIR[nivel])
        else:
            self._ev(q, CANTO_TRUCO[nivel], VOZ_TRUCO[nivel])

    def _responder_truco(self, q, a):
        cantor, propuesto = self.truco_pendiente
        if a == "no_quiero":
            self._ev(q, "¡No quiero!", "no_quiero")
            self._ev(None, f"{QUIEN[cantor]} suma {self.nivel} pt(s) por el {NOMBRE_NIVEL[propuesto]} no querido.")
            self._terminar(cantor, self.nivel)
            return
        self.nivel = propuesto
        self.quiero_de = q
        self.truco_pendiente = None
        if self.envido == "libre":
            self.envido = "cerrado"     # con el truco querido ya no se puede cantar envido
        if a == "quiero":
            self._ev(q, "¡Quiero!", "quiero")
        else:                           # "subir": quiero retruco / quiero vale cuatro
            self._cantar_truco(q, propuesto + 1, contestando=True)

    def valor_falta(self):
        return valor_falta(self.partida.puntos, self.partida.meta)

    def nombre_envido(self):
        """La cadena cantada, para mostrar: "ENVIDO ENVIDO REAL ENVIDO"."""
        return " ".join(NOMBRE_ENVIDO[c] for c in self.envido_cantos)

    def _responder_envido(self, q, quiere):
        cantor = self.envido_cantor
        self.envido = "cerrado"
        cantos = self.envido_cantos
        falta = self.valor_falta()
        pts = puntos_envido(cantos, quiere, falta)
        nombre = NOMBRE_ENVIDO[cantos[-1]].lower()
        art, no_q = ("la", "no querida") if cantos[-1] == "falta_envido" else ("el", "no querido")
        if not quiere:
            self._ev(q, "¡No quiero!", "no_quiero")
            self._ev(None, f"{QUIEN[cantor]} suma {pts} pt(s) por {art} {nombre} {no_q}.")
            self._sumar(cantor, pts)
            return
        self._ev(q, "¡Quiero!", "quiero")
        if "falta_envido" in cantos:
            self._ev(None, f"La falta vale {pts} pt(s).")
        mano, pie = self.mano, OTRO[self.mano]
        pm, pp = self.envido_pts[mano], self.envido_pts[pie]
        self._ev(mano, f"Tengo {pm}.", f"tengo_{pm}")
        if pp > pm:
            self._ev(pie, f"¡{pp} son mejores!", f"num_{pp}")
            ganador = pie
        else:
            self._ev(pie, "Son buenas.", "son_buenas")
            ganador = mano
        self._ev(None, f"{QUIEN[ganador]} gana {art} {nombre}: +{pts} pt(s).")
        self._sumar(ganador, pts)

    def _mazo(self, q):
        rival = OTRO[q]
        pts = self.nivel
        extra = self.ronda == 1 and self.envido == "libre" and self.nivel == 1
        self._ev(q, "Me voy al mazo.", "mazo")
        detalle = " (+1 por el envido sin cantar)" if extra else ""
        self._ev(None, f"{QUIEN[rival]} suma {pts + extra} pt(s){detalle}.")
        self._terminar(rival, pts + extra)

    def _jugar(self, q, i):
        carta = self.cartas[q].pop(i)
        baza = self.bazas[-1]
        baza[q] = carta
        self._ev(q, f"{QUIEN[q]} jugó {carta.nombre_corto()}." if q == "C" else f"Jugaste {carta.nombre_corto()}.",
                 carta=True)
        if OTRO[q] not in baza:
            self.turno = OTRO[q]
            return
        n = self.ronda
        cj, cc = baza["J"], baza["C"]
        if cj.poder > cc.poder:
            r, texto = "J", f"¡Ganaste la ronda {n}! ({cj.nombre_corto()} > {cc.nombre_corto()})"
        elif cc.poder > cj.poder:
            r, texto = "C", f"La CPU ganó la ronda {n} ({cc.nombre_corto()} > {cj.nombre_corto()})."
        else:
            r, texto = "P", f"¡Parda en la ronda {n}!"
        self.rondas.append(r)
        self._ev(None, texto)
        g = ganador_de_mano(self.rondas, self.mano)
        if g:
            self._ev(None, ("¡GANASTE LA MANO!" if g == "J" else "La CPU ganó la mano.")
                     + f" +{self.nivel} pt(s).")
            self._terminar(g, self.nivel)
            return
        self.turno = r if r != "P" else self.mano
        self.bazas.append({})


# ==========================================
# IA DE LA CPU (elige solo entre acciones legales)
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


def _decidir_envido(m, rng, acc):
    """La CPU elige un canto del envido para empezar o subir, o None."""
    cantos = [a for a in acc if a in CANTOS_ENVIDO]
    if not cantos:
        return None
    p = _prob_envido(m)
    pts, meta = m.partida.puntos, m.partida.meta
    falta = m.valor_falta()
    # falta envido: si gana, ¿le alcanza para el partido o le da mucho?
    gana_partido = pts["C"] + falta >= meta
    rival_cerca = meta - pts["J"] <= 3          # el rival está por ganar: jugarse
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


def _responder_envido_cpu(m, rng, acc):
    subir = _decidir_envido(m, rng, acc)
    p = _prob_envido(m)
    if subir and p >= 0.7:
        return subir
    pts, meta = m.partida.puntos, m.partida.meta
    gana = puntos_envido(m.envido_cantos, True, m.valor_falta())
    pierde_no = puntos_envido(m.envido_cantos, False, m.valor_falta())
    perder_partido = pts["J"] + gana >= meta      # si pierde, el rival gana el partido
    ganar_partido = pts["C"] + gana >= meta
    ev_quiero = p * gana - (1 - p) * gana * (2.0 if perder_partido else 1.0)
    ev_quiero += p * 3 if ganar_partido else 0
    ev_no = -pierde_no * (3.0 if pts["J"] + pierde_no >= meta else 1.0)
    ev_quiero += rng.uniform(-0.6, 0.6)
    return "quiero" if ev_quiero >= ev_no else "no_quiero"


def _responder_truco_cpu(m, rng, acc):
    cantor, propuesto = m.truco_pendiente
    p = _prob_truco(m) * 0.85           # el que canta suele tener con qué
    pts, meta = m.partida.puntos, m.partida.meta
    if "subir" in acc and p >= 0.62 and rng.random() < 0.7:
        return "subir"
    if "subir" in acc and p < 0.25 and rng.random() < 0.04:
        return "subir"                  # mentira
    ev_quiero = p * propuesto - (1 - p) * propuesto
    if pts["J"] + propuesto >= meta:
        ev_quiero -= (1 - p) * propuesto      # perder es perder el partido
    if pts["J"] + m.nivel >= meta:
        return "quiero"                 # no querer ya es perder: jugarla
    ev_no = -m.nivel
    return "quiero" if ev_quiero + rng.uniform(-0.5, 0.5) >= ev_no else "no_quiero"


def decidir_cpu(m, rng=random):
    acc = m.acciones("C")
    if m.envido == "pendiente":
        return _responder_envido_cpu(m, rng, acc)
    if m.truco_pendiente:
        canto = _decidir_envido(m, rng, acc)     # el envido está primero
        if canto and _prob_envido(m) >= 0.62:
            return canto
        return _responder_truco_cpu(m, rng, acc)
    canto = _decidir_envido(m, rng, acc)
    if canto:
        return canto
    if "truco" in acc:
        p = _prob_truco(m)
        r = rng.random()
        if (p >= 0.72 and r < 0.75) or (p >= 0.55 and r < 0.3) or (p < 0.3 and r < 0.06):
            return "truco"
    cartas = m.cartas["C"]
    orden = sorted(range(len(cartas)), key=lambda i: cartas[i].poder)
    rival = m.bazas[-1].get("J")
    if rival is not None:
        ganadoras = [i for i in orden if cartas[i].poder > rival.poder]
        i = ganadoras[0] if ganadoras else orden[0]
    else:
        i = orden[-1] if m.ronda == 1 else orden[0]
    return f"jugar:{i}"


# ==========================================
# PARTIDA (bucle de interfaz sobre el motor)
# ==========================================
def _vista(st, partida, m, ultima_baza=False):
    """Copia el estado del motor en el Estado que dibuja el tablero."""
    st.pts_jug, st.pts_cpu, st.meta = partida.puntos["J"], partida.puntos["C"], partida.meta
    st.es_mano = m.mano == "J"
    st.rondas = list(m.rondas)
    st.num_ronda = min(m.ronda, 3)
    if ultima_baza and not m.bazas[-1] and len(m.bazas) > 1:
        st.num_ronda = len(m.bazas) - 1          # la mesa muestra la ronda que se cerró
    st.cartel = ""
    if m.terminada:
        if m.ganador:
            st.cartel = "¡GANASTE LA MANO!" if m.ganador == "J" else "LA CPU GANÓ LA MANO"
        if partida.terminada():
            st.cartel = "¡GANASTE EL PARTIDO!" if partida.ganador() == "J" else "LA CPU GANÓ EL PARTIDO"
    st.nivel_truco = m.nivel
    st.envido_jug = m.envido_pts["J"]
    st.mano_jug = list(m.cartas["J"])
    st.mano_cpu = list(m.cartas["C"])
    st.mesa_cpu = [m.bazas[i].get("C") if i < len(m.bazas) else None for i in range(3)]
    st.mesa_jug = [m.bazas[i].get("J") if i < len(m.bazas) else None for i in range(3)]
    baza = m.bazas[-1]
    if ultima_baza and not baza and len(m.bazas) > 1:
        baza = m.bazas[-2]
    st.ganador_ronda = None
    if ultima_baza and baza.get("J") and baza.get("C"):
        pj, pc = baza["J"].poder, baza["C"].poder
        st.ganador_ronda = "J" if pj > pc else "C" if pc > pj else "P"
    if m.truco_pendiente:
        st.cantado = f"¿{NOMBRE_NIVEL[m.truco_pendiente[1]]}?"
    elif m.envido == "pendiente":
        st.cantado = f"¿{NOMBRE_ENVIDO[m.envido_cantos[-1]]}?"
    else:
        st.cantado = ""


def _texto_evento(e):
    if e.quien is None or e.voz is None:
        return e.texto
    return f"{QUIEN[e.quien]}: {e.texto}"


def _mensaje(eventos, ancho=ANCHO_MAX - 2, lineas=2):
    """Los eventos más recientes que entran en la barra."""
    partes = [_texto_evento(e) for e in eventos]
    while partes:
        texto = "  ".join(partes)
        if len(textwrap.wrap(texto, ancho)) <= lineas:
            return texto
        partes.pop(0)
    return ""


TECLA_ENVIDO = {"envido": "E", "real_envido": "R", "falta_envido": "F"}
ETIQUETA_ENVIDO = {"envido": "Envido", "real_envido": "Real envido", "falta_envido": "Falta envido"}


def _unir(partes, ancho=58):
    """Junta las opciones del pie; si son muchas, más apretadas."""
    texto = "  ".join(partes)
    if len(texto) > ancho:
        texto = " ".join(partes)
    if len(texto) > 82:          # "[R] Real  [F] Falta"
        texto = texto.replace("Real envido", "Real").replace("Falta envido", "Falta")
    return texto


def opciones_jugador(m):
    """(texto del pie, {tecla: acción}) para el jugador según las acciones legales.
    Solo aparecen los cantos que se pueden hacer en este momento."""
    acc = m.acciones("J")
    teclas = {}
    envidos = [a for a in acc if a in CANTOS_ENVIDO]
    if m.envido == "pendiente" or m.truco_pendiente:
        partes = ["[S] Quiero", "[N] No quiero"]
        teclas.update(S="quiero", N="no_quiero")
        if "subir" in acc:
            partes.append(f"[T] {CANTO_SUBIR[m.truco_pendiente[1] + 1].strip('¡!')}")
            teclas["T"] = "subir"
        for a in envidos:
            partes.append(f"[{TECLA_ENVIDO[a]}] {ETIQUETA_ENVIDO[a]}")
            teclas[TECLA_ENVIDO[a]] = a
        return _unir(partes), teclas
    cartas = [a for a in acc if a.startswith("jugar:")]
    for a in cartas:
        teclas[str(int(a.split(":")[1]) + 1)] = a
    partes = [f"[1-{len(cartas)}] Jugar" if len(cartas) > 1 else "[1] Jugar"]
    for a in envidos:
        partes.append(f"[{TECLA_ENVIDO[a]}] {ETIQUETA_ENVIDO[a]}")
        teclas[TECLA_ENVIDO[a]] = a
    if "truco" in acc:
        partes.append(f"[T] {NOMBRE_NIVEL[m.nivel + 1].capitalize()}")
        teclas["T"] = "truco"
    partes.append("[M] Mazo")
    teclas["M"] = "mazo"
    return _unir(partes), teclas


def jugar_truco(terminal, rng=random, voces=None, meta=META, motor=None, puntos=(0, 0),
                 efectos=None):
    partida = Partida(meta)
    partida.puntos["J"], partida.puntos["C"] = puntos
    st = Estado()
    ui = Interfaz(terminal, st, voces, motor, efectos)
    ui.vistos = tuple(puntos)
    mano = "J"
    listo = 0.0          # recién entonces puede caer otra carta de la CPU
    libre = 0.0          # y una tuya (más corto: que dos sonidos no se pisen)

    def esperar_mesa(hasta):
        falta = hasta - time.monotonic()
        if terminal.interactiva and falta > 0:
            time.sleep(falta)

    while not partida.terminada():
        mazo = crear_mazo(rng)
        cj = [mazo.pop() for _ in range(3)]
        cc = [mazo.pop() for _ in range(3)]
        m = ManoTruco(partida, mano, cj, cc)
        m._ev(None, "¡Nueva mano! " + ("Sos mano." if mano == "J" else "La CPU es mano."))
        desde = 0            # primer evento que se muestra en la barra
        rondas_vistas = 0
        if efectos:
            _vista(st, partida, m)
            st.mensaje = _mensaje(m.eventos)
            ui.dibujar("Repartiendo...")
            efectos.repartir()
            listo = time.monotonic() + PAUSA_REPARTO

        while not m.terminada:
            actor = m.quien_actua()
            if actor == "J":
                _vista(st, partida, m)
                st.mensaje = _mensaje(m.eventos[desde:])
                pie, teclas = opciones_jugador(m)
                tecla = ui.pedir(pie, set(teclas))
                desde = len(m.eventos)
                n_prev = len(m.eventos)
                if teclas[tecla].startswith("jugar:"):
                    esperar_mesa(libre)
                m.accion("J", teclas[tecla])
            else:
                n_prev = len(m.eventos)
                accion = decidir_cpu(m, rng)
                if accion.startswith("jugar:"):
                    esperar_mesa(listo)
                m.accion("C", accion)
            if voces:
                for e in m.eventos[n_prev:]:
                    if e.voz:
                        voces.decir(e.quien, e.voz)
            if any(e.carta for e in m.eventos[n_prev:]):
                # la carta se dibuja ya y suena en ese mismo momento
                _vista(st, partida, m, ultima_baza=True)
                st.mensaje = _mensaje(m.eventos[desde:])
                ui.dibujar("...")
                if efectos:
                    efectos.desliz()
                listo = time.monotonic() + PAUSA_CARTA
                libre = time.monotonic() + ENTRE_CARTAS
            if len(m.rondas) > rondas_vistas and not m.terminada:
                rondas_vistas = len(m.rondas)
                _vista(st, partida, m, ultima_baza=True)
                st.mensaje = _mensaje(m.eventos[desde:])
                ui.seguir()
                desde = len(m.eventos)

        _vista(st, partida, m, ultima_baza=True)
        st.mensaje = _mensaje(m.eventos[desde:])
        if partida.terminada():
            st.mensaje = _mensaje(m.eventos[desde:] + [Evento(None, "¡Fin del partido!")])
        ui.seguir()
        mano = OTRO[mano]

    return partida


def mostrar_resultado(partida, salida=sys.stdout):
    linea = "=" * 60
    pj, pc = partida.puntos["J"], partida.puntos["C"]
    if partida.ganador() == "J":
        txt = f"¡FELICITACIONES! GANASTE EL PARTIDO {pj} A {pc}"
        color = FG_GREEN
    else:
        txt = f"FIN DEL JUEGO. GANÓ LA CPU {pc} A {pj}"
        color = FG_RED
    salida.write(f"{BG_HEADER}{FG_GOLD}{BOLD}{linea}{RESET}\n"
                 f"{BG_FELT}{color}{BOLD}{rellenar(txt, 60, 'centro')}{RESET}\n"
                 f"{BG_HEADER}{FG_GOLD}{BOLD}{linea}{RESET}\n\n")
    salida.flush()


def _configurar_utf8():
    """Reconfigura stdin/stdout/stderr a UTF-8 para evitar errores de codificación en Windows."""
    for flujo in (sys.stdin, sys.stdout, sys.stderr):
        reconf = getattr(flujo, "reconfigure", None)
        if reconf is not None:
            try:
                reconf(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def crear_motor(terminal, pedido="auto"):
    """Motor de cartas según la terminal (kitty, sixel, bloques o ascii), o None sin TTY
    (entonces las cartas se dibujan con caracteres)."""
    if cartas_imagen is None or not terminal.interactiva or not os.path.exists(cartas_imagen.DATOS):
        return None
    if pedido == "auto":
        try:
            modo, motivo = cartas_imagen.detectar(terminal.entrada.fileno(), terminal.salida)
        except (OSError, ValueError):
            modo, motivo = "sixel", "sin respuesta de la terminal: Sixel por defecto"
    else:
        modo, motivo = pedido, "elegido con --cartas"
    celda = None
    celda_por_vt = False
    if os.name == "nt" and modo == "sixel":
        try:
            celda = cartas_imagen.consultar_tamano_celda(terminal.entrada.fileno(), terminal.salida)
            celda_por_vt = celda is not None
        except (OSError, ValueError):
            celda = None
    if celda is None:
        celda = terminal.celda()
    try:
        motor = cartas_imagen.Motor(modo, celda=celda, avisar=terminal.despertar)
    except (OSError, ValueError):
        return None
    motor.motivo = motivo
    motor._celda_por_vt = celda_por_vt
    terminal.al_salir = motor.al_salir()
    return motor


def main(argv=None):
    _configurar_utf8()
    import argparse
    ap = argparse.ArgumentParser(
        description="Truco argentino 1 vs CPU en la terminal.",
        epilog="Teclas: 1-3 jugar, E envido, R real envido, F falta envido, T truco/retruco/"
               "vale cuatro, S quiero, N no quiero, M mazo. La falta envido vale lo que le "
               "falta al que va ganando el partido para llegar a la meta. "
               "Si la salida estándar está capturada (un pipe, un hook del shell) pero la "
               "entrada es la terminal, el juego se dibuja en /dev/tty. TRUCO_SALIDA_TTY=1 "
               "fuerza /dev/tty (como --salida-tty); TRUCO_SALIDA_TTY=0 dibuja en stdout.")
    ap.add_argument("--sin-voz", action="store_true", help="no reproducir las voces de los cantos")
    ap.add_argument("--sin-efectos", action="store_true",
                    help="no reproducir los sonidos de las cartas")
    ap.add_argument("--desliz", type=lambda s: "B" if s.upper() == "B" else s.lower(), metavar="MODO", choices=ESTILOS_DESLIZ, default=ESTILO_DEFECTO,
                    help="sonido de las cartas: combinado (por defecto: roce y apoyo), alterna (uno u "
                         "otro por carta), real1 arrastre, real2 apoyo, real3 roce, B sintético")
    ap.add_argument("--probar-voces", nargs="?", const="cantos", choices=["cantos", "todas"],
                    help="reproducir cada canto y los efectos en orden y dejar un log en " + LOG_VOCES)
    reproductores_cli = sorted(REPRODUCTORES) + (["winsound"] if os.name == "nt" else [])
    ap.add_argument("--reproductor", choices=reproductores_cli,
                    help="forzar un reproductor de audio")
    ap.add_argument("--cartas", choices=["auto"] + MODOS_CARTAS, default="auto",
                    help="cómo dibujar las cartas (auto: kitty > sixel > bloques; bloques "
                         "dentro de tmux/screen/SSH o si la terminal no responde)")
    ap.add_argument("--salida-tty", action="store_true",
                    help="dibujar el juego en /dev/tty aunque stdout parezca una terminal")
    ap.add_argument("--semilla", type=int, help="semilla del mazo (partidas reproducibles)")
    ap.add_argument("--a", dest="meta", type=int, choices=[15, 30], default=META,
                    help="a cuántos puntos es el partido (por defecto 30: 15 malas y 15 buenas)")
    # prueba y capturas: empezar con un tanteador dado, "VOS,CPU"
    ap.add_argument("--puntos", default="0,0", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        puntos = tuple(int(x) for x in args.puntos.split(","))
    except ValueError:
        puntos = ()
    if len(puntos) != 2 or not all(0 <= p < args.meta for p in puntos):
        ap.error(f"--puntos espera VOS,CPU con valores de 0 a {args.meta - 1}")
    reproductor = args.reproductor or "auto"
    if args.probar_voces:
        voces = Voces(reproductor=reproductor, registrar_todo=True)
        try:
            return probar_voces(voces, todas=args.probar_voces == "todas", efectos=Efectos(voces, estilo=args.desliz))
        except KeyboardInterrupt:
            voces.callar()
            print(f"{RESET}\nPrueba interrumpida.")
            return 130
    voces = Voces(activa=not args.sin_voz, reproductor=reproductor)
    efectos = Efectos(voces, activos=not args.sin_efectos, estilo=args.desliz)
    tty_salida = abrir_salida_tty(forzar=args.salida_tty)
    terminal = Terminal(salida=tty_salida)
    salida = terminal.salida        # todo lo que escribe el juego va por acá
    partida = None
    try:
        try:
            with terminal:
                motor = crear_motor(terminal, args.cartas)
                rng = random.Random(args.semilla) if args.semilla is not None else random
                partida = jugar_truco(terminal, rng=rng, voces=voces, motor=motor,
                                      meta=args.meta, puntos=puntos, efectos=efectos)
        except KeyboardInterrupt:
            voces.callar()
            efectos.callar()
            print(f"{RESET}\n¡Gracias por jugar al Truco!", file=salida)
            return 0
        except FinEntrada:
            print(f"{RESET}\nSe terminó la entrada. ¡Gracias por jugar al Truco!", file=salida)
        finally:
            terminal.restaurar()
        if partida:
            mostrar_resultado(partida, salida)
        voces.esperar(5)        # que termine de sonar el último canto
        efectos.esperar()
        return 0
    finally:
        if tty_salida is not None:
            try:
                tty_salida.close()
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
