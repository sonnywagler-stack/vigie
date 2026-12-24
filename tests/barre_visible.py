"""Ouvre Vigie par son icône et vérifie ce qui apparaît réellement à l'écran."""

import os
import subprocess
import sys
import time

from Quartz import CGWindowListCopyWindowInfo, kCGNullWindowID, kCGWindowListOptionOnScreenOnly

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vigie import mesures  # noqa: E402
from vigie.applications import Applications  # noqa: E402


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
    if set(apres) - set(avant):
        break
time.sleep(4)
a_vigie = sorted((f["kCGWindowLayer"], int(f["kCGWindowBounds"]["Width"]))
                 for f in fenetres() if f.get("kCGWindowOwnerName") in ("Vigie", "Python"))
print("barre des menus :", avant, "puis", apres)
print("fenêtres de Vigie (couche, largeur) :", a_vigie)


def demandes():
    return [f.get("kCGWindowOwnerName") for f in fenetres()
            if f.get("kCGWindowOwnerName") == "UserNotificationCenter"]


alertes = demandes()
print("demandes d'autorisation :", alertes)

# Ce que l'interface ne lit qu'à la demande ne doit pas en provoquer non plus.
c, a = mesures.Collecteur(), Applications()
c.mesurer()
for cle in ("net", "disque", "batterie", "net"):
    c.details(cle)
    time.sleep(1)
a.lister()
for _ in range(40):
    time.sleep(0.5)
    if a.etat()["apps"]:
        break
lus = [a.associes(x["id"]) for x in a.etat()["apps"][:3]]
time.sleep(5)
print("après les détails et la liste de %d applications :" % len(a.etat()["apps"]), demandes())
alertes += demandes() + ([] if lus else ["aucune application lue"])
nouveaux = set(apres) - set(avant)
ok = nouveaux and all(l < 45 for _, l in nouveaux) and not alertes and 0 in {c for c, _ in a_vigie}
print("OK" if ok else "ÉCHEC")
sys.exit(not ok)
