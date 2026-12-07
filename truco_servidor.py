"""Servidor del truco en red: salas de dos jugadores, autoritativo y sin pantalla.

Reparte, valida cada acción con el motor (`truco_motor`) y le manda a cada jugador solo su
vista: las cartas del rival y el mazo nunca salen de acá. Corre embebido en el juego del
que hostea (`ServidorEnHilo`, el que hostea es un cliente más) o solo:

    python3 truco_servidor.py --puerto 4747

Solo biblioteca estándar (asyncio). El protocolo está en `truco_red`.
"""
import argparse
import asyncio
import collections
import hmac
import logging
import random
import secrets
import sys
import threading
import time

import truco_red as red
from truco_motor import META, OTRO, Jugador, Mesa

log = logging.getLogger("truco.servidor")

ALFABETO_SALA = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"     # sin 0/O ni 1/I
LARGO_SALA = 6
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

    def enviar(self, msg):
        if self.cerrada:
            return
        try:
            self.writer.write(red.codificar(msg))
            if self.writer.transport.get_write_buffer_size() > MAX_SALIDA:
                log.warning("%s no lee lo que se le manda: se corta", self.ip)
                self.cerrar()
        except (OSError, RuntimeError, AttributeError):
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

    # --- entrar y empezar ---
    def sentar(self, nombre, con):
        q = "J" if "J" not in self.asientos else "C"
        a = self.asientos[q] = Asiento(nombre, con)
        con.sala, con.q = self, q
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
            self.enviar(q, {"t": "sala", "estado": "lista", "rival": self.nombre(OTRO[q])})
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
            con.enviar({"t": "sala", "estado": "lista", "rival": self.nombre(OTRO[q])})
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
                 max_conexiones=MAX_CONEXIONES, max_por_ip=MAX_POR_IP, max_salas=MAX_SALAS):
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
        self.salas = {}
        self.conexiones = set()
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
        log.info("escuchando en %s:%d", self.host, self.puerto)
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
            con.cerrar()
        self.salas.clear()
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2.0)
            except (asyncio.TimeoutError, OSError):
                pass
            self._server = None

    # --- salas ---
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

    async def _atender(self, reader, writer):
        con = Conexion(reader, writer)
        self.conexiones_vistas += 1
        if len(self.conexiones) >= self.max_conexiones or self.por_ip[con.ip] >= self.max_por_ip:
            con.error("lleno")
            con.cerrar()
            return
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

    async def _leer(self, con, espera):
        """El próximo mensaje válido del cliente, o None si hay que cortar."""
        while not con.cerrada:
            try:
                linea = await asyncio.wait_for(con.reader.readuntil(b"\n"), espera)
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
        msg = await self._leer(con, self.espera_hola)
        if msg is None:
            return
        if not self._saludo(con, msg):
            return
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
            con.enviar({"t": "error", "codigo": "version", "esperada": red.VERSION})
            return False
        if self._bloqueada(con.ip):
            con.error("muchos_intentos")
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
            sala = Sala(self, self._codigo_nuevo(), self.meta, self.rng)
            self.salas[sala.codigo] = sala
            sala.sentar(nombre, con)
            log.info("sala %s creada", sala.codigo)
            return True
        if msg["sala"]:
            sala = self.salas.get(msg["sala"])
            if sala is None:
                self._fallo(con.ip)
                con.error("sala_inexistente")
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
                        sala_unica=args.sala_unica, anunciar=args.anunciar)
    await servidor.iniciar()
    try:
        await asyncio.Event().wait()
    finally:
        await servidor.detener()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Servidor del truco en red (sin pantalla).")
    ap.add_argument("--host", default="0.0.0.0", help="dirección donde escuchar (por defecto todas)")
    ap.add_argument("--puerto", type=int, default=red.PUERTO, help=f"puerto TCP (por defecto {red.PUERTO})")
    ap.add_argument("--a", dest="meta", type=int, choices=[15, 18, 30], default=META,
                    help="a cuántos puntos son los partidos (15, 18 o 30; por defecto 30)")
    ap.add_argument("--sala-unica", action="store_true",
                    help="una sola sala, sin código (como al hostear desde el juego)")
    ap.add_argument("--anunciar", action="store_true",
                    help="contestar las búsquedas de la red local (UDP %d)" % red.PUERTO_DESCUBRIR)
    ap.add_argument("--log", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    args = ap.parse_args(argv)
    logging.basicConfig(level=args.log, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(_servir(args))
    except KeyboardInterrupt:
        pass
    except OSError as e:
        print(f"No se pudo abrir el puerto {args.puerto}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
