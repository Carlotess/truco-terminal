"""Genera docs/preview.ansi, docs/preview.txt y (si hay PIL) docs/preview.png.

Uso:  python3 docs/generar_preview.py
"""
import os
import re
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, ".."))

import truco as t  # noqa: E402


def frame_ejemplo():
    """Un momento real del motor: la CPU contestó 'quiero retruco' y te toca responder."""
    p = t.Partida()
    p.puntos = {"J": 7, "C": 18}
    C = t.Carta
    m = t.ManoTruco(p, "C", [C(1, "Espadas"), C(7, "Oros"), C(11, "Copas")],
                    [C(3, "Bastos"), C(12, "Espadas"), C(4, "Oros")])
    m.accion("C", "jugar:0")      # CPU: 3 de Bastos
    m.accion("J", "jugar:2")      # vos: Caballo de Copas -> gana la CPU
    m.accion("C", "jugar:0")      # CPU: Rey de Espadas
    desde = len(m.eventos)
    m.accion("J", "truco")
    m.accion("C", "subir")        # ¡Quiero retruco!
    st = t.Estado()
    t._vista(st, p, m)
    st.mensaje = t._mensaje(m.eventos[desde - 1:])
    pie, _ = t.opciones_jugador(m)
    frame, _, _ = t.armar_tablero(st, pie + "   [V] sonido todo", t.ANCHO_MAX, 40)
    return frame


# ---------- PNG con PIL ----------
def _xterm256(n):
    base = [(0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0), (0, 0, 238), (205, 0, 205),
            (0, 205, 205), (229, 229, 229), (127, 127, 127), (255, 0, 0), (0, 255, 0),
            (255, 255, 0), (92, 92, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255)]
    if n < 16:
        return base[n]
    if n < 232:
        n -= 16
        lv = [0, 95, 135, 175, 215, 255]
        return lv[n // 36], lv[(n // 6) % 6], lv[n % 6]
    v = 8 + (n - 232) * 10
    return v, v, v


_SGR = re.compile(r"\x1b\[([0-9;]*)m")


def a_png(lineas, ruta):
    from PIL import Image, ImageDraw, ImageFont
    fuentes = ["/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Regular.ttf",
               "/usr/share/fonts/noto/NotoSansMono-Regular.ttf",
               "/usr/share/fonts/liberation/LiberationMono-Regular.ttf"]
    ruta_f = next((f for f in fuentes if os.path.exists(f)), None)
    if ruta_f is None:
        return False
    tam = 16
    normal = ImageFont.truetype(ruta_f, tam)
    negrita = ImageFont.truetype(ruta_f.replace("Regular", "Bold"), tam) \
        if os.path.exists(ruta_f.replace("Regular", "Bold")) else normal
    cw = round(normal.getlength("M"))
    ch = tam + 4
    cols = max(t.ancho_visible(l) for l in lineas)
    img = Image.new("RGB", (cols * cw + 20, len(lineas) * ch + 20), (12, 12, 12))
    d = ImageDraw.Draw(img)
    for y, linea in enumerate(lineas):
        fg, bg, bold = (229, 229, 229), (12, 12, 12), False
        x = 0
        pos = 0
        for m in list(_SGR.finditer(linea)) + [None]:
            fin = m.start() if m else len(linea)
            for c in linea[pos:fin]:
                px, py = 10 + x * cw, 10 + y * ch
                d.rectangle([px, py, px + cw, py + ch], fill=bg)
                d.text((px, py + 1), c, font=negrita if bold else normal, fill=fg)
                x += 1
            if not m:
                break
            pos = m.end()
            codigos = [int(c) for c in m.group(1).split(";") if c] or [0]
            i = 0
            while i < len(codigos):
                c = codigos[i]
                if c == 0:
                    fg, bg, bold = (229, 229, 229), (12, 12, 12), False
                elif c == 1:
                    bold = True
                elif c in (38, 48) and i + 2 < len(codigos) and codigos[i + 1] == 5:
                    if c == 38:
                        fg = _xterm256(codigos[i + 2])
                    else:
                        bg = _xterm256(codigos[i + 2])
                    i += 2
                i += 1
    img.save(ruta)
    return True


def main():
    frame = frame_ejemplo()
    todo = ["=== TABLERO (%dx%d) ===" % (t.ANCHO_MAX, len(frame))] + frame
    with open(os.path.join(AQUI, "preview.ansi"), "w", encoding="utf-8") as f:
        f.write("\n".join(todo) + "\n")
    with open(os.path.join(AQUI, "preview.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(t.quitar_ansi(l).rstrip() for l in todo) + "\n")
    try:
        ok1 = a_png(frame, os.path.join(AQUI, "preview_tablero.png"))
        print("PNG:", "ok" if ok1 else "sin fuente monoespaciada")
    except ImportError:
        print("PNG: PIL no disponible (solo texto)")
    print("Listo:", os.path.join(AQUI, "preview.ansi"))


if __name__ == "__main__":
    main()
