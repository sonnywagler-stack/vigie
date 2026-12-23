#!/bin/bash
# Installe Vigie pour l'utilisateur en cours, sans droits administrateur.
set -euo pipefail

[ "$(uname)" = "Darwin" ] || { echo "Vigie fonctionne uniquement sur macOS."; exit 1; }
SOURCE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/Library/Application Support/Vigie"
APP="$HOME/Applications/Vigie.app"

# Tout est préparé dans des dossiers « .nouveau », puis échangé d'un coup à la
# fin : si une étape échoue, la version déjà installée reste intacte.
NOUV_APP="$DEST/app.nouveau"
NOUV_VENV="$DEST/venv.nouveau"
NOUV_BUNDLE="$DEST/bundle.nouveau/Vigie.app"
mkdir -p "$DEST" "$HOME/Applications"
rm -rf "$NOUV_APP" "$NOUV_VENV" "$DEST/bundle.nouveau"
trap 'rm -rf "$NOUV_APP" "$NOUV_VENV" "$DEST/bundle.nouveau"' EXIT

echo "1/3  Copie de Vigie"
mkdir "$NOUV_APP"
cp -R "$SOURCE/vigie" "$NOUV_APP/vigie"
cp "$SOURCE/requirements.txt" "$NOUV_APP/"
cat > "$NOUV_APP/lancer.py" <<'PYTHON'
from vigie.app import main

main()
PYTHON
xattr -dr com.apple.quarantine "$NOUV_APP" 2>/dev/null || true

# Les composants déjà installés resservent tant que leur liste n'a pas changé.
if [ -z "${VIGIE_PYTHON:-}" ] && cmp -s "$SOURCE/requirements.txt" "$DEST/app/requirements.txt" &&
   "$DEST/venv/bin/python" -c 'import webview, psutil, AppKit, WebKit' 2>/dev/null; then
  echo "2/3  Composants déjà à jour"
  VENV="$DEST/venv"
else
  # /usr/bin/python3 n'existe vraiment qu'avec les outils en ligne de commande d'Apple.
  candidats=(/opt/homebrew/bin/python3 /usr/local/bin/python3
             /Library/Frameworks/Python.framework/Versions/Current/bin/python3)
  xcode-select -p >/dev/null 2>&1 && candidats=(/usr/bin/python3 "${candidats[@]}")
  [ -n "${VIGIE_PYTHON:-}" ] && candidats=("$VIGIE_PYTHON")  # pour imposer une version
  PY=""
  for p in "${candidats[@]}"; do
    if [ -x "$p" ] && "$p" -c 'import sys, venv, ensurepip; sys.exit(not (3, 9) <= sys.version_info[:2] <= (3, 15))' 2>/dev/null; then
      PY="$p"; break
    fi
  done
  if [ -z "$PY" ]; then
    echo "Il manque Python. Une fenêtre d'Apple va proposer de l'installer."
    echo "Quand elle a terminé, relancez cette commande."
    xcode-select --install 2>/dev/null || true
    exit 1
  fi
  echo "2/3  Installation des composants (environ une minute)"
  "$PY" -m venv "$NOUV_VENV"
  "$NOUV_VENV/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade pip
  "$NOUV_VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r "$NOUV_APP/requirements.txt"
  VENV="$NOUV_VENV"
fi

echo "3/3  Création de l'application"
mkdir -p "$NOUV_BUNDLE/Contents/MacOS" "$NOUV_BUNDLE/Contents/Resources"
sips -s format icns "$NOUV_APP/vigie/ui/icone.png" --out "$NOUV_BUNDLE/Contents/Resources/Vigie.icns" >/dev/null 2>&1 || true
cat > "$NOUV_BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Vigie</string>
  <key>CFBundleIdentifier</key><string>fr.vigie.app</string>
  <key>CFBundleExecutable</key><string>Vigie</string>
  <key>CFBundleIconFile</key><string>Vigie</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppleEventsUsageDescription</key><string>Vigie demande au Finder de vider la corbeille.</string>
  <key>NSDesktopFolderUsageDescription</key><string>Vigie mesure la taille de ce dossier.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Vigie mesure la taille de ce dossier.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Vigie mesure la taille de ce dossier.</string>
</dict></plist>
PLIST
PYLIB="$("$VENV/bin/python" -c 'import os, sys, sysconfig
print(os.path.join(os.path.realpath(sys.base_prefix), sysconfig.get_config_var("PYTHONFRAMEWORK") or "absent"))')"
if [ -f "$PYLIB" ] && xcode-select -p >/dev/null 2>&1 &&
   cc -O1 -mmacosx-version-min=12.0 -DPYLIB="\"$PYLIB\"" -o "$NOUV_BUNDLE/Contents/MacOS/Vigie" "$SOURCE/lanceur.c"; then
  :
else
  echo "     (lanceur simplifié : le résumé peut manquer dans la barre des menus)"
  cat > "$NOUV_BUNDLE/Contents/MacOS/Vigie" <<'LANCEUR'
#!/bin/bash
D="$HOME/Library/Application Support/Vigie"
exec "$D/venv/bin/python" "$D/app/lancer.py" "$@" >"$D/journal.txt" 2>&1
LANCEUR
fi
chmod +x "$NOUV_BUNDLE/Contents/MacOS/Vigie"
codesign --force --sign - "$NOUV_BUNDLE" >/dev/null 2>&1 || true

# Tout est prêt : fermer l'ancienne version, puis échanger.
# « -a » compte : sans lui, une mise à jour lancée par Vigie ne verrait pas Vigie,
# car pkill ignore par défaut les processus dont il descend.
actif() { pgrep -a -x Vigie >/dev/null || pgrep -a -f "$DEST/app/lancer.py" >/dev/null; }
fermer() { pkill "$1" -a -x Vigie || true; pkill "$1" -a -f "$DEST/app/lancer.py" || true; }
if actif; then
  fermer -TERM
  for _ in $(seq 25); do actif || break; sleep 0.2; done
  if actif; then fermer -KILL; sleep 0.5; fi
fi
rm -rf "$DEST/app"
mv "$NOUV_APP" "$DEST/app"
if [ "$VENV" = "$NOUV_VENV" ]; then
  rm -rf "$DEST/venv"
  mv "$NOUV_VENV" "$DEST/venv"
fi
# Une app identique est laissée en place : macOS garde ainsi ses autorisations.
if ! diff -rq "$NOUV_BUNDLE" "$APP" >/dev/null 2>&1; then
  rm -rf "$APP"
  mv "$NOUV_BUNDLE" "$APP"
fi

echo
echo "Vigie est installée dans le dossier Applications de votre compte."
[ "${1:-}" = "--sans-ouvrir" ] || open "$APP"
