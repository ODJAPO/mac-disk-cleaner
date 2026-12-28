#!/bin/bash
# Installe ou met à jour MacDiskCleaner sur un Mac, sans mot de passe administrateur :
#   curl -fsSL https://raw.githubusercontent.com/ODJAPO/mac-disk-cleaner/main/installer.sh | bash
set -euo pipefail

principal() {
  local depot=${MDC_ARCHIVE:-https://github.com/ODJAPO/mac-disk-cleaner/archive/refs/heads/main.tar.gz}
  [ "$(uname)" = Darwin ] || { echo "Cet installeur est pour Mac. Pour un serveur : docs/SERVEUR.md"; exit 1; }

  # Premier emplacement où ce compte peut écrire : ~/Applications appartient parfois à l'administrateur.
  local base="" essai
  mkdir -p "$HOME/Applications" 2>/dev/null || true
  for essai in "$HOME/Applications" "${MDC_APPLICATIONS:-/Applications}" "$HOME"; do
    # Essai réel : les droits affichés ne suffisent pas, macOS peut refuser quand même.
    if mkdir "$essai/.mdc-essai-$$" 2>/dev/null; then
      rmdir "$essai/.mdc-essai-$$"
      # Une installation précédente faite par un autre compte ne pourrait pas être remplacée.
      if [ ! -e "$essai/MacDiskCleaner" ] || [ -w "$essai/MacDiskCleaner" ]; then base=$essai; break; fi
    fi
  done
  [ -n "$base" ] || { echo "Aucun dossier où installer : rien n'a changé."; exit 1; }
  local dossier="$base/MacDiskCleaner" icone="$base/MacDiskCleaner.app"

  local travail; travail=$(mktemp -d)
  # shellcheck disable=SC2064
  trap "rm -rf '$travail'" EXIT
  echo "Installation dans $base"
  echo "Téléchargement…"
  curl -fsSL "$depot" | tar -xz -C "$travail" --strip-components 1
  [ -f "$travail/macdiskcleaner/__main__.py" ] || { echo "Archive incomplète : rien n'a changé."; exit 1; }
  chmod +x "$travail/MacDiskCleaner.command"

  rm -rf "$dossier"
  mkdir "$dossier"
  cp -R "$travail/macdiskcleaner" "$travail/MacDiskCleaner.command" "$travail/README.md" "$travail/LICENSE" "$dossier/"

  # Petite application qui ouvre le lanceur : on la trouve avec Spotlight ou dans le Launchpad.
  rm -rf "$icone"
  osacompile -o "$icone" \
    -e "set lanceur to \"$dossier/MacDiskCleaner.command\"" \
    -e 'do shell script "/usr/bin/open -a Terminal " & quoted form of lanceur'

  echo "C'est installé : $icone"
  [ "${MDC_SANS_OUVRIR:-}" = 1 ] || open "$icone"
}

# Tout est dans une fonction : un téléchargement coupé en route n'exécute rien.
principal
