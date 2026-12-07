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

docker inspect "$C" >/dev/null 2>&1 || { echo "No está el contenedor $C (¿up -d?)"; exit 2; }

for p in 22 9090 8000 80 443; do no_debe "$LAB" "$p"; done
no_debe 172.30.99.1 22              # el equipo visto desde la red de playit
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
    echo "ojo   playit no sale a internet: revisá DNS (1.1.1.1) y las reglas"
fi

echo "--- puertos publicados por truco en el equipo (tiene que estar vacío):"
docker port truco-servidor
echo "--- DOCKER-USER:"
iptables -S DOCKER-USER 2>/dev/null || echo "(correlo con sudo para ver las reglas)"
[ "$mal" -eq 0 ] && echo "TODO BIEN" || echo "HAY PROBLEMAS: no publiques el túnel"
exit "$mal"
