"""Ouvre Vigie par son icône et vérifie ce qui apparaît réellement à l'écran."""

import os
import subprocess
import sys
import time

from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly


def fenetres():
    return CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID)


def elements():  # la couche 25 est celle de la barre des menus
    return [(int(f["kCGWindowBounds"]["X"]), int(f["kCGWindowBounds"]["Width"]))
            for f in fenetres() if f["kCGWindowLayer"] == 25]


avant = elements()
subprocess.run(["open", os.path.expanduser("~/Applications/Vigie.app")], check=True)
for _ in range(40):
    time.sleep(0.5)
    apres = elements()
    if any(l > 100 for _, l in set(apres) - set(avant)):
        break
time.sleep(4)
a_vigie = sorted((f["kCGWindowLayer"], int(f["kCGWindowBounds"]["Width"]))
                 for f in fenetres() if f.get("kCGWindowOwnerName") in ("Vigie", "Python"))
print("barre des menus :", avant, "puis", apres)
print("fenêtres de Vigie (couche, largeur) :", a_vigie)
alertes = [f.get("kCGWindowOwnerName") for f in fenetres()
           if f.get("kCGWindowOwnerName") == "UserNotificationCenter"]
print("demandes d'autorisation :", alertes)
ok = (any(l > 100 for _, l in set(apres) - set(avant)) and not alertes
      and {0, 3} <= {c for c, _ in a_vigie})
print("OK" if ok else "ÉCHEC")
sys.exit(not ok)
