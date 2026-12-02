"""Genera assets/voces/ con Piper (se usa una sola vez; el juego solo reproduce archivos).

Requisitos (fuera del sistema, por ejemplo en un venv en /tmp):
    python3 -m venv /tmp/venv-piper
    /tmp/venv-piper/bin/pip install piper-tts
    mkdir -p /tmp/piper-voces && cd /tmp/piper-voces && \
        /tmp/venv-piper/bin/python -m piper.download_voices es_ES-sharvard-medium es_ES-davefx-medium

Uso:
    /tmp/venv-piper/bin/python tools/generar_voces.py --modelos /tmp/piper-voces

Con --verificar (además: pip install faster-whisper) se repiten las tomas que no se entienden.

Salida: WAV PCM 16 kHz mono, con el silencio de los bordes recortado (requiere ffmpeg;
sin ffmpeg se guardan tal como salen de Piper, a 22 kHz). El juego agrega al reproducir
el silencio inicial y la cola que necesitan las salidas con buffer grande.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import wave

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from truco import FRASES, NUMEROS_TEXTO  # noqa: E402

# carpeta -> (modelo de Piper, hablante, velocidad: length_scale > 1 habla más lento)
# Elegidas por licencia (permiten redistribuir el audio, ver assets/voces/LICENCIA.md) y por
# inteligibilidad, medida transcribiendo cada audio con Whisper.
VOCES = {
    "vos": ("es_ES-sharvard-medium", 1, 1.05),     # hablante "F": voz aguda (~210 Hz)
    "cpu": ("es_ES-davefx-medium", None, 1.0),     # voz grave (~140 Hz), distinta de la tuya
}

# Piper varía de una toma a otra y en algunas frases cortas se come el comienzo
# ("Quiero" suena "Tiero"). Con --verificar (requiere faster-whisper) cada audio se
# transcribe y, si no coincide con el texto, se prueban otras tomas y velocidades.
# Texto que se le da a Piper cuando la frase escrita no le sale clara (la voz de la CPU
# dice "de truco" en vez de "retruco"; con la erre doble la pronuncia bien).
PRONUNCIA = {("cpu", "retruco"): "¡Rretruco!"}

VELOCIDADES_EXTRA = (1.0, 1.15, 1.25, 1.35)
INTENTOS = 24


def _normalizar(texto):
    texto = re.sub(r"\d+", lambda m: NUMEROS_TEXTO.get(int(m.group()), m.group()), texto.lower())
    texto = "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", texto))


def _crear_oido():
    """Devuelve una función ruta -> texto transcrito (Whisper small, español)."""
    import numpy as np
    from faster_whisper import WhisperModel

    modelo = WhisperModel("small", device="cpu", compute_type="int8")

    def oir(ruta):
        with wave.open(ruta, "rb") as w:
            if w.getframerate() != 16000:
                raise SystemExit("--verificar necesita ffmpeg (audios a 16 kHz)")
            audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("float32") / 32768.0
        segmentos, _ = modelo.transcribe(audio, language="es", beam_size=5,
                                         condition_on_previous_text=False)
        return " ".join(s.text for s in segmentos).strip()

    return oir


def _sintetizar(voz, texto, conf, final, ffmpeg):
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        crudo = tmp.name
    with wave.open(crudo, "wb") as wf:
        voz.synthesize_wav(texto, wf, syn_config=conf)
    if ffmpeg:
        recorte = ("silenceremove=start_periods=1:start_threshold=-55dB:start_silence=0.03,areverse,"
                   "silenceremove=start_periods=1:start_threshold=-55dB:start_silence=0.03,areverse,"
                   "volume=-1.5dB")  # margen: Piper normaliza al pico
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", crudo, "-af", recorte,
                        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", final], check=True)
        os.unlink(crudo)
    else:
        shutil.move(crudo, final)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modelos", required=True, help="carpeta con los .onnx/.onnx.json de Piper")
    ap.add_argument("--salida", default=os.path.join(RAIZ, "assets", "voces"))
    ap.add_argument("--solo", nargs="*", help="generar solo estas claves")
    ap.add_argument("--carpetas", nargs="*", choices=sorted(VOCES), help="generar solo estas voces")
    ap.add_argument("--verificar", action="store_true",
                    help="transcribir con Whisper y repetir las tomas que no se entienden")
    args = ap.parse_args()

    from piper import PiperVoice, SynthesisConfig

    ffmpeg = shutil.which("ffmpeg")
    oir = _crear_oido() if args.verificar else None
    claves = args.solo or sorted(FRASES)
    for carpeta in args.carpetas or VOCES:
        modelo, hablante, velocidad = VOCES[carpeta]
        voz = PiperVoice.load(os.path.join(args.modelos, modelo + ".onnx"))
        destino = os.path.join(args.salida, carpeta)
        os.makedirs(destino, exist_ok=True)
        entendidas = 0
        for clave in claves:
            frase = FRASES[clave]
            texto = PRONUNCIA.get((carpeta, clave), frase)
            final = os.path.join(destino, clave + ".wav")
            conf = SynthesisConfig(length_scale=velocidad, speaker_id=hablante)
            _sintetizar(voz, texto, conf, final, ffmpeg)
            nota = ""
            if oir:
                bien = _normalizar(oir(final)) == _normalizar(frase)
                prueba = final + ".prueba"
                velocidades = (velocidad,) + VELOCIDADES_EXTRA
                for intento in range(0 if bien else INTENTOS):
                    conf = SynthesisConfig(length_scale=velocidades[intento % len(velocidades)],
                                           speaker_id=hablante)
                    _sintetizar(voz, texto, conf, prueba + ".wav", ffmpeg)
                    if _normalizar(oir(prueba + ".wav")) == _normalizar(frase):
                        os.replace(prueba + ".wav", final)
                        bien = True
                        break
                if os.path.exists(prueba + ".wav"):
                    os.unlink(prueba + ".wav")
                entendidas += bien
                nota = "  [ok]" if bien else "  [NO SE ENTIENDE]"
            print(f"{carpeta}/{clave}.wav  <- {frase}{nota}", flush=True)
        if oir:
            print(f"{carpeta}: {entendidas}/{len(claves)} frases entendidas", flush=True)


if __name__ == "__main__":
    main()
