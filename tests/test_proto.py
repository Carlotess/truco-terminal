"""Tests del prototipo de cartas con imágenes (proto/cartas_imagen.py)."""
import os
import re
import sys
import time
import unittest

RAIZ = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "proto"))

import cartas_imagen as ci  # noqa: E402
import truco  # noqa: E402


def decodificar_sixel(s, w, h):
    """Decodificador mínimo (solo lo que genera a_sixel) para verificar el resultado."""
    cuerpo = s[s.index("q") + 1:s.rindex("\033\\")]
    cuerpo = re.sub(r'^"[\d;]*', "", cuerpo)
    pix = [[None] * w for _ in range(h)]
    banda = x = 0
    color = None
    i = 0
    while i < len(cuerpo):
        ch = cuerpo[i]
        if ch == "#":
            m = re.match(r"#(\d+)(;2;\d+;\d+;\d+)?", cuerpo[i:])
            if not m.group(2):
                color = int(m.group(1))
            i += m.end()
            continue
        if ch == "$":
            x = 0
        elif ch == "-":
            banda += 1
            x = 0
        else:
            rep = 1
            if ch == "!":
                m = re.match(r"!(\d+)(.)", cuerpo[i:])
                rep, ch = int(m.group(1)), m.group(2)
                i += m.end() - 1
            bits = ord(ch) - 63
            for _ in range(rep):
                for k in range(6):
                    y = banda * 6 + k
                    if bits & (1 << k) and y < h:
                        pix[y][x] = color
                x += 1
        i += 1
    return pix


class TestProto(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baraja = ci.Baraja()

    def test_baraja_completa(self):
        claves = set(self.baraja.info["cartas"])
        esperadas = {f"{n}{p[0]}" for n in truco.NUMEROS for p in truco.PALOS} | {"dorso"}
        self.assertEqual(claves, esperadas)
        self.assertLess(os.path.getsize(ci.DATOS), 3 * 1024 * 1024)

    def test_sixel_reproduce_los_pixeles(self):
        w, h, idx = self.baraja.indices("7O")
        pw, ph = 50, 79
        chico = ci.escalar(w, h, idx, pw, ph)
        s = ci.a_sixel(pw, ph, chico, self.baraja.paleta)
        pix = decodificar_sixel(s, pw, ph)
        for y in range(ph):
            for x in range(pw):
                self.assertEqual(pix[y][x], chico[y * pw + x], (x, y))

    def test_bloques_ocupan_la_caja(self):
        for clave in ("1E", "12C", None):
            carta = None if clave is None else truco.Carta(int(clave[:-1]), {"E": "Espadas", "C": "Copas"}[clave[-1]])
            lineas = ci.carta_bloques(self.baraja, carta)
            self.assertEqual(len(lineas), ci.CARTA_FILAS)
            for l in lineas:
                self.assertEqual(truco.ancho_visible(l), ci.CARTA_COLS, repr(l))

    def test_frames_rapidos_con_cache(self):
        mano = [truco.Carta(1, "Espadas"), truco.Carta(7, "Oros"), truco.Carta(12, "Copas")]
        mesa = [truco.Carta(3, "Bastos")]
        for modo in ci.MODOS:
            cache = {"disco": None}
            ci.armar_frame(self.baraja, modo, mano, mesa, (8, 16), cache)       # en frío
            t0 = time.perf_counter()
            for _ in range(10):
                ci.armar_frame(self.baraja, modo, mano, mesa, (8, 16), cache)
            ms = (time.perf_counter() - t0) * 100
            self.assertLess(ms, 50, modo)

    def test_kitty_borra_y_recoloca(self):
        mano = [truco.Carta(1, "Espadas")]
        cache = {}
        f1 = ci.armar_frame(self.baraja, "kitty", mano, [], (8, 16), cache)
        f2 = ci.armar_frame(self.baraja, "kitty", mano, [], (8, 16), cache)
        self.assertIn("a=t", f1)              # transmite la imagen una vez
        self.assertNotIn("a=t", f2)           # después solo la coloca
        self.assertTrue(f2.index(ci.KITTY_BORRAR_TODO) < f2.index("a=p"))


if __name__ == "__main__":
    unittest.main()
