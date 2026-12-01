"""Genera por síntesis el desliz de respaldo "B" (`--desliz B`), solo biblioteca estándar.

Los sonidos por defecto del juego son grabaciones reales (tools/procesar_efectos.py); este
es ruido rosa filtrado con envolvente: un barrido de agudo a grave con un apoyo muy suave.

    python3 tools/generar_efectos.py [--salida assets/efectos]

La semilla es fija: regenerar da los mismos archivos.
"""
import argparse
import array
import math
import os
import random
import sys
import wave

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASA = 48000
RMS_DB = -23.0          # nivel de los efectos: las voces andan por -15 dBFS
PICO_DB = -6.0          # y ningún pico pasa de acá

# tres variantes: (semilla, duración en s, ataque en s, banda inicial Hz, banda final Hz)
VARIANTES = [(201, 0.50, 0.055, 3800, 1300), (202, 0.56, 0.065, 3300, 1100), (203, 0.45, 0.050, 4200, 1500)]


def biquad(x, tipo, frec, q=0.707):
    """Filtro de 2º orden (fórmulas RBJ). `frec` puede ser un número o una función de i."""
    x1 = x2 = y1 = y2 = 0.0
    salida = [0.0] * len(x)
    fija = not callable(frec)
    for i, v in enumerate(x):
        if i == 0 or (not fija and i % 32 == 0):
            w = 2 * math.pi * (frec if fija else frec(i)) / TASA
            c, alfa = math.cos(w), math.sin(w) / (2 * q)
            if tipo == "bajos":
                b0, b1, b2 = (1 - c) / 2, 1 - c, (1 - c) / 2
            elif tipo == "altos":
                b0, b1, b2 = (1 + c) / 2, -(1 + c), (1 + c) / 2
            else:                                   # banda, ganancia 1 en el centro
                b0, b1, b2 = alfa, 0.0, -alfa
            a0, a1, a2 = 1 + alfa, -2 * c, 1 - alfa
        y = (b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2) / a0
        x2, x1, y2, y1 = x1, v, y1, y
        salida[i] = y
    return salida


def ruido(n, rng):
    return [rng.uniform(-1.0, 1.0) for _ in range(n)]


def ruido_rosa(n, rng):
    """Ruido blanco pasado por el filtro de Paul Kellet: menos siseo, más cuerpo."""
    b0 = b1 = b2 = 0.0
    y = []
    for _ in range(n):
        w = rng.uniform(-1.0, 1.0)
        b0 = 0.99765 * b0 + 0.0990460 * w
        b1 = 0.96300 * b1 + 0.2965164 * w
        b2 = 0.57000 * b2 + 1.0526913 * w
        y.append((b0 + b1 + b2 + 0.1848 * w) * 0.2)
    return y


def normalizar(x, pico=1.0):
    m = max(abs(v) for v in x) or 1.0
    return [v * pico / m for v in x]


def nivelar(x):
    """Lleva la parte que suena a RMS_DB, sin pasar de PICO_DB: así los estilos se oyen
    igual de fuertes aunque tengan distinta forma."""
    pico = max(abs(v) for v in x)
    activo = [v for v in x if abs(v) > pico * 0.05]
    rms = math.sqrt(sum(v * v for v in activo) / len(activo))
    g = min(10 ** (RMS_DB / 20) / rms, 10 ** (PICO_DB / 20) / pico)
    return [v * g for v in x]


def envolvente(n, ataque, sosten=0.45, caida=0.72):
    """Entrada gradual, cuerpo que afloja de a poco y cola larga hasta cero (sin clics).

    `sosten`: fracción de la duración donde empieza la cola; `caida`: nivel en ese punto."""
    na, ns = int(TASA * ataque), int(n * sosten)
    env = []
    for i in range(n):
        if i < na:
            env.append(0.5 - 0.5 * math.cos(math.pi * i / na))
        elif i < ns:
            env.append(1.0 - (1.0 - caida) * (i - na) / (ns - na))
        else:
            r = (i - ns) / max(1, n - 1 - ns)
            env.append(caida * (0.5 + 0.5 * math.cos(math.pi * r)) ** 1.3)
    return env


def friccion(rng, dur, ataque, f0, f1, q=0.8, marron=0.1, grano=0.18):
    """El roce continuo: ruido rosa (con algo de marrón) en una banda ancha que va de f0 a
    f1, con una textura de paño suave (modulación lenta y poco profunda)."""
    n = int(TASA * dur)
    base = ruido_rosa(n, rng)
    grave = normalizar(biquad(ruido(n, rng), "bajos", 350), 0.6)
    base = [b + marron * m for b, m in zip(base, grave)]
    y = biquad(base, "banda", lambda i: f0 * (f1 / f0) ** (i / n), q=q)
    y = biquad(biquad(y, "altos", 350), "bajos", 5500)
    textura = normalizar(biquad(biquad(ruido(n, rng), "bajos", 45), "altos", 8))
    env = envolvente(n, ataque)
    return normalizar([v * e * (1.0 + grano * t) for v, e, t in zip(y, env, textura)])


def apoyo(rng):
    """La carta que se apoya en el paño: un bulto grave y blando, sin chasquido."""
    n = int(TASA * 0.09)
    y = normalizar(biquad(biquad(ruido(n, rng), "bajos", 420), "altos", 90))
    return [v * e for v, e in zip(y, envolvente(n, 0.018, sosten=0.3, caida=0.6))]


def sumar(destino, fuente, desde, ganancia):
    i0 = int(TASA * desde)
    falta = i0 + len(fuente) - len(destino)
    if falta > 0:
        destino.extend([0.0] * falta)
    for i, v in enumerate(fuente):
        destino[i0 + i] += v * ganancia


def desliz(semilla, dur, ataque, f0, f1):
    rng = random.Random(semilla)
    y = friccion(rng, dur, ataque, f0, f1)
    sumar(y, apoyo(rng), dur * 0.76, 0.22)
    return nivelar(y)


def reparto(semilla=5):
    """Seis cartas que salen del mazo: roces encadenados que se solapan, sin golpes."""
    rng = random.Random(semilla)
    y = []
    t = 0.0
    for _ in range(6):
        f0 = rng.uniform(3200, 4200)
        sumar(y, friccion(rng, rng.uniform(0.24, 0.28), 0.045, f0, f0 * 0.4),
              t, rng.uniform(0.75, 0.95))
        t += rng.uniform(0.14, 0.16)
    sumar(y, apoyo(rng), t + 0.08, 0.2)
    return nivelar(y)


def guardar(ruta, y):
    datos = array.array("h", (int(round(v * 32767)) for v in y))
    if sys.byteorder == "big":
        datos.byteswap()
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TASA)
        w.writeframes(datos.tobytes())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--salida", default=os.path.join(RAIZ, "assets", "efectos"))
    args = ap.parse_args()
    os.makedirs(args.salida, exist_ok=True)
    sonidos = {f"desliz_B_{i}": desliz(*p) for i, p in enumerate(VARIANTES, 1)}
    sonidos["reparto_B"] = reparto()
    for nombre, y in sonidos.items():
        guardar(os.path.join(args.salida, nombre + ".wav"), y)
        print(f"{nombre}.wav  {len(y) / TASA:.3f} s")


if __name__ == "__main__":
    main()
