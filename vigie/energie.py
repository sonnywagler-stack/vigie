"""« Ce qui vide la batterie » : ce que prend chaque application quand le Mac est débranché.

macOS ne donne pas les watts d'une application. Vigie rapproche donc deux mesures : la
puissance que fournit la batterie, et l'impact énergétique de chaque application, celui du
Moniteur d'activité. Ce qui reste quand les applications ne font rien revient à l'écran, au
Wi-Fi et à macOS. C'est une estimation : elle se précise avec le temps passé sur batterie.

Rien ne quitte ce Mac, et tout s'efface après une semaine.
"""

import json
import os
import sys
import threading
import time
from collections import namedtuple

from vigie.causes import EXPLICATIONS

GARDEES = 7 * 24 * 60  # minutes conservées
PAUSE = 2              # minutes sans mesure : le Mac dormait, ou Vigie était fermée
REPRISE = 6 * 60       # au-delà, rien ne dit que le Mac n'a pas été rechargé entre-temps
COURTE = 10            # secondes : trop peu pour décrire une minute
FRAICHEUR = 150        # secondes pendant lesquelles une lecture des impacts reste valable
PAR_MINUTE = 6         # applications conservées par minute
MONTREES = 6           # applications nommées dans une décharge
PAR_IMPACT = .05       # watts par point d'impact, avant d'avoir assez mesuré ce Mac
CONFIANCE = 4800       # poids de cette valeur de départ face aux mesures
REPOS = 5              # watts supposés au repos, si macOS ne donne pas la puissance
SYSTEME = ("Affichage de macOS", "Noyau de macOS")  # le prix de l'écran, pas d'une application
VEILLE, FERMEE = 1, 2

# `debut` : la minute où le Mac a été débranché. `total` : l'impact de tout ce qui tournait,
# dont `systeme`. `arret` : ce qui a précédé cette minute, VEILLE ou FERMEE.
Minute = namedtuple("Minute", "debut charge watts systeme total arret apps")


def duree(minutes):
    h, m = divmod(int(minutes), 60)
    return "%d h %02d" % (h, m) if h and m else "%d h" % h if h else "%d min" % m


def moyenne(valeurs):
    valeurs = [v for v in valeurs if v is not None]
    return sum(valeurs) / len(valeurs) if valeurs else None


def etalonner(groupes):
    """Watts par point d'impact sur ce Mac : de combien la batterie débite en plus quand les
    applications travaillent plus. Comparé à l'intérieur d'une même décharge, car la
    luminosité de l'écran change de l'une à l'autre."""
    commun, carre = PAR_IMPACT * CONFIANCE, CONFIANCE
    for minutes in groupes:
        connues = [m for m in minutes if m.watts]
        # La batterie annonce sa puissance avec un peu de retard : cinq minutes le lissent.
        blocs = [(moyenne(m.total for m in connues[i:i + 5]),
                  moyenne(m.watts for m in connues[i:i + 5]))
                 for i in range(0, len(connues) - 4, 5)]
        if blocs:
            impact, watts = (moyenne(b[i] for b in blocs) for i in (0, 1))
            commun += sum((i - impact) * (w - watts) for i, w in blocs)
            carre += sum((i - impact) ** 2 for i, _ in blocs)
    return min(max(commun / carre, .01), .25)


def au_repos(minutes, facteur):
    """Watts que prend ce Mac sans ses applications, pendant cette décharge."""
    connues = [m for m in minutes if m.watts]
    if not connues:
        return REPOS
    watts = moyenne(m.watts for m in connues)
    return max(watts - facteur * moyenne(m.total for m in connues), watts / 5)


def partager(m, repos, facteur):
    """Les watts d'une minute : (total, {application: watts}, écran et macOS)."""
    prevus = repos + facteur * m.total
    watts = m.watts or prevus
    echelle = watts / prevus
    return (watts, {nom: echelle * facteur * v for nom, v in m.apps.items()},
            echelle * (repos + facteur * m.systeme))


def raconter(utilise, actives, parts):
    """(phrase, conseil) pour une décharge. `parts` : la plus gourmande d'abord."""
    if utilise < 3:
        return "Encore un peu tôt : l'estimation devient fiable après quelques pour cent.", ""
    phrases, conseil = [], ""
    vives = [p for p in parts if p["genre"] in ("app", "systeme")]
    app = next((p for p in vives if p["genre"] == "app"), None)
    if app and app["points"] >= 1:
        perdus = sum(p["points"] for p in parts if p["genre"] not in ("veille", "fermee"))
        gagnees = app["points"] * actives / max(perdus - app["points"], perdus / 5)
        if gagnees >= 5:
            gagnees = 5 * round(gagnees / 5)
            phrases.append("Sans %s, la batterie aurait tenu environ %s de plus."
                           % (app["nom"], duree(gagnees)))
        conseil = EXPLICATIONS.get(app["nom"], "")
    if vives and vives[0]["genre"] == "systeme":
        phrases.append("L'écran et macOS ont pris la plus grande part : baisser la luminosité "
                       "est souvent ce qui aide le plus.")
    for p in parts:
        if p["genre"] == "veille" and p["points"] >= 4 and p["points"] > p["minutes"] / 60:
            conseil = ("En veille, ce Mac a perdu %d %% en %s, c'est beaucoup : un accessoire "
                       "branché ou une application a pu l'empêcher de dormir."
                       % (round(p["points"]), duree(p["minutes"])))
    return " ".join(phrases), conseil


def analyser(depart, minutes, facteur):
    """Répartit la charge perdue depuis le débranchement. `minutes` : [(numéro, Minute)]."""
    arrets = {VEILLE: [0, 0], FERMEE: [0, 0]}  # points perdus, minutes
    charge, avant, actif = depart, None, 0
    for n, m in minutes:
        if m.arret and avant is not None:
            arrets[m.arret][0] += charge - m.charge
            arrets[m.arret][1] += n - avant - 1
        else:
            actif += charge - m.charge
        charge, avant = m.charge, n
    repos = au_repos([m for _, m in minutes], facteur)
    energie, apps, systeme = 0, {}, 0
    for _, m in minutes:
        watts, siennes, ecran = partager(m, repos, facteur)
        energie += watts
        systeme += ecran
        for nom, w in siennes.items():
            apps[nom] = apps.get(nom, 0) + w
    actif, nombre = max(0, actif), len(minutes)

    def part(genre, nom, w):
        return {"genre": genre, "nom": nom, "points": round(actif * w / energie, 2),
                "watts": round(w / nombre, 2)}
    connues = sorted(apps.items(), key=lambda a: -a[1])
    nommees = [(n, w) for n, w in connues[:MONTREES] if w >= .01 * energie]
    autres = energie - systeme - sum(w for _, w in nommees)
    parts = [part("app", n, w) for n, w in nommees] + [part("systeme", None, systeme)]
    parts += [{"genre": genre, "nom": None, "points": perdus, "minutes": m}
              for genre, (perdus, m) in (("veille", arrets[VEILLE]), ("fermee", arrets[FERMEE]))
              if perdus > 0]
    parts.sort(key=lambda p: -p["points"])
    if autres >= .01 * energie:
        parts.append(part("autres", None, autres))
    utilise = max(0, depart - charge)
    phrase, conseil = raconter(utilise, nombre, parts)
    return {"de": depart, "a": charge, "utilise": utilise, "actives": nombre, "parts": parts,
            "fin": minutes[-1][0], "phrase": phrase, "conseil": conseil,
            "watts": round(energie / nombre, 1)}


class Energie:
    def __init__(self, fichier=None, horloge=time.time):
        self._fichier, self._horloge = fichier, horloge
        self._verrou = threading.Lock()
        self._minutes, self._departs = {}, {}  # numéro: Minute ; débranchement: charge
        self._seance = self._numero = self._cours = None
        self._derniere = self._charge = self._lecture = None
        self._arret, self._branche, self._direct = 0, False, None
        self._ecrit = horloge()
        try:
            with open(fichier, encoding="utf-8") as f:
                garde = json.load(f)
            noms = garde["noms"]
            self._departs = {int(n): c for n, c in garde["departs"].items()}
            for numero, *chiffres, apps in garde["minutes"]:
                self._minutes[int(numero)] = Minute(*chiffres, {noms[i]: v for i, v in apps})
            if any(m.debut not in self._departs for m in self._minutes.values()):
                raise ValueError("débranchement inconnu")
        except (OSError, TypeError, ValueError, KeyError, IndexError, AttributeError):
            self._minutes, self._departs = {}, {}  # première ouverture, ou fichier abîmé

    # --- Enregistrement -----------------------------------------------------

    def ajouter(self, batterie):
        """L'état de la batterie, chaque seconde."""
        maintenant, charge = self._horloge(), batterie["pourcentage"]
        with self._verrou:
            rebranche = batterie["secteur"] and self._seance is not None
            if batterie["secteur"]:
                self._clore()
                self._seance, self._branche, self._direct = None, True, None
            else:
                self._suivre(int(maintenant // 60), maintenant, charge, batterie["watts"])
            ecrire = rebranche or self._seance and maintenant - self._ecrit >= 300
        if ecrire:
            self.enregistrer()

    def _suivre(self, numero, maintenant, charge, watts):
        if self._seance is None:
            avant = max(self._minutes, default=None)
            if (avant is not None and not self._branche and numero - avant <= REPRISE
                    and charge <= self._minutes[avant].charge):
                self._seance = self._minutes[avant].debut  # Vigie vient de rouvrir
                self._arret = FERMEE if numero - avant > PAUSE else 0
            else:
                self._debrancher(numero, charge)
        elif maintenant - self._derniere > 60 * PAUSE:
            self._clore()
            if charge > self._charge:  # rechargé en dormant
                self._debrancher(numero, charge)
            else:
                self._arret = VEILLE
        if numero != self._numero or self._cours is None:
            self._clore()
            self._numero = numero
            self._cours = {"duree": 0, "watts": [], "impacts": [], "cpu": {}, "lectures": 0}
        ecart = maintenant - self._derniere if self._derniere is not None else 1
        self._cours["duree"] += ecart if 0 < ecart < 30 else 1
        if watts and watts < 0:
            self._cours["watts"].append(-watts)
        self._derniere, self._charge = maintenant, charge

    def _debrancher(self, numero, charge):
        self._seance, self._arret, self._branche = numero, 0, False
        self._departs.setdefault(numero, charge)

    def sur_batterie(self):
        return self._seance is not None

    def applications(self, apps):
        """Le travail de chaque application, à défaut de connaître son impact énergétique."""
        with self._verrou:
            if self._cours is not None:
                self._cours["lectures"] += 1
                for a in apps:
                    self._cours["cpu"][a["nom"]] = self._cours["cpu"].get(a["nom"], 0) + a["cpu"]

    def impacts(self, lus):
        """Impact énergétique de chaque application, {nom ou None: valeur}."""
        with self._verrou:
            self._lecture = (self._horloge(), lus)
            if self._cours is not None:
                self._cours["impacts"].append(lus)

    def _clore(self):
        c, self._cours = self._cours, None
        if c and c["duree"] >= COURTE:
            self._minutes[self._numero] = self._resumer(c)
            self._arret = 0
            limite = self._numero - GARDEES
            for vieille in [n for n in self._minutes if n <= limite]:
                del self._minutes[vieille]
            utiles = {m.debut for m in self._minutes.values()} | {self._seance}
            self._departs = {n: v for n, v in self._departs.items() if n in utiles}

    def _resumer(self, c):
        if c["impacts"]:
            lus = {}
            for lecture in c["impacts"]:
                for nom, v in lecture.items():
                    lus[nom] = lus.get(nom, 0) + v / len(c["impacts"])
        elif self._lecture and self._horloge() - self._lecture[0] <= FRAICHEUR:
            lus = self._lecture[1]
        else:
            lus = {nom: v / c["lectures"] for nom, v in c["cpu"].items()}
        apps = sorted(((n, round(v, 1)) for n, v in lus.items() if n and n not in SYSTEME),
                      key=lambda a: -a[1])
        watts = moyenne(c["watts"])
        return Minute(self._seance, self._charge, watts and round(watts, 2),
                      round(sum(lus.get(n, 0) for n in SYSTEME), 1), round(sum(lus.values()), 1),
                      self._arret, {n: v for n, v in apps[:PAR_MINUTE] if v >= .3})

    def enregistrer(self):
        self._ecrit = self._horloge()
        if not self._fichier:
            return
        noms = {}
        with self._verrou:
            garde = {"departs": self._departs, "minutes": [
                [n, *m[:-1], [[noms.setdefault(a, len(noms)), v] for a, v in m.apps.items()]]
                for n, m in sorted(self._minutes.items())], "noms": list(noms)}
        try:
            os.makedirs(os.path.dirname(self._fichier), exist_ok=True)
            with open(self._fichier + ".tmp", "w", encoding="utf-8") as f:
                json.dump(garde, f, separators=(",", ":"))
            os.replace(self._fichier + ".tmp", self._fichier)
        except OSError as e:
            print("Énergie non enregistrée :", repr(e), file=sys.stderr)

    # --- Lecture --------------------------------------------------------------

    def _seances(self):
        """({débranchement: [(numéro, Minute)]}, {débranchement: charge}, séance en cours)."""
        with self._verrou:
            connues, departs = dict(self._minutes), dict(self._departs)
            if self._cours and self._cours["duree"] >= COURTE:
                connues[self._numero] = self._resumer(self._cours)
            en_cours = self._seance
        groupes = {}
        for n, m in sorted(connues.items()):
            groupes.setdefault(m.debut, []).append((n, m))
        return groupes, departs, en_cours

    @staticmethod
    def _facteur(groupes):
        return etalonner([[m for _, m in g] for g in groupes.values()])

    def decharges(self, ident=None):
        """Ce que montre la page : les décharges de la semaine, et le détail de l'une d'elles."""
        groupes, departs, en_cours = self._seances()
        facteur, toutes = self._facteur(groupes), []
        for debut, minutes in groupes.items():
            s = analyser(departs[debut], minutes, facteur)
            actuelle = debut == en_cours
            if s["utilise"] >= 2 or actuelle:
                toutes.append(dict(s, debut=debut, en_cours=actuelle))
        toutes.reverse()
        vue = next((s for s in toutes if s["debut"] == ident), None) or next(
            # Juste après avoir débranché, la décharge d'avant en dit plus long.
            (s for s in toutes if s["utilise"] >= 1 or s["actives"] >= 10),
            toutes[0] if toutes else None)
        if vue:
            vue = dict(vue, **self._courbe(groupes[vue["debut"]], facteur))
        for s in toutes:
            app = next((p for p in s.pop("parts") if p["genre"] == "app"), None)
            s["nom"] = app and app["nom"]
        return {"decharges": toutes, "vue": vue, "sur_batterie": en_cours is not None}

    @staticmethod
    def _courbe(minutes, facteur):
        repos, noms, points = au_repos([m for _, m in minutes], facteur), {}, []
        for n, m in minutes:
            watts, apps, _ = partager(m, repos, facteur)
            points.append([n, m.charge, round(watts, 1), m.arret,
                           [[noms.setdefault(a, len(noms)), round(w, 2)]
                            for a, w in apps.items()]])
        return {"points": points, "noms": list(noms)}

    def en_ce_moment(self):
        """Les watts de chaque application ces dernières minutes, ou None sur secteur."""
        with self._verrou:
            if self._seance is None:
                return None
            cle = (self._numero, self._lecture and self._lecture[0])
            if self._direct and self._direct[0] == cle:
                return self._direct[1]
        groupes, _, en_cours = self._seances()
        minutes = [m for _, m in groupes.get(en_cours, [])]
        r = None
        if minutes:
            facteur = self._facteur(groupes)
            repos = au_repos(minutes, facteur)
            r = self._moyenne([partager(m, repos, facteur) for m in minutes[-3:]], 6)
            with self._verrou:
                self._direct = (cle, r)
        return r

    @staticmethod
    def _moyenne(partages, nombre):
        apps = {}
        for _, siennes, _ in partages:
            for nom, w in siennes.items():
                apps[nom] = apps.get(nom, 0) + w / len(partages)
        return {"systeme": round(moyenne(s for _, _, s in partages), 2),
                "apps": [{"nom": n, "watts": round(w, 2)} for n, w in sorted(
                    apps.items(), key=lambda a: -a[1])[:nombre] if w >= .05]}

    def a_chaque_point(self, serie):
        """[[nom, watts], …] pour chaque point d'une courbe, None sur secteur."""
        groupes, _, _ = self._seances()
        facteur, connues = self._facteur(groupes), {}
        for g in groupes.values():
            repos = au_repos([m for _, m in g], facteur)
            connues.update((n, partager(m, repos, facteur)) for n, m in g)
        pas, debut = serie["pas"] // 60, serie["debut"] // 60
        points = []
        for i in range(len(next(iter(serie["valeurs"].values())))):
            siennes = [connues[k] for k in range(debut + i * pas, debut + (i + 1) * pas)
                       if k in connues]
            points.append([[a["nom"], a["watts"]] for a in self._moyenne(siennes, 3)["apps"]]
                          if siennes else None)
        return points
