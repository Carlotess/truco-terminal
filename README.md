# Truco de terminal

Truco argentino 1 vs CPU en la terminal. Python 3 estándar, sin dependencias.

```sh
python3 truco.py            # con voces
python3 truco.py --sin-voz  # sin voces (o tecla [V] durante la partida)
python3 -m unittest discover -s tests
```

Teclas (sin Enter): `1-3` jugar carta, `E` envido, `T` truco/retruco/vale cuatro,
`M` mazo; ante un canto `S` quiero, `N` no quiero, `T` quiero retruco / vale cuatro,
`E` "el envido está primero"; `V` voz sí/no.

Si las voces no se oyen o se cortan: `python3 truco.py --probar-voces` reproduce cada
canto mostrando texto, archivo y reproductor, y deja el detalle en
`~/.cache/truco/voces.log`. Si tu audio sale por un sink de
red con buffer grande se puede alargar la cola de silencio: `TRUCO_VOZ_COLA=2 python3 truco.py`.

## Reglas implementadas

- La mano alterna en cada reparto. La 1ª ronda la empieza el mano; las siguientes, el
  ganador de la anterior (con parda, el mano).
- Ganador de la mano: dos rondas; parda en 1ª define la 2ª (y si también es parda, la
  3ª); ganó la 1ª y parda en 2ª o 3ª gana el de la 1ª; tres pardas gana el mano.
- Envido (vale 2; no querido, 1): solo en 1ª ronda, antes de que el que canta juegue
  su carta y mientras no haya truco querido. "El envido está primero": a quien le
  cantan truco en 1ª puede cantar envido antes de contestar. El mano dice sus puntos
  primero; el pie dice los suyos si son mejores o "son buenas". Empate: gana el mano.
- Truco (2), retruco (3), vale cuatro (4): sube solo quien aceptó el canto anterior;
  se puede contestar "quiero retruco" / "quiero vale cuatro" directamente. No querido:
  quien cantó suma el valor anterior (1, 2 o 3).
- **Irse al mazo:** el rival suma lo que vale la mano en ese momento (1, o el truco
  querido). Si es en la 1ª ronda con el envido todavía disponible (sin cantar y sin
  truco querido), el rival suma 1 punto más por el envido.
- El partido termina apenas alguien llega a 15, aunque sea por el envido.
- Sin flor, real envido ni falta envido (por ahora).

## Voces

`assets/voces/vos/` (Piper `es_MX-claude-high`, aguda) y `assets/voces/cpu/`
(`es_ES-davefx-medium`, grave), WAV 16 kHz mono. Se eligieron transcribiendo cada audio
con Whisper: 99 de 104 frases se entienden (con las voces anteriores, `es_AR-daniela-high`
y `es_MX-ald-medium`, eran 68 de 104). El juego solo reproduce archivos con el primer
reproductor disponible (pw-play, paplay, aplay, ffplay, mpv; afplay en macOS;
winsound en Windows), en un hilo aparte. Para regenerarlos ver
`tools/generar_voces.py`.

## Prototipo: cartas con imágenes (todavía no integrado)

```sh
python3 proto/cartas_imagen.py               # detecta: kitty (ghostty) > sixel (foot) > bloques
python3 proto/cartas_imagen.py --modo bloques # kitty | sixel | bloques | ascii
python3 proto/cartas_imagen.py --medir        # tiempos por frame
```

Usa la baraja **Heraclio Fournier 1878** (dominio público, ver
`assets/cartas/LICENCIA.md`), preparada una sola vez con Pillow por
`tools/preparar_cartas.py` en `assets/cartas/fournier.dat`; el prototipo es Python
estándar. Sixel se codifica en Python puro y se guarda en `~/.cache/truco/sixel/`.
Capturas: `docs/proto_A_sixel_foot.png`, `docs/proto_A_kitty_ghostty.png`,
`docs/proto_B_bloques_*.png`, `docs/proto_C_ascii_foot.png`.

## Vistas previas

`docs/preview.ansi` (`cat` en una terminal), `docs/preview.txt`,
`docs/preview_tablero.png`, `docs/preview_cartas.png`; se regeneran con
`python3 docs/generar_preview.py`.
