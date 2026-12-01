"""Cartas con imágenes para truco.py (solo Python estándar).

Modos, del mejor al más simple:
  kitty    protocolo gráfico de kitty (ghostty, kitty, wezterm)
  sixel    Sixel (foot, mlterm, xterm -ti vt340), codificado en Python puro
  bloques  cuartos de bloque (▘▝▀▖▌▞▛█) en truecolor: cualquier terminal moderna
  ascii    las cartas dibujadas con caracteres (lo arma truco.py)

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
def _leer_respuesta(fd, espera=0.35):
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
        if re.search(rb"\033\[\?[\d;]*c", datos):
            break
    return datos


def en_multiplexor_o_remoto(env=os.environ):
    """tmux, screen o SSH: no se intenta usar imágenes."""
    if env.get("TMUX") or env.get("STY") or env.get("TERM", "").startswith(("screen", "tmux")):
        return "tmux/screen"
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY") or env.get("SSH_CLIENT"):
        return "SSH"
    return None


def elegir_modo(kitty, sixel, env=os.environ):
    """Decide el modo con lo que respondió la terminal (pura, para tests)."""
    motivo = en_multiplexor_o_remoto(env)
    if motivo:
        return "bloques", f"dentro de {motivo}: sin imágenes"
    if kitty:
        return "kitty", "la terminal respondió al protocolo gráfico de kitty"
    if sixel:
        return "sixel", "la terminal anuncia Sixel (DA1 con 4)"
    term = env.get("TERM", "")
    if term == "linux" or term == "dumb":
        return "ascii", f"TERM={term}"
    return "bloques", "sin protocolo de imágenes"


def detectar(fd_in, salida, env=os.environ):
    """Pregunta a la terminal (consulta kitty a=q + DA1) y devuelve (modo, motivo)."""
    if en_multiplexor_o_remoto(env):
        return elegir_modo(False, False, env)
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


def tamano_celda(fd):
    """Píxeles por celda (ancho, alto) según TIOCGWINSZ, o None si no se sabe."""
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
    """Dibuja cartas en el modo elegido. Las cajas se piden en celdas (cols x filas)."""

    def __init__(self, modo="bloques", disponibles=None, celda=None, avisar=None,
                 baraja=None, cache_disco=True, sincronico=False):
        self.baraja = baraja or Baraja()
        self.modo = modo
        self.disponibles = disponibles or _disponibles(modo)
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

    def rotar(self):
        i = self.disponibles.index(self.modo) if self.modo in self.disponibles else -1
        self.modo = self.disponibles[(i + 1) % len(self.disponibles)]
        return self.modo

    # --- modo bloques (también reemplazo mientras el sixel no está listo) ---
    def lineas_bloques(self, carta, cols, filas, color_palo=""):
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
        """Secuencia para dibujar la carta en el cursor actual, o None si todavía no está."""
        clave = clave_de(carta)
        if self.modo == "kitty":
            return self._kitty(clave, cols, filas)
        if self.modo == "sixel":
            pw, ph = self._px(cols, filas)
            return self.trabajo.pedir(("sixel", clave, pw, ph),
                                      lambda: self._sixel(clave, pw, ph), urgente=urgente)
        return None

    def palitos(self, estados, cols, filas):
        """Secuencia de un cuadrado del anotador, o None si el modo no usa imágenes.

        Son chicos (se generan en el momento, una vez por combinación)."""
        if self.modo == "sixel":
            pw, ph = self._px(cols, filas)
            k = ("sixel", estados, pw, ph)
            seq = self._palitos.get(k)
            if seq is None:
                seq = self._palitos[k] = a_sixel(pw, ph, palitos(estados, pw, ph),
                                                 PALETA_PALITOS, transparente=0)
            return seq
        if self.modo != "kitty":
            return None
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
    def precalentar(self, cols, filas, cols_dorso=None, filas_dorso=None, primero=()):
        """Encola el trabajo caro: primero las cartas de `primero`, después la baraja."""
        claves = [clave_de(c) for c in primero]
        claves += [k for k in sorted(self.baraja.info["cartas"]) if k not in claves]
        if self.modo == "sixel":
            if cols_dorso:
                pw, ph = self._px(cols_dorso, filas_dorso)
                self.trabajo.pedir(("sixel", "dorso", pw, ph), lambda: self._sixel("dorso", pw, ph))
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
        return KITTY_BORRAR_COLOCACIONES if "kitty" in self.disponibles else ""

    def al_salir(self):
        return KITTY_BORRAR_TODO if "kitty" in self.disponibles else ""


def _disponibles(modo):
    lista = [modo] if modo in ("kitty", "sixel") else []
    return lista + ["bloques", "ascii"]
