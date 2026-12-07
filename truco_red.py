"""Red del truco: protocolo, límites, limpieza de textos ajenos, salas en la red local y
el cliente (`ClienteRed`).

Solo biblioteca estándar y sin pantalla: lo usan el juego (truco.py), el servidor
(truco_servidor.py) y los tests. Nada de lo que llega por la red se usa sin validar.

Protocolo v2: cada mensaje es un objeto JSON en una línea UTF-8 terminada en "\\n".
(v2 suma la consulta a un servidor dedicado y los cierres por vencimiento; un cliente v1
recibe {"t":"error","codigo":"version"} y su juego ya le dice que actualice.)

    C→S  {"t":"hola","v":2,"nombre":"Ana","crear":true}        crear una sala
    C→S  {"t":"hola","v":2,"nombre":"Beto","sala":"K7QM2P"}      unirse (en autohost, sala opcional)
    C→S  {"t":"hola","v":2,"consulta":true}                      ¿qué servidor es? (y se cierra)
    S→C  {"t":"info","v":2,"dedicado":true,"lista":[{"sala":..,"nombre":..}],"lleno":false}
    S→C  {"t":"bienvenida","v":2,"sala":"K7QM2P","token":"<32 hex>","nombre":"Beto"}
    S→C  {"t":"sala","estado":"esperando"|"lista","rival":"Ana"}
    S→C  {"t":"estado","tipo":"mano"|"accion"|"completo","seq":17,"vista":{...},
          "eventos":[...],"pausa":6}      solo lo que ese jugador puede ver (vista relativa)
    C→S  {"t":"accion","seq":17,"a":"truco"}                     seq viejo: se descarta
    C→S  {"t":"listo"}                                            entre manos: repartir ya
    S→C  {"t":"rival","estado":"desconectado"|"volvio"|"se_fue","espera":120}
    C→S  {"t":"volver","v":1,"sala":"K7QM2P","token":"..."}        reconexión
    S→C  {"t":"error","codigo":"accion_invalida"|"viejo"|"version"|"sala_llena"|...}
         (con "version" va "esperada": la versión del servidor)
    ambos {"t":"ping"} / {"t":"pong"}
    C→S  {"t":"chau"}                                             me voy: la sala termina
    S→C  {"t":"cerrando"}                                         el servidor se apaga

Descubrimiento (UDP, puerto PUERTO_DESCUBRIR): el que busca manda {"t":"buscar","v":1} por
broadcast y cada sala abierta contesta {"t":"anuncio","v":1,"nombre":..,"puerto":..,"sala":..}.
"""
import collections
import ipaddress
import json
import queue
import re
import select
import socket
import ssl
import threading
import time
import unicodedata

import truco_ws as ws
from truco_motor import CANTOS_ENVIDO, FRASES, JERARQUIA

VERSION = 2
PUERTO = 4747                   # TCP: la sala
PUERTO_DESCUBRIR = 4748         # UDP: búsqueda de salas en la red local
MAX_LINEA_CLIENTE = 1024        # lo más largo que el servidor acepta de un cliente (bytes)
MAX_LINEA_SERVIDOR = 64 * 1024  # lo más largo que un cliente acepta del servidor
MAX_DATAGRAMA = 512
MAX_PROFUNDIDAD = 6             # anidamiento máximo de un mensaje JSON
MAX_NOMBRE = 14                 # caracteres de un nombre de jugador
MAX_LISTA = 20                  # salas abiertas que manda un servidor al consultarlo
INTERVALO_PING = 5.0            # el cliente manda ping cada tanto...
SILENCIO_CLIENTE = 15.0         # ...y si no oye nada en este tiempo, la conexión se cortó
PLAZO_RECONEXION = 120.0        # cuánto reintenta el cliente (y guarda el asiento el servidor)
RECHAZO_FATAL = 15.0            # conexión rechazada todo este tiempo: la sala ya no existe

ASIENTOS = ("J", "C")
ACCIONES = re.compile(r"^(jugar:[0-2]|envido|real_envido|falta_envido|truco|mazo|quiero|no_quiero|subir)$")
CODIGO_SALA = re.compile(r"^[A-Z0-9]{4,10}$")
ALFABETO_SALA = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"     # sin 0/O ni 1/I: fácil de dictar
LARGO_SALA = 6
TOKEN = re.compile(r"^[0-9a-f]{32}$")
CODIGO_ERROR = re.compile(r"^[a-z_]{1,32}$")
_CANTOS = {"envido", "real_envido", "falta_envido", "truco", "retruco", "vale_cuatro",
           "quiero_retruco", "quiero_vale_cuatro"}


class ErrorProtocolo(ValueError):
    """Un mensaje que no respeta el protocolo (se descarta o se corta la conexión)."""


class ErrorConexion(Exception):
    """No se pudo entrar a la sala. `codigo` es corto y fijo (ver TEXTO_ERROR)."""

    def __init__(self, codigo, detalle=""):
        super().__init__(detalle or codigo)
        self.codigo = codigo


# Textos fijos para cada código: nunca se muestra texto que venga de la red.
TEXTO_ERROR = {
    "version": "El otro juego es de otra versión: actualicen los dos (git pull).",
    "version_vieja": "Tu juego es más viejo que el del otro lado: actualizalo (git pull).",
    "version_servidor": "El servidor tiene una versión más vieja del juego: hay que actualizarlo.",
    "sala_codigo": "No hay ninguna sala abierta con ese código.",
    "codigo": "El código tiene 6 letras y números (ejemplo: K7Q M2P).",
    "sala_vencida": "La sala venció: nadie entró a tiempo. Creá otra.",
    "sala_inactiva": "La sala se cerró por inactividad.",
    "muchas_salas": "Ya tenés varias salas abiertas en ese servidor; cerralas primero.",
    "no_dedicado": "Esa dirección es una sala de la red local, no un servidor: usá «Unirse a una sala».",
    "sala_llena": "La sala ya está completa.",
    "sala_inexistente": "Esa sala ya no existe.",
    "sala_ocupada": "Ya hay una sala abierta en ese servidor.",
    "falta_sala": "Ese servidor pide el código de la sala.",
    "lleno": "El servidor está lleno; probá en un rato.",
    "token": "La sala no reconoció la reconexión.",
    "muchos_intentos": "Demasiados intentos; esperá un minuto.",
    "rechazada": "No se pudo conectar: nadie atiende en esa dirección y puerto.",
    "sin_respuesta": "No hubo respuesta: revisá la IP, y que el que hostea mire [F] firewall.",
    "direccion": "La dirección no es válida (ejemplo: 192.168.1.20:4747 o algo.trycloudflare.com).",
    "dns": "No se encontró ese nombre de servidor: revisá la dirección o si cambió la URL del túnel.",
    "tls": "Error de certificado seguro (TLS): no se pudo verificar la identidad del servidor.",
    "tunel": "El túnel no responde o cambió de URL: pedile al anfitrión la dirección actual.",
    "ws": "El servidor rechazó la conexión WebSocket.",
    "protocolo": "El otro lado no habla el protocolo del truco.",
    "cerrada": "La conexión se cerró.",
}


def texto_error(codigo):
    return TEXTO_ERROR.get(codigo, "No se pudo conectar.")


# ==========================================
# TEXTOS QUE VIENEN DE AFUERA
# ==========================================
# Secuencias de escape completas (CSI, OSC, DCS/SOS/PM/APC, ESC suelto + 1) y sus versiones
# de 8 bits: se borran enteras para que no quede basura como "[31m".
_ESCAPES = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]?"
    r"|\x1b\][^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)?"
    r"|\x1b[PX^_][^\x1b\x9c]*(?:\x1b\\|\x9c)?"
    r"|\x1b.?"
    r"|\x9b[0-?]*[ -/]*[@-~]?"
    r"|[\x90\x98\x9d\x9e\x9f][^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c)?",
    re.DOTALL)


def limpiar_texto(texto, maximo):
    """Texto seguro para dibujar en la terminal: sin secuencias de escape, sin caracteres de
    control (C0, C1, DEL), de formato (bidi, ancho cero), privados ni marcas combinantes, con
    los espacios colapsados y como mucho `maximo` caracteres."""
    if not isinstance(texto, str):
        return ""
    texto = _ESCAPES.sub("", texto[:maximo * 8 + 64])
    salida = []
    for ch in unicodedata.normalize("NFC", texto):
        cat = unicodedata.category(ch)
        if ch in "\t\n\r\x0b\x0c" or cat in ("Zs", "Zl", "Zp"):
            salida.append(" ")          # cualquier espacio o salto de línea: un espacio
        elif cat[0] not in ("C", "M"):  # control, formato, privado, sin asignar, combinante
            salida.append(ch)
    return " ".join("".join(salida).split())[:maximo].strip()


def limpiar_nombre(nombre):
    return limpiar_texto(nombre, MAX_NOMBRE)


def normalizar_codigo(texto):
    """Lo que escribe el jugador ("k7q m2p", "K7Q-M2P") -> "K7QM2P", o None si no es un
    código válido. Los códigos no usan 0, O, 1 ni I: si aparecen, se rechaza (mejor un
    aviso que adivinar)."""
    if not isinstance(texto, str):
        return None
    c = "".join(ch for ch in texto.upper() if ch not in " -_.")
    if len(c) != LARGO_SALA or any(ch not in ALFABETO_SALA for ch in c):
        return None
    return c


def mostrar_codigo(codigo):
    """"K7QM2P" -> "K7Q M2P" (en dos mitades se dicta mejor)."""
    m = len(codigo) // 2
    return codigo[:m] + " " + codigo[m:] if len(codigo) >= 6 else codigo


# ==========================================
# CODIFICAR Y DECODIFICAR
# ==========================================
def codificar(msg):
    """Una línea de protocolo (bytes UTF-8 con "\\n" al final)."""
    return (json.dumps(msg, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            + "\n").encode("utf-8")


def _profundidad(texto):
    """Anidamiento máximo de [] y {} fuera de los strings (sin parsear)."""
    nivel = maximo = 0
    en_str = escape = False
    for ch in texto:
        if en_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                en_str = False
        elif ch == '"':
            en_str = True
        elif ch in "[{":
            nivel += 1
            maximo = max(maximo, nivel)
        elif ch in "]}":
            nivel -= 1
    return maximo


def _sin_constantes(nombre):
    raise ErrorProtocolo(f"constante no permitida: {nombre}")


def decodificar(linea, maximo):
    """bytes (una línea, con o sin "\\n") -> dict con "t". Lanza ErrorProtocolo si es larga,
    no es UTF-8, no es JSON, está muy anidada o no es un objeto con tipo."""
    if len(linea) > maximo + 1:
        raise ErrorProtocolo("linea_larga")
    try:
        texto = linea.decode("utf-8")
    except UnicodeDecodeError:
        raise ErrorProtocolo("utf8") from None
    if _profundidad(texto) > MAX_PROFUNDIDAD:
        raise ErrorProtocolo("anidado")
    try:
        msg = json.loads(texto, parse_constant=_sin_constantes)
    except (ValueError, RecursionError):
        raise ErrorProtocolo("json") from None
    if not isinstance(msg, dict) or not isinstance(msg.get("t"), str):
        raise ErrorProtocolo("sin_tipo")
    return msg


def _entero(x, lo, hi):
    return isinstance(x, int) and not isinstance(x, bool) and lo <= x <= hi


def _numero(x, lo, hi):
    return (isinstance(x, (int, float)) and not isinstance(x, bool) and x == x
            and lo <= x <= hi)


def _exigir(condicion, motivo):
    if not condicion:
        raise ErrorProtocolo(motivo)


def _codigo_sala(x):
    return x.upper() if isinstance(x, str) and CODIGO_SALA.match(x.upper()) else None


# ==========================================
# MENSAJES DEL CLIENTE (los valida el servidor: no se confía en nada)
# ==========================================
def validar_cliente(msg):
    """Lo que manda un cliente, ya normalizado. Solo objetos planos y tipos conocidos."""
    _exigir(len(msg) <= 8, "muchas_claves")
    for k, v in msg.items():
        _exigir(isinstance(k, str) and len(k) <= 16, "clave")
        _exigir(v is None or isinstance(v, (str, int, bool)), "no_plano")
        _exigir(not isinstance(v, str) or len(v) <= 200, "texto_largo")
    t = msg["t"]
    if t == "hola":
        _exigir(_entero(msg.get("v"), 0, 10 ** 6), "version")
        nombre = msg.get("nombre", "")
        _exigir(isinstance(nombre, str), "nombre")
        sala = msg.get("sala")
        _exigir(sala is None or _codigo_sala(sala), "sala")
        crear = msg.get("crear", False)
        _exigir(isinstance(crear, bool), "crear")
        consulta = msg.get("consulta", False)
        _exigir(isinstance(consulta, bool), "consulta")
        return {"t": t, "v": msg["v"], "nombre": nombre, "sala": _codigo_sala(sala),
                "crear": crear, "consulta": consulta}
    if t == "volver":
        _exigir(_entero(msg.get("v"), 0, 10 ** 6), "version")
        _exigir(_codigo_sala(msg.get("sala")), "sala")
        _exigir(isinstance(msg.get("token"), str) and TOKEN.match(msg["token"]), "token")
        return {"t": t, "v": msg["v"], "sala": _codigo_sala(msg["sala"]), "token": msg["token"]}
    if t == "accion":
        _exigir(_entero(msg.get("seq"), 0, 10 ** 9), "seq")
        _exigir(isinstance(msg.get("a"), str) and ACCIONES.match(msg["a"]), "accion")
        return {"t": t, "seq": msg["seq"], "a": msg["a"]}
    if t in ("listo", "ping", "pong", "chau"):
        return {"t": t}
    raise ErrorProtocolo("tipo")


# ==========================================
# MENSAJES DEL SERVIDOR (los valida el cliente: un host malicioso no puede inyectar nada)
# ==========================================
def _asiento(x, nulo=False, parda=False):
    return x in ASIENTOS or (nulo and x is None) or (parda and x == "P")


def _carta(x):
    return (isinstance(x, list) and len(x) == 2 and _entero(x[0], 1, 12)
            and isinstance(x[1], str) and (x[0], x[1]) in JERARQUIA)


_DATOS_EVENTO = {
    "nueva_mano": {"mano": lambda x: _asiento(x)},
    "canto": {"canto": lambda x: x in _CANTOS},
    "quiero": {}, "no_quiero": {}, "mazo": {}, "son_buenas": {}, "fin_partido": {},
    "tengo": {"puntos": lambda x: _entero(x, 0, 33)},
    "son_mejores": {"puntos": lambda x: _entero(x, 0, 33)},
    "carta": {"carta": _carta},
    "ronda": {"n": lambda x: _entero(x, 1, 3), "resultado": lambda x: _asiento(x, parda=True),
              "cartas": lambda x: (isinstance(x, dict) and set(x) == set(ASIENTOS)
                                   and all(_carta(c) for c in x.values()))},
    "mano_ganada": {"ganador": _asiento, "puntos": lambda x: _entero(x, 1, 4)},
    "truco_no_querido": {"ganador": _asiento, "puntos": lambda x: _entero(x, 1, 4),
                         "nivel": lambda x: _entero(x, 2, 4)},
    "truco_al_cuatro": {"ganador": _asiento, "puntos": lambda x: _entero(x, 2, 2)},
    "envido_no_querido": {"ganador": _asiento, "puntos": lambda x: _entero(x, 0, 99),
                          "canto": lambda x: x in CANTOS_ENVIDO},
    "falta_vale": {"puntos": lambda x: _entero(x, 0, 99)},
    "envido_ganado": {"ganador": _asiento, "puntos": lambda x: _entero(x, 0, 99),
                      "canto": lambda x: x in CANTOS_ENVIDO},
    "mazo_suma": {"ganador": _asiento, "puntos": lambda x: _entero(x, 1, 5),
                  "extra": lambda x: isinstance(x, bool)},
}


def validar_evento(e):
    _exigir(isinstance(e, dict) and set(e) <= {"tipo", "quien", "datos", "voz"}, "evento")
    esquema = _DATOS_EVENTO.get(e.get("tipo"))
    _exigir(esquema is not None, "evento_tipo")
    _exigir(_asiento(e.get("quien"), nulo=True), "evento_quien")
    _exigir(e.get("voz") is None or e["voz"] in FRASES, "evento_voz")
    datos = e.get("datos", {})
    _exigir(isinstance(datos, dict) and set(datos) == set(esquema), "evento_datos")
    for k, ok in esquema.items():
        _exigir(ok(datos[k]), f"evento_{k}")
    return e


def validar_vista(v):
    """La vista que dibuja el cliente: cada campo con su tipo y su rango."""
    _exigir(isinstance(v, dict), "vista")
    reglas = {
        "meta": lambda x: _entero(x, 1, 99),
        "puntos": lambda x: (isinstance(x, dict) and set(x) == set(ASIENTOS)
                             and all(_entero(p, 0, 200) for p in x.values())),
        "mano": _asiento,
        "mis_cartas": lambda x: isinstance(x, list) and len(x) <= 3 and all(map(_carta, x)),
        "cartas_rival": lambda x: _entero(x, 0, 3),
        "mi_envido": lambda x: _entero(x, 0, 33),
        "bazas": lambda x: (isinstance(x, list) and 1 <= len(x) <= 3 and all(
            isinstance(b, dict) and set(b) <= set(ASIENTOS) and all(map(_carta, b.values()))
            for b in x)),
        "rondas": lambda x: isinstance(x, list) and len(x) <= 3 and all(
            _asiento(r, parda=True) for r in x),
        "turno": _asiento,
        "nivel": lambda x: _entero(x, 1, 4),
        "quiero_de": lambda x: _asiento(x, nulo=True),
        "truco_pendiente": lambda x: x is None or (
            isinstance(x, list) and len(x) == 2 and _asiento(x[0]) and _entero(x[1], 2, 4)),
        "envido": lambda x: x in ("libre", "pendiente", "cerrado"),
        "envido_cantor": lambda x: _asiento(x, nulo=True),
        "envido_cantos": lambda x: isinstance(x, list) and len(x) <= 4 and all(
            c in CANTOS_ENVIDO for c in x),
        "terminada": lambda x: isinstance(x, bool),
        "ganador": lambda x: _asiento(x, nulo=True),
        "partida_terminada": lambda x: isinstance(x, bool),
        "partida_ganador": lambda x: _asiento(x, nulo=True),
        "quien_actua": lambda x: _asiento(x, nulo=True),
        "acciones": lambda x: isinstance(x, list) and len(x) <= 12 and all(
            isinstance(a, str) and ACCIONES.match(a) for a in x),
        "seq": lambda x: _entero(x, 0, 10 ** 9),
    }
    _exigir(set(v) == set(reglas), "vista_claves")
    for k, ok in reglas.items():
        _exigir(ok(v[k]), f"vista_{k}")
    if v["envido"] == "pendiente":
        _exigir(v["envido_cantos"] and v["envido_cantor"] is not None, "vista_envido")
    return v


def validar_servidor(msg):
    """Lo que manda el servidor, validado. Los nombres vuelven ya limpios."""
    t = msg["t"]
    if t == "bienvenida":
        _exigir(_entero(msg.get("v"), 0, 10 ** 6), "version")
        _exigir(_codigo_sala(msg.get("sala")), "sala")
        _exigir(isinstance(msg.get("token"), str) and TOKEN.match(msg["token"]), "token")
        return {"t": t, "v": msg["v"], "sala": _codigo_sala(msg["sala"]), "token": msg["token"],
                "nombre": limpiar_nombre(msg.get("nombre"))}
    if t == "sala":
        _exigir(msg.get("estado") in ("esperando", "lista"), "sala_estado")
        res = {"t": t, "estado": msg["estado"], "rival": limpiar_nombre(msg.get("rival"))}
        if _entero(msg.get("meta"), 1, 99):
            res["meta"] = msg["meta"]
        return res
    if t == "estado":
        _exigir(msg.get("tipo") in ("mano", "accion", "completo"), "estado_tipo")
        _exigir(_entero(msg.get("seq"), 0, 10 ** 9), "estado_seq")
        eventos = msg.get("eventos")
        _exigir(isinstance(eventos, list) and len(eventos) <= 80, "eventos")
        pausa = msg.get("pausa")
        _exigir(pausa is None or _numero(pausa, 0, 120), "pausa")
        return {"t": t, "tipo": msg["tipo"], "seq": msg["seq"],
                "vista": validar_vista(msg.get("vista")),
                "eventos": [validar_evento(e) for e in eventos], "pausa": pausa}
    if t == "rival":
        _exigir(msg.get("estado") in ("desconectado", "volvio", "se_fue"), "rival_estado")
        espera = msg.get("espera")
        _exigir(espera is None or _numero(espera, 0, 3600), "rival_espera")
        return {"t": t, "estado": msg["estado"], "espera": espera}
    if t == "error":
        codigo = msg.get("codigo")
        _exigir(isinstance(codigo, str) and CODIGO_ERROR.match(codigo), "error_codigo")
        r = {"t": t, "codigo": codigo}
        if _entero(msg.get("esperada"), 0, 10 ** 6):
            r["esperada"] = msg["esperada"]
        return r
    if t == "info":
        _exigir(_entero(msg.get("v"), 0, 10 ** 6), "version")
        lista = msg.get("lista")
        _exigir(lista is None or (isinstance(lista, list) and len(lista) <= MAX_LISTA), "lista")
        salas = []
        for s in lista or []:
            _exigir(isinstance(s, dict) and _codigo_sala(s.get("sala")), "lista_sala")
            salas.append({"sala": _codigo_sala(s["sala"]),
                          "nombre": limpiar_nombre(s.get("nombre")) or "Sala"})
        return {"t": t, "v": msg["v"], "dedicado": msg.get("dedicado") is True,
                "publica": lista is not None, "lista": salas, "lleno": msg.get("lleno") is True}
    if t in ("pong", "ping", "cerrando"):
        return {"t": t}
    raise ErrorProtocolo("tipo")


# ==========================================
# DIRECCIONES Y RED LOCAL
# ==========================================
Destino = collections.namedtuple("Destino", ["esquema", "host", "puerto", "ruta"])
_RUTA_URL = re.compile(r"^/[0-9A-Za-z._~/\-]*$")


def _es_ip(texto):
    try:
        ipaddress.ip_address(texto.split("%", 1)[0])
        return True
    except ValueError:
        return False


def _es_hostname_wss(host):
    """True si `host` parece un dominio público (con letras y punto, no IP ni localhost/.local)."""
    if not host or "." not in host or _es_ip(host):
        return False
    h = host.lower().rstrip(".")
    if h == "localhost" or h.endswith((".local", ".localhost")):
        return False
    return any("a" <= ch <= "z" for ch in h)


def parsear_destino(texto, puerto=PUERTO):
    """Acepta `wss://...`, `ws://...`, `https://...`, `http://...`, un dominio sin puerto
    (ej. `algo.trycloudflare.com` -> `wss://`) o `ip[:puerto]` / `host:puerto` (-> `tcp`).
    Devuelve `Destino(esquema, host, puerto, ruta)` o lanza `ErrorConexion("direccion")`."""
    if not isinstance(texto, str) or len(texto) > 260:
        raise ErrorConexion("direccion")
    if any(ord(c) < 0x20 or ord(c) == 0x7F or 0x80 <= ord(c) <= 0x9F for c in texto):
        raise ErrorConexion("direccion")
    limpio = texto.strip(" \t")
    if not limpio or any(c.isspace() for c in limpio):
        raise ErrorConexion("direccion")
    if any(ch in limpio for ch in "@?#"):
        raise ErrorConexion("direccion")

    if "://" in limpio:
        esq_raw, resto = limpio.split("://", 1)
        esq = esq_raw.lower()
        if esq in ("wss", "https"):
            esquema, defecto = "wss", 443
        elif esq in ("ws", "http"):
            esquema, defecto = "ws", 80
        else:
            raise ErrorConexion("direccion")
        if "/" in resto:
            autoridad, ruta_parte = resto.split("/", 1)
            ruta = "/" + ruta_parte
        else:
            autoridad, ruta = resto, "/"
        if not autoridad or len(ruta) > 128 or not _RUTA_URL.match(ruta):
            raise ErrorConexion("direccion")
        if autoridad.count(":") > 1 and not autoridad.startswith("["):
            raise ErrorConexion("direccion")
        host, p = separar_direccion(autoridad, defecto)
        return Destino(esquema, host.lower(), p, ruta)

    if "/" in limpio:
        autoridad, ruta_parte = limpio.split("/", 1)
        ruta = "/" + ruta_parte
        if not autoridad or len(ruta) > 128 or not _RUTA_URL.match(ruta):
            raise ErrorConexion("direccion")
        if ":" in autoridad:
            raise ErrorConexion("direccion")
        host, _ = separar_direccion(autoridad, 443)
        if not _es_hostname_wss(host):
            raise ErrorConexion("direccion")
        return Destino("wss", host.lower(), 443, ruta)

    host, p = separar_direccion(limpio, puerto)
    tiene_puerto = ("]:" in limpio) if limpio.startswith("[") else (limpio.count(":") == 1)
    if not tiene_puerto and _es_hostname_wss(host):
        return Destino("wss", host.lower(), 443, "/")
    return Destino("tcp", host, p, "")


def formatear_destino(dest):
    """Formato compacto y limpio para mostrar en pantalla y guardar en `ultimo_servidor`."""
    host = f"[{dest.host}]" if ":" in dest.host else dest.host
    if dest.esquema == "tcp":
        return host if dest.puerto == PUERTO else f"{host}:{dest.puerto}"
    defecto = 443 if dest.esquema == "wss" else 80
    puerto = "" if dest.puerto == defecto else f":{dest.puerto}"
    ruta = "" if dest.ruta in ("", "/") else dest.ruta
    return f"{dest.esquema}://{host}{puerto}{ruta}"


def separar_direccion(texto, puerto=PUERTO):
    """"IP", "IP:PUERTO", "nombre:puerto" o "[IPv6]:PUERTO" -> (host, puerto).
    Lanza ErrorConexion("direccion") si no es válida."""
    texto = (texto or "").strip()
    host = texto
    if texto.startswith("["):
        cierre = texto.find("]")
        if cierre < 0:
            raise ErrorConexion("direccion")
        host, resto = texto[1:cierre], texto[cierre + 1:]
        if resto:
            if not resto.startswith(":"):
                raise ErrorConexion("direccion")
            puerto = resto[1:]
    elif texto.count(":") == 1:
        host, puerto = texto.split(":")
    try:
        puerto = int(puerto)
    except (TypeError, ValueError):
        raise ErrorConexion("direccion") from None
    if not (1 <= puerto <= 65535) or not host or len(host) > 253 \
            or not re.match(r"^[0-9A-Za-z.\-:%]+$", host):
        raise ErrorConexion("direccion")
    return host, puerto


def ips_locales():
    """Las IPv4 de esta PC en la red (la de la ruta por defecto primero), sin 127.x.
    No manda nada: "conectar" un socket UDP solo elige la interfaz de salida."""
    ips = []
    for destino in ("192.0.2.1", "10.255.255.255"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((destino, 9))
            ips.append(s.getsockname()[0])
        except OSError:
            pass
        finally:
            s.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.append(info[4][0])
    except (OSError, UnicodeError):
        pass
    vistas = []
    for ip in ips:
        if ip not in vistas and not ip.startswith(("127.", "0.")):
            vistas.append(ip)
    return vistas


def _udp_sin_reset(sock):
    """En Windows, un datagrama que rebota (puerto cerrado) hace fallar el próximo recvfrom
    con WSAECONNRESET; se desactiva ese comportamiento. En otros sistemas no hace nada."""
    ioctl = getattr(sock, "ioctl", None)
    flag = getattr(socket, "SIO_UDP_CONNRESET", None)
    if ioctl is not None and flag is not None:
        try:
            ioctl(flag, False)
        except (OSError, ValueError):
            pass


def _broadcast_24(ip):
    partes = ip.split(".")
    if len(partes) != 4 or ip.startswith("169.254."):
        return None
    return ".".join(partes[:3] + ["255"])


def buscar_salas(espera=0.8, puerto=PUERTO_DESCUBRIR, destinos=None, crear_socket=None):
    """Salas abiertas en la red local: [{"ip", "puerto", "nombre", "sala"}].

    Manda la búsqueda por broadcast (y a esta misma PC) y junta las respuestas durante
    `espera` segundos. La IP es la de quien contestó, nunca la que diga el mensaje."""
    if destinos is None:
        destinos = ["255.255.255.255", "127.0.0.1"]
        for ip in ips_locales():
            b = _broadcast_24(ip)
            if b and b not in destinos:
                destinos.append(b)
    crear_socket = crear_socket or (lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    sock = crear_socket()
    salas = {}
    try:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except OSError:
            pass
        _udp_sin_reset(sock)
        consulta = codificar({"t": "buscar", "v": VERSION})
        for d in destinos:
            try:
                sock.sendto(consulta, (d, puerto))
            except OSError:
                pass
        fin = time.monotonic() + espera
        while True:
            resto = fin - time.monotonic()
            if resto <= 0:
                break
            sock.settimeout(resto)
            try:
                datos, (ip, _) = sock.recvfrom(MAX_DATAGRAMA + 1)[:2]
            except socket.timeout:
                break
            except OSError:
                continue
            sala = leer_anuncio(datos)
            if sala is None:
                continue
            # la misma sala puede contestar por varias interfaces (loopback, la red, puentes
            # virtuales): se prefiere la IP que el host dice que es la suya principal, pero
            # solo entre las que contestaron de verdad
            principal = sala.pop("principal") == ip
            sala["ip"] = ip
            clave = (sala["sala"], sala["puerto"])
            previa = salas.get(clave)
            if (previa is None or (principal and not previa["_principal"])
                    or (previa["ip"].startswith("127.") and not ip.startswith("127.")
                        and not previa["_principal"])):
                sala["_principal"] = principal
                salas[clave] = sala
    finally:
        sock.close()
    for s in salas.values():
        del s["_principal"]
    return sorted(salas.values(), key=lambda s: (s["nombre"].lower(), s["ip"]))


def leer_anuncio(datos):
    """Un datagrama de respuesta -> {"nombre", "puerto", "sala"} o None si no sirve."""
    if len(datos) > MAX_DATAGRAMA:
        return None
    try:
        msg = decodificar(datos, MAX_DATAGRAMA)
    except ErrorProtocolo:
        return None
    if msg.get("t") != "anuncio" or msg.get("v") != VERSION:
        return None
    if not _entero(msg.get("puerto"), 1, 65535) or not _codigo_sala(msg.get("sala")):
        return None
    principal = msg.get("ip")
    if not (isinstance(principal, str) and re.match(r"^[0-9.]{7,15}$", principal)):
        principal = None
    res = {"nombre": limpiar_nombre(msg.get("nombre")) or "Sala", "puerto": msg["puerto"],
           "sala": _codigo_sala(msg["sala"]), "principal": principal}
    if _entero(msg.get("meta"), 1, 99):
        res["meta"] = msg["meta"]
    return res


class Anunciador:
    """Contesta las búsquedas de la red local mientras `info()` devuelva algo (un dict con
    nombre, puerto y sala). Hilo propio con socket bloqueante: anda igual en Windows."""

    MAX_RESPUESTAS = 20         # por segundo: que no sirva para rebotar tráfico

    def __init__(self, info, puerto=PUERTO_DESCUBRIR, host=""):
        self.info = info
        self.puerto = puerto
        self.host = host
        self._sock = None
        self._hilo = None
        self._parar = threading.Event()
        self.consultas = 0

    def iniciar(self):
        """Devuelve False si el puerto UDP no está disponible (se sigue sin anunciar)."""
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((self.host, self.puerto))
        except OSError:
            s.close()
            return False
        _udp_sin_reset(s)
        s.settimeout(0.5)
        self._sock = s
        self._hilo = threading.Thread(target=self._bucle, name="truco-anuncio", daemon=True)
        self._hilo.start()
        return True

    def _bucle(self):
        ventana, respuestas = time.monotonic(), 0
        while not self._parar.is_set():
            try:
                datos, origen = self._sock.recvfrom(MAX_DATAGRAMA + 1)[:2]
            except socket.timeout:
                continue
            except OSError:
                if self._parar.is_set():
                    return
                time.sleep(0.1)
                continue
            try:
                msg = decodificar(datos, MAX_DATAGRAMA)
            except ErrorProtocolo:
                continue
            if msg.get("t") != "buscar" or msg.get("v") != VERSION:
                continue
            self.consultas += 1
            ahora = time.monotonic()
            if ahora - ventana >= 1.0:
                ventana, respuestas = ahora, 0
            if respuestas >= self.MAX_RESPUESTAS:
                continue
            try:
                datos_sala = self.info()
            except Exception:       # noqa: BLE001 - el anuncio nunca rompe el servidor
                datos_sala = None
            if not datos_sala:
                continue
            respuestas += 1
            try:
                self._sock.sendto(codificar(dict(datos_sala, t="anuncio", v=VERSION)), origen)
            except OSError:
                pass

    def detener(self):
        self._parar.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._hilo is not None:
            self._hilo.join(1.0)


# ==========================================
# AYUDA PARA EL FIREWALL
# ==========================================
def ayuda_firewall(puerto=PUERTO, puerto_udp=PUERTO_DESCUBRIR, sistema=None, hay=None,
                   firewalld_activo=None):
    """Líneas cortas para el que hostea cuando nadie se puede conectar.
    `sistema` ("nt", "posix"), `hay` (nombre -> bool) y `firewalld_activo` se pueden
    inyectar para los tests."""
    import os
    import shutil
    import subprocess
    sistema = sistema or os.name
    if sistema == "nt":
        return [
            "Windows: en el aviso del Firewall marcá «Redes privadas» y Permitir acceso.",
            "Si tu red figura como Pública: Configuración > Red e Internet > tu Wi-Fi o",
            "Ethernet > Tipo de perfil de red: Privada.",
            "Si ya lo rechazaste, en una terminal como administrador:",
            f'netsh advfirewall firewall add rule name="Truco" dir=in action=allow '
            f"protocol=TCP localport={puerto} profile=private",
            f'netsh advfirewall firewall add rule name="Truco (buscar)" dir=in action=allow '
            f"protocol=UDP localport={puerto_udp} profile=private",
        ]
    hay = hay or (lambda nombre: shutil.which(nombre) is not None)
    if hay("firewall-cmd"):
        if firewalld_activo is None:
            try:
                r = subprocess.run(["firewall-cmd", "--state"], capture_output=True, text=True,
                                   timeout=2)
                firewalld_activo = r.stdout.strip() == "running"
            except (OSError, subprocess.SubprocessError):
                firewalld_activo = True
        if firewalld_activo:
            return [
                "Fedora y otras con firewalld: abrí el puerto hasta reiniciar con",
                f"sudo firewall-cmd --add-port={puerto}/tcp --add-port={puerto_udp}/udp",
                "(sumá --permanent para dejarlo abierto).",
            ]
    if hay("ufw"):
        return [
            "Con ufw (Ubuntu, Mint…):",
            f"sudo ufw allow {puerto}/tcp && sudo ufw allow {puerto_udp}/udp",
        ]
    return [
        "Si tenés un firewall, abrí el puerto de la sala, por ejemplo:",
        f"sudo iptables -I INPUT -p tcp --dport {puerto} -j ACCEPT",
    ]


# ==========================================
# CLIENTE
# ==========================================
def codigo_version(otra):
    """Qué decir cuando el otro lado habla otra versión del protocolo."""
    if otra is None:
        return "version"
    return "version_vieja" if otra > VERSION else "version_servidor"


def codigo_rechazo(err):
    """El código de error para mostrar (el de versión dice quién tiene que actualizar)."""
    if err["codigo"] == "version":
        return codigo_version(err.get("esperada"))
    return err["codigo"]


def consultar_servidor(host, puerto=PUERTO, espera=5.0, *, esquema="tcp", ruta="/",
                       ssl_context=None):
    """Pregunta a un servidor qué es y qué salas abiertas muestra. Devuelve el "info"
    validado ({"dedicado", "publica", "lista", "lleno"}) o lanza ErrorConexion. Un servidor
    v1 contesta error de versión (sin pistas: se asume que es más viejo)."""
    cli = ClienteRed(host, puerto, esquema=esquema, ruta=ruta, ssl_context=ssl_context)
    sock = cli._abrir(espera)
    try:
        _, info = cli._saludo(sock, {"t": "hola", "v": VERSION, "consulta": True}, espera)
    except ErrorConexion as e:
        if e.codigo == "version" or e.codigo == "mensaje_invalido":
            raise ErrorConexion("version_servidor") from None
        raise
    try:
        sock.close()
    except OSError:
        pass
    if info["t"] != "info":
        raise ErrorConexion("protocolo")
    return info


class _Lector:
    """Lee líneas de un socket con tope de tamaño (sin makefile: anda con timeouts)."""

    def __init__(self, sock, maximo):
        self.sock = sock
        self.maximo = maximo
        self.buf = bytearray()

    def linea(self, espera):
        """La próxima línea (bytes, sin "\\n"), o None si pasó `espera` sin una entera."""
        fin = time.monotonic() + espera
        while True:
            i = self.buf.find(b"\n")
            if i >= 0:
                linea = bytes(self.buf[:i])
                del self.buf[:i + 1]
                if len(linea) > self.maximo:
                    raise ErrorProtocolo("linea_larga")
                return linea
            if len(self.buf) > self.maximo:
                raise ErrorProtocolo("linea_larga")
            resto = fin - time.monotonic()
            if resto <= 0:
                return None
            # select y después recv: el timeout del socket queda para los envíos (otro hilo)
            listos, _, _ = select.select([self.sock], [], [], resto)
            if not listos:
                return None
            try:
                datos = self.sock.recv(65536)
            except (socket.timeout, BlockingIOError):
                continue
            if not datos:
                raise ConnectionError("cerrada")
            self.buf += datos


class ClienteRed:
    """Conexión con una sala. Lee en un hilo aparte y deja los mensajes (ya validados) en
    una cola; `al_llegar()` avisa que hay algo (el juego le pasa `terminal.despertar`).

    Si la conexión se corta, reintenta solo con el token de la sala y la partida sigue
    donde estaba. Mensajes propios del cliente (nunca vienen de la red):
        {"t": "_red", "estado": "reconectando", "intento": n}
        {"t": "_red", "estado": "reconectado"}
        {"t": "_red", "estado": "perdida", "motivo": codigo}
    """

    def __init__(self, host, puerto=PUERTO, nombre="", sala=None, crear=False, al_llegar=None,
                 plazo_reconexion=PLAZO_RECONEXION, intervalo_ping=INTERVALO_PING,
                 silencio_max=SILENCIO_CLIENTE, rechazo_fatal=RECHAZO_FATAL,
                 espera_reintento=1.0, esquema="tcp", ruta="/", ssl_context=None):
        self.host = host
        self.puerto = puerto
        self.esquema = esquema
        self.es_ws = esquema in ("ws", "wss")
        self.es_tls = esquema == "wss"
        self.ruta = ruta or "/"
        self._ssl_context = ssl_context
        self._ws_resto = b""
        self.nombre = limpiar_nombre(nombre)
        self.sala = sala
        self.crear = crear
        self.al_llegar = al_llegar
        self.plazo_reconexion = plazo_reconexion
        self.intervalo_ping = intervalo_ping
        self.silencio_max = silencio_max
        self.rechazo_fatal = rechazo_fatal
        self.espera_reintento = espera_reintento
        self.token = None
        self.cola = queue.Queue()
        self.conectado = False
        self._sock = None
        self._lector = None
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._hilo = None
        self._ultimo_rx = self._ultimo_tx = time.monotonic()
        self.invalidos = 0

    # --- conexión ---
    def _codificar_envio(self, msg):
        datos = codificar(msg)
        if self.es_ws:
            return ws.frame_texto(datos.rstrip(b"\n"), enmascarar=True)
        return datos

    def _abrir(self, espera):
        try:
            sock = socket.create_connection((self.host, self.puerto), timeout=espera)
        except ConnectionRefusedError:
            raise ErrorConexion("rechazada") from None
        except socket.timeout:
            raise ErrorConexion("sin_respuesta") from None
        except socket.gaierror:
            raise ErrorConexion("dns") from None
        except OSError as e:
            raise ErrorConexion("sin_respuesta", str(e)) from None
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        if self.es_tls:
            ctx = self._ssl_context or ssl.create_default_context()
            try:
                sock.settimeout(espera)
                sock = ctx.wrap_socket(sock, server_hostname=self.host)
            except (ssl.SSLCertVerificationError, ssl.SSLError):
                sock.close()
                raise ErrorConexion("tls") from None
            except socket.timeout:
                sock.close()
                raise ErrorConexion("sin_respuesta") from None
            except OSError:
                sock.close()
                raise ErrorConexion("cerrada") from None
        if self.es_ws:
            try:
                self._ws_resto = ws.handshake_cliente(
                    sock, self.host, self.puerto, self.ruta,
                    tls=self.es_tls, espera=espera)
            except ws.ErrorHandshake as e:
                sock.close()
                if e.status in (404, 502, 503, 530):
                    raise ErrorConexion("tunel") from None
                raise ErrorConexion("ws") from None
            except (TimeoutError, socket.timeout):
                sock.close()
                raise ErrorConexion("sin_respuesta") from None
            except (ConnectionError, OSError):
                sock.close()
                raise ErrorConexion("cerrada") from None
        return sock

    def _saludo(self, sock, msg, espera):
        """Manda `msg` (hola o volver) y espera la bienvenida. Devuelve (lector, bienvenida)."""
        if self.es_ws:
            resto, self._ws_resto = self._ws_resto, b""

            def al_ping(payload):
                self._ultimo_rx = time.monotonic()
                with self._lock:
                    try:
                        sock.sendall(ws.frame_pong(payload, enmascarar=True))
                        self._ultimo_tx = time.monotonic()
                    except OSError:
                        pass

            def al_pong(_payload):
                self._ultimo_rx = time.monotonic()

            def al_close(codigo):
                with self._lock:
                    try:
                        sock.sendall(ws.frame_close(codigo, enmascarar=True))
                    except OSError:
                        pass

            lector = ws.LectorWSSync(
                sock, MAX_LINEA_SERVIDOR, inicial=resto,
                io_lock=self._lock if self.es_tls else None,
                on_ping=al_ping, on_pong=al_pong, on_close=al_close,
            )
        else:
            lector = _Lector(sock, MAX_LINEA_SERVIDOR)
        try:
            sock.settimeout(espera)
            sock.sendall(self._codificar_envio(msg))
            fin = time.monotonic() + espera
            while True:
                resto_t = fin - time.monotonic()
                linea = lector.linea(resto_t) if resto_t > 0 else None
                if linea is None:
                    raise ErrorConexion("sin_respuesta")
                r = validar_servidor(decodificar(linea, MAX_LINEA_SERVIDOR))
                if r["t"] == "error":
                    raise ErrorConexion(codigo_rechazo(r))
                if r["t"] in ("bienvenida", "info"):
                    if r["v"] != VERSION:
                        raise ErrorConexion(codigo_version(r["v"]))
                    return lector, r
        except (ErrorProtocolo, ws.ErrorWS):
            sock.close()
            raise ErrorConexion("protocolo") from None
        except ErrorConexion:
            sock.close()
            raise
        except (OSError, ConnectionError, ws.CierreWS):
            sock.close()
            raise ErrorConexion("cerrada") from None

    def conectar(self, espera=5.0):
        """Entra a la sala (crea o se une). Devuelve la bienvenida o lanza ErrorConexion."""
        sock = self._abrir(espera)
        hola = {"t": "hola", "v": VERSION, "nombre": self.nombre}
        if self.crear:
            hola["crear"] = True
        elif self.sala:
            hola["sala"] = self.sala
        lector, b = self._saludo(sock, hola, espera)
        self.sala, self.token = b["sala"], b["token"]
        self.nombre = b["nombre"] or self.nombre
        self._sock, self._lector = sock, lector
        self.conectado = True
        self._ultimo_rx = self._ultimo_tx = time.monotonic()
        self._hilo = threading.Thread(target=self._bucle, name="truco-cliente", daemon=True)
        self._hilo.start()
        return b

    # --- API para el juego ---
    def recibir(self, espera=None):
        """El próximo mensaje de la cola, o None (sin esperar si `espera` es None)."""
        try:
            if espera is None:
                return self.cola.get_nowait()
            return self.cola.get(timeout=espera)
        except queue.Empty:
            return None

    def enviar(self, msg):
        """Manda `msg`. Devuelve False si ahora no hay conexión (la reconexión reenvía el
        estado y se vuelve a elegir)."""
        with self._lock:
            sock = self._sock
            if sock is None:
                return False
            try:
                sock.sendall(self._codificar_envio(msg))
                self._ultimo_tx = time.monotonic()
                return True
            except OSError:
                try:
                    sock.shutdown(socket.SHUT_RDWR)     # que el hilo lector lo note
                except OSError:
                    pass
                return False

    def cerrar(self, chau=True):
        """Cierra la conexión; con `chau`, avisa que uno se va (la sala termina)."""
        self._parar.set()
        with self._lock:
            sock, self._sock = self._sock, None
            if sock is not None and chau:
                # chau, fin de escritura y esperar a que el servidor cierre: si se cerrara con
                # datos sin leer, el sistema manda un RST que puede llegar antes que el chau
                # (y el servidor creería que fue un corte y esperaría la reconexión)
                try:
                    sock.settimeout(1.0)
                    sock.sendall(self._codificar_envio({"t": "chau"}))
                    if self.es_ws:
                        sock.sendall(ws.frame_close(1000, enmascarar=True))
                    if not self.es_tls:
                        sock.shutdown(socket.SHUT_WR)
                    fin = time.monotonic() + 1.5
                    while time.monotonic() < fin and sock.recv(65536):
                        pass
                except OSError:
                    pass
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        self.conectado = False
        if self._hilo is not None and self._hilo is not threading.current_thread():
            self._hilo.join(2.0)

    # --- hilo lector ---
    def _poner(self, msg):
        self.cola.put(msg)
        if self.al_llegar is not None:
            try:
                self.al_llegar()
            except Exception:       # noqa: BLE001 - avisar nunca rompe la conexión
                pass

    def _bucle(self):
        while not self._parar.is_set():
            motivo = self._atender()
            with self._lock:
                sock, self._sock = self._sock, None
            if sock is not None:
                sock.close()
            self.conectado = False
            if self._parar.is_set():
                return
            if motivo is not None:          # el servidor terminó la sala o se apaga
                self._poner({"t": "_red", "estado": "perdida", "motivo": motivo})
                return
            if not self._reconectar():
                return

    def _atender(self):
        """Lee hasta que la conexión se corta. Devuelve None si conviene reconectar o un
        motivo si no tiene sentido (el servidor se apagó)."""
        lector = self._lector
        cerrando = False
        while not self._parar.is_set():
            ahora = time.monotonic()
            if ahora - self._ultimo_tx >= self.intervalo_ping:
                if not self.enviar({"t": "ping"}):
                    return "cerrando" if cerrando else None
            if ahora - self._ultimo_rx > self.silencio_max:
                return None
            try:
                linea = lector.linea(min(0.5, self.intervalo_ping))
            except (ErrorProtocolo, ws.ErrorWS):
                return "protocolo"
            except (OSError, ConnectionError, ValueError, ws.CierreWS):
                return "cerrando" if cerrando else None
            if linea is None:
                continue
            self._ultimo_rx = time.monotonic()
            try:
                msg = validar_servidor(decodificar(linea, MAX_LINEA_SERVIDOR))
            except ErrorProtocolo:
                self.invalidos += 1
                if self.invalidos > 20:
                    return "protocolo"
                continue
            if msg["t"] == "pong":
                continue
            if msg["t"] == "ping":
                self.enviar({"t": "pong"})
                continue
            if msg["t"] == "cerrando":
                cerrando = True
            self._poner(msg)
        return None

    def _reconectar(self):
        inicio = time.monotonic()
        rechazos_desde = None
        intento = 0
        while not self._parar.is_set():
            transcurrido = time.monotonic() - inicio
            if transcurrido > self.plazo_reconexion:
                self._poner({"t": "_red", "estado": "perdida", "motivo": "sin_respuesta"})
                return False
            intento += 1
            self._poner({"t": "_red", "estado": "reconectando", "intento": intento})
            try:
                sock = self._abrir(3.0)
                lector, _ = self._saludo(
                    sock, {"t": "volver", "v": VERSION, "sala": self.sala, "token": self.token}, 5.0)
            except ErrorConexion as e:
                if e.codigo in ("token", "sala_inexistente", "version", "version_vieja",
                                "version_servidor", "protocolo", "tls"):
                    self._poner({"t": "_red", "estado": "perdida", "motivo": e.codigo})
                    return False
                if e.codigo in ("rechazada", "tunel"):
                    rechazos_desde = rechazos_desde or time.monotonic()
                    if time.monotonic() - rechazos_desde > self.rechazo_fatal:
                        self._poner({"t": "_red", "estado": "perdida", "motivo": e.codigo})
                        return False
                else:
                    rechazos_desde = None
                self._parar.wait(self.espera_reintento)
                continue
            with self._lock:
                if self._parar.is_set():
                    sock.close()
                    return False
                self._sock, self._lector = sock, lector
            self.conectado = True
            self._ultimo_rx = self._ultimo_tx = time.monotonic()
            self._poner({"t": "_red", "estado": "reconectado"})
            return True
        return False
