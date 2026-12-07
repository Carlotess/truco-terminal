# Truco en internet con Cloudflare Tunnel (wss:// con TLS)

Pasos para levantar el servidor dedicado en internet gratis ($0, sin dominio propio ni abrir
puertos en el router) con **Cloudflare Quick Tunnel** y WebSockets cifrados (`wss://`).
No usa ningún panel de despliegue, ni redes de otros stacks, ni un reverse proxy existente: corre
con `docker compose` a mano en `/opt/services/truco`.

Cómo queda:

```
jugador ──wss:// (TLS)──▶ Cloudflare ──túnel HTTP/2──▶ cloudflared ──truco-interna──▶ truco:4747
                                                       (172.30.99.0/24: solo internet) (sin puertos)
```

- **TLS real de punta a punta hasta Cloudflare:** los jugadores se conectan por `wss://`
  (puerto 443) verificando certificado y nombre de host. No hace falta abrir ningún puerto en
  el router ni pagar por el túnel.
- `truco` no publica ningún puerto en el equipo. Solo lo alcanza `cloudflared`, por la red
  `truco-interna` (`internal: true`, sin salida).
- `cloudflared` corre en una imagen oficial distroless (sin shell, usuario sin privilegios),
  solo lectura y sin capabilities, saliendo a internet por `cloudflared-salida`
  (`172.30.99.0/24`, sobre TCP 443 con `--protocol http2`). Las reglas de firewall le cortan
  el paso a la LAN, las redes privadas y el propio equipo.
- Cloudflare agrega a cada conexión la cabecera `CF-Connecting-IP` con la IP real del jugador.
  `truco` exige WebSocket y una única `CF-Connecting-IP` válida a todo lo que viene de
  `172.30.98.10` (`TRUCO_CF_DE`), e ignora esa cabecera si viniera de cualquier otro lado.

En los comandos, `IP_DEL_LAB` es la IP del equipo en la LAN (por ejemplo `192.168.1.50`).

## 0. Qué saber sobre Quick Tunnel

- **URL efímera:** en modo Quick Tunnel (`*.trycloudflare.com`), **cada reinicio de
  `cloudflared` o del equipo genera una URL nueva** (`https://<palabras>.trycloudflare.com`).
  Cuando reiniciés, sacá la URL nueva de los logs y pasásela a los jugadores.
- **Sin secretos ni cuenta:** Quick Tunnel no necesita token ni cuenta de Cloudflare.
- **Si en el futuro querés una URL fija:** podés usar un *Named Tunnel* con dominio propio
  (ver sección al final).

## 1. Carpeta y código

```sh
sudo install -d -m 755 /opt/services/truco
cd /opt/services/truco
sudo git clone --branch online --single-branch https://github.com/Carlotess/truco-terminal.git
cd /opt/services/truco/truco-terminal
git log --oneline -1          # anotá el commit que vas a correr
```

Si ya tenías el repo clonado ahí, actualizalo con:

```sh
cd /opt/services/truco/truco-terminal
sudo git pull origin online
```

## 2. Firewall: `cloudflared` sin acceso a la LAN ni al equipo

Primero respaldá y revisá qué reglas hay en `DOCKER-USER`:

```sh
sudo cp -a /etc/ufw/after.rules /etc/ufw/after.rules.antes-truco
sudo iptables -S DOCKER-USER
sudo grep -n DOCKER-USER /etc/ufw/after.rules
```

### Caso A: `DOCKER-USER` está vacía (solo `-N DOCKER-USER` y `-A DOCKER-USER -j RETURN`)

Podés agregar el bloque del repo directamente al final de `/etc/ufw/after.rules`:

```sh
cd /opt/services/truco/truco-terminal
cat deploy/ufw-docker-user.rules          # revisalo
sudo sh -c 'cat deploy/ufw-docker-user.rules >> /etc/ufw/after.rules'
sudo ufw reload
sudo iptables -S DOCKER-USER
```

### Caso B: `/etc/ufw/after.rules` ya tiene reglas previas en `DOCKER-USER`

Si ya existía un bloque `DOCKER-USER` (por ejemplo `ufw-docker` con una regla como
`-A DOCKER-USER ! -i <interfaz> -j RETURN`), **no borres ni dupliques el bloque `*filter`**.
Editá `/etc/ufw/after.rules` e insertá estas reglas **después** de la regla
`RELATED,ESTABLISHED` y **antes** de cualquier `-j RETURN` previo:

```
-A DOCKER-USER -s 172.30.99.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
-A DOCKER-USER -s 172.30.99.0/24 -d 10.0.0.0/8 -j DROP
-A DOCKER-USER -s 172.30.99.0/24 -d 172.16.0.0/12 -j DROP
-A DOCKER-USER -s 172.30.99.0/24 -d 192.168.0.0/16 -j DROP
-A DOCKER-USER -s 172.30.99.0/24 -d 169.254.0.0/16 -j DROP
-A DOCKER-USER -s 172.30.99.0/24 -d 100.64.0.0/10 -j DROP
```

Después recargá y confirmá el orden:

```sh
sudo ufw reload
sudo iptables -S DOCKER-USER
```

Las 5 reglas `DROP` de `172.30.99.0/24` tienen que quedar **arriba** de cualquier `RETURN`
genérico (`! -i <iface>` o `-A DOCKER-USER -j RETURN`), y debajo de `ESTABLISHED,RELATED`.

### Reglas UFW `INPUT` (para bloquear el propio equipo)

`DOCKER-USER` filtra lo que pasa *a través* del equipo (LAN y otros contenedores). Para cerrar
el acceso al equipo mismo (SSH, panel de administración del servidor u otros servicios locales)
desde ambas subredes del truco, insertá las dos reglas al principio de `INPUT` (antes de cualquier
`allow 22` o `allow 9090`):

```sh
sudo ufw insert 1 deny in from 172.30.99.0/24
sudo ufw insert 1 deny in from 172.30.98.0/24
sudo ufw status numbered | head
```

Aunque `truco-interna` (`172.30.98.0/24`) tiene `internal: true`, Docker le asigna
`172.30.98.1` al puente del equipo y el tráfico hacia esa IP entra por `INPUT`. Esta regla
cierra los puertos del equipo desde `truco-interna` sin afectar `cloudflared` ↔ `truco` ni el
DNS embebido `127.0.0.11`.

### Deshacer el firewall

```sh
sudo cp -a /etc/ufw/after.rules.antes-truco /etc/ufw/after.rules
sudo ufw delete deny in from 172.30.99.0/24
sudo ufw delete deny in from 172.30.98.0/24
sudo ufw reload
# solo si DOCKER-USER estaba vacía antes de empezar:
sudo iptables -F DOCKER-USER && sudo iptables -A DOCKER-USER -j RETURN
```

## 3. Levantarlo

Asegurate de que no esté levantado `compose.yaml` ni `compose.playit.yaml` al mismo tiempo
(comparten el nombre de contenedor `truco-servidor` y la subred `172.30.98.0/24`):

```sh
cd /opt/services/truco/truco-terminal
sudo docker compose -f compose.cloudflare.yaml up -d --build
sudo docker compose -f compose.cloudflare.yaml ps       # truco: healthy · cloudflared: Up
sudo docker port truco-servidor                         # vacío: no publica nada
```

## 4. Verificar ANTES de compartir la URL

Buscá las IPs de otros contenedores del servidor (servicios que corran en otras redes de Docker)
y corré `deploy/verificar.sh`:

```sh
sudo docker inspect -f '{{.Name}} {{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' $(sudo docker ps -q)
sudo sh deploy/verificar.sh IP_DEL_LAB IP_DE_OTRO_CONTENEDOR
```

Como `cloudflare/cloudflared` es distroless (no trae `sh` ni `nc`), el script lanza un
contenedor temporal con la imagen local de `truco` compartiendo el **mismo network namespace
exacto** de `truco-cloudflared` (`--network container:truco-cloudflared`).

Tiene que terminar en **`TODO BIEN`**:

- `cloudflared` **no** llega a `IP_DEL_LAB` (`22`, `9090`, `8000`, `80`, `443`, `8080`), ni a
  las puertas de enlace `172.30.99.1` y `172.30.98.1`, ni a los otros contenedores ni al
  router (si pasaste su IP);
- **sí** llega a `truco:4747` y a internet (`region1.v2.argotunnel.com:443` y
  `api.cloudflare.com:443`);
- `truco-servidor` no publica ningún puerto en el equipo.

Esa prueba deja en los logs de `truco` un aviso `sin WebSocket/CF-Connecting-IP válido`: es la
conexión de prueba de `verificar.sh` y está bien que la corte.

## 5. Obtener la URL actual y probar desde otra red

Comando de una línea para imprimir la URL actual del Quick Tunnel:

```sh
sudo docker compose -f compose.cloudflare.yaml logs cloudflared 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -n 1
```

Antes de pasarla, probala vos desde otra red (por ejemplo el teléfono como hotspot):

1. En el juego: **4 Buscar un servidor** y pegá la URL tal cual
   (`https://<palabras>.trycloudflare.com`, o sin `https://`: el juego la normaliza a `wss://`).
   También podés lanzarlo directo:
   `python3 truco.py --servidor https://<palabras>.trycloudflare.com`
2. Creá una sala con **C**.
3. En el servidor, revisá los logs de `truco`:
   ```sh
   sudo docker compose -f compose.cloudflare.yaml logs --tail 20 truco
   ```
   Confirmá que la sala figure creada con **tu IP pública** (la del teléfono/otra red) y **no**
   con `172.30.98.10`.

## Cortar rápido

```sh
cd /opt/services/truco/truco-terminal
sudo docker compose -f compose.cloudflare.yaml stop cloudflared   # nadie entra más; truco sigue
sudo docker compose -f compose.cloudflare.yaml down               # apaga todo y borra las redes
```

## Si en el futuro usás un dominio propio (Named Tunnel)

Con un dominio en Cloudflare (plan gratuito), podés crear un *Named Tunnel* en Zero Trust
apuntando el subdominio (por ejemplo `truco.tudominio.com`) al servicio `http://truco:4747`, y
reemplazar el comando de `cloudflared` por `tunnel --no-autoupdate --protocol http2 run`
leyendo el token desde un archivo con permisos `600` (o secret de Docker) fuera del repo. Así
la URL queda fija entre reinicios y el resto del aislamiento y del servidor (`TRUCO_CF_DE`)
funciona exactamente igual.

## Qué mirar de vez en cuando

- `sudo docker compose -f compose.cloudflare.yaml logs --since 24h truco`: salas creadas (con
  la IP real), `muchos_intentos` o `sin WebSocket/CF-Connecting-IP válido`.
- `sudo docker compose -f compose.cloudflare.yaml ps`: `truco-servidor` `healthy` y
  `truco-cloudflared` `Up`.
