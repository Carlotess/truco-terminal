"""stdin es la terminal pero stdout está capturado (hook del shell): se dibuja en /dev/tty."""
import os
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, RAIZ)

import truco  # noqa: E402

try:
    import fcntl
    import pty
    import termios
except ImportError:          # Windows
    pty = None


def _tomar_terminal():
    """En el hijo (ya en sesión nueva): stdin pasa a ser su terminal de control."""
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


@unittest.skipIf(pty is None, "necesita pty")
class TestSalidaCapturada(unittest.TestCase):
    def correr(self, args=(), env_extra=None, marca=b"\033[?1049h"):
        """Corre el juego con stdin = pty (terminal de control) y stdout = pipe; manda
        Ctrl-C cuando ve `marca`. Devuelve (lo escrito en el pty, lo escrito en stdout)."""
        amo, esclavo = pty.openpty()
        fcntl.ioctl(esclavo, termios.TIOCSWINSZ, struct.pack("HHHH", 48, 100, 800, 816))
        with tempfile.TemporaryDirectory() as cache:
            env = {k: v for k, v in os.environ.items()
                   if k not in ("COLUMNS", "LINES", "TMUX", "STY", "TRUCO_SALIDA_TTY")
                   and not k.startswith("SSH_")}
            env.update({"XDG_CACHE_HOME": cache, "TERM": "xterm-256color"}, **(env_extra or {}))
            p = subprocess.Popen(
                [sys.executable, os.path.join(RAIZ, "truco.py"), "--sin-voz", "--semilla", "4", *args],
                stdin=esclavo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                start_new_session=True, preexec_fn=_tomar_terminal)
            en_tty, en_pipe = b"", b""
            fds = [amo, p.stdout.fileno()]
            limite = time.monotonic() + 15
            cortado = False
            try:
                while time.monotonic() < limite:
                    listos, _, _ = select.select(fds, [], [], 0.05)
                    for fd in listos:
                        datos = os.read(fd, 65536)
                        if fd == amo:
                            en_tty += datos
                        elif datos:
                            en_pipe += datos
                        else:
                            fds.remove(fd)
                    if not cortado and marca in en_tty + en_pipe:
                        time.sleep(0.3)
                        os.killpg(p.pid, signal.SIGINT)
                        cortado = True
                    if p.poll() is not None and not listos:
                        break
                self.assertEqual(p.wait(5), 0, p.stderr.read())
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
                p.stdout.close()
                p.stderr.close()
                os.close(amo)
                os.close(esclavo)
        return en_tty, en_pipe

    def test_dibuja_en_la_terminal_e_interactivo(self):
        en_tty, en_pipe = self.correr(["--cartas", "kitty"], marca=b"\033_Ga=p")
        self.assertEqual(en_pipe, b"")
        self.assertIn(b"\033[?1049h", en_tty)       # modo interactivo
        self.assertIn(b"\033[?2026h", en_tty)
        self.assertIn(b"\033_Ga=t", en_tty)         # imágenes
        # al salir: borra las imágenes y restaura pantalla y cursor, por la misma salida
        cola = en_tty[en_tty.rindex(b"\033_Ga=d,d=A"):]
        self.assertIn(b"\033[?25h\033[?1049l", cola)
        self.assertIn("Gracias por jugar".encode(), cola)

    def test_la_deteccion_pregunta_por_la_terminal(self):
        en_tty, en_pipe = self.correr(marca=b"\033[?2026h")
        self.assertEqual(en_pipe, b"")
        self.assertIn(b"a=q,t=d,f=24;AAAA\033\\\033[c", en_tty)

    def test_se_puede_desactivar(self):
        en_tty, en_pipe = self.correr(env_extra={"TRUCO_SALIDA_TTY": "0"}, marca=b"TRUCO")
        self.assertNotIn(b"\033[?1049h", en_tty + en_pipe)
        self.assertTrue(en_pipe)

    def test_usa_el_tamano_de_la_salida(self):
        amo, esclavo = pty.openpty()
        try:
            fcntl.ioctl(esclavo, termios.TIOCSWINSZ, struct.pack("HHHH", 37, 111, 0, 0))
            with open(os.ttyname(esclavo), "w") as salida:
                t = truco.Terminal(salida=salida)
                t.interactiva = True
                previo = {k: os.environ.pop(k) for k in ("COLUMNS", "LINES") if k in os.environ}
                try:
                    self.assertEqual(t.tamano(), (111, 37))
                finally:
                    os.environ.update(previo)
        finally:
            os.close(amo)
            os.close(esclavo)


class Falso:
    def __init__(self, tty):
        self.tty = tty

    def isatty(self):
        return self.tty


@unittest.skipIf(os.name == "nt", "no aplica en Windows")
class TestElegirSalida(unittest.TestCase):
    def setUp(self):
        self.previo = os.environ.pop("TRUCO_SALIDA_TTY", None)

    def tearDown(self):
        os.environ.pop("TRUCO_SALIDA_TTY", None)
        if self.previo is not None:
            os.environ["TRUCO_SALIDA_TTY"] = self.previo

    def abre(self, entrada, salida, **kw):
        f = truco.abrir_salida_tty(Falso(entrada), Falso(salida), ruta=os.devnull, **kw)
        if f is not None:
            f.close()
        return f is not None

    def test_casos(self):
        self.assertTrue(self.abre(True, False))
        self.assertFalse(self.abre(True, True))
        self.assertFalse(self.abre(False, False))   # tests y pipes: como antes
        self.assertFalse(self.abre(False, True))
        self.assertTrue(self.abre(True, True, forzar=True))
        os.environ["TRUCO_SALIDA_TTY"] = "1"
        self.assertTrue(self.abre(True, True))
        os.environ["TRUCO_SALIDA_TTY"] = "0"
        self.assertFalse(self.abre(True, False))

    def test_sin_terminal_de_control(self):
        self.assertIsNone(truco.abrir_salida_tty(Falso(True), Falso(False), ruta="/no/existe/tty"))


if __name__ == "__main__":
    unittest.main()
