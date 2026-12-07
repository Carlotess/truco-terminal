"""Servidor del truco en red: salas de dos jugadores, autoritativo y sin pantalla.

Reparte, valida cada acción con el motor (`truco_motor`) y le manda a cada jugador solo su
vista: las cartas del rival y el mazo nunca salen de acá. Corre embebido en el juego del
que hostea (`ServidorEnHilo`, el que hostea es un cliente más) o solo, como servidor
dedicado con muchas salas, cada una con su código de 6 letras:

    python3 truco_servidor.py --host 0.0.0.0 --puerto 4747 --max-salas 50

(en Docker: ver Dockerfile y compose.yaml). Sin TLS: las jugadas viajan en claro.

Solo biblioteca estándar (asyncio). El protocolo está en `truco_red`.
"""
import argparse
import asyncio
import collections
import hmac
import ipaddress
import logging
import os
import random
import secrets
import sys
import threading
import time

import truco_red as red
import truco_ws as ws
from truco_motor import META, OTRO, Jugador, Mesa

log = logging.getLogger("truco.servidor")

ALFABETO_SALA = red.ALFABETO_SALA     # sin 0/O ni 1/I: 32^6 ≈ mil millones de códigos
LARGO_SALA = red.LARGO_SALA
PAUSA_MANO = 6.0            # entre manos: este tiempo, o hasta que los dos digan "listo"
ESPERA_HOLA = 10.0          # el primer mensaje tiene que llegar en este tiempo
SILENCIO_MAX = 30.0         # una conexión callada este tiempo se da por cortada
FIN_SALA = 30.0             # terminado el partido, la sala vive un poco (reconexiones)
MAX_CONEXIONES = 32
MAX_POR_IP = 6
MAX_SALAS = 64
MAX_SALIDA = 512 * 1024     # bytes sin leer por un cliente: si los supera, se lo corta
MAX_ERRORES = 8             # mensajes inválidos antes de cortar
MAX_MENSAJES = 30           # ráfaga de mensajes por conexión (se recarga 15 por segundo)
MAX_FALLOS_IP = 20          # saludos fallidos por IP y por minuto (códigos o tokens)
MAX_NUEVAS_IP = 40          # conexiones nuevas por IP y por minuto
MAX_SALAS_IP = 3            # salas sin terminar creadas desde una misma IP
ESPERA_SALA = 15 * 60.0     # servidor dedicado: una sala sin rival vence a los 15 minutos
INACTIVIDAD_SALA = 20 * 60.0    # una partida sin ninguna jugada este tiempo se cierra
VIDA_SALA = 6 * 3600.0      # ninguna sala dura más que esto
BARRIDO = 15.0              # cada cuánto se revisan vencimientos y se limpian contadores
ESPERA_PROXY = 5.0          # el encabezado PROXY tiene que llegar entero en este tiempo
ESPERA_WS = ws.ESPERA_HANDSHAKE     # el handshake HTTP/WS tiene que llegar entero en este tiempo
KEEPALIVE_WS = 25.0         # ping WebSocket periódico para evitar cortes por inactividad (~100 s en CF)
MAX_PROXY_V1 = 107          # largo máximo de la línea PROXY v1 (con \r\n), según la norma
MAX_PROXY_V2 = 512          # bytes de direcciones y TLV que se aceptan en un encabezado v2
FIRMA_PROXY_V2 = b"\r\n\r\n\x00\r\nQUIT\n"
_DEFECTO = object()


class ErrorProxy(ValueError):
    """Encabezado PROXY ausente, truncado o inválido."""


def redes_proxy(texto):
    """"172.30.98.10" o "172.30.98.0/24, fd00::/8" -> [ip_network]. ValueError si no vale."""
    redes = []
    for parte in (texto or "").split(","):
        parte = parte.strip()
        if parte:
            redes.append(ipaddress.ip_network(parte, strict=False))
    return redes


def _ip_normal(ip):
    """ip_address de un texto de peername ("::ffff:1.2.3.4" -> 1.2.3.4, sin %zona)."""
    a = ipaddress.ip_address(str(ip).split("%", 1)[0])
    if a.version == 6 and a.ipv4_mapped is not None:
        a = a.ipv4_mapped
    return a


async def leer_proxy(reader):
    """Lee el encabezado PROXY (v1 o v2) que manda el túnel antes de cualquier dato y
    devuelve la IP del cliente de verdad (texto). Lanza ErrorProxy si no hay un encabezado
    válido de una conexión TCP: sin encabezado, LOCAL, UNKNOWN, UDP o UNIX se rechazan.
    Lee exactamente el encabezado: lo que sigue (el "hola") queda en el reader."""
    try:
        inicio = await reader.readexactly(16)
    except asyncio.IncompleteReadError:
        raise ErrorProxy("truncado") from None
    if inicio[:12] == FIRMA_PROXY_V2:
        version, comando = inicio[12] >> 4, inicio[12] & 0x0F
        familia, largo = inicio[13], int.from_bytes(inicio[14:16], "big")
        if version != 2:
            raise ErrorProxy("v2_version")
        if comando != 1:
            raise ErrorProxy("v2_comando")          # LOCAL (0) u otro: no trae el cliente
        if familia == 0x11:                         # TCP sobre IPv4
            minimo = 12
        elif familia == 0x21:                       # TCP sobre IPv6
            minimo = 36
        else:
            raise ErrorProxy("v2_familia")
        if largo < minimo or largo > MAX_PROXY_V2:
            raise ErrorProxy("v2_largo")
        try:
            resto = await reader.readexactly(largo)
        except asyncio.IncompleteReadError:
            raise ErrorProxy("truncado") from None
        ip = ipaddress.IPv4Address(resto[0:4]) if familia == 0x11 \
            else ipaddress.IPv6Address(resto[0:16])
        return str(_ip_normal(ip))
    if not inicio.startswith(b"PROXY "):
        raise ErrorProxy("sin_encabezado")
    linea = bytearray(inicio)
    if b"\r\n" in linea[:-2] or b"\n" in linea[:-1]:
        raise ErrorProxy("v1_formato")      # demasiado corto para un TCP4/TCP6 de verdad
    while not linea.endswith(b"\r\n"):
        if linea.endswith(b"\n"):
            raise ErrorProxy("v1_formato")
        if len(linea) >= MAX_PROXY_V1:
            raise ErrorProxy("v1_largo")
        try:
            linea += await reader.readexactly(1)
        except asyncio.IncompleteReadError:
            raise ErrorProxy("truncado") from None
    try:
        partes = linea[:-2].decode("ascii").split(" ")
    except UnicodeDecodeError:
        raise ErrorProxy("v1_texto") from None
    if len(partes) != 6 or partes[1] not in ("TCP4", "TCP6"):
        raise ErrorProxy("v1_formato")              # UNKNOWN o basura
    _, familia, origen, destino, p_origen, p_destino = partes
    try:
        ips = [ipaddress.ip_address(origen), ipaddress.ip_address(destino)]
        puertos = [int(p_origen), int(p_destino)]
    except ValueError:
        raise ErrorProxy("v1_direccion") from None
    if any(ip.version != (4 if familia == "TCP4" else 6) for ip in ips) \
            or not all(0 <= p <= 65535 and str(p) == t for p, t in zip(puertos, (p_origen, p_destino))):
        raise ErrorProxy("v1_direccion")
    return str(_ip_normal(ips[0]))


class Conexion:
    """Un cliente conectado. Escribe sin esperar (el loop no se traba con un cliente lento):
    si deja de leer y se le acumula demasiado, se lo corta."""

    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        peer = writer.get_extra_info("peername") or ("?", 0)
        self.ip = peer[0]
        self.sala = None
        self.q = None
        self.cerrada = False
        self.errores = 0
        self._cubeta = float(MAX_MENSAJES)
        self._t_cubeta = time.monotonic()
        self.ws = None              # LectorWSAsync si la conexión subió a WebSocket
        self._inicial = b""         # byte inicial ya leído al distinguir TCP de HTTP en --ws
        self._ultimo_tx = time.monotonic()
        self._keepalive = None      # TimerHandle del ping WebSocket periódico

    def _escribir_crudo(self, datos):
        if self.cerrada:
            return
        try:
            self.writer.write(datos)
            self._ultimo_tx = time.monotonic()
            if self.writer.transport.get_write_buffer_size() > MAX_SALIDA:
                log.warning("%s no lee lo que se le manda: se corta", self.ip)
                self.cerrar()
        except (OSError, RuntimeError, AttributeError):
            self.cerrar()

    def enviar(self, msg):
        if self.cerrada:
            return
        datos = red.codificar(msg)
        if self.ws is not None:
            datos = ws.frame_texto(datos.rstrip(b"\n"), enmascarar=False)
        self._escribir_crudo(datos)

    def enviar_ping_ws(self, payload=b"truco"):
        if self.ws is not None and not self.cerrada:
            self._escribir_crudo(ws.frame_ping(payload, enmascarar=False))

    def enviar_pong_ws(self, payload=b""):
        if self.ws is not None and not self.cerrada:
            self._escribir_crudo(ws.frame_pong(payload, enmascarar=False))

    def cerrar_ws(self, codigo=1000):
        if self.ws is not None and not self.cerrada:
            try:
                self.writer.write(ws.frame_close(codigo, enmascarar=False))
            except (OSError, RuntimeError, AttributeError):
                pass
        self.cerrar()

    def error(self, codigo):
        self.enviar({"t": "error", "codigo": codigo})

    def permitir(self):
        ahora = time.monotonic()
        self._cubeta = min(MAX_MENSAJES, self._cubeta + (ahora - self._t_cubeta) * 15)
        self._t_cubeta = ahora
        if self._cubeta < 1:
            return False
        self._cubeta -= 1
        return True

    def cerrar(self):
        if self._keepalive is not None:
            self._keepalive.cancel()
            self._keepalive = None
        if not self.cerrada:
            self.cerrada = True
            try:
                self.writer.close()
            except (OSError, RuntimeError):
                pass


class Asiento:
    def __init__(self, nombre, con):
        self.nombre = nombre
        self.con = con
        self.token = secrets.token_hex(16)      # 128 bits; solo lo conoce su dueño
        self.eventos = []       # los de la mano en curso, ya relativos (para reconectar)
        self.listo = False
        self.plazo = None       # TimerHandle: si no vuelve a tiempo, abandonó


class JugadorRemoto(Jugador):
    """Adapta la Mesa a la red: lo que la mesa le avisa al jugador se manda por su conexión."""

    def __init__(self, sala, q):
        self.sala = sala
        self.q = q

    def empezar_mano(self, eventos, vista):
        self.sala._mandar_estado(self.q, "mano", eventos, vista, reiniciar=True)

    def notificar(self, eventos, vista):
        self.sala._mandar_estado(self.q, "accion", eventos, vista)


class Sala:
    """Dos asientos ("J" el que crea, "C" el que se une) y una Mesa. Avanza por mensajes:
    cada acción se valida contra `acciones()` del motor y con el número de jugada (`seq`)."""

    def __init__(self, servidor, codigo, meta=META, rng=None):
        self.servidor = servidor
        self.codigo = codigo
        self.meta = meta
        self.rng = rng if rng is not None else random.Random(secrets.randbits(64))
        self.asientos = {}
        self.estado = "esperando"   # esperando, jugando, entre_manos, terminada
        self.creada = self.actividad = servidor.loop.time() if servidor.loop else 0.0
        self.ip = ""                # la del que la creó (límite de salas por IP)
        self.mesa = None
        self._pausa = None
        self._fin_pausa = None
        self._cierre = None

    # --- utilidades ---
    def _loop(self):
        return self.servidor.loop

    def enviar(self, q, msg):
        a = self.asientos.get(q)
        if a is not None and a.con is not None:
            a.con.enviar(msg)

    def nombre(self, q):
        a = self.asientos.get(q)
        return a.nombre if a else ""

    def tocar(self):
        """Hubo actividad de los jugadores (la sala no está abandonada)."""
        self.actividad = self._loop().time()

    def vencer(self, codigo):
        """Cierra la sala avisando por qué (sala_vencida, sala_inactiva)."""
        if self.estado == "terminada":
            return
        log.info("sala %s: se cierra (%s)", self.codigo, codigo)
        for q in self.asientos:
            self.enviar(q, {"t": "error", "codigo": codigo})
            self.enviar(q, {"t": "cerrando"})
        self._terminar(0.5)

    # --- entrar y empezar ---
    def sentar(self, nombre, con):
        q = "J" if "J" not in self.asientos else "C"
        a = self.asientos[q] = Asiento(nombre, con)
        con.sala, con.q = self, q
        self.tocar()
        if len(self.asientos) == 2:
            self.estado = "jugando"         # ya no se anuncia en la red
        self.servidor._actualizar_anuncio()     # antes de contestar: sin carreras
        con.enviar({"t": "bienvenida", "v": red.VERSION, "sala": self.codigo,
                    "token": a.token, "nombre": nombre})
        if len(self.asientos) == 1:
            con.enviar({"t": "sala", "estado": "esperando"})
        else:
            self.empezar()
        return q

    def empezar(self):
        mano = self.rng.choice(("J", "C"))
        self.mesa = Mesa({q: JugadorRemoto(self, q) for q in ("J", "C")}, meta=self.meta,
                         rng=self.rng, mano=mano)
        log.info("sala %s: %s contra %s", self.codigo, self.nombre("J"), self.nombre("C"))
        for q in ("J", "C"):
            self.enviar(q, {"t": "sala", "estado": "lista", "rival": self.nombre(OTRO[q]),
                            "meta": self.meta})
        self._repartir()

    def _repartir(self):
        self._pausa = self._fin_pausa = None
        for a in self.asientos.values():
            a.listo = False
        self.estado = "jugando"
        self.mesa.repartir()

    def _mandar_estado(self, q, tipo, eventos, vista, reiniciar=False):
        a = self.asientos[q]
        ev = [e.to_dict() for e in eventos]
        a.eventos = ev if reiniciar else a.eventos + ev
        msg = {"t": "estado", "tipo": tipo, "seq": vista["seq"], "vista": vista, "eventos": ev}
        if vista["terminada"] and not vista["partida_terminada"]:
            msg["pausa"] = self.servidor.pausa_mano
        self.enviar(q, msg)

    def reenviar(self, q):
        """Foto completa para `q`: la vista actual y los eventos de esta mano."""
        if self.mesa is None or self.mesa.m is None:
            return
        a = self.asientos[q]
        vista = self.mesa.vista_para(q)
        msg = {"t": "estado", "tipo": "completo", "seq": vista["seq"], "vista": vista,
               "eventos": list(a.eventos[-60:])}
        if self.estado == "entre_manos" and self._fin_pausa is not None:
            msg["pausa"] = round(max(0.0, self._fin_pausa - self._loop().time()), 1)
        self.enviar(q, msg)

    # --- jugadas ---
    def accion(self, q, seq, a):
        if self.estado != "jugando" or self.mesa is None or self.mesa.m.terminada:
            self.enviar(q, {"t": "error", "codigo": "fuera_de_tiempo"})
            return
        if seq != self.mesa.seq:
            self.enviar(q, {"t": "error", "codigo": "viejo"})
            self.reenviar(q)
            return
        if a not in self.mesa.m.acciones(q):
            self.enviar(q, {"t": "error", "codigo": "accion_invalida"})
            self.reenviar(q)
            return
        self.tocar()
        self.mesa.aplicar(q, a)
        if self.mesa.m.terminada:
            self._fin_mano()

    def _fin_mano(self):
        self.mesa.cerrar_mano()
        if self.mesa.partida.terminada():
            p = self.mesa.partida.puntos
            log.info("sala %s: terminó %d a %d", self.codigo, p["J"], p["C"])
            self._terminar(FIN_SALA)
            return
        self.estado = "entre_manos"
        espera = self.servidor.pausa_mano
        self._fin_pausa = self._loop().time() + espera
        self._pausa = self._loop().call_later(espera, self._siguiente_mano)

    def listo(self, q):
        if self.estado != "entre_manos":
            return
        self.tocar()
        self.asientos[q].listo = True
        if all(a.listo for a in self.asientos.values()):
            self._siguiente_mano()

    def _siguiente_mano(self):
        if self.estado != "entre_manos":
            return
        if self._pausa is not None:
            self._pausa.cancel()
        self._repartir()

    # --- cortes, vueltas y abandonos ---
    def desconectado(self, q, con):
        a = self.asientos.get(q)
        if a is None or a.con is not con:
            return                  # una conexión vieja (ya se reconectó por otra)
        a.con = None
        if self.estado == "esperando":
            log.info("sala %s: se cerró antes de empezar", self.codigo)
            self._terminar(0)
            return
        if self.estado == "terminada":
            return
        plazo = self.servidor.plazo_reconexion
        log.info("sala %s: %s se desconectó, se espera %.0f s", self.codigo, q, plazo)
        self.enviar(OTRO[q], {"t": "rival", "estado": "desconectado", "espera": plazo})
        a.plazo = self._loop().call_later(plazo, self.abandonar, q, "no volvió")

    def volver(self, q, con):
        a = self.asientos[q]
        if a.plazo is not None:
            a.plazo.cancel()
            a.plazo = None
        viejo, a.con = a.con, con
        con.sala, con.q = self, q
        if viejo is not None and viejo is not con:
            viejo.sala = None       # que su cierre no cuente como desconexión
            viejo.cerrar()
        log.info("sala %s: %s volvió", self.codigo, q)
        con.enviar({"t": "bienvenida", "v": red.VERSION, "sala": self.codigo,
                    "token": a.token, "nombre": a.nombre})
        if self.mesa is not None:
            con.enviar({"t": "sala", "estado": "lista", "rival": self.nombre(OTRO[q]),
                        "meta": self.meta})
            self.reenviar(q)
            if viejo is None:
                self.enviar(OTRO[q], {"t": "rival", "estado": "volvio"})
        else:
            con.enviar({"t": "sala", "estado": "esperando"})

    def abandonar(self, q, motivo):
        if self.estado == "terminada":
            return
        log.info("sala %s: %s abandonó (%s)", self.codigo, q, motivo)
        self.enviar(OTRO[q], {"t": "rival", "estado": "se_fue"})
        self._terminar(2.0)

    def _terminar(self, cierre):
        """La sala no acepta más jugadas; se borra (y se cortan sus conexiones) en `cierre` s."""
        self.estado = "terminada"
        for h in [self._pausa] + [a.plazo for a in self.asientos.values()]:
            if h is not None:
                h.cancel()
        self.servidor._actualizar_anuncio()
        if self._cierre is None:
            self._cierre = self._loop().call_later(cierre, self.cerrar)

    def cerrar(self):
        for a in self.asientos.values():
            if a.con is not None:
                a.con.sala = None
                a.con.cerrar()
        self.servidor._quitar_sala(self)


class Servidor:
    """Atiende conexiones y salas. Sin terminal: lo usan `truco_servidor.py` y el juego.

    sala_unica: modo autohost, una sola sala; quien se une sin código entra a esa.
    anunciar: contesta las búsquedas de la red local mientras la sala espera rival."""

    def __init__(self, host="0.0.0.0", puerto=red.PUERTO, sala_unica=False, meta=META,
                 rng=None, anunciar=False, puerto_anuncio=red.PUERTO_DESCUBRIR,
                 pausa_mano=PAUSA_MANO, plazo_reconexion=red.PLAZO_RECONEXION,
                 espera_hola=ESPERA_HOLA, silencio_max=SILENCIO_MAX,
                 max_conexiones=MAX_CONEXIONES, max_por_ip=MAX_POR_IP, max_salas=MAX_SALAS,
                 max_salas_ip=MAX_SALAS_IP, max_nuevas_ip=MAX_NUEVAS_IP,
                 espera_sala=_DEFECTO, inactividad_sala=INACTIVIDAD_SALA, vida_sala=VIDA_SALA,
                 lista_publica=False, barrido=BARRIDO, proxy_de=None,
                 espera_proxy=ESPERA_PROXY, cf_de=None, espera_ws=ESPERA_WS,
                 aceptar_ws=False, keepalive_ws=KEEPALIVE_WS):
        self.host = host
        self.puerto = puerto
        self.sala_unica = sala_unica
        self.meta = meta
        self.rng = rng
        self.pausa_mano = pausa_mano
        self.plazo_reconexion = plazo_reconexion
        self.espera_hola = espera_hola
        self.silencio_max = silencio_max
        self.max_conexiones = max_conexiones
        self.max_por_ip = max_por_ip
        self.max_salas = max_salas
        self.max_salas_ip = max_salas_ip
        self.max_nuevas_ip = max_nuevas_ip
        # en autohost el que hostea espera mirando su pantalla: la sala no vence sola
        self.espera_sala = (None if sala_unica else ESPERA_SALA) if espera_sala is _DEFECTO \
            else espera_sala
        self.inactividad_sala = inactividad_sala
        self.vida_sala = vida_sala
        self.lista_publica = lista_publica
        self.barrido = barrido
        # conexiones que llegan por un túnel (playit): de estas redes, el encabezado PROXY
        # es obligatorio y su IP de origen es la que cuenta para los límites
        self.proxy_de = redes_proxy(proxy_de) if isinstance(proxy_de, str) else list(proxy_de or [])
        self.espera_proxy = espera_proxy
        # conexiones que llegan por Cloudflare Tunnel (cloudflared): exigen WebSocket y
        # cabecera CF-Connecting-IP única y válida; esa IP cuenta para los límites
        self.cf_de = redes_proxy(cf_de) if isinstance(cf_de, str) else list(cf_de or [])
        self.espera_ws = espera_ws
        self.aceptar_ws = bool(aceptar_ws)
        self.keepalive_ws = keepalive_ws
        self._barrendero = None
        self._nuevas = collections.defaultdict(collections.deque)
        self.salas = {}
        self.conexiones = set()
        self._en_proxy = 0
        self._en_ws = 0
        self.por_ip = collections.Counter()
        self._fallos = collections.defaultdict(collections.deque)
        self.loop = None
        self._server = None
        self.anuncio = None          # lo que contesta el anunciador (o None: no contesta)
        self.anunciador = None
        self._anunciar = anunciar
        self._puerto_anuncio = puerto_anuncio
        self.conexiones_vistas = 0   # para la ayuda del firewall: ¿llegó alguien?
        self.ip_principal = ""       # va en el anuncio: el que busca prefiere esa IP

    # --- ciclo de vida ---
    async def iniciar(self):
        self.loop = asyncio.get_running_loop()
        self._server = await asyncio.start_server(self._atender, self.host, self.puerto,
                                                  limit=red.MAX_LINEA_CLIENTE)
        self.puerto = self._server.sockets[0].getsockname()[1]
        log.info("escuchando en %s:%d (%s)", self.host, self.puerto,
                 "sala única" if self.sala_unica else f"hasta {self.max_salas} salas")
        if self.barrido:
            self._barrendero = self.loop.create_task(self._barrer_siempre())
        if self._anunciar:
            ips = red.ips_locales()
            self.ip_principal = ips[0] if ips else ""
            self.anunciador = red.Anunciador(lambda: self.anuncio, self._puerto_anuncio)
            if not self.anunciador.iniciar():
                log.warning("no se pudo abrir el puerto UDP %d: sin búsqueda en la red",
                            self._puerto_anuncio)
                self.anunciador = None
        return self.puerto

    async def detener(self):
        if self._barrendero is not None:
            self._barrendero.cancel()
            self._barrendero = None
        if self.anunciador is not None:
            self.anunciador.detener()
            self.anunciador = None
        self.anuncio = None
        for sala in list(self.salas.values()):
            for h in [sala._pausa, sala._cierre] + [a.plazo for a in sala.asientos.values()]:
                if h is not None:
                    h.cancel()
        for con in list(self.conexiones):
            con.enviar({"t": "cerrando"})
            con.cerrar_ws(1001)
        self.salas.clear()
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2.0)
            except (asyncio.TimeoutError, OSError):
                pass
            self._server = None

    # --- vencimientos ---
    async def _barrer_siempre(self):
        while True:
            await asyncio.sleep(self.barrido)
            try:
                self.barrer()
            except Exception:       # noqa: BLE001 - el barrendero nunca tira el servidor
                log.exception("error revisando las salas")

    def barrer(self, ahora=None):
        """Cierra las salas vencidas o abandonadas y olvida contadores viejos por IP."""
        ahora = self.loop.time() if ahora is None else ahora
        for sala in list(self.salas.values()):
            if sala.estado == "terminada":
                continue
            if sala.estado == "esperando":
                if self.espera_sala is not None and ahora - sala.creada > self.espera_sala:
                    sala.vencer("sala_vencida")
            elif self.inactividad_sala is not None and ahora - sala.actividad > self.inactividad_sala:
                sala.vencer("sala_inactiva")
            elif self.vida_sala is not None and ahora - sala.creada > self.vida_sala:
                sala.vencer("sala_inactiva")
        mono = time.monotonic()
        for tabla in (self._fallos, self._nuevas):
            for ip in list(tabla):
                d = tabla[ip]
                while d and mono - d[0] > 60:
                    d.popleft()
                if not d:
                    del tabla[ip]

    # --- salas ---
    def info(self):
        """Lo que contesta a una consulta: qué servidor es y (si es pública) la lista."""
        r = {"t": "info", "v": red.VERSION, "dedicado": not self.sala_unica,
             "lleno": len(self.salas) >= self.max_salas}
        if self.lista_publica:
            r["lista"] = [{"sala": s.codigo, "nombre": s.nombre("J")}
                          for s in self.salas.values() if s.estado == "esperando"][:red.MAX_LISTA]
        return r

    def _codigo_nuevo(self):
        while True:
            c = "".join(secrets.choice(ALFABETO_SALA) for _ in range(LARGO_SALA))
            if c not in self.salas:
                return c

    def _quitar_sala(self, sala):
        if self.salas.get(sala.codigo) is sala:
            del self.salas[sala.codigo]
        self._actualizar_anuncio()

    def _actualizar_anuncio(self):
        esperando = [s for s in self.salas.values() if s.estado == "esperando"]
        if self.sala_unica and esperando:
            s = esperando[0]
            self.anuncio = {"nombre": s.nombre("J"), "puerto": self.puerto, "sala": s.codigo,
                            "ip": self.ip_principal, "meta": s.meta}
        else:
            self.anuncio = None

    def sala_esperando(self):
        """La sala del modo autohost que espera rival (o None)."""
        for s in self.salas.values():
            if s.estado == "esperando":
                return s
        return None

    # --- conexiones ---
    def _fallo(self, ip):
        """Anota un saludo fallido; True si esa IP ya probó demasiado en el último minuto."""
        ahora = time.monotonic()
        d = self._fallos[ip]
        while d and ahora - d[0] > 60:
            d.popleft()
        d.append(ahora)
        return len(d) > MAX_FALLOS_IP

    def _bloqueada(self, ip):
        d = self._fallos.get(ip)
        ahora = time.monotonic()
        return bool(d) and len([t for t in d if ahora - t <= 60]) > MAX_FALLOS_IP

    def _demasiadas_nuevas(self, ip):
        ahora = time.monotonic()
        d = self._nuevas[ip]
        while d and ahora - d[0] > 60:
            d.popleft()
        d.append(ahora)
        return len(d) > self.max_nuevas_ip

    def _ocupadas(self):
        return len(self.conexiones) + self._en_proxy + self._en_ws

    def requiere_proxy(self, ip):
        """True si la conexión viene del túnel y tiene que traer el encabezado PROXY.
        127.0.0.1 y ::1 nunca (el healthcheck se conecta desde adentro del contenedor)."""
        if not self.proxy_de:
            return False
        try:
            a = _ip_normal(ip)
        except ValueError:
            return False
        if str(a) in ("127.0.0.1", "::1"):
            return False
        return any(a.version == r.version and a in r for r in self.proxy_de)

    def requiere_cf(self, ip):
        """True si la conexión viene de cloudflared y tiene que hablar WebSocket con
        CF-Connecting-IP. 127.0.0.1 y ::1 quedan exentas (healthcheck TCP)."""
        if not self.cf_de:
            return False
        try:
            a = _ip_normal(ip)
        except ValueError:
            return False
        if str(a) in ("127.0.0.1", "::1"):
            return False
        return any(a.version == r.version and a in r for r in self.cf_de)

    def _programar_keepalive(self, con):
        if con.cerrada or con.ws is None or not self.keepalive_ws or self.loop is None:
            return

        def tick():
            con._keepalive = None
            if con.cerrada:
                return
            if time.monotonic() - con._ultimo_tx >= self.keepalive_ws * 0.9:
                con.enviar_ping_ws()
            self._programar_keepalive(con)

        con._keepalive = self.loop.call_later(self.keepalive_ws, tick)

    async def _atender(self, reader, writer):
        con = Conexion(reader, writer)
        self.conexiones_vistas += 1
        resp_ws = None
        try:
            if self.requiere_cf(con.ip):
                if self._ocupadas() >= self.max_conexiones:
                    con.cerrar()
                    return
                self._en_ws += 1
                try:
                    resp_ws, real, _ruta, resto = await ws.leer_handshake_servidor(
                        reader, exigir_cf_ip=True, espera=self.espera_ws)
                except asyncio.TimeoutError:
                    motivo, err_http = "tiempo", None
                except ws.ErrorHandshake as e:
                    motivo, err_http = e.codigo, (None if e.codigo == "eof" else e)
                except (ConnectionError, OSError):
                    motivo, err_http = "cortada", None
                else:
                    motivo, err_http = None, None
                finally:
                    self._en_ws -= 1
                if motivo is not None:
                    log.warning("%s: conexión de Cloudflare sin WebSocket/CF-Connecting-IP válido (%s): se corta",
                                con.ip, motivo)
                    if err_http is not None:
                        con._escribir_crudo(ws.respuesta_error_http(err_http))
                    con.cerrar()
                    return
                con.ip = real
                con.ws = ws.LectorWSAsync(reader, inicial=resto,
                                          max_payload=red.MAX_LINEA_CLIENTE,
                                          exigir_mascara=True)
            elif self.requiere_proxy(con.ip):
                if self._ocupadas() >= self.max_conexiones:
                    con.cerrar()
                    return
                self._en_proxy += 1
                try:
                    real = await asyncio.wait_for(leer_proxy(reader), self.espera_proxy)
                except asyncio.TimeoutError:
                    motivo = "tiempo"
                except ErrorProxy as e:
                    motivo = str(e)
                except (ConnectionError, OSError):
                    motivo = "cortada"
                else:
                    motivo = None
                finally:
                    self._en_proxy -= 1
                if motivo is not None:
                    log.warning("%s: conexión del túnel sin encabezado PROXY válido (%s): se corta",
                                con.ip, motivo)
                    con.cerrar()
                    return
                con.ip = real
            elif self.aceptar_ws:
                if self._ocupadas() >= self.max_conexiones:
                    con.cerrar()
                    return
                self._en_ws += 1
                try:
                    primero = await asyncio.wait_for(reader.read(1), self.espera_ws)
                    if not primero:
                        motivo, err_http = "eof", None
                    elif primero == b"{":
                        con._inicial = primero
                        motivo, err_http = None, None
                    else:
                        # --ws local: exige WebSocket válido e ignora CF-Connecting-IP / X-Forwarded-For
                        resp_ws, _cf, _ruta, resto = await ws.leer_handshake_servidor(
                            reader, exigir_cf_ip=False, espera=self.espera_ws, inicial=primero)
                        con.ws = ws.LectorWSAsync(reader, inicial=resto,
                                                  max_payload=red.MAX_LINEA_CLIENTE,
                                                  exigir_mascara=True)
                        motivo, err_http = None, None
                except asyncio.TimeoutError:
                    motivo, err_http = "tiempo", None
                except ws.ErrorHandshake as e:
                    motivo, err_http = e.codigo, (None if e.codigo == "eof" else e)
                except (ConnectionError, OSError):
                    motivo, err_http = "cortada", None
                finally:
                    self._en_ws -= 1
                if motivo is not None:
                    if err_http is not None:
                        log.warning("%s: handshake WebSocket inválido (%s): se corta", con.ip, motivo)
                        con._escribir_crudo(ws.respuesta_error_http(err_http))
                    con.cerrar()
                    return
            if self._demasiadas_nuevas(con.ip):
                con.cerrar()        # sin contestar: ni siquiera vale la pena
                return
            if resp_ws is not None:
                con._escribir_crudo(resp_ws)
            if self._ocupadas() >= self.max_conexiones \
                    or self.por_ip[con.ip] >= self.max_por_ip:
                con.error("lleno")
                con.cerrar_ws(1000)
                return
        except BaseException:
            con.cerrar()
            raise
        self.conexiones.add(con)
        self.por_ip[con.ip] += 1
        try:
            await self._sesion(con)
        except asyncio.CancelledError:
            raise
        except Exception:       # noqa: BLE001 - un error en una sala no tira el servidor
            log.exception("error atendiendo a %s", con.ip)
        finally:
            self.conexiones.discard(con)
            self.por_ip[con.ip] -= 1
            if self.por_ip[con.ip] <= 0:
                del self.por_ip[con.ip]
            sala, q = con.sala, con.q
            con.cerrar()
            if sala is not None:
                try:
                    sala.desconectado(q, con)
                except Exception:       # noqa: BLE001
                    log.exception("error al desconectar de la sala %s", sala.codigo)

    async def _leer_linea_tcp(self, con, espera):
        if con._inicial:
            prefijo = con._inicial
            con._inicial = b""
            resto = await asyncio.wait_for(con.reader.readuntil(b"\n"), espera)
            linea = prefijo + resto
            if len(linea) > red.MAX_LINEA_CLIENTE + 1:
                raise asyncio.LimitOverrunError("linea_larga", len(linea))
            return linea
        return await asyncio.wait_for(con.reader.readuntil(b"\n"), espera)

    async def _leer(self, con, espera, *, es_saludo=False):
        """El próximo mensaje válido del cliente, o None si hay que cortar."""
        fin_saludo = time.monotonic() + espera if es_saludo else None
        while not con.cerrada:
            plazo = max(0.0, fin_saludo - time.monotonic()) if es_saludo else espera
            if es_saludo and plazo <= 0:
                return None
            if con.ws is not None:
                try:
                    linea = await asyncio.wait_for(
                        con.ws.leer_mensaje(
                            on_ping=con.enviar_pong_ws,
                            on_close=con.cerrar_ws,
                            on_control=lambda _op, _p: con.permitir(),
                            devolver_control=True,
                        ),
                        plazo,
                    )
                except asyncio.TimeoutError:
                    return None
                except ws.ErrorWS as e:
                    if e.codigo_cierre == 1008:
                        log.warning("%s: demasiados frames de control WebSocket (%s): se corta",
                                    con.ip, e.motivo)
                    con.cerrar_ws(e.codigo_cierre)
                    return None
                except (ws.CierreWS, EOFError, ConnectionError, OSError):
                    return None
                if linea is None:
                    # frame de control Ping/Pong atendido: sigue esperando (renueva silencio_max)
                    continue
            else:
                try:
                    linea = await self._leer_linea_tcp(con, plazo)
                except asyncio.TimeoutError:
                    return None
                except asyncio.LimitOverrunError:
                    con.error("linea_larga")
                    return None
                except (asyncio.IncompleteReadError, ConnectionError, OSError):
                    return None
            if not con.permitir():
                con.error("muy_rapido")
                return None
            try:
                msg = red.validar_cliente(red.decodificar(linea, red.MAX_LINEA_CLIENTE))
            except red.ErrorProtocolo:
                con.errores += 1
                con.error("mensaje_invalido")
                if con.errores >= MAX_ERRORES:
                    return None
                continue
            if msg["t"] == "ping":
                con.enviar({"t": "pong"})
                continue
            if msg["t"] == "pong":
                continue
            return msg
        return None

    async def _sesion(self, con):
        msg = await self._leer(con, self.espera_hola, es_saludo=True)
        if msg is None:
            return
        if not self._saludo(con, msg):
            return
        self._programar_keepalive(con)
        while not con.cerrada:
            msg = await self._leer(con, self.silencio_max)
            if msg is None:
                return
            sala, q = con.sala, con.q
            if sala is None:
                return
            t = msg["t"]
            try:
                if t == "accion":
                    sala.accion(q, msg["seq"], msg["a"])
                elif t == "listo":
                    sala.listo(q)
                elif t == "chau":
                    sala.abandonar(q, "chau")
                    con.sala = None
                    return
                else:
                    con.error("ya_saludaste")
            except Exception:       # noqa: BLE001 - un error en una sala no tira el servidor
                log.exception("sala %s: error con %r", sala.codigo, msg)
                con.error("interno")

    def _saludo(self, con, msg):
        t = msg["t"]
        if t not in ("hola", "volver"):
            con.error("falta_hola")
            return False
        if msg["v"] != red.VERSION:
            log.info("%s: cliente de la versión %s (este servidor: %d)", con.ip, msg["v"],
                     red.VERSION)
            con.enviar({"t": "error", "codigo": "version", "esperada": red.VERSION})
            return False
        if self._bloqueada(con.ip):
            con.error("muchos_intentos")
            return False
        if t == "hola" and msg["consulta"]:
            con.enviar(self.info())
            return False
        if t == "volver":
            sala = self.salas.get(msg["sala"])
            q = None
            if sala is not None and sala.estado != "terminada":
                for asiento, a in sala.asientos.items():
                    if hmac.compare_digest(a.token, msg["token"]):
                        q = asiento
            if q is None:
                self._fallo(con.ip)
                con.error("token" if sala is not None else "sala_inexistente")
                return False
            sala.volver(q, con)
            return True
        nombre = red.limpiar_nombre(msg["nombre"]) or "Jugador"
        if msg["crear"]:
            if self.sala_unica and self.salas:
                con.error("sala_ocupada")
                return False
            if len(self.salas) >= self.max_salas:
                con.error("lleno")
                return False
            if not self.sala_unica and self.max_salas_ip is not None and sum(
                    1 for s in self.salas.values()
                    if s.ip == con.ip and s.estado != "terminada") >= self.max_salas_ip:
                con.error("muchas_salas")
                return False
            sala = Sala(self, self._codigo_nuevo(), self.meta, self.rng)
            sala.ip = con.ip
            self.salas[sala.codigo] = sala
            log.info("sala %s creada desde %s (%d abiertas)", sala.codigo, con.ip, len(self.salas))
            sala.sentar(nombre, con)
            return True
        if msg["sala"]:
            sala = self.salas.get(msg["sala"])
            if sala is None or (sala.estado == "terminada" and not self.sala_unica):
                self._fallo(con.ip)
                con.error("sala_inexistente" if self.sala_unica else "sala_codigo")
                return False
        elif self.sala_unica:
            sala = self.sala_esperando()
            if sala is None:
                con.error("sala_llena" if self.salas else "sala_inexistente")
                return False
        else:
            con.error("falta_sala")
            return False
        if sala.estado != "esperando":
            con.error("sala_llena")
            return False
        sala.sentar(nombre, con)
        return True


class ServidorEnHilo:
    """El Servidor en un hilo con su propio loop (para hostear desde el juego). La terminal
    y el teclado siguen en el hilo principal; acá no se toca nada de pantalla."""

    def __init__(self, **opciones):
        self.servidor = Servidor(**opciones)
        self.loop = None
        self._hilo = None
        self._listo = threading.Event()
        self._error = None

    @property
    def puerto(self):
        return self.servidor.puerto

    def iniciar(self, espera=5.0):
        """Abre el puerto. Lanza OSError si no se puede (por ejemplo, ocupado)."""
        self._hilo = threading.Thread(target=self._correr, name="truco-servidor", daemon=True)
        self._hilo.start()
        if not self._listo.wait(espera):
            raise OSError("el servidor no arrancó a tiempo")
        if self._error is not None:
            raise self._error
        return self.servidor.puerto

    def _correr(self):
        loop = asyncio.new_event_loop()
        self.loop = loop
        try:
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self.servidor.iniciar())
            except Exception as e:       # noqa: BLE001 - se informa en iniciar()
                self._error = e if isinstance(e, OSError) else OSError(str(e))
                return
            finally:
                self._listo.set()
            loop.run_forever()
        finally:
            try:
                pendientes = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pendientes:
                    t.cancel()
                if pendientes:
                    loop.run_until_complete(asyncio.gather(*pendientes, return_exceptions=True))
            except Exception:       # noqa: BLE001
                pass
            loop.close()

    def llamar(self, fn, espera=2.0):
        """Ejecuta `fn()` en el hilo del servidor y devuelve su resultado."""
        if self.loop is None or not self.loop.is_running():
            return None

        async def envoltura():
            return fn()
        return asyncio.run_coroutine_threadsafe(envoltura(), self.loop).result(espera)

    def detener(self, espera=3.0):
        loop = self.loop
        if loop is None or not loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.servidor.detener(), loop).result(espera)
        except Exception:       # noqa: BLE001 - al salir, lo que se pueda
            pass
        loop.call_soon_threadsafe(loop.stop)
        if self._hilo is not None:
            self._hilo.join(espera)


async def _servir(args):
    servidor = Servidor(host=args.host, puerto=args.puerto, meta=args.meta,
                        sala_unica=args.sala_unica, anunciar=args.anunciar,
                        max_salas=args.max_salas, max_conexiones=args.max_conexiones,
                        max_por_ip=args.max_por_ip, max_salas_ip=args.max_salas_ip,
                        espera_sala=None if args.sala_unica else args.espera_sala * 60,
                        lista_publica=args.lista, proxy_de=args.proxy_de,
                        cf_de=args.cf_de, aceptar_ws=args.ws)
    await servidor.iniciar()
    if servidor.proxy_de:
        log.info("encabezado PROXY obligatorio desde %s",
                 ", ".join(str(r) for r in servidor.proxy_de))
    if servidor.cf_de:
        log.info("WebSocket + CF-Connecting-IP obligatorio desde %s",
                 ", ".join(str(r) for r in servidor.cf_de))
    if servidor.aceptar_ws:
        log.info("WebSocket habilitado para conexiones directas (--ws)")
    try:
        await asyncio.Event().wait()
    finally:
        await servidor.detener()


def chequear(host, puerto, espera=3.0):
    """Para el healthcheck de Docker: 0 si el servidor contesta una consulta, 1 si no."""
    try:
        info = red.consultar_servidor(host, puerto, espera)
    except red.ErrorConexion as e:
        print(f"sin respuesta: {e.codigo}", file=sys.stderr)
        return 1
    print("ok" + (" (lleno)" if info["lleno"] else ""))
    return 0


def _positivo(texto):
    n = int(texto)
    if n < 1:
        raise argparse.ArgumentTypeError("tiene que ser 1 o más")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Servidor del truco en red (sin pantalla). Por defecto es un servidor "
                    "dedicado: cada sala tiene un código de 6 letras que el que la crea le "
                    "dicta al rival. Sin TLS: no lo expongas a internet sin protegerlo.")
    ap.add_argument("--host", default="0.0.0.0", help="dirección donde escuchar (por defecto todas)")
    ap.add_argument("--puerto", type=int, default=red.PUERTO, help=f"puerto TCP (por defecto {red.PUERTO})")
    ap.add_argument("--a", dest="meta", type=int, choices=[15, 18, 30], default=META,
                    help="a cuántos puntos son los partidos (15, 18 o 30; por defecto 30)")
    ap.add_argument("--max-salas", type=_positivo, default=MAX_SALAS,
                    help=f"salas abiertas a la vez (por defecto {MAX_SALAS})")
    ap.add_argument("--max-conexiones", type=_positivo,
                    help="conexiones a la vez (por defecto 2 por sala + 16)")
    ap.add_argument("--max-por-ip", type=_positivo, default=MAX_POR_IP,
                    help=f"conexiones a la vez desde una misma IP (por defecto {MAX_POR_IP})")
    ap.add_argument("--max-salas-ip", type=_positivo, default=MAX_SALAS_IP,
                    help=f"salas abiertas creadas desde una misma IP (por defecto {MAX_SALAS_IP})")
    ap.add_argument("--espera-sala", type=_positivo, default=int(ESPERA_SALA // 60), metavar="MIN",
                    help="minutos que una sala espera rival antes de vencer "
                         f"(por defecto {int(ESPERA_SALA // 60)})")
    ap.add_argument("--lista", action="store_true",
                    help="mostrar las salas que esperan rival a quien consulte (por defecto "
                         "no: solo se entra con el código)")
    ap.add_argument("--sala-unica", action="store_true",
                    help="una sola sala, sin código (como al hostear desde el juego)")
    ap.add_argument("--anunciar", action="store_true",
                    help="contestar las búsquedas de la red local (UDP %d)" % red.PUERTO_DESCUBRIR)
    ap.add_argument("--log", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"],
                    help="nivel del registro (va a la salida de errores)")
    ap.add_argument("--log-archivo", metavar="RUTA", help="escribir el registro en este archivo")
    ap.add_argument("--proxy-de", default=os.environ.get("TRUCO_PROXY_DE", ""), metavar="REDES",
                    help="IP o subred (separadas por coma) del túnel que manda el encabezado "
                         "PROXY v1/v2: de ahí es obligatorio y su IP de origen es la que cuenta "
                         "(por defecto TRUCO_PROXY_DE; vacío: ninguna)")
    ap.add_argument("--cf-de", default=os.environ.get("TRUCO_CF_DE", ""), metavar="REDES",
                    help="IP o subred (separadas por coma) de cloudflared: de ahí se exige "
                         "WebSocket y cabecera CF-Connecting-IP válida "
                         "(por defecto TRUCO_CF_DE; vacío: ninguna)")
    ap.add_argument("--ws", action="store_true",
                    help="aceptar WebSocket desde cualquier origen usando la IP TCP real "
                         "(para pruebas locales sin Cloudflare)")
    ap.add_argument("--chequear", action="store_true",
                    help="no servir: consultar al servidor de --host/--puerto y salir con 0 si "
                         "contesta (healthcheck)")
    args = ap.parse_args(argv)
    if not 1 <= args.puerto <= 65535:
        ap.error("--puerto va de 1 a 65535")
    if args.chequear:
        host = "127.0.0.1" if args.host in ("", "0.0.0.0", "::") else args.host
        return chequear(host, args.puerto)
    try:
        args.proxy_de = redes_proxy(args.proxy_de)
    except ValueError:
        ap.error("--proxy-de: IP o subred inválida")
    try:
        args.cf_de = redes_proxy(args.cf_de)
    except ValueError:
        ap.error("--cf-de: IP o subred inválida")
    if args.max_conexiones is None:
        args.max_conexiones = 2 * args.max_salas + 16
    if args.log_archivo:        # (basicConfig recién acepta encoding desde 3.9)
        manejador = logging.FileHandler(args.log_archivo, encoding="utf-8")
    else:
        manejador = logging.StreamHandler()
    logging.basicConfig(level=args.log, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[manejador])
    try:
        asyncio.run(_servir(args))
    except KeyboardInterrupt:
        pass
    except OSError as e:
        print(f"No se pudo abrir el puerto {args.puerto}: {e}", file=sys.stderr)
        return 1
    return 0


def _al_terminar(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    import signal
    try:
        signal.signal(signal.SIGTERM, _al_terminar)     # docker stop: cerrar prolijo
    except (AttributeError, ValueError, OSError):
        pass
    sys.exit(main())
