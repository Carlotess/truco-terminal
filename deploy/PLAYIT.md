# Truco en internet con playit.gg (laboratorio)

> **Nota:** `playit.gg` pasó los túneles TCP genéricos a su plan Premium. Si buscás una
> alternativa **gratuita y con TLS (`wss://`)**, usá **Cloudflare Tunnel** siguiendo
> [deploy/CLOUDFLARE.md](CLOUDFLARE.md).

Pasos para ejecutar por SSH o en la terminal del servidor, de a un bloque. No usa ningún panel de
despliegue, ni redes de otros stacks, ni un reverse proxy existente: va con `docker compose` a
mano en `/opt/services/truco`.

Cómo queda:

```
jugador ──internet──▶ playit.gg ──túnel──▶ contenedor playit ──truco-interna──▶ truco:4747
                                           (172.30.99.0/24: solo internet)     (sin puertos en el equipo)
```

- `truco` no publica ningún puerto en el equipo. Solo lo alcanza `playit`, por la red
  `truco-interna` (interna, sin salida).
- `playit` sale a internet por `playit-salida` (172.30.99.0/24). Las reglas de abajo le
  cortan la LAN, las redes privadas y el propio equipo.
- playit agrega a cada conexión el encabezado PROXY con la IP real del jugador. El servidor
  lo exige a todo lo que viene de playit, y los límites por IP cuentan por jugador.

En los comandos, `IP_DEL_LAB` es la IP del laboratorio en la LAN (por ejemplo
`192.168.1.50`).

## 0. Antes de empezar

- La cuenta de playit.gg con **contraseña única y 2FA activado**.
- Sin TLS: playit (y cualquiera en el camino) ve el tráfico en claro: nombres, jugadas y
  códigos. Avisá a los jugadores que no usen como nombre nada que no mostrarían.
- Anotá qué puertos muestra hoy la IP pública de la casa (paso 8), para comparar después.

## 1. Carpeta y código

```sh
sudo install -d -m 755 /opt/services/truco
cd /opt/services/truco
sudo git clone --branch online --single-branch https://github.com/Carlotess/truco-terminal.git
cd /opt/services/truco/truco-terminal
git log --oneline -1          # anotá el commit que vas a correr
```

Para actualizar más adelante: `cd /opt/services/truco/truco-terminal && sudo git pull`
y repetir el paso 5.

## 2. La clave del agente (secret, permisos 600, fuera del repo)

Se reclama un agente nuevo con un contenedor de una sola vez que guarda la clave en una
carpeta privada:

```sh
sudo install -d -m 700 /opt/services/truco/reclamo
sudo docker run --rm -it --network bridge \
  --cap-drop ALL --security-opt no-new-privileges:true \
  -v /opt/services/truco/reclamo:/reclamo \
  --entrypoint playit \
  ghcr.io/playit-cloud/playit-agent:0.16@sha256:84856ec88558fe68bbebe3df7bb089c7265e069c80712d53a186c87bb5277676 \
  --stdout --secret_path /reclamo/playit.secret --platform_docker start
```

1. Aparece `Visit link to setup https://playit.gg/claim/…`. Abrí el enlace con tu cuenta de
   playit y aceptá el agente.
2. Cuando el agente dice que arrancó, cortalo con **Ctrl+C**. Todavía no tiene túneles, así
   que no queda nada expuesto.
3. Mové la clave a su lugar y borrá la carpeta temporal:

```sh
sudo install -m 600 -o root -g root /opt/services/truco/reclamo/playit.secret /opt/services/truco/playit.secret
sudo rm -r /opt/services/truco/reclamo
sudo ls -l /opt/services/truco/playit.secret     # -rw------- root root
```

Guardá una copia de la clave en tu gestor de contraseñas (`sudo cat /opt/services/truco/playit.secret`).
No la pegues en ningún otro lado: no va en el repo, ni en el compose, ni en variables de
entorno.

Otra forma: en el panel de playit, *Agents → Add agent → Docker* te muestra la clave
hexadecimal. En `--secret_path`, `playit-agent:0.16` acepta tanto el formato TOML
(`secret_key = "TU_CLAVE_HEX"`) como la clave hexadecimal sola en una línea (sin
`SECRET_KEY=` delante). Guardala así:

```sh
sudo install -m 600 -o root -g root /dev/null /opt/services/truco/playit.secret
sudo nano /opt/services/truco/playit.secret
```

y pegá `secret_key = "TU_CLAVE_HEX"` (o solo `TU_CLAVE_HEX`, sin `SECRET_KEY=`).

> En `docker compose logs playit` puede aparecer `Visit link to setup …` si la clave falta o
> no vale. Ese enlace sirve para reclamar, pero el agente del compose no puede guardar la
> clave (corre de solo lectura): usá el procedimiento de arriba.

## 3. Firewall: playit sin acceso a la LAN

Primero respaldá y mirá lo que hay:

```sh
sudo cp -a /etc/ufw/after.rules /etc/ufw/after.rules.antes-truco
sudo iptables -S DOCKER-USER
sudo grep -n DOCKER-USER /etc/ufw/after.rules
```

Si `iptables -S DOCKER-USER` muestra reglas además de `-N DOCKER-USER` y `-A DOCKER-USER -j RETURN`,
o el `grep` encuentra algo, **pará**: el bloque de abajo vacía esa cadena en cada recarga,
así que hay que unir esas reglas al bloque a mano.

Si está vacía, agregá el bloque al final de `after.rules` y recargá:

```sh
cd /opt/services/truco/truco-terminal
cat deploy/ufw-docker-user.rules          # revisalo
sudo sh -c 'cat deploy/ufw-docker-user.rules >> /etc/ufw/after.rules'
sudo ufw reload
sudo iptables -S DOCKER-USER
```

Tiene que quedar así: las respuestas ya establecidas pasan, y lo que sale de 172.30.99.0/24
hacia `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16` y `100.64.0.0/10`
se descarta.

Eso cubre lo que pasa *a través* del equipo (otros contenedores, la LAN). Para el equipo
mismo (SSH, panel de administración del servidor u otros servicios locales), dos reglas de ufw.
Usá `insert 1` para que queden antes de cualquier `allow 22` o `allow 9090`:

```sh
sudo ufw insert 1 deny in from 172.30.99.0/24
sudo ufw insert 1 deny in from 172.30.98.0/24
sudo ufw status numbered | head
```

Aunque `truco-interna` (`172.30.98.0/24`) tiene `internal: true`, Docker le asigna
`172.30.98.1` al puente del equipo y el tráfico hacia esa IP entra por `INPUT` (no pasa por
`DOCKER-USER`). Esa regla cierra SSH, paneles de administración y cualquier puerto del equipo desde
`truco-interna` sin afectar `playit` ↔ `truco` ni el DNS embebido `127.0.0.11`. No se agrega
en `deploy/ufw-docker-user.rules` porque en `DOCKER-USER` con `br_netfilter` podría cortar
el tráfico entre `playit` y `truco`.

Deshacer:

```sh
sudo cp -a /etc/ufw/after.rules.antes-truco /etc/ufw/after.rules
sudo ufw delete deny in from 172.30.99.0/24
sudo ufw delete deny in from 172.30.98.0/24
sudo ufw reload
# solo si DOCKER-USER estaba vacía antes de empezar:
sudo iptables -F DOCKER-USER && sudo iptables -A DOCKER-USER -j RETURN
```

## 4. (Una vez) que el truco no se publique por el compose de LAN

`compose.playit.yaml` no publica puertos. No levantes también `compose.yaml` en el
laboratorio. Si alguna vez lo hacés, por defecto escucha solo en 127.0.0.1.

## 5. Levantarlo

```sh
cd /opt/services/truco/truco-terminal
sudo docker compose -f compose.playit.yaml up -d --build
sudo docker compose -f compose.playit.yaml ps          # truco: healthy · playit: Up
sudo docker compose -f compose.playit.yaml logs --tail 30 playit
sudo docker port truco-servidor                         # vacío: no publica nada
```

## 6. Verificar ANTES de crear el túnel

```sh
sudo docker inspect -f '{{.Name}} {{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' $(sudo docker ps -q)
sudo sh deploy/verificar.sh IP_DEL_LAB IP_DE_OTRO_CONTENEDOR
```

Tiene que terminar en `TODO BIEN`:

- `playit` **no** llega a `IP_DEL_LAB:22`, `:9090`, `:8000`, `:80` ni `:443`, ni a las puertas
  de enlace `172.30.99.1` y `172.30.98.1`, ni a los otros contenedores del servidor;
- **sí** llega a `truco:4747` y a internet, y `truco` no publica ningún puerto en el equipo.

Esa prueba deja en el registro del truco una línea `sin encabezado PROXY válido`: es la
prueba, y está bien que la corte.

Si querés probar desde otro contenedor (por ejemplo con `curl` o `nmap`), uno temporal en la
misma red de salida:

```sh
sudo docker run --rm --network truco-playit_playit-salida --dns 1.1.1.1 busybox:1.36 \
  sh -c 'nc -z -w 3 IP_DEL_LAB 22 && echo LLEGA || echo bloqueado'
```

## 7. El túnel en el panel de playit

1. *Tunnels → Add tunnel*, tipo **TCP**, en el agente nuevo.
2. Destino (*Local address*) `truco`, puerto `4747`. Nada más: un solo túnel.
3. **Proxy Protocol: activado** (v1 o v2, los dos andan). Sin esto, el servidor corta todas
   las conexiones del túnel.
4. playit te da una dirección pública (`algo.playit.gg:puerto` o `IP:puerto`). Esa es la que
   se escribe en el juego, en *4 Buscar un servidor*.

Probala vos primero desde otra red (por ejemplo el teléfono como hotspot):
`python3 truco.py --servidor algo.playit.gg:PUERTO`, crear una sala, y mirar en
`sudo docker compose -f compose.playit.yaml logs truco` que la sala figure con **tu** IP
pública y no con 172.30.98.10.

## 8. Desde afuera: la casa no muestra puertos nuevos

Desde una red que no sea la de casa (los datos del teléfono, otra casa), escaneá la IP
pública de la casa y compará con lo que anotaste en el paso 0. Por ejemplo, con
`nmap -Pn --top-ports 1000 IP_PUBLICA_DE_LA_CASA`. No tiene que aparecer nada nuevo: el
túnel sale de adentro hacia playit, y no se abre ningún puerto en el router.

## Cortar rápido

```sh
cd /opt/services/truco/truco-terminal
sudo docker compose -f compose.playit.yaml stop playit     # nadie entra más; truco sigue
sudo docker compose -f compose.playit.yaml down            # apaga todo
```

También se puede pausar o borrar el túnel desde el panel de playit. Si sospechás que la
clave se filtró, borrá el agente en el panel (la clave deja de valer) y reclamá otro (paso 2).

## Qué mirar de vez en cuando

- `sudo docker compose -f compose.playit.yaml logs --since 24h truco`: salas creadas (con la
  IP real), `muchos_intentos` o `sin encabezado PROXY`.
- `sudo docker compose -f compose.playit.yaml ps`: los dos en `Up`, el truco `healthy`.
