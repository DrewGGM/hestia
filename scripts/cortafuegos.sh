#!/bin/sh
# Hestia · cierra el host a las redes de Docker del agente, las lectoras y el MCP de Google (ADR-0018).
# En Linux, un contenedor llega al host por la IP del bridge de su red, también desde una red interna, y
# con ella a todo lo que escucha en todas sus interfaces: SSH, Home Assistant con el profile home. Este
# script rechaza lo que entra al host por los bridges de las redes sandbox, lectora, personal y google
# (salvo las respuestas a conexiones del propio host). No toca la salida a Internet ni el tráfico entre
# contenedores. El gateway sale por la red default (gw_priority en docker-compose.yml) y sigue llegando
# a Home Assistant.
#
# Uso, con la pila arriba:  sudo ./scripts/cortafuegos.sh [proyecto de compose, por omisión hestia]
# Las reglas van en la cadena HESTIA-<proyecto> y el script las rehace cada vez. No sobreviven a un
# reinicio del host ni siguen a una red recreada (docker compose down): vuelve a correrlo, o déjalo en
# el servicio de systemd de docs/02-instalacion.md.
set -eu

proyecto=${1:-hestia}
cadena=HESTIA-$proyecto
[ "${#cadena}" -le 28 ] || { echo "El nombre del proyecto es muy largo para una cadena de iptables (28 caracteres)"; exit 1; }
[ "$(id -u)" = 0 ] || { echo "Corre como root: sudo $0 $proyecto"; exit 1; }
command -v iptables >/dev/null || { echo "Falta iptables (o iptables-nft)"; exit 1; }

preparar() {  # $1: iptables o ip6tables
  "$1" -N "$cadena" 2>/dev/null || "$1" -F "$cadena"
  "$1" -C INPUT -j "$cadena" 2>/dev/null || "$1" -I INPUT 1 -j "$cadena"
}
cerrar() {  # $1: iptables o ip6tables, $2: interfaz del bridge
  if [ "$1" = ip6tables ]; then  # el descubrimiento de vecinos no es ESTABLISHED: sin esto, la red pierde IPv6
    for tipo in 133 134 135 136; do  # nf_tables no acepta un rango de tipos
      ip6tables -A "$cadena" -i "$2" -p ipv6-icmp -m icmp6 --icmpv6-type "$tipo" -j RETURN
    done
  fi
  "$1" -A "$cadena" -i "$2" -m conntrack ! --ctstate ESTABLISHED,RELATED -j REJECT
}
v6=""
if command -v ip6tables >/dev/null && ip6tables -L INPUT -n >/dev/null 2>&1; then
  v6=si
fi

# Primero se buscan todas las interfaces: si falta una red o una interfaz, la cadena que ya había sigue entera.
# google solo existe con el profile workspace.
interfaces=""
for red in sandbox lectora personal google; do
  if ! id=$(docker network inspect -f '{{.Id}}' "${proyecto}_$red" 2>/dev/null); then
    [ "$red" = google ] && continue
    echo "No existe la red ${proyecto}_$red: ¿la pila está arriba?"
    exit 1
  fi
  # Docker nombra el bridge br-<12 primeros caracteres del id>, salvo que la red elija otro nombre.
  interfaz=$(docker network inspect -f '{{with index .Options "com.docker.network.bridge.name"}}{{.}}{{end}}' "$id")
  [ -n "$interfaz" ] || interfaz=br-$(printf %.12s "$id")
  [ -e "/sys/class/net/$interfaz" ] || { echo "No encuentro la interfaz $interfaz de ${proyecto}_$red"; exit 1; }
  if [ "$(docker network inspect -f '{{.EnableIPv6}}' "$id")" = true ] && [ -z "$v6" ]; then
    echo "La red ${proyecto}_$red tiene IPv6 y no hay ip6tables"
    exit 1
  fi
  interfaces="$interfaces $red:$interfaz"
done

preparar iptables
[ -z "$v6" ] || preparar ip6tables
for par in $interfaces; do
  cerrar iptables "${par#*:}"
  [ -z "$v6" ] || cerrar ip6tables "${par#*:}"
  echo "  ${par%%:*} (${par#*:}) ya no abre conexiones al host"
done
