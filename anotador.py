"""Anotador de truco con fósforos: cada punto es un palito y 5 palitos arman un cuadrado.

Orden de los palitos: izquierdo, arriba, derecho, abajo y la diagonal que cierra el
cuadrado. A 30 se anotan 15 "malas" y 15 "buenas" por jugador (3+3 cuadrados); a 18 se
anotan 9 "malas" y 9 "buenas" (2+2 cuadrados: 5+4 y 5+4); a 15, 3 cuadrados sin corte.

Hay dos formas: un panel vertical (al costado del paño) y una tira horizontal compacta
(bajo la barra de título). Todo es texto de ancho fijo; en el panel, además, cada
cuadrado se puede reemplazar por una imagen (ver `panel`). Solo se usan colores de texto
y de fondo, sin RESET en el medio de las líneas.
"""

RESET = "\033[0m"
FONDO = "\033[48;5;234m"
TEXTO = "\033[22m\033[38;5;255m"
TITULO = "\033[1m\033[38;5;220m"
RAYA = "\033[22m\033[38;5;245m"
PALITO = "\033[1m\033[38;5;222m"      # madera
NUEVO = "\033[1m\033[38;5;51m"        # sumado recién
VACIO = "\033[22m\033[38;5;240m"

ANCHO = 17           # columnas del panel
SLOT = 7             # columnas de cada cuadrado dentro del panel (también la imagen)
ALTO_CUADRADO = 3
NOMBRES = ("VOS", "CPU")


def _titulo(nombre, puntos, ancho):
    """ "VOS 7" en `ancho` columnas: si el nombre no entra, se acorta (el número nunca)."""
    numero = str(puntos)
    return f"{nombre[:max(1, ancho - len(numero) - 1)]} {numero}"


def _bloques_de(cantidad, offset=0):
    """Divide `cantidad` puntos en cuadrados de hasta 5 palitos: [(inicio, capacidad), ...]."""
    bloques = []
    pos = offset
    fin = offset + cantidad
    while pos < fin:
        cap = min(5, fin - pos)
        bloques.append((pos, cap))
        pos += cap
    return bloques


def _grupos(meta):
    """Grupos de cuadrados por jugador: [malas, buenas] si meta > 15, o un solo grupo."""
    if meta > 15:
        malas = meta // 2
        buenas = meta - malas
        return [_bloques_de(malas, 0), _bloques_de(buenas, malas)]
    return [_bloques_de(meta, 0)]


def cuadrados_por_jugador(meta):
    return sum(len(g) for g in _grupos(meta))


def _estados_bloque(puntos, inicio, cap=5, previo=None):
    """Los 5 palitos de un cuadrado que arranca en `inicio` y admite hasta `cap` puntos."""
    previo = puntos if previo is None else previo
    return tuple(
        0 if (k >= cap or inicio + k + 1 > puntos)
        else 2 if inicio + k + 1 > previo
        else 1
        for k in range(5)
    )


def estados(puntos, i, previo=None):
    """Los 5 palitos del cuadrado `i`: 0 no está, 1 anotado, 2 recién sumado."""
    return _estados_bloque(puntos, 5 * i, 5, previo)


def cuadrado(est, ancho=5):
    """3 líneas de `ancho` columnas (5 o 3) con los palitos de un cuadrado."""
    izq, arriba, der, abajo, diag = est
    medio = ancho - 2

    def palo(estado, ch):
        if not estado:
            return " " * len(ch)
        return (NUEVO if estado == 2 else PALITO) + ch

    centro = palo(diag, "╱") if diag else (VACIO + "·" if not any(est) else " ")
    lado = " " * ((medio - 1) // 2)
    return [" " + palo(arriba, "─" * medio) + " ",
            palo(izq, "│") + lado + centro + lado + palo(der, "│"),
            " " + palo(abajo, "─" * medio) + " "]


def _linea(contenido):
    return FONDO + contenido + RESET


def _raya(etiqueta="", trazo="─"):
    """Línea horizontal de ANCHO columnas, con etiqueta centrada."""
    if not etiqueta:
        mitad = ANCHO // 2
        return _linea(RAYA + trazo * mitad + "┼" + trazo * (ANCHO - mitad - 1))
    texto = f" {etiqueta} "
    izq = (ANCHO - len(texto)) // 2
    return _linea(RAYA + trazo * izq + TITULO + texto + RAYA + trazo * (ANCHO - len(texto) - izq))


def alto_minimo(meta):
    grupos = _grupos(meta)
    n = sum(len(g) for g in grupos)
    # título + (con malas y buenas: dos rótulos; si no: una raya) + cuadrados
    return 1 + (2 if len(grupos) > 1 else 1) + n * ALTO_CUADRADO


def panel(puntos, previos, meta, filas_max, imagen=None, nombres=NOMBRES):
    """Panel vertical de ANCHO columnas: VOS a la izquierda, el rival (CPU) a la derecha.

    puntos/previos: (vos, cpu). Los palitos por encima de `previos` salen resaltados.
    imagen: función opcional estados -> secuencia de imagen de SLOT x ALTO_CUADRADO celdas
    (o None); donde devuelve algo, el texto queda en blanco.
    Devuelve (líneas, [(fila, columna, secuencia)]) o None si no entra en `filas_max`.
    """
    if filas_max < alto_minimo(meta):
        return None
    grupos = _grupos(meta)
    con_mitades = len(grupos) > 1
    # una línea en blanco entre cuadrados si hay lugar
    hueco = 1 if filas_max >= alto_minimo(meta) + sum(len(g) - 1 for g in grupos) else 0
    mitad = ANCHO // 2
    titulos = [_titulo(nombre, p, mitad).center(mitad) for nombre, p in zip(nombres, puntos)]
    lineas = [_linea(TITULO + titulos[0] + RAYA + "│" + TITULO + titulos[1])]
    imagenes = []
    separador = RAYA + "│"
    for g, bloques in enumerate(grupos):
        if con_mitades:
            lineas.append(_raya("MALAS") if g == 0 else _raya("BUENAS", "━"))
        else:
            lineas.append(_raya())
        for k, (inicio, cap) in enumerate(bloques):
            if k and hueco:
                lineas.append(_linea(" " * mitad + separador + " " * mitad))
            columnas = []
            for jugador in (0, 1):
                est = _estados_bloque(puntos[jugador], inicio, cap, previos[jugador])
                seq = imagen(est) if imagen and any(est) else None
                if seq:
                    # slots en las columnas 1..7 y 9..15
                    imagenes.append((len(lineas), 1 + jugador * (SLOT + 1), seq))
                    columnas.append([" " * SLOT] * ALTO_CUADRADO)
                else:
                    columnas.append([" " + l + " " for l in cuadrado(est)])
            for vos, cpu in zip(*columnas):
                lineas.append(_linea(" " + vos + separador + cpu + " "))
    return lineas, imagenes


def tira(puntos, previos, meta, ancho, nombres=NOMBRES):
    """Versión compacta: 4 líneas de `ancho` columnas con los dos anotadores en fila."""
    grupos = _grupos(meta)
    con_mitades = len(grupos) > 1
    nombre_ancho = 7
    bloques_jug = []             # por jugador: 4 líneas y su ancho
    for jugador in (0, 1):
        filas = ["", "", "", ""]
        titulo = _titulo(nombres[jugador], puntos[jugador], nombre_ancho).ljust(nombre_ancho)
        for f in range(4):
            filas[f] = TITULO + titulo if f == 2 else " " * nombre_ancho
        largo = nombre_ancho
        for g, bloques in enumerate(grupos):
            if g:
                for f in range(4):
                    filas[f] += RAYA + (" ┃ " if f else "   ")
                largo += 3
            ancho_g = 4 * len(bloques) - 1
            rotulo = ("MALAS" if g == 0 else "BUENAS") if con_mitades else ""
            filas[0] += RAYA + rotulo.center(ancho_g)
            columnas = [cuadrado(_estados_bloque(puntos[jugador], inicio, cap, previos[jugador]), 3)
                        for inicio, cap in bloques]
            for f in range(3):
                filas[f + 1] += " ".join(c[f] for c in columnas)
            largo += ancho_g
        bloques_jug.append((filas, largo))
    total = sum(largo for _, largo in bloques_jug)
    entre = max(0, min(6, ancho - total))
    izq = max(0, (ancho - total - entre) // 2)
    der = max(0, ancho - total - entre - izq)
    return [_linea(" " * izq + bloques_jug[0][0][f] + " " * entre + bloques_jug[1][0][f] + " " * der)
            for f in range(4)]
