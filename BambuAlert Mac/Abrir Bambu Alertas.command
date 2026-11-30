#!/bin/sh

[ "$(/usr/bin/uname -s)" = "Darwin" ] || exit 1
app_dir=$(CDPATH= cd -- "$(/usr/bin/dirname -- "$0")" && pwd) || exit 1
umask 077
for candidate in \
    "/Library/Frameworks/Python.framework/Versions/Current/bin/python3" \
    "/Library/Frameworks/Python.framework/Versions/3.15/bin/python3" \
    "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3" \
    "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3" \
    "/opt/homebrew/bin/python3" "/usr/local/bin/python3"
do
    if "$candidate" -I -B "$app_dir/secure_launch.py" --check >/dev/null 2>&1; then
        exec "$candidate" -I -B "$app_dir/secure_launch.py"
    fi
done
printf '\nInstale uma versão atualizada do Python com Tk em python.org.\n' >&2
printf 'Mínimos aceitos: 3.13.18, 3.14.10 ou 3.15.1 nas respectivas séries.\n' >&2
if [ -t 0 ]; then
    printf 'Pressione Return para fechar. '
    read -r unused
fi
exit 1
