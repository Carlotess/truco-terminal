import os
import random
import time

# ==========================================
# COLORES ANSI Y ESTILOS DE TERMINAL
# ==========================================
RESET = "\033[0m"
BOLD = "\033[1m"

# Fondos
BG_FELT = "\033[48;5;22m"       # Verde paño oscuro
BG_HEADER = "\033[48;5;234m"    # Gris carbón
BG_CARD = "\033[48;5;230m"      # Marfil / Crema naipe español
BG_BACK = "\033[48;5;25m"       # Azul dorso de carta
BG_SLOT = "\033[48;5;28m"       # Verde ranura de mesa

# Textos y palos
FG_WHITE = "\033[38;5;255m"
FG_GOLD = "\033[38;5;220m"
FG_RED = "\033[38;5;196m"
FG_GREEN = "\033[38;5;46m"
FG_CYAN = "\033[38;5;51m"
FG_GRAY = "\033[38;5;245m"

# Colores por palo español (alto contraste sobre fondo marfil)
COLOR_PALO = {
    "Espadas": "\033[38;5;19m",   # Azul cobalto intenso
    "Bastos":  "\033[38;5;28m",   # Verde bosque oscuro
    "Oros":    "\033[38;5;172m",  # Ámbar / Dorado oscuro
    "Copas":   "\033[38;5;160m",  # Rojo carmesí
}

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

# ==========================================
# RENDERIZADO DE CARTAS ESPAÑOLAS CLARAS (15x10)
# ==========================================
# Ancho interior exacto: 13 caracteres
def obtener_arte_palo(numero, palo):
    """Devuelve 6 líneas de exactamente 13 caracteres con dibujos nítidos."""
    if palo == "Espadas":
        if numero == 1:
            return [
                "      /\\     ",
                "     /||\\    ",
                "     ||||    ",
                "     ||||    ",
                "   =={++}==  ",
                "   ESPADAS   ",
            ]
        elif numero in (10, 11, 12):
            fig = "SOTA" if numero == 10 else ("CABALLO" if numero == 11 else "REY")
            return [
                f"{fig:^13}",
                "      /\\     ",
                "      ||     ",
                "    ==++==   ",
                "      ||     ",
                "   ESPADAS   ",
            ]
        else:
            return [
                "      /\\     ",
                "      ||     ",
                "      ||     ",
                "    ==++==   ",
                "      ||     ",
                "   ESPADAS   ",
            ]

    elif palo == "Bastos":
        if numero == 1:
            return [
                "     .==.    ",
                "    (####)   ",
                "     |##|    ",
                "     |##|    ",
                "    (####)   ",
                "    BASTOS   ",
            ]
        elif numero in (10, 11, 12):
            fig = "SOTA" if numero == 10 else ("CABALLO" if numero == 11 else "REY")
            return [
                f"{fig:^13}",
                "     .==.    ",
                "    (####)   ",
                "     |##|    ",
                "    (####)   ",
                "    BASTOS   ",
            ]
        else:
            return [
                "     .==.    ",
                "    (####)   ",
                "     |##|    ",
                "     |##|    ",
                "    (####)   ",
                "    BASTOS   ",
            ]

    elif palo == "Oros":
        if numero == 1:
            return [
                "    .----.   ",
                "   / *  * \\  ",
                "  |  ($$)  | ",
                "   \\ *  * /  ",
                "    '----'   ",
                "     OROS    ",
            ]
        elif numero in (10, 11, 12):
            fig = "SOTA" if numero == 10 else ("CABALLO" if numero == 11 else "REY")
            return [
                f"{fig:^13}",
                "    .----.   ",
                "   | ($$) |  ",
                "    '----'   ",
                "             ",
                "     OROS    ",
            ]
        else:
            return [
                "    .----.   ",
                "   /  **  \\  ",
                "  |  ($$)  | ",
                "   \\  **  /  ",
                "    '----'   ",
                "     OROS    ",
            ]

    elif palo == "Copas":
        if numero == 1:
            return [
                "   \\######/  ",
                "    \\####/   ",
                "     \\##/    ",
                "      ||     ",
                "    ==++==   ",
                "    COPAS    ",
            ]
        elif numero in (10, 11, 12):
            fig = "SOTA" if numero == 10 else ("CABALLO" if numero == 11 else "REY")
            return [
                f"{fig:^13}",
                "   \\######/  ",
                "    \\####/   ",
                "      ||     ",
                "    ==++==   ",
                "    COPAS    ",
            ]
        else:
            return [
                "   \\######/  ",
                "    \\####/   ",
                "     \\##/    ",
                "      ||     ",
                "    ==++==   ",
                "    COPAS    ",
            ]

def render_carta(carta, oculta=False, vacia=False):
    """Genera una carta de 10 líneas de alto x 15 caracteres de ancho."""
    if vacia:
        c = BG_SLOT + FG_GRAY
        return [
            f"{c}+-------------+ {RESET}".rstrip(),
            f"{c}|             |{RESET}",
            f"{c}|             |{RESET}",
            f"{c}|             |{RESET}",
            f"{c}|    MESA     |{RESET}",
            f"{c}|             |{RESET}",
            f"{c}|             |{RESET}",
            f"{c}|             |{RESET}",
            f"{c}|             |{RESET}",
            f"{c}+-------------+{RESET}",
        ]
    if oculta:
        c = BG_BACK + FG_CYAN
        return [
            f"{c}+-------------+{RESET}",
            f"{c}| ::::::::::: |{RESET}",
            f"{c}| :#########::|{RESET}",
            f"{c}| :#       #::|{RESET}",
            f"{c}| :# TRUCO #::|{RESET}",
            f"{c}| :#       #::|{RESET}",
            f"{c}| :#########::|{RESET}",
            f"{c}| ::::::::::: |{RESET}",
            f"{c}| ::::::::::: |{RESET}",
            f"{c}+-------------+{RESET}",
        ]

    fg = COLOR_PALO[carta.palo]
    c = BG_CARD + fg + BOLD
    num_str = str(carta.numero)
    letra_palo = carta.palo[0]
    top_label = f" {num_str:<2}        {letra_palo} "
    bot_label = f" {letra_palo}        {num_str:>2} "
    arte = obtener_arte_palo(carta.numero, carta.palo)

    return [
        f"{c}+-------------+{RESET}",
        f"{c}|{top_label}|{RESET}",
        f"{c}|{arte[0]}|{RESET}",
        f"{c}|{arte[1]}|{RESET}",
        f"{c}|{arte[2]}|{RESET}",
        f"{c}|{arte[3]}|{RESET}",
        f"{c}|{arte[4]}|{RESET}",
        f"{c}|{arte[5]}|{RESET}",
        f"{c}|{bot_label}|{RESET}",
        f"{c}+-------------+{RESET}",
    ]

def combinar_cartas_horizontal(lista_cartas_render, separacion="   "):
    if not lista_cartas_render:
        return []
    lineas = []
    for fila in range(10):
        lineas.append(separacion.join(carta[fila] for carta in lista_cartas_render))
    return lineas

# ==========================================
# LÓGICA DEL JUEGO
# ==========================================
def crear_mazo():
    mazo = [Carta(n, p) for p in PALOS for n in NUMEROS]
    random.shuffle(mazo)
    return mazo

def calcular_envido(mano):
    por_palo = {}
    for c in mano:
        por_palo.setdefault(c.palo, []).append(c.valor_envido)
    max_envido = 0
    for palo, valores in por_palo.items():
        if len(valores) >= 2:
            valores.sort(reverse=True)
            pts = 20 + valores[0] + valores[1]
            if pts > max_envido:
                max_envido = pts
        else:
            if valores[0] > max_envido:
                max_envido = valores[0]
    return max_envido

def limpiar_pantalla():
    os.system("cls" if os.name == "nt" else "clear")

def dibujar_tablero(
    pts_jug, pts_cpu, meta, es_mano, num_ronda, rondas_ganadas,
    nivel_truco, envido_jug, mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje_evento
):
    limpiar_pantalla()
    ANCHO = 82

    # Barra Superior
    nombres_apuesta = {1: "1 pt (Simple)", 2: "2 pts (TRUCO)", 3: "3 pts (RETRUCO)", 4: "4 pts (VALE 4)"}
    mano_txt = "VOS" if es_mano else "CPU"
    header = f" TRUCO ARGENTINO | VOS: {pts_jug}/{meta} | CPU: {pts_cpu}/{meta} | MANO: {mano_txt} | {nombres_apuesta[nivel_truco]} "
    print(f"{BG_HEADER}{FG_GOLD}{BOLD}{header.center(ANCHO)}{RESET}")

    # Indicador de rondas
    badges = []
    for i in range(3):
        if i < len(rondas_ganadas):
            r = rondas_ganadas[i]
            if r == "J":
                badges.append(f"{FG_GREEN}[R{i+1}: VOS]{RESET}{BG_FELT}")
            elif r == "C":
                badges.append(f"{FG_RED}[R{i+1}: CPU]{RESET}{BG_FELT}")
            else:
                badges.append(f"{FG_GOLD}[R{i+1}: PARDA]{RESET}{BG_FELT}")
        else:
            badges.append(f"{FG_GRAY}[R{i+1}: ---]{RESET}{BG_FELT}")

    estado_rondas = f"  Ronda actual: {num_ronda}/3   |   Historial: " + "  ".join(badges)
    print(f"{BG_FELT}{FG_WHITE}{estado_rondas}{' ' * 20}{RESET}")
    print(f"{BG_FELT}{' ' * ANCHO}{RESET}")

    # Mano CPU
    print(f"{BG_FELT}{FG_CYAN}{BOLD}{'MANO DE LA CPU'.center(ANCHO)}{RESET}")
    cartas_cpu_render = [render_carta(None, oculta=True) for _ in mano_cpu]
    if not cartas_cpu_render:
        cartas_cpu_render = [render_carta(None, vacia=True)]
    ancho_bloque_cpu = len(cartas_cpu_render) * 15 + (len(cartas_cpu_render) - 1) * 3
    for linea in combinar_cartas_horizontal(cartas_cpu_render):
        pad = (ANCHO - ancho_bloque_cpu) // 2
        print(f"{BG_FELT}{' ' * pad}{linea}{BG_FELT}{' ' * (ANCHO - pad - ancho_bloque_cpu)}{RESET}")

    print(f"{BG_FELT}{' ' * ANCHO}{RESET}")

    # Mesa Central
    etiqueta_mesa = "MESA (IZQUIERDA: CPU   |   DERECHA: VOS)"
    print(f"{BG_FELT}{FG_GOLD}{BOLD}{etiqueta_mesa.center(ANCHO)}{RESET}")
    c_mesa_cpu = render_carta(mesa_cpu) if mesa_cpu else render_carta(None, vacia=True)
    c_mesa_jug = render_carta(mesa_jug) if mesa_jug else render_carta(None, vacia=True)
    for linea in combinar_cartas_horizontal([c_mesa_cpu, c_mesa_jug], separacion="      "):
        pad = (ANCHO - 36) // 2
        print(f"{BG_FELT}{' ' * pad}{linea}{BG_FELT}{' ' * (ANCHO - pad - 36)}{RESET}")

    print(f"{BG_FELT}{' ' * ANCHO}{RESET}")

    # Mano Jugador
    titulo_jug = f"TUS CARTAS  (Envido: {envido_jug} pts)"
    print(f"{BG_FELT}{FG_WHITE}{BOLD}{titulo_jug.center(ANCHO)}{RESET}")
    if mano_jug:
        cartas_jug_render = [render_carta(c) for c in mano_jug]
        ancho_bloque_jug = len(cartas_jug_render) * 15 + (len(cartas_jug_render) - 1) * 3
        for linea in combinar_cartas_horizontal(cartas_jug_render):
            pad = (ANCHO - ancho_bloque_jug) // 2
            print(f"{BG_FELT}{' ' * pad}{linea}{BG_FELT}{' ' * (ANCHO - pad - ancho_bloque_jug)}{RESET}")

        etiquetas = [f"[{i}] {c.nombre_corto()}" for i, c in enumerate(mano_jug, 1)]
        linea_etiquetas = "   ".join(etiquetas)
        print(f"{BG_FELT}{FG_GOLD}{BOLD}{linea_etiquetas.center(ANCHO)}{RESET}")

    print(f"{BG_FELT}{' ' * ANCHO}{RESET}")

    # Barra de Eventos
    msg = f" {mensaje_evento} "
    print(f"{BG_HEADER}{FG_WHITE}{BOLD}{msg.ljust(ANCHO)}{RESET}")

def jugar_truco():
    puntos_jugador = 0
    puntos_cpu = 0
    meta = 15
    es_mano_jugador = True

    while puntos_jugador < meta and puntos_cpu < meta:
        mazo = crear_mazo()
        mano_jug = [mazo.pop() for _ in range(3)]
        mano_cpu = [mazo.pop() for _ in range(3)]

        envido_jug = calcular_envido(mano_jug)
        envido_cpu = calcular_envido(mano_cpu)

        envido_cantado = False
        nivel_truco = 1
        quien_canto_truco = None
        rondas_ganadas = []
        turno_jugador = es_mano_jugador
        al_mazo = False
        mensaje = "¡Nueva mano repartida! Preparate para jugar."

        for num_ronda in range(1, 4):
            if al_mazo:
                break
            mesa_jug = None
            mesa_cpu = None

            for _ in range(2):
                if al_mazo:
                    break

                if turno_jugador:
                    while True:
                        dibujar_tablero(
                            puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                            num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                            mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                        )

                        opciones = [f"[1-{len(mano_jug)}] Jugar carta", "[M] Irse al mazo"]
                        if num_ronda == 1 and not envido_cantado:
                            opciones.append("[E] Envido")
                        if nivel_truco < 4 and quien_canto_truco != "J":
                            nombres_truco = {1: "Truco", 2: "Retruco", 3: "Vale Cuatro"}
                            opciones.append(f"[T] {nombres_truco[nivel_truco]}")

                        print()
                        print(f"{FG_CYAN}{BOLD}Acciones:{RESET} " + "   ".join(opciones))
                        eleccion = input(f"{FG_GOLD}> {RESET}").strip().upper()

                        if eleccion == "M":
                            mensaje = f"Te fuiste al mazo. La CPU suma {nivel_truco} pt(s)."
                            puntos_cpu += nivel_truco
                            al_mazo = True
                            dibujar_tablero(
                                puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                                num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                                mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                            )
                            time.sleep(1.8)
                            break

                        elif eleccion == "E" and num_ronda == 1 and not envido_cantado:
                            envido_cantado = True
                            mensaje = "¡Cantaste ENVIDO! Esperando respuesta de la CPU..."
                            dibujar_tablero(
                                puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                                num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                                mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                            )
                            time.sleep(1.2)

                            if envido_cpu >= 25 or (envido_cpu >= 20 and random.random() > 0.4):
                                if envido_jug > envido_cpu or (envido_jug == envido_cpu and es_mano_jugador):
                                    puntos_jugador += 2
                                    mensaje = f"CPU: ¡Quiero! ({envido_cpu} pts) vs Vos ({envido_jug} pts) -> ¡GANASTE +2 PTS!"
                                else:
                                    puntos_cpu += 2
                                    mensaje = f"CPU: ¡Quiero! ({envido_cpu} pts) vs Vos ({envido_jug} pts) -> Ganó la CPU (+2 pts)."
                            else:
                                puntos_jugador += 1
                                mensaje = "CPU: No quiero. -> ¡Sumás +1 pt!"

                            if puntos_jugador >= meta or puntos_cpu >= meta:
                                al_mazo = True
                                dibujar_tablero(
                                    puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                                    num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                                    mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                                )
                                time.sleep(2)
                                break

                        elif eleccion == "T" and nivel_truco < 4 and quien_canto_truco != "J":
                            nombres_truco = {1: "TRUCO", 2: "RETRUCO", 3: "VALE CUATRO"}
                            canto = nombres_truco[nivel_truco]
                            mensaje = f"¡Cantaste {canto}! Esperando respuesta de la CPU..."
                            dibujar_tablero(
                                puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                                num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                                mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                            )
                            time.sleep(1.2)

                            fuerza_cpu = sum(c.poder for c in mano_cpu) / (len(mano_cpu) or 1)
                            if fuerza_cpu >= 7 or random.random() > 0.45:
                                nivel_truco += 1
                                quien_canto_truco = "J"
                                mensaje = f"CPU: ¡QUIERO! Ahora se juegan {nivel_truco} puntos."
                            else:
                                puntos_jugador += nivel_truco
                                mensaje = f"CPU: No quiero. -> ¡Ganaste +{nivel_truco} pt(s)!"
                                al_mazo = True
                                dibujar_tablero(
                                    puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                                    num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                                    mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                                )
                                time.sleep(2)
                                break

                        elif eleccion in ["1", "2", "3"] and int(eleccion) <= len(mano_jug):
                            mesa_jug = mano_jug.pop(int(eleccion) - 1)
                            mensaje = f"Jugaste: {mesa_jug.nombre_corto()}"
                            turno_jugador = False
                            break
                        else:
                            mensaje = "Tecla inválida. Elegí una opción disponible."

                else:
                    # Turno CPU
                    mensaje = "La CPU está pensando su jugada..."
                    dibujar_tablero(
                        puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                        num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                        mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                    )
                    time.sleep(1.1)

                    # CPU canta Envido
                    if num_ronda == 1 and not envido_cantado and envido_cpu >= 26:
                        envido_cantado = True
                        mensaje = "¡LA CPU CANTA ENVIDO! ¿Querés? (S/N)"
                        dibujar_tablero(
                            puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                            num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                            mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                        )
                        print()
                        resp = input(f"{FG_GOLD}¿Querés el Envido? (S/N) > {RESET}").strip().upper()
                        if resp == "S":
                            if envido_jug > envido_cpu or (envido_jug == envido_cpu and es_mano_jugador):
                                puntos_jugador += 2
                                mensaje = f"¡Querido! Vos ({envido_jug}) vs CPU ({envido_cpu}) -> ¡GANASTE +2 PTS!"
                            else:
                                puntos_cpu += 2
                                mensaje = f"¡Querido! Vos ({envido_jug}) vs CPU ({envido_cpu}) -> Ganó CPU (+2 pts)."
                        else:
                            puntos_cpu += 1
                            mensaje = "No quisiste el Envido. CPU suma +1 pt."

                        if puntos_jugador >= meta or puntos_cpu >= meta:
                            al_mazo = True
                            dibujar_tablero(
                                puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                                num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                                mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                            )
                            time.sleep(2)
                            break

                    # CPU canta Truco
                    fuerza_actual = sum(c.poder for c in mano_cpu) / len(mano_cpu)
                    if nivel_truco < 4 and quien_canto_truco != "C" and fuerza_actual >= 9.5 and random.random() > 0.5:
                        nombres_truco = {1: "TRUCO", 2: "RETRUCO", 3: "VALE CUATRO"}
                        canto = nombres_truco[nivel_truco]
                        mensaje = f"¡LA CPU CANTA {canto}! ¿Querés? (S/N)"
                        dibujar_tablero(
                            puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                            num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                            mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                        )
                        print()
                        resp = input(f"{FG_GOLD}¿Querés el {canto}? (S/N) > {RESET}").strip().upper()
                        if resp == "S":
                            nivel_truco += 1
                            quien_canto_truco = "C"
                            mensaje = f"¡Querido! Ahora se juegan {nivel_truco} puntos."
                        else:
                            puntos_cpu += nivel_truco
                            mensaje = f"No quisiste el {canto}. CPU suma +{nivel_truco} pt(s)."
                            al_mazo = True
                            dibujar_tablero(
                                puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                                num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                                mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                            )
                            time.sleep(2)
                            break

                    # CPU tira carta
                    mano_cpu.sort(key=lambda c: c.poder)
                    if mesa_jug is not None:
                        ganadoras = [c for c in mano_cpu if c.poder > mesa_jug.poder]
                        carta_cpu = ganadoras[0] if ganadoras else mano_cpu[0]
                    else:
                        carta_cpu = mano_cpu[-1] if num_ronda == 1 else mano_cpu[0]

                    mano_cpu.remove(carta_cpu)
                    mesa_cpu = carta_cpu
                    mensaje = f"La CPU jugó: {mesa_cpu.nombre_corto()}"
                    turno_jugador = True

            if al_mazo:
                break

            # Evaluar ronda
            if mesa_jug.poder > mesa_cpu.poder:
                rondas_ganadas.append("J")
                turno_jugador = True
                mensaje = f"¡Ganaste la ronda {num_ronda}! ({mesa_jug.nombre_corto()} > {mesa_cpu.nombre_corto()})"
            elif mesa_cpu.poder > mesa_jug.poder:
                rondas_ganadas.append("C")
                turno_jugador = False
                mensaje = f"La CPU ganó la ronda {num_ronda} ({mesa_cpu.nombre_corto()} > {mesa_jug.nombre_corto()})"
            else:
                rondas_ganadas.append("P")
                turno_jugador = es_mano_jugador
                mensaje = f"¡Parda en la ronda {num_ronda}!"

            dibujar_tablero(
                puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
            )
            time.sleep(1.8)

            # Verificar ganador de la mano
            ganador_mano = None
            if rondas_ganadas.count("J") == 2:
                ganador_mano = "J"
            elif rondas_ganadas.count("C") == 2:
                ganador_mano = "C"
            elif len(rondas_ganadas) >= 2 and "P" in rondas_ganadas:
                if rondas_ganadas[0] == "P" and rondas_ganadas[1] != "P":
                    ganador_mano = rondas_ganadas[1]
                elif rondas_ganadas[1] == "P" and rondas_ganadas[0] != "P":
                    ganador_mano = rondas_ganadas[0]
                elif len(rondas_ganadas) == 3:
                    ganador_mano = rondas_ganadas[2] if rondas_ganadas[2] != "P" else ("J" if es_mano_jugador else "C")

            if ganador_mano:
                if ganador_mano == "J":
                    puntos_jugador += nivel_truco
                    mensaje = f"¡GANASTE LA MANO! Sumás +{nivel_truco} punto(s)."
                else:
                    puntos_cpu += nivel_truco
                    mensaje = f"La CPU ganó la mano. Suma +{nivel_truco} punto(s)."

                dibujar_tablero(
                    puntos_jugador, puntos_cpu, meta, es_mano_jugador,
                    num_ronda, rondas_ganadas, nivel_truco, envido_jug,
                    mano_cpu, mano_jug, mesa_cpu, mesa_jug, mensaje
                )
                time.sleep(2.2)
                break

        es_mano_jugador = not es_mano_jugador

    limpiar_pantalla()
    print(f"{BG_HEADER}{FG_GOLD}{BOLD}{'=' * 60}{RESET}")
    if puntos_jugador >= meta:
        res_txt = f"¡FELICITACIONES! GANASTE EL PARTIDO {puntos_jugador} A {puntos_cpu}"
        print(f"{BG_FELT}{FG_GREEN}{BOLD}{res_txt.center(60)}{RESET}")
    else:
        res_txt = f"FIN DEL JUEGO. GANÓ LA CPU {puntos_cpu} A {puntos_jugador}"
        print(f"{BG_FELT}{FG_RED}{BOLD}{res_txt.center(60)}{RESET}")
    print(f"{BG_HEADER}{FG_GOLD}{BOLD}{'=' * 60}{RESET}")
    print()

if __name__ == "__main__":
    try:
        jugar_truco()
    except KeyboardInterrupt:
        print()
        print(f"{RESET}¡Gracias por jugar al Truco!")
