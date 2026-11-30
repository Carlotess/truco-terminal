"""Truco argentino 1 vs CPU en la terminal (Python estándar, colores ANSI)."""
import os
import random
import re
import shutil
import sys
import textwrap
import unicodedata

# ==========================================
# COLORES ANSI Y ESTILOS DE TERMINAL
# ==========================================
RESET = "\033[0m"
BOLD = "\033[1m"

# Fondos
BG_FELT = "\033[48;5;22m"       # Verde paño oscuro
BG_HEADER = "\033[48;5;234m"    # Gris carbón
BG_CARD = "\033[48;5;230m"      # Marfil / Crema naipe español
BG_BACK = "\033[48;5;18m"       # Azul dorso de carta
BG_SLOT = "\033[48;5;28m"       # Verde ranura de mesa

# Textos
FG_WHITE = "\033[38;5;255m"
FG_GOLD = "\033[38;5;220m"
FG_RED = "\033[38;5;203m"
FG_GREEN = "\033[38;5;84m"
FG_CYAN = "\033[38;5;51m"
FG_GRAY = "\033[38;5;250m"
FG_BACK = "\033[38;5;117m"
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
# DIBUJO DE CARTAS (17 x 11)
# ==========================================
CARTA_ANCHO = 17           # con marco
CARTA_ALTO = 11
INTERIOR = CARTA_ANCHO - 2  # 15 columnas útiles
FILAS_ARTE = 7             # entre la etiqueta superior y la inferior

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
    filas.append(NOMBRE_FIGURA[numero].center(INTERIOR))
    return filas


def _centrar_cada(lineas, ancho=INTERIOR):
    return [rellenar(l, ancho, "centro") for l in lineas]


def arte_carta(numero, palo):
    """Devuelve FILAS_ARTE líneas de exactamente INTERIOR columnas visibles."""
    pip = PIP[palo]
    if numero == 1:
        return _centrar_cada(ANCHOS[palo])
    if numero in CUERPOS:
        return figura(numero, palo)
    filas = []
    disposicion = DISPOSICION[numero]
    for f in range(FILAS_ARTE):
        fila = [" "] * INTERIOR
        for pos in disposicion.get(f, ""):
            c = _COL[pos]
            fila[c:c + len(pip)] = list(pip)
        filas.append("".join(fila))
    return filas


def _etiqueta(numero):
    return {1: "1", 10: "10", 11: "11", 12: "12"}.get(numero, str(numero))


def render_carta(carta, oculta=False, vacia=False):
    """Genera una carta de CARTA_ALTO líneas x CARTA_ANCHO columnas visibles."""
    borde_sup = "┌" + "─" * INTERIOR + "┐"
    borde_inf = "└" + "─" * INTERIOR + "┘"

    if vacia:
        c = BG_SLOT + FG_GRAY
        sup = "╭" + "╌" * INTERIOR + "╮"
        inf = "╰" + "╌" * INTERIOR + "╯"
        medio = [" " * INTERIOR] * (CARTA_ALTO - 2)
        medio[(CARTA_ALTO - 2) // 2] = "MESA".center(INTERIOR)
        cuerpo = [sup] + ["┆" + m + "┆" for m in medio] + [inf]
        return [f"{c}{l}{RESET}" for l in cuerpo]

    if oculta:
        c = BG_BACK + FG_BACK
        trama = [
            "╳╳╳╳╳╳╳╳╳╳╳╳╳╳╳",
            "╳╳╳╳╳╳╳╳╳╳╳╳╳╳╳",
            "╳╳┌─────────┐╳╳",
            "╳╳│         │╳╳",
            "╳╳│  TRUCO  │╳╳",
            "╳╳│         │╳╳",
            "╳╳└─────────┘╳╳",
            "╳╳╳╳╳╳╳╳╳╳╳╳╳╳╳",
            "╳╳╳╳╳╳╳╳╳╳╳╳╳╳╳",
        ]
        cuerpo = [borde_sup] + ["│" + t + "│" for t in trama] + [borde_inf]
        return [f"{c}{l}{RESET}" for l in cuerpo]

    fg = COLOR_PALO[carta.palo]
    marco = BG_CARD + FG_MARCO
    v = "│"
    if (carta.numero, carta.palo) in BRAVAS:
        marco = BG_ORO + FG_MARCO_BRAVA + BOLD
        v = "║"
        borde_sup = "╔" + "═" * INTERIOR + "╗"
        borde_inf = "╚" + "═" * INTERIOR + "╝"
    tinta = BG_CARD + fg + BOLD
    num = _etiqueta(carta.numero)
    pip = PIP[carta.palo]
    sup = f" {num:<2}{' ' * (INTERIOR - 6 - 1)}{pip} "
    inf = f" {pip}{' ' * (INTERIOR - 6 - 1)}{num:>2} "
    arte = arte_carta(carta.numero, carta.palo)
    lineas = [f"{marco}{borde_sup}{RESET}"]
    for interior in [sup] + arte + [inf]:
        lineas.append(f"{marco}{v}{RESET}{tinta}{interior}{RESET}{marco}{v}{RESET}")
    lineas.append(f"{marco}{borde_inf}{RESET}")
    return lineas


def render_dorso_mini(n):
    """Mano de la CPU en modo compacto: una sola línea."""
    return "  ".join(f"{BG_BACK}{FG_BACK}[╳╳╳]{RESET}" for _ in range(n))


def combinar_cartas_horizontal(lista_cartas_render, separacion="    "):
    if not lista_cartas_render:
        return []
    alto = len(lista_cartas_render[0])
    return [separacion.join(c[f] for c in lista_cartas_render) for f in range(alto)]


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
# ESTADO Y DIBUJO DEL TABLERO
# ==========================================
ANCHO_MAX = 84
ANCHO_MIN = 66
NOMBRES_APUESTA = {1: "1 pt (Simple)", 2: "2 pts (TRUCO)", 3: "3 pts (RETRUCO)", 4: "4 pts (VALE 4)"}


class Estado:
    def __init__(self):
        self.pts_jug = 0
        self.pts_cpu = 0
        self.meta = 15
        self.es_mano = True          # True: el jugador es mano
        self.num_ronda = 1
        self.rondas = []
        self.nivel_truco = 1
        self.envido_jug = 0
        self.mano_cpu = []
        self.mano_jug = []
        self.mesa_cpu = None
        self.mesa_jug = None
        self.mensaje = ""


def _fila(contenido, bg, ancho, alinear="izq", fg=""):
    """Una fila de pantalla de `ancho` columnas exactas con fondo `bg`."""
    contenido = contenido.replace(RESET, RESET + bg + fg)
    return f"{bg}{fg}{rellenar(contenido, ancho, alinear)}{RESET}"


def _bloque_cartas(cartas, ancho, sep=4):
    lineas = combinar_cartas_horizontal(cartas, " " * sep)
    return [_fila(l, BG_FELT, ancho, "centro") for l in lineas]


def armar_tablero(st, pie="", ancho=ANCHO_MAX, alto=45):
    """Arma el frame completo como lista de líneas. Se adapta al alto disponible.

    Devuelve None si la terminal es demasiado chica.
    """
    if ancho < ANCHO_MIN:
        return None
    ancho = min(ancho, ANCHO_MAX)

    def separador():
        return ("SEP", _fila("", BG_FELT, ancho))

    filas = []
    mano_txt = "VOS" if st.es_mano else "CPU"
    header = (f" TRUCO ARGENTINO │ VOS: {st.pts_jug}/{st.meta} │ CPU: {st.pts_cpu}/{st.meta}"
              f" │ MANO: {mano_txt} │ {NOMBRES_APUESTA[st.nivel_truco]} ")
    filas.append(_fila(recortar(header, ancho), BG_HEADER, ancho, "centro", FG_GOLD + BOLD))

    badges = []
    for i in range(3):
        if i < len(st.rondas):
            r = st.rondas[i]
            if r == "J":
                badges.append(f"{FG_GREEN}[R{i+1}: VOS]")
            elif r == "C":
                badges.append(f"{FG_RED}[R{i+1}: CPU]")
            else:
                badges.append(f"{FG_GOLD}[R{i+1}: PARDA]")
        else:
            badges.append(f"{FG_GRAY}[R{i+1}: ---]")
    estado_rondas = f"  Ronda {st.num_ronda}/3  │  " + "  ".join(badges)
    filas.append(_fila(estado_rondas, BG_FELT, ancho, "izq", FG_WHITE))

    # Mano CPU (completa o compacta según el alto)
    cpu_titulo = _fila("MANO DE LA CPU", BG_FELT, ancho, "centro", FG_CYAN + BOLD)
    if st.mano_cpu:
        cpu_grande = _bloque_cartas([render_carta(None, oculta=True) for _ in st.mano_cpu], ancho)
    else:
        cpu_grande = _bloque_cartas([render_carta(None, vacia=True)], ancho)
    cpu_mini = [_fila(f"MANO DE LA CPU:  {render_dorso_mini(len(st.mano_cpu)) or '(sin cartas)'}",
                      BG_FELT, ancho, "centro", FG_CYAN + BOLD)]

    resto = [separador()]
    # Mesa
    w = CARTA_ANCHO
    titulo_mesa = "CPU".center(w) + " " * 6 + "VOS".center(w)
    resto.append(_fila(titulo_mesa, BG_FELT, ancho, "centro", FG_GOLD + BOLD))
    c_cpu = render_carta(st.mesa_cpu) if st.mesa_cpu else render_carta(None, vacia=True)
    c_jug = render_carta(st.mesa_jug) if st.mesa_jug else render_carta(None, vacia=True)
    resto += _bloque_cartas([c_cpu, c_jug], ancho, sep=6)
    resto.append(separador())

    # Mano del jugador
    resto.append(_fila(f"TUS CARTAS  (Envido: {st.envido_jug} pts)", BG_FELT, ancho, "centro",
                       FG_WHITE + BOLD))
    if st.mano_jug:
        resto += _bloque_cartas([render_carta(c) for c in st.mano_jug], ancho)
        sep = 4
        etiquetas = "".join(recortar(f"[{i}] {c.nombre_corto()}", w + sep).center(w + sep)
                            for i, c in enumerate(st.mano_jug, 1))
        resto.append(_fila(etiquetas, BG_FELT, ancho, "centro", FG_GOLD + BOLD))
    else:
        resto += [_fila("", BG_FELT, ancho) for _ in range(CARTA_ALTO + 1)]
    resto.append(separador())

    # Barra de eventos (2 líneas) y pie de acciones
    msg = textwrap.wrap(st.mensaje, ancho - 2) or [""]
    msg = (msg + [""])[:2]
    if len(textwrap.wrap(st.mensaje, ancho - 2)) > 2:
        msg[1] = recortar(msg[1] + " ...", ancho - 2)
    abajo = [_fila(" " + m, BG_HEADER, ancho, "izq", FG_WHITE + BOLD) for m in msg]
    abajo.append(_fila(" " + pie, BG_HEADER, ancho, "izq", FG_CYAN + BOLD))

    def ensamblar(cpu, quitar_sep):
        cuerpo = [x for x in resto if not (quitar_sep and isinstance(x, tuple))]
        cuerpo = [x[1] if isinstance(x, tuple) else x for x in cuerpo]
        return filas + cpu + cuerpo + abajo

    for cpu, quitar in (([cpu_titulo] + cpu_grande, False), ([cpu_titulo] + cpu_grande, True),
                        (cpu_mini, False), (cpu_mini, True)):
        frame = ensamblar(cpu, quitar)
        if len(frame) <= alto:
            return frame
    return None


def pantalla_chica(cols, filas):
    _, alto_min = ALTO_MINIMO
    texto = [
        "La terminal es demasiado chica para el tablero.",
        f"Actual: {cols}x{filas}.  Mínimo: {ANCHO_MIN}x{alto_min}  (ideal {ANCHO_MAX}x45).",
        "Agrandá la ventana y tocá una tecla.",
    ]
    ancho = max(10, min(cols, 60))
    return [recortar(t, ancho) for t in texto]


def _alto_minimo():
    st = Estado()
    st.mano_cpu = [None] * 3
    st.mano_jug = [Carta(1, "Espadas")] * 3
    for alto in range(10, 80):
        if armar_tablero(st, "", ANCHO_MAX, alto):
            return ANCHO_MIN, alto
    return ANCHO_MIN, 80


ALTO_MINIMO = _alto_minimo()


# ==========================================
# TERMINAL: frames de una sola escritura y teclas sin Enter
# ==========================================
class FinEntrada(Exception):
    """stdin se terminó (modo no interactivo)."""


REDIBUJAR = "\x00REDIBUJAR"   # "tecla" especial: la terminal cambió de tamaño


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

    # --- ciclo de vida ---
    def __enter__(self):
        if self.interactiva:
            if os.name == "nt":
                os.system("")  # habilita secuencias VT en la consola de Windows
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
            self.salida.write(RESET + "\033[?25h\033[?1049l")
            self.salida.flush()
            self._activa = False

    # --- dibujo ---
    def tamano(self):
        if not self.interactiva:
            return ANCHO_MAX, 45
        t = shutil.get_terminal_size((ANCHO_MAX, 45))
        return t.columns, t.lines

    def mostrar(self, lineas):
        """Escribe el frame entero de una vez: cursor a home + frame + borrar resto."""
        if self.interactiva:
            frame = "\033[H" + "\033[K\n".join(lineas) + "\033[K\033[J"
        else:
            frame = "\n".join(lineas) + "\n"
        self.salida.write(frame)
        self.salida.flush()

    # --- teclado ---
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
            import msvcrt
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):   # tecla especial: descartar el segundo código
                msvcrt.getwch()
                return ""
            if ch == "\x03":
                raise KeyboardInterrupt
            return "\n" if ch == "\r" else ch.upper()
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


class Interfaz:
    """Une el estado del juego con la terminal."""

    def __init__(self, terminal, estado):
        self.t = terminal
        self.st = estado

    def dibujar(self, pie=""):
        cols, filas = self.t.tamano()
        frame = armar_tablero(self.st, pie, cols, filas)
        if frame is None:
            self.t.mostrar(pantalla_chica(cols, filas))
            return False
        self.t.mostrar(frame)
        return True

    def pedir(self, pie, validas=None):
        """Dibuja y espera una tecla de `validas` (None = cualquiera)."""
        while True:
            entra = self.dibujar(pie)
            tecla = self.t.leer_tecla()
            if tecla == REDIBUJAR or not entra:
                continue        # cambió el tamaño o la terminal es chica: redibujar
            if validas is None:
                return tecla
            if tecla in validas:
                return tecla
            if tecla:
                self.st.mensaje = f"Tecla inválida ({tecla.strip() or 'Enter'}). Elegí una opción disponible."

    def seguir(self):
        self.pedir("Enter (o cualquier tecla) para seguir")


# ==========================================
# PARTIDA
# ==========================================
NOMBRES_TRUCO = {1: "TRUCO", 2: "RETRUCO", 3: "VALE CUATRO"}


def jugar_truco(terminal, rng=random):
    st = Estado()
    ui = Interfaz(terminal, st)

    while st.pts_jug < st.meta and st.pts_cpu < st.meta:
        mazo = crear_mazo(rng)
        st.mano_jug = [mazo.pop() for _ in range(3)]
        st.mano_cpu = [mazo.pop() for _ in range(3)]
        st.envido_jug = calcular_envido(st.mano_jug)
        envido_cpu = calcular_envido(st.mano_cpu)
        st.rondas = []
        st.nivel_truco = 1
        st.mesa_jug = st.mesa_cpu = None
        envido_cantado = False
        quien_canto_truco = None
        turno_jugador = st.es_mano
        fin_mano = False
        st.mensaje = "¡Nueva mano repartida! " + ("Sos mano." if st.es_mano else "La CPU es mano.")

        for num_ronda in range(1, 4):
            if fin_mano:
                break
            st.num_ronda = num_ronda
            st.mesa_jug = st.mesa_cpu = None

            for _ in range(2):
                if fin_mano:
                    break

                if turno_jugador:
                    while True:
                        n = len(st.mano_jug)
                        opciones = [f"[1-{n}] Jugar" if n > 1 else "[1] Jugar"]
                        validas = {str(i) for i in range(1, n + 1)} | {"M"}
                        if num_ronda == 1 and not envido_cantado:
                            opciones.append("[E] Envido")
                            validas.add("E")
                        if st.nivel_truco < 4 and quien_canto_truco != "J":
                            opciones.append(f"[T] {NOMBRES_TRUCO[st.nivel_truco].title()}")
                            validas.add("T")
                        opciones.append("[M] Mazo")
                        eleccion = ui.pedir("Acciones:  " + "   ".join(opciones), validas)

                        if eleccion == "M":
                            st.pts_cpu += st.nivel_truco
                            st.mensaje = f"Te fuiste al mazo. La CPU suma {st.nivel_truco} pt(s)."
                            fin_mano = True
                            break

                        elif eleccion == "E":
                            envido_cantado = True
                            if envido_cpu >= 25 or (envido_cpu >= 20 and rng.random() > 0.4):
                                if st.envido_jug > envido_cpu or (st.envido_jug == envido_cpu and st.es_mano):
                                    st.pts_jug += 2
                                    st.mensaje = (f"Cantaste ENVIDO. CPU: ¡Quiero! ({envido_cpu}) vs vos "
                                                  f"({st.envido_jug}) -> ¡GANASTE +2 PTS!")
                                else:
                                    st.pts_cpu += 2
                                    st.mensaje = (f"Cantaste ENVIDO. CPU: ¡Quiero! ({envido_cpu}) vs vos "
                                                  f"({st.envido_jug}) -> Ganó la CPU (+2 pts).")
                            else:
                                st.pts_jug += 1
                                st.mensaje = "Cantaste ENVIDO. CPU: No quiero. -> ¡Sumás +1 pt!"
                            if st.pts_jug >= st.meta or st.pts_cpu >= st.meta:
                                fin_mano = True
                                break

                        elif eleccion == "T":
                            canto = NOMBRES_TRUCO[st.nivel_truco]
                            fuerza_cpu = sum(c.poder for c in st.mano_cpu) / (len(st.mano_cpu) or 1)
                            if fuerza_cpu >= 7 or rng.random() > 0.45:
                                st.nivel_truco += 1
                                quien_canto_truco = "J"
                                st.mensaje = f"Cantaste {canto}. CPU: ¡QUIERO! Ahora se juegan {st.nivel_truco} puntos."
                            else:
                                st.pts_jug += st.nivel_truco
                                st.mensaje = f"Cantaste {canto}. CPU: No quiero. -> ¡Ganaste +{st.nivel_truco} pt(s)!"
                                fin_mano = True
                                break

                        else:
                            st.mesa_jug = st.mano_jug.pop(int(eleccion) - 1)
                            st.mensaje = f"Jugaste: {st.mesa_jug.nombre_corto()}"
                            turno_jugador = False
                            break

                else:
                    # Turno CPU: decide al instante; lo que hace se ve en el próximo frame.
                    notas = []
                    if num_ronda == 1 and not envido_cantado and envido_cpu >= 26:
                        envido_cantado = True
                        st.mensaje = "¡LA CPU CANTA ENVIDO!"
                        resp = ui.pedir("¿Querés el Envido?  [S] Quiero   [N] No quiero", {"S", "N"})
                        if resp == "S":
                            if st.envido_jug > envido_cpu or (st.envido_jug == envido_cpu and st.es_mano):
                                st.pts_jug += 2
                                st.mensaje = f"¡Quiero! Vos ({st.envido_jug}) vs CPU ({envido_cpu}) -> ¡GANASTE +2 PTS!"
                            else:
                                st.pts_cpu += 2
                                st.mensaje = f"¡Quiero! Vos ({st.envido_jug}) vs CPU ({envido_cpu}) -> Ganó la CPU (+2 pts)."
                        else:
                            st.pts_cpu += 1
                            st.mensaje = "No quisiste el Envido. La CPU suma +1 pt."
                        notas.append(st.mensaje)
                        if st.pts_jug >= st.meta or st.pts_cpu >= st.meta:
                            fin_mano = True
                            break

                    fuerza_actual = sum(c.poder for c in st.mano_cpu) / len(st.mano_cpu)
                    if (st.nivel_truco < 4 and quien_canto_truco != "C"
                            and fuerza_actual >= 9.5 and rng.random() > 0.5):
                        canto = NOMBRES_TRUCO[st.nivel_truco]
                        st.mensaje = " ".join(notas + [f"¡LA CPU CANTA {canto}!"])
                        resp = ui.pedir(f"¿Querés el {canto.title()}?  [S] Quiero   [N] No quiero", {"S", "N"})
                        if resp == "S":
                            st.nivel_truco += 1
                            quien_canto_truco = "C"
                            notas.append(f"Quisiste el {canto}: ahora se juegan {st.nivel_truco} puntos.")
                        else:
                            st.pts_cpu += st.nivel_truco
                            st.mensaje = " ".join(notas + [f"No quisiste el {canto}. La CPU suma +{st.nivel_truco} pt(s)."])
                            fin_mano = True
                            break

                    # CPU tira carta
                    st.mano_cpu.sort(key=lambda c: c.poder)
                    if st.mesa_jug is not None:
                        ganadoras = [c for c in st.mano_cpu if c.poder > st.mesa_jug.poder]
                        carta_cpu = ganadoras[0] if ganadoras else st.mano_cpu[0]
                    else:
                        carta_cpu = st.mano_cpu[-1] if num_ronda == 1 else st.mano_cpu[0]
                    st.mano_cpu.remove(carta_cpu)
                    st.mesa_cpu = carta_cpu
                    jugada_cpu = f"La CPU jugó {carta_cpu.nombre_corto()}."
                    st.mensaje = " ".join(notas + [jugada_cpu])
                    turno_jugador = True

            if fin_mano:
                break

            # Evaluar ronda. Si ahora le toca al jugador, la última carta la tiró la CPU.
            cpu_tiro_segunda = turno_jugador
            if st.mesa_jug.poder > st.mesa_cpu.poder:
                st.rondas.append("J")
                turno_jugador = True
                res = f"¡Ganaste la ronda {num_ronda}! ({st.mesa_jug.nombre_corto()} > {st.mesa_cpu.nombre_corto()})"
            elif st.mesa_cpu.poder > st.mesa_jug.poder:
                st.rondas.append("C")
                turno_jugador = False
                res = f"La CPU ganó la ronda {num_ronda} ({st.mesa_cpu.nombre_corto()} > {st.mesa_jug.nombre_corto()})"
            else:
                st.rondas.append("P")
                turno_jugador = st.es_mano
                res = f"¡Parda en la ronda {num_ronda}!"
            # si la CPU tiró segunda, su jugada se ve en este mismo frame junto al resultado
            st.mensaje = (st.mensaje + " " if cpu_tiro_segunda else "") + res

            ganador = ganador_de_mano(st.rondas, "J" if st.es_mano else "C")
            if ganador:
                if ganador == "J":
                    st.pts_jug += st.nivel_truco
                    st.mensaje += f"  ¡GANASTE LA MANO! +{st.nivel_truco} pt(s)."
                else:
                    st.pts_cpu += st.nivel_truco
                    st.mensaje += f"  La CPU ganó la mano: +{st.nivel_truco} pt(s)."
                fin_mano = True
                break
            ui.seguir()

        ui.seguir()   # cierre de la mano: muestra el resultado y espera una tecla
        st.es_mano = not st.es_mano

    return st


def mostrar_resultado(st, salida=sys.stdout):
    linea = "=" * 60
    if st.pts_jug >= st.meta:
        txt = f"¡FELICITACIONES! GANASTE EL PARTIDO {st.pts_jug} A {st.pts_cpu}"
        color = FG_GREEN
    else:
        txt = f"FIN DEL JUEGO. GANÓ LA CPU {st.pts_cpu} A {st.pts_jug}"
        color = FG_RED
    salida.write(f"{BG_HEADER}{FG_GOLD}{BOLD}{linea}{RESET}\n"
                 f"{BG_FELT}{color}{BOLD}{rellenar(txt, 60, 'centro')}{RESET}\n"
                 f"{BG_HEADER}{FG_GOLD}{BOLD}{linea}{RESET}\n\n")
    salida.flush()


def main():
    terminal = Terminal()
    st = None
    try:
        with terminal:
            st = jugar_truco(terminal)
    except KeyboardInterrupt:
        print(f"{RESET}\n¡Gracias por jugar al Truco!")
        return
    except FinEntrada:
        print(f"{RESET}\nSe terminó la entrada. ¡Gracias por jugar al Truco!")
        return
    finally:
        terminal.restaurar()
    if st:
        mostrar_resultado(st)


if __name__ == "__main__":
    main()
