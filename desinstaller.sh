#!/bin/bash
# Retire Vigie et tout ce qu'elle a créé.
set -euo pipefail
DEST="$HOME/Library/Application Support/Vigie"
pkill -x Vigie 2>/dev/null || true
pkill -f "$DEST/app/lancer.py" 2>/dev/null || true
rm -rf "$DEST" "$HOME/Applications/Vigie.app"
rm -f "$HOME/Library/LaunchAgents/fr.vigie.demarrage.plist"
echo "Vigie a été désinstallée."
