"""Fenêtre principale, et panneau de la barre des menus."""

import base64
import json
import os
import re
import sys
import threading
import time

import psutil
import webview

from vigie import VERSION
from vigie.applications import Applications
from vigie.bilan import Bilan
from vigie.causes import Causes
from vigie.energie import Energie
from vigie.suivi import Suivi
from vigie.disques import Disques
from vigie.doublons import Doublons
from vigie.maj import MiseAJour, nouveautes_installees
from vigie.mesures import VOLUME, Collecteur, Journal
from vigie.montage import Montage
from vigie.nettoyage import Entretien, relever_en_arriere_plan
from vigie.oublies import MOIS, Oublies
from vigie.restes import Restes

MAC = sys.platform == "darwin"
ICI = os.path.dirname(os.path.abspath(__file__))
DONNEES = os.path.expanduser(
    "~/Library/Application Support/Vigie" if MAC else "~/.local/share/vigie")
AGENT = os.path.expanduser("~/Library/LaunchAgents/fr.vigie.demarrage.plist")
WIDGET = (344, 490)
FOND = "#0A0E16"  # celui de la page, `--fond` dans commun.css
SOCLES = ("cpu", "ram", "disque", "batterie")
ONGLETS = ("bilan", "stockage", "applications", "nettoyage")
COMPOSANTS = ("cpu", "ram", "disque", "batterie", "net")
MENUS = {
    "global.quit": "Quitter", "global.cancel": "Annuler",
    "cocoa.menu.about": "À propos de", "cocoa.menu.view": "Présentation",
    "cocoa.menu.edit": "Édition", "cocoa.menu.hide": "Masquer",
    "cocoa.menu.hideOthers": "Masquer les autres", "cocoa.menu.showAll": "Tout afficher",
    "cocoa.menu.quit": "Quitter", "cocoa.menu.fullscreen": "Plein écran",
    "cocoa.menu.cut": "Couper", "cocoa.menu.copy": "Copier", "cocoa.menu.paste": "Coller",
    "cocoa.menu.selectAll": "Tout sélectionner",
}


def police(chemin):
    with open(chemin, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")


def page(nom):
    """Assemble une page autonome, styles et scripts compris.

    Donner un chemin à pywebview lancerait un serveur web local, et macOS
    demanderait l'accès au réseau local à l'ouverture.
    """
    def lire(fichier):
        with open(os.path.join(ICI, "ui", fichier), encoding="utf-8") as f:
            return f.read()
    html = re.sub(r'<link rel="stylesheet" href="([\w.]+)">',
                  lambda m: "<style>%s</style>" % lire(m.group(1)), lire(nom))
    html = re.sub(r"url\(([\w-]+\.woff2)\)", lambda m: "url(data:font/woff2;base64,%s)" % police(
        os.path.join(ICI, "ui", m.group(1))), html)
    return re.sub(r'<script src="([\w.]+)"></script>',
                  lambda m: "<script>%s</script>" % lire(m.group(1)), html)


class Preferences:
    """Petit fichier JSON : réglages, place du panneau épinglé, alertes déjà signalées."""

    def __init__(self):
        self._fichier = os.path.join(DONNEES, "preferences.json")
        self._valeurs = {
            "epingle": False, "position": None, "version": None, "signalees": {},
            "barre": ["cpu", "ram", "disque"], "chiffre": None, "couleur": False,
            "alertes": ["cpu", "ram", "disque", "batterie"], "raccourci": False,
            # Bulle du lundi, dernière semaine annoncée, et empreinte de l'app qui a eu
            # l'accès aux dossiers : une autre empreinte ferait revenir les demandes de macOS.
            "lundi": True, "semaine": None, "acces": None,
            # Annoncer les nouvelles versions, et la dernière déjà annoncée.
            "versions": True, "annoncee": None,
            # Pendant qu'une application est suivie : ne pas dormir. À la fin : un son.
            "eveil": True, "son": True,
            "montage": [],  # disques externes où chercher aussi les caches de montage
            "oublies": 6}  # mois sans servir avant qu'un fichier compte comme oublié
        try:
            with open(self._fichier, encoding="utf-8") as f:
                self._valeurs.update(json.load(f))
        except (OSError, ValueError):
            pass
        if self._valeurs.pop("chiffres", False):  # réglage de la version 1.2
            self._valeurs["chiffre"] = "cpu"

    def __getitem__(self, cle):
        return self._valeurs[cle]

    def __setitem__(self, cle, valeur):
        self._valeurs[cle] = valeur
        os.makedirs(DONNEES, exist_ok=True)
        with open(self._fichier, "w", encoding="utf-8") as f:
            json.dump(self._valeurs, f)


class Pont:
    """Fonctions appelables depuis l'interface. Rien d'autre n'est exposé."""

    def __init__(self, vigie):
        self._v = vigie

    def mesures(self):
        m = self._v.collecteur.instantane()
        return m and dict(m, version_prete=self._v.version_prete(), suivi=self._v.etat_suivi(),
                          externes=self._v.disques.fiches(self._v.prefs["montage"]))

    def machine(self):
        return self._v.collecteur.machine()

    def scanner(self):
        """Hors de ce que les autres recherches proposent déjà, pour ne rien compter deux fois."""
        return self._v.entretien.scanner(self._v.restes.chemins() | self._v.montage.chemins())

    def nettoyer(self, identifiants):
        return self._v.entretien.nettoyer([str(i) for i in identifiants])

    def corbeille(self):
        return self._v.entretien.corbeille(self._v.disques.corbeilles())

    def vider_corbeille(self):
        return self._v.entretien.vider_corbeille()

    def chercher_doublons(self):
        self._v.doublons.chercher()

    def arreter_doublons(self):
        self._v.doublons.arreter()

    def etat_doublons(self):
        return self._v.doublons.etat()

    def jeter_doublons(self, identifiants):
        return self._v.doublons.jeter([str(i) for i in identifiants])

    def chercher_restes(self):
        return self._v.restes.scanner()

    def jeter_restes(self, identifiants):
        return self._v.restes.jeter([str(i) for i in identifiants])

    def chercher_oublies(self):
        self._v.oublies.chercher()
        return self.trier_oublies()

    def trier_oublies(self, mois=None):
        """Reprend la dernière recherche. Les fichiers en double se trient dans leur onglet."""
        if mois in MOIS:
            self._v.prefs["oublies"] = mois
        return self._v.oublies.trier(self._v.prefs["oublies"], self._v.doublons.chemins())

    def jeter_oublies(self, identifiants):
        return self._v.oublies.jeter([str(i) for i in identifiants])

    def chercher_montage(self):
        return self._v.montage.chercher(
            self._v.disques.pour_montage(self._v.prefs["montage"]))

    def arreter_montage(self):
        self._v.montage.arreter()

    def choisir_disque(self, ident, actif):
        """Ajoute un disque externe à la recherche des caches de montage, ou l'en retire."""
        disque = self._v.disques.trouver(str(ident))
        if disque:
            autres = [u for u in self._v.prefs["montage"] if u != disque["uuid"]]
            self._v.prefs["montage"] = autres + [disque["uuid"]] * bool(actif)

    def jeter_montage(self, identifiants):
        return self._v.montage.jeter([str(i) for i in identifiants])

    def montrer_element(self, ident):
        """Montre dans le Finder un élément de l'onglet Nettoyage."""
        return any(x.montrer(str(ident)) for x in (
            self._v.doublons, self._v.restes, self._v.oublies, self._v.montage))

    def analyser(self):
        m = self._v.collecteur.instantane()
        self._v.entretien.analyser(m["disque"]["utilise"] if m else 0)

    def etat_analyse(self):
        return self._v.entretien.etat_analyse()

    def analyser_disque(self, ident):
        return self._v.disques.analyser(str(ident))

    def etat_disque(self):
        return self._v.disques.etat()

    def arreter_disque(self):
        self._v.disques.arreter()

    def ejecter(self, ident):
        return self._v.disques.ejecter(str(ident))

    def montrer(self, ident):
        return self._v.entretien.montrer(str(ident)) or self._v.disques.montrer(str(ident))

    def mettre_corbeille(self, ident):
        """Un gros fichier trouvé par l'analyse de ce Mac, ou d'un disque externe."""
        ident = str(ident)
        return (self._v.disques.jeter if ident.startswith("x")
                else self._v.entretien.mettre_corbeille)(ident)

    def lister_applications(self):
        self._v.applications.lister()

    def etat_applications(self):
        return self._v.applications.etat()

    def icone_application(self, ident):
        return self._v.dessin(self._v.applications.dossier(str(ident)))

    def fichiers_associes(self, ident):
        return self._v.applications.associes(str(ident))

    def desinstaller(self, ident, traces, donnees):
        return self._v.applications.desinstaller(str(ident), bool(traces), bool(donnees))

    def bilan(self):
        return dict(self._v.bilan.resume(), lundi=self._v.prefs["lundi"])

    def montrer_bilan(self, ident):
        return self._v.bilan.montrer(str(ident))

    def icone_bilan(self, nom):
        return self._v.dessin(self._v.bilan.dossier(str(nom)))

    def preferences(self):
        return {"epingle": self._v.prefs["epingle"], "icone_visible": self._v.icone_visible()}

    def epingler(self, actif):
        self._v.epingler(bool(actif))

    def details(self, cle):
        return self._v.collecteur.details(cle if cle in COMPOSANTS else None)

    def historique(self, champs, minutes):
        connus = [c for c in champs if c in Journal.CHAMPS]
        serie = self._v.collecteur.journal.serie(connus, 1440 if minutes == 1440 else 60)
        champ = {"cpu": "apps", "ram": "memoires"}.get(connus[0]) if connus else None
        if champ:  # au passage de la souris, le panneau nomme les applications d'alors
            serie["applications"] = self._v.causes.a_chaque_point(champ, serie)
        elif connus == ["batterie"]:
            serie["applications"] = self._v.energie.a_chaque_point(serie)
        return serie

    def journee(self):
        return self._v.causes.journee(self._v.collecteur.journal)

    def ouvrir_moment(self, instant, duree=60):
        """Montre dans la grande fenêtre ce qui se passait à ce point d'une courbe."""
        self._v.ouvrir("moment", self._v.causes.pire_minute(int(instant), int(duree)))

    def decharges(self, ident=None):
        """Ce qui a vidé la batterie. `ident` : la décharge à détailler, sinon la dernière."""
        return self._v.energie.decharges(ident)

    def ouvrir_energie(self, instant=None):
        self._v.ouvrir("energie", int(instant) if instant else None)

    def reglages(self):
        return self._v.reglages()

    def regler(self, cle, valeur):
        self._v.regler(cle, valeur)
        return self._v.reglages()

    def quitter_application(self, nom):
        """Demande à une application de se fermer. Elle peut proposer d'enregistrer."""
        return self._v.quitter_application(str(nom))

    def suivre(self, nom, actif):
        """Prévenir quand une application aura fini, ou ne plus s'en occuper."""
        suivi = self._v.suivi
        fait = suivi.suivre(str(nom)) if actif else suivi.arreter(str(nom))
        return {"fait": bool(fait), "suivi": self._v.etat_suivi()}

    def quitter_vigie(self):
        self._v.tout_quitter()

    def icone(self, nom):
        """Nom et icône d'une application en cours, ou None."""
        return self._v.icone(str(nom))

    def ouvrir(self, destination=None):
        self._v.ouvrir(destination if destination in SOCLES + ONGLETS + ("version",)
                       else None)

    def version(self):
        return {"version": VERSION, "nouveau": nouveautes_installees(),
                "vient_de_changer": self._v.vient_de_changer()}

    def nouveautes(self):
        """Ce que changent les versions publiées depuis celle-ci."""
        return self._v.maj.publiees

    def mettre_a_jour(self):
        return self._v.maj.lancer()


class Vigie:
    def __init__(self, discret=False):
        self.prefs = Preferences()
        journal = Journal(os.path.join(DONNEES, "historique.json"))
        self.bilan = Bilan(DONNEES)
        disque = os.statvfs(VOLUME)
        self.bilan.amorcer(journal.minutes(), disque.f_blocks * disque.f_frsize)
        self.causes = Causes(os.path.join(DONNEES, "causes.json"), coeurs=psutil.cpu_count())
        self.energie = Energie(os.path.join(DONNEES, "energie.json"))
        self.suivi, self._eveil = Suivi(), None
        self.collecteur = Collecteur(journal, self.bilan, self.causes, self.energie, self.suivi)
        self.collecteur.abonner(self._veiller)
        self.collecteur.abonner(self._relever)
        self.collecteur.abonner(self._guetter_version)
        self._releve_apres = time.time() + 600  # laisse le Mac démarrer tranquille
        self._version_apres = time.time() + 30
        self.entretien = Entretien()
        self.entretien.a_la_fin = self._analyse_finie
        self.applications = Applications()
        self.doublons = Doublons()
        self.restes = Restes()
        self.oublies = Oublies()
        self.montage = Montage()
        self.disques = Disques()
        self.maj = MiseAJour(DONNEES)
        self._version_precedente = self.prefs["version"]
        if self._version_precedente != VERSION:
            self.prefs["version"] = VERSION
        self._discret = discret
        self._quitte = False
        self._barre = None
        pont = Pont(self)

        self.principale = webview.create_window(
            "Vigie", html=page("index.html"), js_api=pont,
            width=1120, height=780, min_size=(860, 620), hidden=discret,
            background_color=FOND)
        self.widget = webview.create_window(
            "Widget Vigie", html=page("widget.html"), js_api=pont,
            width=WIDGET[0], height=WIDGET[1], min_size=WIDGET, resizable=False,
            frameless=True, easy_drag=True, transparent=True, focus=False,
            hidden=MAC or not self.prefs["epingle"])

        self.principale.events.closing += self._fermer_principale
        self.widget.events.closing += self._fermer_widget

    def vient_de_changer(self):
        """Vrai une seule fois, à la première ouverture après une mise à jour."""
        precedente, self._version_precedente = self._version_precedente, VERSION
        return precedente not in (None, VERSION)

    # --- Fenêtres ---------------------------------------------------------

    def _fermer_principale(self):
        """Fermer la fenêtre laisse Vigie dans la barre des menus."""
        if self._quitte or not MAC:
            return True
        self.principale.hide()
        self._sur_le_fil(self._barre.dock, False)
        return False

    def _fermer_widget(self):
        if self._quitte or not MAC:
            return True
        self.epingler(False)
        return False

    @staticmethod
    def _sur_le_fil(fonction, *args):
        from PyObjCTools import AppHelper
        AppHelper.callAfter(fonction, *args)

    def ouvrir(self, destination=None, instant=None):
        if MAC:
            self._sur_le_fil(self._barre.dock, True)
        self.principale.show()
        if MAC:
            self._sur_le_fil(self._barre.panneau.fermer)
            # Une fenêtre réduite dans le Dock ne revient pas d'elle-même.
            self._sur_le_fil(self.principale.native.deminiaturize_, None)
        if destination:
            self.principale.evaluate_js("%s(%s)" % (
                {"version": "montrerVersion", "moment": "montrerMoment",
                 "energie": "montrerEnergie"}.get(destination)
                or ("montrerOnglet" if destination in ONGLETS else "montrerBac"),
                json.dumps(instant if destination in ("moment", "energie") else destination)))

    def ouvrir_ailleurs(self, destination):
        """Depuis le fil principal, que `evaluate_js` ne doit pas bloquer."""
        threading.Thread(target=self.ouvrir, args=(destination,), daemon=True).start()

    def epingler(self, actif):
        """Garde le panneau à l'écran, ou le range dans la barre des menus."""
        self.prefs["epingle"] = actif
        if MAC:
            self._sur_le_fil(self._barre.epingler, actif)
        elif actif:
            self.widget.show()
        else:
            self.widget.hide()

    def reglages(self):
        m = self.collecteur.instantane()
        return dict({c: self.prefs[c] for c in ("barre", "chiffre", "couleur", "alertes",
                                                "raccourci", "versions")},
                    demarrage=self.au_demarrage(), version=VERSION,
                    batterie=bool(m and m["batterie"]))

    def regler(self, cle, valeur):
        if cle in ("barre", "alertes"):
            valeur = [c for c in COMPOSANTS if c in valeur]
            if cle == "barre" and not valeur:
                return  # une icône vide serait introuvable
        elif cle == "chiffre":
            valeur = valeur if valeur in COMPOSANTS else None
        elif cle in ("couleur", "raccourci", "lundi", "versions", "eveil", "son"):
            valeur = bool(valeur)
            if cle == "versions":
                self._version_apres = 0  # réactivée : la réponse doit venir tout de suite
        elif cle == "demarrage":
            return self.regler_demarrage(bool(valeur))
        else:
            return
        self.prefs[cle] = valeur
        if self._barre:
            self._sur_le_fil(self._barre.appliquer, cle)

    def quitter_application(self, nom):
        dossier = self.collecteur.dossier_application(nom)
        if not (MAC and dossier):
            return False
        from vigie import barre
        return barre.quitter_application(dossier)

    def tout_quitter(self):
        if MAC:
            import AppKit
            self._sur_le_fil(AppKit.NSApp.terminate_, None)
        else:
            self.principale.destroy()

    def icone_visible(self):
        return self._barre.vue if self._barre else None

    def icone(self, nom):
        dossier = self.collecteur.dossier_application(nom)
        if not (MAC and dossier):
            return None
        from vigie import barre
        return barre.fiche_application(dossier)

    @staticmethod
    def dessin(dossier):
        """Icône d'une application installée, en adresse « data: »."""
        if not (MAC and dossier):
            return None
        from vigie import barre
        return barre.icone_application(dossier, 64)

    # --- Prévenir quand une application a fini ------------------------------

    def etat_suivi(self):
        return dict(self.suivi.etat(), eveil=self.prefs["eveil"], son=self.prefs["son"])

    def _veiller(self, m):
        """Retient la mise en veille du Mac tant qu'un travail suivi est en cours.

        L'écran peut s'éteindre, et fermer le capot endort toujours le Mac. Presque à plat,
        la batterie passe avant. Si Vigie s'arrête, macOS lève lui-même la consigne.
        """
        b = m["batterie"]
        a_plat = b and not b["secteur"] and b["pourcentage"] <= 10
        voulu = self.prefs["eveil"] and not a_plat and self.suivi.occupe()
        if not MAC or voulu == (self._eveil is not None):
            return
        from Foundation import NSActivityUserInitiated, NSProcessInfo
        if voulu:
            self._eveil = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
                NSActivityUserInitiated, "Vigie attend la fin d'un travail")
        else:
            NSProcessInfo.processInfo().endActivity_(self._eveil)
            self._eveil = None

    def quitter(self):
        self._quitte = True
        self.collecteur.journal.enregistrer()
        self.bilan.enregistrer()
        self.causes.enregistrer()
        self.energie.enregistrer()

    # --- Bilan de la semaine ----------------------------------------------

    @staticmethod
    def _empreinte():
        try:
            return int(os.stat(os.path.expanduser(
                "~/Applications/Vigie.app/Contents/MacOS/Vigie")).st_mtime)
        except OSError:
            return None

    def _analyse_finie(self, releve):
        """L'analyse demandée a réussi : macOS a déjà posé ses questions."""
        if releve:
            self.bilan.relever(releve)
            self.prefs["acces"] = self._empreinte()

    def _relever(self, m):
        """Une fois par jour, sur secteur, refait l'analyse pour pouvoir comparer.

        Seulement si une analyse a déjà été demandée : Vigie ne doit pas faire
        apparaître d'elle-même une demande d'accès aux dossiers.
        """
        maintenant, dernier = time.time(), self.bilan.dernier_releve()
        if (not MAC or maintenant < self._releve_apres or not dernier
                or maintenant - dernier["date"] < 86400
                or m["batterie"] and not m["batterie"]["secteur"]
                or self.prefs["acces"] is None or self.prefs["acces"] != self._empreinte()):
            return
        self._releve_apres = maintenant + 6 * 3600  # en cas d'échec, pas tout de suite

        def travail():
            try:
                self.bilan.relever(relever_en_arriere_plan(m["disque"]["utilise"]))
            except Exception as e:
                print("Relevé impossible :", repr(e), file=sys.stderr)
        threading.Thread(target=travail, daemon=True).start()

    def rendez_vous(self):
        """La bulle du début de semaine : (titre, détail), une seule fois, ou None."""
        semaine = self.bilan.semaine()
        if self.prefs["semaine"] is None:
            self.prefs["semaine"] = semaine  # la première attend lundi prochain
        if not self.prefs["lundi"] or self.prefs["semaine"] == semaine:
            return None
        annonce = self.bilan.annonce()
        if annonce:
            self.prefs["semaine"] = semaine
        return annonce

    # --- Nouvelles versions -----------------------------------------------

    def _guetter_version(self, m):
        """Demande à GitHub, à l'ouverture puis deux fois par jour, ce qui est publié."""
        maintenant = time.time()
        if not self.prefs["versions"] or maintenant < self._version_apres:
            return
        self._version_apres = maintenant + 12 * 3600

        def travail():
            if not self.maj.chercher():  # sans connexion, au réveil par exemple
                self._version_apres = time.time() + 1800
        threading.Thread(target=travail, daemon=True).start()

    def version_prete(self):
        """Le numéro de la version à installer, ou None."""
        publiees = self.maj.publiees
        return publiees[0]["version"] if self.prefs["versions"] and publiees else None

    def annonce_version(self):
        """La bulle d'une nouvelle version : (titre, détail), une fois par version, ou None."""
        version = self.version_prete()
        if version is None or version == self.prefs["annoncee"]:
            return None
        self.prefs["annoncee"] = version
        return "Vigie %s est prête" % version, "Cliquez pour voir ce qui change."

    # --- Ouverture à la connexion -----------------------------------------

    @staticmethod
    def au_demarrage():
        return os.path.exists(AGENT)

    @staticmethod
    def regler_demarrage(actif):
        if not actif:
            if os.path.exists(AGENT):
                os.unlink(AGENT)
            return
        import plistlib
        os.makedirs(os.path.dirname(AGENT), exist_ok=True)
        with open(AGENT, "wb") as f:
            plistlib.dump({
                "Label": "fr.vigie.demarrage", "RunAtLoad": True,
                "ProgramArguments": ["/usr/bin/open", "-a",
                                     os.path.expanduser("~/Applications/Vigie.app"),
                                     "--args", "--discret"]}, f)

    # --- Lancement --------------------------------------------------------

    def lancer(self):
        if MAC:
            from vigie import barre
            self._barre = barre.installer(self, self._discret)
        self.collecteur.demarrer()
        webview.start(icon=os.path.join(ICI, "ui", "icone.png"), localization=MENUS)


def deja_ouverte():
    """Verrou de fichier : une seule Vigie à la fois. Garde le fichier ouvert."""
    import fcntl
    os.makedirs(DONNEES, exist_ok=True)
    f = open(os.path.join(DONNEES, "verrou"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return f


def main():
    verrou = deja_ouverte()
    if verrou is None:
        print("Vigie est déjà ouverte : regardez dans la barre des menus.", file=sys.stderr)
        return
    Vigie(discret="--discret" in sys.argv).lancer()
    sys.stdout.flush()
    os._exit(0)  # les fils de mesure ne doivent pas retenir la fermeture
