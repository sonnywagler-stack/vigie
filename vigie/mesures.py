"""Lecture en direct de l'état de la machine.

Tout est lu sans droits administrateur. Les fonctions `lire_*` prennent en
entrée la sortie brute des commandes macOS, ce qui permet de les tester partout.
"""

import functools
import json
import os
import platform
import plistlib
import re
import shutil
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
                ("com.apple.WebKit", "Pages web"), ("backupd", "Time Machine"))


def application(executable, nom):
    """(nom, dossier .app ou None) : « …/Google Chrome.app/…/Helper » donne Google Chrome."""
    trouve = re.match(r"(/.*?/([^/]+)\.app)/", executable or "")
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
    top = m["processus"]["cpu"][:1]
    gourmand_ram = m["processus"]["memoire"][:1]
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
    """Niveau d'alerte de chaque réservoir de la barre des menus, None si tout va bien."""
    ram, d = m["ram"], m["disque"]
    libre = d["disponible"] / d["total"] if d["total"] else 1
    recent = m["historique"]["cpu"][-15:]
    occupe = len(recent) == 15 and sum(recent) / 15 > 85
    return {
        "cpu": "critique" if (m["thermique"] or 0) >= 2 else "attention" if occupe else None,
        "ram": {"elevee": "attention", "critique": "critique"}.get(ram["pression"]),
        "disque": "critique" if libre < 0.05 else "attention" if libre < 0.12 else None,
    }


# --- Collecteur -----------------------------------------------------------


class Collecteur:
    """Mesure la machine chaque seconde dans un fil d'exécution séparé."""

    def __init__(self):
        self._verrou = threading.Lock()
        self._instantane = None
        self._machine = None
        self._abonnes = []
        self._precedent = None
        self._hist = {k: deque(maxlen=HISTORIQUE) for k in ("cpu", "ram", "recu", "envoye")}
        self._cache = {}
        self._executables = {}
        self._dossiers = {}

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
        self._hist["recu"].append(debits["recu"])
        self._hist["envoye"].append(debits["envoye"])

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
        m["verdict"] = verdict(m)
        m["alertes"] = alertes(m)
        return m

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
        connus = {}

        def trouver(p):
            cle = (p["pid"], p["nom"])  # le nom protège d'un numéro réutilisé
            executable = self._executables.get(cle)
            if executable is None:
                try:
                    executable = psutil.Process(p["pid"]).exe() or ""
                except (psutil.Error, OSError):
                    executable = ""
            connus[cle] = executable
            return application(executable, p["nom"])
        apps, dossiers = regrouper(procs, trouver)
        self._executables = connus
        self._dossiers = dossiers
        return {"processus": gourmands(procs, 8), "applications": gourmands(apps, 3)}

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
