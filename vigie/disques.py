"""Disques externes : ce qui les remplit, et leur éjection.

Règles de sécurité :
- rien n'est lu sur un disque tant qu'on ne l'a pas demandé, car macOS poserait sa question ;
- un disque Time Machine est affiché, jamais fouillé ;
- un fichier part à la corbeille ou reste en place : là où il n'y a pas de corbeille, le
  Finder effacerait pour de bon ;
- une éjection refusée n'est jamais forcée : Vigie dit quel logiciel retient le disque.
"""

import heapq
import os
import plistlib
import re
import subprocess
import threading
import time

import psutil

from vigie.doublons import Arret
from vigie.mesures import chemin as commande_systeme
from vigie.mesures import commande
from vigie.nettoyage import NUMEROS, mettre_a_la_corbeille, parcourir, reveler

VOLUMES = "/Volumes"
RELIRE = 3  # secondes
DOSSIERS = 10  # au-delà, le reste est regroupé
# À la racine d'un disque qui peut démarrer un Mac : rien à y trier.
SYSTEME = ("System", "Library", "Applications", "private", "usr")
LIENS = {"USB": "USB", "Thunderbolt": "Thunderbolt", "PCI-Express": "Thunderbolt",
         "FireWire": "FireWire", "SATA": "SATA", "Secure Digital": "Carte SD"}
FORMATS = {"apfs": "APFS", "hfs": "Mac OS étendu", "exfat": "ExFAT", "msdos": "FAT",
           "ntfs": "NTFS"}
ACCES = ("macOS bloque l'accès à ce disque. Autorisez Vigie dans Réglages Système, "
         "Confidentialité et sécurité, Fichiers et dossiers.")
SAUVEGARDE = re.compile(r"Backups\.backupdb$|backup_manifest\.plist$|\d{4}-\d\d-\d\d-\d{6}\.")


class Refus(Exception):
    """Le disque ne se laisse pas analyser. Le message s'adresse à la personne."""


def montes():
    """[(périphérique, emplacement, lecture seule)] des volumes locaux ajoutés à ce Mac."""
    return [(p.device, p.mountpoint, "ro" in p.opts.split(","))
            for p in psutil.disk_partitions()
            if os.path.dirname(p.mountpoint) == VOLUMES
            and not os.path.basename(p.mountpoint).startswith((".", "com.apple."))]


def _plist(*ligne):
    try:
        return plistlib.loads(commande(*ligne))
    except Exception:  # sortie vide ou inattendue
        return {}


def lire_fiche(emplacement):
    """Ce que macOS sait d'un volume, sans en lire les fichiers. None s'il n'est pas externe."""
    destinations = _plist("tmutil", "destinationinfo", "-X").get("Destinations") or []
    return interpreter(_plist("diskutil", "info", "-plist", emplacement), emplacement,
                       {d.get("MountPoint") for d in destinations})


def interpreter(infos, emplacement, sauvegardes=()):
    lien = infos.get("BusProtocol", "")
    amovible = infos.get("RemovableMediaOrExternalDevice", infos.get("RemovableMedia"))
    if lien == "Disk Image" or infos.get("Internal") and not amovible:
        return None
    # Un volume APFS vit dans un conteneur : le vrai disque est celui qui porte ce conteneur.
    supports = infos.get("APFSPhysicalStores") or [{}]
    support = (supports[0].get("APFSPhysicalStore") or supports[0].get("DeviceIdentifier")
               or infos.get("ParentWholeDisk") or "")
    physique = re.match(r"disk\d+", support)
    nom = infos.get("VolumeName") or os.path.basename(emplacement)
    return {"nom": nom, "chemin": emplacement, "uuid": infos.get("VolumeUUID") or nom,
            "physique": physique and physique.group(), "lien": LIENS.get(lien, ""),
            "ssd": infos.get("SolidState") is True,
            "format": FORMATS.get(infos.get("FilesystemType"), ""),
            "sauvegarde": emplacement in sauvegardes}


def contient_des_sauvegardes(noms):
    return any(SAUVEGARDE.match(n) for n in noms)


def ouvrir(racine):
    """Lit la racine d'un disque, et lève Refus s'il vaut mieux ne pas aller plus loin."""
    try:
        noms = os.listdir(racine)
    except OSError:
        raise Refus(ACCES) from None
    if contient_des_sauvegardes(noms):
        raise Refus("Ce disque contient des sauvegardes Time Machine : Vigie n'y touche pas.")


def expliquer(texte):
    """Pourquoi diskutil n'a pas éjecté : (phrase courte, phrase complète)."""
    trouve = re.search(r"dissented by PID (\d+) \((/.*)\)", texte)
    if not trouve:
        return "En cours d'utilisation", ("Un logiciel utilise encore ce disque. Fermez les "
                                          "fichiers ouverts, puis réessayez.")
    if int(trouve.group(1)) == os.getpid():
        return "Lecture en cours", "Vigie lit encore ce disque. Réessayez dans un instant."
    app = re.search(r"/([^/]+)\.app/", trouve.group(2))
    nom = app.group(1) if app else os.path.basename(trouve.group(2))
    if nom.startswith(("mds", "mdworker")):
        return "Indexation en cours", ("macOS indexe encore ce disque. Réessayez dans "
                                       "quelques minutes.")
    return "Utilisé par " + nom, ("« %s » utilise encore ce disque. Quittez ce logiciel, puis "
                                  "réessayez." % nom)


class Disques:
    def __init__(self, corbeille=mettre_a_la_corbeille):
        self._corbeille = corbeille
        self._verrou = threading.Lock()
        self._fiches = {}  # (périphérique, emplacement): fiche, ou None si rien à montrer
        self._liste, self._lu = [], None
        self._ouverts = set()  # emplacements où l'on a demandé une recherche
        self._arret = threading.Event()
        self._analyse, self._parts = {"etat": "vide"}, {}
        self._fichiers = {}

    # --- Disques branchés -------------------------------------------------

    def lister(self):
        """Fiches des disques branchés. La lecture de l'une d'elles ne retient jamais l'appel."""
        with self._verrou:
            if self._lu is not None and time.monotonic() - self._lu < RELIRE:
                return self._liste
            self._lu = time.monotonic()
        liste, presents = [], set()
        for peripherique, emplacement, lecture_seule in montes():
            cle = peripherique, emplacement
            presents.add(cle)
            if cle not in self._fiches:
                self._fiches[cle] = None
                threading.Thread(target=self._decouvrir, args=(cle,), daemon=True).start()
            fiche = self._fiches[cle]
            if fiche is None:
                continue
            try:
                s = os.statvfs(emplacement)
            except OSError:
                continue
            liste.append(dict(fiche, lecture_seule=lecture_seule, total=s.f_blocks * s.f_frsize,
                              disponible=s.f_bavail * s.f_frsize))
        with self._verrou:
            for cle in set(self._fiches) - presents:
                del self._fiches[cle]
            self._ouverts &= {e for _, e in presents}
            self._liste = sorted(liste, key=lambda d: (d["sauvegarde"], d["nom"].lower()))
            return self._liste

    def _decouvrir(self, cle):
        fiche = lire_fiche(cle[1])
        with self._verrou:
            if fiche and cle in self._fiches:
                self._fiches[cle] = dict(fiche, id="v%d" % next(NUMEROS))
                self._lu = None

    def trouver(self, ident):
        return next((d for d in self.lister() if d["id"] == ident), None)

    def fiches(self, choisis=()):
        """Ce que l'interface montre. `choisis` : ceux où l'on cherche les caches de montage."""
        liste = self.lister()
        return [dict({c: d[c] for c in ("id", "nom", "total", "disponible", "lien", "ssd",
                                        "format", "lecture_seule", "sauvegarde")},
                     montage=d["uuid"] in choisis,
                     voisins=[v["nom"] for v in liste if d["physique"] and v is not d
                              and v["physique"] == d["physique"]]) for d in liste]

    def pour_montage(self, choisis):
        """[(nom, emplacement)] des disques où chercher les caches de montage."""
        trouves = [d for d in self.lister() if d["uuid"] in choisis
                   and not d["sauvegarde"] and not d["lecture_seule"]]
        self._ouverts |= {d["chemin"] for d in trouves}
        return [(d["nom"], d["chemin"]) for d in trouves]

    def corbeilles(self):
        """Corbeilles des disques déjà consultés : lire les autres ferait réagir macOS."""
        with self._verrou:
            return [self._corbeille_de(e) for e in sorted(self._ouverts)]

    @staticmethod
    def _corbeille_de(emplacement):
        return os.path.join(emplacement, ".Trashes", str(os.getuid()))

    # --- Analyse ----------------------------------------------------------

    def analyser(self, ident):
        disque = self.trouver(ident)
        with self._verrou:
            if not disque or disque["sauvegarde"] or self._analyse["etat"] == "en_cours":
                return False
            self._arret.clear()
            self._parts = {}
            self._ouverts.add(disque["chemin"])
            self._analyse = {"etat": "en_cours", "disque": ident, "dossier": ""}
        threading.Thread(target=self._analyser, args=(disque,), daemon=True).start()
        return True

    def arreter(self):
        self._arret.set()

    def etat(self):
        with self._verrou:
            e = dict(self._analyse)
        if e["etat"] == "en_cours":
            lus = sum(p[0] for p in list(self._parts.values()))
            e["avance"] = min(1, lus / e["utilise"]) if e.get("utilise") else 0
        return e

    def _analyser(self, disque):
        try:
            table, resultat = self._mesurer(disque)
        except Arret:
            table, resultat = {}, {"etat": "arrete"}
        except Refus as e:
            table, resultat = {}, {"etat": "erreur", "message": str(e)}
        except Exception as e:
            table, resultat = {}, {"etat": "erreur", "message": "Lecture impossible : %s." % e}
        with self._verrou:
            self._lu = None
        if self.trouver(disque["id"]) is None:
            table, resultat = {}, {"etat": "erreur", "message": "Le disque a été débranché."}
        with self._verrou:
            self._fichiers.update(table)
            self._analyse = dict(resultat, disque=disque["id"])

    def _mesurer(self, disque):
        racine, utilise = disque["chemin"], disque["total"] - disque["disponible"]
        ouvrir(racine)
        self._analyse["utilise"] = utilise

        def avancer(dossier):
            if self._arret.is_set():
                raise Arret
            self._analyse["dossier"] = os.path.relpath(dossier, racine).split(os.sep)[0]

        gros, parts = [], self._parts
        _, illisibles = parcourir(racine, gros=gros, progression=avancer, parts=parts,
                                  ignorer={os.path.join(racine, ".Trashes")})
        jetes = self._corbeille_de(racine)
        jetes = parcourir(jetes, progression=avancer)[0] if os.path.isdir(jetes) else 0
        dossiers = [{"nom": os.path.basename(c), "octets": p[0]} for c, p in parts.items()
                    if p[0] and not os.path.basename(c).startswith(".")]
        dossiers.append({"nom": "Corbeille", "octets": jetes})
        dossiers = heapq.nlargest(DOSSIERS, (d for d in dossiers if d["octets"]),
                                  key=lambda d: d["octets"])
        table, fichiers = {}, []
        for octets, chemin, date in heapq.nlargest(25, (
                g for g in gros if os.path.relpath(g[1], racine).split(os.sep)[0]
                not in SYSTEME)):
            ident = "x%d" % next(NUMEROS)
            table[ident] = chemin
            fichiers.append({"id": ident, "nom": os.path.basename(chemin), "octets": octets,
                             "date": date, "lieu": disque["nom"] + os.path.dirname(
                                 chemin)[len(racine):]})
        return table, {"etat": "fini", "dossiers": dossiers, "fichiers": fichiers,
                       "illisibles": illisibles,
                       "reste": max(0, utilise - sum(d["octets"] for d in dossiers))}

    def montrer(self, ident):
        return reveler(self._fichiers.get(ident))

    def jeter(self, ident):
        chemin = self._fichiers.get(ident)
        if not chemin or not os.path.isfile(chemin) or os.path.islink(chemin):
            return {"ok": False, "message": "Ce fichier n'est plus à cet endroit."}
        if not self._corbeille(chemin):
            return {"ok": False, "message": "Ce disque a refusé la mise à la corbeille. Le "
                                            "fichier est resté en place."}
        self._fichiers.pop(ident, None)
        return {"ok": True, "message": "Fichier placé dans la corbeille."}

    # --- Éjection ---------------------------------------------------------

    def ejecter(self, ident):
        def refus(court, message):
            return {"ok": False, "court": court, "message": message}
        disque = self.trouver(ident)
        if not disque:
            return refus("Débranché", "Ce disque n'est plus branché.")
        if self._analyse["etat"] == "en_cours" and self._analyse["disque"] == ident:
            return refus("Analyse en cours", "Arrêtez d'abord l'analyse de ce disque.")
        try:
            r = subprocess.run(
                [commande_systeme("diskutil"), "eject", disque["physique"] or disque["chemin"]],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                env=dict(os.environ, LC_ALL="C", LANG="C"), timeout=120)
        except (OSError, subprocess.SubprocessError):
            return refus("Échec", "macOS n'a pas répondu. Éjectez le disque depuis le Finder.")
        with self._verrou:
            self._lu = None
        if r.returncode or os.path.ismount(disque["chemin"]):
            return refus(*expliquer(r.stdout.decode("utf-8", "replace")))
        return {"ok": True, "court": "Éjecté",
                "message": "Vous pouvez débrancher « %s »." % disque["nom"]}
