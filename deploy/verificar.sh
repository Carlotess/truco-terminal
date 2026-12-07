#!/bin/sh
# Verifica, desde adentro del contenedor de playit, que no llega a la LAN ni al equipo y
# que sí llega al truco. Correr en el laboratorio después de `up -d` y ANTES de crear el
# túnel o de pasarle la dirección a nadie:
#
#   sudo sh deploy/verificar.sh IP_DEL_LAB [IP_DE_OTRO_CONTENEDOR ...]
#
# IP_DEL_LAB es la IP del equipo en la LAN. Agregá las IPs de contenedores que no tienen que
# ser alcanzables (por ejemplo la de Nextcloud):
#   docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' <contenedor>
# Solo lee: no cambia nada. Sale con 1 si algo no da lo esperado.
set -u
C=truco-playit
S=truco-servidor
[ $# -ge 1 ] || { echo "uso: sh deploy/verificar.sh IP_DEL_LAB [IP_CONTENEDOR ...]"; exit 2; }
LAB=$1
shift
mal=0

llega() {   # llega HOST PUERTO -> 0 si conecta (busybox nc del agente de playit)
    docker exec "$C" nc -z -w 3 "$1" "$2" >/dev/null 2>&1
}

no_debe() {
    if llega "$1" "$2"; then
        echo "MAL   playit llega a $1:$2"
        mal=1
    else
        echo "bien  playit no llega a $1:$2"
    fi
}

for cont in "$C" "$S"; do
    estado=$(docker inspect -f '{{.State.Status}}' "$cont" 2>/dev/null || echo "ausente")
    if [ "$estado" != "running" ]; then
        echo "MAL   el contenedor $cont no está corriendo (estado: $estado)"
        exit 1
    fi
done

for p in 22 9090 8000 80 443; do no_debe "$LAB" "$p"; done
for gw in 172.30.99.1 172.30.98.1; do
    for p in 22 9090 8000 80 443; do no_debe "$gw" "$p"; done
done
for ip in "$@"; do
    for p in 80 443 8080; do no_debe "$ip" "$p"; done
done

if llega truco 4747; then
    echo "bien  playit llega a truco:4747"
else
    echo "MAL   playit no llega a truco:4747"
    mal=1
fi
if docker exec "$C" nc -z -w 5 api.playit.gg 443 >/dev/null 2>&1; then
    echo "bien  playit sale a internet (api.playit.gg:443)"
else
    echo "MAL   playit no sale a internet (api.playit.gg:443): revisá DNS (1.1.1.1) y las reglas"
    mal=1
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
[ "$mal" -eq 0 ] && echo "TODO BIEN" || echo "HAY PROBLEMAS: no publiques el túnel"
exit "$mal"
