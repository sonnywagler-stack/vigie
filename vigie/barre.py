"""Parties propres à macOS : barre des menus, délégué d'application, widget."""

import sys

import AppKit
import Foundation
import objc
from PyObjCTools import AppHelper
from webview.platforms import cocoa

from vigie import VERSION

_vigie = None  # l'application en cours, renseignée par installer()


def niveau_widget(fenetre, devant):
    """Devant toutes les fenêtres, ou posé sur le bureau derrière elles."""
    fenetre.setLevel_(AppKit.NSFloatingWindowLevel if devant else AppKit.NSNormalWindowLevel - 1)


class DelegueVigie(cocoa.BrowserView.AppDelegate):
    """Cmd+Q quitte vraiment ; un clic dans le Dock rouvre la fenêtre."""

    def applicationShouldTerminate_(self, app):
        _vigie.quitter()
        return AppKit.NSTerminateNow

    def applicationShouldHandleReopen_hasVisibleWindows_(self, app, visibles):
        _vigie.ouvrir()
        return False


class BarreMenus(AppKit.NSObject):
    def preparer(self):
        self.element = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(
            AppKit.NSVariableStatusItemLength)
        self.element.setAutosaveName_("Vigie")
        self.element.setVisible_(True)
        bouton = self.element.button()
        bouton.setFont_(AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(
            12, AppKit.NSFontWeightRegular))
        bouton.setTitle_("Vigie")
        menu = AppKit.NSMenu.alloc().init()
        self.resume = self._ajouter(menu, "Lecture en cours…", None)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._ajouter(menu, "Ouvrir Vigie", "ouvrir:")
        self.visible = self._ajouter(menu, "Afficher le widget", "basculerWidget:")
        self.devant = self._ajouter(menu, "Garder le widget au premier plan", "basculerDevant:")
        self.demarrage = self._ajouter(menu, "Ouvrir à la connexion", "basculerDemarrage:")
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._ajouter(menu, "Quitter Vigie", "quitter:")
        self.element.setMenu_(menu)
        self._cocher()

    @objc.python_method
    def _ajouter(self, menu, titre, action):
        e = menu.addItemWithTitle_action_keyEquivalent_(titre, action, "")
        if action:
            e.setTarget_(self)
        return e

    @objc.python_method
    def _cocher(self):
        self.visible.setState_(int(_vigie.prefs["widget"]))
        self.devant.setState_(int(_vigie.prefs["widget_devant"]))
        self.demarrage.setState_(int(_vigie.au_demarrage()))

    @objc.python_method
    def actualiser(self):
        AppHelper.callAfter(self._cocher)

    @objc.python_method
    def mesurer(self, m):
        """Appelée chaque seconde depuis le fil de mesure."""
        titre = "CPU %d %%  RAM %d %%" % (m["cpu"]["total"], m["ram"]["pourcentage"])
        libre = m["disque"]["disponible"] / 1e9
        resume = "%s, %d Go libres" % (m["verdict"]["titre"], libre)
        AppHelper.callAfter(self._ecrire, titre, resume)

    @objc.python_method
    def _ecrire(self, titre, resume):
        self.element.button().setTitle_(titre)
        self.resume.setTitle_(resume)

    def ouvrir_(self, _):
        _vigie.ouvrir()

    def basculerWidget_(self, _):
        _vigie.afficher_widget(not _vigie.prefs["widget"])

    def basculerDevant_(self, _):
        _vigie.placer_widget(not _vigie.prefs["widget_devant"])

    def basculerDemarrage_(self, _):
        _vigie.regler_demarrage(not _vigie.au_demarrage())
        self._cocher()

    def quitter_(self, _):
        AppKit.NSApp.terminate_(None)


def ramener(fenetre):
    """Replace à l'écran une fenêtre qui en dépasse, après un changement d'écran par exemple."""
    zone = (fenetre.screen() or AppKit.NSScreen.mainScreen()).visibleFrame()
    cadre = fenetre.frame()

    def borner(position, taille, debut, longueur):
        return max(debut, min(position, debut + longueur - taille))
    fenetre.setFrameOrigin_(Foundation.NSMakePoint(
        borner(cadre.origin.x, cadre.size.width, zone.origin.x, zone.size.width),
        borner(cadre.origin.y, cadre.size.height, zone.origin.y, zone.size.height)))


def _preparer_widget():
    n = _vigie.widget.native
    niveau_widget(n, _vigie.prefs["widget_devant"])
    n.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                             | AppKit.NSWindowCollectionBehaviorStationary
                             | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
    n.setHasShadow_(True)
    # Le widget n'est jamais la fenêtre active : sans cette zone, macOS ne lui
    # transmettrait pas les mouvements de la souris, et le liquide resterait inerte.
    vue = n.contentView()
    vue.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
        vue.bounds(), AppKit.NSTrackingMouseMoved | AppKit.NSTrackingMouseEnteredAndExited
        | AppKit.NSTrackingActiveAlways | AppKit.NSTrackingInVisibleRect, vue, None))
    n.setAnimationBehavior_(AppKit.NSWindowAnimationBehaviorNone)
    zone = AppKit.NSScreen.mainScreen().visibleFrame()
    p = _vigie.principale.native
    if not p.setFrameUsingName_("PrincipaleVigie1"):  # à gauche, pour dégager le widget
        cadre = p.frame()
        p.setFrameOrigin_(Foundation.NSMakePoint(
            zone.origin.x + max(0, min(20, zone.size.width - cadre.size.width)),
            zone.origin.y + (zone.size.height - cadre.size.height) / 2))
    p.setFrameAutosaveName_("PrincipaleVigie1")
    # La barre de titre se fond dans la page au lieu d'une bande grise.
    p.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
    p.setTitlebarAppearsTransparent_(True)
    p.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    p.contentView().superview().subviews().lastObject().setBackgroundColor_(
        AppKit.NSColor.clearColor())

    nom = "WidgetVigie1"
    if not n.setFrameUsingName_(nom):  # première ouverture : en haut à droite
        cadre = n.frame()
        n.setFrameOrigin_(Foundation.NSMakePoint(
            zone.origin.x + zone.size.width - cadre.size.width - 20,
            zone.origin.y + zone.size.height - cadre.size.height - 20))
    ramener(n)
    n.setFrameAutosaveName_(nom)  # macOS retient ensuite la position


def installer(vigie):
    """À appeler avant webview.start(), sur le fil principal."""
    global _vigie
    _vigie = vigie

    infos = AppKit.NSBundle.mainBundle().infoDictionary()
    infos["CFBundleName"] = "Vigie"
    infos["CFBundleShortVersionString"] = VERSION
    cocoa.BrowserView._shared_app_delegate = DelegueVigie.alloc().init()

    # Le premier clic sur le widget doit agir même si une autre app est active.
    def acceptsFirstMouse_(self, evenement):
        return True
    try:
        objc.classAddMethods(cocoa.BrowserView.WebKitHost, [objc.selector(
            acceptsFirstMouse_, selector=b"acceptsFirstMouse:", signature=b"Z@:@")])
    except Exception as e:
        print("Clic direct sur le widget indisponible :", repr(e), file=sys.stderr)

    # Sans cela, macOS ralentit les mesures dès que la fenêtre est cachée.
    vigie.activite = Foundation.NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
        Foundation.NSActivityUserInitiatedAllowingIdleSystemSleep, "Mesures en direct")

    barre = BarreMenus.alloc().init()

    def afficher_barre():
        # Créé avant le démarrage de l'app, l'élément existe mais reste invisible.
        barre.preparer()
        vigie.collecteur.abonner(barre.mesurer)
    vigie.widget.events.shown += lambda: AppHelper.callAfter(afficher_barre)
    vigie.widget.events.shown += lambda: AppHelper.callAfter(_preparer_widget)
    return barre
