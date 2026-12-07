# Truco de terminal

**In English:** *Truco argentino* (the classic Argentine trick-taking card game), 1 player vs
CPU, in your terminal. Plain Python 3.8+ with no dependencies, real 1878 Spanish deck
images (kitty graphics protocol or Sixel, with a block/ASCII fallback for tmux, SSH and
plain terminals), 2×3 trick table, spoken calls and recorded (CC0) card sounds. Linux,
macOS and Windows.
Game UI and docs are in Spanish. Run it with `python3 truco.py`. MIT licensed.

Truco argentino 1 vs CPU en la terminal, con cartas de la baraja Fournier de 1878, cantos
hablados, sonido de naipes y anotador de fósforos. Python estándar, sin dependencias.

![Mesa con una ronda resuelta, cartas dibujadas en ghostty](docs/juego_ghostty_mesa.png)

## Requisitos

- Python 3.8 o más nuevo. No hace falta instalar ningún paquete.
- Una terminal con colores. Las cartas se ven como imagen en las terminales con
  protocolo gráfico y, en cualquier otra, con bloques o texto: ver [Terminales](#terminales).
- Para el sonido (opcional), algún reproductor: `pw-play`, `paplay`, `aplay`, `ffplay` o
  `mpv` en Linux; `afplay` en macOS; en Windows se usa `winsound`.

Está probado en Linux, en foot y ghostty, también dentro de tmux. Windows tiene soporte
propio (secuencias VT, UTF-8, teclado, cambio de tamaño y audio con `winsound`) y tests que
corren en Windows; en macOS debería andar, pero no se probó.

## Cómo jugar

```sh
git clone https://github.com/Carlotess/truco-terminal.git
cd truco-terminal
python3 truco.py
```

Gana el primero que llega a 30 puntos (15 malas y 15 buenas). Para una partida corta,
`python3 truco.py --a 15`.

### Teclas (sin Enter)

| Tecla | Acción |
|---|---|
| `1` `2` `3` | Jugar esa carta |
| `E` | Envido (también "el envido está primero" ante un truco, o envido envido) |
| `R` | Real envido |
| `F` | Falta envido |
| `T` | Truco, retruco o vale cuatro en tu turno; ante un canto, quiero retruco / quiero vale cuatro |
| `S` / `N` | Quiero / no quiero |
| `M` | Irse al mazo |
| `V` | Sonido: todo → solo efectos → nada |
| `Ctrl+C` | Salir |

Abajo solo aparecen los cantos que se pueden hacer en ese momento. Cuando te cantan
envido, real o falta, podés querer, no querer o subir con lo que siga en la cadena.

En [docs/video_cantos.mp4](docs/video_cantos.mp4) (20 s, con sonido) hay una mano con real
envido, falta envido, truco, quiero retruco y quiero vale cuatro
(`python3 truco.py --semilla 266 --puntos 12,16`, teclas `2` `F` `T` `N`).

El modo de las cartas se elige al arrancar (`--cartas`); ya no hay tecla para cambiarlo
en la partida.

### Opciones

| Opción | Efecto |
|---|---|
| `--cartas auto\|kitty\|sixel\|bloques\|ascii` | Cómo dibujar las cartas (por defecto `auto`, ver [Terminales](#terminales)) |
| `--a 30\|15` | A cuántos puntos es la partida (por defecto 30) |
| `--sin-voz` | Sin cantos hablados (las cartas siguen sonando) |
| `--sin-efectos` | Sin sonido de cartas |
| `--desliz MODO` | Sonido de las cartas: `combinado` (por defecto), `alterna`, `real1`, `real2`, `real3` o `B` |
| `--probar-voces [cantos\|todas]` | Reproduce los cantos y los efectos uno por uno y sale |
| `--reproductor <nombre>` | Forzar un reproductor de audio (en Windows también `winsound`) |
| `--salida-tty` | Dibujar en `/dev/tty` (no aplica en Windows) |
| `--semilla N` | Mazo reproducible: la misma semilla reparte lo mismo |

## Sonido

Cada carta que llega a la mesa, tuya o de la CPU, suena como un naipe que se desliza y se
asienta en el paño: un roce corto y, enseguida, un apoyo amortiguado (grabaciones reales,
con varias tomas de cada uno elegidas al azar). Al repartir se oye un abanico de cartas.
Suenan bajo, 12 dB por debajo de las voces. Con `--desliz` se elige otra cosa:

| `--desliz` | Cómo suena | Para escuchar |
|---|---|---|
| `combinado` (por defecto) | Roce y apoyo en un solo gesto | [desliz_combinado.mp3](docs/desliz_combinado.mp3) |
| `alterna` | Roce en una carta, apoyo en la siguiente | |
| `real1` | Arrastre suave y continuo | [desliz_real_1.mp3](docs/desliz_real_1.mp3) |
| `real2` | Solo el apoyo amortiguado | [desliz_real_2.mp3](docs/desliz_real_2.mp3) |
| `real3` | Solo el roce corto | [desliz_real_3.mp3](docs/desliz_real_3.mp3) |
| `B` | Barrido sintético (respaldo) | |

Las grabaciones solas, seguidas (`B`, `real1`, `real2`, `real3`):
[comparacion_desliz_real.mp3](docs/comparacion_desliz_real.mp3).

Los efectos salen por un canal aparte, así que no cortan ni demoran los cantos. La CPU
espera medio segundo antes de tirar su carta para que se vean y se oigan llegar por
separado, y aunque juegues muy rápido nunca caen dos cartas a menos de 0,35 s. En Windows, `winsound` no
mezcla: si hay un canto sonando, el efecto se omite.

`[V]` rota entre todo, solo efectos y nada. Con `--sin-voz` se arranca en "solo efectos";
con `--sin-efectos`, `[V]` prende y apaga las voces. `--sin-voz --sin-efectos` es silencio.

## Anotador

Los puntos se anotan como en la mesa, con fósforos: cada punto es un palito (izquierda,
arriba, derecha, abajo) y la diagonal cierra el cuadrado, que vale 5. Cada jugador tiene 3
cuadrados de **malas** y 3 de **buenas** (a 15, solo 3 cuadrados). Los palitos recién
sumados quedan en celeste hasta la próxima tecla, y el número sigue al lado del nombre.

![Anotador en ghostty con 28 a 25; los dos últimos puntos de la CPU en celeste](docs/juego_ghostty_anotador.png)

Según el tamaño de la ventana va:

- al costado del paño; en kitty y Sixel los fósforos son imágenes y en bloques y ASCII,
  líneas Unicode;
- en una versión compacta bajo la barra de título, si la ventana es angosta;
- en una ventana muy baja, solo los números de la barra de título.

## Terminales

Con `--cartas auto` el juego le pregunta a la terminal qué soporta y usa el primero que
tenga: kitty > Sixel > bloques.

| Modo | Terminales | Cómo se ve |
|---|---|---|
| `kitty` | kitty, ghostty (probado), WezTerm y otras con el protocolo gráfico de kitty | Imagen real |
| `sixel` | foot (probado), Windows Terminal 1.22+, mlterm y otras que anuncien Sixel | Imagen, 64 colores |
| `bloques` | Cualquiera con color verdadero: GNOME Terminal/Ptyxis, Konsole, tmux, screen, SSH, Windows Terminal sin Sixel | La imagen aproximada con cuartos de bloque |
| `ascii` | Cualquiera, también la consola de texto (`TERM=linux`) | Cartas dibujadas con caracteres |

Se usan bloques sin preguntarle nada a la terminal dentro de tmux, screen o por SSH, y
también cuando la terminal no contesta a la consulta de imágenes o contesta que no tiene
ninguna. Con `TERM=linux` o `dumb` se usa ASCII. Si en tu terminal las imágenes no se
ven, forzá otro modo: `python3 truco.py --cartas bloques`.

En Windows, si la consola no acepta secuencias VT de entrada no se pregunta nada y se usa
Sixel (pensado para Windows Terminal); si las imágenes no aparecen, `--cartas bloques`.

La mesa es la misma en todos los modos: las 6 cartas de la mano en una grilla de 2 filas ×
3 columnas (CPU arriba, VOS abajo; una columna por ronda), con el ganador de cada ronda
entre las dos filas. Las cartas se escalan al tamaño de la ventana; en ASCII, si son
grandes llevan el dibujo completo y, si no, los pips o el nombre de la figura. Las bravas
llevan marco dorado.

| foot (Sixel) | ASCII (`--cartas ascii`) |
|---|---|
| ![Reparto en foot con Sixel](docs/juego_foot_reparto.png) | ![Mesa 2×3 con cartas dibujadas con caracteres](docs/preview_tablero.png) |

Si algo captura la salida estándar (un pipe o un hook del shell) pero la entrada sigue
siendo la terminal, el juego se dibuja en `/dev/tty`. `--salida-tty` o `TRUCO_SALIDA_TTY=1`
lo fuerzan; `TRUCO_SALIDA_TTY=0` lo desactiva (en Windows no aplica).

## Problemas de audio

`python3 truco.py --probar-voces` reproduce cada canto mostrando texto, archivo y
reproductor (los efectos de cartas, al final), y deja el detalle en `~/.cache/truco/voces.log`. Si tu audio sale por un sink
de red con buffer grande y los cantos se cortan, alargá la cola de silencio:
`TRUCO_VOZ_COLA=2 python3 truco.py`.

## Reglas

Implementadas:

- La mano alterna en cada reparto. La 1ª ronda la empieza el mano; las siguientes, el
  ganador de la anterior (con parda, el mano).
- Ganador de la mano: dos rondas; parda en 1ª define la 2ª (y si también es parda, la
  3ª); ganó la 1ª y parda en 2ª o 3ª gana el de la 1ª; tres pardas gana el mano.
- Envido, real envido y falta envido: solo en 1ª ronda, antes de que el que canta
  juegue su carta y mientras no haya truco querido. "El envido está primero": a quien
  le cantan truco en 1ª puede cantar envido, real o falta antes de contestar; resuelto
  el envido, contesta el truco. El mano dice sus puntos primero; el pie dice los suyos
  si son mejores o "son buenas". Empate: gana el mano.

  | Cantado | Querido | No querido |
  |---|---|---|
  | Envido | 2 | 1 |
  | Envido envido | 4 | 2 |
  | Real envido | 3 | 1 |
  | Envido real envido | 5 | 2 |
  | Envido envido real envido | 7 | 4 |
  | Falta envido (sola) | la falta | 1 |
  | Cualquiera de arriba + falta envido | la falta | lo de esa fila, querido |

  No querido, el que cantó último suma lo acumulado antes de su canto. **La falta**: el
  que gana el envido suma lo que le falta al que va ganando el partido para llegar a 30
  (o a 15 con `--a 15`), contado en el momento de querer. Ejemplo: 22 a 12, la falta
  vale 8; si la gana el de 22, gana el partido, y si la gana el de 12, queda 20 a 22. Es la
  regla más común; no se separan malas y buenas.
- Truco (2), retruco (3), vale cuatro (4): sube solo quien aceptó el canto anterior, en
  su turno y en cualquier ronda (quien cantó no puede volver a subir hasta que el otro
  suba); se puede contestar "quiero retruco" / "quiero vale cuatro" directamente. No
  querido: quien cantó suma el valor anterior (1, 2 o 3) y la mano termina.
- Irse al mazo: el rival suma lo que vale la mano en ese momento (1, o el truco
  querido). Si es en la 1ª ronda con el envido todavía disponible (sin cantar y sin
  truco querido), el rival suma 1 punto más por el envido.
- El partido termina apenas alguien llega a la meta (30, o 15 con `--a 15`), aunque sea por
  el envido.

Todavía falta la **flor**. Tampoco hay partidas de a dos contra dos ni en red.

La CPU decide con sus cartas y su tanto: canta o sube con buen juego, a veces miente
(un truco o un envido sin nada), no quiere cuando no le conviene y con la falta envido
mira el marcador (la canta si ganarla le da el partido o si el rival está por ganar).

## Desarrollo

| Archivo | Qué es |
|---|---|
| `truco.py` | Juego en la terminal: tablero, teclado, voces, efectos y `JugadorLocal` |
| `truco_motor.py` | Motor sin pantalla: reglas (`ManoTruco`), CPU, eventos, `vista_para` y `Mesa` |
| `anotador.py` | Anotador de fósforos: panel lateral y versión compacta |
| `cartas_imagen.py` | Cartas y fósforos como imagen (kitty y Sixel), bloques y detección de la terminal |
| `tests/` | Tests con `unittest` |
| `tools/` | Generación de cartas, voces y efectos, y robot de capturas |

### Tests

```sh
python3 -m unittest discover -s tests
```

### Regenerar las cartas

`assets/cartas/fournier.dat` se prepara una sola vez con Pillow a partir de los escaneos de
Wikimedia Commons:

```sh
python3 -m venv /tmp/venv-cartas && /tmp/venv-cartas/bin/pip install pillow
/tmp/venv-cartas/bin/python tools/preparar_cartas.py --origen <carpeta con los escaneos>
```

Los nombres de archivo esperados están en `assets/cartas/LICENCIA.md`.

### Regenerar las voces

```sh
python3 -m venv /tmp/venv-piper && /tmp/venv-piper/bin/pip install piper-tts faster-whisper
mkdir -p /tmp/piper-voces && (cd /tmp/piper-voces && \
    /tmp/venv-piper/bin/python -m piper.download_voices es_ES-sharvard-medium es_ES-davefx-medium)
/tmp/venv-piper/bin/python tools/generar_voces.py --modelos /tmp/piper-voces --verificar
```

Requiere `ffmpeg`. `--verificar` es opcional: transcribe cada audio con Whisper y repite las
tomas que no se entienden.

### Regenerar los efectos

Los reales salen del pack CC0 [Casino Audio](https://kenney.nl/assets/casino-audio) de Kenney
(ver [`assets/efectos/LICENCIA.md`](assets/efectos/LICENCIA.md)). Con el pack descomprimido y
`ffmpeg` instalado:

```sh
python3 tools/procesar_efectos.py --origen <pack>/Audio --comparacion docs
python3 tools/generar_efectos.py          # el sintético "B"
```

### Capturas y vistas previas

`docs/juego_*.png` son capturas reales (semilla 4) hechas con `tools/robot_partida.py`
(ver su ayuda; usa Hyprland y `grim`). Para fijar el tanteador, el juego acepta
`--puntos VOS,CPU` (las capturas usan `7,18`, y `28,23` las del anotador). `docs/preview*` se regeneran con
`python3 docs/generar_preview.py`. Para medir tiempos de dibujo:
`TRUCO_MEDIR=/tmp/frames.log python3 truco.py`.

Para proponer cambios, ver [CONTRIBUTING.md](CONTRIBUTING.md).

## Créditos y licencias

- **Código:** [MIT](LICENSE), © 2026 Carlos Juarez.
- **Cartas:** baraja española de **Heraclio Fournier** (Vitoria, 1878), diseñada por Ignacio
  Díaz Olano y Emilio Soubrier. Dominio público; digitalización en Wikimedia Commons del
  ejemplar del Museo Fournier de Naipes de Álava. Detalle en
  [`assets/cartas/LICENCIA.md`](assets/cartas/LICENCIA.md).
- **Voces:** audio sintetizado con [Piper](https://github.com/OHF-Voice/piper1-gpl).
  "Vos" usa `es_ES-sharvard-medium`, entrenada con *The Sharvard Corpus* (**CC BY 3.0**);
  la CPU usa `es_ES-davefx-medium` (**CC0**). Los audios no quedan bajo MIT: ver
  [`assets/voces/LICENCIA.md`](assets/voces/LICENCIA.md).
- **Efectos de cartas:** grabaciones de *Casino Audio* de [Kenney](https://kenney.nl) (**CC0**),
  procesadas; el respaldo `B` es sintético (MIT). Ver
  [`assets/efectos/LICENCIA.md`](assets/efectos/LICENCIA.md).
- Piper (GPL-3.0 en sus versiones actuales) y los modelos de voz solo se usan para generar
  los audios con `tools/generar_voces.py`; no se redistribuyen ni hacen falta para jugar.
