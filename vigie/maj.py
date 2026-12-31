"""Mise à jour depuis GitHub. Rien ne s'installe sans que l'utilisateur le demande.

Pour annoncer une version, Vigie lit la liste publiée des nouveautés : un petit
fichier, sans rien envoyer. À l'installation, l'archive de la branche par défaut est téléchargée, puis son propre installateur
prépare la nouvelle version à côté de l'ancienne et ne les échange qu'à la fin.
Un échec laisse donc l'app en place.
"""

import json
import os
import re
import shutil
import subprocess
import threading

from vigie import VERSION

DEPOT = "sonnywagler-stack/vigie"
ARCHIVE = "https://codeload.github.com/%s/tar.gz/HEAD" % DEPOT  # HEAD : branche par défaut
NOUVEAUTES = "https://raw.githubusercontent.com/%s/HEAD/vigie/nouveautes.json" % DEPOT


def numero(texte):
    """« 1.10 » devient (1, 10), pour comparer les versions comme des nombres."""
    return tuple(int(n) for n in re.findall(r"\d+", texte))


def nouveautes(texte):
    """[{version, points}], la plus récente d'abord, ou None si le texte est illisible.

    Le fichier vient du réseau : seul ce qui a la forme attendue est gardé.
    """
    try:
        liste = json.loads(texte)
    except (ValueError, RecursionError):
        return None
    if not isinstance(liste, list):
        return None
    lues = []
    for n in liste:
        if not (isinstance(n, dict) and isinstance(n.get("points"), list)
                and isinstance(n.get("version"), str)
                and re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4}){1,3}", n["version"])):
            continue
        points = [p.strip()[:300] for p in n["points"][:8] if isinstance(p, str) and p.strip()]
        lues.append({"version": n["version"], "points": points})
    return sorted(lues, key=lambda n: numero(n["version"]), reverse=True) or None


def nouveautes_installees():
    """Ce que change la version en place, en une phrase."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "nouveautes.json"),
                  encoding="utf-8") as f:
            liste = nouveautes(f.read()) or []
    except OSError:
        return ""
    return next((n["points"][0] for n in liste if n["version"] == VERSION and n["points"]), "")


class MiseAJour:
    def __init__(self, donnees):
        self.publiees = []  # versions plus récentes que celle-ci, la dernière d'abord
        self._dossier = os.path.join(donnees, "telechargement")
        self._journal = os.path.join(donnees, "mise-a-jour.txt")
        self._verrou = threading.Lock()

    def chercher(self):
        """Demande à GitHub les versions publiées. Faux si la réponse n'est pas arrivée."""
        try:
            r = subprocess.run(
                ["curl", "-sSL", "--fail", "--max-time", "20", "--max-filesize", "200000",
                 NOUVEAUTES],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        liste = None if r.returncode else nouveautes(r.stdout.decode("utf-8", "replace"))
        if liste is None:
            return False
        self.publiees = [n for n in liste if numero(n["version"]) > numero(VERSION)]
        return True

    def lancer(self):
        """Renvoie un message, sauf en cas de succès : l'app est alors relancée."""
        if not self._verrou.acquire(blocking=False):
            return {"message": "Une mise à jour est déjà en cours."}
        try:
            erreur = self._telecharger()
            if erreur:
                return {"message": erreur}
            version = self._version_recue()
            if version is None:
                return {"message": "La version publiée est incomplète. Rien n'a été modifié."}
            if numero(version) <= numero(VERSION):
                self.publiees = []
                return {"message": "Vigie est à jour (version %s)." % VERSION}
            self._installer()
            return {"message": "La version %s n'a pas pu s'installer. Votre version actuelle "
                    "reste en place." % version}
        except OSError as e:
            return {"message": "La mise à jour a échoué : %s." % (e.strerror or e)}
        finally:
            self._verrou.release()

    def _telecharger(self):
        """Récupère et décompresse l'archive. Renvoie un message en cas d'échec."""
        shutil.rmtree(self._dossier, ignore_errors=True)
        os.makedirs(self._dossier)
        archive = os.path.join(self._dossier, "vigie.tar.gz")
        # curl utilise les certificats de macOS, que Python n'a pas toujours.
        r = subprocess.run(
            ["curl", "-sSL", "--fail", "--max-time", "120", "-o", archive, ARCHIVE],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if r.returncode == 22:  # GitHub a répondu, mais refuse : dépôt privé ou déplacé
            return "GitHub ne donne pas accès à la mise à jour. Le dépôt est-il public ?"
        if r.returncode:
            return "Impossible de joindre GitHub. Vérifiez votre connexion."
        contenu = os.path.join(self._dossier, "contenu")
        os.makedirs(contenu)
        r = subprocess.run(["tar", "-xzf", archive, "-C", contenu, "--strip-components", "1"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Le téléchargement est abîmé. Réessayez." if r.returncode else None

    def _version_recue(self):
        contenu = os.path.join(self._dossier, "contenu")
        if not os.path.isfile(os.path.join(contenu, "installer.sh")):
            return None
        try:
            with open(os.path.join(contenu, "vigie", "__init__.py"), encoding="utf-8") as f:
                trouve = re.search(r'^VERSION = "([\d.]+)"', f.read(), re.M)
        except OSError:
            return None
        return trouve.group(1) if trouve else None

    def _installer(self):
        """L'installateur ferme Vigie lui-même : s'il rend la main, c'est qu'il a échoué."""
        env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG",
                                          "https_proxy", "HTTPS_PROXY") if k in os.environ}
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        with open(self._journal, "wb") as journal:
            subprocess.Popen(
                ["/bin/bash", os.path.join(self._dossier, "contenu", "installer.sh")],
                stdin=subprocess.DEVNULL, stdout=journal, stderr=journal, env=env, cwd="/",
                start_new_session=True,  # doit survivre à la fermeture de Vigie
            ).wait()
