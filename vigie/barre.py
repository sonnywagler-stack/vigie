"""Parties propres à macOS : icône vivante et panneau de la barre des menus, Dock."""

import base64
import math
import os
import sys
import threading
import time

import AppKit
import Foundation
import objc
import Quartz
from PyObjCTools import AppHelper
from webview.platforms import cocoa

from vigie import VERSION, mesures, raccourci, suivi

RAYON = 26          # arrondi du panneau
ECART = 7           # entre la barre des menus et le panneau

_vigie = None  # l'application en cours, renseignée par installer()


def vue_web(fenetre):
    return cocoa.BrowserView.instances[fenetre.uid].webview


def present():
    """Quelqu'un vient-il de toucher le clavier ou la souris ?"""
    return Quartz.CGEventSourceSecondsSinceLastEventType(
        Quartz.kCGEventSourceStateCombinedSessionState, 0xFFFFFFFF) < 5


def sans_mouvement():
    return AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()


# --- L'icône vivante ------------------------------------------------------


class VueIcone(AppKit.NSView):
    """Deux colonnes de points par repère choisi dans les réglages : le relief, en miniature.

    Vigie donne seulement les niveaux. Le mouvement est confié à Core Animation,
    donc à la carte graphique : il ne coûte presque rien.
    """

    TUBE, PAS, HAUT = 5.5, 9.0, 15.0
    ALERTES = {"attention": "systemOrangeColor", "critique": "systemRedColor"}
    TEINTES = {"cpu": 0x1F7DFF, "ram": 0x27B6FF, "disque": 0xFF9A3C, "batterie": 0x35CFE6,
               "net": 0x8FA0BC}
    MODELES = {"disque": "888 Go", "net": "↓ 88,8 Mo/s"}
    texte = None

    def hitTest_(self, point):
        return None  # les clics vont au bouton de la barre des menus

    def viewDidChangeEffectiveAppearance(self):
        objc.super(VueIcone, self).viewDidChangeEffectiveAppearance()
        self.colorer()  # la barre passe du clair au sombre selon le fond d'écran

    @objc.python_method
    def construire(self, cles, couleur):
        """Peut être rappelée quand les réglages changent."""
        self.setWantsLayer_(True)
        for ancien in getattr(self, "tubes", []):
            ancien.removeFromSuperlayer()
        self.cles, self.couleur, self.tubes, self.eaux = cles, couleur, [], []
        self.niveaux, self.alertes = [0.0] * len(cles), [None] * len(cles)
        for i in range(len(cles)):
            tube = Quartz.CALayer.layer()
            tube.setFrame_(((i * self.PAS, 0), (self.TUBE, self.HAUT)))
            pions = Quartz.CAShapeLayer.layer()
            pions.setPath_(self._pions())
            pions.setContentsScale_(2)
            tube.setMask_(pions)
            eau = Quartz.CAShapeLayer.layer()
            eau.setPath_(Quartz.CGPathCreateWithRect(((0, -self.HAUT), (self.TUBE, self.HAUT)), None))
            eau.setPosition_((0, 0))
            tube.addSublayer_(eau)
            self.layer().addSublayer_(tube)
            self.tubes.append(tube)
            self.eaux.append(eau)
        self.colorer()

    @objc.python_method
    def ecrire(self, texte, cle):
        """Écrit un chiffre à droite des repères, ou rien. Renvoie la largeur totale.

        Sa place est fixe : un chiffre qui change ne doit pas déplacer les icônes voisines.
        """
        large = (len(self.cles) - 1) * self.PAS + self.TUBE
        if texte:
            if not self.texte:
                self.texte = AppKit.NSTextField.labelWithString_("")
                self.texte.setFont_(AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(
                    12, AppKit.NSFontWeightMedium))
                self.addSubview_(self.texte)
            tailles = []
            for t in (self.MODELES.get(cle, "88\u202f%"), texte):
                self.texte.setStringValue_(t)
                self.texte.sizeToFit()
                tailles.append(self.texte.frame().size)
            haut = tailles[1].height
            self.texte.setFrameOrigin_((large + 4, round(self.HAUT - haut) / 2))
            large += 4 + math.ceil(max(t.width for t in tailles))
        if self.texte:
            self.texte.setHidden_(not texte)
        self.setFrameSize_((large, self.HAUT))
        return large

    @objc.python_method
    def _teinte(self, cle, alerte):
        if alerte:
            return getattr(AppKit.NSColor, self.ALERTES[alerte])()
        if not self.couleur:
            return AppKit.NSColor.labelColor().colorWithAlphaComponent_(1)
        t = self.TEINTES[cle]
        return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(
            (t >> 16) / 255, (t >> 8 & 255) / 255, (t & 255) / 255, 1)

    @objc.python_method
    def _pions(self):
        """Deux colonnes de cinq points, larges de cinq pixels Retina et séparés d'un seul."""
        chemin = Quartz.CGPathCreateMutable()
        for x in (0, 3):
            for rang in range(5):
                Quartz.CGPathAddRoundedRect(chemin, None, ((x, 3 * rang), (2.5, 2.5)), 1, 1)
        return chemin

    @objc.python_method
    def colorer(self):
        if not hasattr(self, "tubes"):
            return

        def peindre():
            for cle, tube, eau, alerte in zip(self.cles, self.tubes, self.eaux, self.alertes):
                couleur = self._teinte(cle, alerte)
                tube.setBackgroundColor_(couleur.colorWithAlphaComponent_(0.3).CGColor())
                eau.setFillColor_(couleur.CGColor())
        self.effectiveAppearance().performAsCurrentDrawingAppearance_(peindre)

    @objc.python_method
    def remplir(self, valeurs, alertes):
        """`valeurs` de 0 à 1. Un changement invisible à cette taille est ignoré."""
        if alertes != self.alertes:
            self.alertes = alertes
            self.colorer()
        calme = sans_mouvement()
        for i, v in enumerate(valeurs):
            y = max(2.5, min(1, v) * self.HAUT)  # le premier point reste allumé
            if abs(y - self.niveaux[i]) < 0.45:
                continue
            self.niveaux[i] = y
            eau = self.eaux[i]
            depart = (eau.presentationLayer() or eau).position().y
            Quartz.CATransaction.begin()
            Quartz.CATransaction.setDisableActions_(True)
            eau.setPosition_((0, y))
            if not calme:
                montee = Quartz.CASpringAnimation.animationWithKeyPath_("position.y")
                montee.setFromValue_(depart)
                montee.setToValue_(y)
                montee.setStiffness_(90)
                montee.setDamping_(9)
                montee.setDuration_(montee.settlingDuration())
                eau.addAnimation_forKey_(montee, "niveau")
            Quartz.CATransaction.commit()


# --- Le panneau -----------------------------------------------------------


def _coins(rayon):
    """Rectangle arrondi étirable."""
    def dessiner(cadre):
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(cadre, rayon, rayon).fill()
        return True
    cote = 2 * rayon + 1
    image = AppKit.NSImage.imageWithSize_flipped_drawingHandler_((cote, cote), False, dessiner)
    image.setCapInsets_((rayon, rayon, rayon, rayon))
    image.setResizingMode_(AppKit.NSImageResizingModeStretch)
    return image


def poser_verre(fenetre, contenu, rayon):
    """Le verre de macOS 26 si possible, sinon le flou des menus."""
    cadre = fenetre.contentView().bounds()
    contenu.setFrame_(cadre)
    contenu.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
    try:
        verre = objc.lookUpClass("NSGlassEffectView").alloc().initWithFrame_(cadre)
        verre.setCornerRadius_(rayon)
        verre.setContentView_(contenu)
    except objc.nosuchclass_error:
        verre = AppKit.NSVisualEffectView.alloc().initWithFrame_(cadre)
        verre.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
        verre.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        verre.setState_(AppKit.NSVisualEffectStateActive)
        # Le masque arrondit aussi l'ombre de la fenêtre, et le calque son contenu.
        verre.setMaskImage_(_coins(rayon))
        verre.setWantsLayer_(True)
        verre.layer().setCornerRadius_(rayon)
        verre.layer().setMasksToBounds_(True)
        verre.addSubview_(contenu)
    fenetre.setContentView_(verre)


def sous_icone(bouton, taille):
    """Rectangle centré sous l'icône, ou en haut à droite si macOS la cache."""
    icone = bouton.window().frame()
    ecran = bouton.window().screen() or AppKit.NSScreen.mainScreen()
    zone = ecran.visibleFrame()
    droite = zone.origin.x + zone.size.width - taille.width - 8
    x = icone.origin.x + (icone.size.width - taille.width) / 2
    x = droite if _vigie.icone_visible() is False else max(zone.origin.x + 8, min(x, droite))
    haut = min(icone.origin.y, zone.origin.y + zone.size.height) - ECART
    return Foundation.NSMakeRect(x, haut - taille.height, taille.width, taille.height)


def animer(duree, changements, fin=None):
    def groupe(contexte):
        contexte.setDuration_(duree)
        contexte.setTimingFunction_(
            Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.2, 0.9, 0.3, 1))
        changements()
    AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(groupe, fin or (lambda: None))


def descendre(fenetre, arrivee):
    """Fait apparaître une fenêtre en la faisant descendre de la barre des menus."""
    AppHelper.callLater(0.05, fenetre.invalidateShadow)
    if sans_mouvement():
        fenetre.setFrame_display_(arrivee, False)
        fenetre.setAlphaValue_(1)
        fenetre.orderFrontRegardless()
        return
    fenetre.setFrame_display_(Foundation.NSOffsetRect(arrivee, 0, 10), False)
    fenetre.setAlphaValue_(0)
    fenetre.orderFrontRegardless()
    animer(0.22, lambda: (fenetre.animator().setAlphaValue_(1),
                          fenetre.animator().setFrame_display_(arrivee, True)))


def disparaitre(fenetre):
    if sans_mouvement():
        fenetre.orderOut_(None)
        return

    def fini():
        # La fenêtre a pu être rouverte pendant la disparition.
        if fenetre.alphaValue() < 0.05:
            fenetre.orderOut_(None)
    animer(0.14, lambda: fenetre.animator().setAlphaValue_(0), fini)


class Panneau:
    """Le widget : il descend de la barre des menus, ou reste épinglé à l'écran.

    Toutes les méthodes s'appellent sur le fil principal.
    """

    def __init__(self, fenetre):
        self.n = n = fenetre.native
        self.epingle = False
        self.ferme_a = 0
        self._ecoutes = []
        self.sortie = lambda: None  # prévient l'icône quand le panneau se ferme

        n.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                 | AppKit.NSWindowCollectionBehaviorStationary
                                 | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
        n.setAnimationBehavior_(AppKit.NSWindowAnimationBehaviorNone)
        n.setHasShadow_(True)
        self._poser_verre(vue_web(fenetre))

    def _poser_verre(self, web):
        poser_verre(self.n, web, RAYON)
        # Ce panneau n'est jamais la fenêtre active : sans cette zone, macOS ne lui
        # transmettrait pas les mouvements de la souris, et le relief resterait inerte.
        web.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            web.bounds(), AppKit.NSTrackingMouseMoved | AppKit.NSTrackingMouseEnteredAndExited
            | AppKit.NSTrackingActiveAlways | AppKit.NSTrackingInVisibleRect, web, None))

    def ouvert(self):
        return bool(self.n.isVisible())

    def ouvrir(self, bouton):
        """Déplie le panneau sous l'icône."""
        self.n.setLevel_(AppKit.NSPopUpMenuWindowLevel)
        descendre(self.n, sous_icone(bouton, self.n.frame().size))
        self._ecouter()

    def fermer(self):
        if self.epingle or not self.ouvert():
            return
        self._taire()
        self.ferme_a = time.monotonic()
        self.sortie()
        disparaitre(self.n)

    def _ecouter(self):
        """Un clic ailleurs referme le panneau, comme un menu."""
        self._taire()
        clics = AppKit.NSEventMaskLeftMouseDown | AppKit.NSEventMaskRightMouseDown

        def dehors(_):
            self.fermer()

        def dedans(evenement):
            fenetre = evenement.window()
            if fenetre is not None and fenetre == _vigie.principale.native:
                self.fermer()
            return evenement
        self._ecoutes = [
            AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(clics, dehors),
            AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(clics, dedans)]

    def _taire(self):
        for e in self._ecoutes:
            if e is not None:
                AppKit.NSEvent.removeMonitor_(e)
        self._ecoutes = []

    def epingler(self, actif, ou=None):
        """Garde le panneau à l'écran, là où il se trouve ou à sa dernière place."""
        if not actif:
            self.epingle = False
            self.fermer()
            return
        self.epingle = True
        self._taire()
        self.sortie()
        n = self.n
        if not self.ouvert():
            zone = AppKit.NSScreen.mainScreen().visibleFrame()
            taille = n.frame().size
            n.setFrameOrigin_(_vigie.prefs["position"] or (  # jamais épinglé : en haut à droite
                zone.origin.x + zone.size.width - taille.width - 20,
                zone.origin.y + zone.size.height - taille.height - 20))
            ramener(n)
        n.setLevel_(AppKit.NSFloatingWindowLevel)
        n.setAlphaValue_(1)
        n.orderFrontRegardless()
        _vigie.prefs["position"] = [n.frame().origin.x, n.frame().origin.y]


def ramener(fenetre):
    """Replace à l'écran une fenêtre qui en dépasse, après un changement d'écran par exemple."""
    zone = (fenetre.screen() or AppKit.NSScreen.mainScreen()).visibleFrame()
    cadre = fenetre.frame()

    def borner(position, taille, debut, longueur):
        return max(debut, min(position, debut + longueur - taille))
    fenetre.setFrameOrigin_(Foundation.NSMakePoint(
        borner(cadre.origin.x, cadre.size.width, zone.origin.x, zone.size.width),
        borner(cadre.origin.y, cadre.size.height, zone.origin.y, zone.size.height)))


# --- La bulle d'alerte ------------------------------------------------------


class VueBulle(AppKit.NSView):
    def acceptsFirstMouse_(self, evenement):
        return True

    def hitTest_(self, point):
        return self if objc.super(VueBulle, self).hitTest_(point) else None

    def mouseUp_(self, evenement):
        self.cliquee()


class Bulle:
    """Un court message sous l'icône, qui s'efface seul. Un clic ouvre le panneau."""

    DUREE = 9

    def __init__(self, cliquee):
        self._cliquee = cliquee
        self._numero = 0
        self.n = self.cle = self._attendre = None

    # niveau: (symbole, couleur)
    SIGNES = dict({n: ("exclamationmark.triangle.fill", c) for n, c in VueIcone.ALERTES.items()},
                  bilan=("chart.bar.fill", "controlAccentColor"),
                  version=("arrow.down.circle.fill", "controlAccentColor"),
                  fin=("checkmark.circle.fill", "systemGreenColor"))

    def montrer(self, bouton, niveau, titre, detail, cle, attendre=None):
        """`attendre` : la bulle reste jusqu'à ce que quelqu'un soit là, puis l'appelle."""
        self.fermer()
        self._numero += 1
        self.cle, self._attendre = cle, attendre
        textes = []
        for texte, taille, gras, couleur in (
                (titre, 13, AppKit.NSFontWeightSemibold, AppKit.NSColor.labelColor()),
                (detail, 11, AppKit.NSFontWeightRegular, AppKit.NSColor.secondaryLabelColor())):
            if texte:
                t = AppKit.NSTextField.labelWithString_(texte)
                t.setFont_(AppKit.NSFont.systemFontOfSize_weight_(taille, gras))
                t.setTextColor_(couleur)
                t.sizeToFit()
                textes.append(t)
        large = min(340, max(t.frame().size.width for t in textes)) + 58
        haut = sum(t.frame().size.height for t in textes) + 20

        n = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (large, haut)),
            AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered, False)
        n.setReleasedWhenClosed_(False)
        n.setOpaque_(False)
        n.setBackgroundColor_(AppKit.NSColor.clearColor())
        n.setHasShadow_(True)
        n.setHidesOnDeactivate_(False)
        n.setLevel_(AppKit.NSPopUpMenuWindowLevel)
        n.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                 | AppKit.NSWindowCollectionBehaviorStationary)
        vue = VueBulle.alloc().initWithFrame_(((0, 0), (large, haut)))
        vue.cliquee = lambda: (self.fermer(), self._cliquee(cle))
        symbole, couleur = self.SIGNES[niveau]
        signe = AppKit.NSImageView.imageViewWithImage_(
            AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbole, None))
        signe.setContentTintColor_(getattr(AppKit.NSColor, couleur)())
        signe.setSymbolConfiguration_(
            AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(
                17, AppKit.NSFontWeightMedium))
        signe.setFrame_(((14, (haut - 24) / 2), (24, 24)))
        vue.addSubview_(signe)
        y = haut - 10
        for t in textes:
            y -= t.frame().size.height
            t.setFrame_(((46, y), (large - 58, t.frame().size.height)))
            t.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
            vue.addSubview_(t)
        poser_verre(n, vue, min(22, haut / 2))
        self.n = n
        descendre(n, sous_icone(bouton, n.frame().size))
        AppKit.NSAccessibilityPostNotificationWithUserInfo(
            n, AppKit.NSAccessibilityAnnouncementRequestedNotification,
            {AppKit.NSAccessibilityAnnouncementKey: "%s. %s" % (titre, detail),
             AppKit.NSAccessibilityPriorityKey: AppKit.NSAccessibilityPriorityHigh})
        AppHelper.callLater(self.DUREE, self._expirer, self._numero)

    def _expirer(self, numero):
        if numero != self._numero or not self.ouverte():
            return  # une bulle plus récente garde son propre délai
        if self._attendre:
            ici = present()
            if ici:
                self._attendre()
                self._attendre = None
            AppHelper.callLater(self.DUREE if ici else 2, self._expirer, numero)
            return
        self.fermer()

    def ouverte(self):
        return bool(self.n and self.n.isVisible())

    def fermer(self):
        if self.ouverte():
            disparaitre(self.n)


# --- L'élément de la barre des menus --------------------------------------


class BarreMenus(AppKit.NSObject):
    vue = None  # l'icône est-elle réellement affichée ? None tant qu'on l'ignore

    def preparer(self):
        # À la première ouverture, l'icône se place du côté de l'horloge : à gauche,
        # l'encoche des MacBook pourrait la cacher. macOS retient ensuite sa place.
        reglages = Foundation.NSUserDefaults.standardUserDefaults()
        cle = "NSStatusItem Preferred Position VigieIcone"
        if reglages.objectForKey_(cle) is None:
            reglages.setFloat_forKey_(320, cle)

        self.element = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(
            AppKit.NSVariableStatusItemLength)
        self.element.setAutosaveName_("VigieIcone")
        self.element.setVisible_(True)
        bouton = self.element.button()
        bouton.setImagePosition_(AppKit.NSImageOnly)
        self.icone = VueIcone.alloc().initWithFrame_(((0, 0), (20, VueIcone.HAUT)))
        bouton.addSubview_(self.icone)
        self.dessiner()
        bouton.setTarget_(self)
        bouton.setAction_("cliquer:")
        bouton.sendActionOn_(AppKit.NSEventMaskLeftMouseDown | AppKit.NSEventMaskRightMouseDown)

        self.menu = menu = AppKit.NSMenu.alloc().init()
        self.resume = self._ajouter(menu, "Lecture en cours…", None)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self.nouvelle = self._ajouter(menu, "", "montrerVersion:")
        self._ajouter(menu, "Ouvrir Vigie", "ouvrir:")
        self.epingle = self._ajouter(menu, "Épingler le widget à l'écran", "basculerEpingle:")
        self._ajouter(menu, "Réglages…", "reglages:")
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._ajouter(menu, "Quitter Vigie", "quitter:")

        self.panneau = Panneau(_vigie.widget)
        self.panneau.sortie = lambda: bouton.highlight_(False)
        self.veilleur = mesures.Veilleur(_vigie.prefs["signalees"])
        self.bulle = Bulle(self._suite)
        self._fins, self._annoncees = [], []  # applications suivies qui ont fini
        self._annonce_apres = 0
        self._cachee, self.vue = 0, None
        self.appliquer("raccourci")
        if _vigie.prefs["epingle"]:
            self.panneau.epingler(True)
        self.cocher()

    @objc.python_method
    def _ajouter(self, menu, titre, action):
        e = menu.addItemWithTitle_action_keyEquivalent_(titre, action, "")
        if action:
            e.setTarget_(self)
        return e

    @objc.python_method
    def cocher(self):
        self.epingle.setState_(int(_vigie.prefs["epingle"]))
        version = _vigie.version_prete()
        self.nouvelle.setHidden_(version is None)
        self.nouvelle.setTitle_("Installer Vigie %s…" % version if version else "")

    @objc.python_method
    def dessiner(self):
        """Refait l'icône selon les réglages. Un Mac sans batterie n'a pas son repère."""
        m = _vigie.collecteur.instantane()
        cles = [c for c in _vigie.prefs["barre"] if not m or m["niveaux"][c] is not None]
        self.icone.construire(cles or ["cpu"], _vigie.prefs["couleur"])
        self.placer(m and mesures.chiffre(m, _vigie.prefs["chiffre"]))

    @objc.python_method
    def appliquer(self, reglage):
        """Un réglage vient de changer."""
        if reglage == "raccourci":
            if not _vigie.prefs["raccourci"]:
                raccourci.desactiver()
            elif not raccourci.activer(lambda: AppHelper.callAfter(self.basculer)):
                _vigie.prefs["raccourci"] = False
            return
        if reglage in ("barre", "couleur"):
            self.dessiner()
        m = _vigie.collecteur.instantane()
        if m:
            self._ecrire(m)

    @objc.python_method
    def placer(self, titre):
        """Réserve la place de l'icône et de son chiffre, puis la pose dessus."""
        self.titre, bouton = titre, self.element.button()
        large = self.icone.ecrire(titre, _vigie.prefs["chiffre"])
        vide = AppKit.NSImage.alloc().initWithSize_((large, VueIcone.HAUT))
        vide.setTemplate_(True)
        bouton.setImage_(vide)
        self.element.setLength_(large + 2)  # macOS ajoute lui-même 16 points de marge
        bouton.layoutSubtreeIfNeeded()
        place = bouton.cell().imageRectForBounds_(bouton.bounds())
        self.icone.setFrameOrigin_((
            round(place.origin.x * 2) / 2,
            round((bouton.bounds().size.height - VueIcone.HAUT)) / 2))

    @objc.python_method
    def mesurer(self, m):
        """Appelée chaque seconde depuis le fil de mesure."""
        AppHelper.callAfter(self._ecrire, m)

    @objc.python_method
    def _ecrire(self, m):
        cpu, ram, disque = m["cpu"]["total"], m["ram"]["pourcentage"], m["disque"]["pourcentage"]
        if "batterie" in self.icone.cles and m["niveaux"]["batterie"] is None:
            self.dessiner()
        self.icone.remplir([(m["niveaux"][c] or 0) / 100 for c in self.icone.cles],
                           [m["alertes"][c] for c in self.icone.cles])
        # Sur un Mac chargé, macOS met parfois quelques secondes à poser l'icône :
        # elle ne compte comme cachée qu'après dix mesures de suite.
        vue = self.visible()
        self._cachee = self._cachee + 1 if vue is False else 0
        self.vue = None if 0 < self._cachee < 10 else vue
        bouton = self.element.button()
        lu = "Processeur %d %%, mémoire %d %%, stockage %d %%" % (cpu, ram, disque)
        bouton.setToolTip_(lu)
        bouton.setAccessibilityLabel_("Vigie. " + lu)
        self.resume.setTitle_("%s, %d Go libres" % (
            m["verdict"]["titre"], m["disque"]["disponible"] / 1e9))
        titre = mesures.chiffre(m, _vigie.prefs["chiffre"])
        if titre != self.titre:
            self.placer(titre)

        urgentes = {c: u for c, u in mesures.urgences(m).items() if c in _vigie.prefs["alertes"]}
        cle = self.veilleur.examiner(urgentes, time.time())
        self._fins += _vigie.suivi.nouvelles()
        if cle:
            _vigie.prefs["signalees"] = self.veilleur.signalees
            if not self.panneau.ouvert():
                if self.bulle.ouverte() and self.bulle.cle == "fin":
                    self._fins = self._annoncees + self._fins  # à redire après celle-ci
                self.bulle.montrer(bouton, *urgentes[cle], cle=cle)
        elif self._fins and (not self.bulle.ouverte() or self.bulle.cle == "fin"):
            self._annoncer_fins(bouton)
        elif time.monotonic() > self._annonce_apres and not (
                self.panneau.ouvert() or self.bulle.ouverte()) and present():
            self._annonce_apres = time.monotonic() + 60
            for cle, annonce in (("bilan", _vigie.rendez_vous),
                                 ("version", _vigie.annonce_version)):
                textes = annonce()
                if textes:  # une seule bulle à la fois : l'autre attend une minute
                    self.bulle.montrer(bouton, cle, *textes, cle=cle)
                    break

    @objc.python_method
    def _annoncer_fins(self, bouton):
        """Une seule bulle, même si une deuxième application finit pendant qu'elle attend."""
        ouverte = self.bulle.ouverte()
        self._annoncees, self._fins = (self._annoncees if ouverte else []) + self._fins, []
        if _vigie.prefs["son"]:
            son = AppKit.NSSound.soundNamed_("Glass")
            if son:
                son.play()
        if self.panneau.ouvert() and not self.panneau.epingle:
            self.deplier("cpu")  # la bulle se poserait dessus : le panneau le montre
            if present():
                _vigie.suivi.vues()
            return
        self.bulle.montrer(bouton, "fin", *suivi.annoncer(self._annoncees, nom_affiche),
                           cle="fin", attendre=_vigie.suivi.vues)

    @objc.python_method
    def _suite(self, cle):
        """Un clic sur la bulle mène à ce qu'elle annonce."""
        if cle in ("bilan", "version"):
            _vigie.ouvrir_ailleurs(cle)
            return
        if cle == "fin":
            _vigie.suivi.vues()
            seule = self._annoncees[0]["nom"] if len(self._annoncees) == 1 else ""
            dossier = _vigie.collecteur.dossier_application(seule)
            if dossier and _application_ouverte(dossier):
                AppKit.NSWorkspace.sharedWorkspace().openURL_(
                    Foundation.NSURL.fileURLWithPath_(dossier))
                return
            cle = "cpu"  # le panneau y montre les applications qui ont fini
        self.deplier(cle)

    # Actions

    def cliquer_(self, bouton):
        evenement = AppKit.NSApp.currentEvent()
        if evenement is not None and (
                evenement.type() == AppKit.NSEventTypeRightMouseDown
                or evenement.modifierFlags() & AppKit.NSEventModifierFlagControl):
            self.panneau.fermer()
            self.cocher()
            # Le menu n'est attaché que le temps du clic droit : le clic gauche ouvre le panneau.
            self.element.setMenu_(self.menu)
            bouton.performClick_(None)
            self.element.setMenu_(None)
            return
        self.basculer()

    @objc.python_method
    def basculer(self):
        # Le clic qui vient de refermer le panneau ne doit pas le rouvrir.
        if self.panneau.ouvert() and self.panneau.n.alphaValue() > 0.9:
            if self.panneau.epingle:
                _vigie.epingler(False)
            else:
                self.panneau.fermer()
        elif time.monotonic() - self.panneau.ferme_a > 0.3:
            self.deplier()

    @objc.python_method
    def deplier(self, vue=None):
        """Ouvre le panneau, sur un composant ou sur les réglages."""
        self.bulle.fermer()
        if not self.panneau.ouvert():
            self.panneau.ouvrir(self.element.button())
            AppHelper.callLater(0.05, self._allumer)
        if vue:
            self._dire_au_panneau("montrerVue('%s')" % vue)

    @objc.python_method
    def _dire_au_panneau(self, script):
        # evaluate_js attend le fil principal : il faut l'appeler d'ailleurs.
        threading.Thread(target=_vigie.widget.evaluate_js, args=(script,), daemon=True).start()

    @objc.python_method
    def _allumer(self):
        if self.panneau.ouvert() and not self.panneau.epingle:
            self.element.button().highlight_(True)

    def ouvrir_(self, _):
        _vigie.ouvrir()

    def montrerVersion_(self, _):
        _vigie.ouvrir_ailleurs("version")

    def basculerEpingle_(self, _):
        _vigie.epingler(not _vigie.prefs["epingle"])

    def reglages_(self, _):
        self.deplier("reglages")

    def quitter_(self, _):
        AppKit.NSApp.terminate_(None)

    # Pour l'application

    @objc.python_method
    def epingler(self, actif):
        self.panneau.epingler(actif)
        self._dire_au_panneau("etatEpingle(%s)" % ("true" if actif else "false"))

    @objc.python_method
    def visible(self):
        """Faux si macOS a caché l'icône, par manque de place à côté de l'encoche.

        None quand la barre entière est masquée, en plein écran par exemple.
        """
        ecran = AppKit.NSScreen.screens()[0]
        plein, utile = ecran.frame(), ecran.visibleFrame()
        if (utile.origin.y + utile.size.height > plein.origin.y + plein.size.height - 2
                or _vigie.principale.native.styleMask() & AppKit.NSWindowStyleMaskFullScreen):
            return None
        f = self.element.button().window()
        return bool(f and f.screen() and f.occlusionState() & AppKit.NSWindowOcclusionStateVisible)

    @objc.python_method
    def dock(self, present):
        """Sans fenêtre ouverte, Vigie quitte le Dock et ne vit plus que dans la barre."""
        if present or self.visible() is not False:  # sinon elle deviendrait introuvable
            AppKit.NSApp.setActivationPolicy_(
                AppKit.NSApplicationActivationPolicyRegular if present
                else AppKit.NSApplicationActivationPolicyAccessory)


# --- Icônes des applications ----------------------------------------------


def icone_application(dossier, cote=40):
    """Icône d'une application, en adresse « data: » pour l'interface."""
    image = AppKit.NSWorkspace.sharedWorkspace().iconForFile_(dossier)
    trame = AppKit.NSBitmapImageRep.alloc().\
        initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, cote, cote, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(
        AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(trame))
    image.drawInRect_fromRect_operation_fraction_(
        ((0, 0), (cote, cote)), Foundation.NSZeroRect, AppKit.NSCompositingOperationSourceOver, 1)
    AppKit.NSGraphicsContext.restoreGraphicsState()
    png = trame.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
    return "data:image/png;base64," + base64.b64encode(bytes(png)).decode("ascii")


def nom_du_finder(dossier):
    """« Calendar.app » s'appelle Calendrier sur un Mac en français."""
    nom = Foundation.NSFileManager.defaultManager().displayNameAtPath_(dossier)
    return nom[:-4] if nom.endswith(".app") else nom


def nom_affiche(nom):
    dossier = _vigie.collecteur.dossier_application(nom)
    return nom_du_finder(dossier) if dossier else nom


def fiche_application(dossier):
    with objc.autorelease_pool():
        return {"nom": nom_du_finder(dossier),
                "image": icone_application(dossier),
                "quittable": _application_ouverte(dossier) is not None}


def _application_ouverte(dossier):
    """L'application en cours, sauf Vigie, le Finder et les services sans fenêtre."""
    for a in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
        adresse = a.bundleURL()
        # Safari vit à deux adresses à la fois : seul le nom du dossier est sûr.
        if (adresse and os.path.basename(adresse.path()) == os.path.basename(dossier)
                and a.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular
                and a.bundleIdentifier() != "com.apple.finder"
                and a.processIdentifier() != os.getpid()):
            return a
    return None


def quitter_application(dossier):
    """Comme Cmd+Q : l'application peut proposer d'enregistrer, ou refuser."""
    with objc.autorelease_pool():
        a = _application_ouverte(dossier)
        return bool(a and a.terminate())


# --- Installation ---------------------------------------------------------


class DelegueVigie(cocoa.BrowserView.AppDelegate):
    """Cmd+Q quitte vraiment ; un clic sur l'icône de l'app rouvre la fenêtre."""

    def applicationShouldTerminate_(self, app):
        _vigie.quitter()
        return AppKit.NSTerminateNow

    def applicationShouldHandleReopen_hasVisibleWindows_(self, app, visibles):
        _vigie.ouvrir()
        return False


def _preparer_principale(p):
    zone = AppKit.NSScreen.mainScreen().visibleFrame()
    if not p.setFrameUsingName_("PrincipaleVigie1"):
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


def installer(vigie, discret):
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

    def preparer():
        # Créé avant le démarrage de l'app, l'élément existe mais reste invisible.
        _preparer_principale(vigie.principale.native)
        barre.preparer()
        vigie.collecteur.abonner(barre.mesurer)
        if discret:
            AppHelper.callLater(2, barre.dock, False)
    vigie.widget.events.shown += lambda: AppHelper.callAfter(preparer)
    return barre
