"""Caches et rendus des logiciels de montage vidéo.

Règles de sécurité :
- seuls sont proposés des dossiers que le logiciel recrée à partir des originaux ;
- un logiciel ouvert est laissé de côté, à la recherche comme au moment de jeter ;
- le dossier part à la corbeille, puis renaît vide là où le logiciel l'attend ;
- ce qui a servi depuis moins de 30 jours n'est pas coché d'avance, ni les proxys :
  les originaux peuvent être sur un disque débranché ;
- les bibliothèques de Final Cut Pro et d'iMovie, et le cache de CapCut, sont seulement
  mesurés : leurs éditeurs demandent de les vider depuis le logiciel ;
- un disque externe n'est parcouru que si la personne l'a choisi.
"""

import itertools
import os
import stat
import threading
import time

from vigie import disques as externes
from vigie.doublons import IGNORES, Arret, personnels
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
MEDIAS = {"media cache files", "media cache", "peak files"}
DISQUE_AE = "adobe after effects disk cache"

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


def _entier(nom):
    """Ce dossier est un cache : inutile de parcourir ses fichiers un à un."""
    return (nom in RENDUS or nom in PROXYS or nom in APERCUS or nom in MEDIAS
            or nom.startswith(DISQUE_AE))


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
        self._arret = threading.Event()
        self._disques = ()  # [(nom, emplacement)] des disques externes de la recherche
        self._table = {}  # identifiant: (marques du logiciel, [(dossier, garder, octets)])
        self._mesures = {}  # identifiant: ce que Vigie mesure sans y toucher

    # --- Recherche --------------------------------------------------------

    def arreter(self):
        """La recherche en cours s'arrête là, et donne ce qu'elle a déjà trouvé."""
        self._arret.set()

    def _continuer(self):
        if self._arret.is_set():
            raise Arret

    def _parcourir(self):
        """([caches et bibliothèques trouvés], [disques qui se refusent], arrêté en route)."""
        # Les autres recherches évitent « Adobe », où Premiere Pro range aussi ses projets.
        ignores = IGNORES - {"adobe"}
        racines = [personnels(self._maison, self._continuer, _entier, ignores=ignores)]
        refuses = []
        for nom, chemin in self._disques:
            try:
                externes.ouvrir(chemin)
            except externes.Refus:
                refuses.append(nom)
                continue
            racines.append(personnels(chemin, self._continuer, _entier,
                                      externes.SYSTEME + ("Users",), ignores))
        dossiers = []
        try:
            for chemin, infos in itertools.chain(*racines):
                if infos is not None and stat.S_ISDIR(infos.st_mode):
                    dossiers.append(chemin)
        except Arret:
            return dossiers, refuses, True
        return dossiers, refuses, False

    def _reperer(self, dossiers):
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
        apercus, medias, bibliotheques = {}, {}, []
        for chemin in dossiers:
            parent, nom = os.path.split(chemin)
            bas = nom.lower()
            if bas in APERCUS:
                apercus.setdefault(parent, []).append((chemin, ()))
            elif bas in MEDIAS:
                medias.setdefault(parent, []).append((chemin, ()))
            elif bas.startswith(DISQUE_AE):
                trouves.append(("rendus", "Adobe", ADOBE, "After Effects, cache disque",
                                [(chemin, ())]))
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
                     "Premiere Pro, aperçus de « %s »" % os.path.basename(parent), lies)
                    for parent, lies in apercus.items()]
        # « Media Cache » seul peut être n'importe quoi : Adobe pose toujours les deux.
        trouves += [("rendus", "Adobe", ADOBE, "Premiere Pro et After Effects, cache média",
                     lies) for lies in medias.values()
                    if any(os.path.basename(c).lower() == "media cache files" for c, _ in lies)]
        return trouves, bibliotheques

    def chercher(self, disques=()):
        """`disques` : [(nom, emplacement)] des disques externes où chercher aussi."""
        ouvertes, limite = applications_ouvertes(), self._horloge() - REPOS
        self._arret.clear()
        self._disques = list(disques)
        dossiers, refuses, arrete = self._parcourir()
        trouves, bibliotheques = self._reperer(dossiers)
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
        return {"categories": categories, "ignores": sorted(ignores), "logiciels": logiciels,
                "refuses": refuses, "arrete": arrete}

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
        dossier = os.path.dirname(chemin)
        for nom, racine in self._disques:
            if chemin.startswith(racine + os.sep):
                return nom + dossier[len(racine):]
        return "~" + dossier[len(self._maison):]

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
