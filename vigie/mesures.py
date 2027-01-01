"""Lecture en direct de l'état de la machine.

Tout est lu sans droits administrateur. Les fonctions `lire_*` prennent en
entrée la sortie brute des commandes macOS, ce qui permet de les tester partout.
"""

import functools
import json
import math
import os
import platform
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections import deque

import psutil

MAC = sys.platform == "darwin"
HISTORIQUE = 120  # secondes conservées pour les courbes
VOLUME = "/System/Volumes/Data" if os.path.isdir("/System/Volumes/Data") else "/"


@functools.lru_cache(maxsize=None)
def chemin(nom):
    return shutil.which(nom, path="/usr/bin:/bin:/usr/sbin:/sbin") or nom


def commande(nom, *args, delai=10):
    """Exécute une commande et renvoie sa sortie en octets, ou b"" en cas d'échec."""
    env = dict(os.environ, LC_ALL="C", LANG="C")  # évite les virgules décimales
    try:
        # Un chemin complet et close_fds=False laissent Python utiliser posix_spawn.
        # Sinon il duplique tout le processus, moteur web compris, à chaque mesure.
        return subprocess.run(
            (chemin(nom),) + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, timeout=delai, env=env, close_fds=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


# --- Lecture des sorties de commandes macOS -------------------------------


def lire_vm_stat(texte):
    """Mémoire selon la même définition que le Moniteur d'activité."""
    page = re.search(r"page size of (\d+) bytes", texte)
    if not page:
        return None
    taille = int(page.group(1))
    v = {
        nom.strip().strip('"').lower(): int(nombre) * taille
        for nom, nombre in re.findall(r"^(.+?):\s+(\d+)\.?\s*$", texte, re.M)
    }
    try:
        app = max(0, v["anonymous pages"] - v["pages purgeable"])
        reservee = v["pages wired down"]
        compressee = v["pages occupied by compressor"]
        cache = v["file-backed pages"] + v["pages purgeable"]
    except KeyError:
        return None
    return {
        "app": app, "reservee": reservee, "compressee": compressee,
        "cache": cache, "utilisee": app + reservee + compressee,
    }


def _plist(brut):
    try:
        donnees = plistlib.loads(brut)
    except Exception:  # plist vide ou illisible : l'information est absente
        return []
    return donnees if isinstance(donnees, list) else [donnees]


def lire_gpu(brut):
    """Utilisation du processeur graphique en %, ou None."""
    valeurs = []
    for carte in _plist(brut):
        stats = carte.get("PerformanceStatistics") or {}
        for cle in ("Device Utilization %", "GPU Activity(%)"):
            if isinstance(stats.get(cle), int):
                valeurs.append(stats[cle])
                break
    return max(valeurs) if valeurs else None


def lire_batterie(brut):
    """Cycles, température (°C) et puissance (W, négative en décharge)."""
    for b in _plist(brut):
        if "CycleCount" not in b:
            continue
        courant = b.get("InstantAmperage", b.get("Amperage"))
        if isinstance(courant, int) and courant >= 2 ** 63:
            courant -= 2 ** 64  # ioreg écrit les valeurs négatives en non signé
        tension = b.get("Voltage")
        temperature = b.get("Temperature")
        return {
            "cycles": b["CycleCount"],
            "temperature": temperature / 100 if temperature else None,
            "watts": courant * tension / 1e6 if courant is not None and tension else None,
        }
    return {}


def lire_processus(texte):
    procs = []
    for ligne in texte.splitlines():
        champs = ligne.split(None, 3)
        if len(champs) < 4:
            continue
        try:
            pid, cpu, rss = int(champs[0]), float(champs[1]), int(champs[2]) * 1024
        except ValueError:
            continue
        if champs[3] == "ps" or pid == 0:
            continue
        procs.append({"pid": pid, "nom": champs[3].strip(), "cpu": cpu, "memoire": rss})
    return procs


def gourmands(liste, nombre):
    """Les premiers par processeur, et les premiers par mémoire."""
    return {cle: sorted(liste, key=lambda p: -p[cle])[:nombre] for cle in ("cpu", "memoire")}


def lire_ps(texte, nombre=8):
    return gourmands(lire_processus(texte), nombre)


# Ces processus font partie de macOS, mais leur nom n'évoque rien.
NOMS_SYSTEME = (("WindowServer", "Affichage de macOS"), ("kernel_task", "Noyau de macOS"),
                ("mds", "Spotlight"), ("mdworker", "Spotlight"),
                ("com.apple.WebKit", "Pages web"), ("backupd", "Time Machine"),
                ("mDNSResponder", "Réseau de macOS"), ("cloudd", "iCloud"),
                ("nsurlsessiond", "Téléchargements de macOS"),
                ("photoanalysisd", "Analyse de Photos"), ("mediaanalysisd", "Analyse de Photos"),
                ("softwareupdated", "Mise à jour de macOS"))


def application(executable, nom):
    """(nom, dossier .app ou None) : « …/Google Chrome.app/…/Helper » donne Google Chrome."""
    trouve = re.match(r"(/.*?/([^/]+)\.app)/", executable or "")
    # Le Python livré avec Xcode sert à tous les scripts : ce n'est pas Xcode qui travaille.
    python = re.match(r"(/.*\.app/Contents/Developer/.*/Python\.app)/", executable or "")
    if python:
        return "Python", python.group(1)
    if trouve:
        return trouve.group(2), trouve.group(1)
    for debut, clair in NOMS_SYSTEME:
        if nom.startswith(debut):
            return clair, None
    # « com.apple.audio.SandboxHelper » : seule la fin dit quelque chose.
    return (nom.rsplit(".", 1)[-1] if nom.startswith("com.") else nom), None


def regrouper(procs, trouver):
    """Additionne les processus d'une même application. `trouver` : processus -> (nom, dossier)."""
    groupes, dossiers = {}, {}
    for p in procs:
        nom, dossier = trouver(p)
        g = groupes.setdefault(nom, {"nom": nom, "cpu": 0, "memoire": 0})
        g["cpu"] += p["cpu"]
        g["memoire"] += p["memoire"]
        if dossier:
            dossiers[nom] = dossier
    return list(groupes.values()), dossiers


def lire_impacts(texte):
    """Impact énergétique de chaque processus, {pid: valeur}, d'après `top`.

    La première des deux lectures ne vaut rien : elle sert de point de départ à la seconde.
    """
    return {int(pid): float(v) for pid, v in re.findall(
        r"^\s*(\d+)[*+-]?\s+(\d+(?:\.\d+)?)\s*$", texte.rpartition("PID")[2], re.M)}


def lire_nettop(texte):
    """Octets reçus et envoyés par processus, depuis son lancement : {pid: (recu, envoye)}."""
    return {int(pid): (int(recu), int(envoye)) for pid, recu, envoye in re.findall(
        r"^(?:[\d:.]+,)?.+\.(\d+),(\d+),(\d+),?\s*$", texte, re.M)}


def debits_par_application(avant, apres, duree, noms, nombre=3):
    """Débit de chaque application entre deux lectures de nettop."""
    groupes = {}
    for pid, (recu, envoye) in apres.items():
        if pid not in avant or pid not in noms:
            continue
        g = groupes.setdefault(noms[pid], {"nom": noms[pid], "recu": 0, "envoye": 0})
        g["recu"] += max(0, recu - avant[pid][0]) / duree
        g["envoye"] += max(0, envoye - avant[pid][1]) / duree
    actives = [g for g in groupes.values() if g["recu"] + g["envoye"] >= 1000]
    return sorted(actives, key=lambda g: -g["recu"] - g["envoye"])[:nombre]


def lire_accessoires(brut):
    """Accessoires Bluetooth connectés qui donnent leur batterie : [{nom, pourcentage}]."""
    try:
        blocs = json.loads(brut).get("SPBluetoothDataType") or []
    except (ValueError, AttributeError):
        return []
    trouves = []
    for bloc in blocs:
        for appareil in bloc.get("device_connected") or []:
            for nom, infos in appareil.items():
                # Des écouteurs donnent un niveau par oreille : le plus bas compte.
                niveaux = [int(x.group()) for cle in ("Main", "Left", "Right") for x in [
                    re.search(r"\d+", str(infos.get("device_batteryLevel" + cle, "")))] if x]
                if niveaux:
                    trouves.append({"nom": nom, "pourcentage": min(niveaux)})
    return trouves


def lire_liaison(route, ports):
    """(carte, nom) de la connexion utilisée, par exemple ("en0", "Wi-Fi")."""
    carte = re.search(r"interface: (\S+)", route)
    if not carte:
        return None, None
    noms = dict((c, n) for n, c in re.findall(r"Hardware Port: (.+)\nDevice: (\S+)", ports))
    carte = carte.group(1)
    vpn = carte.startswith(("utun", "ipsec", "ppp"))
    return carte, noms.get(carte) or ("VPN" if vpn else carte)


def lire_profil(brut):
    """Fiche d'identité à partir de `system_profiler -json`."""
    try:
        d = json.loads(brut)
    except ValueError:
        return {}
    materiel = (d.get("SPHardwareDataType") or [{}])[0]
    ecrans = d.get("SPDisplaysDataType") or []
    sante = {}
    for bloc in d.get("SPPowerDataType") or []:
        sante.update(bloc.get("sppower_battery_health_info") or {})
    maximum = re.search(r"\d+", str(sante.get("sppower_battery_health_maximum_capacity", "")))
    return {
        "modele": materiel.get("machine_name"),
        "identifiant": materiel.get("machine_model"),
        "puce": materiel.get("chip_type") or materiel.get("cpu_type"),
        "memoire": materiel.get("physical_memory"),
        "serie": materiel.get("serial_number"),
        "coeurs_gpu": next((e["sppci_cores"] for e in ecrans if e.get("sppci_cores")), None),
        "ecrans": [
            {"nom": x.get("_name"),
             "resolution": x.get("_spdisplays_resolution") or x.get("spdisplays_resolution")}
            for e in ecrans for x in e.get("spdisplays_ndrvs") or []
        ],
        "sante_batterie": int(maximum.group()) if maximum else None,
    }


# --- Verdict en une phrase ------------------------------------------------


def verdict(m):
    """Résume l'état général : la première anomalie trouvée, la plus grave d'abord."""
    ram, disque, batterie = m["ram"], m["disque"], m.get("batterie")
    top = m["applications"]["cpu"][:1]
    gourmand_ram = m["applications"]["memoire"][:1]
    libre = disque["disponible"] / disque["total"] if disque["total"] else 1

    if ram["pression"] == "critique":
        nom = " %s en occupe le plus." % gourmand_ram[0]["nom"] if gourmand_ram else ""
        return {"niveau": "critique", "titre": "Mémoire saturée",
                "detail": "Quittez une application pour retrouver de la fluidité." + nom}
    if libre < 0.05:
        return {"niveau": "critique", "titre": "Stockage presque plein",
                "detail": "Libérez de la place : macOS ralentit quand il en manque."}
    if m["thermique"] is not None and m["thermique"] >= 2:
        return {"niveau": "critique", "titre": "Le Mac chauffe",
                "detail": "Il ralentit pour refroidir. Laissez-le au repos ou quittez l'application la plus active."}
    if ram["pression"] == "elevee":
        return {"niveau": "attention", "titre": "Mémoire très sollicitée",
                "detail": "macOS compense, mais fermer une application aiderait."}
    if libre < 0.12:
        return {"niveau": "attention", "titre": "Le stockage se remplit",
                "detail": "Il reste moins de 12 % de libre."}
    moyenne = m["historique"]["cpu"][-15:]
    if len(moyenne) == 15 and sum(moyenne) / 15 > 85:
        nom = "%s est l'application la plus active." % top[0]["nom"] if top else ""
        return {"niveau": "attention", "titre": "Processeur très occupé", "detail": nom}
    if batterie and not batterie["secteur"] and batterie["pourcentage"] <= 15:
        return {"niveau": "attention", "titre": "Batterie faible",
                "detail": "Branchez le Mac bientôt."}
    return {"niveau": "bon", "titre": "Tout va bien",
            "detail": "Aucun problème détecté."}


def alertes(m):
    """Niveau d'alerte de chaque repère de la barre des menus, None si tout va bien."""
    ram, d = m["ram"], m["disque"]
    libre = d["disponible"] / d["total"] if d["total"] else 1
    recent = m["historique"]["cpu"][-15:]
    occupe = len(recent) == 15 and sum(recent) / 15 > 85
    return {
        "cpu": "critique" if (m["thermique"] or 0) >= 2 else "attention" if occupe else None,
        "ram": {"elevee": "attention", "critique": "critique"}.get(ram["pression"]),
        "disque": "critique" if libre < 0.05 else "attention" if libre < 0.12 else None,
        "batterie": _batterie_faible(m.get("batterie")),
        "net": None,
    }


def _batterie_faible(b):
    if not b or b["secteur"] or b["pourcentage"] > 15:
        return None
    return "critique" if b["pourcentage"] <= 5 else "attention"


def niveau_debit(octets):
    """Niveau d'un débit, de 0 (1 Ko/s) à 100 (100 Mo/s), chaque pas valant x10."""
    return max(0, min(100, 20 * math.log10(octets / 1000))) if octets > 1000 else 0


def niveaux(m):
    """Niveau de chaque composant, de 0 à 100. None si la mesure n'existe pas sur ce Mac."""
    return {"cpu": m["cpu"]["total"], "ram": m["ram"]["pourcentage"],
            "disque": m["disque"]["pourcentage"],
            "batterie": m["batterie"]["pourcentage"] if m["batterie"] else None,
            "net": niveau_debit(m["reseau"]["recu"] + m["reseau"]["envoye"])}


def chiffre(m, cle):
    """Texte à côté de l'icône : « 15 % », « 131 Go » libres, ou « ↓ 1,8 Mo/s »."""
    if cle == "disque":
        return "%d Go" % (m["disque"]["disponible"] / 1e9)
    if cle == "net":
        valeur, unite = m["reseau"]["recu"] / 1000, "Ko/s"
        if valeur >= 1000:
            valeur, unite = valeur / 1000, "Mo/s"
        texte = "%.1f" % valeur if unite == "Mo/s" and valeur < 100 else "%d" % valeur
        return "↓ %s %s" % (texte.replace(".", ","), unite)
    niveau = m["niveaux"].get(cle)
    return None if niveau is None else "%d\u202f%%" % niveau


# --- Alertes sous l'icône ---------------------------------------------------


def urgences(m):
    """Ce qui mérite de déranger : {composant: (niveau, titre, detail)}.

    Bien plus strict que `alertes`, qui ne fait que colorer l'icône.
    """
    def premier(cle, phrase):
        apps = m["applications"][cle]
        return phrase % apps[0]["nom"] if apps else ""
    trouvees = {}
    if m["ram"]["pression"] == "critique":
        trouvees["ram"] = ("critique", "Mémoire saturée",
                           premier("memoire", "%s en occupe le plus."))
    cpu = m["historique"]["cpu"]
    if (m["thermique"] or 0) >= 2:
        trouvees["cpu"] = ("critique", "Le Mac chauffe",
                           premier("cpu", "%s est l'application la plus active."))
    elif len(cpu) >= HISTORIQUE and sum(cpu) / len(cpu) > 90:
        trouvees["cpu"] = ("attention", "Processeur très occupé",
                           premier("cpu", "%s est l'application la plus active."))
    d = m["disque"]
    if d["total"] and d["disponible"] / d["total"] < 0.05:
        trouvees["disque"] = ("critique", "Stockage presque plein",
                              "Il reste %d Go." % (d["disponible"] / 1e9))
    b = m["batterie"]
    if _batterie_faible(b):
        trouvees["batterie"] = (_batterie_faible(b), "Batterie faible",
                                "Il reste %d %%%s.%s" % (
                                    b["pourcentage"],
                                    ", soit %d min" % b["minutes"] if b["minutes"] else "",
                                    _plus_gourmande(b)))
    return trouvees


def _plus_gourmande(b):
    """« Google Chrome consomme le plus. », si une application se détache vraiment."""
    apps = (b.get("partage") or {}).get("apps")
    return " %s consomme le plus." % apps[0]["nom"] if apps and apps[0]["watts"] >= 1 else ""


class Veilleur:
    """Décide quand prévenir : au début d'un problème, ou s'il s'aggrave, sans insister."""

    PAUSE = 1800
    PAUSES = {"disque": 86400}

    def __init__(self, signalees=None):
        self.signalees = signalees or {}  # composant: [date, niveau], conservé entre deux ouvertures
        self._actives = set()

    def examiner(self, trouvees, maintenant):
        """Renvoie le composant à signaler, ou None."""
        nouvelles = [c for c in trouvees if c not in self._actives]
        choisie = None
        for cle, (niveau, _, _) in trouvees.items():
            date, avant = self.signalees.get(cle, (0, None))
            repos = maintenant - date >= self.PAUSES.get(cle, self.PAUSE)
            pire = niveau == "critique" and avant == "attention"
            if (cle in nouvelles and repos) or (pire and not repos):
                choisie = choisie or cle
        self._actives = set(trouvees)
        if choisie:
            self.signalees[choisie] = [maintenant, trouvees[choisie][0]]
        return choisie


# --- Historique d'une journée -----------------------------------------------


class Journal:
    """Une moyenne par minute sur 24 heures, conservée entre deux ouvertures."""

    CHAMPS = ("cpu", "ram", "disque", "batterie", "recu", "envoye", "lecture", "ecriture")
    DUREE = 24 * 60

    def __init__(self, fichier=None, horloge=time.time):
        self._fichier, self._horloge = fichier, horloge
        self._verrou = threading.Lock()
        self._minutes = {}  # numéro de la minute: [une moyenne ou None par champ]
        self._cours, self._sommes, self._ecrit = None, None, horloge()
        try:
            with open(fichier, encoding="utf-8") as f:
                for minute, valeurs in json.load(f):
                    if len(valeurs) == len(self.CHAMPS):
                        self._minutes[int(minute)] = valeurs
        except (OSError, TypeError, ValueError):
            pass  # première ouverture, ou fichier abîmé : la courbe repart de zéro

    def ajouter(self, mesures):
        minute = int(self._horloge() // 60)
        with self._verrou:
            if minute != self._cours:
                self._clore()
                self._cours, self._sommes = minute, [[0, 0] for _ in self.CHAMPS]
            for somme, champ in zip(self._sommes, self.CHAMPS):
                if mesures.get(champ) is not None:
                    somme[0] += mesures[champ]
                    somme[1] += 1
        if self._horloge() - self._ecrit >= 300:
            self.enregistrer()

    def _moyennes(self):
        return [round(s / n, 1) if n else None for s, n in self._sommes]

    def _clore(self):
        if self._cours is not None:
            self._minutes[self._cours] = self._moyennes()
            for vieille in [m for m in self._minutes if m <= self._cours - self.DUREE]:
                del self._minutes[vieille]

    def serie(self, champs, minutes, pas=None):
        """Points réguliers jusqu'à maintenant, None quand Vigie ou le Mac ne tournait pas."""
        pas = pas or (1 if minutes <= 60 else 5)
        fin = int(self._horloge() // 60)
        debut = (fin // pas) * pas - minutes + pas
        with self._verrou:
            connues = dict(self._minutes)
            if self._cours is not None:
                connues[self._cours] = self._moyennes()
        resultat = {}
        for champ in champs:
            i, points = self.CHAMPS.index(champ), []
            for m in range(debut, fin + 1, pas):
                vus = [connues[k][i] for k in range(m, m + pas)
                       if k in connues and connues[k][i] is not None]
                points.append(round(sum(vus) / len(vus), 1) if vus else None)
            resultat[champ] = points
        return {"debut": debut * 60, "pas": pas * 60, "valeurs": resultat}

    def minutes(self):
        """{numéro de la minute: {champ: moyenne}} de tout ce qui est connu."""
        with self._verrou:
            return {m: dict(zip(self.CHAMPS, v)) for m, v in self._minutes.items()}

    def enregistrer(self):
        self._ecrit = self._horloge()
        if not self._fichier:
            return
        with self._verrou:
            lignes = sorted(self._minutes.items())
        try:
            os.makedirs(os.path.dirname(self._fichier), exist_ok=True)
            with open(self._fichier + ".tmp", "w", encoding="utf-8") as f:
                json.dump(lignes, f, separators=(",", ":"))
            os.replace(self._fichier + ".tmp", self._fichier)
        except OSError as e:
            print("Historique non enregistré :", repr(e), file=sys.stderr)


# --- Collecteur -----------------------------------------------------------


class Collecteur:
    """Mesure la machine chaque seconde dans un fil d'exécution séparé."""

    def __init__(self, journal=None, bilan=None, causes=None, energie=None, suivi=None):
        self._verrou = threading.Lock()
        self.journal = journal or Journal()
        self.bilan, self.causes, self.energie, self.suivi = bilan, causes, energie, suivi
        self._instantane = None
        self._machine = None
        self._abonnes = []
        self._precedent = None
        self._hist = {k: deque(maxlen=HISTORIQUE) for k in (
            "cpu", "ram", "recu", "envoye", "lecture", "ecriture")}
        self._cache = {}
        self._executables = {}
        self._noms = {}      # numéro de processus: nom de son application
        self._trafic = None  # (date, {pid: (recu, envoye)}) de la dernière lecture
        self._dossiers = {}
        self._impacts_apres = 0  # date de la prochaine lecture des impacts énergétiques
        self._top = None         # numéro du `top` lancé par Vigie

    def abonner(self, fonction):
        self._abonnes.append(fonction)

    def demarrer(self):
        psutil.cpu_percent(percpu=True)  # amorce le calcul des écarts
        threading.Thread(target=self._boucle, daemon=True).start()
        threading.Thread(target=self._charger_machine, daemon=True).start()

    def instantane(self):
        with self._verrou:
            return self._instantane

    def machine(self):
        with self._verrou:
            return self._machine

    def _boucle(self):
        while True:
            debut = time.monotonic()
            try:
                m = self.mesurer()
                with self._verrou:
                    self._instantane = m
                for fonction in self._abonnes:
                    fonction(m)
            except Exception as e:  # une mesure ratée ne doit pas figer l'app
                print("Mesure impossible :", repr(e), file=sys.stderr)
            time.sleep(max(0.2, 1 - (time.monotonic() - debut)))

    def _periodique(self, nom, secondes, fonction):
        """Relit une valeur coûteuse seulement toutes les `secondes`."""
        maintenant = time.monotonic()
        date, valeur = self._cache.get(nom, (None, None))
        if date is None or maintenant - date >= secondes:
            valeur = fonction()
            self._cache[nom] = (maintenant, valeur)
        return valeur

    def mesurer(self):
        coeurs = psutil.cpu_percent(percpu=True) or [0.0]
        cpu = sum(coeurs) / len(coeurs)
        ram = self._periodique("ram", 2, self._ram)
        debits = self._debits()

        self._hist["cpu"].append(round(cpu, 1))
        self._hist["ram"].append(round(ram["pourcentage"], 1))
        for cle in ("recu", "envoye", "lecture", "ecriture"):
            self._hist[cle].append(debits[cle])

        disque = dict(self._periodique("disque", 15, self._disque))
        disque.update(lecture=debits["lecture"], ecriture=debits["ecriture"])

        m = {
            "cpu": {"total": round(cpu, 1), "coeurs": coeurs, "charge": os.getloadavg()[0]},
            "gpu": self._periodique("gpu", 2, self._gpu),
            "ram": ram,
            "disque": disque,
            "reseau": {"recu": debits["recu"], "envoye": debits["envoye"]},
            "batterie": self._batterie(),
            "thermique": self._thermique(),
            **self._periodique("ps", 3, self._processus),
            "allume_depuis": int(time.time() - psutil.boot_time()),
            "historique": {k: list(v) for k, v in self._hist.items()},
        }
        if self.energie and m["batterie"]:
            self.energie.ajouter(m["batterie"])
            m["batterie"] = dict(m["batterie"], partage=self.energie.en_ce_moment())
            if MAC and self.energie.sur_batterie() and time.monotonic() > self._impacts_apres:
                self._impacts_apres = time.monotonic() + 60
                threading.Thread(target=self._lire_impacts, daemon=True).start()
        m["verdict"] = verdict(m)
        m["alertes"] = alertes(m)
        m["niveaux"] = niveaux(m)
        self.journal.ajouter(dict(debits, cpu=cpu, ram=ram["pourcentage"],
                                  disque=disque["pourcentage"], batterie=m["niveaux"]["batterie"]))
        if self.bilan:
            self.bilan.ajouter(cpu, debits["recu"], debits["envoye"], disque["utilise"],
                               m["batterie"])
        if self.causes:
            self.causes.ajouter(cpu, ram["pression"], m["thermique"], ram["echange"])
        return m

    # --- Détails lus seulement quand le panneau les montre ------------------

    def details(self, cle):
        """Informations trop coûteuses pour être relues chaque seconde."""
        if cle == "batterie":
            return {"accessoires": self._periodique("accessoires", 60, self._accessoires),
                    "sante": (self.machine() or {}).get("sante_batterie")}
        if cle == "net":
            return dict(self._periodique("liaison", 15, self._liaison),
                        applications=self._periodique("trafic", 2.5, self._trafic_par_application))
        return {}

    @staticmethod
    def _accessoires():
        return lire_accessoires(commande(
            "system_profiler", "-json", "SPBluetoothDataType", delai=20)) if MAC else []

    @staticmethod
    def _liaison():
        """Connexion en cours, adresse sur le réseau local et trafic depuis l'allumage."""
        carte, nom = lire_liaison(
            commande("route", "-n", "get", "default").decode("utf-8", "replace"),
            commande("networksetup", "-listallhardwareports").decode("utf-8", "replace"),
        ) if MAC else (None, None)
        adresse = next((a.address for a in psutil.net_if_addrs().get(carte, [])
                        if a.family == socket.AF_INET), None)
        total = psutil.net_io_counters(pernic=True).get(carte)
        return {"liaison": nom, "adresse": adresse,
                "recu_total": total.bytes_recv if total else None,
                "envoye_total": total.bytes_sent if total else None}

    def _trafic_par_application(self):
        """Les applications qui échangent le plus, d'après deux lectures successives."""
        if not MAC:
            return []
        actuel = lire_nettop(commande(
            "nettop", "-P", "-x", "-t", "external", "-L", "1", "-J", "bytes_in,bytes_out",
            delai=8).decode("utf-8", "replace"))
        maintenant, precedent = time.monotonic(), self._trafic
        self._trafic = (maintenant, actuel)
        if precedent is None or maintenant - precedent[0] > 30:
            return None  # il faut deux lectures rapprochées pour connaître un débit
        return debits_par_application(precedent[1], actuel, maintenant - precedent[0], self._noms)

    def _lire_impacts(self):
        """Une fois par minute, sur batterie : `top` compare deux lectures à 20 s d'écart.

        C'est le seul outil de macOS qui donne l'impact énergétique sans mot de passe.
        """
        try:
            p = subprocess.Popen(
                (chemin("top"), "-l", "2", "-s", "20", "-F", "-R", "-stats", "pid,power"),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                env=dict(os.environ, LC_ALL="C", LANG="C"), close_fds=False)
            self._top = p.pid
            try:
                lus = lire_impacts(p.communicate(timeout=50)[0].decode("utf-8", "replace"))
            except subprocess.TimeoutExpired:
                p.kill()
                lus = {}
        except OSError as e:
            print("Impact énergétique illisible :", repr(e), file=sys.stderr)
            lus = {}
        if not any(lus.values()):  # sans lui, Vigie se fie au travail du processeur
            self._impacts_apres = time.monotonic() + 1800
            return
        groupes, noms = {}, dict(self._noms)
        noms[0] = "Noyau de macOS"
        for pid, v in lus.items():
            groupes[noms.get(pid)] = groupes.get(noms.get(pid), 0) + v
        self.energie.impacts(groupes)

    def _ram(self):
        v = psutil.virtual_memory()
        detail = lire_vm_stat(commande("vm_stat").decode("utf-8", "replace")) if MAC else None
        if detail is None:
            detail = {"app": v.total - v.available, "reservee": 0, "compressee": 0,
                      "cache": max(0, v.available - v.free),
                      "utilisee": v.total - v.available}
        pression = None
        if MAC:
            niveau = commande("sysctl", "-n", "kern.memorystatus_vm_pressure_level").strip()
            pression = {b"1": "normale", b"2": "elevee", b"4": "critique"}.get(niveau)
        detail.update(
            total=v.total, pourcentage=min(100, 100 * detail["utilisee"] / v.total),
            pression=pression, echange=psutil.swap_memory().used,
        )
        return detail

    def _disque(self):
        s = os.statvfs(VOLUME)
        total, libre = s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize
        disponible = libre
        if MAC:
            # macOS peut libérer seul certains fichiers : c'est le chiffre du Finder.
            try:
                from Foundation import NSURL
                cle = "NSURLVolumeAvailableCapacityForImportantUsageKey"
                ok, valeur, _ = NSURL.fileURLWithPath_(VOLUME).getResourceValue_forKey_error_(
                    None, cle, None)
                if ok and valeur:
                    disponible = max(libre, int(valeur))
            except Exception as e:
                print("Espace purgeable illisible :", repr(e), file=sys.stderr)
        utilise = total - disponible
        return {"total": total, "disponible": disponible, "purgeable": disponible - libre,
                "utilise": utilise, "pourcentage": 100 * utilise / total if total else 0}

    def _debits(self):
        """Débits réseau et disque en octets par seconde depuis la dernière mesure."""
        maintenant = time.monotonic()
        # Les interfaces physiques seulement : un VPN compterait le trafic deux fois.
        cartes = psutil.net_io_counters(pernic=True)
        utiles = [c for n, c in cartes.items() if n.startswith(("en", "eth", "pdp_ip", "wl"))]
        d = psutil.disk_io_counters()
        actuel = {
            "recu": sum(c.bytes_recv for c in utiles),
            "envoye": sum(c.bytes_sent for c in utiles),
            "lecture": d.read_bytes if d else 0,
            "ecriture": d.write_bytes if d else 0,
        }
        resultat = dict.fromkeys(actuel, 0)
        if self._precedent:
            date, avant = self._precedent
            duree = max(0.001, maintenant - date)
            resultat = {k: max(0, int((actuel[k] - avant[k]) / duree)) for k in actuel}
        self._precedent = (maintenant, actuel)
        return resultat

    def _gpu(self):
        if not MAC:
            return None
        return lire_gpu(commande("ioreg", "-r", "-d", "1", "-c", "IOAccelerator", "-a"))

    def _batterie(self):
        lire = getattr(psutil, "sensors_battery", lambda: None)
        b = self._periodique("batterie", 5, lire)
        if b is None:
            return None
        detail = {}
        if MAC:
            detail = self._periodique("batterie_detail", 15, lambda: lire_batterie(
                commande("ioreg", "-r", "-d", "1", "-c", "AppleSmartBattery", "-a")))
        minutes = b.secsleft // 60 if b.secsleft and b.secsleft > 0 else None
        return dict(
            {"cycles": None, "temperature": None, "watts": None}, **dict(
                detail, pourcentage=round(b.percent), secteur=bool(b.power_plugged),
                minutes=minutes))

    def _thermique(self):
        """0 normal, 1 tiède, 2 chaud (ralenti), 3 critique. None si inconnu."""
        if not MAC:
            return None
        try:
            from Foundation import NSProcessInfo
            return int(NSProcessInfo.processInfo().thermalState())
        except Exception:
            return None

    def _processus(self):
        procs = lire_processus(
            commande("ps", "-Aceo", "pid,pcpu,rss,comm").decode("utf-8", "replace"))
        connus, noms = {}, {}

        def trouver(p):
            if p["pid"] == self._top:
                noms[p["pid"]] = "Vigie"  # c'est elle qui l'a lancé
                return "Vigie", None
            cle = (p["pid"], p["nom"])  # le nom protège d'un numéro réutilisé
            executable = self._executables.get(cle)
            if executable is None:
                try:
                    executable = psutil.Process(p["pid"]).exe() or ""
                except (psutil.Error, OSError):
                    executable = ""
            connus[cle] = executable
            resultat = application(executable, p["nom"])
            noms[p["pid"]] = resultat[0]
            return resultat
        apps, dossiers = regrouper(procs, trouver)
        self._executables, self._noms = connus, noms
        self._dossiers = dossiers
        if self.bilan:
            self.bilan.applications(apps, dossiers, psutil.cpu_count() or 1)
        if self.causes:
            self.causes.applications(apps)
        if self.energie:
            self.energie.applications(apps)
        if self.suivi:
            self.suivi.lire(procs, noms, dossiers, self._parent)
        return {"applications": gourmands(apps, 8)}

    @staticmethod
    def _parent(pid):
        """(numéro, nom) du programme qui a lancé celui-ci, ou None."""
        try:
            parent = psutil.Process(pid).parent()
            return parent and (parent.pid, parent.name())
        except (psutil.Error, OSError):
            return None

    def dossier_application(self, nom):
        """Emplacement d'une application vue en cours d'exécution, ou None."""
        return self._dossiers.get(nom)

    def _charger_machine(self):
        """Fiche d'identité : lue une seule fois, system_profiler est lent."""
        fiche = {}
        if MAC:
            fiche = lire_profil(commande(
                "system_profiler", "-json", "SPHardwareDataType", "SPDisplaysDataType",
                "SPPowerDataType", delai=60))
            fiche["systeme"] = "macOS " + commande("sw_vers", "-productVersion").decode().strip()

            def entier(cle):
                v = commande("sysctl", "-n", cle).strip()
                return int(v) if v.isdigit() else None
            if entier("hw.nperflevels") == 2:
                fiche["coeurs_performance"] = entier("hw.perflevel0.physicalcpu")
                fiche["coeurs_efficacite"] = entier("hw.perflevel1.physicalcpu")
        else:
            fiche = {"modele": platform.node(), "systeme": platform.platform(),
                     "puce": platform.machine()}
        fiche["coeurs"] = psutil.cpu_count(logical=False) or psutil.cpu_count()
        with self._verrou:
            self._machine = fiche
