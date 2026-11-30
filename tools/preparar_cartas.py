"""Prepara assets/cartas/fournier.dat a partir de los escaneos de la baraja Fournier 1878.

Se corre una sola vez, con Pillow (en un venv aparte, nunca en el sistema):

    python3 -m venv /tmp/venv-cartas && /tmp/venv-cartas/bin/pip install pillow
    /tmp/venv-cartas/bin/python tools/preparar_cartas.py --origen /tmp/fournier_raw

`--origen` es una carpeta con las imágenes de Wikimedia Commons, categoría
"Heraclio Fournier's 1878 card deck", con el nombre en euskera tal como figura en
Commons sin el prefijo ni la referencia: "bateko ezpata.png", "txota kopa.png",
"Atzealdea.png" (dorso), etc. (ver assets/cartas/LICENCIA.md).

El juego (cartas_imagen.py) lee el .dat con Python estándar (zlib + json), sin Pillow:

    [4 bytes: largo del encabezado, big endian][encabezado JSON][bloques zlib]

Encabezado: {"paleta": [[r,g,b], ...],            # paleta común (modo imagen)
             "imagen": {"ancho": W, "alto": H},   # píxeles indexados por carta
             "base": {"ancho": w, "alto": h},     # RGB reducido (Lanczos) para el modo bloques
             "cartas": {"1E": {"imagen": [ofs, largo], "base": [ofs, largo]}, ...}}
Claves de carta: número + inicial del palo (E, B, O, C), y "dorso".
"""
import argparse
import json
import os
import struct
import zlib

from PIL import Image

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NUMEROS = {"bateko": 1, "biko": 2, "hiruko": 3, "lauko": 4, "bosteko": 5, "seiko": 6,
           "zazpiko": 7, "txota": 10, "zaldi": 11, "errege": 12}
PALOS = {"ezpata": "E", "bastoia": "B", "urrea": "O", "kopa": "C"}
IMAGEN = (200, 316)     # base para sixel / kitty (se escala en tiempo de ejecución)
BASE = (72, 114)        # RGB para el modo bloques: el juego lo reduce al tamaño de la carta
COLORES = 64


def cargar(origen):
    cartas = {}
    for archivo in sorted(os.listdir(origen)):
        base, _ = os.path.splitext(archivo)
        if base == "Atzealdea":
            clave = "dorso"
        else:
            partes = base.split()
            if len(partes) != 2 or partes[0] not in NUMEROS or partes[1] not in PALOS:
                continue
            clave = f"{NUMEROS[partes[0]]}{PALOS[partes[1]]}"
        img = Image.open(os.path.join(origen, archivo)).convert("RGB")
        # recorte mínimo del borde del escaneo
        dx, dy = round(img.width * 0.01), round(img.height * 0.008)
        cartas[clave] = img.crop((dx, dy, img.width - dx, img.height - dy))
    faltan = {f"{n}{p}" for n in NUMEROS.values() for p in PALOS.values()} | {"dorso"}
    faltan -= set(cartas)
    if faltan:
        raise SystemExit(f"Faltan cartas en {origen}: {sorted(faltan)}")
    return cartas


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--origen", required=True)
    ap.add_argument("--salida", default=os.path.join(RAIZ, "assets", "cartas", "fournier.dat"))
    args = ap.parse_args()

    cartas = cargar(args.origen)
    grandes = {k: v.resize(IMAGEN, Image.LANCZOS) for k, v in cartas.items()}

    # paleta común: se calcula sobre un mosaico de todas las cartas
    mosaico = Image.new("RGB", (IMAGEN[0] * 7, IMAGEN[1] * 6), "white")
    for i, img in enumerate(grandes.values()):
        mosaico.paste(img, ((i % 7) * IMAGEN[0], (i // 7) * IMAGEN[1]))
    pal_img = mosaico.quantize(COLORES, method=Image.MEDIANCUT)
    paleta_plana = pal_img.getpalette()[:COLORES * 3]
    paleta = [paleta_plana[i:i + 3] for i in range(0, len(paleta_plana), 3)]

    blobs = bytearray()
    indice = {}
    for clave, img in grandes.items():
        indexada = img.quantize(palette=pal_img, dither=Image.FLOYDSTEINBERG)
        datos = zlib.compress(indexada.tobytes(), 9)
        chica = cartas[clave].resize(BASE, Image.LANCZOS).convert("RGB")
        datos_b = zlib.compress(chica.tobytes(), 9)
        indice[clave] = {"imagen": [len(blobs), len(datos)],
                         "base": [len(blobs) + len(datos), len(datos_b)]}
        blobs += datos + datos_b

    encabezado = json.dumps({
        "fuente": "Heraclio Fournier, Vitoria, 1878 (Wikimedia Commons, dominio público)",
        "paleta": paleta,
        "imagen": {"ancho": IMAGEN[0], "alto": IMAGEN[1]},
        "base": {"ancho": BASE[0], "alto": BASE[1]},
        "cartas": indice,
    }, separators=(",", ":")).encode()
    os.makedirs(os.path.dirname(args.salida), exist_ok=True)
    with open(args.salida, "wb") as f:
        f.write(struct.pack(">I", len(encabezado)) + encabezado + blobs)
    print(f"{args.salida}: {len(indice)} cartas, {os.path.getsize(args.salida) / 1024:.0f} KiB")


if __name__ == "__main__":
    main()
