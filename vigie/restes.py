"""Fichiers laissés par des applications qui ne sont plus sur ce Mac.

Règles de sécurité :
- un reste n'est proposé que s'il porte l'identifiant d'une application que macOS ne
  connaît plus, et si aucune application du même éditeur n'est installée ;
- les réglages de macOS ne sont jamais proposés ;
- rien n'est supprimé : tout part à la corbeille, et la présence de l'application est
  vérifiée à nouveau juste avant ;
- l'interface ne donne que des identifiants issus de la recherche.
"""

import os
import plistlib
import re
import sys
import threading
import time

from vigie.applications import DONNEES, IDENTIFIANT, TRACES, Applications, applications_en_cours
from vigie.mesures import commande
from vigie.nettoyage import NUMEROS, mettre_a_la_corbeille, reveler, taille

MAC = sys.platform == "darwin"
MINI = 100 * 1000
RECENT = 30 * 86400

# Où une application laisse son identifiant : (dossier, fin du nom à retirer).
ANCRES = (("Preferences", ".plist"), ("Saved Application State", ".savedState"),
          ("HTTPStorages", ""), ("WebKit", ""), ("Application Support", ""),
          ("LaunchAgents", ".plist"))
# macOS lui-même, Vigie, et des composants que beaucoup d'applications embarquent.
EDITEURS_EXCLUS = {"com.apple", "org.cups", "fr.vigie", "org.python", "net.java", "com.oracle",
                   "com.crashlytics", "io.fabric", "io.sentry", "org.sparkle-project",
                   "org.chromium"}
# Un même début d'identifiant pour des éditeurs sans rapport entre eux.
PARTAGES = {"com.github", "io.github", "com.gitlab", "io.gitlab", "com.googlecode",
            "net.sourceforge", "com.electron", "com.yourcompany", "com.example"}
# Trop courants pour désigner une application à eux seuls.
VAGUES = {"client", "desktop", "macos", "macosx", "helper", "agent", "studio", "browser",
          "player", "launcher", "editor", "music", "photos", "notes", "mail", "main", "free",
          "lite", "beta", "data", "framework", "electron", "github", "calendar", "books",
          "messages", "safari", "maps", "home", "news", "dock", "finder", "automator",
          "icloud", "knowledge", "mobilesync", "addressbook", "crashreporter", "application",
          "facetime", "contacts", "podcasts", "translation", "stickers", "diskimages",
          "quicklook", "homebrew", "diagnosticreports", "coresimulator", "clouddocs",
          "cloudkit", "geoservices", "passkit", "familycircle", "reminders", "stocks"}
# Modules installés sans être des applications : (dossier, profondeur).
MODULES = (("PreferencePanes", 1), ("Audio/Plug-Ins", 2), ("Input Methods", 1),
           ("Screen Savers", 1), ("QuickLook", 1), ("Internet Plug-Ins", 1),
           ("Extensions", 1), ("Spotlight", 1), ("SystemExtensions", 2))
PAQUETS = (".app", ".xpc", ".appex", ".prefpane", ".component", ".vst", ".vst3",
           ".aaxplugin", ".saver", ".plugin", ".bundle", ".kext", ".driver",
           ".qlgenerator", ".mdimporter", ".systemextension")
DEDANS = ("Frameworks", "Helpers", "Library/LoginItems", "PlugIns", "XPCServices", "MacOS")


def _nu(nom):
    """« Visual Studio Code » et « visual-studio-code » se valent."""
    return re.sub(r"[\s._-]", "", nom).lower()


def editeur(ident):
    """« com.spotify » pour com.spotify.client."""
    parts = ident.lower().split(".")
    n = 3 if ".".join(parts[:2]) in PARTAGES or parts[1:2] in (["co"], ["com"], ["org"]) else 2
    return ".".join(parts[:n])


def mots(ident):
    """Parties de l'identifiant qui peuvent être le nom de l'application."""
    parts = ident.split(".")
    return [p for p in (parts[-1], parts[1]) if len(p) >= 4 and _nu(p) not in VAGUES]


def paquets(racine, profondeur):
    """Applications et modules rangés sous ce dossier."""
    try:
        with os.scandir(racine) as entrees:
            entrees = [e for e in entrees if not e.name.startswith(".") and e.is_dir()]
    except OSError:
        return
    for e in entrees:
        if e.name.lower().endswith(PAQUETS):
            yield e.path
        elif profondeur > 1:
            yield from paquets(e.path, profondeur - 1)


def programme(chemin):
    """Programme lancé par un fichier LaunchAgents, ou None s'il n'en nomme aucun."""
    try:
        with open(chemin, "rb") as f:
            infos = plistlib.load(f)
        return infos.get("Program") or (infos.get("ProgramArguments") or [None])[0]
    except Exception:  # illisible : on n'en conclut rien
        return None


class Restes:
    def __init__(self, maison=None, racine="/", corbeille=mettre_a_la_corbeille):
        self._maison = maison or os.path.expanduser("~")
        self._bibliotheque = os.path.join(self._maison, "Library")
        self._racine = racine
        self._corbeille = corbeille
        self._verrou = threading.Lock()
        self._table = {}  # identifiant donné à l'interface: (application, chemins, octets)

    # --- Ce qui est installé ----------------------------------------------

    def _installees(self):
        """(identifiants, noms) de tout ce qui est encore installé, en minuscules."""
        systeme = os.path.join(self._racine, "Library")
        lieux = [(os.path.join(self._racine, "Applications"), 3),
                 (os.path.join(self._maison, "Applications"), 3),
                 (os.path.join(systeme, "Application Support"), 4)]
        lieux += [(os.path.join(b, *d.split("/")), n) for b in (systeme, self._bibliotheque)
                  for d, n in MODULES]
        chemins = {p for lieu, n in lieux for p in paquets(lieu, n)}
        if MAC:  # Spotlight connaît celles rangées ailleurs
            trouvees = commande("mdfind", "-0", "kMDItemContentType == "
                                "'com.apple.application-bundle'", delai=20)
            chemins |= {c for c in trouvees.decode("utf-8", "replace").split("\0") if c}
            chemins |= applications_en_cours()
        idents, noms = set(), set()
        for chemin in chemins:
            if "/.Trash/" in chemin or chemin.startswith("/System/"):
                continue
            noms.add(_nu(os.path.splitext(os.path.basename(chemin))[0]))
            internes = [p for d in DEDANS
                        for p in paquets(os.path.join(chemin, "Contents", *d.split("/")), 1)]
            for paquet in [chemin] + internes:
                ident = Applications.fiche(paquet)[0]
                if ident:
                    idents.add(ident.lower())
        for dossier in [os.path.join(self._bibliotheque, "LaunchAgents")] + [
                os.path.join(systeme, d) for d in ("LaunchAgents", "LaunchDaemons")]:
            for nom in self._noms(dossier):
                lance = programme(os.path.join(dossier, nom))
                # Sans la preuve que le programme a disparu, l'application compte comme présente.
                if nom.endswith(".plist") and not (
                        lance and os.path.isabs(lance) and not os.path.exists(lance)):
                    idents.add(nom[:-6].lower())
        idents |= {n.lower() for n in self._noms(os.path.join(systeme, "PrivilegedHelperTools"))}
        return idents, noms

    @staticmethod
    def _connue_de_macos(ident):
        """macOS sait-il encore où se trouve cette application ?"""
        if not MAC:
            return False
        from AppKit import NSWorkspace
        adresse = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(ident)
        return bool(adresse) and "/.Trash/" not in adresse.path() and os.path.exists(
            adresse.path())

    @staticmethod
    def _noms(dossier):
        try:
            return [n for n in os.listdir(dossier) if not n.startswith(".")]
        except OSError:
            return []

    # --- Recherche --------------------------------------------------------

    def _orphelines(self, idents):
        """Identifiants laissés par des applications disparues."""
        editeurs, trouves = {editeur(i) for i in idents} | EDITEURS_EXCLUS, set()
        for dossier, fin in ANCRES:
            for nom in self._noms(os.path.join(self._bibliotheque, dossier)):
                if not nom.endswith(fin):
                    continue
                ident = nom[:len(nom) - len(fin)]
                parts = ident.split(".")
                # « draw.io » est un nom de dossier, pas un identifiant.
                if (not IDENTIFIANT.fullmatch(ident) or not parts[0].isalpha()
                        or len(parts) < 3 and dossier != "Preferences"
                        or parts[-1] in ("binarycookies", "savedState", "ShipIt")
                        or editeur(ident) in editeurs):
                    continue
                trouves.add(ident)
        # com.foo.Bar.helper part avec com.foo.Bar.
        principaux = []
        for ident in sorted(trouves, key=lambda i: (len(i), i)):
            if not any(ident.lower().startswith(p.lower() + ".") or ident.lower() == p.lower()
                       for p in principaux):
                principaux.append(ident)
        return [p for p in principaux if not self._connue_de_macos(p)]

    def _lieux(self, ident, modeles, connus):
        """Ce que cette application a laissé, sous son identifiant ou sous son nom."""
        trouves, noms = {}, {_nu(m) for m in mots(ident)} - connus

        def garder(chemin):
            try:
                infos = os.lstat(chemin)
            except OSError:
                return
            if not os.path.islink(chemin):  # le disque ignore la casse : pas deux fois le même
                trouves[infos.st_dev, infos.st_ino] = chemin
        for modele in modeles:
            dossier, nom = modele.split("/")
            racine = os.path.join(self._bibliotheque, dossier)
            for present in self._noms(racine):
                if "{n}" in nom:
                    if _nu(present) in noms:
                        garder(os.path.join(racine, present))
                else:
                    attendu, bas = nom.replace("{i}", ident).lower(), present.lower()
                    if bas == attendu or bas.startswith(ident.lower() + "."):
                        garder(os.path.join(racine, present))
        return sorted(trouves.values())

    def scanner(self):
        """Deux catégories, comme pour le nettoyage : traces, puis données."""
        idents, noms = self._installees()
        connus = noms | {_nu(p) for i in idents for p in i.split(".")}
        table, traces, donnees, pris = {}, [], [], set()
        for ident in self._orphelines(idents):
            lieux_traces, lieux_donnees = (
                [c for c in self._lieux(ident, modeles, connus) if c not in pris]
                for modeles in (TRACES, DONNEES))
            pris.update(lieux_traces + lieux_donnees)
            t, d = (sum(taille(c) for c in lieux) for lieux in (lieux_traces, lieux_donnees))
            # Un fichier LaunchAgents dont le programme a disparu échoue à chaque connexion.
            agent = any("/LaunchAgents/" in c for c in lieux_traces)
            if t < MINI and d >= MINI:
                lieux_donnees, lieux_traces, d = lieux_donnees + lieux_traces, [], d + t
            nom = self._nom(ident, lieux_donnees + lieux_traces)
            for liste, lieux, octets, assez in (
                    (traces, lieux_traces, t, t >= MINI or agent and lieux_traces),
                    (donnees, lieux_donnees, d, d >= MINI)):
                if not assez:
                    continue
                cle = "r%d" % next(NUMEROS)
                date = max(os.lstat(c).st_mtime for c in lieux)
                table[cle] = (ident, lieux, octets)
                liste.append({"id": cle, "nom": nom, "identifiant": ident, "octets": octets,
                              "date": date, "coche": time.time() - date > RECENT,
                              "lieux": ["~" + c[len(self._maison):] for c in lieux]})
        with self._verrou:
            self._table = table
        categories = []
        for cle, titre, detail, precoche, elements in (
                ("traces", "Caches et réglages",
                 "Sans utilité une fois l'application partie.", True, traces),
                ("donnees", "Données",
                 "Peuvent contenir des projets ou des sauvegardes. À vérifier avant de cocher.",
                 False, donnees)):
            elements.sort(key=lambda e: -e["octets"])
            categories.append({"cle": cle, "titre": titre, "detail": detail,
                               "precoche": precoche, "elements": elements,
                               "octets": sum(e["octets"] for e in elements)})
        return {"categories": categories}

    @staticmethod
    def _nom(ident, lieux):
        """Le nom d'un dossier laissé, sinon celui que suggère l'identifiant."""
        possibles = mots(ident) or [ident.split(".")[-1]]
        for mot in possibles:
            for chemin in lieux:
                if _nu(os.path.basename(chemin)) == _nu(mot):
                    return os.path.basename(chemin)
        return possibles[0][:1].upper() + possibles[0][1:]

    # --- Tri --------------------------------------------------------------

    def chemins(self):
        """Tout ce que propose la dernière recherche."""
        with self._verrou:
            return {c for _, lieux, _ in self._table.values() for c in lieux}

    def montrer(self, cle):
        element = self._table.get(cle)
        return reveler(max(element[1], key=taille)) if element else False

    def jeter(self, cles):
        """Met les restes choisis à la corbeille."""
        with self._verrou:
            choisis = [self._table.pop(c) for c in cles if c in self._table]
        if not choisis:
            return {"octets": 0, "nombre": 0, "echecs": 0}
        # L'application a pu être réinstallée depuis la recherche.
        editeurs = {editeur(i) for i in self._installees()[0]}
        octets, nombre, echecs = 0, 0, 0
        for ident, lieux, taille_lue in choisis:
            if editeur(ident) in editeurs or self._connue_de_macos(ident):
                echecs += 1
                continue
            rates = [c for c in lieux if os.path.lexists(c) and (
                os.path.islink(c) or not self._corbeille(c))]
            echecs += bool(rates)
            if not rates:
                octets, nombre = octets + taille_lue, nombre + 1
        return {"octets": octets, "nombre": nombre, "echecs": echecs}
