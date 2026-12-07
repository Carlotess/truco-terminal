"""Transporte WebSocket (RFC 6455) en Python puro: solo biblioteca estándar.

Implementa handshake HTTP/1.1 Upgrade y framing WebSocket texto (UTF-8, un mensaje JSON por
mensaje WebSocket) tanto para el servidor (`asyncio`) como para el cliente (sockets síncronos,
con soporte para `ssl.SSLSocket` en `wss://`). Anda igual en Linux y Windows sin `pip install`.
"""
import asyncio
import base64
import collections
import hashlib
import hmac
import ipaddress
import os
import re
import select
import socket
import ssl
import struct
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
ESPERA_HANDSHAKE = 5.0
MAX_CABECERA_HTTP = 8192
MAX_LINEAS_HTTP = 64
MAX_PAYLOAD_CONTROL = 125
MAX_PAYLOAD = 16 * 1024
MAX_FRAGMENTOS = 64
RUTAS_PERMITIDAS = ("/", "/ws")

OP_CONT = 0x0
OP_TEXTO = 0x1
OP_BINARIO = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

_HTTP_TOKEN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_RAZONES_HTTP = {
    400: "Bad Request",
    403: "Forbidden",
    426: "Upgrade Required",
}


class ErrorHandshake(ValueError):
    """Handshake HTTP/WebSocket inválido o incompleto."""

    def __init__(self, status=400, codigo="handshake", extra=""):
        super().__init__(codigo)
        self.status = status
        self.codigo = codigo
        self.extra = extra


class ErrorWS(ValueError):
    """Violación de RFC 6455 o límite de tamaño al leer un frame."""

    def __init__(self, codigo_cierre=1002, motivo="protocolo"):
        super().__init__(motivo)
        self.codigo_cierre = codigo_cierre
        self.motivo = motivo


class CierreWS(Exception):
    """El otro extremo mandó un frame Close (0x8) válido."""

    def __init__(self, codigo=1000):
        super().__init__(f"close {codigo}")
        self.codigo = codigo


# ==========================================
# UTILIDADES RFC 6455 Y CABECERAS
# ==========================================
def clave_accept(clave):
    """Calcula Sec-WebSocket-Accept a partir de Sec-WebSocket-Key (RFC 6455 §1.3)."""
    digest = hashlib.sha1((clave + GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def validar_clave_ws(clave):
    """True si `clave` es un nonce base64 canónico de exactamente 16 bytes."""
    if not isinstance(clave, str) or len(clave) != 24:
        return False
    try:
        crudo = base64.b64decode(clave.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError):
        return False
    return len(crudo) == 16 and base64.b64encode(crudo).decode("ascii") == clave


def normalizar_ip(texto):
    """Valida una IP (IPv4 o IPv6) de cabecera HTTP y normaliza ::ffff:a.b.c.d -> a.b.c.d.
    Rechaza vacíos, listas con coma, espacios internos o sufijos de zona (%)."""
    if not isinstance(texto, str):
        raise ValueError("ip")
    limpia = texto.strip(" \t")
    if not limpia or "," in limpia or "%" in limpia or any(c.isspace() for c in limpia):
        raise ValueError("ip")
    ip = ipaddress.ip_address(limpia)
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return str(ip)


def _aplicar_mascara(datos, mascara):
    """XOR de `datos` con una máscara de 4 bytes (rápido en CPython usando enteros)."""
    n = len(datos)
    if n == 0:
        return b""
    rep = mascara * (n // 4) + mascara[:n % 4]
    return (int.from_bytes(datos, "big") ^ int.from_bytes(rep, "big")).to_bytes(n, "big")


def codificar_frame(opcode, payload=b"", *, fin=True, enmascarar=False, rsv=0):
    """Construye un frame RFC 6455 completo."""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    elif not isinstance(payload, (bytes, bytearray)):
        raise TypeError("payload debe ser bytes o str")
    payload = bytes(payload)
    b0 = (0x80 if fin else 0) | ((rsv & 0x07) << 4) | (opcode & 0x0F)
    n = len(payload)
    bit_mask = 0x80 if enmascarar else 0
    if n < 126:
        cab = bytes([b0, bit_mask | n])
    elif n < 65536:
        cab = struct.pack("!BBH", b0, bit_mask | 126, n)
    else:
        cab = struct.pack("!BBQ", b0, bit_mask | 127, n)
    if enmascarar:
        mascara = os.urandom(4)
        return cab + mascara + _aplicar_mascara(payload, mascara)
    return cab + payload


def frame_texto(datos, *, enmascarar=False):
    return codificar_frame(OP_TEXTO, datos, fin=True, enmascarar=enmascarar)


def frame_ping(payload=b"", *, enmascarar=False):
    if len(payload) > MAX_PAYLOAD_CONTROL:
        payload = payload[:MAX_PAYLOAD_CONTROL]
    return codificar_frame(OP_PING, payload, fin=True, enmascarar=enmascarar)


def frame_pong(payload=b"", *, enmascarar=False):
    if len(payload) > MAX_PAYLOAD_CONTROL:
        payload = payload[:MAX_PAYLOAD_CONTROL]
    return codificar_frame(OP_PONG, payload, fin=True, enmascarar=enmascarar)


def frame_close(codigo=1000, motivo="", *, enmascarar=False):
    if codigo is None:
        payload = b""
    else:
        payload = struct.pack("!H", codigo) + motivo.encode("utf-8")[:MAX_PAYLOAD_CONTROL - 2]
    return codificar_frame(OP_CLOSE, payload, fin=True, enmascarar=enmascarar)


def respuesta_error_http(err):
    """Respuesta HTTP mínima de error (400, 403 o 426) con Connection: close."""
    status = err.status if err.status in _RAZONES_HTTP else 400
    razon = _RAZONES_HTTP[status]
    extra = err.extra or ""
    return (
        f"HTTP/1.1 {status} {razon}\r\n"
        f"Connection: close\r\n"
        f"Content-Length: 0\r\n"
        f"{extra}\r\n"
    ).encode("ascii")


def _tiene_control(texto):
    return any((ord(c) < 0x20 and c != "\t") or ord(c) == 0x7F for c in texto)


def _tokens_cabecera(valores):
    tokens = set()
    for v in valores:
        for parte in v.split(","):
            t = parte.strip(" \t").lower()
            if t:
                tokens.add(t)
    return tokens


def _parsear_cabeceras(lineas):
    """Parsea líneas de cabecera HTTP (`Nombre: valor`) -> defaultdict(list) en minúsculas."""
    cabeceras = collections.defaultdict(list)
    for linea_b in lineas:
        if b"\r" in linea_b or b"\n" in linea_b:
            raise ErrorHandshake(400, "formato_linea")
        try:
            linea = linea_b.decode("latin-1")
        except UnicodeDecodeError:
            raise ErrorHandshake(400, "cabecera_texto") from None
        if not linea or linea[0] in (" ", "\t") or ":" not in linea:
            raise ErrorHandshake(400, "cabecera_formato")
        nombre, valor = linea.split(":", 1)
        if not _HTTP_TOKEN.match(nombre):
            raise ErrorHandshake(400, "cabecera_nombre")
        if _tiene_control(valor):
            raise ErrorHandshake(400, "cabecera_valor")
        cabeceras[nombre.lower()].append(valor.strip(" \t"))
    return cabeceras


# ==========================================
# HANDSHAKE SERVIDOR (asyncio)
# ==========================================
async def _leer_cabecera_http_async(reader, max_bytes=MAX_CABECERA_HTTP, inicial=b""):
    """Lee hasta `\r\n\r\n` sin exceder `max_bytes` (independiente de `reader.limit`)."""
    buf = bytearray(inicial)
    revisado = 0
    while True:
        idx = buf.find(b"\r\n\r\n")
        if idx >= 0:
            if idx + 4 > max_bytes:
                raise ErrorHandshake(400, "cabecera_larga")
            return bytes(buf[:idx]), bytes(buf[idx + 4:])
        pos = buf.find(b"\n", revisado)
        while pos >= 0:
            if pos == 0 or buf[pos - 1] != 13:
                raise ErrorHandshake(400, "formato_linea")
            pos = buf.find(b"\n", pos + 1)
        revisado = len(buf)
        if len(buf) >= max_bytes:
            raise ErrorHandshake(400, "cabecera_larga")
        pedir = min(4096, max_bytes + 4 - len(buf))
        chunk = await reader.read(pedir)
        if not chunk:
            raise ErrorHandshake(400, "eof")
        buf += chunk


def validar_peticion_handshake(crudo, *, exigir_cf_ip=False, max_lineas=MAX_LINEAS_HTTP,
                               rutas=RUTAS_PERMITIDAS):
    """Valida el bloque HTTP de apertura (sin el `\r\n\r\n` final).
    Devuelve `(respuesta_101_bytes, cf_ip_o_None, ruta)` o lanza `ErrorHandshake`."""
    lineas = crudo.split(b"\r\n")
    if not lineas or len(lineas) > max_lineas:
        raise ErrorHandshake(400, "muchas_lineas" if len(lineas) > max_lineas else "vacio")
    req_b = lineas[0]
    if b"\r" in req_b or b"\n" in req_b:
        raise ErrorHandshake(400, "formato_linea")
    try:
        req = req_b.decode("ascii")
    except UnicodeDecodeError:
        raise ErrorHandshake(400, "linea_peticion") from None
    if _tiene_control(req):
        raise ErrorHandshake(400, "linea_peticion")
    partes = req.split(" ")
    if len(partes) != 3:
        raise ErrorHandshake(400, "linea_peticion")
    metodo, objetivo, version = partes
    if metodo != "GET":
        raise ErrorHandshake(400, "metodo")
    if version != "HTTP/1.1":
        raise ErrorHandshake(400, "http_version")
    ruta = objetivo.split("?", 1)[0]
    if not ruta.startswith("/") or (rutas and ruta not in rutas):
        raise ErrorHandshake(400, "ruta")

    cab = _parsear_cabeceras(lineas[1:])
    if "origin" in cab:
        raise ErrorHandshake(403, "origin_no_permitido")
    hosts = cab.get("host", [])
    if len(hosts) != 1 or not hosts[0]:
        raise ErrorHandshake(400, "host")
    if "websocket" not in _tokens_cabecera(cab.get("upgrade", [])):
        raise ErrorHandshake(400, "falta_upgrade")
    if "upgrade" not in _tokens_cabecera(cab.get("connection", [])):
        raise ErrorHandshake(400, "falta_connection")

    versiones = cab.get("sec-websocket-version", [])
    if len(versiones) != 1 or versiones[0] != "13":
        raise ErrorHandshake(426, "ws_version", extra="Sec-WebSocket-Version: 13\r\n")

    claves = cab.get("sec-websocket-key", [])
    if len(claves) != 1 or not validar_clave_ws(claves[0]):
        raise ErrorHandshake(400, "ws_key")

    cf_ip = None
    if exigir_cf_ip:
        cf_vals = cab.get("cf-connecting-ip", [])
        if len(cf_vals) == 0:
            raise ErrorHandshake(400, "cf_ip_ausente")
        if len(cf_vals) > 1:
            raise ErrorHandshake(400, "cf_ip_multiple")
        try:
            cf_ip = normalizar_ip(cf_vals[0])
        except ValueError:
            raise ErrorHandshake(400, "cf_ip_invalida") from None

    accept = clave_accept(claves[0])
    resp = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n"
        "\r\n"
    ).encode("ascii")
    return resp, cf_ip, ruta


async def leer_handshake_servidor(reader, *, exigir_cf_ip=False, espera=ESPERA_HANDSHAKE,
                                  max_bytes=MAX_CABECERA_HTTP, max_lineas=MAX_LINEAS_HTTP,
                                  rutas=RUTAS_PERMITIDAS, inicial=b""):
    """Lee y valida el handshake del cliente dentro de `espera` segundos.
    Devuelve `(respuesta_101, cf_ip, ruta, resto_bytes)`."""
    crudo, resto = await asyncio.wait_for(
        _leer_cabecera_http_async(reader, max_bytes=max_bytes, inicial=inicial),
        espera,
    )
    resp, cf_ip, ruta = validar_peticion_handshake(
        crudo, exigir_cf_ip=exigir_cf_ip, max_lineas=max_lineas, rutas=rutas
    )
    return resp, cf_ip, ruta, resto


# ==========================================
# FRAMING SERVIDOR (asyncio)
# ==========================================
def _validar_close_payload(payload):
    if len(payload) == 0:
        return 1000
    if len(payload) == 1:
        raise ErrorWS(1002, "close_invalido")
    codigo = struct.unpack("!H", payload[:2])[0]
    try:
        payload[2:].decode("utf-8")
    except UnicodeDecodeError:
        raise ErrorWS(1007, "close_utf8") from None
    return codigo


class LectorWSAsync:
    """Lector de mensajes WebSocket texto (UTF-8) sobre un `asyncio.StreamReader`."""

    def __init__(self, reader, *, inicial=b"", max_payload=MAX_PAYLOAD,
                 exigir_mascara=True, prohibir_mascara=False, max_fragmentos=MAX_FRAGMENTOS):
        self.reader = reader
        self._buf = bytearray(inicial)
        self.max_payload = max_payload
        self.exigir_mascara = exigir_mascara
        self.prohibir_mascara = prohibir_mascara
        self.max_fragmentos = max_fragmentos

    async def _leer_exacto(self, n):
        if n == 0:
            return b""
        if len(self._buf) >= n:
            out = bytes(self._buf[:n])
            del self._buf[:n]
            return out
        parte = bytes(self._buf)
        self._buf.clear()
        falta = n - len(parte)
        try:
            mas = await self.reader.readexactly(falta)
        except asyncio.IncompleteReadError:
            raise EOFError("eof") from None
        return parte + mas

    async def leer_mensaje(self, *, on_ping=None, on_pong=None, on_close=None,
                           on_control=None, devolver_control=False):
        """Lee un mensaje de texto completo (rearmando fragmentos y atendiendo control).
        Si `on_control` se provee, se invoca con `(opcode, payload)` para cada `Ping`/`Pong`
        (incluso intercalados en fragmentos); si devuelve `False`, aborta al instante con
        `ErrorWS(1008, "muy_rapido")` sin llamar a `on_ping`/`on_pong`.
        Si `devolver_control=True`, devuelve `None` cuando atiende un Ping o Pong fuera de
        fragmentos (permite reiniciar el plazo de silencio sin cancelar lecturas en curso)."""
        en_fragmento = False
        fragmentos = []
        acumulado = 0
        while True:
            b0, b1 = await self._leer_exacto(2)
            fin = bool(b0 & 0x80)
            rsv = (b0 >> 4) & 0x07
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length7 = b1 & 0x7F

            if rsv != 0:
                raise ErrorWS(1002, "rsv")
            if self.exigir_mascara and not masked:
                raise ErrorWS(1002, "sin_mascara")
            if self.prohibir_mascara and masked:
                raise ErrorWS(1002, "con_mascara")

            es_control = bool(opcode & 0x08)
            if es_control:
                if opcode not in (OP_CLOSE, OP_PING, OP_PONG):
                    raise ErrorWS(1002, "opcode_control")
                if not fin or length7 > MAX_PAYLOAD_CONTROL:
                    raise ErrorWS(1002, "control_invalido")
            else:
                if opcode == OP_BINARIO:
                    raise ErrorWS(1003, "binario_no_soportado")
                if opcode not in (OP_CONT, OP_TEXTO):
                    raise ErrorWS(1002, "opcode_invalido")

            if length7 == 126:
                length = struct.unpack("!H", await self._leer_exacto(2))[0]
            elif length7 == 127:
                length = struct.unpack("!Q", await self._leer_exacto(8))[0]
                if length >= (1 << 63):
                    raise ErrorWS(1002, "largo_invalido")
            else:
                length = length7

            if not es_control:
                if opcode == OP_CONT and not en_fragmento:
                    raise ErrorWS(1002, "continuacion_inesperada")
                if opcode == OP_TEXTO and en_fragmento:
                    raise ErrorWS(1002, "intercalado_invalido")
                # validar ANTES de leer el cuerpo en memoria
                if length > self.max_payload or acumulado + length > self.max_payload:
                    raise ErrorWS(1009, "payload_largo")
                if en_fragmento and len(fragmentos) >= self.max_fragmentos:
                    raise ErrorWS(1009, "muchos_fragmentos")

            mascara = await self._leer_exacto(4) if masked else b""
            payload = await self._leer_exacto(length)
            if masked:
                payload = _aplicar_mascara(payload, mascara)

            if opcode == OP_PING:
                if on_control is not None and on_control(opcode, payload) is False:
                    raise ErrorWS(1008, "muy_rapido")
                if on_ping is not None:
                    on_ping(payload)
                if devolver_control and not en_fragmento:
                    return None
                continue
            if opcode == OP_PONG:
                if on_control is not None and on_control(opcode, payload) is False:
                    raise ErrorWS(1008, "muy_rapido")
                if on_pong is not None:
                    on_pong(payload)
                if devolver_control and not en_fragmento:
                    return None
                continue
            if opcode == OP_CLOSE:
                codigo = _validar_close_payload(payload)
                if on_close is not None:
                    on_close(codigo)
                raise CierreWS(codigo)

            if opcode == OP_TEXTO:
                if fin:
                    try:
                        payload.decode("utf-8")
                    except UnicodeDecodeError:
                        raise ErrorWS(1007, "utf8") from None
                    return payload
                en_fragmento = True
                fragmentos = [payload]
                acumulado = len(payload)
            else:  # OP_CONT
                fragmentos.append(payload)
                acumulado += len(payload)
                if fin:
                    completo = b"".join(fragmentos)
                    try:
                        completo.decode("utf-8")
                    except UnicodeDecodeError:
                        raise ErrorWS(1007, "utf8") from None
                    return completo


# ==========================================
# HANDSHAKE Y FRAMING CLIENTE (síncrono, TCP/TLS)
# ==========================================
def _recv_con_espera(sock, resto, io_lock=None):
    """Lee hasta 65536 bytes con plazo `resto` s; soporta `ssl.SSLSocket` con `pending()`
    y serializa acceso a SSLSocket mediante `io_lock` si se pasa."""
    es_ssl = isinstance(sock, ssl.SSLSocket)
    if es_ssl and io_lock is not None:
        with io_lock:
            if sock.pending() > 0:
                datos = sock.recv(65536)
                if not datos:
                    raise ConnectionError("cerrada")
                return datos
        listos, _, _ = select.select([sock], [], [], min(resto, 0.1))
        if not listos:
            return None
        with io_lock:
            prev = sock.gettimeout()
            try:
                sock.setblocking(False)
                try:
                    datos = sock.recv(65536)
                except (ssl.SSLWantReadError, BlockingIOError):
                    return None
            finally:
                try:
                    sock.settimeout(prev)
                except OSError:
                    pass
        if not datos:
            raise ConnectionError("cerrada")
        return datos

    if es_ssl and sock.pending() > 0:
        datos = sock.recv(65536)
        if not datos:
            raise ConnectionError("cerrada")
        return datos
    listos, _, _ = select.select([sock], [], [], resto)
    if not listos:
        return None
    try:
        datos = sock.recv(65536)
    except (socket.timeout, BlockingIOError, ssl.SSLWantReadError):
        return None
    if not datos:
        raise ConnectionError("cerrada")
    return datos


def handshake_cliente(sock, host, puerto, ruta="/", *, tls=False,
                      espera=ESPERA_HANDSHAKE, max_bytes=MAX_CABECERA_HTTP, io_lock=None):
    """Ejecuta el handshake WebSocket cliente sobre `sock` (TCP o SSLSocket).
    Devuelve los bytes ya recibidos después de `\r\n\r\n`, o lanza `ErrorHandshake`."""
    if not ruta or not ruta.startswith("/") or any(c.isspace() for c in ruta) or _tiene_control(ruta):
        raise ErrorHandshake(400, "ruta")
    host_hdr = f"[{host}]" if ":" in host else host
    puerto_defecto = 443 if tls else 80
    if puerto != puerto_defecto:
        host_hdr = f"{host_hdr}:{puerto}"
    clave = base64.b64encode(os.urandom(16)).decode("ascii")
    esperado = clave_accept(clave)
    peticion = (
        f"GET {ruta} HTTP/1.1\r\n"
        f"Host: {host_hdr}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {clave}\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"User-Agent: truco-terminal/2\r\n"
        f"\r\n"
    ).encode("ascii")

    sock.settimeout(espera)
    if io_lock is not None:
        with io_lock:
            sock.sendall(peticion)
    else:
        sock.sendall(peticion)

    buf = bytearray()
    fin = time.monotonic() + espera
    while True:
        idx = buf.find(b"\r\n\r\n")
        if idx >= 0:
            if idx + 4 > max_bytes:
                raise ErrorHandshake(400, "cabecera_larga")
            crudo = bytes(buf[:idx])
            resto = bytes(buf[idx + 4:])
            break
        if len(buf) >= max_bytes:
            raise ErrorHandshake(400, "cabecera_larga")
        rem = fin - time.monotonic()
        if rem <= 0:
            raise TimeoutError("handshake_tiempo")
        datos = _recv_con_espera(sock, rem, io_lock=io_lock)
        if datos is not None:
            buf += datos

    lineas = crudo.split(b"\r\n")
    if not lineas or len(lineas) > MAX_LINEAS_HTTP:
        raise ErrorHandshake(400, "respuesta_invalida")
    try:
        estado = lineas[0].decode("latin-1")
    except UnicodeDecodeError:
        raise ErrorHandshake(400, "respuesta_invalida") from None
    partes = estado.split(" ", 2)
    if len(partes) < 2 or partes[0] != "HTTP/1.1" or not partes[1].isdigit():
        raise ErrorHandshake(400, "respuesta_invalida")
    status = int(partes[1])
    if status != 101:
        raise ErrorHandshake(status, f"http_{status}")

    cab = _parsear_cabeceras(lineas[1:])
    if "websocket" not in _tokens_cabecera(cab.get("upgrade", [])):
        raise ErrorHandshake(400, "falta_upgrade")
    if "upgrade" not in _tokens_cabecera(cab.get("connection", [])):
        raise ErrorHandshake(400, "falta_connection")
    accepts = cab.get("sec-websocket-accept", [])
    if len(accepts) != 1 or not hmac.compare_digest(accepts[0], esperado):
        raise ErrorHandshake(400, "ws_accept")
    return resto


class LectorWSSync:
    """Lector síncrono de mensajes WebSocket texto compatible con `_Lector.linea(espera)`.

    Conserva bytes parciales y fragmentos en curso entre timeouts cortos, valida tamaño de
    payload antes de acumular el cuerpo y contesta Ping/Close mediante callbacks.
    """

    def __init__(self, sock, maximo=MAX_PAYLOAD, *, inicial=b"", io_lock=None,
                 on_ping=None, on_pong=None, on_close=None, max_fragmentos=MAX_FRAGMENTOS):
        self.sock = sock
        self.maximo = maximo
        self.buf = bytearray(inicial)
        self._io_lock = io_lock
        self._on_ping = on_ping
        self._on_pong = on_pong
        self._on_close = on_close
        self._max_fragmentos = max_fragmentos
        self._en_fragmento = False
        self._fragmentos = []
        self._acumulado = 0

    def _intentar_frame(self):
        """Extrae y valida un frame de `self.buf`, o devuelve None si faltan bytes.
        Valida cabecera y límites ANTES de esperar el cuerpo completo."""
        if len(self.buf) < 2:
            return None
        b0, b1 = self.buf[0], self.buf[1]
        fin = bool(b0 & 0x80)
        rsv = (b0 >> 4) & 0x07
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length7 = b1 & 0x7F

        if rsv != 0:
            raise ErrorWS(1002, "rsv")
        if masked:
            raise ErrorWS(1002, "con_mascara")

        es_control = bool(opcode & 0x08)
        if es_control:
            if opcode not in (OP_CLOSE, OP_PING, OP_PONG):
                raise ErrorWS(1002, "opcode_control")
            if not fin or length7 > MAX_PAYLOAD_CONTROL:
                raise ErrorWS(1002, "control_invalido")
        else:
            if opcode == OP_BINARIO:
                raise ErrorWS(1003, "binario_no_soportado")
            if opcode not in (OP_CONT, OP_TEXTO):
                raise ErrorWS(1002, "opcode_invalido")

        pos = 2
        if length7 == 126:
            if len(self.buf) < 4:
                return None
            length = struct.unpack("!H", self.buf[2:4])[0]
            pos = 4
        elif length7 == 127:
            if len(self.buf) < 10:
                return None
            length = struct.unpack("!Q", self.buf[2:10])[0]
            if length >= (1 << 63):
                raise ErrorWS(1002, "largo_invalido")
            pos = 10
        else:
            length = length7

        if not es_control:
            if opcode == OP_CONT and not self._en_fragmento:
                raise ErrorWS(1002, "continuacion_inesperada")
            if opcode == OP_TEXTO and self._en_fragmento:
                raise ErrorWS(1002, "intercalado_invalido")
            if length > self.maximo or self._acumulado + length > self.maximo:
                raise ErrorWS(1009, "payload_largo")
            if self._en_fragmento and len(self._fragmentos) >= self._max_fragmentos:
                raise ErrorWS(1009, "muchos_fragmentos")

        total = pos + length
        if len(self.buf) < total:
            return None
        payload = bytes(self.buf[pos:total])
        del self.buf[:total]
        return fin, opcode, payload

    def linea(self, espera):
        """Próximo mensaje de texto (bytes UTF-8), o None si pasa `espera` sin uno entero."""
        fin = time.monotonic() + espera
        while True:
            frame = self._intentar_frame()
            if frame is not None:
                es_fin, opcode, payload = frame
                if opcode == OP_PING:
                    if self._on_ping is not None:
                        self._on_ping(payload)
                    continue
                if opcode == OP_PONG:
                    if self._on_pong is not None:
                        self._on_pong(payload)
                    continue
                if opcode == OP_CLOSE:
                    codigo = _validar_close_payload(payload)
                    if self._on_close is not None:
                        self._on_close(codigo)
                    raise CierreWS(codigo)
                if opcode == OP_TEXTO:
                    if es_fin:
                        try:
                            payload.decode("utf-8")
                        except UnicodeDecodeError:
                            raise ErrorWS(1007, "utf8") from None
                        return payload
                    self._en_fragmento = True
                    self._fragmentos = [payload]
                    self._acumulado = len(payload)
                    continue
                # OP_CONT
                self._fragmentos.append(payload)
                self._acumulado += len(payload)
                if es_fin:
                    completo = b"".join(self._fragmentos)
                    self._en_fragmento = False
                    self._fragmentos = []
                    self._acumulado = 0
                    try:
                        completo.decode("utf-8")
                    except UnicodeDecodeError:
                        raise ErrorWS(1007, "utf8") from None
                    return completo
                continue

            resto = fin - time.monotonic()
            if resto <= 0:
                return None
            datos = _recv_con_espera(self.sock, resto, io_lock=self._io_lock)
            if datos is not None:
                self.buf += datos
