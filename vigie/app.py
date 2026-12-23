"""Fenêtre principale, widget flottant et élément de la barre des menus."""

import base64
import json
import os
import re
import sys

import webview

from vigie import VERSION
from vigie.maj import MiseAJour
from vigie.mesures import Collecteur
from vigie.nettoyage import Entretien

MAC = sys.platform == "darwin"
ICI = os.path.dirname(os.path.abspath(__file__))
DONNEES = os.path.expanduser(
    "~/Library/Application Support/Vigie" if MAC else "~/.local/share/vigie")
AGENT = os.path.expanduser("~/Library/LaunchAgents/fr.vigie.demarrage.plist")
WIDGET = (300, 306)
RESERVOIRS = ("cpu", "ram", "disque", "batterie")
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
    """Petit fichier JSON : widget affiché ou non, et sa position dans les plans."""

    def __init__(self):
        self._fichier = os.path.join(DONNEES, "preferences.json")
        self._valeurs = {"widget": True, "widget_devant": True, "version": None}
        try:
            with open(self._fichier, encoding="utf-8") as f:
                self._valeurs.update(json.load(f))
        except (OSError, ValueError):
            pass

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
        return self._v.collecteur.instantane()

    def machine(self):
        return self._v.collecteur.machine()

    def scanner(self):
        return self._v.entretien.scanner()

    def nettoyer(self, identifiants):
        return self._v.entretien.nettoyer([str(i) for i in identifiants])

    def vider_corbeille(self):
        return self._v.entretien.vider_corbeille()

    def analyser(self):
        m = self._v.collecteur.instantane()
        self._v.entretien.analyser(m["disque"]["utilise"] if m else 0)

    def etat_analyse(self):
        return self._v.entretien.etat_analyse()

    def montrer(self, ident):
        return self._v.entretien.montrer(str(ident))

    def mettre_corbeille(self, ident):
        return self._v.entretien.mettre_corbeille(str(ident))

    def preferences(self):
        return {"widget": self._v.prefs["widget"], "widget_devant": self._v.prefs["widget_devant"]}

    def afficher_widget(self, visible):
        self._v.afficher_widget(bool(visible))
        return self.preferences()

    def widget_devant(self, devant):
        self._v.placer_widget(bool(devant))
        return self.preferences()

    def ouvrir(self, reservoir=None):
        self._v.ouvrir(reservoir if reservoir in RESERVOIRS else None)

    def version(self):
        return {"version": VERSION, "vient_de_changer": self._v.vient_de_changer()}

    def mettre_a_jour(self):
        return self._v.maj.lancer()


class Vigie:
    def __init__(self, discret=False):
        self.prefs = Preferences()
        self.collecteur = Collecteur()
        self.entretien = Entretien()
        self.maj = MiseAJour(DONNEES)
        self._version_precedente = self.prefs["version"]
        if self._version_precedente != VERSION:
            self.prefs["version"] = VERSION
        self._quitte = False
        self._barre = None
        pont = Pont(self)

        self.principale = webview.create_window(
            "Vigie", html=page("index.html"), js_api=pont,
            width=1120, height=780, min_size=(860, 620), hidden=discret,
            background_color="#221C58")
        self.widget = webview.create_window(
            "Widget Vigie", html=page("widget.html"), js_api=pont,
            width=WIDGET[0], height=WIDGET[1], min_size=WIDGET, resizable=False,
            frameless=True, easy_drag=True, transparent=True, focus=False,
            on_top=self.prefs["widget_devant"], hidden=not self.prefs["widget"])

        self.principale.events.closing += self._fermer_principale
        self.widget.events.closing += self._fermer_widget

    def vient_de_changer(self):
        """Vrai une seule fois, à la première ouverture après une mise à jour."""
        precedente, self._version_precedente = self._version_precedente, VERSION
        return precedente not in (None, VERSION)

    # --- Fenêtres ---------------------------------------------------------

    def _fermer_principale(self):
        """Fermer la fenêtre laisse la barre des menus et le widget actifs."""
        if self._quitte or not MAC:
            return True
        self.principale.hide()
        return False

    def _fermer_widget(self):
        if self._quitte or not MAC:
            return True
        self.afficher_widget(False)
        return False

    def ouvrir(self, reservoir=None):
        self.principale.show()
        if reservoir:
            self.principale.evaluate_js("montrerBac(%s)" % json.dumps(reservoir))
        if MAC:
            from PyObjCTools import AppHelper
            # Une fenêtre réduite dans le Dock ne revient pas d'elle-même.
            AppHelper.callAfter(self.principale.native.deminiaturize_, None)

    def afficher_widget(self, visible):
        self.prefs["widget"] = visible
        if MAC:
            # orderFrontRegardless n'active pas l'app : le widget ne vole pas le focus.
            from PyObjCTools import AppHelper
            n = self.widget.native
            AppHelper.callAfter(n.orderFrontRegardless if visible else lambda: n.orderOut_(None))
        elif visible:
            self.widget.show()
        else:
            self.widget.hide()
        if self._barre:
            self._barre.actualiser()

    def placer_widget(self, devant):
        self.prefs["widget_devant"] = devant
        if MAC:
            from vigie import barre
            from PyObjCTools import AppHelper
            AppHelper.callAfter(barre.niveau_widget, self.widget.native, devant)
        else:
            self.widget.on_top = devant
        if self._barre:
            self._barre.actualiser()

    def quitter(self):
        self._quitte = True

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
            self._barre = barre.installer(self)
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
