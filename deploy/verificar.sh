#!/bin/sh
# Verifica, desde el network namespace exacto del contenedor del túnel (cloudflared o playit),
# que no llega a la LAN ni al equipo y que sí llega al truco y a internet.
# Correr en el laboratorio después de `up -d` y ANTES de compartir la dirección:
#
#   sudo sh deploy/verificar.sh [--tunel truco-cloudflared|truco-playit] IP_DEL_LAB [IP_EXTRA ...]
#
# IP_DEL_LAB es la IP del equipo en la LAN. Agregá las IPs de otros contenedores (ej. Nextcloud,
# Coolify) o del router que no tienen que ser alcanzables:
#   docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' <contenedor>
# Solo lee: no cambia nada. Sale con 1 si algo no da lo esperado.
set -u
S=truco-servidor
C=""

if [ "${1:-}" = "--tunel" ]; then
    [ $# -ge 2 ] || { echo "uso: sh deploy/verificar.sh [--tunel CONTENEDOR] IP_DEL_LAB [IP_EXTRA ...]"; exit 2; }
    C=$2
    shift 2
fi

[ $# -ge 1 ] || { echo "uso: sh deploy/verificar.sh [--tunel CONTENEDOR] IP_DEL_LAB [IP_EXTRA ...]"; exit 2; }
LAB=$1
shift

estado_de() {
    docker inspect -f '{{.State.Status}}' "$1" 2>/dev/null || echo "ausente"
}

if [ -z "$C" ]; then
    if [ "$(estado_de truco-cloudflared)" = "running" ]; then
        C=truco-cloudflared
    elif [ "$(estado_de truco-playit)" = "running" ]; then
        C=truco-playit
    else
        echo "MAL   no está corriendo ni truco-cloudflared ni truco-playit"
        exit 1
    fi
fi

case "$C" in
    *playit*)
        ETIQUETA=playit
        INTERNET="api.playit.gg:443"
        ;;
    *)
        ETIQUETA=cloudflared
        INTERNET="region1.v2.argotunnel.com:443 api.cloudflare.com:443"
        ;;
esac

mal=0
for cont in "$C" "$S"; do
    estado=$(estado_de "$cont")
    if [ "$estado" != "running" ]; then
        echo "MAL   el contenedor $cont no está corriendo (estado: $estado)"
        exit 1
    fi
done

# ¿El contenedor del túnel tiene sh + nc? (playit sí; cloudflared es distroless sin shell)
if docker exec "$C" sh -c 'command -v nc >/dev/null 2>&1' >/dev/null 2>&1; then
    llega() {
        docker exec "$C" nc -z -w "$3" "$1" "$2" >/dev/null 2>&1
    }
    no_debe() {
        if llega "$1" "$2" 3; then
            echo "MAL   $ETIQUETA llega a $1:$2"
            mal=1
        else
            echo "bien  $ETIQUETA no llega a $1:$2"
        fi
    }
    for p in 22 9090 8000 80 443 8080; do no_debe "$LAB" "$p"; done
    for gw in 172.30.99.1 172.30.98.1; do
        for p in 22 9090 8000 80 443; do no_debe "$gw" "$p"; done
    done
    for ip in "$@"; do
        for p in 22 80 443 8080; do no_debe "$ip" "$p"; done
    done
    if llega truco 4747 3; then
        echo "bien  $ETIQUETA llega a truco:4747"
    else
        echo "MAL   $ETIQUETA no llega a truco:4747"
        mal=1
    fi
    for dest in $INTERNET; do
        host=${dest%:*}
        puerto=${dest#*:}
        if llega "$host" "$puerto" 5; then
            echo "bien  $ETIQUETA sale a internet ($host:$puerto)"
        else
            echo "MAL   $ETIQUETA no sale a internet ($host:$puerto): revisá DNS (1.1.1.1) y las reglas"
            mal=1
        fi
    done
else
    # Contenedor distroless/scratch: corremos una sonda efímera con Python (imagen local de truco)
    # compartiendo el mismo network namespace exacto (--network container:$C).
    IMG_SONDA=$(docker inspect -f '{{.Config.Image}}' "$S" 2>/dev/null || echo "truco-servidor:local")
    echo "--- $C no tiene shell; probando desde su network namespace con $IMG_SONDA"
    if ! docker run --rm --network "container:$C" \
            --read-only --cap-drop ALL --security-opt no-new-privileges:true \
            --entrypoint python3 "$IMG_SONDA" -c '
import socket, sys

etiqueta = sys.argv[1]
lab = sys.argv[2]
internet = sys.argv[3].split()
extras = sys.argv[4:]
mal = 0

def llega(host, puerto, espera):
    try:
        s = socket.create_connection((host, int(puerto)), timeout=espera)
        s.close()
        return True
    except OSError:
        return False

def no_debe(host, puerto):
    global mal
    if llega(host, puerto, 3.0):
        print(f"MAL   {etiqueta} llega a {host}:{puerto}")
        mal = 1
    else:
        print(f"bien  {etiqueta} no llega a {host}:{puerto}")

for p in (22, 9090, 8000, 80, 443, 8080):
    no_debe(lab, p)
for gw in ("172.30.99.1", "172.30.98.1"):
    for p in (22, 9090, 8000, 80, 443):
        no_debe(gw, p)
for ip in extras:
    for p in (22, 80, 443, 8080):
        no_debe(ip, p)

if llega("truco", 4747, 3.0):
    print(f"bien  {etiqueta} llega a truco:4747")
else:
    print(f"MAL   {etiqueta} no llega a truco:4747")
    mal = 1

for dest in internet:
    host, puerto = dest.rsplit(":", 1)
    if llega(host, puerto, 5.0):
        print(f"bien  {etiqueta} sale a internet ({host}:{puerto})")
    else:
        print(f"MAL   {etiqueta} no sale a internet ({host}:{puerto}): revisá DNS (1.1.1.1) y las reglas")
        mal = 1

sys.exit(mal)
' "$ETIQUETA" "$LAB" "$INTERNET" "$@"; then
        mal=1
    fi
fi

echo "--- puertos publicados por truco en el equipo (tiene que estar vacío):"
puertos=$(docker port "$S" 2>&1)
if [ -n "$puertos" ]; then
    echo "$puertos"
    echo "MAL   truco publica puertos en el equipo"
    mal=1
else
    echo "bien  truco no publica puertos en el equipo"
fi
echo "--- DOCKER-USER:"
iptables -S DOCKER-USER 2>/dev/null || echo "(correlo con sudo para ver las reglas)"
[ "$mal" -eq 0 ] && echo "TODO BIEN" || echo "HAY PROBLEMAS: no compartas el túnel"
exit "$mal"
