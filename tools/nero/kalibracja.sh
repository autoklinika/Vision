#!/bin/bash
# Kalibracja i dojazd nad cel (kalibracja.sh cel ...). Kamera Luxonis dziala w osobnej domenie ROS.
set -eo pipefail
source "$(dirname "$(readlink -f "$0")")/srodowisko.sh"
P=kalibracja.py
[ "$1" != cel ] || { P=cel.py; shift; }
case "$1" in luxonis|znajdz) export ROS_DOMAIN_ID=186 ;; esac
exec python3 -Bu "$T/$P" "$@"
