"""Truco argentino en la terminal: contra la CPU o en red (Python estándar, colores ANSI)."""
import collections
import json
import math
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
import truco_red as red
# Las reglas, la IA y la mesa viven en truco_motor (sin pantalla ni audio). Se reexportan
# acá los nombres que usan la pantalla, los tests y las herramientas.
from truco_motor import (  # noqa: F401
    CANTO_ENVIDO, CANTO_SUBIR, CANTO_TRUCO, CANTOS_ENVIDO, FRASES, JERARQUIA, META,
    NOMBRE_ENVIDO, NOMBRE_NIVEL, NUMEROS, NUMEROS_TEXTO, OTRO, PALOS, QUIEN, VALOR_ENVIDO,
    VOZ_SUBIR, VOZ_TRUCO, AccionInvalida, Carta, Evento, Jugador, JugadorCPU, ManoTruco,
    ManoVista, Mesa, Partida, calcular_envido, carta_habilita_truco_al_cuatro, crear_mazo,
    decidir_cpu, ganador_de_mano, puntos_envido, regla_del_cuatro_activa,
    seria_falta_truco_al_cuatro, subidas_envido, texto_evento, valor_falta,
)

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
# ESTADO Y DIBUJO DEL TABLERO (MESA 2x3 + SKIN ILUSTRADO)
# ==========================================
ANCHO_MAX = 96
ANCHO_MIN = 66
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
        self.rival = "CPU"           # nombre del rival (en red, el que eligió; ya limpio)
        self.aviso = ""              # en red: estado de la conexión (primera línea de la barra)


def rotulo(nombre, ancho=10):
    """El nombre del rival como rótulo de la mesa: en mayúsculas y corto ("CPU", "ANA")."""
    return (nombre or "RIVAL").upper()[:ancho].strip() or "RIVAL"


def _rotulo_fila(rival, x_mesa):
    """(columna, texto) del nombre del rival a la izquierda de su fila en la mesa.
    Si entra en la columna de rótulos va centrado (como "VOS"); si no, ocupa el margen
    izquierdo terminando en el mismo lugar, y solo si ni así entra se abrevia con "…"."""
    w = LABEL_MESA - 1
    if ancho_visible(rival) <= w:
        return x_mesa, rellenar(rival, w, "centro") + " "
    texto = recortar(rival, w + x_mesa)
    return x_mesa + w - ancho_visible(texto), texto + " "


def _la(rival):
    """ "la CPU" o el nombre: para "La CPU ganó…" / "Ana ganó…"."""
    return "La CPU" if rival == "CPU" else rival


def _fila(contenido, bg, ancho, alinear="izq", fg=""):
    """Una fila de pantalla de `ancho` columnas exactas con fondo `bg`."""
    contenido = contenido.replace(RESET, RESET + bg + fg)
    return f"{bg}{fg}{rellenar(contenido, ancho, alinear)}{RESET}"


def _fila_titulo(st, ancho):
    r = rotulo(st.rival)
    mano_txt = "VOS" if st.es_mano else r
    header = (f" TRUCO ARGENTINO │ VOS: {st.pts_jug}/{st.meta} │ {r}: {st.pts_cpu}/{st.meta}"
              f" │ MANO: {mano_txt} │ {NOMBRES_APUESTA[st.nivel_truco]}"
              + (f" │ {st.cantado}" if st.cantado else "") + " ")
    if ancho_visible(header) > ancho:
        header = header.replace(" TRUCO ARGENTINO │", "", 1)   # que el canto se lea entero
    return _fila(recortar(header, ancho), BG_HEADER, ancho, "centro", FG_GOLD + BOLD)


def _fila_rondas_y_cpu(st, ancho):
    """Barra compacta de rondas y cartas restantes de la CPU, ajustada a `ancho`."""
    r = rotulo(st.rival)
    badges = []
    badges_cortos = []
    for i in range(3):
        if i < len(st.rondas):
            r = st.rondas[i]
            if r == "J":
                badges.append(f"{FG_GREEN}[R{i+1}: VOS]")
                badges_cortos.append(f"{FG_GREEN}[{i+1}:V]")
            elif r == "C":
                badges.append(f"{FG_RED}[R{i+1}: {r}]")
                badges_cortos.append(f"{FG_RED}[{i+1}:{r[0]}]")
            else:
                badges.append(f"{FG_GOLD}[R{i+1}: PARDA]")
                badges_cortos.append(f"{FG_GOLD}[{i+1}:P]")
        else:
            badges.append(f"{FG_GRAY}[R{i+1}: ---]")
            badges_cortos.append(f"{FG_GRAY}[{i+1}:-]")
    n_cpu = len(st.mano_cpu)
    fichas = " ".join(["▪"] * n_cpu) if n_cpu else "—"
    largo = f"  Ronda {st.num_ronda}/3 │ " + " ".join(badges) + f" {FG_WHITE}│ {FG_CYAN}{BOLD}{r}: {fichas}{RESET}"
    if ancho_visible(largo) <= ancho:
        return _fila(largo, BG_FELT, ancho, "izq", FG_WHITE)
    corto = f" R{st.num_ronda}/3 │ " + " ".join(badges_cortos) + f" {FG_WHITE}│ {FG_CYAN}{BOLD}{r[:4]}:{n_cpu}{RESET}"
    return _fila(corto, BG_FELT, ancho, "izq", FG_WHITE)


def _filas_pie(st, pie, ancho):
    """Barra de eventos (2 líneas) y pie de acciones."""
    envuelto = textwrap.wrap(st.mensaje, ancho - 2)
    msg = ((envuelto or [""]) + [""])[:2]
    if len(envuelto) > 2:
        msg[1] = recortar(msg[1] + " ...", ancho - 2)
    colores = [FG_WHITE + BOLD] * 2
    if st.aviso:        # en red: el estado de la conexión arriba y lo último que pasó abajo
        msg = [recortar(st.aviso, ancho - 2), recortar(envuelto[-1] if envuelto else "", ancho - 2)]
        colores[0] = FG_GOLD + BOLD
    abajo = [_fila(" " + m, BG_HEADER, ancho, "izq", c) for m, c in zip(msg, colores)]
    abajo.append(_fila(" " + recortar(pie, ancho - 2), BG_HEADER, ancho, "izq", FG_CYAN + BOLD))
    return abajo


def _anotado(st):
    """(puntos, previos) de (vos, cpu) para el anotador."""
    pts = (st.pts_jug, st.pts_cpu)
    previos = tuple(p if a is None else a for p, a in zip(pts, (st.prev_jug, st.prev_cpu)))
    return pts, previos


def _tira_anotador(st, ancho):
    pts, previos = _anotado(st)
    return anotador.tira(pts, previos, st.meta, ancho, ("VOS", rotulo(st.rival)))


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


def _etiqueta_ronda_mesa(resultado, ancho, reciente=False, rival="CPU"):
    """Indicador entre la fila del rival (arriba) y la fila VOS (abajo) para una ronda cerrada."""
    if resultado == "C":
        r = rotulo(rival)
        txt = f"▲ GANA {r}" if len(f"▲ GANA {r}") <= ancho else f"▲ {r}"[:ancho]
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
    rival = rotulo(st.rival)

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
            etq = f"{rival} {i + 1}ª" if len(f"{rival} {i + 1}ª") <= W - 2 else f"{i + 1}ª"
            cajas_cpu.append((cols_x[i], _ranura(W, R, etq)))
    for fila_rel in range(R):
        piezas = [(c, l[fila_rel]) for c, l in cajas_cpu]
        if fila_rel == R // 2:
            x_rot, texto_rot = _rotulo_fila(rival, x_mesa)
            piezas.append((x_rot, FG_CYAN + BOLD + texto_rot + RESET))
        filas.append(_componer(ancho_juego, piezas))

    # Franja intermedia entre CPU y VOS: ganador de cada ronda o indicador en juego
    inter = []
    for i in range(3):
        if i < len(st.rondas):
            reciente = st.ganador_ronda is not None and i == len(st.rondas) - 1
            inter.append((cols_x[i], _etiqueta_ronda_mesa(st.rondas[i], W, reciente=reciente, rival=st.rival)))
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
            (lambda e: motor.palitos(e, anotador.SLOT, anotador.ALTO_CUADRADO)) if motor is not None else None,
            ("VOS", rival))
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
SIN_TECLA = "\x00SIN_TECLA"   # leer_tecla(espera=...) terminó sin que se tocara nada
ARRIBA = "\x00ARRIBA"         # flechas y Esc (solo con leer_tecla(flechas=True))
ABAJO = "\x00ABAJO"
IZQUIERDA = "\x00IZQUIERDA"
DERECHA = "\x00DERECHA"
ESC = "\x00ESC"
_FLECHAS = {
    "\x1b[A": ARRIBA, "\x1bOA": ARRIBA, "[A": ARRIBA, "OA": ARRIBA,
    "\x1b[B": ABAJO, "\x1bOB": ABAJO, "[B": ABAJO, "OB": ABAJO,
    "\x1b[C": DERECHA, "\x1bOC": DERECHA, "[C": DERECHA, "OC": DERECHA,
    "\x1b[D": IZQUIERDA, "\x1bOD": IZQUIERDA, "[D": IZQUIERDA, "OD": IZQUIERDA,
}
_FLECHAS_WIN = {"H": ARRIBA, "P": ABAJO, "K": IZQUIERDA, "M": DERECHA}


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
    def _leer_tecla_windows(self, espera=None, flechas=False, crudo=False):
        import msvcrt
        if self._ultimo_tamano is None:
            self._ultimo_tamano = self.tamano()
        fin = None if espera is None else time.monotonic() + espera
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
                if ch in ("\x00", "\xe0"):   # tecla especial: en UCRT kbhit() puede dar False antes del 2º código
                    codigo = msvcrt.getwch()
                    if flechas:
                        return _FLECHAS_WIN.get(codigo, "")
                    return ""
                if ch == "\x1b":             # Esc o secuencia VT: drenar brevemente y descartar
                    ahora = time.monotonic()
                    limite = ahora + 0.025
                    tope = ahora + 0.10
                    resto = ""
                    while time.monotonic() < min(limite, tope):
                        if msvcrt.kbhit():
                            resto += msvcrt.getwch()
                            limite = time.monotonic() + 0.01
                        else:
                            time.sleep(0.002)
                    if flechas:
                        return _FLECHAS.get(resto, "" if resto else ESC)
                    return ""
                if ch == "\x03":
                    raise KeyboardInterrupt
                if crudo:
                    return "\n" if ch == "\r" else ch
                return "\n" if ch == "\r" else ch.upper()
            pausa = 0.04
            if fin is not None:
                pausa = min(pausa, fin - time.monotonic())
                if pausa <= 0:
                    return SIN_TECLA
            if self._despertar_ev.wait(timeout=pausa):
                self._despertar_ev.clear()
                return REDIBUJAR

    def leer_tecla(self, espera=None, flechas=False, crudo=False):
        """Una tecla en mayúscula. Sin TTY lee una línea completa con input().

        espera: segundos como mucho (después devuelve SIN_TECLA); None espera para siempre.
        flechas: devolver ARRIBA, ABAJO y ESC en vez de ignorarlas (menús).
        crudo: el texto tal cual se tipeó, sin pasar a mayúsculas (nombres, direcciones)."""
        if not self.interactiva:
            if espera is not None:      # sin terminal no hay teclas que esperar
                time.sleep(min(espera, 0.05))
                return SIN_TECLA
            try:
                linea = self.entrada.readline()
            except EOFError:
                raise FinEntrada()
            if not linea:
                raise FinEntrada()
            if crudo:
                return linea.strip("\r\n") + "\n"
            linea = linea.strip().upper()
            return linea if linea else "\n"
        if os.name == "nt":
            return self._leer_tecla_windows(espera, flechas, crudo)
        fd = self.entrada.fileno()
        if self._aviso_r is not None or espera is not None:
            import select
            fds = [fd] if self._aviso_r is None else [fd, self._aviso_r]
            listos, _, _ = select.select(fds, [], [], espera)
            if not listos:
                return SIN_TECLA
            if self._aviso_r is not None and self._aviso_r in listos:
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
            if flechas:
                return _FLECHAS.get(datos, ESC if datos == "\x1b" else "")
            return ""
        if crudo:
            return datos.replace("\r\n", "\n").replace("\r", "\n")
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


class Interrumpir(Exception):
    """Llegó algo de la red que el bucle de la partida tiene que atender ya."""


class VolverAlMenu(Exception):
    """El jugador decidió salir de la partida y volver al menú principal."""


def _callar_audio(voces=None, efectos=None):
    for obj in (voces, efectos):
        callar = getattr(obj, "callar", None)
        if callar is not None:
            callar()


class Interfaz:
    """Une el estado del juego con la terminal."""

    def __init__(self, terminal, estado, voces=None, motor=None, efectos=None):
        self.al_despertar = None     # en red: se llama al despertar; True corta pedir()
        self.efectos = efectos
        self.t = terminal
        self.st = estado
        self.voces = voces
        self.motor = motor
        self.permitir_menu = True
        self._previo = None          # (cols, filas, modo, medidas) del frame anterior
        self._t_tecla = None
        self.vistos = None           # puntos que ya se mostraron antes de la última tecla
        self._log_medir = os.environ.get("TRUCO_MEDIR")

    def _leer_tecla(self, espera=None, flechas=False):
        try:
            if espera is None:
                return self.t.leer_tecla(flechas=flechas) if flechas else self.t.leer_tecla()
            if flechas:
                return self.t.leer_tecla(espera=espera, flechas=True)
            return self.t.leer_tecla(espera=espera)
        except TypeError:
            return self.t.leer_tecla() if espera is None else self.t.leer_tecla(espera=espera)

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
        sonido_largo = ""
        sonido_corto = ""
        if self.voces is not None:
            estado = nombre_sonido(self.voces, self.efectos)
            if not self.voces.disponible:
                estado = "sin reproductor"
            sonido_largo = f"  [V] sonido {estado}"
            sonido_corto = "  [V]"
        menu_largo = "  [Q] Menú" if (self.permitir_menu and "[Q]" not in pie) else ""
        menu_corto = " [Q]" if menu_largo else ""
        modo = self.motor.modo if self.motor else "ascii"
        cols, filas = self.t.tamano()
        max_pie = min(cols, ANCHO_MAX) - 2
        candidatos = [
            sonido_largo + menu_largo,
            sonido_corto + menu_largo,
            sonido_corto + menu_corto,
            menu_largo,
            sonido_corto,
            menu_corto,
            "",
        ]
        extra = next((c for c in candidatos if len(pie) + len(c) <= max_pie), "")
        pie += extra
        olvidado = False
        if self.motor and self._previo is not None and (cols, filas, modo) != self._previo[:3]:
            # tras limpiar la pantalla algunas terminales (ghostty) descartan los datos de
            # las imágenes kitty: se vuelven a transmitir
            self.motor.kitty_olvidar()
            olvidado = True
        r = armar_tablero(self.st, pie, cols, filas, self.motor)
        medidas = r[2] if r else None
        actual = (cols, filas, modo, medidas)
        if (self.motor and not olvidado and self._previo is not None and actual != self._previo):
            # solo cambiaron las medidas: igual se limpia, así que también se olvida
            self.motor.kitty_olvidar()
            r = armar_tablero(self.st, pie, cols, filas, self.motor)
        if r:
            lineas, imagenes, medidas = r
        else:
            lineas, imagenes, medidas = None, [], None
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

    def _confirmar_menu(self):
        """Pide confirmación breve antes de abandonar la partida hacia el menú principal."""
        msg_prev, aviso_prev, perm_prev = self.st.mensaje, self.st.aviso, self.permitir_menu
        self.permitir_menu = False
        self.st.mensaje = "¿Salir de la partida y volver al menú principal?"
        self.st.aviso = ""
        urgente = False
        try:
            while True:
                entra = self.dibujar("[S] Sí, volver al menú   [N] No, seguir jugando")
                tecla = self._leer_tecla(flechas=True)
                if tecla == REDIBUJAR:
                    if self.al_despertar is not None and self.al_despertar():
                        urgente = True
                    continue
                if not entra:
                    continue
                if tecla == "V" and self.voces is not None:
                    rotar_sonido(self.voces, self.efectos)
                    continue
                if tecla == "S":
                    _callar_audio(self.voces, self.efectos)
                    raise VolverAlMenu()
                if tecla in ("N", ESC):
                    break
        finally:
            self.st.mensaje, self.st.aviso, self.permitir_menu = msg_prev, aviso_prev, perm_prev
        if urgente:
            raise Interrumpir()

    def pedir(self, pie, validas=None):
        """Dibuja y espera una tecla de `validas` (None = cualquiera)."""
        while True:
            entra = self.dibujar(pie)
            tecla = self._leer_tecla(flechas=self.permitir_menu)
            if tecla == REDIBUJAR and self.al_despertar is not None and self.al_despertar():
                raise Interrumpir()
            if tecla == REDIBUJAR or not entra:
                continue        # cambió el tamaño, llegó una imagen o la terminal es chica
            if tecla in (ARRIBA, ABAJO, IZQUIERDA, DERECHA, SIN_TECLA):
                continue
            self._t_tecla = time.perf_counter()
            if tecla == "V" and self.voces is not None:
                rotar_sonido(self.voces, self.efectos)
                continue
            if self.permitir_menu and tecla in ("Q", ESC) and (validas is None or tecla not in validas):
                self._confirmar_menu()
                continue
            if validas is None or tecla in validas:
                # los puntos nuevos quedan resaltados hasta esta tecla
                self.vistos = (self.st.pts_jug, self.st.pts_cpu)
                return tecla
            if tecla:
                self.st.mensaje = f"Tecla inválida ({tecla.strip() or 'Enter'}). Elegí una opción disponible."

    def seguir(self):
        self.pedir("Enter (o cualquier tecla) para seguir")

    def pausa(self, segundos, texto):
        """Como seguir(), pero sigue sola a los `segundos`: en red nadie espera la tecla del
        otro. `texto` puede llevar {s} (los segundos que faltan)."""
        if not self.t.interactiva:
            return
        fin = time.monotonic() + segundos
        while True:
            resto = fin - time.monotonic()
            if resto <= 0:
                return
            self.dibujar(texto.format(s=math.ceil(resto)))
            tecla = self._leer_tecla(espera=resto - math.ceil(resto) + 1, flechas=self.permitir_menu)
            if tecla == REDIBUJAR:
                if self.al_despertar is not None:
                    self.al_despertar()         # lo que llegó queda para después de la pausa
                continue
            if tecla in (SIN_TECLA, "", ARRIBA, ABAJO, IZQUIERDA, DERECHA):
                continue
            if tecla == "V" and self.voces is not None:
                rotar_sonido(self.voces, self.efectos)
                continue
            if self.permitir_menu and tecla in ("Q", ESC):
                try:
                    self._confirmar_menu()
                except Interrumpir:
                    pass
                continue
            self.vistos = (self.st.pts_jug, self.st.pts_cpu)
            return


# ==========================================
# PARTIDA (bucle de interfaz sobre el motor)
# ==========================================
def _vista(st, partida, m, ultima_baza=False):
    """Copia en el Estado que dibuja el tablero lo que ve el asiento "J" de la mano `m`.
    (`partida` queda por compatibilidad: la mano ya la conoce)."""
    _vista_de(st, m.vista_para("J"), ultima_baza)


def _vista_de(st, v, ultima_baza=False):
    """Copia una vista (`vista_para`, relativa: vos sos "J") en el Estado del tablero.
    De la mano del rival solo se sabe cuántas cartas tiene."""
    st.pts_jug, st.pts_cpu, st.meta = v["puntos"]["J"], v["puntos"]["C"], v["meta"]
    st.es_mano = v["mano"] == "J"
    st.rondas = list(v["rondas"])
    bazas = [{q: Carta.from_dict(c) for q, c in b.items()} for b in v["bazas"]]
    st.num_ronda = min(len(bazas), 3)
    if ultima_baza and not bazas[-1] and len(bazas) > 1:
        st.num_ronda = len(bazas) - 1            # la mesa muestra la ronda que se cerró
    st.cartel = ""
    la = _la(st.rival).upper()
    if v["terminada"]:
        if v["ganador"]:
            st.cartel = "¡GANASTE LA MANO!" if v["ganador"] == "J" else f"{la} GANÓ LA MANO"
        if v["partida_terminada"]:
            st.cartel = "¡GANASTE EL PARTIDO!" if v["partida_ganador"] == "J" else f"{la} GANÓ EL PARTIDO"
    st.nivel_truco = v["nivel"]
    st.envido_jug = v["mi_envido"]
    st.mano_jug = [Carta.from_dict(c) for c in v["mis_cartas"]]
    st.mano_cpu = [None] * v["cartas_rival"]
    st.mesa_cpu = [bazas[i].get("C") if i < len(bazas) else None for i in range(3)]
    st.mesa_jug = [bazas[i].get("J") if i < len(bazas) else None for i in range(3)]
    baza = bazas[-1]
    if ultima_baza and not baza and len(bazas) > 1:
        baza = bazas[-2]
    st.ganador_ronda = None
    if ultima_baza and baza.get("J") and baza.get("C"):
        pj, pc = baza["J"].poder, baza["C"].poder
        st.ganador_ronda = "J" if pj > pc else "C" if pc > pj else "P"
    if v["truco_pendiente"]:
        st.cantado = f"¿{NOMBRE_NIVEL[v['truco_pendiente'][1]]}?"
    elif v["envido"] == "pendiente":
        st.cantado = f"¿{NOMBRE_ENVIDO[v['envido_cantos'][-1]]}?"
    else:
        st.cantado = ""


def _texto_evento(e, rival="CPU"):
    """Texto de la barra: los cantos van con quién los dijo ("CPU: ¡Truco!", "Ana: ¡Truco!")."""
    texto = texto_evento(e, "J", rival)
    if e.quien is None or e.voz is None:
        return texto
    return f"{QUIEN['J'] if e.quien == 'J' else rival}: {texto}"


def _mensaje(eventos, ancho=ANCHO_MAX - 2, lineas=2, rival="CPU"):
    """Los eventos más recientes que entran en la barra."""
    partes = [_texto_evento(e, rival) for e in eventos]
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


class JugadorLocal(Jugador):
    """Quien juega frente a esta terminal: dibuja la mesa, pide la tecla, hace sonar
    voces y cartas y marca las pausas. Solo recibe su vista (vos sos "J")."""

    def __init__(self, ui, terminal, voces=None, efectos=None, pausa_ronda=None):
        self.ui = ui
        self.st = ui.st
        self.pausa_ronda = pausa_ronda   # None: "Enter para seguir"; en red, segundos
        self.terminal = terminal
        self.voces = voces
        self.efectos = efectos
        self.eventos = []    # los de la mano actual, ya relativos
        self.desde = 0       # primer evento que se muestra en la barra
        self.rondas_vistas = 0
        self.listo = 0.0     # recién entonces puede caer otra carta del rival
        self.libre = 0.0     # y una tuya (más corto: que dos sonidos no se pisen)

    def _esperar_mesa(self, hasta):
        falta = hasta - time.monotonic()
        if self.terminal.interactiva and falta > 0:
            time.sleep(falta)

    def _mostrar(self, vista, ultima_baza=False, extra=()):
        _vista_de(self.st, vista, ultima_baza)
        self.st.mensaje = _mensaje(self.eventos[self.desde:] + list(extra), rival=self.st.rival)

    def _seguir_ronda(self):
        if self.pausa_ronda is None:
            self.ui.seguir()
        else:
            self.ui.pausa(self.pausa_ronda, "Ronda cerrada · seguimos en {s} s   [Enter] seguir")

    def antes_de_eventos(self, eventos):
        """En red: la carta que llega espera lo mismo que antes_de_accion() en local."""
        for e in eventos:
            if e.carta:
                self._esperar_mesa(self.libre if e.quien == "J" else self.listo)
                return

    def reanudar(self, eventos, vista):
        """Después de reconectar: la foto completa de la mano."""
        self.eventos = list(eventos)
        self.desde = 0
        self.rondas_vistas = len(vista["rondas"])
        self._mostrar(vista, ultima_baza=True)

    def empezar_mano(self, eventos, vista):
        self.eventos = list(eventos)
        self.desde = 0
        self.rondas_vistas = 0
        if self.efectos:
            self._mostrar(vista)
            self.ui.dibujar("Repartiendo...")
            self.efectos.repartir()
            self.listo = time.monotonic() + PAUSA_REPARTO

    def elegir(self, vista):
        self._mostrar(vista)
        pie, teclas = opciones_jugador(ManoVista(vista))
        tecla = self.ui.pedir(pie, set(teclas))
        self.desde = len(self.eventos)
        return teclas[tecla]

    def antes_de_accion(self, quien, accion):
        if accion.startswith("jugar:"):
            self._esperar_mesa(self.libre if quien == "J" else self.listo)

    def notificar(self, eventos, vista):
        inicio = len(self.eventos)
        self.eventos.extend(eventos)
        for i, e in enumerate(eventos):
            if e.tipo == "truco_al_cuatro":
                self.desde = inicio + i
        if self.voces:
            for e in eventos:
                if e.voz:
                    self.voces.decir(e.quien, e.voz)
        if any(e.carta for e in eventos):
            # la carta se dibuja ya y suena en ese mismo momento
            self._mostrar(vista, ultima_baza=True)
            self.ui.dibujar("...")
            if self.efectos:
                self.efectos.desliz()
            self.listo = time.monotonic() + PAUSA_CARTA
            self.libre = time.monotonic() + ENTRE_CARTAS
        if len(vista["rondas"]) > self.rondas_vistas and not vista["terminada"]:
            self.rondas_vistas = len(vista["rondas"])
            self._mostrar(vista, ultima_baza=True)
            self._seguir_ronda()
            self.desde = len(self.eventos)

    def terminar_mano(self, vista):
        fin = [Evento("fin_partido")] if vista["partida_terminada"] else []
        self._mostrar(vista, ultima_baza=True, extra=fin)
        if vista["partida_terminada"]:
            self.ui.permitir_menu = False
            self.ui.dibujar("¡Fin del partido!")
            return
        self.ui.seguir()


def jugar_truco(terminal, rng=random, voces=None, meta=META, motor=None, puntos=(0, 0),
                efectos=None, permitir_revancha=False):
    """Partida local: vos (asiento "J", en esta terminal) contra la CPU. El mismo `rng`
    mezcla el mazo y decide por la CPU, así una semilla reproduce la partida entera."""
    st = Estado()
    st.meta = meta
    ui = Interfaz(terminal, st, voces, motor, efectos)
    ui.vistos = tuple(puntos)
    local = JugadorLocal(ui, terminal, voces, efectos)
    mesa = Mesa({"J": local, "C": JugadorCPU(rng)}, meta=meta, rng=rng, puntos=puntos, mano="J")
    try:
        partida = mesa.jugar()
    except VolverAlMenu:
        _callar_audio(voces, efectos)
        raise
    gano = partida.ganador() == "J"
    titulo = "★ ¡GANASTE LA PARTIDA! ★" if gano else "GANÓ LA CPU"
    color = FG_GREEN if gano else FG_RED
    partida.accion_final = mostrar_cartel_final(
        terminal, motor, titulo, color, "¡Fin del partido!",
        (partida.puntos["J"], partida.puntos["C"]), partida.meta,
        rival="CPU", yo="VOS", detalle=st.mensaje,
        permitir_revancha=permitir_revancha, voces=voces, efectos=efectos)
    return partida


# ==========================================
# PARTIDA EN RED (cliente: la mesa la lleva el servidor)
# ==========================================
PAUSA_RONDA_RED = 2.5       # en red la ronda cerrada se ve este tiempo (o hasta una tecla)


class PartidaRed:
    """Juega en esta terminal la partida que lleva un servidor (propio al hostear o ajeno).

    Usa la misma pantalla y el mismo JugadorLocal que contra la CPU: lo que llega por la
    red se traduce a empezar_mano / notificar / elegir. El hilo del cliente avisa con
    terminal.despertar(); mientras se espera una tecla, lo urgente corta la espera."""

    def __init__(self, terminal, cliente, rival, voces=None, motor=None, efectos=None,
                 pausa_ronda=PAUSA_RONDA_RED, yo="VOS", meta=META):
        self.t = terminal
        self.cliente = cliente
        self.yo = yo or "VOS"
        self.st = Estado()
        self.st.rival = rival or "Rival"
        self.st.meta = meta
        self.ui = Interfaz(terminal, self.st, voces, motor, efectos)
        self.ui.al_despertar = self._al_despertar
        self.local = JugadorLocal(self.ui, terminal, voces, efectos, pausa_ronda=pausa_ronda)
        self.pendientes = collections.deque()
        self.vista = None
        self.turno = None           # la vista en la que me toca y todavía no jugué
        self.fin_pausa = None       # entre manos: cuándo reparte el servidor
        self.listo = False
        self.rival_fuera = False    # el rival se desconectó y se lo espera
        self.reconectando = None    # número de intento, mientras se reconecta
        self.aviso_temporal = ("", 0.0)
        self.cierre = None          # por qué cerró la sala el servidor (si lo dijo)

    # --- mensajes ---
    def _avisar(self, texto, segundos=4.0):
        self.aviso_temporal = (texto, time.monotonic() + segundos)

    def _texto_aviso(self):
        if self.reconectando:
            return f"Se cortó la conexión. Reconectando… (intento {self.reconectando})"
        if self.rival_fuera:
            return f"{self.st.rival} se desconectó; se lo espera unos minutos.  [Q]/[Esc] Menú"
        texto, hasta = self.aviso_temporal
        if texto and time.monotonic() >= hasta:
            self.aviso_temporal = ("", 0.0)         # vencido: deja de hacer falta el reloj
            return ""
        return texto

    def _aviso(self, m):
        """Atiende lo que solo cambia el aviso. True si ya no hace falta hacer nada más."""
        t = m["t"]
        if t == "rival" and m["estado"] == "desconectado":
            self.rival_fuera = True
            return True
        if t == "rival" and m["estado"] == "volvio":
            self.rival_fuera = False
            self._avisar(f"{self.st.rival} volvió a la partida.")
            return True
        if t == "_red" and m["estado"] == "reconectando":
            self.reconectando = m["intento"]
            return True
        if t == "_red" and m["estado"] == "reconectado":
            self.reconectando = None
            self._avisar("Conexión recuperada.")
            return True
        if t == "sala":
            if m.get("rival"):
                self.st.rival = m["rival"]
            if m.get("meta"):
                self.st.meta = m["meta"]
            return True
        if t == "error":
            if m["codigo"] in ("viejo", "accion_invalida", "fuera_de_tiempo"):
                self._avisar("Esa jugada ya no valía: elegí de nuevo.")
            elif m["codigo"] in ("sala_inactiva", "sala_vencida"):
                self.cierre = m["codigo"]
            return True
        return t in ("cerrando", "bienvenida")

    def _drenar(self):
        while True:
            m = self.cliente.recibir()
            if m is None:
                return
            if not self._aviso(m):
                self.pendientes.append(m)

    def _al_despertar(self):
        self._drenar()
        self.st.aviso = self._texto_aviso()
        return bool(self.pendientes)

    def _pie_espera(self):
        if self.fin_pausa is not None:
            resto = max(0, math.ceil(self.fin_pausa - time.monotonic()))
            if self.listo:
                return f"Listo. Esperando a {self.st.rival}… (reparte en {resto} s)"
            return f"Próxima mano en {resto} s   [Enter] seguir ya"
        if self.reconectando or self.rival_fuera:
            return "Esperando…   [Q]/[Esc] Menú"
        return f"Juega {self.st.rival}…"

    def _siguiente(self):
        """El próximo mensaje para el bucle, dibujando la mesa mientras se espera."""
        dibujado = None
        while True:
            self._drenar()
            if self.pendientes:
                return self.pendientes.popleft()
            self.st.aviso = self._texto_aviso()
            pie = self._pie_espera()
            if (pie, self.st.aviso) != dibujado:
                self.ui.dibujar(pie)
                dibujado = (pie, self.st.aviso)
            reloj = self.fin_pausa is not None or self.aviso_temporal[0] or not self.t.interactiva
            tecla = self.t.leer_tecla(espera=0.5 if reloj else None, flechas=True)
            if tecla == REDIBUJAR:
                dibujado = None
            elif tecla == "V" and self.ui.voces is not None:
                rotar_sonido(self.ui.voces, self.ui.efectos)
                dibujado = None
            elif tecla in ("Q", ESC):
                try:
                    self.ui._confirmar_menu()
                except Interrumpir:
                    pass
                dibujado = None
            elif tecla == "\n" and self.fin_pausa is not None and not self.listo:
                self.listo = True
                self.cliente.enviar({"t": "listo"})

    # --- la partida ---
    def _estado(self, m):
        vista = m["vista"]
        eventos = [Evento.from_dict(e) for e in m["eventos"]]
        self.vista = vista
        self.turno = None
        if m["tipo"] == "mano":
            self.fin_pausa, self.listo = None, False
            self.local.empezar_mano(eventos, vista)
            self.local._mostrar(vista)
        elif m["tipo"] == "accion":
            self.local.antes_de_eventos(eventos)
            self.local.notificar(eventos, vista)
            if not any(e.carta for e in eventos):
                # un canto, un quiero o los tantos se ven ya, sin esperar la jugada del rival
                # (contra la CPU no se nota porque contesta enseguida)
                self.local._mostrar(vista)
        else:
            self.local.reanudar(eventos, vista)
        if vista["terminada"]:
            if not vista["partida_terminada"]:
                if m["tipo"] != "completo" or self.fin_pausa is None:
                    self.listo = False
                self.fin_pausa = time.monotonic() + (m.get("pausa") or 0)
            self.local._mostrar(vista, ultima_baza=True)
        elif vista["quien_actua"] == "J":
            self.turno = vista

    def _cartel_final(self, titulo, color, subtitulo, detalle):
        self.cliente.cerrar(chau=False)
        self.ui.al_despertar = None
        mostrar_cartel_final(
            self.t, self.ui.motor, titulo, color, subtitulo,
            (self.st.pts_jug, self.st.pts_cpu), self.st.meta,
            rival=self.st.rival, yo=self.yo, detalle=detalle,
            voces=self.ui.voces, efectos=self.ui.efectos)

    def jugar(self):
        """Juega hasta el final. Devuelve (motivo, puntos vos-rival): motivo es "fin",
        "se_fue", "perdida" o "abandono"."""
        try:
            while True:
                if self.turno is not None:
                    self._drenar()
                if self.turno is not None and not self.pendientes:
                    vista = self.turno
                    try:
                        accion = self.local.elegir(vista)
                    except Interrumpir:
                        continue                 # lo nuevo se atiende y, si sigue, se vuelve a pedir
                    self.turno = None
                    self.cliente.enviar({"t": "accion", "seq": vista["seq"], "a": accion})
                    continue
                m = self._siguiente()
                t = m["t"]
                puntos = (self.st.pts_jug, self.st.pts_cpu)
                if t == "estado":
                    self._estado(m)
                    if self.vista["partida_terminada"]:
                        self.cliente.cerrar(chau=False)
                        self.local._mostrar(self.vista, ultima_baza=True, extra=[Evento("fin_partido")])
                        self.st.aviso = ""
                        self.ui.al_despertar = None
                        self.ui.permitir_menu = False
                        self.ui.dibujar("Fin del partido.")
                        gano = self.vista["partida_ganador"] == "J"
                        titulo = "★ ¡GANASTE LA PARTIDA! ★" if gano else f"GANÓ {rotulo(self.st.rival, 18)}"
                        color = FG_GREEN if gano else FG_RED
                        mostrar_cartel_final(
                            self.t, self.ui.motor, titulo, color, "¡Fin del partido!",
                            (self.st.pts_jug, self.st.pts_cpu), self.st.meta,
                            rival=self.st.rival, yo=self.yo, detalle=self.st.mensaje,
                            voces=self.ui.voces, efectos=self.ui.efectos)
                        return "fin", (self.st.pts_jug, self.st.pts_cpu)
                elif t == "rival" and m["estado"] == "se_fue":
                    self._cartel_final("★ ¡GANASTE LA PARTIDA! ★", FG_GREEN,
                                       f"{rotulo(self.st.rival, 14)} SE FUE",
                                       f"{self.st.rival} se fue de la partida.")
                    return "se_fue", puntos
                elif t == "_red" and m["estado"] == "perdida":
                    motivo = m.get("motivo")
                    texto = red.texto_error(self.cierre) if self.cierre else {
                        "cerrando": "La sala se cerró.",
                        "rechazada": "La sala ya no existe (¿el que hostea cerró el juego?).",
                        "sin_respuesta": "No se pudo volver a conectar con la sala."
                    }.get(motivo, "Se perdió la conexión con la sala.")
                    self._cartel_final("SE CORTÓ LA CONEXIÓN", FG_GOLD, "Partida interrumpida", texto)
                    return "perdida", puntos
                elif t == "_abandono":
                    _callar_audio(self.ui.voces, self.ui.efectos)
                    self.cliente.cerrar(chau=True)
                    return "abandono", puntos
        except VolverAlMenu:
            _callar_audio(self.ui.voces, self.ui.efectos)
            self.cliente.cerrar(chau=True)
            return "abandono", (self.st.pts_jug, self.st.pts_cpu)


# ==========================================
# CONFIGURACIÓN (nombre y última dirección)
# ==========================================
def ruta_config():
    if os.environ.get("TRUCO_CONFIG"):
        return os.environ["TRUCO_CONFIG"]
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "truco", "config.json")


def leer_config(ruta=None):
    ruta = ruta or ruta_config()
    try:
        if os.path.getsize(ruta) > 64 * 1024:
            return {}
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    cfg = {}
    nombre = red.limpiar_nombre(datos.get("nombre"))
    if nombre:
        cfg["nombre"] = nombre
    for clave in ("ultima_direccion", "ultimo_servidor"):
        ultima = datos.get(clave)
        if isinstance(ultima, str) and len(ultima) <= 260:
            cfg[clave] = red.limpiar_texto(ultima, 260)
    return cfg


def guardar_config(cfg, ruta=None):
    ruta = ruta or ruta_config()
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta + ".tmp", "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        os.replace(ruta + ".tmp", ruta)
        return True
    except OSError:
        return False


# ==========================================
# PANTALLAS DEL MENÚ (mismo paño y barras que la mesa)
# ==========================================
FG_TENUE = "\033[38;5;245m"
MENU = (
    ("cpu", "Jugar contra la CPU", True),
    ("hostear", "Hostear una sala", True),
    ("unirse", "Unirse a una sala", True),
    ("servidor", "Buscar un servidor", True),
)


def _caja_carta(motor, carta, cols, filas, fila, col, imagenes):
    """Líneas de una carta en (fila, col) del frame; en kitty/sixel la imagen va aparte."""
    if motor is None or motor.modo == "ascii":
        return carta_texto(carta, cols, filas)
    if motor.modo == "bloques":
        return motor.lineas_bloques(carta, cols, filas, COLOR_PALO[carta.palo])
    seq = motor.imagen(carta, cols, filas)
    if seq:
        imagenes.append((fila, col, seq))
    return [" " * cols] * filas


def armar_pantalla(cols, filas, titulo, cuerpo, pie, motor=None, cartas=True):
    """(líneas, imágenes) de una pantalla del menú: barra de título, el `cuerpo` (líneas
    con ANSI) centrado sobre el paño y, si entran, el ancho de espadas y el de bastos."""
    ancho = max(24, min(cols, ANCHO_MAX))
    interior = max(3, filas - 2)
    # en una terminal muy angosta, las líneas que no entran pierden el color y se recortan
    cuerpo = [l if ancho_visible(l) <= ancho else recortar(quitar_ansi(l).strip(), ancho)
              for l in list(cuerpo)[:interior]]
    ancho_cuerpo = max([ancho_visible(l) for l in cuerpo] + [0])
    x0 = max(0, (ancho - ancho_cuerpo) // 2)
    y0 = max(0, (interior - len(cuerpo)) // 2)
    piezas = [[] for _ in range(interior)]
    for i, linea in enumerate(cuerpo):
        piezas[y0 + i].append((x0, linea))
    imagenes = []
    hueco = x0
    if cartas:
        for w in (16, 14, 12, 10, 8):
            r = _filas_para(motor, w)
            if hueco >= w + 4 and interior >= r + 2:
                yc = (interior - r) // 2
                for carta, xc in ((Carta(1, "Espadas"), (hueco - w) // 2),
                                  (Carta(1, "Bastos"), ancho - hueco + (hueco - w + 1) // 2)):
                    caja = _caja_carta(motor, carta, w, r, 1 + yc, xc, imagenes)
                    for k, linea in enumerate(caja):
                        piezas[yc + k].append((xc, linea))
                break
    lineas = [_fila(recortar(f" TRUCO ARGENTINO │ {titulo} ", ancho), BG_HEADER, ancho, "centro",
                    FG_GOLD + BOLD)]
    lineas += [_componer(ancho, p) for p in piezas]
    lineas.append(_fila(" " + recortar(pie, ancho - 2), BG_HEADER, ancho, "izq", FG_CYAN + BOLD))
    return lineas, imagenes


class Pantalla:
    """Dibuja las pantallas del menú con el mismo cuidado que la mesa (imágenes, cambios de
    tamaño, centrado)."""

    def __init__(self, terminal, motor=None):
        self.t = terminal
        self.motor = motor
        self._previo = None

    def dibujar(self, titulo, cuerpo, pie, cartas=True):
        cols, filas = self.t.tamano()
        if callable(cuerpo):
            cuerpo = cuerpo(cols, filas)
        modo = self.motor.modo if self.motor else "ascii"
        actual = (cols, filas, modo)
        limpiar = actual != self._previo        # también el primer dibujo de esta pantalla
        if self.motor and limpiar:
            # \033[2J: ghostty descarta los datos de las imágenes kitty ya mandadas (por
            # ejemplo los anchos del menú), así que hay que volver a transmitirlas
            self.motor.kitty_olvidar()
        lineas, imagenes = armar_pantalla(cols, filas, titulo, cuerpo, pie, self.motor, cartas)
        antes = "\033[2J" if limpiar else ""
        if self.motor:
            antes += self.motor.antes_de_dibujar()
        self._previo = actual
        mx = max(0, (cols - ancho_visible(lineas[0])) // 2)
        if mx:
            lineas = [f"\033[{mx}C" + l for l in lineas]
        despues = "".join(f"\033[{f + 1};{c + 1 + mx}H{seq}" for f, c, seq in imagenes)
        self.t.mostrar(lineas, antes, despues)


def _opcion(texto, ancho, elegida=False, activa=True, nota=""):
    if elegida:
        return BG_ORO_BARRA + FG_TINTA + BOLD + rellenar(" ▶ " + texto, ancho) + RESET
    color = FG_WHITE + BOLD if activa else FG_TENUE
    fin = (FG_GOLD + nota + RESET) if nota else ""
    return color + rellenar("   " + texto, ancho - ancho_visible(nota)) + RESET + fin


def _opcion_sala(sala, ancho, elegida):
    meta = sala.get("meta")
    etq = f"{sala['nombre']} ({meta} pts)" if meta else sala["nombre"]
    dire = f"{sala['ip']}:{sala['puerto']} "
    izq = max(1, ancho - len(dire))
    if elegida:
        return BG_ORO_BARRA + FG_TINTA + BOLD + rellenar(" ▶ " + recortar(etq, max(1, izq - 4)), izq) + dire + RESET
    return FG_WHITE + BOLD + rellenar("   " + recortar(etq, max(1, izq - 4)), izq) + RESET + FG_TENUE + dire + RESET


def _centrado(texto, ancho, color=FG_WHITE):
    return color + rellenar(recortar(texto, ancho), ancho, "centro") + RESET


METAS_MENU = (
    (18, "A 18 puntos", "9 malas y 9 buenas"),
    (30, "A 30 puntos", "15 malas y 15 buenas"),
)


def cuerpo_meta(elegido, modo_texto, ancho=48):
    cuerpo = [
        _centrado(modo_texto, ancho, FG_CYAN + BOLD),
        _centrado("¿A cuántos puntos jugamos?", ancho, FG_GOLD + BOLD),
        "",
    ]
    for i, (_, texto, desc) in enumerate(METAS_MENU):
        cuerpo.append(_opcion(f"{i + 1}  {texto}", ancho, i == elegido, True, f"{desc} "))
    return cuerpo


def elegir_meta(pantalla, modo_texto, defecto=META):
    """Selector de objetivo (18 o 30 puntos). Devuelve 18, 30 o None (Esc)."""
    elegido = 0 if defecto == 18 else 1
    pie = "↑↓ elegir   Enter aceptar   1-2 directo   Esc volver"
    while True:
        pantalla.dibujar("PUNTOS", cuerpo_meta(elegido, modo_texto), pie)
        tecla = pantalla.t.leer_tecla(flechas=True)
        if tecla in (ARRIBA, ABAJO, IZQUIERDA, DERECHA):
            elegido = 1 - elegido
        elif tecla == "1":
            return 18
        elif tecla == "2":
            return 30
        elif tecla == "\n":
            return METAS_MENU[elegido][0]
        elif tecla in ("Q", ESC):
            return None


def cuerpo_cartel_final(titulo_cartel, color_titulo, subtitulo, puntos, meta, rival="CPU",
                        yo="VOS", detalle="", ancho=50, alto_max=None):
    """Caja destacada y centrada para anunciar el ganador y el marcador final."""
    ancho = max(24, min(ancho, 56))
    interior = ancho - 2
    pj, pc = puntos
    yo_r = "VOS" if yo == "VOS" else rotulo(yo, 12)
    riv_r = rotulo(rival, 12)
    marcador = f"{yo_r}  {pj}  —  {pc}  {riv_r}"
    if ancho_visible(marcador) > interior - 2:
        marcador = f"{yo_r[:6]} {pj} - {pc} {riv_r[:6]}"
    borde = FG_GOLD + BOLD

    def fila_caja(texto="", color=FG_WHITE):
        if not texto:
            return f"{borde}║{RESET}{BG_HEADER}{' ' * interior}{RESET}{borde}║{RESET}"
        contenido = rellenar(recortar(texto, interior - 2), interior, "centro")
        return f"{borde}║{RESET}{BG_HEADER}{color}{contenido}{RESET}{borde}║{RESET}"

    top = f"{borde}╔{'═' * interior}╗{RESET}"
    sep = f"{borde}╟{'─' * interior}╢{RESET}"
    bot = f"{borde}╚{'═' * interior}╝{RESET}"
    detalles = textwrap.wrap(detalle, max(12, interior - 4))[:2] if detalle else []
    compacto = alto_max is not None and alto_max < 11
    cuerpo = [top]
    if not compacto:
        cuerpo.append(fila_caja())
    cuerpo.append(fila_caja(titulo_cartel, color_titulo + BOLD))
    if subtitulo and (alto_max is None or alto_max >= 7):
        cuerpo.append(fila_caja(subtitulo, FG_GOLD))
    if not compacto:
        cuerpo.append(fila_caja())
    cuerpo.append(sep)
    if not compacto:
        cuerpo.append(fila_caja())
    cuerpo.append(fila_caja(marcador, FG_WHITE + BOLD))
    cuerpo.append(fila_caja(f"Partido a {meta} puntos", FG_CYAN))
    if not compacto:
        cuerpo.append(fila_caja())
    if detalles and (alto_max is None or len(cuerpo) + len(detalles) + 2 <= alto_max):
        for linea in detalles:
            cuerpo.append(fila_caja(linea, FG_GRAY))
        if alto_max is None or len(cuerpo) + 2 <= alto_max:
            cuerpo.append(fila_caja())
    cuerpo.append(bot)
    return cuerpo


def mostrar_cartel_final(terminal, motor, titulo_cartel, color_titulo, subtitulo, puntos,
                         meta, rival="CPU", yo="VOS", detalle="", permitir_revancha=False,
                         voces=None, efectos=None):
    """Muestra el cartel destacado de fin de partida hasta que el jugador elige seguir.
    Devuelve "jugar" (si se habilitó revancha y eligió [J]) o "menu"."""
    pantalla = Pantalla(terminal, motor)
    if permitir_revancha:
        pie = "[J] Volver a jugar   [Enter]/[Esc] Menú principal"
    else:
        pie = "[Enter]/[Esc] Volver al menú principal"
    while True:
        pantalla.dibujar(
            "FIN DEL PARTIDO",
            lambda cols, filas: cuerpo_cartel_final(
                titulo_cartel, color_titulo, subtitulo, puntos, meta,
                rival=rival, yo=yo, detalle=detalle,
                ancho=min(50, max(24, min(cols, ANCHO_MAX) - 4)),
                alto_max=max(5, filas - 2)),
            pie, cartas=True)
        try:
            tecla = terminal.leer_tecla(flechas=True)
        except TypeError:
            tecla = terminal.leer_tecla()
        if tecla == REDIBUJAR:
            continue
        if tecla == "V" and voces is not None:
            rotar_sonido(voces, efectos)
            continue
        if permitir_revancha and tecla == "J":
            return "jugar"
        if tecla in ("\n", ESC, "Q"):
            return "menu"
        if not terminal.interactiva and tecla not in (SIN_TECLA, ARRIBA, ABAJO, IZQUIERDA, DERECHA, ""):
            return "menu"


def cuerpo_menu(elegido, nombre, aviso="", ancho=46):
    cuerpo = [_centrado("Elegí cómo jugar", ancho, FG_GOLD + BOLD), ""]
    for i, (clave, texto, activa) in enumerate(MENU):
        nota = "" if activa else "próximamente "
        cuerpo.append(_opcion(f"{i + 1}  {texto}", ancho, i == elegido, activa, nota))
    cuerpo += ["", _centrado(f"Jugás como: {nombre}" if nombre else "Todavía sin nombre", ancho, FG_CYAN + BOLD)]
    cuerpo.append(_centrado("[N] cambiar nombre", ancho, FG_TENUE))
    cuerpo += ["", _centrado(aviso, ancho, FG_GOLD + BOLD) if aviso else ""]
    return cuerpo


def menu_inicial(pantalla, cfg, aviso=""):
    """El menú inicial. Devuelve "cpu", "hostear", "unirse", "servidor" o None (salir)."""
    elegido = 0
    pie = "↑↓ elegir   Enter aceptar   1-4 directo   N nombre   Q salir"
    while True:
        pantalla.dibujar("MENÚ", cuerpo_menu(elegido, cfg.get("nombre", ""), aviso), pie)
        tecla = pantalla.t.leer_tecla(flechas=True)
        activas = [i for i, (_, _, a) in enumerate(MENU) if a]
        if tecla in (ARRIBA, ABAJO):
            paso = -1 if tecla == ARRIBA else 1
            elegido = activas[(activas.index(elegido) + paso) % len(activas)]
        elif tecla in ("1", "2", "3", "4") or tecla == "\n":
            i = elegido if tecla == "\n" else int(tecla) - 1
            clave, texto, activa = MENU[i]
            if activa:
                return clave
            aviso = "Todavía no está disponible."
        elif tecla == "N":
            nombre = pedir_nombre(pantalla, cfg, forzar=True)
            if nombre:
                aviso = f"Listo, ahora sos {nombre}."
        elif tecla in ("Q", ESC):
            return None


def pedir_texto(pantalla, titulo, pregunta, ayuda, inicial="", maximo=red.MAX_NOMBRE,
                limpiar=red.limpiar_nombre, error_vacio="Escribí algo.", aviso=""):
    """Una línea de texto (nombre o dirección). Devuelve el texto limpio o None (Esc).
    `aviso` se muestra como error al empezar (por ejemplo, por qué falló la anterior)."""
    texto = inicial
    error = aviso
    ancho = 46
    while True:
        visible = ("…" + texto[-(ancho - 5):]) if len(texto) > ancho - 4 else texto
        caja = rellenar(" " + visible + FG_GOLD + "▏" + RESET + FG_TINTA, ancho - 2)
        cuerpo = [_centrado(pregunta, ancho, FG_GOLD + BOLD), _centrado(ayuda, ancho, FG_TENUE), "",
                  FG_MARCO + "╭" + "─" * (ancho - 2) + "╮" + RESET,
                  FG_MARCO + "│" + RESET + BG_CARD + FG_TINTA + BOLD + caja + RESET + FG_MARCO + "│" + RESET,
                  FG_MARCO + "╰" + "─" * (ancho - 2) + "╯" + RESET, ""]
        cuerpo += [_centrado(l, ancho, FG_RED + BOLD) for l in textwrap.wrap(error, ancho)[:3]] or [""]
        pantalla.dibujar(titulo, cuerpo, "Enter aceptar   Esc volver", cartas=True)
        tecla = pantalla.t.leer_tecla(flechas=True, crudo=True)
        if tecla == ESC:
            return None
        if tecla in (REDIBUJAR, SIN_TECLA, ARRIBA, ABAJO, IZQUIERDA, DERECHA, ""):
            continue
        for ch in red._ESCAPES.sub("", tecla):      # texto pegado: sin secuencias de escape
            if ch == "\n":
                limpio = limpiar(texto)
                if limpio:
                    return limpio
                error = error_vacio
                break
            if ch in ("\x7f", "\x08"):
                texto = texto[:-1]
            elif ch == "\x15":          # Ctrl+U: borrar todo
                texto = ""
            elif ch.isprintable() and len(texto) < maximo:
                texto += ch
                error = ""


def pedir_nombre(pantalla, cfg, forzar=False):
    """El nombre del jugador: se pide una vez y queda guardado en la configuración."""
    if cfg.get("nombre") and not forzar:
        return cfg["nombre"]
    nombre = pedir_texto(pantalla, "TU NOMBRE", "¿Cómo te llamás?",
                         f"Tu rival lo ve en la mesa. Hasta {red.MAX_NOMBRE} letras.",
                         cfg.get("nombre", ""))
    if nombre:
        cfg["nombre"] = nombre
        guardar_config(cfg)
    return nombre


def _configurar_log_servidor():
    """El servidor embebido escribe en ~/.cache/truco/servidor.log (nunca en la pantalla)."""
    import logging
    lg = logging.getLogger("truco.servidor")
    lg.propagate = False
    _cerrar_log_servidor()
    try:
        os.makedirs(CARPETA_CACHE, exist_ok=True)
        h = logging.FileHandler(os.path.join(CARPETA_CACHE, "servidor.log"), encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        return h
    except OSError:
        h = logging.NullHandler()
        lg.addHandler(h)
        return h


def _cerrar_log_servidor(handler=None):
    """Cierra y quita los handlers de log del servidor embebido (libera servidor.log)."""
    import logging
    lg = logging.getLogger("truco.servidor")
    objetivos = [handler] if handler is not None else list(lg.handlers)
    for h in objetivos:
        if h is None:
            continue
        try:
            lg.removeHandler(h)
        except Exception:
            pass
        try:
            h.flush()
        except Exception:
            pass
        try:
            h.close()
        except Exception:
            pass


def _resumen(motivo, puntos, rival):
    pj, pc = puntos
    if motivo == "fin":
        if pj > pc:
            return f"Última partida: le ganaste {pj} a {pc} a {rival}."
        return f"Última partida: {rival} ganó {pc} a {pj}."
    if motivo == "se_fue":
        return f"{rival} se fue de la partida ({pj} a {pc})."
    if motivo == "perdida":
        return f"Se cortó la conexión con {rival} ({pj} a {pc})."
    return "Saliste de la partida."


def esperar_rival(pantalla, servidor, cliente, nombre, puerto, meta=META):
    """Pantalla de sala abierta hasta que entra el rival. Devuelve su nombre o None (Esc)."""
    ips = red.ips_locales()
    ip = ips[0] if ips else "(sin red)"
    inicio = time.monotonic()
    ayuda_pedida = False
    firewall = None
    dibujado = None
    while True:
        while True:
            m = cliente.recibir()
            if m is None:
                break
            if m["t"] == "sala" and m["estado"] == "lista":
                return m["rival"] or "Rival"
            if m["t"] == "_red" and m["estado"] == "perdida":
                raise red.ErrorConexion("cerrada")
        sin_nadie = time.monotonic() - inicio > 20 and servidor.servidor.conexiones_vistas <= 1
        ver_ayuda = ayuda_pedida or sin_nadie
        if ver_ayuda and firewall is None:
            firewall = red.ayuda_firewall(puerto)
        ancho = 60
        cuerpo = [_centrado(f"Sala de {nombre} abierta: esperando rival…", ancho, FG_GOLD + BOLD),
                  _centrado(f"Partido a {meta} puntos", ancho, FG_CYAN + BOLD), "",
                  _centrado(f"Tu IP en la red:  {ip}", ancho, FG_WHITE + BOLD),
                  _centrado(f"Puerto:  {puerto}", ancho, FG_WHITE + BOLD)]
        if len(ips) > 1:
            cuerpo.append(_centrado("Otras: " + ", ".join(ips[1:4]), ancho, FG_TENUE))
        cuerpo += ["", _centrado("En la otra PC: «Unirse a una sala» y elegí tu nombre,", ancho),
                   _centrado(f"o escribí {ip}:{puerto}", ancho)]
        if ver_ayuda:
            cuerpo += ["", _centrado("¿No te encuentra? Puede ser el firewall de esta PC:", ancho,
                                     FG_GOLD + BOLD)]
            cuerpo += [_centrado(l, ancho, FG_CYAN) for l in firewall]
        pie = "[F] ayuda del firewall   Esc cancelar"
        clave = (ver_ayuda, pantalla.t.tamano())
        if clave != dibujado:
            pantalla.dibujar("SALA ABIERTA", cuerpo, pie, cartas=not ver_ayuda)
            dibujado = clave
        tecla = pantalla.t.leer_tecla(espera=1.0, flechas=True)
        if tecla in (ESC, "Q"):
            return None
        if tecla == "F":
            ayuda_pedida = not ayuda_pedida
        elif tecla == REDIBUJAR:
            dibujado = None


def hostear(terminal, pantalla, cfg, args, voces=None, motor=None, efectos=None, meta=None):
    """Abre la sala (servidor embebido), entra como un cliente más y juega. Devuelve un
    texto para el menú."""
    import truco_servidor
    nombre = args.nombre or pedir_nombre(pantalla, cfg)
    if not nombre:
        return ""
    objetivo = args.meta if meta is None else meta
    log_handler = _configurar_log_servidor()
    rng = random.Random(args.semilla) if args.semilla is not None else None
    servidor = None
    cliente = None
    try:
        for puerto in range(args.puerto, min(args.puerto + 10, 65536)):
            s = truco_servidor.ServidorEnHilo(host=args.escuchar, puerto=puerto, sala_unica=True,
                                              meta=objetivo, rng=rng, anunciar=True)
            try:
                s.iniciar()
            except OSError:
                continue
            servidor = s
            break
        if servidor is None:
            return f"No se pudo abrir la sala en el puerto {args.puerto} (¿hay otra abierta?)."
        local = "127.0.0.1" if args.escuchar in ("", "0.0.0.0") else args.escuchar
        cliente = red.ClienteRed(local, servidor.puerto, nombre, crear=True,
                                 al_llegar=terminal.despertar)
        cliente.conectar()
        rival = esperar_rival(pantalla, servidor, cliente, nombre, servidor.puerto, meta=objetivo)
        if rival is None:
            return "Cerraste la sala."
        motivo, puntos = PartidaRed(terminal, cliente, rival, voces, motor, efectos,
                                    yo=nombre, meta=objetivo).jugar()
        return _resumen(motivo, puntos, rival)
    except red.ErrorConexion as e:
        return red.texto_error(e.codigo)
    finally:
        _callar_audio(voces, efectos)
        if cliente is not None:
            cliente.cerrar(chau=True)
        if servidor is not None:
            servidor.detener()
        _cerrar_log_servidor(log_handler)


class Buscador:
    """Busca salas en la red local cada tanto, en un hilo (la pantalla no se traba)."""

    def __init__(self, al_cambiar, intervalo=2.0, buscar=None):
        self.al_cambiar = al_cambiar
        self.intervalo = intervalo
        self.buscar = buscar or red.buscar_salas
        self.salas = []
        self.vueltas = 0
        self._parar = threading.Event()
        self._ya = threading.Event()
        self._hilo = None

    def iniciar(self):
        self._hilo = threading.Thread(target=self._bucle, name="truco-buscar", daemon=True)
        self._hilo.start()

    def otra_vez(self):
        self._ya.set()

    def _bucle(self):
        while not self._parar.is_set():
            try:
                salas = self.buscar(espera=0.8)
            except OSError:
                salas = []
            self.vueltas += 1
            if salas != self.salas or self.vueltas == 1:
                self.salas = salas
                self.al_cambiar()
            self._ya.wait(self.intervalo)
            self._ya.clear()

    def detener(self):
        self._parar.set()
        self._ya.set()
        if self._hilo is not None:
            self._hilo.join(2.0)


def conectar_y_jugar(terminal, pantalla, cfg, nombre, host, puerto, sala=None, voces=None,
                     motor=None, efectos=None, recordar="ultima_direccion", meta=META,
                     esquema="tcp", ruta="/"):
    """Entra a la sala de `host:puerto` (o WebSocket) y juega. Devuelve (texto para el menú, jugó)."""
    dest = red.Destino(esquema, host, puerto, ruta)
    etiqueta = f"{host}:{puerto}" if esquema == "tcp" else red.formatear_destino(dest)
    pantalla.dibujar("UNIRSE", [_centrado(f"Conectando con {etiqueta}…", 50, FG_GOLD + BOLD)],
                     "Ctrl+C salir", cartas=False)
    cliente = red.ClienteRed(host, puerto, nombre, sala=sala, al_llegar=terminal.despertar,
                             esquema=esquema, ruta=ruta)
    try:
        cliente.conectar(espera=6.0)
    except red.ErrorConexion as e:
        return red.texto_error(e.codigo), False
    try:
        if recordar:
            cfg[recordar] = _direccion(host, puerto) if esquema == "tcp" else red.formatear_destino(dest)
            guardar_config(cfg)
        rival = None
        meta_sala = meta
        fin = time.monotonic() + 15
        while rival is None and time.monotonic() < fin:
            m = cliente.recibir(0.2)
            if m and m["t"] == "sala" and m["estado"] == "lista":
                rival = m["rival"] or "Rival"
                meta_sala = m.get("meta") or meta_sala
            elif m and m["t"] == "_red" and m["estado"] == "perdida":
                return red.texto_error("cerrada"), False
        if rival is None:
            return "La sala no arrancó la partida.", False
        motivo, puntos = PartidaRed(terminal, cliente, rival, voces, motor, efectos,
                                    yo=nombre, meta=meta_sala).jugar()
        return _resumen(motivo, puntos, rival), True
    finally:
        _callar_audio(voces, efectos)
        cliente.cerrar(chau=True)


def unirse(terminal, pantalla, cfg, args, destino=None, voces=None, motor=None, efectos=None):
    """Lista las salas de la red local (o usa `destino`) y entra a la elegida."""
    nombre = args.nombre or pedir_nombre(pantalla, cfg)
    if not nombre:
        return ""
    jugar = dict(voces=voces, motor=motor, efectos=efectos)
    if destino:
        try:
            host, puerto = red.separar_direccion(destino, red.PUERTO)
        except red.ErrorConexion as e:
            return red.texto_error(e.codigo)
        return conectar_y_jugar(terminal, pantalla, cfg, nombre, host, puerto, **jugar)[0]
    buscador = Buscador(terminal.despertar)
    buscador.iniciar()
    elegido = 0
    aviso = ""
    ancho = 56
    try:
        while True:
            salas = list(buscador.salas)
            elegido = min(elegido, max(0, len(salas) - 1))
            cuerpo = [_centrado("Salas en la red local", ancho, FG_GOLD + BOLD), ""]
            if salas:
                for i, s in enumerate(salas):
                    cuerpo.append(_opcion_sala(s, ancho, i == elegido))
            elif buscador.vueltas == 0:
                cuerpo.append(_centrado("Buscando…", ancho, FG_TENUE))
            else:
                cuerpo += [_centrado("Todavía no hay ninguna sala.", ancho),
                           _centrado("¿La otra PC ya eligió «Hostear una sala»?", ancho, FG_TENUE),
                           _centrado("Si no aparece, escribí su IP con [I].", ancho, FG_TENUE)]
            cuerpo += ["", _centrado("[I] o un número: escribir IP:puerto a mano", ancho, FG_CYAN + BOLD)]
            if aviso:
                cuerpo += ["", _centrado(aviso, ancho, FG_RED + BOLD)]
            pantalla.dibujar("UNIRSE", cuerpo, "↑↓ elegir   Enter unirse   I IP a mano   R buscar   Esc volver")
            tecla = terminal.leer_tecla(flechas=True)
            if tecla in (ESC, "Q"):
                return ""
            if tecla in (ARRIBA, ABAJO) and salas:
                elegido = (elegido + (-1 if tecla == ARRIBA else 1)) % len(salas)
            elif tecla == "R":
                buscador.otra_vez()
            elif tecla == "\n" and salas:
                s = salas[elegido]
                aviso, jugo = conectar_y_jugar(terminal, pantalla, cfg, nombre, s["ip"], s["puerto"],
                                               s["sala"], meta=s.get("meta") or META, **jugar)
                if jugo:
                    return aviso
            elif tecla == "I" or (len(tecla) == 1 and tecla.isdigit()):
                # [I], o directamente el primer número de la IP
                inicial = tecla if tecla.isdigit() else cfg.get("ultima_direccion", "")
                texto = pedir_texto(pantalla, "UNIRSE", "IP del que hostea",
                                    f"Ejemplo: 192.168.1.20 o 192.168.1.20:{red.PUERTO}",
                                    inicial, maximo=60, limpiar=lambda x: red.limpiar_texto(x, 60))
                if not texto:
                    continue
                try:
                    host, puerto = red.separar_direccion(texto, red.PUERTO)
                except red.ErrorConexion as e:
                    aviso = red.texto_error(e.codigo)
                    continue
                aviso, jugo = conectar_y_jugar(terminal, pantalla, cfg, nombre, host, puerto, **jugar)
                if jugo:
                    return aviso
    finally:
        buscador.detener()


def _direccion(host, puerto):
    host = f"[{host}]" if ":" in host else host
    return host if puerto == red.PUERTO else f"{host}:{puerto}"


def _codigo_grande(codigo, ancho):
    """El código de la sala en una caja, con las letras separadas (para dictarlo)."""
    letras = "  ".join(red.mostrar_codigo(codigo)).replace("     ", "   ")
    w = len(letras) + 6
    marco = FG_MARCO + "╭" + "─" * (w - 2) + "╮" + RESET, FG_MARCO + "╰" + "─" * (w - 2) + "╯" + RESET
    medio = (FG_MARCO + "│" + RESET + BG_CARD + FG_TINTA + BOLD + "  " + letras + "  " + RESET
             + FG_MARCO + "│" + RESET)
    pad = " " * max(0, (ancho - w) // 2)
    return [pad + marco[0], pad + medio, pad + marco[1]]


def esperar_rival_servidor(pantalla, cliente, nombre, direccion):
    """Sala creada en un servidor: muestra el código hasta que entra el rival. Devuelve
    (nombre, meta), None si se cancela (Esc) o lanza ErrorConexion si la sala vence o se corta."""
    codigo = cliente.sala
    dibujado = None
    while True:
        while True:
            m = cliente.recibir()
            if m is None:
                break
            if m["t"] == "sala" and m["estado"] == "lista":
                return m["rival"] or "Rival", m.get("meta") or META
            if m["t"] == "error" and m["codigo"] in ("sala_vencida", "sala_inactiva"):
                raise red.ErrorConexion(m["codigo"])
            if m["t"] == "_red" and m["estado"] == "perdida":
                raise red.ErrorConexion("cerrada")
        ancho = 60
        cuerpo = [_centrado(f"Sala de {nombre} creada: esperando rival…", ancho, FG_GOLD + BOLD), "",
                  _centrado("Código de la sala", ancho, FG_WHITE + BOLD)]
        cuerpo += _codigo_grande(codigo, ancho)
        cuerpo += ["", _centrado("Dictáselo a tu rival. En su juego:", ancho),
                   _centrado("4 Buscar un servidor → " + direccion, ancho, FG_CYAN + BOLD),
                   _centrado("→ [U] Unirse con código", ancho, FG_CYAN + BOLD), "",
                   _centrado("Si nadie entra en un rato, la sala vence.", ancho, FG_TENUE)]
        clave = pantalla.t.tamano()
        if clave != dibujado:
            pantalla.dibujar("SALA EN EL SERVIDOR", cuerpo, "Esc cancelar", cartas=True)
            dibujado = clave
        tecla = pantalla.t.leer_tecla(espera=1.0, flechas=True)
        if tecla in (ESC, "Q"):
            return None
        if tecla == REDIBUJAR:
            dibujado = None


def crear_en_servidor(terminal, pantalla, nombre, dest, voces=None, motor=None,
                      efectos=None):
    """Crea una sala en el servidor, espera al rival y juega. Devuelve (aviso, jugó)."""
    direccion = red.formatear_destino(dest)
    pantalla.dibujar("SERVIDOR", [_centrado(f"Creando la sala en {direccion}…", 50, FG_GOLD + BOLD)],
                     "Ctrl+C salir", cartas=False)
    cliente = red.ClienteRed(dest.host, dest.puerto, nombre, crear=True,
                             al_llegar=terminal.despertar, esquema=dest.esquema, ruta=dest.ruta)
    try:
        cliente.conectar(espera=6.0)
    except red.ErrorConexion as e:
        return red.texto_error(e.codigo), False
    try:
        res = esperar_rival_servidor(pantalla, cliente, nombre, direccion)
        if res is None:
            return "Cerraste la sala.", False
        rival, meta_sala = res
        motivo, puntos = PartidaRed(terminal, cliente, rival, voces, motor, efectos,
                                    yo=nombre, meta=meta_sala).jugar()
        return _resumen(motivo, puntos, rival), True
    except red.ErrorConexion as e:
        return red.texto_error(e.codigo), False
    finally:
        _callar_audio(voces, efectos)
        cliente.cerrar(chau=True)


def _consultar(pantalla, dest):
    """El "info" del servidor, o un texto de error."""
    pantalla.dibujar("SERVIDOR", [_centrado(f"Conectando con {red.formatear_destino(dest)}…", 50,
                                            FG_GOLD + BOLD)], "Ctrl+C salir", cartas=False)
    try:
        info = red.consultar_servidor(dest.host, dest.puerto, espera=6.0,
                                      esquema=dest.esquema, ruta=dest.ruta)
    except red.ErrorConexion as e:
        return red.texto_error(e.codigo)
    if not info["dedicado"]:
        return red.texto_error("no_dedicado")
    return info


def buscar_servidor(terminal, pantalla, cfg, args, destino=None, voces=None, motor=None,
                    efectos=None):
    """Opción 4: pide la dirección de un servidor dedicado (recuerda la última) y ahí crea
    una sala con código o entra a una escribiendo el código."""
    nombre = args.nombre or pedir_nombre(pantalla, cfg)
    if not nombre:
        return ""
    jugar = dict(voces=voces, motor=motor, efectos=efectos)
    aviso = ""
    while True:
        # 1) la dirección del servidor
        if destino:
            texto, destino = destino, None
        else:
            texto = pedir_texto(pantalla, "BUSCAR UN SERVIDOR", "Dirección del servidor",
                                "IP:puerto o URL (ej. algo.trycloudflare.com)",
                                cfg.get("ultimo_servidor", ""), maximo=160,
                                limpiar=lambda x: red.limpiar_texto(x, 160), aviso=aviso)
            if not texto:
                return ""
        try:
            dest = red.parsear_destino(texto, red.PUERTO)
        except red.ErrorConexion as e:
            aviso = red.texto_error(e.codigo)
            continue
        info = _consultar(pantalla, dest)
        if isinstance(info, str):
            aviso = info
            continue
        cfg["ultimo_servidor"] = red.formatear_destino(dest)
        guardar_config(cfg)
        # 2) crear o unirse
        resultado = sala_en_servidor(terminal, pantalla, nombre, dest, info, **jugar)
        if resultado is not None:
            return resultado
        aviso = ""


def sala_en_servidor(terminal, pantalla, nombre, dest, info, voces=None, motor=None,
                     efectos=None):
    """Pantalla del servidor ya conectado: [C] crear sala, [U] unirse con código o (si el
    servidor la muestra) elegir de la lista. Devuelve el aviso para el menú, o None para
    volver a pedir la dirección."""
    jugar = dict(voces=voces, motor=motor, efectos=efectos)
    direccion = red.formatear_destino(dest)
    elegido = 0
    aviso = ""
    ancho = 56
    while True:
        salas = info["lista"]
        elegido = min(elegido, max(0, len(salas) - 1))
        cuerpo = [_centrado(f"Servidor {direccion}", ancho, FG_GOLD + BOLD), "",
                  _opcion("C  Crear una sala (te da un código)", ancho, activa=True),
                  _opcion("U  Unirse con un código", ancho, activa=True)]
        if info["publica"]:
            cuerpo += ["", _centrado("Salas esperando rival", ancho, FG_CYAN + BOLD)]
            if salas:
                for i, s in enumerate(salas):
                    cuerpo.append(_fila_sala(s, ancho, i == elegido))
            else:
                cuerpo.append(_centrado("Ninguna por ahora.", ancho, FG_TENUE))
        if info["lleno"]:
            cuerpo += ["", _centrado("El servidor está lleno: no se pueden crear salas.", ancho,
                                     FG_GOLD + BOLD)]
        if aviso:
            cuerpo += [""] + [_centrado(l, ancho, FG_RED + BOLD) for l in textwrap.wrap(aviso, ancho)[:3]]
        pie = "C crear   U unirse con código   " + (
            "↑↓ Enter unirse   R actualizar   " if info["publica"] else "") + "Esc volver"
        pantalla.dibujar("SERVIDOR", cuerpo, pie)
        tecla = terminal.leer_tecla(flechas=True)
        if tecla in (ESC, "Q"):
            return None
        jugo = False
        if tecla in ("C", "1"):
            aviso, jugo = crear_en_servidor(terminal, pantalla, nombre, dest, **jugar)
        elif tecla in ("U", "2"):
            codigo = pedir_texto(pantalla, "UNIRSE CON CÓDIGO", "Código de la sala",
                                 "Las 6 letras y números que te dictaron",
                                 maximo=9, limpiar=lambda x: red.normalizar_codigo(x) or "",
                                 error_vacio=red.texto_error("codigo"))
            if codigo:
                aviso, jugo = conectar_y_jugar(terminal, pantalla, None, nombre, dest.host,
                                               dest.puerto, codigo, recordar=None,
                                               esquema=dest.esquema, ruta=dest.ruta, **jugar)
        elif tecla in (ARRIBA, ABAJO) and salas:
            elegido = (elegido + (-1 if tecla == ARRIBA else 1)) % len(salas)
        elif tecla == "\n" and salas:
            aviso, jugo = conectar_y_jugar(terminal, pantalla, None, nombre, dest.host,
                                           dest.puerto, salas[elegido]["sala"], recordar=None,
                                           esquema=dest.esquema, ruta=dest.ruta, **jugar)
        elif tecla != "R":
            continue
        if jugo:
            return aviso
        nuevo = _consultar(pantalla, dest)      # la lista (y si sigue vivo)
        if isinstance(nuevo, str):
            aviso = nuevo
        else:
            info = nuevo


def _fila_sala(sala, ancho, elegida):
    cod = red.mostrar_codigo(sala["sala"]) + " "
    if elegida:
        return BG_ORO_BARRA + FG_TINTA + BOLD + rellenar(" ▶ " + sala["nombre"], ancho - len(cod)) + cod + RESET
    return FG_WHITE + BOLD + rellenar("   " + sala["nombre"], ancho - len(cod)) + RESET + FG_TENUE + cod + RESET


def correr_menu(terminal, motor, voces, efectos, args, cfg, inicial=None):
    """El menú y lo que se elija en él, hasta salir. `inicial` saltea el menú la 1ª vez."""
    pantalla = Pantalla(terminal, motor)
    aviso = ""
    meta_menu = args.meta if args.meta in (18, 30) else META
    while True:
        desde_menu = inicial is None
        eleccion, inicial = (inicial or menu_inicial(pantalla, cfg, aviso)), None
        aviso = ""
        pantalla = Pantalla(terminal, motor)        # otra pantalla: se limpia todo
        if eleccion is None:
            return
        if eleccion == "cpu":
            meta = elegir_meta(pantalla, "Jugar contra la CPU", meta_menu) if desde_menu else args.meta
            if meta is None:
                continue
            meta_menu = meta
            while True:
                rng = random.Random(args.semilla) if args.semilla is not None else random
                try:
                    p = jugar_truco(terminal, rng=rng, voces=voces, motor=motor, meta=meta,
                                    efectos=efectos, permitir_revancha=True)
                except VolverAlMenu:
                    aviso = "Saliste de la partida."
                    break
                aviso = _resumen("fin", (p.puntos["J"], p.puntos["C"]), "la CPU")
                if getattr(p, "accion_final", "menu") != "jugar":
                    break
        elif eleccion == "hostear":
            meta = elegir_meta(pantalla, "Hostear una sala", meta_menu) if desde_menu else args.meta
            if meta is None:
                continue
            meta_menu = meta
            pantalla = Pantalla(terminal, motor)
            aviso = hostear(terminal, pantalla, cfg, args, voces, motor, efectos, meta=meta)
        elif eleccion == "unirse":
            destino, args.unirse = args.unirse, None
            aviso = unirse(terminal, pantalla, cfg, args, destino, voces, motor, efectos)
        elif eleccion == "servidor":
            destino, args.servidor = getattr(args, "servidor", None), None
            aviso = buscar_servidor(terminal, pantalla, cfg, args, destino, voces, motor, efectos)
        pantalla = Pantalla(terminal, motor)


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
        description="Truco argentino en la terminal: contra la CPU o en red. Sin opciones, "
                    "abre el menú.",
        epilog="Teclas: 1-3 jugar, E envido, R real envido, F falta envido, T truco/retruco/"
               "vale cuatro, S quiero, N no quiero, M mazo, Q menú. La falta envido vale lo que le "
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
    ap.add_argument("--a", dest="meta", type=int, choices=[15, 18, 30], default=META,
                    help="a cuántos puntos es el partido (15, 18 o 30; por defecto 30)")
    # prueba y capturas: empezar con un tanteador dado, "VOS,CPU"
    ap.add_argument("--puntos", default="0,0", help=argparse.SUPPRESS)
    red_args = ap.add_argument_group("menú y red (sin estas opciones se abre el menú)")
    modo = red_args.add_mutually_exclusive_group()
    modo.add_argument("--cpu", action="store_true", help="jugar contra la CPU sin pasar por el menú")
    modo.add_argument("--crear-sala", action="store_true",
                      help="hostear una sala en la red local sin pasar por el menú")
    modo.add_argument("--unirse", nargs="?", const="", metavar="IP[:PUERTO]",
                      help="unirse a una sala: con IP, directo; sin IP, la lista de la red local")
    modo.add_argument("--servidor", nargs="?", const="", metavar="DIRECCION",
                      help="ir directo a «Buscar un servidor» (con la dirección, la usa)")
    red_args.add_argument("--nombre", help="tu nombre en la mesa (queda guardado)")
    red_args.add_argument("--puerto", type=int, default=red.PUERTO,
                          help=f"puerto de la sala al hostear (por defecto {red.PUERTO})")
    red_args.add_argument("--escuchar", default="0.0.0.0", metavar="IP",
                          help="al hostear, escuchar solo en esta IP (por defecto todas)")
    args = ap.parse_args(argv)
    if not 1 <= args.puerto <= 65535:
        ap.error("--puerto va de 1 a 65535")
    try:
        puntos = tuple(int(x) for x in args.puntos.split(","))
    except ValueError:
        puntos = ()
    if len(puntos) != 2 or not all(0 <= p < args.meta for p in puntos):
        ap.error(f"--puntos espera VOS,CPU con valores de 0 a {args.meta - 1}")
    cfg = leer_config()
    if args.nombre is not None:
        args.nombre = red.limpiar_nombre(args.nombre)
        if not args.nombre:
            ap.error("--nombre: el nombre quedó vacío")
        cfg["nombre"] = args.nombre
        guardar_config(cfg)
    # --semilla y --puntos son de la partida contra la CPU (como antes del menú)
    elegido = ("hostear" if args.crear_sala else "unirse" if args.unirse is not None
               else "servidor" if args.servidor is not None else "cpu" if (args.cpu or args.semilla is not None or puntos != (0, 0)) else None)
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
                if elegido == "cpu" or (elegido is None and not terminal.interactiva):
                    # directo contra la CPU (sin terminal no hay menú: como siempre)
                    rng = random.Random(args.semilla) if args.semilla is not None else random
                    try:
                        partida = jugar_truco(terminal, rng=rng, voces=voces, motor=motor,
                                              meta=args.meta, puntos=puntos, efectos=efectos)
                    except VolverAlMenu:
                        partida = None
                        if terminal.interactiva:
                            correr_menu(terminal, motor, voces, efectos, args, cfg, None)
                else:
                    correr_menu(terminal, motor, voces, efectos, args, cfg, elegido)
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
