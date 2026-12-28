#!/bin/bash
# Installe ou met à jour MacDiskCleaner sur un Mac, sans mot de passe administrateur :
#   curl -fsSL https://raw.githubusercontent.com/ODJAPO/mac-disk-cleaner/main/installer.sh | bash
set -euo pipefail

principal() {
  local depot=${MDC_ARCHIVE:-https://github.com/ODJAPO/mac-disk-cleaner/archive/refs/heads/main.tar.gz}
  local dossier="$HOME/Applications/MacDiskCleaner" icone="$HOME/Applications/MacDiskCleaner.app"
  [ "$(uname)" = Darwin ] || { echo "Cet installeur est pour Mac. Pour un serveur : docs/SERVEUR.md"; exit 1; }

  local travail; travail=$(mktemp -d)
  # shellcheck disable=SC2064
  trap "rm -rf '$travail'" EXIT
  echo "Téléchargement…"
  curl -fsSL "$depot" | tar -xz -C "$travail" --strip-components 1
  [ -f "$travail/macdiskcleaner/__main__.py" ] || { echo "Archive incomplète : rien n'a changé."; exit 1; }
  chmod +x "$travail/MacDiskCleaner.command"

  mkdir -p "$HOME/Applications"
  rm -rf "$dossier"
  mkdir "$dossier"
  cp -R "$travail/macdiskcleaner" "$travail/MacDiskCleaner.command" "$travail/README.md" "$travail/LICENSE" "$dossier/"

  # Petite application qui ouvre le lanceur : on la trouve avec Spotlight ou dans le Launchpad.
  rm -rf "$icone"
  osacompile -o "$icone" \
    -e 'set lanceur to POSIX path of (path to home folder) & "Applications/MacDiskCleaner/MacDiskCleaner.command"' \
    -e 'do shell script "/usr/bin/open -a Terminal " & quoted form of lanceur'

  echo "C'est installé : $icone"
  [ "${MDC_SANS_OUVRIR:-}" = 1 ] || open "$icone"
}

# Tout est dans une fonction : un téléchargement coupé en route n'exécute rien.
principal
