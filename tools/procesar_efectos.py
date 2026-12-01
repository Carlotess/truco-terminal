"""Prepara los efectos de naipes a partir de las grabaciones de "Casino Audio" de Kenney (CC0).

Los originales no están en el repo: bajar el pack (ver assets/efectos/LICENCIA.md),
descomprimirlo y apuntar a su carpeta Audio/. Necesita ffmpeg.

    python3 tools/procesar_efectos.py --origen <pack>/Audio [--comparacion docs]

Cadena, pensada para que suene tranquilo y por debajo de las voces:
  1. mono, 48 kHz
  2. pasa-altos 90 Hz; recorte de FILTRO_EQ dB centrado en 3,5 kHz (la zona que silba);
     pasa-bajos suave (12 dB por octava)
  3. recorte del silencio, sin estirar nada, y fundidos de entrada y salida (coseno); en
     "real1" se empieza después del chasquido inicial, para quedarse con el arrastre
  4. ganancia fija para dejar el sonido DEBAJO_DE_VOCES dB bajo el nivel de las voces.
     No hay compresión ni limitador.

`--comparacion` arma los .mp3 de escucha: cada opción real, de referencia el sintético B, y
cuatro cartas en modo "combinado".
"""
import argparse
import array
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EFECTOS = os.path.join(RAIZ, "assets", "efectos")
VOCES = os.path.join(RAIZ, "assets", "voces")
TASA = 48000
FILTRO_EQ = -6          # dB en 3,5 kHz (2 octavas)
DEBAJO_DE_VOCES = 12    # dB

# opción: originales, pasa-bajos Hz, duración máxima s, fundido de entrada y de salida s,
# y si se salta el chasquido inicial (empezar después del pico, en el arrastre)
OPCIONES = {
    "real1": (["card-shove-1", "card-shove-2", "card-shove-3", "card-shove-4"], 3200, 0.40, 0.060, 0.200, True),
    "real2": (["card-place-1", "card-place-2", "card-place-3", "card-place-4"], 3500, 0.22, 0.012, 0.100, False),
    "real3": (["card-slide-1", "card-slide-2", "card-slide-3", "card-slide-8"], 5500, 0.28, 0.015, 0.120, False),
}
REPARTO = ("card-fan-1", 5000, 0.80, 0.040, 0.200, False)


def leer(ruta):
    with wave.open(ruta, "rb") as w:
        x = array.array("h", w.readframes(w.getnframes()))
    if sys.byteorder == "big":
        x.byteswap()
    return [v / 32768 for v in x]


def guardar(ruta, y):
    datos = array.array("h", (int(round(max(-1.0, min(1.0, v)) * 32767)) for v in y))
    if sys.byteorder == "big":
        datos.byteswap()
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TASA)
        w.writeframes(datos.tobytes())


def ventanas(x, tasa, seg=0.01):
    """RMS por ventanas de `seg`."""
    p = int(tasa * seg)
    return [math.sqrt(sum(v * v for v in x[i:i + p]) / p) for i in range(0, max(1, len(x) - p + 1), p)]


def nivel(x, tasa=TASA):
    """Nivel (dBFS) de la parte que suena: RMS de las ventanas a menos de 20 dB de la mayor."""
    v = ventanas(x, tasa)
    activas = [e for e in v if e > max(v) * 0.1]
    return 10 * math.log10(sum(e * e for e in activas) / len(activas))


def nivel_voces():
    niveles = []
    for carpeta, _, archivos in os.walk(VOCES):
        for a in archivos:
            if a.endswith(".wav"):
                with wave.open(os.path.join(carpeta, a), "rb") as w:
                    tasa = w.getframerate()
                niveles.append(nivel(leer(os.path.join(carpeta, a)), tasa))
    return sorted(niveles)[len(niveles) // 2]


def filtrar(ffmpeg, origen, bajos, tmp):
    final = os.path.join(tmp, "filtrado.wav")
    cadena = f"highpass=f=90,equalizer=f=3500:t=o:w=2:g={FILTRO_EQ},lowpass=f={bajos}"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", origen, "-ac", "1", "-ar", str(TASA),
                    "-af", cadena, "-c:a", "pcm_s16le", final], check=True)
    return leer(final)


def recortar(x, maximo, entrada, salida, sin_chasquido):
    """Desde que empieza a sonar (o después del chasquido) hasta que se apaga, con fundidos."""
    v = ventanas(x, TASA)
    p = int(TASA * 0.01)
    if sin_chasquido:
        i0 = (v.index(max(v)) + 3) * p
        v0 = ventanas(x[i0:], TASA)
        fin = [i for i, e in enumerate(v0) if e > max(v0) * 10 ** (-26 / 20)]
    else:
        i0 = max(0, next(i for i, e in enumerate(v) if e > max(v) * 10 ** (-18 / 20)) * p - 2 * p)
        v0 = ventanas(x[i0:], TASA)
        fin = [i for i, e in enumerate(v0) if e > max(v0) * 10 ** (-26 / 20)]
    y = x[i0:min(len(x), i0 + (fin[-1] + 1) * p + int(TASA * 0.08), i0 + int(TASA * maximo))]
    n = len(y)
    ne, ns = min(n // 3, int(TASA * entrada)), min(n // 2, int(TASA * salida))
    for i in range(ne):
        y[i] *= 0.5 - 0.5 * math.cos(math.pi * i / ne)
    for i in range(ns):
        y[n - 1 - i] *= 0.5 - 0.5 * math.cos(math.pi * i / ns)
    return y


def procesar(ffmpeg, carpeta, nombre, bajos, maximo, entrada, salida, sin_chasquido, objetivo, tmp):
    x = filtrar(ffmpeg, os.path.join(carpeta, nombre + ".ogg"), bajos, tmp)
    y = recortar(x, maximo, entrada, salida, sin_chasquido)
    g = 10 ** ((objetivo - nivel(y)) / 20)
    g = min(g, 10 ** (-5 / 20) / max(abs(v) for v in y))    # los golpes: pico de -5 dBFS como mucho
    return [v * g for v in y]


def comparar(ffmpeg, destino, tmp):
    silencio = lambda seg: [0.0] * int(TASA * seg)  # noqa: E731

    def bloque(estilo):
        y = []
        for i in (1, 2, 3):
            y += (silencio(0.7) if i > 1 else []) + leer(os.path.join(EFECTOS, f"desliz_{estilo}_{i}.wav"))
        return y

    def mp3(nombre, y):
        wav = os.path.join(tmp, nombre + ".wav")
        guardar(wav, silencio(0.3) + y + silencio(0.4))
        final = os.path.join(destino, nombre + ".mp3")
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", wav, "-c:a", "libmp3lame", "-b:a", "160k",
                        "-map_metadata", "-1", final], check=True)
        print(final)

    os.makedirs(destino, exist_ok=True)
    todo = bloque("B")
    for i, estilo in enumerate(OPCIONES, 1):
        mp3(f"desliz_real_{i}", bloque(estilo))
        todo += silencio(1.5) + bloque(estilo)
    mp3("comparacion_desliz_real", todo)

    # cuatro cartas seguidas como suenan en el juego (modo "combinado", al ritmo de la CPU)
    sys.path.insert(0, RAIZ)
    import truco
    y = []
    for i, (roce, apoyo) in enumerate(((1, 2), (3, 4), (2, 1), (4, 3))):
        gesto = os.path.join(tmp, "gesto.wav")
        truco.armar_gesto(os.path.join(EFECTOS, f"desliz_real3_{roce}.wav"),
                          os.path.join(EFECTOS, f"desliz_real2_{apoyo}.wav"), gesto)
        x = leer(gesto)
        inicio = int(TASA * truco.PAUSA_CARTA * i)
        y += [0.0] * (inicio - len(y)) + x
    mp3("desliz_combinado", y)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--origen", required=True, help="carpeta Audio/ del pack de Kenney")
    ap.add_argument("--salida", default=EFECTOS)
    ap.add_argument("--comparacion", help="carpeta donde dejar los .mp3 de escucha")
    args = ap.parse_args()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("hace falta ffmpeg")
    voces = nivel_voces()
    objetivo = voces - DEBAJO_DE_VOCES
    print(f"voces {voces:.1f} dBFS -> efectos {objetivo:.1f} dBFS")
    trabajos = [(f"desliz_{op}_{i}", o, *resto)
                for op, (originales, *resto) in OPCIONES.items()
                for i, o in enumerate(originales, 1)]
    trabajos.append(("reparto_real",) + REPARTO)
    with tempfile.TemporaryDirectory() as tmp:
        for destino, original, *resto in trabajos:
            y = procesar(ffmpeg, args.origen, original, *resto, objetivo, tmp)
            guardar(os.path.join(args.salida, destino + ".wav"), y)
            pico = 20 * math.log10(max(map(abs, y)))
            print(f"{destino:16} <- {original:13} {len(y) / TASA:.2f} s  nivel {nivel(y) - voces:+.1f} dB "
                  f"respecto de las voces, pico {pico:.1f} dBFS")
        if args.comparacion:
            comparar(ffmpeg, args.comparacion, tmp)


if __name__ == "__main__":
    main()
