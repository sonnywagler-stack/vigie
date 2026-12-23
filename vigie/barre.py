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

from vigie import VERSION

RAYON = 26          # arrondi du panneau
ECART = 7           # entre la barre des menus et le panneau

_vigie = None  # l'application en cours, renseignée par installer()


def vue_web(fenetre):
    return cocoa.BrowserView.instances[fenetre.uid].webview


def sans_mouvement():
    return AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()


# --- L'icône vivante ------------------------------------------------------


class VueIcone(AppKit.NSView):
    """Trois réservoirs miniatures : processeur, mémoire, stockage.

    Vigie donne seulement les niveaux. Le mouvement est confié à Core Animation,
    donc à la carte graphique : il ne coûte presque rien.
    """

    TUBE, PAS, HAUT = 5.0, 7.5, 15.0
    LARGE = 2 * PAS + TUBE
    COULEURS = {None: "labelColor", "attention": "systemOrangeColor", "critique": "systemRedColor"}

    def hitTest_(self, point):
        return None  # les clics vont au bouton de la barre des menus

    def viewDidChangeEffectiveAppearance(self):
        objc.super(VueIcone, self).viewDidChangeEffectiveAppearance()
        self.colorer()  # la barre passe du clair au sombre selon le fond d'écran

    @objc.python_method
    def construire(self):
        self.setWantsLayer_(True)
        self.tubes, self.eaux = [], []
        self.niveaux, self.alertes = [0.0] * 3, [None] * 3
        for i in range(3):
            tube = Quartz.CALayer.layer()
            tube.setFrame_(((i * self.PAS, 0), (self.TUBE, self.HAUT)))
            tube.setCornerRadius_(self.TUBE / 2)
            tube.setMasksToBounds_(True)
            eau = Quartz.CAShapeLayer.layer()
            eau.setPath_(self._vague())
            eau.setContentsScale_(2)
            eau.setPosition_((0, 0))
            tube.addSublayer_(eau)
            self.layer().addSublayer_(tube)
            self.tubes.append(tube)
            self.eaux.append(eau)
        self.colorer()

    @objc.python_method
    def _vague(self):
        """Une bande d'eau plus large que le tube, dont le dessus ondule."""
        chemin = Quartz.CGPathCreateMutable()
        Quartz.CGPathMoveToPoint(chemin, None, -2 * self.PAS, -self.HAUT * 2)
        for x in range(-15, 16):
            Quartz.CGPathAddLineToPoint(chemin, None, x, 0.9 * math.sin(2 * math.pi * x / 10))
        Quartz.CGPathAddLineToPoint(chemin, None, 15, -self.HAUT * 2)
        Quartz.CGPathCloseSubpath(chemin)
        return chemin

    @objc.python_method
    def colorer(self):
        if not hasattr(self, "tubes"):
            return

        def peindre():
            for tube, eau, alerte in zip(self.tubes, self.eaux, self.alertes):
                couleur = getattr(AppKit.NSColor, self.COULEURS[alerte])()
                tube.setBackgroundColor_(couleur.colorWithAlphaComponent_(0.28).CGColor())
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
            y = max(1.4, min(1, v) * self.HAUT)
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
                houle = Quartz.CABasicAnimation.animationWithKeyPath_("position.x")
                houle.setFromValue_(-10)
                houle.setToValue_(0)
                houle.setDuration_(1.8)
                houle.setTimingFunction_(
                    Quartz.CAMediaTimingFunction.functionWithName_("easeOut"))
                eau.addAnimation_forKey_(houle, "houle")
            Quartz.CATransaction.commit()


# --- Le panneau -----------------------------------------------------------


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
        """Le verre de macOS 26 si possible, sinon le flou des menus."""
        cadre = self.n.contentView().bounds()
        web.setFrame_(cadre)
        web.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        try:
            verre = objc.lookUpClass("NSGlassEffectView").alloc().initWithFrame_(cadre)
            verre.setCornerRadius_(RAYON)
            verre.setContentView_(web)
        except objc.nosuchclass_error:
            verre = AppKit.NSVisualEffectView.alloc().initWithFrame_(cadre)
            verre.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
            verre.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
            verre.setState_(AppKit.NSVisualEffectStateActive)
            verre.setWantsLayer_(True)
            verre.layer().setCornerRadius_(RAYON)
            verre.layer().setMasksToBounds_(True)
            verre.addSubview_(web)
        self.n.setContentView_(verre)
        # Ce panneau n'est jamais la fenêtre active : sans cette zone, macOS ne lui
        # transmettrait pas les mouvements de la souris, et le liquide resterait inerte.
        web.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            web.bounds(), AppKit.NSTrackingMouseMoved | AppKit.NSTrackingMouseEnteredAndExited
            | AppKit.NSTrackingActiveAlways | AppKit.NSTrackingInVisibleRect, web, None))

    def ouvert(self):
        return bool(self.n.isVisible())

    def ouvrir(self, bouton):
        """Déplie le panneau sous l'icône."""
        n, taille = self.n, self.n.frame().size
        icone = bouton.window().frame()
        ecran = bouton.window().screen() or AppKit.NSScreen.mainScreen()
        zone = ecran.visibleFrame()
        x = icone.origin.x + (icone.size.width - taille.width) / 2
        x = max(zone.origin.x + 8, min(x, zone.origin.x + zone.size.width - taille.width - 8))
        haut = min(icone.origin.y, zone.origin.y + zone.size.height) - ECART
        arrivee = Foundation.NSMakeRect(x, haut - taille.height, taille.width, taille.height)

        n.setLevel_(AppKit.NSPopUpMenuWindowLevel)
        if sans_mouvement():
            n.setFrame_display_(arrivee, False)
            n.setAlphaValue_(1)
            n.orderFrontRegardless()
        else:
            depart = Foundation.NSOffsetRect(arrivee, 0, 10)
            n.setFrame_display_(depart, False)
            n.setAlphaValue_(0)
            n.orderFrontRegardless()
            self._animer(0.22, lambda: (n.animator().setAlphaValue_(1),
                                        n.animator().setFrame_display_(arrivee, True)))
        self._ecouter()

    def fermer(self):
        if self.epingle or not self.ouvert():
            return
        self._taire()
        self.ferme_a = time.monotonic()
        self.sortie()
        if sans_mouvement():
            self.n.orderOut_(None)
            return

        def fini():
            # Il a pu être rouvert pendant la disparition.
            if self.n.alphaValue() < 0.05:
                self.n.orderOut_(None)
        self._animer(0.14, lambda: self.n.animator().setAlphaValue_(0), fini)

    @staticmethod
    def _animer(duree, changements, fin=None):
        def groupe(contexte):
            contexte.setDuration_(duree)
            contexte.setTimingFunction_(
                Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.2, 0.9, 0.3, 1))
            changements()
        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(groupe, fin or (lambda: None))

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


# --- L'élément de la barre des menus --------------------------------------


class BarreMenus(AppKit.NSObject):
    LARGEUR = VueIcone.LARGE + 2  # macOS ajoute lui-même 16 points de marge
    vue = None  # l'icône est-elle réellement affichée ? None tant qu'on l'ignore

    def preparer(self):
        # À la première ouverture, l'icône se place du côté de l'horloge : à gauche,
        # l'encoche des MacBook pourrait la cacher. macOS retient ensuite sa place.
        reglages = Foundation.NSUserDefaults.standardUserDefaults()
        cle = "NSStatusItem Preferred Position VigieIcone"
        if reglages.objectForKey_(cle) is None:
            reglages.setFloat_forKey_(320, cle)

        self.element = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(
            self.LARGEUR)
        self.element.setAutosaveName_("VigieIcone")
        self.element.setVisible_(True)
        bouton = self.element.button()
        bouton.setFont_(AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(
            12, AppKit.NSFontWeightMedium))
        # Une image vide réserve la place de l'icône, dessinée par-dessus.
        self.vide = AppKit.NSImage.alloc().initWithSize_((VueIcone.LARGE, VueIcone.HAUT))
        self.vide.setTemplate_(True)
        bouton.setImage_(self.vide)
        self.icone = VueIcone.alloc().initWithFrame_(((0, 0), (VueIcone.LARGE, VueIcone.HAUT)))
        self.icone.construire()
        bouton.addSubview_(self.icone)
        bouton.setTarget_(self)
        bouton.setAction_("cliquer:")
        bouton.sendActionOn_(AppKit.NSEventMaskLeftMouseDown | AppKit.NSEventMaskRightMouseDown)
        self.placer()

        self.menu = menu = AppKit.NSMenu.alloc().init()
        self.resume = self._ajouter(menu, "Lecture en cours…", None)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._ajouter(menu, "Ouvrir Vigie", "ouvrir:")
        self.epingle = self._ajouter(menu, "Épingler le widget à l'écran", "basculerEpingle:")
        self.chiffres = self._ajouter(menu, "Afficher le processeur en chiffres",
                                      "basculerChiffres:")
        self.demarrage = self._ajouter(menu, "Ouvrir à la connexion", "basculerDemarrage:")
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._ajouter(menu, "Quitter Vigie", "quitter:")

        self.panneau = Panneau(_vigie.widget)
        self.panneau.sortie = lambda: bouton.highlight_(False)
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
        self.chiffres.setState_(int(_vigie.prefs["chiffres"]))
        self.demarrage.setState_(int(_vigie.au_demarrage()))

    @objc.python_method
    def placer(self):
        """Aligne l'icône dessinée sur la place réservée dans le bouton."""
        bouton = self.element.button()
        texte = _vigie.prefs["chiffres"]
        self.element.setLength_(
            AppKit.NSVariableStatusItemLength if texte else self.LARGEUR)
        bouton.setImagePosition_(AppKit.NSImageLeft if texte else AppKit.NSImageOnly)
        if not texte:
            bouton.setTitle_("")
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
        self.icone.remplir([cpu / 100, ram / 100, disque / 100],
                           [m["alertes"][c] for c in ("cpu", "ram", "disque")])
        self.vue = self.visible()
        bouton = self.element.button()
        lu = "Processeur %d %%, mémoire %d %%, stockage %d %%" % (cpu, ram, disque)
        bouton.setToolTip_(lu)
        bouton.setAccessibilityLabel_("Vigie. " + lu)
        self.resume.setTitle_("%s, %d Go libres" % (
            m["verdict"]["titre"], m["disque"]["disponible"] / 1e9))
        if _vigie.prefs["chiffres"]:
            bouton.setTitle_(" %d\u202f%%" % cpu)
            self.placer()

    # Actions

    def cliquer_(self, bouton):
        evenement = AppKit.NSApp.currentEvent()
        if evenement is not None and (
                evenement.type() == AppKit.NSEventTypeRightMouseDown
                or evenement.modifierFlags() & AppKit.NSEventModifierFlagControl):
            self.panneau.fermer()
            self.montrer_menu()
            return
        # Le clic qui vient de refermer le panneau ne doit pas le rouvrir.
        if self.panneau.ouvert() and self.panneau.n.alphaValue() > 0.9:
            if self.panneau.epingle:
                _vigie.epingler(False)
            else:
                self.panneau.fermer()
        elif time.monotonic() - self.panneau.ferme_a > 0.3:
            self.panneau.ouvrir(bouton)
            AppHelper.callLater(0.05, self._allumer)

    @objc.python_method
    def _allumer(self):
        if self.panneau.ouvert() and not self.panneau.epingle:
            self.element.button().highlight_(True)

    @objc.python_method
    def montrer_menu(self, souris=False):
        self.cocher()
        if souris:  # depuis le panneau : à l'endroit du clic
            self.menu.popUpMenuPositioningItem_atLocation_inView_(
                None, AppKit.NSEvent.mouseLocation(), None)
            return
        # Le menu n'est attaché que le temps du clic droit : le clic gauche ouvre le panneau.
        self.element.setMenu_(self.menu)
        self.element.button().performClick_(None)
        self.element.setMenu_(None)

    def ouvrir_(self, _):
        _vigie.ouvrir()

    def basculerEpingle_(self, _):
        _vigie.epingler(not _vigie.prefs["epingle"])

    def basculerChiffres_(self, _):
        _vigie.prefs["chiffres"] = not _vigie.prefs["chiffres"]
        self.placer()

    def basculerDemarrage_(self, _):
        _vigie.regler_demarrage(not _vigie.au_demarrage())

    def quitter_(self, _):
        AppKit.NSApp.terminate_(None)

    # Pour l'application

    @objc.python_method
    def epingler(self, actif):
        self.panneau.epingler(actif)
        # evaluate_js attend le fil principal : il faut l'appeler d'ailleurs.
        threading.Thread(target=_vigie.widget.evaluate_js, daemon=True, args=(
            "etatEpingle(%s)" % ("true" if actif else "false"),)).start()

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


def fiche_application(dossier):
    """« Calendar.app » s'appelle Calendrier sur un Mac en français."""
    with objc.autorelease_pool():
        nom = Foundation.NSFileManager.defaultManager().displayNameAtPath_(dossier)
        return {"nom": nom[:-4] if nom.endswith(".app") else nom,
                "image": icone_application(dossier)}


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
