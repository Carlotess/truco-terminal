"""Prototipo: cartas con imágenes en la terminal (NO integrado al juego todavía).

Muestra un dorso (mano de la CPU), dos cartas en la mesa y tres en la mano, en uno de
estos modos:

  A. imagen real:  kitty  (protocolo gráfico de kitty: ghostty, kitty, wezterm)
                   sixel  (foot, xterm -ti vt340, mlterm, ...), codificado en Python puro
  B. bloques:      pixel art con medios bloques "▀" en truecolor (cualquier terminal)
  C. ascii:        las cartas dibujadas con caracteres del juego actual

Uso:
    python3 proto/cartas_imagen.py                 # detecta el mejor modo
    python3 proto/cartas_imagen.py --modo sixel    # forzar: kitty | sixel | bloques | ascii
    python3 proto/cartas_imagen.py --medir         # tiempos por frame (sin terminal)

Teclas: [M] cambiar de modo  [R] otras cartas  [Q] salir.
Solo Python estándar: lee assets/cartas/fournier.dat (generado por tools/preparar_cartas.py).
"""
import argparse
import base64
import json
import os
import random
import re
import select
import struct
import sys
import time
import zlib

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import truco  # noqa: E402

DATOS = os.path.join(RAIZ, "assets", "cartas", "fournier.dat")
MODOS = ["kitty", "sixel", "bloques", "ascii"]
CARTA_COLS, CARTA_FILAS = 18, 14          # caja de cada carta en celdas
ANCHO, ALTO = 90, 36
RESET = "\033[0m"
FELT = (24, 84, 40)
SYNC_INI, SYNC_FIN = "\033[?2026h", "\033[?2026l"   # salida sincronizada (sin parpadeo)


# ==========================================================
# Datos de la baraja
# ==========================================================
class Baraja:
    def __init__(self, ruta=DATOS):
        with open(ruta, "rb") as f:
            crudo = f.read()
        largo = struct.unpack(">I", crudo[:4])[0]
        self.info = json.loads(crudo[4:4 + largo])
        self._blobs = memoryview(crudo)[4 + largo:]
        self.paleta = [tuple(c) for c in self.info["paleta"]]
        self._paleta_rgb = [bytes(c) for c in self.paleta]
        self._cache = {}

    def _blob(self, clave, tipo):
        ofs, n = self.info["cartas"][clave][tipo]
        return zlib.decompress(self._blobs[ofs:ofs + n])

    def indices(self, clave):
        """(ancho, alto, bytes con un índice de paleta por píxel)."""
        k = ("i", clave)
        if k not in self._cache:
            im = self.info["imagen"]
            self._cache[k] = (im["ancho"], im["alto"], self._blob(clave, "imagen"))
        return self._cache[k]

    def bloques(self, clave):
        """(ancho, alto, bytes RGB) chico para el modo de medios bloques."""
        k = ("b", clave)
        if k not in self._cache:
            b = self.info["bloques"]
            self._cache[k] = (b["ancho"], b["alto"], self._blob(clave, "bloques"))
        return self._cache[k]

    def rgb(self, clave):
        k = ("rgb", clave)
        if k not in self._cache:
            w, h, idx = self.indices(clave)
            pal = self._paleta_rgb
            self._cache[k] = (w, h, b"".join([pal[i] for i in idx]))
        return self._cache[k]


def clave_de(carta):
    return "dorso" if carta is None else f"{carta.numero}{carta.palo[0]}"


# ==========================================================
# Escalado y Sixel en Python puro
# ==========================================================
def escalar(w, h, idx, nw, nh):
    """Vecino más cercano sobre píxeles indexados (1 byte por píxel)."""
    xs = [min(w - 1, (x * w) // nw) for x in range(nw)]
    tomar = _itemgetter(xs)
    filas = []
    cache = {}
    for y in range(nh):
        sy = min(h - 1, (y * h) // nh)
        if sy not in cache:
            cache[sy] = bytes(tomar(idx[sy * w:(sy + 1) * w]))
        filas.append(cache[sy])
    return b"".join(filas)


def _itemgetter(xs):
    from operator import itemgetter
    g = itemgetter(*xs)
    return (lambda fila: g(fila)) if len(xs) > 1 else (lambda fila: (g(fila),))


_TABLAS = [None] * 256      # por color: 6 tablas translate (valor -> bit de la fila)
_MAS63 = bytes((i + 63) & 0xFF for i in range(256))
_RLE = re.compile(rb"\?{4,}|(.)\1{5,}")


def _rle(m):
    s = m.group(0)
    return b"!%d%c" % (len(s), s[0])


def _tablas(c):
    t = _TABLAS[c]
    if t is None:
        t = _TABLAS[c] = [bytes((1 << k) if v == c else 0 for v in range(256)) for k in range(6)]
    return t


def a_sixel(w, h, idx, paleta):
    """Codifica píxeles indexados como Sixel. Bandas de 6 filas; por color, los 6 bits
    de cada columna se arman con translate + OR de enteros grandes (rápido en CPython)."""
    partes = [f'\033P0;1;0q"1;1;{w};{h}']
    for c in sorted(set(idx)):
        r, g, b = paleta[c]
        partes.append(f"#{c};2;{r * 100 // 255};{g * 100 // 255};{b * 100 // 255}")
    for banda in range(0, h, 6):
        filas = [idx[(banda + k) * w:(banda + k + 1) * w] for k in range(6) if banda + k < h]
        lineas = []
        for c in set(b"".join(filas)):
            t = _tablas(c)
            acum = 0
            for k, fila in enumerate(filas):
                acum |= int.from_bytes(fila.translate(t[k]), "big")
            linea = acum.to_bytes(w, "big").translate(_MAS63).rstrip(b"?")
            lineas.append(b"#%d" % c + _RLE.sub(_rle, linea))
        partes.append(b"$".join(lineas).decode("ascii") + "-")
    partes.append("\033\\")
    return "".join(partes)


CACHE_SIXEL = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                           "truco", "sixel")


class SixelCache:
    """Sixel por (carta, tamaño en píxeles): memoria -> disco (~/.cache/truco/sixel) -> codificar.
    precalentar() codifica toda la baraja en un hilo para que ningún frame espere."""

    def __init__(self, baraja, disco=CACHE_SIXEL):
        import threading
        self.baraja = baraja
        self.disco = disco
        self._mem = {}
        self._lock = threading.Lock()

    def _ruta(self, clave, pw, ph):
        return os.path.join(self.disco, f"{pw}x{ph}", clave + ".six") if self.disco else None

    def obtener(self, clave, pw, ph):
        k = (clave, pw, ph)
        s = self._mem.get(k)
        if s is not None:
            return s
        ruta = self._ruta(clave, pw, ph)
        if ruta and os.path.exists(ruta):
            with open(ruta, encoding="ascii") as f:
                s = f.read()
        else:
            w, h, idx = self.baraja.indices(clave)
            s = a_sixel(pw, ph, escalar(w, h, idx, pw, ph), self.baraja.paleta)
            if ruta:
                try:
                    os.makedirs(os.path.dirname(ruta), exist_ok=True)
                    with open(ruta + ".tmp", "w", encoding="ascii") as f:
                        f.write(s)
                    os.replace(ruta + ".tmp", ruta)
                except OSError:
                    pass
        with self._lock:
            self._mem[k] = s
        return s

    def precalentar(self, pw, ph):
        import threading

        def trabajo():
            for clave in sorted(self.baraja.info["cartas"]):
                self.obtener(clave, pw, ph)

        threading.Thread(target=trabajo, daemon=True, name="sixel").start()


# ==========================================================
# Protocolo gráfico de kitty
# ==========================================================
def kitty_transmitir(img_id, w, h, rgb):
    datos = base64.standard_b64encode(zlib.compress(rgb, 1)).decode("ascii")
    trozos = [datos[i:i + 4096] for i in range(0, len(datos), 4096)]
    salida = []
    for n, t in enumerate(trozos):
        mas = 1 if n < len(trozos) - 1 else 0
        if n == 0:
            salida.append(f"\033_Ga=t,f=24,o=z,s={w},v={h},i={img_id},q=2,m={mas};{t}\033\\")
        else:
            salida.append(f"\033_Gm={mas};{t}\033\\")
    return "".join(salida)


def kitty_colocar(img_id, cols, filas):
    return f"\033_Ga=p,i={img_id},p=1,c={cols},r={filas},C=1,q=2\033\\"


KITTY_BORRAR_TODO = "\033_Ga=d,d=a,q=2\033\\"     # borra colocaciones (conserva los datos)


# ==========================================================
# Detección de capacidades
# ==========================================================
def _leer_respuesta(fd, fin=b"c", espera=0.6):
    datos = b""
    limite = time.monotonic() + espera
    while time.monotonic() < limite:
        r, _, _ = select.select([fd], [], [], max(0, limite - time.monotonic()))
        if not r:
            break
        datos += os.read(fd, 1024)
        if re.search(rb"\033\[\?[\d;]*c", datos):     # llegó la respuesta a DA1
            break
    return datos


def detectar(fd_in, salida):
    """Devuelve (modo, motivo). Pregunta a la terminal y usa variables de entorno."""
    term = os.environ.get("TERM", "")
    prog = os.environ.get("TERM_PROGRAM", "")
    pistas = []
    salida.write("\033_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\033\\\033[c")
    salida.flush()
    resp = _leer_respuesta(fd_in)
    kitty = b"_Gi=31;OK" in resp
    da1 = re.search(rb"\033\[\?([\d;]*)c", resp)
    params = da1.group(1).split(b";") if da1 else []
    sixel = b"4" in params
    pistas.append(f"respuesta kitty={'sí' if kitty else 'no'}, DA1={params and b';'.join(params).decode()}")
    if not resp:
        pistas.append("la terminal no respondió; uso variables de entorno")
        kitty = term in ("xterm-kitty", "xterm-ghostty") or prog in ("ghostty", "WezTerm")
        sixel = term.startswith("foot") or term == "mlterm"
    pistas.append(f"TERM={term} TERM_PROGRAM={prog or '-'}")
    if kitty:
        return "kitty", "; ".join(pistas)
    if sixel:
        return "sixel", "; ".join(pistas)
    return "bloques", "; ".join(pistas)


def tamano_celda(fd):
    """Píxeles por celda (ancho, alto) según TIOCGWINSZ; 10x20 si no se sabe."""
    try:
        import fcntl
        import termios
        filas, cols, xp, yp = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
        if xp and yp and cols and filas:
            return xp // cols, yp // filas
    except (OSError, ImportError):
        pass
    return 10, 20


# ==========================================================
# Tablero
# ==========================================================
def bg(rgb):
    return "\033[48;2;%d;%d;%dm" % rgb


def fg(rgb):
    return "\033[38;2;%d;%d;%dm" % rgb


def carta_bloques(baraja, carta):
    """CARTA_FILAS líneas de CARTA_COLS celdas con '▀' (fila par = frente, impar = fondo)."""
    w, h, rgb = baraja.bloques(clave_de(carta))
    px = lambda x, y: tuple(rgb[(y * w + x) * 3:(y * w + x) * 3 + 3])  # noqa: E731
    lineas = []
    for f in range(h // 2):
        partes = []
        previo = None
        for x in range(w):
            arriba, abajo = px(x, 2 * f), px(x, 2 * f + 1)
            codigo = fg(arriba) + bg(abajo)
            partes.append(("" if codigo == previo else codigo) + "▀")
            previo = codigo
        lineas.append("".join(partes) + RESET)
    if carta is not None:       # índice legible en las esquinas (a 18 px no se lee el original)
        num = str(carta.numero)
        tinta = "\033[1m" + fg((20, 20, 20)) + bg((246, 240, 222))
        color = "\033[1m" + truco.COLOR_PALO[carta.palo] + bg((246, 240, 222))
        inicial = carta.palo[0]
        lineas[0] = tinta + num + color + inicial + RESET + _cortar(lineas[0], len(num) + 1)
        lineas[-1] = _cortar(lineas[-1], 0, w - len(num) - 1) + color + inicial + tinta + num + RESET
    return lineas


def _cortar(linea, desde, hasta=None):
    """Recorta una línea de '▀' con códigos por celda: [desde, hasta) en celdas."""
    celdas = re.findall(r"((?:\033\[[0-9;]*m)*)▀", linea)
    # reconstruir códigos completos por celda (cada celda arrastra el último código)
    actual = ""
    completas = []
    for c in celdas:
        if c:
            actual = c
        completas.append(actual + "▀")
    return "".join(completas[desde:hasta]) + RESET


def carta_ascii(carta):
    lineas = truco.render_carta(carta, oculta=carta is None)
    relleno = " " * (CARTA_COLS - truco.CARTA_ANCHO)
    lineas = [l + bg(FELT) + relleno + RESET for l in lineas]
    vacia = bg(FELT) + " " * CARTA_COLS + RESET
    return lineas + [vacia] * (CARTA_FILAS - len(lineas))


def disposicion(mano, mesa):
    """[(fila, columna, carta, etiqueta)] de las 6 cartas del tablero."""
    pos = [(3, 4, None, "CPU")]
    pos += [(3, 34 + i * 26, c, ("CPU", "VOS")[i]) for i, c in enumerate(mesa)]
    x0 = (ANCHO - (3 * CARTA_COLS + 2 * 6)) // 2
    pos += [(19, x0 + i * (CARTA_COLS + 6), c, f"[{i + 1}]") for i, c in enumerate(mano)]
    return pos


def armar_frame(baraja, modo, mano, mesa, celda, cache, pie="", nota=""):
    """Devuelve el texto completo del frame (texto + imágenes) listo para escribir."""
    felt = bg(FELT)
    filas = [[felt + " " * ANCHO + RESET] for _ in range(ALTO)]
    texto = [list(" " * ANCHO) for _ in range(ALTO)]   # solo para títulos
    lugares = disposicion(mano, mesa)

    def poner(f, c, s):
        for i, ch in enumerate(s):
            if 0 <= c + i < ANCHO:
                texto[f][c + i] = ch

    poner(0, 2, f"PROTOTIPO DE CARTAS CON IMÁGENES  │  modo: {modo.upper()}")
    poner(1, 2, nota[:ANCHO - 4])
    poner(2, 4, "MANO DE LA CPU")
    poner(2, 34, "MESA")
    poner(18, 4, "TUS CARTAS")
    for f, c, carta, etq in lugares:
        if carta is not None:
            nombre = f"{etq} {carta.nombre_corto()}" if etq.startswith("[") else etq
            poner(f + CARTA_FILAS, c, nombre[:CARTA_COLS + 5])
    poner(ALTO - 1, 2, pie)

    # cartas dibujadas con caracteres (modos B y C)
    cuerpos = {}
    if modo in ("bloques", "ascii"):
        for f, c, carta, _ in lugares:
            k = (modo, clave_de(carta))
            if k not in cache:
                cache[k] = carta_bloques(baraja, carta) if modo == "bloques" else carta_ascii(carta)
            cuerpos[(f, c)] = cache[k]

    salida = [SYNC_INI, "\033[H"]
    if modo == "kitty":
        salida.append(KITTY_BORRAR_TODO)
    for f in range(ALTO):
        estilo = "\033[1m" + fg((255, 214, 90)) if f in (0, 2, 18) else fg((240, 240, 240))
        if f == ALTO - 1:
            estilo = fg((140, 220, 255))
        linea = felt + estilo + "".join(texto[f])
        salida.append(linea + RESET)
        if f < ALTO - 1:
            salida.append("\r\n")
    for (f0, c0), lineas in cuerpos.items():
        for i, l in enumerate(lineas):
            salida.append(f"\033[{f0 + i + 1};{c0 + 1}H" + l)
    if modo == "kitty":
        for f, c, carta, _ in lugares:
            clave = clave_de(carta)
            img_id = 100 + sorted(baraja.info["cartas"]).index(clave)
            if ("kitty", clave) not in cache:
                w, h, rgb = baraja.rgb(clave)
                salida.append(kitty_transmitir(img_id, w, h, rgb))
                cache[("kitty", clave)] = True
            salida.append(f"\033[{f + 1};{c + 1}H" + kitty_colocar(img_id, CARTA_COLS, CARTA_FILAS))
    elif modo == "sixel":
        cw, ch = celda
        pw = CARTA_COLS * cw
        ph = (CARTA_FILAS * ch) // 6 * 6              # múltiplo de 6: no invade la fila siguiente
        sixels = cache.setdefault("sixel", SixelCache(baraja, cache.get("disco", CACHE_SIXEL)))
        for f, c, carta, _ in lugares:
            salida.append(f"\033[{f + 1};{c + 1}H" + sixels.obtener(clave_de(carta), pw, ph))
    salida.append(f"\033[{ALTO};1H" + SYNC_FIN)
    return "".join(salida)


def repartir(rng):
    """Mano de 3 cartas y la mesa con la carta que ya tiró la CPU (tu lugar vacío)."""
    mazo = truco.crear_mazo(rng)
    return mazo[:3], mazo[3:4]


# ==========================================================
# Programa
# ==========================================================
def medir(baraja):
    """Tiempos de armado de frame por modo (en frío = primera vez, en caliente = con caché).
    Para sixel, "frío" es sin caché en disco y con celdas de 10x20 px."""
    rng = random.Random(1)
    print(f"{'modo':8} {'frío (ms)':>10} {'caliente (ms)':>14} {'otra mano (ms)':>15} {'bytes':>9}")
    for modo in MODOS:
        cache = {"disco": None}
        mano, mesa = repartir(rng)
        t0 = time.perf_counter()
        frame = armar_frame(baraja, modo, mano, mesa, (10, 20), cache)
        frio = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        for _ in range(20):
            frame = armar_frame(baraja, modo, mano, mesa, (10, 20), cache)
        caliente = (time.perf_counter() - t0) * 1000 / 20
        mano2, mesa2 = repartir(rng)
        t0 = time.perf_counter()
        armar_frame(baraja, modo, mano2, mesa2, (10, 20), cache)
        otra = (time.perf_counter() - t0) * 1000
        print(f"{modo:8} {frio:10.1f} {caliente:14.1f} {otra:15.1f} {len(frame):9}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modo", choices=["auto"] + MODOS, default="auto")
    ap.add_argument("--medir", action="store_true", help="medir tiempos de frame y salir")
    ap.add_argument("--semilla", type=int, default=7)
    ap.add_argument("--salir-tras", type=float, help="salir solo tras N segundos (para capturas)")
    ap.add_argument("--jugar-tras", type=float,
                    help="a los N segundos jugar la 3ª carta a la mesa (prueba restos al redibujar)")
    args = ap.parse_args(argv)
    baraja = Baraja()
    if args.medir:
        medir(baraja)
        return 0
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Necesita una terminal interactiva (o usá --medir).")
        return 1

    rng = random.Random(args.semilla)
    mano, mesa = repartir(rng)
    terminal = truco.Terminal()
    with terminal:
        out = terminal.salida
        motivo = "elegido con --modo"
        modo = args.modo
        if modo == "auto":
            modo, motivo = detectar(sys.stdin.fileno(), out)
        celda = tamano_celda(sys.stdout.fileno())
        cache = {}
        if modo == "sixel":
            cache["sixel"] = SixelCache(baraja)
            cache["sixel"].precalentar(CARTA_COLS * celda[0], (CARTA_FILAS * celda[1]) // 6 * 6)
        ultimo_ms = 0.0
        inicio = time.monotonic()
        limite = inicio + args.salir_tras if args.salir_tras else None
        jugar_en = inicio + args.jugar_tras if args.jugar_tras else None
        while True:
            pie = (f"[M] modo  [R] otras cartas  [Q] salir   │ frame anterior {ultimo_ms:.1f} ms │ "
                   f"celda {celda[0]}x{celda[1]} px")[:ANCHO - 3]
            t0 = time.perf_counter()
            out.write(armar_frame(baraja, modo, mano, mesa, celda, cache, pie, "detección: " + motivo))
            out.flush()
            ultimo_ms = (time.perf_counter() - t0) * 1000
            if limite or jugar_en:
                proximo = min(t for t in (limite, jugar_en) if t)
                r, _, _ = select.select([sys.stdin], [], [], max(0, proximo - time.monotonic()))
                if not r:
                    if jugar_en and time.monotonic() >= jugar_en:
                        jugar_en = None
                        if len(mano) == 3 and len(mesa) == 1:
                            mesa = mesa + [mano[2]]
                            mano = mano[:2]
                        continue
                    break
            tecla = terminal.leer_tecla()
            if tecla == truco.REDIBUJAR:
                celda = tamano_celda(sys.stdout.fileno())
                out.write("\033[2J" + (KITTY_BORRAR_TODO if modo == "kitty" else ""))
                continue
            if tecla == "Q":
                break
            if tecla == "R":
                mano, mesa = repartir(rng)
            if tecla == "M":
                if modo == "kitty":
                    out.write(KITTY_BORRAR_TODO)
                modo = MODOS[(MODOS.index(modo) + 1) % len(MODOS)]
                motivo = "cambiado con [M]"
                out.write("\033[2J")
        if modo == "kitty":
            out.write(KITTY_BORRAR_TODO)
        out.write("\033_Ga=d,d=A,q=2\033\\" if modo == "kitty" else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
