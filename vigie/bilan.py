"""Bilan des 7 derniers jours : disque, réseau, et applications les plus gourmandes.

Tout reste sur ce Mac, dans deux petits fichiers : un résumé par jour, et la taille
des dossiers à chaque analyse du stockage.
"""

import json
import os
import sys
import threading
import time

from vigie.nettoyage import NUMEROS, SEMAINE, reveler

GARDES = 15          # jours et analyses conservés : cette semaine et la précédente
PAR_JOUR = 40        # applications conservées par jour
MONTRES = 8          # lignes affichées dans chaque liste
ECART = 100 * 10 ** 6  # en dessous, un dossier n'a pas vraiment bougé
STABLE = 10 ** 9     # idem pour le disque entier, dont macOS arrondit la place libre
TROU = 30            # secondes sans mesure : le Mac dormait, ou Vigie était fermée
COMPTEURS = ("suivi", "travail", "recu", "envoye", "sur_batterie", "perdu")


def go(octets):
    """« 12 Go », « 3,4 Go » : pour les phrases écrites ici."""
    v = octets / 1e9
    return ("%d Go" % round(v) if v >= 10 else ("%.1f" % v).replace(".", ",") + " Go")


def _lire(fichier, defaut):
    try:
        with open(fichier, encoding="utf-8") as f:
            valeur = json.load(f)
        return valeur if isinstance(valeur, type(defaut)) else defaut
    except (OSError, TypeError, ValueError):
        return defaut  # première ouverture, ou fichier abîmé


def _ecrire(fichier, valeur):
    try:
        os.makedirs(os.path.dirname(fichier), exist_ok=True)
        with open(fichier + ".tmp", "w", encoding="utf-8") as f:
            json.dump(valeur, f, separators=(",", ":"))
        os.replace(fichier + ".tmp", fichier)
    except OSError as e:
        print("Bilan non enregistré :", repr(e), file=sys.stderr)


class Bilan:
    def __init__(self, dossier=None, horloge=time.time, maison=None):
        self._horloge = horloge
        self._maison = maison or os.path.expanduser("~")
        self._verrou = threading.Lock()
        self._fichiers = dossier and [os.path.join(dossier, n) for n in (
            "bilan.json", "analyses.json")]
        jours, releves = ([_lire(f, d) for f, d in zip(self._fichiers, ({}, []))]
                          if dossier else ({}, []))
        self._jours = {j: v for j, v in jours.items()
                       if isinstance(v, dict) and isinstance(v.get("apps"), dict)}
        self._releves = [r for r in releves if isinstance(r, dict) and "lieux" in r]
        self._dossiers = {}   # nom d'une application: son emplacement, pour l'icône
        self._numeros = {}    # chemin montré: son numéro pour l'interface
        self._derniere = self._derniere_apps = None
        self._charge = None   # dernier niveau de batterie lu, hors secteur
        self._ecrit = horloge()

    # --- Enregistrement -----------------------------------------------------

    @staticmethod
    def _date(instant):
        return time.strftime("%Y-%m-%d", time.localtime(instant))

    def _jour(self, instant):
        date = self._date(instant)
        if date not in self._jours:
            self._jours[date] = dict(dict.fromkeys(COMPTEURS, 0), debut=None, fin=None, apps={})
            for vieux in sorted(self._jours)[:-GARDES]:
                del self._jours[vieux]
        return self._jours[date]

    def _ecoule(self, avant, maintenant):
        """Temps depuis la mesure d'avant, 0 si le Mac a dormi entre les deux."""
        duree = maintenant - avant if avant is not None else 0
        return duree if 0 < duree < TROU else 0

    def amorcer(self, minutes, total):
        """Première ouverture : reprend les 24 dernières heures de l'historique."""
        with self._verrou:
            if self._jours:
                return
            for minute, v in sorted(minutes.items()):
                j = self._jour(minute * 60)
                j["suivi"] += 60
                j["travail"] += 60 * (v["cpu"] or 0) / 100
                j["recu"] += 60 * (v["recu"] or 0)
                j["envoye"] += 60 * (v["envoye"] or 0)
                if v["disque"] is not None:
                    j["fin"] = int(total * v["disque"] / 100)
                    j["debut"] = j["debut"] or j["fin"]

    def ajouter(self, cpu, recu, envoye, utilise, batterie):
        """Une mesure, chaque seconde."""
        maintenant = self._horloge()
        with self._verrou:
            j, duree = self._jour(maintenant), self._ecoule(self._derniere, maintenant)
            self._derniere = maintenant
            j["suivi"] += duree
            j["travail"] += duree * cpu / 100
            j["recu"] += duree * recu
            j["envoye"] += duree * envoye
            if utilise:
                j["debut"], j["fin"] = j["debut"] or utilise, utilise
            charge = batterie["pourcentage"] if batterie and not batterie["secteur"] else None
            if charge is not None and self._charge is not None and duree:
                j["sur_batterie"] += duree
                j["perdu"] += max(0, self._charge - charge)
            self._charge = charge
        if maintenant - self._ecrit >= 600:
            self.enregistrer()

    def applications(self, apps, dossiers, coeurs):
        """Ce que fait chaque application, toutes les quelques secondes."""
        maintenant = self._horloge()
        with self._verrou:
            duree = self._ecoule(self._derniere_apps, maintenant)
            self._derniere_apps = maintenant
            self._dossiers.update(dossiers)
            if not duree:
                return
            connues = self._jour(maintenant)["apps"]
            for a in apps:
                if a["cpu"] < 0.1 and a["nom"] not in connues:
                    continue
                c = connues.setdefault(a["nom"], [0, 0, 0])
                c[0] += duree * a["cpu"] / 100 / coeurs
                c[1] += duree * a["memoire"]
                c[2] += duree

    def relever(self, releve):
        """Garde la taille des dossiers. Une seule analyse par jour : la dernière."""
        if not releve:
            return
        with self._verrou:
            jour = self._date(releve["date"])
            self._releves = [r for r in self._releves if self._date(r["date"]) != jour]
            self._releves = (self._releves + [releve])[-GARDES:]
            if self._fichiers:
                _ecrire(self._fichiers[1], self._releves)

    def enregistrer(self):
        self._ecrit = self._horloge()
        with self._verrou:
            if not self._fichiers:
                return
            _ecrire(self._fichiers[0], {date: dict(j, apps={
                nom: [round(x) for x in c] for nom, c in sorted(
                    j["apps"].items(), key=lambda x: -x[1][0])[:PAR_JOUR]})
                for date, j in self._jours.items()})

    def dernier_releve(self):
        with self._verrou:
            return self._releves[-1] if self._releves else None

    # --- Lecture --------------------------------------------------------------

    def _fenetre(self, maintenant, debut):
        """Les 7 jours qui se terminent `debut` jours avant aujourd'hui, None si inconnus."""
        t = time.localtime(maintenant)
        dates = [self._date(time.mktime((t.tm_year, t.tm_mon, t.tm_mday - n, 12, 0, 0, 0, 0, -1)))
                 for n in range(debut + 6, debut - 1, -1)]
        return [(d, self._jours.get(d)) for d in dates]

    def resume(self):
        maintenant = self._horloge()
        with self._verrou:
            jours = self._fenetre(maintenant, 0)
            connus = [j for _, j in jours if j]
            avant = [j for _, j in self._fenetre(maintenant, 7) if j]
            total = {c: sum(j[c] for j in connus) for c in COMPTEURS}
            mesures = [j for j in connus if j["debut"]]
            apps = {}
            for j in connus:
                for nom, valeurs in j["apps"].items():
                    apps[nom] = [a + b for a, b in zip(apps.get(nom, (0, 0, 0)), valeurs)]
            tout = sum(a[0] for a in apps.values())
            debut = min((d for d, j in self._jours.items() if j["suivi"]), default=None)
            premieres = sorted(apps.items(), key=lambda a: -a[1][0])[:MONTRES]
            return {
                "jours": [{"date": d, "suivi": j["suivi"], "travail": j["travail"],
                           "recu": j["recu"], "envoye": j["envoye"],
                           "disque": j["fin"] - j["debut"] if j["debut"] else None}
                          if j else {"date": d, "suivi": 0} for d, j in jours],
                "complet": bool(debut) and debut <= jours[0][0],
                "suivi": total["suivi"], "recu": total["recu"], "envoye": total["envoye"],
                # Une semaine à peine commencée ne se compare à rien.
                "avant": {c: sum(j[c] for j in avant) for c in ("suivi", "recu", "envoye")}
                if len(avant) >= 5 else None,
                "autonomie": total["sur_batterie"] / total["perdu"] * 100
                if total["perdu"] >= 15 else None,
                "disque": mesures[-1]["fin"] - mesures[0]["debut"] if mesures else None,
                "applications": [
                    {"nom": nom, "part": 100 * travail / tout, "travail": travail,
                     "memoire": memoire / duree if duree else 0}
                    for nom, (travail, memoire, duree) in premieres if tout and travail >= 1],
                "croissance": self._croissance(),
            }

    def _croissance(self):
        """Les dossiers qui ont grossi entre deux analyses, ou les fichiers récents à défaut."""
        if not self._releves:
            return None
        dernier = self._releves[-1]
        anciens = [r for r in self._releves[:-1] if dernier["date"] - r["date"] >= 20 * 3600]
        if anciens:
            ref = min(anciens, key=lambda r: abs(dernier["date"] - SEMAINE - r["date"]))
            # Un dossier refusé un jour et permis le lendemain n'a pas grossi pour autant.
            caches = tuple(c + "/" for c in dernier["bloques"] + ref["bloques"])
            ecarts = {c: dernier["lieux"].get(c, (0,))[0] - ref["lieux"].get(c, (0,))[0]
                      for c in set(dernier["lieux"]) | set(ref["lieux"])
                      if not c.startswith(caches)}
        else:
            ref, ecarts = None, {c: v[1] for c, v in dernier["lieux"].items()}
        plus = []
        for c, n in sorted(ecarts.items(), key=lambda x: -x[1]):
            if n < ECART or len(plus) == MONTRES:
                break
            entier = self._maison + c[1:] if c.startswith("~/") else c
            if os.path.lexists(entier):  # supprimé depuis l'analyse : plus rien à montrer
                if entier not in self._numeros:
                    self._numeros[entier] = "b%d" % next(NUMEROS)
                plus.append({"id": self._numeros[entier], "nom": os.path.basename(c), "octets": n,
                             "lieu": os.path.dirname(c)})
        moins = sorted((n, c) for c, n in ecarts.items() if n <= -ECART)
        return {"compare": bool(ref), "date": dernier["date"],
                "depuis": ref["date"] if ref else dernier["date"] - SEMAINE, "plus": plus,
                "libere": -sum(n for n, _ in moins),
                "moins": [os.path.basename(c) for _, c in moins[:3]]}

    def montrer(self, ident):
        with self._verrou:
            chemin = next((c for c, n in self._numeros.items() if n == ident), None)
        return reveler(chemin)

    def dossier(self, nom):
        """Emplacement d'une application du bilan, pour son icône.

        Celles qui n'ont pas tourné depuis l'ouverture de Vigie sont cherchées par leur nom.
        """
        lieux = [self._dossiers.get(nom)] + [os.path.join(d, nom + ".app") for d in (
            "/Applications", os.path.join(self._maison, "Applications"),
            "/System/Applications", "/System/Applications/Utilities")]
        return next((x for x in lieux if x and os.path.isdir(x)), None)

    # --- Rendez-vous du lundi -------------------------------------------------

    def semaine(self):
        return time.strftime("%G-%V", time.localtime(self._horloge()))

    def annonce(self):
        """(titre, détail) de la bulle du début de semaine, ou None s'il est trop tôt."""
        r = self.resume()
        if (time.localtime(self._horloge()).tm_hour < 8
                or sum(1 for j in r["jours"] if j["suivi"]) < 3):
            return None
        d, phrases = r["disque"], []
        if d is not None:
            phrases.append("Le disque n'a presque pas bougé" if abs(d) < STABLE else
                           "%s %s sur le disque" % (go(abs(d)), "de plus" if d > 0 else "de moins"))
        if r["applications"]:
            phrases.append("%s en tête" % r["applications"][0]["nom"])
        return "Votre semaine en bref", ", ".join(phrases) + "."
