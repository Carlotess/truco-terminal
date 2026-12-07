"""Cartas con imágenes del mazo español ilustrado para truco.py (solo Python estándar).

Modos, del mejor al más simple (el mazo ilustrado es el mismo en todos):
  kitty    protocolo gráfico de kitty (ghostty, kitty, wezterm)
  sixel    Sixel (Windows Terminal, foot, mlterm, xterm -ti vt340), en Python puro
  bloques  respaldo: cuartos de bloque (▘▝▀▖▌▞▛█) en truecolor, cualquier terminal
           moderna, también dentro de tmux, screen o por SSH
  ascii    respaldo: las cartas dibujadas con caracteres (lo arma truco.py)

Lee assets/cartas/fournier.dat (baraja Heraclio Fournier 1878, dominio público),
generado por tools/preparar_cartas.py.
"""
import base64
import json
import os
import queue
import re
import select
import struct
import threading
import time
import zlib

RAIZ = os.path.dirname(os.path.abspath(__file__))
DATOS = os.path.join(RAIZ, "assets", "cartas", "fournier.dat")
MODOS = ["kitty", "sixel", "bloques", "ascii"]
GRAFICOS = ("kitty", "sixel")    # modos que mandan imágenes a la terminal
ASPECTO_CARTA = 1.58            # alto / ancho de los naipes escaneados
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "truco")
RESET = "\033[0m"

KITTY_BORRAR_COLOCACIONES = "\033_Ga=d,d=a,q=2\033\\"   # quita lo que se ve, conserva los datos
KITTY_BORRAR_TODO = "\033_Ga=d,d=A,q=2\033\\"           # quita colocaciones y libera los datos


def clave_de(carta):
    """'1E', '12C', ... o 'dorso' (carta None)."""
    return "dorso" if carta is None else f"{carta.numero}{carta.palo[0]}"


# ==========================================================
# Datos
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
        self._lock = threading.Lock()

    def _blob(self, clave, tipo):
        ofs, n = self.info["cartas"][clave][tipo]
        return zlib.decompress(self._blobs[ofs:ofs + n])

    def _memo(self, k, fn):
        v = self._cache.get(k)
        if v is None:
            v = fn()
            with self._lock:
                self._cache[k] = v
        return v

    def indices(self, clave):
        """(ancho, alto, un índice de paleta por píxel) a 200x316."""
        im = self.info["imagen"]
        return self._memo(("i", clave), lambda: (im["ancho"], im["alto"], self._blob(clave, "imagen")))

    def base(self, clave):
        """(ancho, alto, RGB) reducido con Lanczos a 72x114, para el modo bloques."""
        b = self.info["base"]
        return self._memo(("b", clave), lambda: (b["ancho"], b["alto"], self._blob(clave, "base")))

    def rgb(self, clave):
        def calcular():
            w, h, idx = self.indices(clave)
            pal = self._paleta_rgb
            return w, h, b"".join([pal[i] for i in idx])
        return self._memo(("rgb", clave), calcular)


# ==========================================================
# Modo bloques: reducción por promedio de área + cuartos de bloque
# ==========================================================
def reducir(w, h, rgb, tw, th):
    """Promedio por área (caja) de una imagen RGB a tw x th. Las sumas se hacen con
    sum() sobre tiras de bytes de cada canal (en C), no píxel por píxel."""
    canales = [rgb[k::3] for k in range(3)]
    xs = [(x * w // tw, max(x * w // tw + 1, (x + 1) * w // tw)) for x in range(tw)]
    salida = []
    for y in range(th):
        y0, y1 = y * h // th, max(y * h // th + 1, (y + 1) * h // th)
        filas = range(y0 * w, y1 * w, w)
        alto = y1 - y0
        for x0, x1 in xs:
            n = alto * (x1 - x0)
            salida.append(tuple(sum(sum(c[f + x0:f + x1]) for f in filas) // n for c in canales))
    return salida


# máscara de píxeles en primer plano (TL=1, TR=2, BL=4, BR=8) -> carácter
_CUARTOS = {1: "▘", 2: "▝", 3: "▀", 4: "▖", 5: "▌", 6: "▞", 7: "▛", 8: "▗", 9: "▚",
            10: "▐", 11: "▜", 12: "▄", 13: "▙", 14: "▟"}


def _celda(p):
    """Dos colores para 4 píxeles (TL, TR, BL, BR): se ordenan por luminancia y se
    separan en el salto más grande. Devuelve (carácter, color frente, color fondo)."""
    lum = [x[0] * 3 + x[1] * 6 + x[2] for x in p]
    orden = sorted(range(4), key=lum.__getitem__)
    saltos = [lum[orden[i + 1]] - lum[orden[i]] for i in range(3)]
    corte = saltos.index(max(saltos)) + 1
    if saltos[corte - 1] < 60:                       # celda casi plana
        a, b, c, d = p
        return "▀", tuple((a[k] + b[k]) >> 1 for k in range(3)), tuple((c[k] + d[k]) >> 1 for k in range(3))
    claros = orden[corte:]
    mascara = 0
    for i in claros:
        mascara |= 1 << i
    oscuros = orden[:corte]
    cf = tuple(sum(p[i][k] for i in claros) // len(claros) for k in range(3))
    cb = tuple(sum(p[i][k] for i in oscuros) // len(oscuros) for k in range(3))
    return _CUARTOS[mascara], cf, cb


def bloques(baraja, clave, cols, filas, esquina=None):
    """Líneas de `cols` celdas para una carta de cols x filas, con cuartos de bloque.

    esquina: (texto_numero, color_palo_ansi, letra_palo) para el índice legible."""
    w, h, rgb = baraja.base(clave)
    px = reducir(w, h, rgb, cols * 2, filas * 2)
    ancho = cols * 2
    lineas = []
    for f in range(filas):
        partes = []
        for c in range(cols):
            i = (2 * f) * ancho + 2 * c
            ch, cf, cb = _celda((px[i], px[i + 1], px[i + ancho], px[i + ancho + 1]))
            partes.append("\033[38;2;%d;%d;%dm\033[48;2;%d;%d;%dm" % (cf + cb) + ch)
        lineas.append(partes)
    if esquina and cols >= 6:
        num, color, letra = esquina
        papel = "\033[48;2;246;240;222m"
        tinta = "\033[22m\033[1m\033[38;2;25;25;25m" + papel
        palo = "\033[1m" + color + papel
        sup = [tinta + d for d in num] + [palo + letra]
        inf = [palo + letra] + [tinta + d for d in num]
        lineas[0][:len(sup)] = sup
        lineas[0][len(sup)] = "\033[22m" + lineas[0][len(sup)]
        lineas[-1][cols - len(inf):] = inf
    return ["".join(p) + RESET for p in lineas]


# ==========================================================
# Sixel en Python puro
# ==========================================================
def escalar(w, h, idx, nw, nh):
    """Vecino más cercano sobre píxeles indexados (1 byte por píxel)."""
    from operator import itemgetter
    xs = [min(w - 1, (x * w) // nw) for x in range(nw)]
    tomar = itemgetter(*xs)
    filas = []
    cache = {}
    for y in range(nh):
        sy = min(h - 1, (y * h) // nh)
        if sy not in cache:
            cache[sy] = bytes(tomar(idx[sy * w:(sy + 1) * w]))
        filas.append(cache[sy])
    return b"".join(filas)


_TABLAS = [None] * 256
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


def a_sixel(w, h, idx, paleta, transparente=None):
    """Píxeles indexados -> Sixel. Por banda de 6 filas y por color, los 6 bits de cada
    columna se arman con translate + OR de enteros grandes (rápido en CPython)."""
    partes = [f'\033P0;1;0q"1;1;{w};{h}']
    usados = set(idx) - {transparente}          # P2=1: lo no pintado deja ver el fondo
    for c in sorted(usados):
        r, g, b = paleta[c]
        partes.append(f"#{c};2;{r * 100 // 255};{g * 100 // 255};{b * 100 // 255}")
    for banda in range(0, h, 6):
        filas = [idx[(banda + k) * w:(banda + k + 1) * w] for k in range(6) if banda + k < h]
        lineas = []
        for c in set(b"".join(filas)) - {transparente}:
            t = _tablas(c)
            acum = 0
            for k, fila in enumerate(filas):
                acum |= int.from_bytes(fila.translate(t[k]), "big")
            linea = acum.to_bytes(w, "big").translate(_MAS63).rstrip(b"?")
            lineas.append(b"#%d" % c + _RLE.sub(_rle, linea))
        partes.append(b"$".join(lineas).decode("ascii") + "-")
    partes.append("\033\\")
    return "".join(partes)


# ==========================================================
# Palitos del anotador (fósforos generados)
# ==========================================================
# índices: 0 transparente, madera clara/sombra, cabeza roja, y lo mismo recién sumado
PALETA_PALITOS = [(0, 0, 0), (232, 196, 128), (170, 128, 72), (214, 48, 40),
                  (90, 250, 255), (20, 170, 200), (255, 96, 72)]


def palitos(estados, w, h):
    """Píxeles indexados de un cuadrado del anotador: fósforos con cabeza roja.

    estados: 5 valores (0 no está, 1 anotado, 2 recién sumado) en el orden izquierdo,
    arriba, derecho, abajo, diagonal."""
    lado = round(min(w, h) * 0.84)           # margen: los cuadrados vecinos no se tocan
    x0, y0 = (w - lado) / 2, (h - lado) / 2
    x1, y1 = x0 + lado, y0 + lado
    g, d = lado * 0.08, lado * 0.13
    radio = max(1.2, lado * 0.05)
    cabeza = radio * 1.8
    trazos = [((x0, y1 - g), (x0, y0 + g)), ((x0 + g, y0), (x1 - g, y0)),
              ((x1, y0 + g), (x1, y1 - g)), ((x1 - g, y1), (x0 + g, y1)),
              ((x0 + d, y1 - d), (x1 - d, y0 + d))]       # (cola, cabeza)
    pix = bytearray(w * h)
    for estado, ((ax, ay), (bx, by)) in zip(estados, trazos):
        if not estado:
            continue
        clara, sombra, roja = (1, 2, 3) if estado == 1 else (4, 5, 6)
        dx, dy = bx - ax, by - ay
        largo2 = dx * dx + dy * dy
        for y in range(max(0, int(min(ay, by) - cabeza - 1)), min(h, int(max(ay, by) + cabeza + 2))):
            for x in range(max(0, int(min(ax, bx) - cabeza - 1)), min(w, int(max(ax, bx) + cabeza + 2))):
                px, py = x + 0.5 - ax, y + 0.5 - ay
                if (px - dx) ** 2 + (py - dy) ** 2 <= cabeza * cabeza:
                    pix[y * w + x] = roja
                    continue
                t = min(1.0, max(0.0, (px * dx + py * dy) / largo2))
                if (px - t * dx) ** 2 + (py - t * dy) ** 2 <= radio * radio:
                    # mitad de abajo / derecha en sombra, para que se vea redondo
                    lado_sombra = (px - t * dx) + (py - t * dy) > radio * 0.3
                    pix[y * w + x] = sombra if lado_sombra else clara
    return bytes(pix)


class Trabajador:
    """Hilo que calcula cosas caras (sixel, payloads kitty, bloques) por orden de
    prioridad y avisa cuando termina algo que un frame estaba esperando."""

    def __init__(self, avisar=None, sincronico=False):
        self.avisar = avisar
        self.sincronico = sincronico     # para tests: calcula en el momento
        self._cola = queue.PriorityQueue()
        self._hechos = {}
        self._pedidos = set()
        self._esperados = set()
        self._lock = threading.Lock()
        self._n = 0
        if not sincronico:
            self._hilo = threading.Thread(target=self._bucle, daemon=True, name="cartas")
            self._hilo.start()

    def obtener(self, k):
        return self._hechos.get(k)

    def pedir(self, k, fn, urgente=False):
        """Devuelve el resultado si ya está; si no, lo encola y devuelve None."""
        v = self._hechos.get(k)
        if v is not None:
            return v
        if self.sincronico:             # tests: solo lo urgente, en el momento
            if not urgente:
                return None
            v = self._hechos[k] = fn()
            return v
        with self._lock:
            if urgente:
                self._esperados.add(k)
            if k in self._pedidos and not urgente:
                return None
            self._pedidos.add(k)
            self._n += 1
            self._cola.put((0 if urgente else 1, self._n, k, fn))
        return None

    def ocupado(self):
        return not self._cola.empty()

    def _bucle(self):
        while True:
            _, _, k, fn = self._cola.get()
            if k in self._hechos:
                continue
            try:
                v = fn()
            except Exception:       # noqa: BLE001 - nunca romper el juego por una imagen
                v = ""
            with self._lock:
                self._hechos[k] = v
                esperado = k in self._esperados
                self._esperados.discard(k)
            if esperado and self.avisar:
                self.avisar()


# ==========================================================
# Detección de capacidades
# ==========================================================
_WIN_FILE_TYPE_CHAR = 2
_WIN_FILE_TYPE_PIPE = 3
_WIN_ENABLE_LINE_INPUT = 0x0002
_WIN_ENABLE_ECHO_INPUT = 0x0004
_WIN_ENABLE_VIRTUAL_TERMINAL_INPUT = 0x0200
_WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
_WIN_WAIT_OBJECT_0 = 0x00000000
_WIN_KEY_EVENT = 0x0001
_WIN_KERNEL32 = None
_WIN_STRUCTS = None


def _structs_windows():
    global _WIN_STRUCTS
    if _WIN_STRUCTS is None:
        import ctypes
        from ctypes import wintypes

        class _COORD(ctypes.Structure):
            _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]

        class _CONSOLE_FONT_INFOEX(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.ULONG),
                ("nFont", wintypes.DWORD),
                ("dwFontSize", _COORD),
                ("FontFamily", wintypes.UINT),
                ("FontWeight", wintypes.UINT),
                ("FaceName", wintypes.WCHAR * 32),
            ]

        class _KEY_EVENT_RECORD(ctypes.Structure):
            _fields_ = [
                ("bKeyDown", wintypes.BOOL),
                ("wRepeatCount", wintypes.WORD),
                ("wVirtualKeyCode", wintypes.WORD),
                ("wVirtualScanCode", wintypes.WORD),
                ("UnicodeChar", wintypes.WCHAR),
                ("dwControlKeyState", wintypes.DWORD),
            ]

        class _INPUT_RECORD(ctypes.Structure):
            _fields_ = [
                ("EventType", wintypes.WORD),
                ("_pad", wintypes.WORD),
                ("KeyEvent", _KEY_EVENT_RECORD),
            ]

        _WIN_STRUCTS = (_CONSOLE_FONT_INFOEX, _INPUT_RECORD)
    return _WIN_STRUCTS


def _kernel32_windows():
    global _WIN_KERNEL32
    if _WIN_KERNEL32 is None:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetFileType.argtypes = [wintypes.HANDLE]
        k32.GetFileType.restype = wintypes.DWORD
        k32.PeekNamedPipe.argtypes = [
            wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
        ]
        k32.PeekNamedPipe.restype = wintypes.BOOL
        k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetConsoleMode.restype = wintypes.BOOL
        k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.SetConsoleMode.restype = wintypes.BOOL
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.ReadFile.argtypes = [
            wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
        ]
        k32.ReadFile.restype = wintypes.BOOL
        k32.PeekConsoleInputW.argtypes = [
            wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k32.PeekConsoleInputW.restype = wintypes.BOOL
        k32.ReadConsoleInputW.argtypes = [
            wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k32.ReadConsoleInputW.restype = wintypes.BOOL
        k32.FlushConsoleInputBuffer.argtypes = [wintypes.HANDLE]
        k32.FlushConsoleInputBuffer.restype = wintypes.BOOL
        k32.GetCurrentConsoleFontEx.argtypes = [wintypes.HANDLE, wintypes.BOOL, wintypes.LPVOID]
        k32.GetCurrentConsoleFontEx.restype = wintypes.BOOL
        _WIN_KERNEL32 = k32
    return _WIN_KERNEL32


def _tiene_tecla_consola_windows(k32, handle):
    """Descarta eventos sin caracteres (focus, resize, mouse, key-up) antes de ReadFile."""
    import ctypes
    from ctypes import wintypes

    _, input_record_cls = _structs_windows()
    rec = input_record_cls()
    n = wintypes.DWORD(0)
    if not k32.PeekConsoleInputW(handle, ctypes.byref(rec), 1, ctypes.byref(n)):
        return True
    if not n.value:
        return False
    if rec.EventType == _WIN_KEY_EVENT and rec.KeyEvent.bKeyDown and rec.KeyEvent.UnicodeChar != "\x00":
        return True
    k32.ReadConsoleInputW(handle, ctypes.byref(rec), 1, ctypes.byref(n))
    return False


def _soporta_vt_windows(fd_in, salida):
    """True si en Windows es seguro enviar la sonda VT (pipe de tests o consola con VT)."""
    import ctypes
    from ctypes import wintypes
    import msvcrt

    try:
        h_in = msvcrt.get_osfhandle(fd_in)
    except (OSError, ValueError):
        return False
    k32 = _kernel32_windows()
    tipo_in = k32.GetFileType(h_in)
    if tipo_in == _WIN_FILE_TYPE_PIPE:
        return True
    if tipo_in != _WIN_FILE_TYPE_CHAR:
        return False
    modo_in = wintypes.DWORD(0)
    if not k32.GetConsoleMode(h_in, ctypes.byref(modo_in)):
        return False
    if not (modo_in.value & _WIN_ENABLE_VIRTUAL_TERMINAL_INPUT):
        if not k32.SetConsoleMode(h_in, modo_in.value | _WIN_ENABLE_VIRTUAL_TERMINAL_INPUT):
            return False
        k32.SetConsoleMode(h_in, modo_in.value)
    try:
        fd_out = salida.fileno()
        h_out = msvcrt.get_osfhandle(fd_out)
    except (AttributeError, OSError, ValueError):
        return True
    if k32.GetFileType(h_out) != _WIN_FILE_TYPE_CHAR:
        return True
    modo_out = wintypes.DWORD(0)
    if not k32.GetConsoleMode(h_out, ctypes.byref(modo_out)):
        return False
    if modo_out.value & _WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING:
        return True
    if k32.SetConsoleMode(h_out, modo_out.value | _WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING):
        k32.SetConsoleMode(h_out, modo_out.value)
        return True
    return False


def _leer_respuesta_windows(fd, espera=0.35, patron=rb"\033\[\?[\d;]*c"):
    """Lee la respuesta a una sonda VT en Windows (pipe o consola) con timeout."""
    import ctypes
    from ctypes import wintypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(fd)
    except (OSError, ValueError):
        return b""
    k32 = _kernel32_windows()
    tipo = k32.GetFileType(handle)
    limite = time.monotonic() + espera
    datos = b""

    if tipo == _WIN_FILE_TYPE_PIPE:
        avail = wintypes.DWORD(0)
        while time.monotonic() < limite:
            if not k32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None):
                break
            if avail.value:
                try:
                    bloque = os.read(fd, min(avail.value, 1024))
                except OSError:
                    break
                if not bloque:
                    break
                datos += bloque
                if patron and re.search(patron, datos):
                    break
            else:
                restante = limite - time.monotonic()
                if restante <= 0:
                    break
                time.sleep(min(0.01, restante))
        return datos

    if tipo == _WIN_FILE_TYPE_CHAR:
        modo_orig = wintypes.DWORD(0)
        if not k32.GetConsoleMode(handle, ctypes.byref(modo_orig)):
            return b""
        modo_nuevo = ((modo_orig.value & ~(_WIN_ENABLE_LINE_INPUT | _WIN_ENABLE_ECHO_INPUT))
                      | _WIN_ENABLE_VIRTUAL_TERMINAL_INPUT)
        if not k32.SetConsoleMode(handle, modo_nuevo):
            return b""
        try:
            buf = ctypes.create_string_buffer(1024)
            leidos = wintypes.DWORD(0)
            while time.monotonic() < limite:
                restante_ms = max(0, int((limite - time.monotonic()) * 1000))
                if k32.WaitForSingleObject(handle, restante_ms) != _WIN_WAIT_OBJECT_0:
                    break
                if not _tiene_tecla_consola_windows(k32, handle):
                    continue
                if not k32.ReadFile(handle, buf, len(buf), ctypes.byref(leidos), None):
                    break
                if not leidos.value:
                    break
                datos += buf.raw[:leidos.value]
                if patron and re.search(patron, datos):
                    break
            # Drenar cualquier byte rezagado para que nunca contamine stdin ni el prompt
            drenar_hasta = time.monotonic() + 0.025
            while time.monotonic() < drenar_hasta:
                restante_ms = max(0, int((drenar_hasta - time.monotonic()) * 1000))
                if k32.WaitForSingleObject(handle, restante_ms) != _WIN_WAIT_OBJECT_0:
                    break
                if not _tiene_tecla_consola_windows(k32, handle):
                    continue
                if not k32.ReadFile(handle, buf, len(buf), ctypes.byref(leidos), None) or not leidos.value:
                    break
            k32.FlushConsoleInputBuffer(handle)
        except OSError:
            pass
        finally:
            k32.SetConsoleMode(handle, modo_orig.value)
        return datos

    return b""


def _leer_respuesta(fd, espera=0.35, patron=rb"\033\[\?[\d;]*c"):
    if os.name == "nt":
        return _leer_respuesta_windows(fd, espera, patron=patron)
    datos = b""
    limite = time.monotonic() + espera
    while time.monotonic() < limite:
        r, _, _ = select.select([fd], [], [], max(0, limite - time.monotonic()))
        if not r:
            break
        bloque = os.read(fd, 1024)
        if not bloque:
            break
        datos += bloque
        if patron and re.search(patron, datos):
            break
    return datos


def en_multiplexor_o_remoto(env=os.environ):
    """tmux, screen o SSH: no se intenta usar imágenes (se usan bloques)."""
    if env.get("TMUX") or env.get("STY") or env.get("TERM", "").startswith(("screen", "tmux")):
        return "tmux/screen"
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY") or env.get("SSH_CLIENT"):
        return "SSH"
    return None


def elegir_modo(kitty, sixel, env=os.environ):
    """Decide el modo con lo que respondió la terminal (pura, para tests).

    kitty > sixel > bloques; bloques dentro de tmux/screen/SSH o si la terminal no
    respondió a la sonda gráfica, y ascii en la consola de texto (TERM=linux o dumb)."""
    motivo = en_multiplexor_o_remoto(env)
    if motivo:
        return "bloques", f"dentro de {motivo}: sin imágenes"
    if kitty:
        return "kitty", "la terminal respondió al protocolo gráfico de kitty"
    if sixel:
        return "sixel", "la terminal anuncia Sixel (DA1 con 4)"
    term = env.get("TERM", "")
    if term in ("linux", "dumb"):
        return "ascii", f"TERM={term}"
    return "bloques", "la terminal no respondió a la sonda gráfica"


def detectar(fd_in, salida, env=os.environ):
    """Pregunta a la terminal (consulta kitty a=q + DA1) y devuelve (modo, motivo)."""
    if en_multiplexor_o_remoto(env):
        return elegir_modo(False, False, env)
    if os.name == "nt" and not _soporta_vt_windows(fd_in, salida):
        return "sixel", "sin sonda VT: se usa Sixel por defecto"
    salida.write("\033_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\033\\\033[c")
    salida.flush()
    resp = _leer_respuesta(fd_in)
    kitty = b"_Gi=31;OK" in resp
    da1 = re.search(rb"\033\[\?([\d;]*)c", resp)
    sixel = bool(da1) and b"4" in da1.group(1).split(b";")
    if not resp:            # no respondió: pistas del entorno
        term, prog = env.get("TERM", ""), env.get("TERM_PROGRAM", "")
        kitty = term in ("xterm-kitty", "xterm-ghostty") or prog in ("ghostty", "WezTerm")
        sixel = term.startswith("foot") or term == "mlterm"
    return elegir_modo(kitty, sixel, env)


def _tamano_celda_windows(fd):
    """Píxeles por celda (ancho, alto) vía GetCurrentConsoleFontEx, o None."""
    import ctypes
    import msvcrt

    try:
        handle = msvcrt.get_osfhandle(fd)
    except (OSError, ValueError):
        return None
    font_info_cls, _ = _structs_windows()
    info = font_info_cls()
    info.cbSize = ctypes.sizeof(info)
    if not _kernel32_windows().GetCurrentConsoleFontEx(handle, False, ctypes.byref(info)):
        return None
    cw, ch = int(info.dwFontSize.X), int(info.dwFontSize.Y)
    if cw > 0 and ch > 0:
        return cw, ch
    return None


def consultar_tamano_celda(fd_in, salida, espera=0.2):
    """Píxeles por celda (ancho, alto) consultando CSI 16 t (\\033[16t), o None."""
    if os.name == "nt" and not _soporta_vt_windows(fd_in, salida):
        return None
    try:
        salida.write("\033[16t")
        salida.flush()
        resp = _leer_respuesta(fd_in, espera=espera, patron=rb"\033\[6;\d+;\d+t")
    except (OSError, ValueError):
        return None
    m = re.search(rb"\033\[6;(\d+);(\d+)t", resp)
    if m:
        ch, cw = int(m.group(1)), int(m.group(2))
        if cw > 0 and ch > 0:
            return cw, ch
    return None


def tamano_celda(fd):
    """Píxeles por celda (ancho, alto) según TIOCGWINSZ o consola Windows, o None."""
    if os.name == "nt":
        return _tamano_celda_windows(fd)
    try:
        import fcntl
        import termios
        filas, cols, xp, yp = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
        if xp and yp and cols and filas:
            return xp // cols, yp // filas
    except (OSError, ImportError):
        pass
    return None


def _transmitir_kitty(datos, formato, w, h, img_id):
    """Transmisión (a=t) de datos zlib+base64 en trozos de 4096."""
    trozos = [datos[i:i + 4096] for i in range(0, len(datos), 4096)]
    salida = []
    for n, t in enumerate(trozos):
        mas = 1 if n < len(trozos) - 1 else 0
        if n == 0:
            salida.append(f"\033_Ga=t,f={formato},o=z,s={w},v={h},i={img_id},q=2,m={mas};{t}\033\\")
        else:
            salida.append(f"\033_Gm={mas};{t}\033\\")
    return "".join(salida)


# ==========================================================
# Motor: lo que usa truco.py
# ==========================================================
class Motor:
    """Dibuja las cartas en el modo elegido: imágenes (kitty o sixel) o los respaldos de
    texto (bloques; ascii lo dibuja truco.py). Las cajas se piden en celdas (cols x filas)."""

    def __init__(self, modo="sixel", celda=None, avisar=None,
                 baraja=None, cache_disco=True, sincronico=False):
        if modo not in MODOS:
            raise ValueError(f"modo de cartas inválido: {modo!r} (esperado: {MODOS})")
        self.baraja = baraja or Baraja()
        self.modo = modo
        self.celda = celda or (8, 17)
        self.motivo = ""
        self.trabajo = Trabajador(avisar, sincronico)
        self.disco = os.path.join(CACHE, "sixel") if cache_disco else None
        self._kitty_ids = {}
        self._kitty_enviadas = set()
        self._bloques = {}
        self._palitos = {}               # sixel: secuencia; kitty: transmisión de datos

    # --- medidas ---
    @property
    def aspecto(self):
        """alto / ancho de una celda."""
        cw, ch = self.celda
        return ch / cw if cw else 2.2

    def filas_para(self, cols):
        return max(3, round(cols * ASPECTO_CARTA / self.aspecto))

    @property
    def grafico(self):
        """True si el modo manda imágenes a la terminal (kitty o sixel)."""
        return self.modo in GRAFICOS

    # --- modo bloques ---
    def lineas_bloques(self, carta, cols, filas, color_palo=""):
        """Líneas de texto de la carta con cuartos de bloque (se guardan por tamaño)."""
        clave = clave_de(carta)
        k = (clave, cols, filas)
        v = self._bloques.get(k)
        if v is None:
            esquina = None
            if carta is not None:
                esquina = (str(carta.numero), color_palo, carta.palo[0])
            v = self._bloques[k] = bloques(self.baraja, clave, cols, filas, esquina)
        return v

    # --- imágenes ---
    def imagen(self, carta, cols, filas, urgente=True):
        """Secuencia para dibujar la carta en el cursor actual, o None si todavía no está
        (o si el modo es de texto: bloques o ascii)."""
        if not self.grafico:
            return None
        clave = clave_de(carta)
        if self.modo == "kitty":
            return self._kitty(clave, cols, filas)
        pw, ph = self._px(cols, filas)
        return self.trabajo.pedir(("sixel", clave, pw, ph),
                                  lambda: self._sixel(clave, pw, ph), urgente=urgente)

    def palitos(self, estados, cols, filas):
        """Secuencia de un cuadrado del anotador (sixel o kitty), o None en los modos de
        texto, donde el anotador usa líneas Unicode.

        Son chicos (se generan en el momento, una vez por combinación)."""
        if not self.grafico:
            return None
        if self.modo == "sixel":
            pw, ph = self._px(cols, filas)
            k = ("sixel", estados, pw, ph)
            seq = self._palitos.get(k)
            if seq is None:
                seq = self._palitos[k] = a_sixel(pw, ph, palitos(estados, pw, ph),
                                                 PALETA_PALITOS, transparente=0)
            return seq
        pw, ph = self._px(cols, filas)
        clave = "palitos-%s-%dx%d" % ("".join(map(str, estados)), pw, ph)
        if clave not in self._kitty_ids:
            self._kitty_ids[clave] = 7100 + len(self._kitty_ids)
        img_id = self._kitty_ids[clave]
        envio = ""
        if clave not in self._kitty_enviadas:
            datos = self._palitos.get(clave)
            if datos is None:
                colores = [bytes(4)] + [bytes(c) + b"\xff" for c in PALETA_PALITOS[1:]]
                rgba = b"".join([colores[i] for i in palitos(estados, pw, ph)])
                datos = self._palitos[clave] = base64.standard_b64encode(zlib.compress(rgba, 1)).decode("ascii")
            envio = _transmitir_kitty(datos, 32, pw, ph, img_id)
            self._kitty_enviadas.add(clave)
        return envio + f"\033_Ga=p,i={img_id},c={cols},r={filas},C=1,q=2\033\\"

    def _px(self, cols, filas):
        cw, ch = self.celda
        return cols * cw, (filas * ch) // 6 * 6       # múltiplo de 6: no invade la fila siguiente

    def _sixel(self, clave, pw, ph):
        ruta = os.path.join(self.disco, f"{pw}x{ph}", clave + ".six") if self.disco else None
        if ruta and os.path.exists(ruta):
            with open(ruta, encoding="ascii") as f:
                return f.read()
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
        return s

    def _payload_kitty(self, clave):
        w, h, rgb = self.baraja.rgb(clave)
        datos = base64.standard_b64encode(zlib.compress(rgb, 1)).decode("ascii")
        return _transmitir_kitty(datos, 24, w, h, self._kitty_ids[clave])

    def _kitty(self, clave, cols, filas):
        if clave not in self._kitty_ids:
            self._kitty_ids[clave] = 7100 + len(self._kitty_ids)
        img_id = self._kitty_ids[clave]
        envio = ""
        if clave not in self._kitty_enviadas:
            envio = self.trabajo.obtener(("kitty", clave)) or self._payload_kitty(clave)
            self._kitty_enviadas.add(clave)
        return envio + f"\033_Ga=p,i={img_id},c={cols},r={filas},C=1,q=2\033\\"

    def kitty_olvidar(self):
        """Tras un a=d,d=A hay que volver a transmitir las imágenes."""
        self._kitty_enviadas.clear()

    # --- precálculo en segundo plano ---
    def precalentar(self, cols, filas, primero=()):
        """Encola el trabajo caro: primero las cartas de `primero`, después la baraja."""
        claves = [clave_de(c) for c in primero]
        claves += [k for k in sorted(self.baraja.info["cartas"]) if k not in claves and k != "dorso"]
        if self.modo == "sixel":
            pw, ph = self._px(cols, filas)
            for k in claves:
                self.trabajo.pedir(("sixel", k, pw, ph), lambda k=k: self._sixel(k, pw, ph))
        elif self.modo == "kitty":
            for k in claves:
                if k not in self._kitty_ids:
                    self._kitty_ids[k] = 7100 + len(self._kitty_ids)
                self.trabajo.pedir(("kitty", k), lambda k=k: self._payload_kitty(k))

    # --- limpieza ---
    def antes_de_dibujar(self):
        """Va al principio de cada frame: en kitty borra las colocaciones anteriores."""
        return KITTY_BORRAR_COLOCACIONES if self.modo == "kitty" else ""

    def al_salir(self):
        return KITTY_BORRAR_TODO if self.modo == "kitty" else ""
