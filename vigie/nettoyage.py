"""Analyse du stockage et nettoyage.

Règles de sécurité :
- seuls les emplacements listés ici peuvent être vidés, jamais un chemin reçu
  de l'interface (elle ne manipule que des identifiants issus de l'analyse) ;
- les liens symboliques ne sont jamais suivis ;
- les fichiers personnels ne sont jamais supprimés : au mieux, mis à la corbeille.
"""

import heapq
import itertools
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time

MAC = sys.platform == "darwin"
SF_DATALESS = 0x40000000  # fichier iCloud non téléchargé
GROS_FICHIER = 200 * 1000 * 1000
AGE_JOURNAUX = 7 * 86400
SEMAINE = 7 * 86400
PART = 20 * 1000 * 1000  # un dossier plus petit ne compte pas dans le bilan

# Caches sensibles ou longs à reconstituer : on n'y touche pas.
CACHES_EXCLUS = ("com.apple.", "cloudkit", "familycircle", "geoservices", "passkit",
                 "ms-playwright", "cypress", "vigie", "org.python.python")
CACHES_DEV = ("Homebrew", "pip", "Yarn", "pnpm", "go-build", "CocoaPods", "typescript")

# Dossiers qui sont en réalité un seul document : ne jamais en extraire un fichier.
PAQUETS = (".photoslibrary", ".app", ".musiclibrary", ".tvlibrary", ".fcpbundle",
           ".imovielibrary", ".sparsebundle", ".logicx", ".band", ".bundle", ".framework",
           ".aplibrary", ".pkg", ".xcodeproj", ".utm", ".pvm", ".vmwarevm")


# Jamais réutilisés : un numéro resté à l'écran ne peut pas désigner autre chose
# après une nouvelle recherche.
NUMEROS = itertools.count()


def _place(infos):
    return getattr(infos, "st_blocks", 0) * 512


def parcourir(racine, vus=None, gros=None, ignorer=(), progression=None, parts=None, niveau=1):
    """Taille réelle d'un dossier. Renvoie (octets, dossiers illisibles).

    `parts` reçoit {chemin: [octets, octets créés depuis une semaine]} pour chaque
    dossier situé `niveau` crans plus bas, et pour les gros fichiers posés au-dessus.
    """
    vus = set() if vus is None else vus
    recent = time.time() - SEMAINE
    total, illisibles = 0, 0
    try:
        appareil = os.stat(racine).st_dev
    except OSError:
        return 0, 1
    pile = [(racine, False, 1, None)]
    while pile:
        dossier, dans_paquet, cran, part = pile.pop()
        if progression:
            progression(dossier)
        # macOS peut refuser un dossier à l'ouverture, mais aussi en pleine lecture.
        try:
            with os.scandir(dossier) as entrees:
                for e in entrees:
                    try:
                        infos = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if getattr(infos, "st_flags", 0) & SF_DATALESS or e.path in ignorer:
                        continue
                    if infos.st_dev != appareil:  # autre disque ou appareil monté ici
                        continue
                    if stat.S_ISDIR(infos.st_mode):
                        paquet = dans_paquet or e.name.lower().endswith(PAQUETS)
                        dedans = part
                        if parts is not None and part is None and cran == niveau:
                            dedans = parts.setdefault(e.path, [0, 0])
                        pile.append((e.path, paquet or e.name.startswith("."), cran + 1, dedans))
                        continue
                    if infos.st_nlink > 1:  # lien physique : ne compter qu'une fois
                        cle = (infos.st_dev, infos.st_ino)
                        if cle in vus:
                            continue
                        vus.add(cle)
                    place = _place(infos)
                    total += place
                    compte = part
                    if parts is not None and part is None and place >= PART:
                        compte = parts.setdefault(e.path, [0, 0])
                    if compte is not None:
                        compte[0] += place
                        if getattr(infos, "st_birthtime", infos.st_mtime) >= recent:
                            compte[1] += place
                    if (gros is not None and place >= GROS_FICHIER and not dans_paquet
                            and stat.S_ISREG(infos.st_mode)):
                        gros.append((place, e.path, infos.st_mtime))
        except OSError:
            illisibles += 1
    return total, illisibles


def taille(chemin):
    try:
        infos = os.lstat(chemin)
    except OSError:
        return 0
    if stat.S_ISDIR(infos.st_mode):
        return parcourir(chemin)[0]
    return _place(infos)


def finder(*lignes, argument=None):
    """Demande une action au Finder. Renvoie None si elle a réussi, sinon l'explication."""
    if not MAC:
        return "Disponible uniquement sur macOS."
    script = [x for ligne in lignes for x in ("-e", ligne)]
    r = subprocess.run(["osascript"] + script + ([argument] if argument else []),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode == 0:
        return None
    erreur = r.stderr.decode("utf-8", "replace")
    if "-1743" in erreur:
        return ("Autorisez Vigie à contrôler le Finder dans Réglages Système, "
                "Confidentialité et sécurité, Automatisation.")
    return "Annulé." if "-128" in erreur else "Le Finder a refusé."


def mettre_a_la_corbeille(chemin):
    """Vrai si l'élément est parti à la corbeille. Ne demande jamais rien à l'écran."""
    if not MAC:
        return False
    from Foundation import NSFileManager, NSURL
    return bool(NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        NSURL.fileURLWithPath_(chemin), None, None)[0])


def jeter(chemin):
    """Met un élément à la corbeille. Renvoie None si c'est fait, sinon l'explication."""
    if not MAC:
        return "Disponible uniquement sur macOS."
    if mettre_a_la_corbeille(chemin):
        return None
    # Une app de l'App Store demande un mot de passe, que seul le Finder sait réclamer.
    return finder("on run argv",
                  'tell application "Finder" to delete (POSIX file (item 1 of argv) as alias)',
                  "end run", argument=chemin)


def reveler(chemin):
    """Montre un élément dans le Finder."""
    if chemin and os.path.exists(chemin) and MAC:
        subprocess.run(["open", "-R", chemin])
        return True
    return False


def applications_ouvertes():
    """Noms sous lesquels les apps en cours peuvent ranger leurs caches."""
    if not MAC:
        return set()
    from AppKit import NSWorkspace
    noms = set()
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        ident = (app.bundleIdentifier() or "").lower()
        if ident:
            noms.add(ident)
            morceaux = ident.split(".")
            if len(morceaux) >= 3 and morceaux[1] != "apple":
                noms.add(morceaux[1])  # com.google.Chrome range ses caches dans « Google »
        if app.localizedName():
            noms.add(app.localizedName().lower())
    return noms


class Entretien:
    def __init__(self, maison=None, applications="/Applications"):
        self._applications = applications
        self._maison = maison or os.path.expanduser("~")
        self._verrou = threading.Lock()
        self._cibles = {}
        self._fichiers = {}
        self._analyse = {"etat": "vide"}
        self.a_la_fin = lambda releve: None  # reçoit la taille des dossiers, ou None

    def _dans(self, *morceaux):
        return os.path.join(self._maison, *morceaux)

    # --- Nettoyage --------------------------------------------------------

    def scanner(self, sauf=()):
        """Cherche ce qui peut être supprimé sans perte.

        Un dossier de `sauf`, ou qui en contient un, est proposé par une autre recherche.
        """
        ailleurs = tuple(c + os.sep for c in sauf)
        ouvertes = applications_ouvertes()
        cibles, categories = {}, []

        def ajouter(cle, titre, detail, elements, precoche=True):
            liste = []
            for nom, chemin, genre in elements:
                if any(c.startswith(chemin + os.sep) for c in ailleurs):
                    continue
                octets = self._taille_cible(chemin, genre)
                if octets < 100 * 1000:
                    continue
                ident = "c%d" % next(NUMEROS)
                cibles[ident] = (chemin, genre)
                liste.append({"id": ident, "nom": nom, "octets": octets})
            liste.sort(key=lambda x: -x["octets"])
            categories.append({"cle": cle, "titre": titre, "detail": detail,
                               "elements": liste, "precoche": precoche,
                               "octets": sum(x["octets"] for x in liste)})

        racine = self._dans("Library", "Caches")
        caches, laisses = [], []
        for nom in self._enfants(racine):
            bas = nom.lower()
            if bas.startswith(CACHES_EXCLUS) or nom in CACHES_DEV:
                continue
            if bas in ouvertes:
                laisses.append(nom)
                continue
            caches.append((nom, os.path.join(racine, nom), "dossier"))
        ajouter("caches", "Caches des applications",
                "Copies temporaires que les applications recréent au besoin.", caches)

        journaux = self._dans("Library", "Logs")
        ajouter("journaux", "Journaux de plus de 7 jours",
                "Comptes rendus techniques, utiles seulement en cas de panne récente.",
                [(n, os.path.join(journaux, n), "journal") for n in self._enfants(journaux)])

        dev = [(n, os.path.join(racine, n), "dossier") for n in CACHES_DEV]
        dev += [("npm", self._dans(".npm", "_cacache"), "dossier"),
                ("Xcode DerivedData",
                 self._dans("Library", "Developer", "Xcode", "DerivedData"), "dossier")]
        ajouter("dev", "Caches de développement",
                "Seront retéléchargés ou recompilés à la prochaine utilisation.",
                [d for d in dev if os.path.isdir(d[1])], precoche=False)

        with self._verrou:
            self._cibles = cibles
        return {"categories": categories, "ignores": sorted(laisses)}

    @staticmethod
    def _enfants(dossier):
        try:
            return sorted(n for n in os.listdir(dossier) if not n.startswith("."))
        except OSError:
            return []

    def corbeille(self, ailleurs=()):
        """`ailleurs` : corbeilles des disques externes, que le Finder vide avec celle du Mac."""
        octets, lisible, vide = 0, True, True
        for chemin in [self._dans(".Trash"), *ailleurs]:
            try:
                if [n for n in os.listdir(chemin) if n != ".DS_Store"]:
                    octets, vide = octets + taille(chemin), False
            except PermissionError:
                lisible = False
            except OSError:
                pass
        return {"lisible": lisible, "octets": octets if lisible else None,
                "vide": lisible and vide}

    def _anciens(self, chemin):
        """Fichiers journaux non modifiés depuis 7 jours."""
        limite = time.time() - AGE_JOURNAUX
        if os.path.islink(chemin):
            return
        if os.path.isfile(chemin):
            if os.lstat(chemin).st_mtime < limite:
                yield chemin
            return
        for dossier, _, fichiers in os.walk(chemin, followlinks=False):
            for nom in fichiers:
                f = os.path.join(dossier, nom)
                try:
                    infos = os.lstat(f)
                except OSError:
                    continue
                if stat.S_ISREG(infos.st_mode) and infos.st_mtime < limite:
                    yield f

    def _taille_cible(self, chemin, genre):
        if os.path.islink(chemin):
            return 0
        if genre == "journal":
            return sum(taille(f) for f in self._anciens(chemin))
        return taille(chemin)

    def nettoyer(self, identifiants):
        """Supprime définitivement les éléments choisis parmi ceux du dernier scan."""
        with self._verrou:
            choisis = [self._cibles.pop(i) for i in identifiants if i in self._cibles]
        # Une app a pu être ouverte entre le scan et le clic.
        ouvertes = applications_ouvertes()
        libere, echecs = 0, 0
        for chemin, genre in choisis:
            if os.path.islink(chemin) or os.path.basename(chemin).lower() in ouvertes:
                echecs += 1
                continue
            avant = self._taille_cible(chemin, genre)
            if genre == "journal":
                for f in list(self._anciens(chemin)):
                    try:
                        os.unlink(f)
                    except OSError:
                        echecs += 1
            else:
                echecs += self._vider(chemin)
            libere += max(0, avant - self._taille_cible(chemin, genre))
        return {"libere": libere, "echecs": echecs}

    @staticmethod
    def _vider(chemin):
        """Vide un dossier en le conservant. Renvoie le nombre d'échecs."""
        echecs = []
        if not os.path.isdir(chemin):
            try:
                os.unlink(chemin)
            except OSError:
                echecs.append(chemin)
            return len(echecs)
        try:
            noms = os.listdir(chemin)
        except OSError:
            return 1
        for nom in noms:
            enfant = os.path.join(chemin, nom)
            try:
                if os.path.isdir(enfant) and not os.path.islink(enfant):
                    shutil.rmtree(enfant, onerror=lambda f, c, e: echecs.append(c))
                else:
                    os.unlink(enfant)
            except OSError:
                echecs.append(enfant)
        return len(echecs)

    def vider_corbeille(self):
        """Passe par le Finder, qui gère les volumes externes et les fichiers verrouillés."""
        erreur = finder('tell application "Finder" to empty trash')
        if erreur == "Le Finder a refusé.":
            erreur = ("Le Finder n'a pas vidé la corbeille. Elle est peut-être déjà vide, "
                      "ou un fichier est en cours d'utilisation.")
        return {"ok": not erreur, "message": erreur or "Corbeille vidée."}

    # --- Analyse du stockage ----------------------------------------------

    def analyser(self, utilise):
        with self._verrou:
            if self._analyse["etat"] == "en_cours":
                return
            self._analyse = {"etat": "en_cours", "dossier": "", "debut": time.time()}
        threading.Thread(target=self._analyser, args=(utilise,), daemon=True).start()

    def etat_analyse(self):
        with self._verrou:
            return dict(self._analyse)

    def _analyser(self, utilise):
        def progression(titre):
            self._analyse["dossier"] = titre
        try:
            table, resultat, releve = self.mesurer(utilise, progression)
        except Exception as e:
            table, resultat, releve = {}, {"etat": "erreur", "message": str(e)}, None
        self.a_la_fin(releve)
        with self._verrou:
            self._fichiers, self._analyse = table, resultat

    def mesurer(self, utilise, progression=lambda titre: None):
        """Renvoie ({numéro: gros fichier}, résultat à afficher, relevé pour le bilan)."""
        # Les conteneurs d'apps et iCloud déclencheraient des demandes d'accès en série.
        # DeviceFS montre les fichiers des iPhone reliés à Xcode, pas ceux du Mac.
        ignorer = {self._dans("Library", *p) for p in (
            ("Containers",), ("Group Containers",), ("Mobile Documents",), ("CloudStorage",),
            ("Daemon Containers",), ("Developer", "CoreDevice", "DeviceFS"))}
        # (titre, dossier, y chercher les gros fichiers, finesse du relevé)
        lieux = [("Applications", self._applications, False, 1)]
        lieux += [(titre, self._dans(nom), True, 1) for titre, nom in (
            ("Bureau", "Desktop"), ("Documents", "Documents"),
            ("Téléchargements", "Downloads"), ("Vidéos", "Movies"),
            ("Musique", "Music"), ("Images", "Pictures"))]
        lieux.append(("Données des applications", self._dans("Library"), False, 2))
        # Le reste du dossier personnel : projets, et dossiers cachés des outils.
        ailleurs = {chemin for _, chemin, _, _ in lieux} | {self._dans(".Trash")}
        lieux.append(("Autres dossiers personnels", self._maison, True, 2))

        vus, gros, dossiers, illisibles, parts, bloques = set(), [], [], 0, {}, []
        for titre, chemin, chercher, niveau in lieux:
            if not os.path.isdir(chemin):
                continue
            progression(titre)
            octets, rates = parcourir(
                chemin, vus, gros if chercher else None,
                ignorer | ailleurs if chemin == self._maison else ignorer,
                parts=parts, niveau=niveau)
            illisibles += rates
            bloque = octets == 0 and rates > 0
            dossiers.append({"nom": titre, "octets": octets, "bloque": bloque})
            if bloque:
                bloques.append(self._court(chemin))
        dossiers.sort(key=lambda d: -d["octets"])
        reste = max(0, utilise - sum(d["octets"] for d in dossiers))
        fichiers, table = [], {}
        for octets, chemin, date in heapq.nlargest(25, gros):
            ident = "f%d" % next(NUMEROS)
            table[ident] = chemin
            fichiers.append({
                "id": ident, "nom": os.path.basename(chemin), "octets": octets, "date": date,
                "lieu": self._court(os.path.dirname(chemin))})
        resultat = {"etat": "fini", "dossiers": dossiers, "reste": reste,
                    "fichiers": fichiers, "illisibles": illisibles}
        lourds = heapq.nlargest(400, ((v[0], c) for c, v in parts.items() if v[0] >= PART))
        releve = {"date": time.time(), "bloques": bloques,
                  "lieux": {self._court(c): parts[c] for _, c in lourds}}
        return table, resultat, releve

    def _court(self, chemin):
        """« ~/Movies » plutôt que le chemin complet."""
        if chemin == self._maison or chemin.startswith(self._maison + "/"):
            return "~" + chemin[len(self._maison):]
        return chemin

    def montrer(self, ident):
        return reveler(self._fichiers.get(ident))

    def mettre_corbeille(self, ident):
        chemin = self._fichiers.get(ident)
        if not chemin or not os.path.isfile(chemin) or os.path.islink(chemin):
            return {"ok": False, "message": "Ce fichier n'est plus à cet endroit."}
        erreur = jeter(chemin)
        if erreur:
            return {"ok": False, "message": erreur}
        with self._verrou:
            self._fichiers.pop(ident, None)
            self._analyse["fichiers"] = [
                f for f in self._analyse.get("fichiers", []) if f["id"] != ident]
        return {"ok": True, "message": "Fichier placé dans la corbeille."}


def relever_en_arriere_plan(utilise):
    """Refait l'analyse sans rien afficher, et renvoie la taille des dossiers, ou None.

    Dans un processus à part : macOS le ralentit dès que le Mac sert à autre chose,
    ce qui figerait Vigie si l'analyse partageait son interpréteur.
    """
    python = os.path.join(sys.prefix, "bin", "python3")
    r = subprocess.run(["/usr/sbin/taskpolicy", "-b", python, os.path.abspath(__file__),
                        str(int(utilise))], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, timeout=3600)
    return json.loads(r.stdout) if r.returncode == 0 else None


if __name__ == "__main__":
    print(json.dumps(Entretien().mesurer(int(sys.argv[1]))[2]))
