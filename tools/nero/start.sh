#!/bin/bash
# Program ruchu dla operatora. Nie uruchamia ani nie zatrzymuje uslug.
set -eo pipefail
source "$(dirname "$(readlink -f "$0")")/srodowisko.sh"
exec python3 -B "$T/nero_ruch.py" "$@"
