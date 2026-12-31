"""Fichiers en double dans les dossiers personnels.

Règles de sécurité :
- deux fichiers sont des doublons si leur contenu entier est identique, jamais
  d'après leur nom ou leur taille seulement ;
- un exemplaire reste toujours en place, ce qui est vérifié au moment de jeter ;
- rien n'est supprimé : tout part à la corbeille ;
- l'interface ne donne que des identifiants issus de la recherche ;
- projets de code, photothèques et dossiers gérés par une application sont laissés
  de côté : leurs copies sont voulues.
"""

import ctypes
import fcntl
import hashlib
import os
import re
import stat
import struct
import sys
import threading

from vigie.nettoyage import (NUMEROS, PAQUETS, SF_DATALESS, _place, mettre_a_la_corbeille,
                             reveler)

MAC = sys.platform == "darwin"
MINI = 1000 * 1000
BOUT = 64 * 1024
MORCEAU = 4 * 1024 * 1024
GROUPES = 200  # au-delà, la liste ne se lit plus : les plus lourds d'abord

IGNORES = {"node_modules", "site-packages", "venv", "pods", "deriveddata", "__pycache__",
           "capcut", "jianyingpro", "adobe", "audio music apps", "ableton",
           "media.localized", "itunes media",  # fichiers suivis un à un par Musique et TV
           # Caches de montage : ils se trient dans leur propre recherche.
           "cacheclip", "proxymedia", "adobe premiere pro video previews",
           "adobe premiere pro audio previews", "media cache files", "peak files"}
# Un dossier qui contient l'un d'eux est un projet ou un outil : tout y est à sa place.
PROJET = {".git", ".svn", ".hg", "pyvenv.cfg", "conda-meta", "package.json", "Cargo.toml",
          "go.mod"}
MORCEAUX = (".dylib", ".so", ".a", ".o", ".node", ".jar", ".dll", ".pyc")  # de programmes
PASSAGE = ("Downloads", "Desktop")  # on y pose des copies, on n'y range pas l'original
COPIE = re.compile(r"(?: copie| copy)(?: \d+)?$| ?\(\d+\)$| \d+$", re.IGNORECASE)


class Arret(Exception):
    """La personne a demandé d'arrêter la recherche."""


class _Attributs(ctypes.Structure):
    _fields_ = [("nombre", ctypes.c_ushort), ("reserve", ctypes.c_uint16)] + [
        (n, ctypes.c_uint32) for n in ("commun", "volume", "dossier", "fichier", "suite")]


def flux(chemin):
    """Numéro des données d'un fichier, ou None.

    Le Finder duplique sans rien recopier : les deux fichiers partagent alors leur
    place, portent le même numéro, et en jeter un ne libérerait rien.
    """
    if not MAC:
        return None
    demande = _Attributs(5, 0, 0x80000000, 0, 0, 0, 0x100)  # ATTR_CMNEXT_CLONEID
    tampon = ctypes.create_string_buffer(64)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.getattrlist(os.fsencode(chemin), ctypes.byref(demande), tampon,
                        ctypes.c_size_t(64), ctypes.c_uint(0x21)):
        return None
    _, _, _, _, _, rendus, numero = struct.unpack_from("=I5IQ", tampon)
    return numero if rendus & 0x100 else None


def _est_paquet(chemin, nom):
    """Dossier que le Finder présente comme un seul document."""
    if nom.lower().endswith(PAQUETS):
        return True
    if not MAC or "." not in nom:
        return False
    from AppKit import NSWorkspace
    return bool(NSWorkspace.sharedWorkspace().isFilePackageAtPath_(chemin))


def personnels(maison, continuer=lambda: None, entier=lambda nom: False,
               evites=("Library", "Applications"), ignores=IGNORES):
    """Parcourt les fichiers rangés par la personne, sans suivre aucun lien.

    Donne (chemin, infos) pour chaque fichier et chaque paquet, sans entrer dans ces
    derniers, et (dossier, None) pour un dossier illisible. Un dossier est donné comme un
    paquet, même caché ou ignoré, si `entier` accepte son nom en minuscules. `evites` : les
    dossiers à laisser de côté à la racine.
    """
    appareil = os.stat(maison).st_dev
    pile = [maison]
    while pile:
        continuer()
        dossier = pile.pop()
        racine = dossier == maison
        try:
            with os.scandir(dossier) as entrees:
                entrees = list(entrees)
        except OSError:
            yield dossier, None
            continue
        if not racine and any(e.name in PROJET for e in entrees):
            continue
        for e in entrees:
            voulu = entier(e.name.lower())
            if not voulu and (e.name.startswith(".") or e.name.lower() in ignores):
                continue
            if racine and e.name in evites:
                continue
            try:
                infos = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if getattr(infos, "st_flags", 0) & SF_DATALESS or infos.st_dev != appareil:
                continue
            if stat.S_ISDIR(infos.st_mode):
                if voulu or _est_paquet(e.path, e.name):
                    yield e.path, infos
                else:
                    pile.append(e.path)
            elif stat.S_ISREG(infos.st_mode) and not e.name.endswith(MORCEAUX):
                yield e.path, infos


def _date(infos):
    return getattr(infos, "st_birthtime", infos.st_mtime)


class Copie:
    def __init__(self, chemin, infos):
        self.ident = "d%d" % next(NUMEROS)
        self.chemin, self.octets, self.date = chemin, _place(infos), _date(infos)
        self.partagee = False  # la jeter ne libérerait rien
        self.trace = self._trace(infos)

    @staticmethod
    def _trace(infos):
        return infos.st_ino, infos.st_size, infos.st_mtime_ns

    @property
    def nom(self):
        return os.path.basename(self.chemin)

    @property
    def dossier(self):
        return os.path.dirname(self.chemin)

    def intacte(self):
        """Vrai si le fichier n'a pas bougé ni changé depuis sa lecture."""
        try:
            infos = os.lstat(self.chemin)
        except OSError:
            return False
        return stat.S_ISREG(infos.st_mode) and self._trace(infos) == self.trace


class Doublons:
    def __init__(self, maison=None, corbeille=mettre_a_la_corbeille):
        self._maison = maison or os.path.expanduser("~")
        self._corbeille = corbeille
        self._verrou = threading.Lock()
        self._arret = threading.Event()
        self._groupes = []  # listes de Copie, la première étant celle à garder
        self._etat = {"etat": "vide"}

    # --- Recherche --------------------------------------------------------

    def chercher(self):
        with self._verrou:
            if self._etat["etat"] == "en_cours":
                return
            self._arret.clear()
            self._etat = {"etat": "en_cours", "phase": "lecture", "vus": 0}
        threading.Thread(target=self._chercher, daemon=True).start()

    def arreter(self):
        self._arret.set()

    def etat(self):
        with self._verrou:
            if self._etat["etat"] != "fini":
                return dict(self._etat)
            return dict(self._etat, groupes=[self._fiche(g) for g in self._groupes])

    def _chercher(self):
        try:
            groupes, bilan = self._comparer(*self._lister())
            resultat = dict(bilan, etat="fini")
        except Arret:
            groupes, resultat = [], {"etat": "arrete"}
        except Exception as e:
            print("Recherche de doublons interrompue :", repr(e), file=sys.stderr)
            groupes, resultat = [], {"etat": "erreur", "message": str(e)}
        with self._verrou:
            self._groupes, self._etat = groupes, resultat

    def _continuer(self):
        if self._arret.is_set():
            raise Arret

    def _lister(self):
        """({taille: [(chemin, infos)]}, dossiers illisibles)."""
        par_taille, vus, illisibles = {}, set(), 0
        for chemin, infos in personnels(self._maison, self._continuer):
            if infos is None:
                illisibles += 1
            elif stat.S_ISREG(infos.st_mode):
                self._etat["vus"] += 1
                # Deux noms d'un même fichier (lien physique) n'occupent sa place qu'une fois.
                if infos.st_size >= MINI and infos.st_ino not in vus:
                    vus.add(infos.st_ino)
                    par_taille.setdefault(infos.st_size, []).append((chemin, infos))
        return par_taille, illisibles

    def _comparer(self, par_taille, illisibles):
        # Le début, le milieu et la fin écartent presque tout sans lire les fichiers entiers.
        suspects = []
        for fichiers in par_taille.values():
            if len(fichiers) > 1:
                suspects += self._separer(fichiers, self._apercu)
        self._etat = {"etat": "en_cours", "phase": "comparaison", "lu": 0,
                      "a_lire": sum(f[1].st_size for groupe in suspects for f in groupe)}
        groupes, partages = [], 0
        for groupe in suspects:
            for identiques in self._separer(groupe, self._empreinte):
                copies, sans_gain = self._ranger(identiques)
                partages += sans_gain
                if copies:
                    groupes.append(copies)
        groupes.sort(key=lambda g: -sum(c.octets for c in g[1:]))
        return groupes[:GROUPES], {"illisibles": illisibles, "partages": partages,
                                   "autres": max(0, len(groupes) - GROUPES)}

    def _separer(self, fichiers, lecture):
        """Regroupe les fichiers que cette lecture trouve identiques."""
        familles = {}
        for chemin, infos in fichiers:
            self._continuer()
            try:
                familles.setdefault(lecture(chemin, infos.st_size), []).append((chemin, infos))
            except OSError:  # refusé, ou disparu entre-temps
                continue
        return [f for f in familles.values() if len(f) > 1]

    @staticmethod
    def _apercu(chemin, taille):
        h = hashlib.blake2b(digest_size=20)
        with open(chemin, "rb", buffering=0) as f:
            for position in (0, taille // 2, max(0, taille - BOUT)):
                f.seek(position)
                h.update(f.read(BOUT))
        return h.digest()

    def _empreinte(self, chemin, taille):
        h = hashlib.blake2b(digest_size=32)
        with open(chemin, "rb", buffering=0) as f:
            if MAC:  # ne pas chasser de la mémoire ce dont les applications se servent
                fcntl.fcntl(f, fcntl.F_NOCACHE, 1)
            while True:
                self._continuer()
                morceau = f.read(MORCEAU)
                if not morceau:
                    break
                h.update(morceau)
                self._etat["lu"] += len(morceau)
        return h.digest()

    def _ranger(self, identiques):
        """(copies à proposer, celle à garder en tête, nombre de copies sans gain)."""
        par_flux = {}
        for chemin, infos in identiques:
            numero = flux(chemin)
            cle = ("ino", infos.st_ino) if numero is None else ("flux", numero)
            par_flux.setdefault(cle, []).append(Copie(chemin, infos))
        seules = [c[0] for c in par_flux.values() if len(c) == 1]
        partagees = [c for liste in par_flux.values() if len(liste) > 1 for c in liste]
        seules.sort(key=self._preference)
        if partagees:  # ces données-là restent : seules les copies à part libèrent leur place
            garde = min(partagees, key=self._preference)
            garde.partagee = True
            copies = [garde] + seules
        else:
            copies = seules
        sans_gain = max(0, len(partagees) - 1)
        return (copies if len(copies) > 1 else None), sans_gain

    def _preference(self, copie):
        """La plus petite valeur désigne l'exemplaire à garder."""
        return (self._de_passage(copie), bool(COPIE.search(os.path.splitext(copie.nom)[0])),
                copie.date, len(copie.chemin))

    def _de_passage(self, copie):
        premier = os.path.relpath(copie.chemin, self._maison).split(os.sep)[0]
        return premier in PASSAGE

    def _evidente(self, copie, garde):
        """Copie que l'on peut cocher d'avance : téléchargement, ou « nom copie » à côté."""
        if os.path.relpath(copie.chemin, self._maison).startswith("Downloads" + os.sep):
            return True
        nom, suffixe = os.path.splitext(copie.nom)
        return copie.dossier == garde.dossier and COPIE.sub("", nom, 1) + suffixe == garde.nom

    # --- Affichage et tri -------------------------------------------------

    def _fiche(self, groupe):
        garde = groupe[0]
        return {"nom": garde.nom, "octets": min(c.octets for c in groupe), "copies": [{
            "id": c.ident, "nom": c.nom, "octets": c.octets, "date": c.date,
            "lieu": "~" + c.dossier[len(self._maison):], "fixe": c.partagee,
            "coche": c is not garde and self._evidente(c, garde)} for c in groupe]}

    def chemins(self):
        """Tous les exemplaires de la dernière recherche."""
        with self._verrou:
            return {c.chemin for g in self._groupes for c in g}

    def montrer(self, ident):
        with self._verrou:
            chemin = next((c.chemin for g in self._groupes for c in g if c.ident == ident), None)
        return reveler(chemin)

    def jeter(self, identifiants):
        """Met les copies choisies à la corbeille, sans jamais jeter le dernier exemplaire."""
        choisis = set(identifiants)
        with self._verrou:
            groupes = list(self._groupes)
        octets, nombre, echecs, partis = 0, 0, 0, set()
        for groupe in groupes:
            a_jeter = [c for c in groupe if c.ident in choisis and not c.partagee]
            if not a_jeter:
                continue
            if not any(c.intacte() for c in groupe if c.ident not in choisis):
                echecs += len(a_jeter)
                continue
            for c in a_jeter:
                if c.intacte() and self._corbeille(c.chemin):
                    octets, nombre = octets + c.octets, nombre + 1
                    partis.add(c.ident)
                else:
                    echecs += 1
        with self._verrou:
            restants = ([c for c in g if c.ident not in partis] for g in self._groupes)
            self._groupes = [g for g in restants if len(g) > 1]
        return {"octets": octets, "nombre": nombre, "echecs": echecs}
