"""Essai du bouton « Mettre à jour » sur un vrai Mac, avec l'app installée.

Une première mise à jour échoue exprès, l'app doit rester intacte. La seconde
réussit, l'app doit se relancer seule dans la nouvelle version.
"""

import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

DEPOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DONNEES = os.path.expanduser("~/Library/Application Support/Vigie")
APP = os.path.expanduser("~/Applications/Vigie.app")
TMP = tempfile.mkdtemp()
rates = []

# Remplace le lanceur installé : change l'adresse, puis clique sur le vrai bouton.
LANCEUR = '''
import json, threading, time
from vigie import app, maj
maj.ARCHIVE = "file://%(archive)s"
origine = app.Vigie.lancer

def cliquer(v):
    time.sleep(6)
    v.principale.evaluate_js("document.querySelector('#maj').click()")
    while True:
        texte = v.principale.evaluate_js("document.querySelector('#message').textContent")
        if texte and "icône" not in texte:  # l'avis d'icône cachée peut passer avant
            open("%(message)s", "w").write(texte)
            return
        time.sleep(0.3)

def lancer(self):
    threading.Thread(target=cliquer, args=(self,), daemon=True).start()
    origine(self)

app.Vigie.lancer = lancer
app.main()
'''


def verifier(nom, ok, detail=""):
    print("OK   " if ok else "ÉCHEC", nom, detail, flush=True)
    if not ok:
        rates.append(nom)


def attendre(condition, secondes):
    fin = time.time() + secondes
    while time.time() < fin:
        valeur = condition()
        if valeur:
            return valeur
        time.sleep(0.3)
    return None


def pid():
    return subprocess.run(["pgrep", "-x", "Vigie"], stdout=subprocess.PIPE).stdout.decode().strip()


def version_installee():
    with open(DONNEES + "/app/vigie/__init__.py") as f:
        return re.search(r'VERSION = "(.+)"', f.read()).group(1)


def signature():
    r = subprocess.run(["codesign", "-dvvv", APP], stderr=subprocess.PIPE).stderr.decode()
    return re.search(r"CDHash=(\w+)", r).group(1)


def essai(version, exigences=None):
    """Publie une version, ouvre l'app installée et clique sur le bouton."""
    source = os.path.join(TMP, version, "depot")
    shutil.copytree(DEPOT, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    with open(source + "/vigie/__init__.py", "w") as f:
        f.write('VERSION = "%s"\n' % version)
    if exigences:
        with open(source + "/requirements.txt", "w") as f:
            f.write(exigences)
    archive, message = os.path.join(TMP, version + ".tar.gz"), os.path.join(TMP, version + ".txt")
    with tarfile.open(archive, "w:gz") as t:
        t.add(source, "depot")
    with open(DONNEES + "/app/lancer.py", "w") as f:
        f.write(LANCEUR % {"archive": archive, "message": message})
    subprocess.run(["open", APP], check=True)
    premier = attendre(pid, 15)
    return premier, message


avant, empreinte = version_installee(), signature()

ancien, message = essai("99.1", "paquet-qui-n-existe-pas-vigie==9\n")
recu = attendre(lambda: os.path.exists(message) and open(message).read(), 60)
verifier("échec signalé", bool(recu) and "reste en place" in recu, recu)
verifier("app toujours ouverte", bool(ancien) and pid() == ancien)
verifier("ancienne version intacte", version_installee() == avant, version_installee())
verifier("rien ne traîne", not [n for n in os.listdir(DONNEES) if n.endswith(".nouveau")])
subprocess.run(["pkill", "-x", "Vigie"])
attendre(lambda: not pid(), 10)

venv = os.stat(DONNEES + "/venv").st_ino
debut = time.time()
ancien, message = essai("99.2")
nouveau = attendre(lambda: pid() not in ("", ancien) and pid(), 60)
verifier("app relancée seule", bool(nouveau), "%s puis %s, en %d s" % (
    ancien, nouveau, time.time() - debut))
verifier("nouvelle version installée", version_installee() == "99.2", version_installee())
verifier("composants conservés", os.stat(DONNEES + "/venv").st_ino == venv)
verifier("signature inchangée", signature() == empreinte)
time.sleep(5)
verifier("toujours ouverte ensuite", pid() == nouveau)
with open(DONNEES + "/journal.txt") as f:
    print("journal :", f.read())
with open(DONNEES + "/mise-a-jour.txt") as f:
    print("installation :", f.read())
print("Bilan mise à jour :", rates or "tout est bon")
sys.exit(bool(rates))
