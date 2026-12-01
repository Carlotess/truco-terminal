"""Juega una partida guionada dentro de una terminal real y saca capturas (para docs/).

Se corre DENTRO de la terminal a capturar (foot, ghostty...). Lanza el juego en un pty
propio, reenvía todo lo que la terminal responde (consultas de capacidades), copia el
tamaño de la ventana (incluidos los píxeles) y manda las teclas del guion. Las capturas
se hacen con `grim` sobre la ventana, ubicada por título con `hyprctl clients -j`
(Hyprland). Sin Hyprland o sin grim, solo juega.

Uso (ejemplo, desde una terminal ya abierta con título "truco-captura"):
    python3 tools/robot_partida.py --titulo truco-captura --salida docs --prefijo juego_foot \\
        --guion "w3 c:reparto k:1 w2 c:mesa k:enter w1 k:1 w1 k:enter w1 k:1 w2 c:fin w1 k:q" \\
        -- python3 truco.py --semilla 4 --sin-voz --sin-efectos

Guion: wN espera N segundos; k:X manda la tecla X (enter, q = Ctrl+C); c:NOMBRE captura.
"""
import argparse
import fcntl
import json
import os
import pty
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time
import tty

TECLAS = {"enter": b"\r", "q": b"\x03", "esc": b"\x1b"}


def geometria(titulo):
    try:
        datos = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True,
                                          text=True, timeout=3).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    for c in datos:
        if c.get("title") == titulo:
            (x, y), (w, h) = c["at"], c["size"]
            return f"{x},{y} {w}x{h}"
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--titulo", required=True)
    ap.add_argument("--guion", required=True)
    ap.add_argument("--salida", default="docs")
    ap.add_argument("--prefijo", default="juego")
    ap.add_argument("comando", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    comando = args.comando[1:] if args.comando[:1] == ["--"] else args.comando

    winsz = fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8)
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp(comando[0], comando)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsz)

    def al_redimensionar(*_):
        fcntl.ioctl(fd, termios.TIOCSWINSZ, fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8))
        os.kill(pid, signal.SIGWINCH)

    signal.signal(signal.SIGWINCH, al_redimensionar)
    previo = termios.tcgetattr(sys.stdin.fileno())
    tty.setraw(sys.stdin.fileno())

    pasos = args.guion.split()
    proximo = time.monotonic() + 0.5
    hay_grim = shutil.which("grim")
    capturas = []
    try:
        while True:
            espera = max(0.0, proximo - time.monotonic()) if pasos else 0.2
            r, _, _ = select.select([fd, sys.stdin.fileno()], [], [], espera)
            if fd in r:
                try:
                    datos = os.read(fd, 65536)
                except OSError:
                    break
                if not datos:
                    break
                os.write(sys.stdout.fileno(), datos)
            if sys.stdin.fileno() in r:
                os.write(fd, os.read(sys.stdin.fileno(), 4096))
            if pasos and time.monotonic() >= proximo:
                paso = pasos.pop(0)
                if paso.startswith("w"):
                    proximo = time.monotonic() + float(paso[1:])
                elif paso.startswith("k:"):
                    tecla = paso[2:]
                    os.write(fd, TECLAS.get(tecla, tecla.encode()))
                elif paso.startswith("c:") and hay_grim:
                    geo = geometria(args.titulo)
                    if geo:
                        destino = os.path.join(args.salida, f"{args.prefijo}_{paso[2:]}.png")
                        subprocess.run(["grim", "-g", geo, destino], timeout=10)
                        capturas.append(destino)
            if not pasos:
                pid_fin, _ = os.waitpid(pid, os.WNOHANG)
                if pid_fin:
                    break
    finally:
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, previo)
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    print("capturas:", *capturas)


if __name__ == "__main__":
    main()
