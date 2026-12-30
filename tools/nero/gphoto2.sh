#!/bin/bash
# gphoto2 z katalogu narzedzi projektu, bez instalacji systemowej
R=/srv/vision-data/tools/sony-a6100-verify/root
export LD_LIBRARY_PATH=$R/usr/lib/aarch64-linux-gnu LANG=C
exec $R/usr/bin/gphoto2 "$@"
