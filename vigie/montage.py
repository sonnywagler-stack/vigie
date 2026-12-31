"""Caches et rendus des logiciels de montage vidéo.

Règles de sécurité :
- seuls sont proposés des dossiers que le logiciel recrée à partir des originaux ;
- un logiciel ouvert est laissé de côté, à la recherche comme au moment de jeter ;
- le dossier part à la corbeille, puis renaît vide là où le logiciel l'attend ;
- ce qui a servi depuis moins de 30 jours n'est pas coché d'avance, ni les proxys :
  les originaux peuvent être sur un disque débranché ;
- les bibliothèques de Final Cut Pro et d'iMovie, et le cache de CapCut, sont seulement
  mesurés : leurs éditeurs demandent de les vider depuis le logiciel.
"""

import itertools
import os
import stat
import threading
import time

from vigie.doublons import personnels
from vigie.nettoyage import (NUMEROS, _place, applications_ouvertes, mettre_a_la_corbeille,
                             reveler)
from vigie.oublies import lire_paquet, signe

MINI = 10 * 1000 * 1000
REPOS = 30 * 86400

# Débuts des identifiants et des noms sous lesquels ces logiciels tournent. L'assistant
# Creative Cloud tourne toujours : « com.adobe » tout court ne voudrait rien dire.
ADOBE = ("com.adobe.premiere", "com.adobe.aftereffects", "com.adobe.ame", "com.adobe.audition",
         "com.adobe.prelude", "adobe premiere", "adobe after effects", "adobe media encoder",
         "adobe audition")
RESOLVE = ("com.blackmagic-design.davinciresolve", "davinci resolve")

RENDUS = {"cacheclip", ".cacheclip"}
PROXYS = {"optimizedmedia", "proxymedia"}
APERCUS = {"adobe premiere pro video previews", "adobe premiere pro audio previews"}

CATEGORIES = (
    ("rendus", "Caches et rendus",
     "Recréés par le logiciel. Rouvrir un projet peut alors prendre plus de temps.", True),
    ("proxys", "Proxys et médias optimisés",
     "Copies allégées de vos rushes. Gardez-les si le projet est en cours, ou si les "
     "originaux sont sur un disque débranché.", False))

FINAL_CUT = ("Final Cut Pro", "Dans Final Cut Pro : choisissez la bibliothèque, puis Fichier, "
             "Supprimer les fichiers générés de la bibliothèque.")
IMOVIE = ("iMovie", "Dans iMovie : Réglages, puis Supprimer à côté de Fichiers de rendu.")
CAPCUT = ("CapCut", "Dans CapCut : ouvrez les réglages, puis videz le cache.")
BIBLIOTHEQUES = {".fcpbundle": FINAL_CUT, ".fcpcache": FINAL_CUT, ".imovielibrary": IMOVIE}
GENERES = {"render files", "transcoded media"}


def mesurer(chemin, garder=()):
    """(octets, dernière trace) d'un dossier, hors des sous-dossiers à garder, ou None."""
    octets, date = 0, 0
    try:
        with os.scandir(chemin) as entrees:
            for e in entrees:
                if e.name.lower() in garder:
                    continue
                infos = e.stat(follow_symlinks=False)
                if stat.S_ISDIR(infos.st_mode):
                    contenu = lire_paquet(e.path)
                    if contenu is None:
                        return None
                elif stat.S_ISREG(infos.st_mode) and e.name != ".DS_Store":
                    contenu = _place(infos), signe(infos)
                else:
                    continue
                octets, date = octets + contenu[0], max(date, contenu[1])
    except OSError:
        return None
    return octets, date


def sous_dossiers(chemin):
    try:
        with os.scandir(chemin) as entrees:
            return sorted(e.path for e in entrees if e.is_dir(follow_symlinks=False))
    except OSError:
        return []


class Montage:
    def __init__(self, maison=None, corbeille=mettre_a_la_corbeille, horloge=time.time):
        self._maison = maison or os.path.expanduser("~")
        self._corbeille = corbeille
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._table = {}  # identifiant: (marques du logiciel, [(dossier, garder, octets)])
        self._mesures = {}  # identifiant: ce que Vigie mesure sans y toucher

    # --- Recherche --------------------------------------------------------

    def _reperer(self):
        """([(catégorie, logiciel, marques, nom, [(dossier, garder)])], bibliothèques)."""
        commun = os.path.join(self._maison, "Library", "Application Support", "Adobe", "Common")
        disque = os.path.join(self._maison, "Library", "Caches", "Adobe", "After Effects")
        trouves = [
            ("rendus", "Adobe", ADOBE, "Premiere Pro et After Effects, cache média",
             [(os.path.join(commun, n), ()) for n in (
                 "Media Cache Files", "Media Cache", "Peak Files")]),
            ("rendus", "Adobe", ADOBE, "After Effects, cache disque",
             [(d, ()) for version in sous_dossiers(disque) for d in sous_dossiers(version)
              if os.path.basename(d).startswith("Adobe After Effects Disk Cache")])]
        apercus, bibliotheques = {}, []
        entiers = RENDUS | PROXYS | APERCUS
        parcours = [personnels(self._maison, entiers=entiers)]
        # Premiere Pro range ses projets dans ce dossier, que la recherche générale évite.
        documents = os.path.join(self._maison, "Documents", "Adobe")
        if os.path.isdir(documents) and not os.path.islink(documents):
            parcours.append(personnels(documents, entiers=entiers))
        for chemin, infos in itertools.chain(*parcours):
            if infos is None or not stat.S_ISDIR(infos.st_mode):
                continue
            parent, nom = os.path.split(chemin)
            bas = nom.lower()
            if bas in APERCUS:
                apercus.setdefault(parent, []).append((chemin, ()))
            elif bas in PROXYS:
                trouves.append(("proxys", "DaVinci Resolve", RESOLVE, "DaVinci Resolve, " + nom,
                                [(chemin, ())]))
            elif bas in RENDUS:
                dedans = [d for d in sous_dossiers(chemin)
                          if os.path.basename(d).lower() in PROXYS]
                trouves.append(("rendus", "DaVinci Resolve", RESOLVE,
                                "DaVinci Resolve, cache de rendu", [(chemin, PROXYS)]))
                trouves += [("proxys", "DaVinci Resolve", RESOLVE,
                             "DaVinci Resolve, " + os.path.basename(d), [(d, ())])
                            for d in dedans]
            elif os.path.splitext(bas)[1] in BIBLIOTHEQUES:
                bibliotheques.append(chemin)
        trouves += [("rendus", "Premiere Pro", ADOBE,
                     "Premiere Pro, aperçus de « %s »" % os.path.basename(parent), dossiers)
                    for parent, dossiers in apercus.items()]
        return trouves, bibliotheques

    def chercher(self):
        ouvertes, limite = applications_ouvertes(), self._horloge() - REPOS
        trouves, bibliotheques = self._reperer()
        table, listes, ignores = {}, {c[0]: [] for c in CATEGORIES}, set()
        for categorie, logiciel, marques, nom, dossiers in trouves:
            lus = []
            for chemin, garder in dossiers:
                contenu = os.path.isdir(chemin) and not os.path.islink(
                    chemin) and mesurer(chemin, garder)
                if contenu and contenu[0]:
                    lus.append((chemin, garder) + contenu)
            octets = sum(d[2] for d in lus)
            if octets < MINI:
                continue
            if self._tourne(marques, ouvertes):
                ignores.add(logiciel)
                continue
            ident, date = "m%d" % next(NUMEROS), max(d[3] for d in lus)
            table[ident] = marques, [d[:3] for d in lus]
            listes[categorie].append({
                "id": ident, "nom": nom, "octets": octets, "date": date, "servi": True,
                "lieu": self._lieu(lus[0][0]), "coche": date < limite})
        mesures, logiciels = self._mesurer_seulement(bibliotheques)
        with self._verrou:
            self._table, self._mesures = table, mesures
        categories = []
        for cle, titre, detail, precoche in CATEGORIES:
            elements = sorted(listes[cle], key=lambda e: -e["octets"])
            categories.append({"cle": cle, "titre": titre, "detail": detail,
                               "precoche": precoche, "elements": elements,
                               "octets": sum(e["octets"] for e in elements)})
        return {"categories": categories, "ignores": sorted(ignores), "logiciels": logiciels}

    def _mesurer_seulement(self, bibliotheques):
        """Ce qui se vide depuis le logiciel : ({identifiant: chemin}, fiches)."""
        candidats = []
        for chemin in bibliotheques:
            # Les fichiers générés sont rangés par événement : Bibliothèque/Événement/Render Files.
            dossiers = [d for niveau in [chemin] + sous_dossiers(chemin)
                        for d in sous_dossiers(niveau)
                        if os.path.basename(d).lower() in GENERES]
            candidats.append((BIBLIOTHEQUES[os.path.splitext(chemin.lower())[1]],
                              os.path.basename(chemin), chemin, dossiers))
        cache = os.path.join(self._maison, "Movies", "CapCut", "User Data", "Cache")
        candidats.append((CAPCUT, "CapCut, cache", cache, [cache]))
        mesures, fiches = {}, []
        for (logiciel, conseil), nom, chemin, dossiers in candidats:
            octets = sum((mesurer(d) or (0,))[0] for d in dossiers)
            if octets >= MINI:
                ident = "l%d" % next(NUMEROS)
                mesures[ident] = chemin
                fiches.append({"id": ident, "nom": nom, "octets": octets,
                               "logiciel": logiciel, "conseil": conseil})
        return mesures, sorted(fiches, key=lambda f: -f["octets"])

    def _lieu(self, chemin):
        return "~" + os.path.dirname(chemin)[len(self._maison):]

    @staticmethod
    def _tourne(marques, ouvertes):
        return any(nom.startswith(marques) for nom in ouvertes)

    # --- Tri --------------------------------------------------------------

    def chemins(self):
        """Tous les dossiers proposés par la dernière recherche."""
        with self._verrou:
            return {d[0] for _, dossiers in self._table.values() for d in dossiers}

    def montrer(self, ident):
        with self._verrou:
            chemin = self._mesures.get(ident)
            if ident in self._table:
                chemin = self._table[ident][1][0][0]
        return reveler(chemin)

    def jeter(self, identifiants):
        with self._verrou:
            choisis = [self._table.pop(i) for i in identifiants if i in self._table]
        ouvertes = applications_ouvertes()  # le logiciel a pu être ouvert depuis
        octets, nombre, echecs = 0, 0, 0
        for marques, dossiers in choisis:
            if self._tourne(marques, ouvertes):
                echecs += 1
                continue
            partis = [d for d in dossiers if self._vider(d[0], d[1])]
            octets += sum(d[2] for d in partis)
            nombre += bool(partis)
            echecs += len(partis) < len(dossiers)
        return {"octets": octets, "nombre": nombre, "echecs": echecs}

    def _vider(self, dossier, garder):
        """Met le contenu à la corbeille. Le logiciel retrouve son dossier, vide."""
        if os.path.islink(dossier) or not os.path.isdir(dossier):
            return False
        gardes = [d for d in sous_dossiers(dossier) if os.path.basename(d).lower() in garder]
        if gardes:
            enfants = [os.path.join(dossier, n) for n in os.listdir(dossier)
                       if n != ".DS_Store" and n.lower() not in garder]
            return all([self._corbeille(c) for c in enfants])
        droits = stat.S_IMODE(os.stat(dossier).st_mode)
        if not self._corbeille(dossier):
            return False
        try:
            os.mkdir(dossier)
            os.chmod(dossier, droits)
        except OSError:
            pass  # le logiciel le recréera
        return True
