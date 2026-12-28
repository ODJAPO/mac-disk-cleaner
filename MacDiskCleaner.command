#!/bin/bash
# Double-cliquer pour lancer MacDiskCleaner.
cd "$(dirname "$0")" || exit 1

convient() { "$1" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; }

for python in /opt/homebrew/bin/python3 /usr/local/bin/python3 \
              /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/bin/python3; do
  [ -x "$python" ] || continue
  # Sans les outils Apple, /usr/bin/python3 n'est qu'une coquille qui ouvre une fenêtre d'installation.
  if [ "$python" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
  if convient "$python"; then exec "$python" -m macdiskcleaner; fi
done

echo "Il manque Python 3 (version 3.8 ou plus récente)."
echo "Installe-le depuis https://www.python.org/downloads/macos/ puis relance MacDiskCleaner."
read -r -p "Appuie sur Entrée pour fermer. " _
