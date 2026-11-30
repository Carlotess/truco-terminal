"""Genera assets/voces/ con Piper (se usa una sola vez; el juego solo reproduce archivos).

Requisitos (fuera del sistema, por ejemplo en un venv en /tmp):
    python3 -m venv /tmp/venv-piper
    /tmp/venv-piper/bin/pip install piper-tts
    mkdir -p /tmp/piper-voces && cd /tmp/piper-voces && \
        /tmp/venv-piper/bin/python -m piper.download_voices es_AR-daniela-high es_MX-ald-medium

Uso:
    /tmp/venv-piper/bin/python tools/generar_voces.py --modelos /tmp/piper-voces

Salida: WAV PCM 16 kHz mono, con el silencio de los bordes recortado (requiere ffmpeg;
sin ffmpeg se guardan tal como salen de Piper, a 22 kHz).
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import wave

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from truco import FRASES  # noqa: E402

# carpeta -> (modelo de Piper, velocidad: length_scale < 1 habla más rápido)
VOCES = {
    "vos": ("es_AR-daniela-high", 1.0),    # vos: voz femenina rioplatense (es_AR)
    "cpu": ("es_MX-ald-medium", 0.95),     # CPU: voz masculina (es_MX)
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modelos", required=True, help="carpeta con los .onnx/.onnx.json de Piper")
    ap.add_argument("--salida", default=os.path.join(RAIZ, "assets", "voces"))
    ap.add_argument("--solo", nargs="*", help="generar solo estas claves")
    args = ap.parse_args()

    from piper import PiperVoice, SynthesisConfig

    ffmpeg = shutil.which("ffmpeg")
    claves = args.solo or sorted(FRASES)
    for carpeta, (modelo, velocidad) in VOCES.items():
        voz = PiperVoice.load(os.path.join(args.modelos, modelo + ".onnx"))
        conf = SynthesisConfig(length_scale=velocidad)
        destino = os.path.join(args.salida, carpeta)
        os.makedirs(destino, exist_ok=True)
        for clave in claves:
            final = os.path.join(destino, clave + ".wav")
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                crudo = tmp.name
            with wave.open(crudo, "wb") as wf:
                voz.synthesize_wav(FRASES[clave], wf, syn_config=conf)
            if ffmpeg:
                recorte = ("silenceremove=start_periods=1:start_threshold=-55dB:start_silence=0.03,areverse,"
                           "silenceremove=start_periods=1:start_threshold=-55dB:start_silence=0.03,areverse")
                subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", crudo, "-af", recorte,
                                "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", final], check=True)
                os.unlink(crudo)
            else:
                shutil.move(crudo, final)
            print(f"{carpeta}/{clave}.wav  <- {FRASES[clave]}")


if __name__ == "__main__":
    main()
