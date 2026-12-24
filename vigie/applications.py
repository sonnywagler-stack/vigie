"""Applications installées : place occupée, dernière ouverture, désinstallation.

Règles de sécurité :
- l'interface ne donne que des identifiants issus de la liste, jamais un chemin ;
- rien n'est supprimé : tout part à la corbeille, d'où on peut tout ressortir ;
- les fichiers associés ne sont cherchés qu'à des endroits connus, sous
  l'identifiant ou le nom exact de l'application ;
- ce qui sert aussi à une autre application installée reste en place.
"""

import os
import plistlib
import re
import sys
import threading
from datetime import datetime

from vigie.mesures import commande
from vigie.nettoyage import NUMEROS, jeter, parcourir, taille

MAC = sys.platform == "darwin"
PROTEGE = 0x00080000  # SF_RESTRICTED : fait partie de macOS
VIGIE = "fr.vigie.app"
IDENTIFIANT = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9_-]+)+")

# Sans risque : l'application les recrée. {i} : identifiant, {n} : nom.
TRACES = ("Caches/{i}", "Caches/{i}.ShipIt", "Caches/{n}", "Logs/{i}", "Logs/{n}",
          "Preferences/{i}.plist", "Saved Application State/{i}.savedState",
          "HTTPStorages/{i}", "HTTPStorages/{i}.binarycookies", "LaunchAgents/{i}.plist")
# Peut contenir du travail ou des sauvegardes : jamais coché d'avance.
DONNEES = ("Application Support/{i}", "Application Support/{n}", "WebKit/{i}")


def lire_dates(brut, nombre):
    """Dernières ouvertures données par Spotlight, en secondes ou None."""
    textes = brut.decode("utf-8", "replace").split("\0")
    dates = []
    for texte in textes[:nombre]:
        try:
            dates.append(int(datetime.strptime(texte.strip(), "%Y-%m-%d %H:%M:%S %z").timestamp()))
        except ValueError:
            dates.append(None)
    return dates + [None] * (nombre - len(dates))


def applications_en_cours():
    """Dossiers des applications ouvertes."""
    if not MAC:
        return set()
    from AppKit import NSWorkspace
    adresses = [a.bundleURL() for a in NSWorkspace.sharedWorkspace().runningApplications()]
    return {a.path() for a in adresses if a}


def _nom_affiche(chemin):
    if MAC:  # « Calendar.app » s'appelle Calendrier sur un Mac en français
        from Foundation import NSFileManager
        nom = NSFileManager.defaultManager().displayNameAtPath_(chemin)
    else:
        nom = os.path.basename(chemin)
    return nom[:-4] if nom.endswith(".app") else nom


class Applications:
    def __init__(self, maison=None, dossiers=None, corbeille=jeter):
        self._maison = maison or os.path.expanduser("~")
        self._dossiers = dossiers or ("/Applications", os.path.join(self._maison, "Applications"))
        self._jeter = corbeille
        self._verrou = threading.Lock()
        self._table = {}  # identifiant donné à l'interface: application
        self._etat = "vide"

    # --- Liste ------------------------------------------------------------

    def _trouver(self):
        """Applications des dossiers habituels et de leurs sous-dossiers directs."""
        trouvees = []

        def chercher(dossier, profondeur):
            try:
                with os.scandir(dossier) as entrees:
                    entrees = sorted(entrees, key=lambda e: e.name.lower())
            except OSError:
                return
            for e in entrees:
                try:
                    if e.name.startswith(".") or not e.is_dir(follow_symlinks=False):
                        continue
                    drapeaux = getattr(e.stat(follow_symlinks=False), "st_flags", 0)
                except OSError:
                    continue
                if e.name.endswith(".app"):
                    if not drapeaux & PROTEGE:
                        trouvees.append(e.path)
                elif profondeur:
                    chercher(e.path, profondeur - 1)
        for dossier in self._dossiers:
            chercher(dossier, 1)
        return trouvees

    @staticmethod
    def _fiche(chemin):
        """(identifiant, version) lus dans l'application, ou None."""
        try:
            with open(os.path.join(chemin, "Contents", "Info.plist"), "rb") as f:
                infos = plistlib.load(f)
            ident, version = infos.get("CFBundleIdentifier"), infos.get("CFBundleShortVersionString")
        except Exception:  # absent (app d'iPhone) ou illisible : l'application reste listée
            return None, None
        valide = isinstance(ident, str) and IDENTIFIANT.fullmatch(ident)
        return ident if valide else None, str(version) if version else None

    def lister(self):
        with self._verrou:
            if self._etat == "en_cours":
                return
            self._etat = "en_cours"
        threading.Thread(target=self._lister, daemon=True).start()

    def _lister(self):
        try:
            apps = []
            for chemin in self._trouver():
                ident, version = self._fiche(chemin)
                if ident != VIGIE:
                    apps.append({"chemin": chemin, "identifiant": ident, "version": version,
                                 "nom": _nom_affiche(chemin), "octets": None, "ouverte": None})
            if MAC and apps:
                dates = lire_dates(commande("mdls", "-name", "kMDItemLastUsedDate", "-raw",
                                            *[a["chemin"] for a in apps], delai=20), len(apps))
                for a, date in zip(apps, dates):
                    a["ouverte"] = date
            with self._verrou:
                self._table = {"a%d" % next(NUMEROS): a for a in apps}
            for a in apps:
                a["octets"] = parcourir(a["chemin"])[0]
        except Exception as e:
            print("Liste des applications interrompue :", repr(e), file=sys.stderr)
        finally:
            with self._verrou:
                self._etat = "fini"

    def etat(self):
        with self._verrou:
            return {"etat": self._etat, "apps": [
                dict({c: a[c] for c in ("nom", "version", "octets", "ouverte")}, id=i)
                for i, a in self._table.items()]}

    def dossier(self, ident):
        a = self._table.get(ident)
        return a and a["chemin"]

    # --- Désinstallation --------------------------------------------------

    def _associes(self, app, modeles):
        """Fichiers associés qui existent et ne servent qu'à cette application."""
        autres = [a for a in self._table.values() if a is not app]

        def nom_de(a):
            return os.path.basename(a["chemin"])[:-4]
        noms = {"{i}": app["identifiant"], "{n}": nom_de(app)}
        if any(a["identifiant"] == app["identifiant"] for a in autres):
            noms["{i}"] = None
        if any(nom_de(a).lower() == nom_de(app).lower() for a in autres):
            noms["{n}"] = None
        trouves, vus = [], set()
        for modele in modeles:
            cle = "{i}" if "{i}" in modele else "{n}"
            if not noms[cle]:
                continue
            chemin = os.path.join(self._maison, "Library", *modele.replace(cle, noms[cle]).split("/"))
            try:
                infos = os.lstat(chemin)
            except OSError:
                continue
            # Le disque ignore la casse : un même dossier peut répondre à deux noms.
            if (infos.st_dev, infos.st_ino) not in vus and not os.path.islink(chemin):
                vus.add((infos.st_dev, infos.st_ino))
                trouves.append(chemin)
        return trouves

    def associes(self, ident):
        """Ce qui peut partir avec l'application : {traces, donnees}, chacun {octets, lieux}."""
        app = self._table.get(ident)
        if not app:
            return None
        resultat = {}
        for cle, modeles in (("traces", TRACES), ("donnees", DONNEES)):
            chemins = self._associes(app, modeles)
            resultat[cle] = {"octets": sum(taille(c) for c in chemins),
                             "lieux": [c.replace(self._maison, "~", 1) for c in chemins]}
        return resultat

    def desinstaller(self, ident, traces, donnees):
        app = self._table.get(ident)
        chemin = app and app["chemin"]
        # L'application a pu être remplacée ou déplacée depuis la liste.
        if (not app or not os.path.isdir(chemin) or os.path.islink(chemin)
                or self._fiche(chemin)[0] != app["identifiant"]):
            return {"ok": False, "message": "Cette application n'est plus à cet endroit. "
                    "Actualisez la liste."}
        if chemin in applications_en_cours():
            return {"ok": False, "message": "%s est ouverte. Quittez-la, puis recommencez."
                    % app["nom"]}
        associes = (self._associes(app, TRACES) if traces else []) + (
            self._associes(app, DONNEES) if donnees else [])
        octets = (app["octets"] or 0) + sum(taille(c) for c in associes)
        erreur = self._jeter(chemin)
        if erreur:
            return {"ok": False, "message": "%s n'a pas été désinstallée. %s" % (
                app["nom"], erreur)}
        restes = [c for c in associes if self._jeter(c)]
        with self._verrou:
            self._table.pop(ident, None)
        return {"ok": True, "octets": octets, "restes": len(restes), "nom": app["nom"]}
