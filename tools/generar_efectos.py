"""Genera los efectos de naipes de assets/efectos/ por síntesis (solo biblioteca estándar).

No usa grabaciones: cada sonido es ruido filtrado con envolvente. Un desliz tiene un ataque
rápido, un cuerpo de fricción de papel (banda que baja de frecuencia a medida que la carta
frena, con grano irregular) y un golpecito al asentarse en el paño. El reparto es una
seguidilla de deslices cortos y dos golpes de mazo emparejado.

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

# nombre: (semilla, duración del desliz en s, banda inicial Hz, banda final Hz)
DESLICES = {
    "desliz_1": (11, 0.20, 4300, 2300),
    "desliz_2": (23, 0.24, 3700, 2000),
    "desliz_3": (37, 0.17, 5000, 2800),
    "desliz_4": (41, 0.27, 3400, 2200),
}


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


def normalizar(x, pico=1.0):
    m = max(abs(v) for v in x) or 1.0
    return [v * pico / m for v in x]


def friccion(rng, dur, f0, f1):
    """El roce de la carta: ruido en una banda que baja, con grano de papel."""
    n = int(TASA * dur)
    base = ruido(n, rng)
    cuerpo = biquad(base, "banda", lambda i: f0 + (f1 - f0) * i / n, q=0.8)
    aire = biquad(ruido(n, rng), "altos", 5500)
    grano = normalizar(biquad(ruido(n, rng), "bajos", 140))
    y = [(c + 0.16 * a) * max(0.15, 1.0 + 0.6 * g) for c, a, g in zip(cuerpo, aire, grano)]
    y = biquad(biquad(biquad(y, "altos", 600), "bajos", 8000), "bajos", 9000)
    ataque = int(TASA * 0.012)
    for i in range(n):
        t = i / n
        env = min(1.0, i / ataque) * (1.0 - 0.65 * t)      # rápido al empezar, va frenando
        if t > 0.7:
            env *= 0.5 * (1 + math.cos(math.pi * (t - 0.7) / 0.3))
        y[i] *= env
    return normalizar(y)


def golpe(rng, grave=190.0):
    """La carta (o el mazo) que se asienta: chasquido apagado y un cuerpo grave corto."""
    n = int(TASA * 0.05)
    chasquido = normalizar(biquad(biquad(ruido(n, rng), "bajos", 2600), "altos", 250))
    y = []
    for i in range(n):
        t = i / TASA
        subida = min(1.0, i / (TASA * 0.0015))
        v = (chasquido[i] * math.exp(-t / 0.006)
             + 0.45 * math.sin(2 * math.pi * grave * t) * math.exp(-t / 0.011))
        y.append(v * subida * min(1.0, (n - i) / (TASA * 0.005)))
    return normalizar(y)


def sumar(destino, fuente, desde, ganancia):
    i0 = int(TASA * desde)
    falta = i0 + len(fuente) - len(destino)
    if falta > 0:
        destino.extend([0.0] * falta)
    for i, v in enumerate(fuente):
        destino[i0 + i] += v * ganancia


def desliz(semilla, dur, f0, f1):
    rng = random.Random(semilla)
    y = friccion(rng, dur, f0, f1)
    sumar(y, golpe(rng, rng.uniform(165, 230)), dur * 0.80, 0.65)
    return normalizar(y, 10 ** (-8 / 20))          # pico a -8 dBFS: por debajo de las voces


def reparto(semilla=5):
    """Seis cartas que salen del mazo y el mazo que se empareja."""
    rng = random.Random(semilla)
    y = []
    t = 0.0
    for _ in range(6):
        f0 = rng.uniform(3600, 5200)
        sumar(y, friccion(rng, rng.uniform(0.075, 0.10), f0, f0 * 0.6), t, rng.uniform(0.65, 0.9))
        sumar(y, golpe(rng, rng.uniform(200, 260)), t + 0.07, 0.25)
        t += rng.uniform(0.095, 0.115)
    sumar(y, golpe(rng, 150), t + 0.06, 0.8)
    sumar(y, golpe(rng, 170), t + 0.15, 0.55)
    return normalizar(y, 10 ** (-8 / 20))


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
    sonidos = {n: desliz(*p) for n, p in DESLICES.items()}
    sonidos["reparto"] = reparto()
    for nombre, y in sonidos.items():
        guardar(os.path.join(args.salida, nombre + ".wav"), y)
        print(f"{nombre}.wav  {len(y) / TASA:.3f} s")


if __name__ == "__main__":
    main()
