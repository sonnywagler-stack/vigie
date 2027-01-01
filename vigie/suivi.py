"""« Préviens-moi quand c'est fini » : suit le travail d'une application jusqu'à sa fin.

Vigie ne sait pas ce que fait une application, seulement combien elle travaille et si elle
tourne encore. Deux fins se reconnaissent donc :
- elle s'est arrêtée : c'est la fin d'une commande comme ffmpeg, ou d'un script ;
- elle est retombée au calme après avoir travaillé : c'est la fin d'un export dans un
  logiciel qui reste ouvert. Là, Vigie suppose, et le dit.

Un script lance souvent d'autres programmes l'un après l'autre. Tant que celui qui les lance
tourne, le travail n'est pas fini.
"""

import re
import threading
import time

from vigie.energie import duree

MAXIMUM = 5          # applications suivies à la fois
DUREE = 86400        # un suivi oublié s'arrête après un jour
TROU = 30            # secondes sans lecture : le Mac dormait
AU_TRAVAIL = 10      # % d'un cœur : en dessous, une application ouverte ne fait rien
TRAVAIL = 20         # secondes de travail sans lesquelles une accalmie ne veut rien dire
DISPARUE = {True: 12, False: 20}  # secondes d'absence avant de conclure (logiciel, commande)
RELAIS = 300         # patience quand le script qui lance les commandes tourne encore
EFFACER = 600        # une fin annoncée reste affichée ce temps
# Ce qui ne finit jamais.
EXCLUES = ("Affichage de macOS", "Noyau de macOS", "Réseau de macOS", "Vigie", "launchd")
SCRIPTS = re.compile(r"python|node$|ruby|perl|java$|make$|php|deno|bun$|rscript", re.I)


class Tache:
    """Une application suivie."""

    def __init__(self, nom, logiciel, maintenant):
        self.nom, self.logiciel, self.depuis = nom, logiciel, maintenant
        self.cpu, self.pic, self.travail = 0, 0, 0
        self._lectures = []   # (date, cpu), depuis le dernier trou
        self._ouvriers, self._reels = set(), False  # processus dont on attend la fin
        self._anciens = None  # ceux qui tournaient déjà à la première lecture
        self._parents, self._connus = set(), set()
        self._vide = None     # depuis quand plus rien ne tourne

    def seuil(self):
        """En dessous, l'application est au calme. Dépend de ce qu'elle a montré."""
        return min(30, max(4, self.pic / 5))

    def patience(self, relais=False):
        """Un long travail a droit à de plus longues pauses."""
        if relais:
            return RELAIS
        return (min(90, max(30, self.travail * .05)) if self.logiciel
                else min(RELAIS, max(45, self.travail * .1)))

    def _recenser(self, processus, parent):
        tous = {p["pid"] for p in processus}
        if self.logiciel:
            self._ouvriers = tous
            return
        if self._anciens is None:
            self._anciens = tous
        # Un serveur Python qui attend dans son coin n'est pas le script dont on guette la fin.
        actifs = {p["pid"] for p in processus if p["cpu"] >= AU_TRAVAIL} | tous - self._anciens
        if actifs and not self._reels:
            self._ouvriers, self._reels = set(), True
        self._ouvriers |= actifs if self._reels else tous
        for pid in self._ouvriers - self._connus:
            self._connus.add(pid)
            trouve = parent(pid)
            if trouve and SCRIPTS.match(trouve[1]):
                self._parents.add(trouve[0])

    def lire(self, maintenant, processus, presents, parent):
        """Une lecture, toutes les trois secondes. Renvoie (fin, comment) ou None."""
        if self._lectures and maintenant - self._lectures[-1][0] > TROU:
            self._lectures, self._vide = [], None
        self._recenser(processus, parent)
        self.cpu = cpu = sum(p["cpu"] for p in processus)
        if self._lectures and cpu > self.seuil():
            self.travail += maintenant - self._lectures[-1][0]
        self._lectures = [x for x in self._lectures if x[0] > maintenant - RELAIS - 10]
        self._lectures.append((maintenant, cpu))
        recentes = [v for _, v in self._lectures[-5:]]
        if len(recentes) == 5:  # un pic isolé, à l'ouverture d'un menu, ne compte pas
            self.pic = max(self.pic, sum(recentes) / 5)

        vivants = self._ouvriers & presents
        relais = not vivants and bool(self._parents & presents)
        if not vivants and not relais:
            self._vide = self._vide or maintenant
            if maintenant - self._vide >= DISPARUE[self.logiciel]:
                return self._vide, "fermee" if self.logiciel else "terminee"
            return None
        self._vide = None
        debut = maintenant - self.patience(relais)
        fenetre = [x for x in self._lectures if x[0] >= debut]
        if (self.travail >= TRAVAIL and self.pic >= AU_TRAVAIL
                and self._lectures[0][0] <= debut and cpu <= self.seuil()
                and sum(v for _, v in fenetre) / len(fenetre) <= self.seuil()):
            return next(t for t, v in fenetre if v <= self.seuil()), "calme"
        return None

    def etat(self):
        if self.travail < TRAVAIL and self.cpu < AU_TRAVAIL:
            return "attente"
        return "travail" if self.cpu > self.seuil() else "calme"


def heure(f):
    return time.strftime("%H:%M", time.localtime(f["fin"]))


def annoncer(fins, nommer=lambda nom: nom):
    """(titre, détail) d'une ou de plusieurs fins."""
    if len(fins) > 1:
        return ("%d applications ont fini" % len(fins),
                ", ".join("%s à %s" % (nommer(f["nom"]), heure(f)) for f in fins))
    f = fins[0]
    titre = {"fermee": "%s s'est fermé", "terminee": "%s a terminé",
             "calme": "%s semble avoir fini"}[f["comment"]] % nommer(f["nom"])
    passe = f["fin"] - f["depuis"]
    return titre, ("Au calme depuis %s" if f["comment"] == "calme" else "À %s") % heure(f) + (
        ", après %s de suivi." % duree(passe / 60) if passe >= 60 else ".")


class Suivi:
    def __init__(self, horloge=time.time):
        self._horloge, self._verrou = horloge, threading.Lock()
        self._taches, self._finies, self._nouvelles = {}, [], []
        self._presentes, self._logiciels = set(), set()

    def lire(self, procs, noms, dossiers, parent):
        """Chaque liste de processus. `noms` : {pid: application}, `dossiers` : {nom: .app}."""
        if not procs:
            return  # lecture ratée : rien ne dit que tout s'est arrêté
        maintenant = self._horloge()
        with self._verrou:
            self._presentes = set(noms.values())
            # Python se présente comme un logiciel, mais c'est un script qui tourne.
            self._logiciels = {n for n, d in dossiers.items() if not d.endswith("/Python.app")}
            suivis = {nom: [] for nom in self._taches}
            for p in procs:
                if noms.get(p["pid"]) in suivis:
                    suivis[noms[p["pid"]]].append(p)
            presents = {p["pid"] for p in procs}
            for nom, processus in suivis.items():
                tache = self._taches[nom]
                fin = tache.lire(maintenant, processus, presents, parent)
                if fin:
                    self._nouvelles.append({"nom": nom, "depuis": tache.depuis, "fin": fin[0],
                                            "comment": fin[1], "effacer": None})
                    self._finies = [f for f in self._finies if f["nom"] != nom]
                    self._finies.append(self._nouvelles[-1])
                if fin or maintenant - tache.depuis > DUREE:
                    del self._taches[nom]

    def suivre(self, nom):
        with self._verrou:
            if (nom in EXCLUES or nom not in self._presentes
                    or nom not in self._taches and len(self._taches) >= MAXIMUM):
                return False
            self._finies = [f for f in self._finies if f["nom"] != nom]
            self._taches.setdefault(nom, Tache(nom, nom in self._logiciels, self._horloge()))
            return True

    def arreter(self, nom):
        """Ne plus suivre une application, ou ne plus montrer qu'elle a fini."""
        with self._verrou:
            self._taches.pop(nom, None)
            self._finies = [f for f in self._finies if f["nom"] != nom]

    def occupe(self):
        """Un travail suivi est-il en cours ? Simplement attendre n'en est pas un."""
        with self._verrou:
            return any(t.etat() != "attente" for t in self._taches.values())

    def nouvelles(self):
        """Les fins pas encore annoncées. Chacune n'est donnée qu'une fois."""
        with self._verrou:
            nouvelles, self._nouvelles = self._nouvelles, []
            return nouvelles

    def vues(self):
        """Les fins ont été vues : elles peuvent bientôt s'effacer."""
        with self._verrou:
            for f in self._finies:
                f["effacer"] = f["effacer"] or self._horloge() + EFFACER

    def etat(self):
        with self._verrou:
            self._finies = [f for f in self._finies
                            if not f["effacer"] or f["effacer"] > self._horloge()]
            return {
                "apps": [{"nom": t.nom, "cpu": t.cpu, "depuis": t.depuis, "etat": t.etat()}
                         for t in self._taches.values()],
                "finies": [dict(zip(("titre", "detail"), annoncer([f])), nom=f["nom"],
                                heure=heure(f))
                           for f in reversed(self._finies)],
                "exclues": EXCLUES}
