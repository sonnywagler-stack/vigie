"""« Pourquoi ça a ramé ? » : ce qui occupait ce Mac, minute par minute, depuis 24 heures.

Vigie ne garde que des noms d'applications et des chiffres, dans un petit fichier qui
reste sur ce Mac et oublie tout après un jour.
"""

import json
import os
import sys
import threading
import time
from collections import namedtuple

DUREE = 24 * 60      # minutes conservées
TROU = 30            # secondes sans mesure : le Mac dormait, ou Vigie était fermée
CHARGE = 85          # à partir de ce niveau, le processeur n'a plus de marge
ASSEZ = 20           # secondes sans marge dans une minute pour que ça se sente
ECHANGE = 200        # Mo de mémoire écrits sur le disque en une minute
PAUSE = 2            # minutes calmes qui n'interrompent pas un ralentissement
MONTRES = 10         # ralentissements listés
PAR_MINUTE = {"apps": 4, "memoires": 3}
PRESSIONS = {"elevee": 1, "critique": 2}

# `apps` : {nom: part du processeur entier, en %}. `memoires` : {nom: Mo}. `total` : la part
# de toutes les applications réunies, pour savoir si celles qu'on nomme suffisent à expliquer.
Minute = namedtuple("Minute", "cpu occupe pression chaleur echange total apps memoires")

# Ce qu'il faut savoir quand le responsable n'est pas une application qu'on a ouverte.
EXPLICATIONS = {
    "Spotlight": "macOS indexait vos fichiers pour la recherche. Cela s'arrête tout seul.",
    "Time Machine": "macOS faisait une sauvegarde. Cela s'arrête tout seul.",
    "Analyse de Photos": "macOS analysait vos photos et vos vidéos. Cela s'arrête tout seul.",
    "Mise à jour de macOS": "macOS préparait une mise à jour.",
    "Téléchargements de macOS": "macOS téléchargeait des fichiers.",
    "iCloud": "macOS synchronisait vos fichiers avec iCloud.",
    "XProtect": "macOS cherchait des logiciels malveillants. Cela s'arrête tout seul.",
    "Affichage de macOS": "Beaucoup de fenêtres, d'animations ou un grand écran externe "
                          "donnent du travail à l'affichage.",
    "Pages web": "Une page ouverte dans Safari, ou dans une application qui affiche du web, "
                 "travaillait beaucoup.",
    "Vigie": "C'était Vigie elle-même, pendant une analyse ou une recherche.",
}


def nombre(v):
    return ("%.1f" % v).replace(".", ",") if v < 10 else "%d" % round(v)


def taille(mo):
    """« 640 Mo », « 9,8 Go » : la mémoire se compte en 1024, comme ailleurs dans Vigie."""
    octets = mo * 10 ** 6
    return ("%d Mo" % round(octets / 2 ** 20) if octets < 2 ** 30
            else nombre(octets / 2 ** 30) + " Go")


def enumerer(morceaux):
    return " et ".join([", ".join(morceaux[:-1]), morceaux[-1]] if len(morceaux) > 1
                       else morceaux)


def raisons(m):
    """Ce qui a pu ralentir le Mac pendant cette minute, le plus grave d'abord."""
    return [cause for cause, vrai in (
        ("chaleur", m.chaleur >= 2),
        ("ram", m.pression == 2 or m.pression == 1 and m.echange >= ECHANGE),
        ("cpu", m.occupe >= ASSEZ)) if vrai]


def moyennes(minutes, champ):
    """[(nom, moyenne)] des applications sur ces minutes, la plus gourmande d'abord."""
    sommes = {}
    for m in minutes:
        for nom, v in getattr(m, champ).items():
            sommes[nom] = sommes.get(nom, 0) + v
    return sorted(((n, v / len(minutes)) for n, v in sommes.items()), key=lambda x: -x[1])


def expliquer(cause, minutes):
    """(application responsable ou None, phrase, conseil) pour un ralentissement."""
    if cause == "ram":
        sommets = {}
        for m in minutes:
            for nom, v in m.memoires.items():
                sommets[nom] = max(v, sommets.get(nom, 0))
        apps = sorted(sommets.items(), key=lambda x: -x[1])
        phrase = ("%s occupait %s de mémoire" % (apps[0][0], taille(apps[0][1]))
                  if apps else "La mémoire était pleine")
        if len(apps) > 1:
            phrase += ", devant " + enumerer(["%s (%s)" % (n, taille(v)) for n, v in apps[1:3]])
        echange = sum(m.echange for m in minutes)
        if echange >= ECHANGE:
            phrase += (". Faute de place, macOS a écrit %s de mémoire sur le disque, bien plus "
                       "lent" % taille(echange))
        return (apps[0][0] if apps else None, phrase + ".",
                "Quitter une application dont vous ne vous servez pas libère sa mémoire.")
    apps = moyennes(minutes, "apps")
    # Les deux mesures n'ont pas le même rythme : la somme des applications peut dépasser.
    vu = sum(m.total for m in minutes) / len(minutes)
    travail = max(vu, sum(m.cpu for m in minutes) / len(minutes), 1)
    parts = [(n, 100 * v / travail) for n, v in apps]
    conseil = ("macOS a ralenti le processeur pour le refroidir. Une surface dure et un endroit "
               "frais l'aident." if cause == "chaleur" else "")
    if not parts or vu < travail / 2 and parts[0][1] < 30:
        return None, ("Le travail venait surtout de tâches très courtes ou internes à macOS, que "
                      "Vigie ne sait pas nommer."), conseil
    nom, part = parts[0]
    # Pas de chiffre ici : la page montre à côté la part de chacune, à la minute choisie.
    if part >= 50:
        phrase = "%s faisait %s du travail du processeur." % (
            nom, "l'essentiel" if part >= 75 else "plus de la moitié")
    else:
        phrase = "Plusieurs applications travaillaient à la fois, surtout %s." % enumerer(
            [n for n, p in parts[:3] if p >= 5] or [nom])
    return nom, phrase, " ".join(filter(None, (EXPLICATIONS.get(nom), conseil)))


class Causes:
    def __init__(self, fichier=None, horloge=time.time, coeurs=1):
        self._fichier, self._horloge, self._coeurs = fichier, horloge, coeurs or 1
        self._verrou = threading.Lock()
        self._minutes = {}  # numéro de la minute: Minute
        self._numero = self._cours = self._derniere = self._echange = None
        self._ecrit = horloge()
        try:
            with open(fichier, encoding="utf-8") as f:
                garde = json.load(f)
            noms = garde["noms"]
            for numero, *chiffres, apps, memoires in garde["minutes"]:
                self._minutes[int(numero)] = Minute(
                    *chiffres, *({noms[i]: v for i, v in liste} for liste in (apps, memoires)))
        except (OSError, TypeError, ValueError, KeyError, IndexError):
            self._minutes = {}  # première ouverture, ou fichier abîmé

    # --- Enregistrement -----------------------------------------------------

    def ajouter(self, cpu, pression, chaleur, echange):
        """Une mesure, chaque seconde ou presque : un Mac débordé en fait moins."""
        maintenant = self._horloge()
        with self._verrou:
            numero = int(maintenant // 60)
            if numero != self._numero:
                self._clore(numero)
            c, avant = self._cours, self._derniere
            duree = maintenant - avant if avant is not None else 1
            duree = duree if 0 < duree < TROU else 1
            self._derniere = maintenant
            c["duree"] += duree
            c["cpu"] += duree * cpu
            c["occupe"] += duree * (cpu >= CHARGE)
            c["pression"] = max(c["pression"], PRESSIONS.get(pression, 0))
            c["chaleur"] = max(c["chaleur"], chaleur or 0)
            if self._echange is not None:
                c["echange"] += max(0, echange - self._echange)
            self._echange = echange
        if maintenant - self._ecrit >= 300:
            self.enregistrer()

    def applications(self, apps):
        """Ce que fait chaque application, toutes les quelques secondes."""
        with self._verrou:
            c = self._cours
            if c is None:
                return
            c["lectures"] += 1
            for a in apps:
                for champ, v in (("apps", a["cpu"] / self._coeurs),
                                 ("memoires", a["memoire"] / 1e6)):
                    c[champ][a["nom"]] = c[champ].get(a["nom"], 0) + v

    def _clore(self, numero):
        if self._cours and self._cours["duree"]:
            self._minutes[self._numero] = self._resumer(self._cours)
        for vieille in [n for n in self._minutes if n <= numero - DUREE]:
            del self._minutes[vieille]
        self._numero = numero
        self._cours = dict.fromkeys(
            ("duree", "cpu", "occupe", "pression", "chaleur", "echange", "lectures"), 0)
        self._cours.update(apps={}, memoires={})

    @staticmethod
    def _resumer(c):
        lectures = c["lectures"] or 1
        gardes = [{n: round(v / lectures) for n, v in sorted(
            c[champ].items(), key=lambda x: -x[1])[:PAR_MINUTE[champ]] if v / lectures >= .5}
            for champ in ("apps", "memoires")]
        return Minute(round(c["cpu"] / c["duree"]), round(c["occupe"]), c["pression"],
                      c["chaleur"], round(c["echange"] / 1e6),
                      round(sum(c["apps"].values()) / lectures), *gardes)

    def _connues(self):
        with self._verrou:
            connues = dict(self._minutes)
            if self._cours and self._cours["duree"]:
                connues[self._numero] = self._resumer(self._cours)
        return connues

    def enregistrer(self):
        self._ecrit = self._horloge()
        if not self._fichier:
            return
        with self._verrou:
            minutes = sorted(self._minutes.items())
        noms = {}
        lignes = [[n, *m[:-2], *([[noms.setdefault(a, len(noms)), v] for a, v in d.items()]
                                 for d in (m.apps, m.memoires))] for n, m in minutes]
        try:
            os.makedirs(os.path.dirname(self._fichier), exist_ok=True)
            with open(self._fichier + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"noms": list(noms), "minutes": lignes}, f, separators=(",", ":"))
            os.replace(self._fichier + ".tmp", self._fichier)
        except OSError as e:
            print("Causes non enregistrées :", repr(e), file=sys.stderr)

    # --- Lecture --------------------------------------------------------------

    def ralentissements(self):
        """Les moments où ça a pu ramer, du plus ancien au plus récent."""
        connues, groupes = self._connues(), []
        for n in sorted(connues):
            if raisons(connues[n]):
                if groupes and n - groupes[-1][-1] <= PAUSE + 1:
                    groupes[-1].append(n)
                else:
                    groupes.append([n])
        episodes = []
        for lentes in groupes:
            minutes = [connues[n] for n in lentes]
            vues = {c for m in minutes for c in raisons(m)}
            cause = next(c for c in ("chaleur", "ram", "cpu") if c in vues)
            nom, phrase, conseil = expliquer(
                cause, [m for m in minutes if cause in raisons(m)])
            seule = len(lentes) == 1 and cause == "cpu"
            episodes.append({
                "debut": lentes[0], "fin": lentes[-1], "cause": cause, "nom": nom,
                "secondes": minutes[0].occupe if seule else 60 * (lentes[-1] - lentes[0] + 1),
                "pic": max(lentes, key=lambda n: (cause in raisons(connues[n]), connues[n].cpu)),
                "phrase": phrase, "conseil": conseil})
        return episodes

    def pire_minute(self, instant, duree):
        """La minute à montrer pour un point de courbe qui en résume plusieurs. En secondes."""
        connues, debut = self._connues(), int(instant // 60)
        minutes = [n for n in range(debut, debut + max(1, int(duree // 60))) if n in connues]
        return 60 * max(minutes, default=debut,
                        key=lambda n: (bool(raisons(connues[n])), connues[n].cpu))

    def journee(self, journal):
        """Tout ce que montre la page : les courbes, les applications et les ralentissements."""
        serie = journal.serie(("cpu", "ram"), DUREE, 1)
        debut, connues = serie["debut"] // 60, self._connues()
        numeros = {}
        listes = {champ: [[[numeros.setdefault(nom, len(numeros)), v]
                           for nom, v in getattr(connues[n], champ).items()]
                          if n in connues else None
                          for n in range(debut, debut + len(serie["valeurs"]["cpu"]))]
                  for champ in ("apps", "memoires")}
        tous = self.ralentissements()
        for e in sorted(tous, key=lambda e: -e["secondes"])[:MONTRES]:
            e["liste"] = True
        premiere = min(connues, default=debut)
        return {"debut": debut, **serie["valeurs"], **listes, "noms": list(numeros),
                "ralentissements": tous,
                # Vigie vient d'être installée, ou le Mac d'être rallumé.
                "depuis": premiere if premiere > debut + 120 else None}

    def a_chaque_point(self, champ, serie):
        """[[nom, valeur], …] pour chaque point d'une courbe, None si rien n'est connu."""
        connues, pas = self._connues(), serie["pas"] // 60
        debut, nombre_points = serie["debut"] // 60, len(next(iter(serie["valeurs"].values())))
        points = []
        for n in range(debut, debut + pas * nombre_points, pas):
            minutes = [connues[k] for k in range(n, n + pas) if k in connues]
            points.append(moyennes(minutes, champ)[:3] if minutes else None)
        return points
