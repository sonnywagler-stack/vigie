"""Gros fichiers et vieux téléchargements dont plus rien ne montre qu'ils servent.

macOS ne dit pas tout : ouvrir un document laisse une date, mais un logiciel de
montage peut lire un rush sans aucune trace. D'où ces règles :
- un seul signe récent (création, modification, ouverture, déplacement) écarte un fichier ;
- ceux dont un voisin sert encore sont présentés à part ;
- rien n'est coché d'avance, sauf les installateurs venus d'Internet ;
- rien n'est supprimé : tout part à la corbeille ;
- l'interface ne donne que des identifiants issus de la recherche.
"""

import ctypes
import functools
import os
import stat
import sys
import threading
import time

from vigie.doublons import personnels
from vigie.nettoyage import NUMEROS, SF_DATALESS, _place, mettre_a_la_corbeille, reveler

MAC = sys.platform == "darwin"
MOIS = (3, 6, 12)
JOURS = 86400 * 365 / 12  # secondes dans un mois
RECENT = 3 * JOURS  # pour un voisin, quelle que soit la période choisie
MINI = 50 * 1000 * 1000
MINI_TELECHARGE = 1000 * 1000
LISTE = 100  # par catégorie : au-delà, elle ne se lit plus

INSTALLATEURS = (".dmg", ".pkg", ".mpkg", ".xip")
# Bibliothèques et programmes : jamais un document que l'on aurait oublié.
PAS_UN_DOCUMENT = (".photoslibrary", ".musiclibrary", ".tvlibrary", ".aplibrary", ".app",
                   ".framework", ".bundle", ".plugin", ".xcodeproj", ".sparsebundle")

CATEGORIES = (
    ("installateurs", "Installateurs",
     "Venus d'Internet, ils ne servent plus une fois l'application en place.", True),
    ("telechargements", "Téléchargements", "Arrivés d'ailleurs, et jamais rangés.", False),
    ("fichiers", "Gros fichiers", "Plus de 50 Mo, dans vos autres dossiers.", False),
    ("voisins", "Dans un dossier qui sert encore",
     "Un fichier voisin a servi récemment : ils font peut-être partie d'un projet en cours.",
     False))


def signe(infos):
    """Dernière trace d'utilisation.

    Le Finder note chaque ouverture et chaque arrivée dans un attribut du fichier, ce
    qui avance `ctime` : une copie faite hier garde sa date d'origine, mais pas celle-là.
    """
    return max(infos.st_atime, infos.st_mtime, infos.st_ctime,
               getattr(infos, "st_birthtime", 0))


def au_mieux(lecture):
    """Ces deux précisions aident à choisir : leur échec ne doit pas arrêter la recherche."""
    @functools.wraps(lecture)
    def essayer(chemin):
        try:
            return lecture(chemin)
        except Exception as e:
            print("Précision indisponible :", lecture.__name__, repr(e), file=sys.stderr)
            return False
    return essayer


@au_mieux
def venu_d_internet(chemin):
    """macOS marque ce que les navigateurs téléchargent."""
    if not MAC:
        return False
    lire = ctypes.CDLL(None).getxattr
    lire.restype = ctypes.c_ssize_t
    lire.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
                     ctypes.c_uint32, ctypes.c_int)
    return lire(os.fsencode(chemin), b"com.apple.quarantine", None, 0, 0, 0) >= 0


@au_mieux
def dans_icloud(chemin):
    if not MAC:
        return False
    from Foundation import NSFileManager, NSURL
    return bool(NSFileManager.defaultManager().isUbiquitousItemAtURL_(
        NSURL.fileURLWithPath_(chemin)))


def lire_paquet(chemin):
    """(octets, dernière trace) d'un document fait de plusieurs fichiers, ou None."""
    octets, date, pile = 0, 0, [chemin]
    while pile:
        try:
            with os.scandir(pile.pop()) as entrees:
                for e in entrees:
                    infos = e.stat(follow_symlinks=False)
                    if stat.S_ISDIR(infos.st_mode):
                        pile.append(e.path)
                    elif stat.S_ISREG(infos.st_mode):
                        if getattr(infos, "st_flags", 0) & SF_DATALESS:
                            return None
                        octets, date = octets + _place(infos), max(date, signe(infos))
        except OSError:  # illisible ou en plein changement : on ne sait pas, on s'abstient
            return None
    return octets, date


class Fichier:
    def __init__(self, chemin, infos, octets, date):
        self.ident = "o%d" % next(NUMEROS)
        self.chemin, self.octets, self.date = chemin, octets, date
        self.genre = None
        self._trace = self._decrire(infos, octets)

    @staticmethod
    def _decrire(infos, octets):
        if stat.S_ISDIR(infos.st_mode):
            return infos.st_ino, octets
        return infos.st_ino, infos.st_size, infos.st_mtime_ns

    def intact(self):
        """Vrai si rien n'a bougé ni changé depuis la recherche."""
        try:
            infos = os.lstat(self.chemin)
        except OSError:
            return False
        contenu = stat.S_ISDIR(infos.st_mode) and lire_paquet(self.chemin)
        return self._decrire(infos, contenu and contenu[0]) == self._trace


class Oublies:
    def __init__(self, maison=None, corbeille=mettre_a_la_corbeille, horloge=time.time):
        self._maison = maison or os.path.expanduser("~")
        self._corbeille = corbeille
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._fichiers, self._illisibles = [], 0

    # --- Recherche --------------------------------------------------------

    def chercher(self):
        """Retient tout ce qui n'a pas servi depuis la plus courte des périodes."""
        limite = self._horloge() - RECENT
        fichiers, actifs, vus, illisibles = [], set(), set(), 0
        telecharges = os.path.join(self._maison, "Downloads") + os.sep
        for chemin, infos in personnels(self._maison):
            if infos is None:
                illisibles += 1
                continue
            octets, date = _place(infos), signe(infos)
            if stat.S_ISDIR(infos.st_mode):
                contenu = not chemin.lower().endswith(PAS_UN_DOCUMENT) and lire_paquet(chemin)
                if not contenu:
                    continue
                octets, date = contenu
            if date > limite:
                actifs.add(os.path.dirname(chemin))
            elif (octets >= (MINI_TELECHARGE if chemin.startswith(telecharges) else MINI)
                    and infos.st_ino not in vus):
                vus.add(infos.st_ino)
                fichiers.append(Fichier(chemin, infos, octets, date))
        dessous = set()
        for dossier in actifs:
            while dossier != self._maison and dossier not in dessous:
                dessous.add(dossier)
                dossier = os.path.dirname(dossier)
        for f in fichiers:
            if f.chemin.lower().endswith(INSTALLATEURS) and venu_d_internet(f.chemin):
                f.genre = "installateurs"
            elif self._sert_encore(os.path.dirname(f.chemin), actifs, dessous):
                f.genre = "voisins"
            else:
                f.genre = "telechargements" if f.chemin.startswith(telecharges) else "fichiers"
        fichiers.sort(key=lambda f: -f.octets)
        with self._verrou:
            self._fichiers, self._illisibles = fichiers, illisibles

    def _sert_encore(self, dossier, actifs, dessous):
        """Du récent dans ce dossier ou plus bas, ou posé juste dans un de ses parents.

        « Movies » ou « Documents » contiennent toujours du récent : seuls comptent les
        dossiers que la personne a créés dedans.
        """
        morceaux = os.path.relpath(dossier, self._maison).split(os.sep)
        if len(morceaux) < 2:
            return False
        return dossier in dessous or any(
            os.path.join(self._maison, *morceaux[:n]) in actifs
            for n in range(2, len(morceaux)))

    # --- Affichage et tri -------------------------------------------------

    def trier(self, mois, sauf=()):
        """Ce qui n'a pas servi depuis `mois` mois, hors des chemins de `sauf`."""
        mois = mois if mois in MOIS else 6
        limite = self._horloge() - mois * JOURS
        with self._verrou:
            # Un fichier a pu partir depuis la recherche, avec les doublons par exemple.
            self._fichiers = [f for f in self._fichiers if os.path.lexists(f.chemin)]
            anciens = [f for f in self._fichiers if f.date <= limite]
            illisibles = self._illisibles
        retenus = [f for f in anciens if f.chemin not in sauf]
        categories, autres = [], 0
        for cle, titre, detail, precoche in CATEGORIES:
            liste = [f for f in retenus if f.genre == cle]
            autres += max(0, len(liste) - LISTE)
            categories.append({"cle": cle, "titre": titre, "detail": detail,
                               "precoche": precoche,
                               "octets": sum(f.octets for f in liste[:LISTE]),
                               "elements": [self._fiche(f) for f in liste[:LISTE]]})
        return {"mois": mois, "categories": categories, "autres": autres,
                "doubles": len(anciens) - len(retenus), "illisibles": illisibles}

    def _fiche(self, f):
        dossier, nom = os.path.split(f.chemin)
        return {"id": f.ident, "nom": nom, "octets": f.octets, "date": f.date,
                "lieu": "~" + dossier[len(self._maison):], "icloud": dans_icloud(f.chemin)}

    def montrer(self, ident):
        with self._verrou:
            chemin = next((f.chemin for f in self._fichiers if f.ident == ident), None)
        return reveler(chemin)

    def jeter(self, identifiants):
        """Met les fichiers choisis à la corbeille, sauf ceux qui ont changé depuis."""
        choisis = set(identifiants)
        with self._verrou:
            fichiers = [f for f in self._fichiers if f.ident in choisis]
        octets, partis, echecs = 0, set(), 0
        for f in fichiers:
            if f.intact() and self._corbeille(f.chemin):
                octets += f.octets
                partis.add(f.ident)
            else:
                echecs += 1
        with self._verrou:
            self._fichiers = [f for f in self._fichiers if f.ident not in partis]
        return {"octets": octets, "nombre": len(partis), "echecs": echecs}
