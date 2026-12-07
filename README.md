# Truco de terminal

**In English:** *Truco argentino* (the classic Argentine trick-taking card game), 1 player vs
CPU or vs another person on the local network, in your terminal. Plain Python 3.8+ with no
dependencies, real 1878 Spanish deck images (kitty graphics protocol or Sixel, with a
block/ASCII fallback for tmux, SSH and plain terminals), 2×3 trick table, spoken calls and
recorded (CC0) card sounds. Linux, macOS and Windows.
Game UI and docs are in Spanish. Run it with `python3 truco.py`. MIT licensed.

Truco argentino 1 vs 1 en la terminal, contra la CPU o contra otra persona en la red local,
con cartas de la baraja Fournier de 1878, cantos hablados, sonido de naipes y anotador de
fósforos. Python estándar, sin dependencias.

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

Arranca en un menú (flechas o el número y Enter):

1. **Jugar contra la CPU**
2. **Hostear una sala**: abre una partida en tu PC para que otro se una ([Jugar en red](#jugar-en-red))
3. **Unirse a una sala**: busca las salas de la red local, o se escribe la IP a mano
4. **Buscar un servidor**: entra a un servidor dedicado; ahí se crea una sala con código o
   se entra a una escribiendo el código ([Servidor dedicado](#servidor-dedicado))

Con `N` cambiás tu nombre, que se muestra en la mesa del rival y queda guardado. Para ir
directo a la partida contra la CPU, `python3 truco.py --cpu`.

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
| `--cpu` | Jugar contra la CPU sin pasar por el menú |
| `--crear-sala` | Hostear una sala sin pasar por el menú |
| `--unirse [IP[:PUERTO]]` | Unirse a esa dirección; sin dirección, abre la lista de salas de la red |
| `--servidor [DIRECCION]` | Ir directo a *Buscar un servidor* (con la dirección, la usa) |
| `--nombre NOMBRE` | Tu nombre en la mesa (queda guardado) |
| `--puerto N` | Puerto de la sala (por defecto 4747; si está ocupado se prueba el siguiente) |
| `--escuchar IP` | Al hostear, escuchar solo en esa IP (por defecto en todas) |

Sin terminal interactiva (por ejemplo, con la entrada redirigida) no hay menú y se juega
contra la CPU, como antes. `--semilla` sola también va directo a la CPU.

## Jugar en red

Dos PCs en la misma red (el mismo Wi-Fi o router), cada una con el juego. Sirve entre
Linux y Windows en cualquier sentido. Uno **hostea** y el otro **se une**:

1. En la PC que hostea: `python3 truco.py` → **Hostear una sala**. La pantalla muestra
   *Tu IP en la red* y el *Puerto* (4747), y queda esperando.
2. En la otra PC: `python3 truco.py` → **Unirse a una sala**. Si la sala aparece en la
   lista, Enter. Si no aparece (la búsqueda usa broadcast UDP y algunas redes o firewalls lo
   bloquean), tocá `I` o directamente el primer número de la IP y escribí la dirección que
   muestra el que hostea, por ejemplo `192.168.1.20` o `192.168.1.20:4747`. La última
   dirección queda guardada.
3. La partida empieza sola cuando el segundo entra. El que hostea juega como un cliente más:
   el servidor corre dentro de su juego, reparte y controla las reglas.

Atajos: `python3 truco.py --crear-sala` y `python3 truco.py --unirse 192.168.1.20`.

En la partida las teclas son las mismas. Cada PC reproduce sus propios cantos y sonidos;
los del rival salen con la voz que usa la CPU. Entre manos hay una pausa de unos segundos
(Enter para seguir antes; reparte cuando los dos están listos). Si se corta la conexión un
rato, el juego reintenta solo y la partida sigue donde estaba; mientras tanto el otro ve
*Esperando…* y puede abandonar con Esc. Si el rival cierra el juego, aparece el aviso y se
vuelve al menú.

### En Windows

1. **Python**: si `py --version` no contesta en una terminal, instalalo con
   `winget install Python.Python.3.14` o desde
   [python.org/downloads](https://www.python.org/downloads/) (si el instalador lo ofrece,
   marcá *Add python.exe to PATH*). Después cerrá y volvé a abrir la terminal.
2. **El juego**: con git (`winget install Git.Git`), igual que en Linux:
   `git clone https://github.com/Carlotess/truco-terminal.git`. Sin git, bajá el ZIP desde
   el botón *Code → Download ZIP* de GitHub y descomprimilo.
3. **La terminal**: Windows Terminal (viene con Windows 11; en Windows 10, desde la
   Microsoft Store o con `winget install Microsoft.WindowsTerminal`). En la carpeta del
   juego, clic derecho → *Abrir en Terminal*.
4. `py truco.py` (o `python truco.py`)

La primera vez que hostees, el **Firewall de Windows Defender** pregunta si Python puede
recibir conexiones: marcá **Redes privadas** y *Permitir acceso*. Si tu red figura como
*Pública*, el permiso de redes privadas no alcanza: pasala a privada en *Configuración →
Red e Internet → (tu Wi-Fi o Ethernet) → Tipo de perfil de red → Privada*. Si ya tocaste
*Cancelar* o el aviso no apareció, en una terminal abierta como administrador:

```bat
netsh advfirewall firewall add rule name="Truco" dir=in action=allow protocol=TCP localport=4747 profile=private
netsh advfirewall firewall add rule name="Truco (buscar)" dir=in action=allow protocol=UDP localport=4748 profile=private
```

Para unirse desde Windows no hace falta tocar nada.

### En Linux

`python3 truco.py` desde la carpeta del juego. Si el que hostea es Linux y el otro no lo
encuentra ni escribiendo la IP, abrí los puertos (con `--permanent` queda para siempre):

```sh
# Fedora y otras con firewalld
sudo firewall-cmd --add-port=4747/tcp --add-port=4748/udp
# Ubuntu, Mint y otras con ufw
sudo ufw allow 4747/tcp && sudo ufw allow 4748/udp
```

En la pantalla de la sala, `F` muestra esta ayuda para el sistema donde corre el juego, y
aparece sola si a los 20 segundos no entró nadie.

### Puertos y seguridad

| Puerto | Para qué | Hace falta |
|---|---|---|
| 4747/tcp | La partida | Sí, en la PC que hostea |
| 4748/udp | Que la sala aparezca en la lista | No: sin él se escribe la IP a mano |

El protocolo es JSON por líneas, sin cifrar, pensado para la red de casa. El servidor no le
cree nada al cliente: valida cada jugada con el motor, cada jugador recibe solo sus cartas
(las del rival llegan cuando se juegan), y hay límites de tamaño, de mensajes y de
conexiones. Los nombres llegan limpios de secuencias de escape y caracteres de control. El
registro de la sala queda en `~/.cache/truco/servidor.log` (en Windows, en
`%USERPROFILE%\.cache\truco`).

## Servidor dedicado

En vez de que uno hostee en su PC, el juego corre en un servidor que atiende muchas salas
a la vez. Cada sala tiene un **código de 6 letras y números** (sin 0, O, 1 ni I, para que
se dicte sin confusiones), por ejemplo `K7Q M2P`.

### Jugar en un servidor

1. Los dos: `python3 truco.py` (en Windows `py truco.py`) → **4 Buscar un servidor** y la
   dirección del servidor: puede ser una IP/puerto (`192.168.1.10`, `truco.ejemplo.net:4747`)
   o una URL de túnel con WebSocket y TLS (`https://algo.trycloudflare.com`,
   `algo.trycloudflare.com`, `wss://...` o `ws://...`). La última queda guardada.
2. Uno toca **C** (crear sala): la pantalla muestra el código y queda esperando.
3. El otro toca **U** (unirse con código) y escribe el código que le dictaron (mayúsculas,
   minúsculas, con o sin espacio: da igual). La partida empieza sola.

Si el servidor muestra la lista de salas (opción `--lista`), también se puede elegir con
las flechas y Enter. Una sala que espera rival vence a los 15 minutos, y una partida sin
ninguna jugada en 20 minutos se cierra. Los cortes de conexión se recuperan igual que en la
red local. Para unirse desde Windows no hace falta tocar el firewall: la conexión sale de
la PC hacia el servidor.

### Levantarlo con Docker

En el equipo que va a ser el servidor (con Docker y Docker Compose):

```sh
git clone https://github.com/Carlotess/truco-terminal.git
cd truco-terminal
docker compose up -d          # construye la imagen y lo deja corriendo
docker compose ps             # STATUS: Up … (healthy)
docker compose logs -f        # salas creadas, partidas, errores
docker compose down           # apagarlo
```

La imagen es `python:3.13-slim` con solo `truco_motor.py`, `truco_red.py`, `truco_ws.py` y
`truco_servidor.py`, corriendo con un usuario sin privilegios. `compose.yaml` publica el
4747/tcp, reinicia el contenedor si se cae, lo revisa cada 30 s (healthcheck) y lo limita
(solo lectura, sin capabilities, 128 MB, media CPU, 64 procesos). Se ajusta con variables
de entorno o un archivo `.env` al lado de `compose.yaml`:

| Variable | Por defecto | Para qué |
|---|---|---|
| `TRUCO_IP` | `127.0.0.1` | IP del equipo donde escuchar. Por defecto solo el mismo equipo; para abrirlo a la LAN a propósito, la IP de la LAN (o la de Tailscale) del equipo, o `0.0.0.0` para todas |
| `TRUCO_PUERTO` | `4747` | Puerto publicado en el equipo |
| `TRUCO_MAX_SALAS` | `50` | Salas a la vez |
| `TRUCO_ESPERA_SALA` | `15` | Minutos que una sala espera rival |
| `TRUCO_LOG` | `INFO` | `DEBUG`, `INFO`, `WARNING` o `ERROR` |

Por defecto el puerto queda solo en el mismo equipo (`127.0.0.1`). Para que lo usen otras
PCs de la casa, levantalo con la IP de la LAN del equipo, a propósito:
`TRUCO_IP=192.168.1.10 docker compose up -d`. Ojo: Docker publica los puertos por encima de
`ufw` y `firewalld`, así que lo que se publique queda abierto aunque el firewall diga otra
cosa. Si el equipo tiene firewall, abrí el 4747/tcp como en [En Linux](#en-linux). Para que
otro se conecte desde fuera de tu casa, lo más simple y seguro es que los dos estén en la
misma VPN (Tailscale o ZeroTier) y usar la IP de la VPN del servidor.

Sin Docker, con Python 3.8 o más nuevo:

```sh
python3 truco_servidor.py --host 0.0.0.0 --puerto 4747 --max-salas 50
```

| Opción | Efecto |
|---|---|
| `--host IP` / `--puerto N` | Dónde escuchar (por defecto `0.0.0.0:4747`) |
| `--max-salas N` | Salas a la vez (por defecto 64) |
| `--max-conexiones N` | Conexiones a la vez (por defecto 2 por sala + 16) |
| `--max-por-ip N` | Conexiones a la vez desde una IP (por defecto 6) |
| `--max-salas-ip N` | Salas abiertas creadas desde una IP (por defecto 3) |
| `--espera-sala MIN` | Minutos hasta que vence una sala sin rival (por defecto 15) |
| `--lista` | Mostrar las salas que esperan rival a quien consulte (por defecto no) |
| `--a 30\|15` | A cuántos puntos son los partidos |
| `--log NIVEL` / `--log-archivo RUTA` | Nivel del registro y archivo (por defecto, a la salida de errores) |
| `--chequear` | No sirve: consulta al servidor y sale con 0 si contesta (lo usa el healthcheck) |
| `--proxy-de REDES` | IP o subred (separadas por coma) de un túnel que manda el encabezado PROXY v1/v2. De ahí es obligatorio, y la IP que trae es la que cuenta para los límites. También `TRUCO_PROXY_DE`. 127.0.0.1 nunca lo necesita |
| `--cf-de REDES` | IP o subred (separadas por coma) de `cloudflared`: de ahí exige WebSocket y cabecera `CF-Connecting-IP` válida. También `TRUCO_CF_DE`. 127.0.0.1 y `::1` nunca lo necesitan |
| `--ws` | Aceptar WebSocket desde cualquier origen usando la IP TCP real (para pruebas locales sin Cloudflare; ignora `CF-Connecting-IP`) |
| `--sala-unica --anunciar` | Una sola sala sin código, que aparece en la lista de la red local (como *Hostear*) |

### En internet con Cloudflare Tunnel (recomendado, gratis y con TLS)

`compose.cloudflare.yaml` levanta el servidor sin publicar puertos junto con `cloudflared` en
modo Quick Tunnel ($0, sin dominio propio ni abrir puertos en el router). Los jugadores se
conectan por WebSocket cifrado (`wss://`, TLS verificado) pegando la URL `*.trycloudflare.com`
en **4 Buscar un servidor**. `cloudflared` queda aislado en una red propia sin acceso a la LAN,
y el servidor exige `CF-Connecting-IP` para aplicar los límites por IP real. Los pasos de
instalación, firewall, verificación y cómo sacar la URL actual están en
[deploy/CLOUDFLARE.md](deploy/CLOUDFLARE.md).

### En internet con playit.gg

`playit.gg` pasó los túneles TCP genéricos a su plan Premium; para publicar gratis y con TLS
usá Cloudflare Tunnel ([deploy/CLOUDFLARE.md](deploy/CLOUDFLARE.md)). Si igual tenés cuenta
con túnel TCP en [playit.gg](https://playit.gg), `compose.playit.yaml` y
[deploy/PLAYIT.md](deploy/PLAYIT.md) siguen soportados con encabezado PROXY.

### Seguridad del servidor

- **TLS con Cloudflare Tunnel (`wss://`)**: al publicar con `compose.cloudflare.yaml`, el
  tráfico de los jugadores viaja cifrado con TLS real (verificando certificado y hostname)
  hasta Cloudflare. En TCP directo (LAN / `compose.yaml` / `playit.gg`), las jugadas viajan
  en claro: no publiques el puerto 4747 directo en el router.
- El servidor no confía en el cliente: valida cada jugada con el motor y le manda a cada
  uno solo su vista (nunca las cartas del rival ni el mazo).
- Límites: 1 KB por línea, JSON plano y poco anidado, ráfaga de 30 mensajes (15 por
  segundo), 10 s para saludar y 30 s de silencio como máximo, conexiones por IP, conexiones
  nuevas por minuto, salas por IP y salas en total, y 20 códigos o tokens equivocados por
  minuto y por IP.
- Los nombres se limpian de secuencias de escape y caracteres de control en el servidor y
  de nuevo en cada cliente. El registro no guarda tokens.
- Si el juego y el servidor tienen distinta versión del protocolo, el que tiene que
  actualizar recibe un aviso claro (*actualizá el juego*) en vez de un error raro.
- En Docker, en este mismo equipo, las conexiones que llegan por `127.0.0.1` se ven en el
  registro con la IP interna de Docker (172.x): para los límites por IP cuentan como una
  sola. Desde otras PCs se ve la IP real.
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

Todavía falta la **flor**. Tampoco hay partidas de a dos contra dos.

La CPU decide con sus cartas y su tanto: canta o sube con buen juego, a veces miente
(un truco o un envido sin nada), no quiere cuando no le conviene y con la falta envido
mira el marcador (la canta si ganarla le da el partido o si el rival está por ganar).

## Desarrollo

| Archivo | Qué es |
|---|---|
| `truco.py` | Juego en la terminal: tablero, teclado, voces, efectos y `JugadorLocal` |
| `truco_motor.py` | Motor sin pantalla: reglas (`ManoTruco`), CPU, eventos, `vista_para` y `Mesa` |
| `truco_red.py` | Protocolo de red, validación de mensajes, cliente con reconexión y búsqueda en la LAN |
| `truco_servidor.py` | Servidor de salas (asyncio, sin pantalla): reparte y valida con el motor. Corre dentro del juego al hostear, o como servidor dedicado con salas por código (ver [Servidor dedicado](#servidor-dedicado)) |
| `Dockerfile`, `compose.yaml` | Imagen y servicio del servidor dedicado |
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
