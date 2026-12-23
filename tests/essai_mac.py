"""Essai de l'app complète sur un vrai Mac : barre des menus, panneau, fenêtre.

À lancer avec le Python de l'installation. Ne supprime aucun fichier.
"""

import json
import os
import subprocess
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import AppKit  # noqa: E402
from PyObjCTools import AppHelper  # noqa: E402
from vigie import app, barre, mesures, nettoyage  # noqa: E402

# Garde les erreurs des pages, invisibles autrement.
page = app.page
app.page = lambda nom: page(nom).replace('<meta charset="utf-8">', """<meta charset="utf-8"><script>
window.erreurs = [];
addEventListener("error", (e) => erreurs.push(e.message + " ligne " + e.lineno));
for (const n of ["error", "warn"]) console[n] = (...a) => erreurs.push(a.join(" "));
</script>""", 1)
v = app.Vigie()
rates = []


def verifier(nom, valeur, attendu=True):
    ok = valeur == attendu if attendu is not True else bool(valeur)
    print("OK   " if ok else "ÉCHEC", nom, "=>", repr(valeur), flush=True)
    if not ok:
        rates.append(nom)


def attendre(condition, secondes=20):
    fin = time.time() + secondes
    while time.time() < fin:
        if condition():
            return True
        time.sleep(0.2)
    return False


def temps_processeur():
    """Secondes de processeur consommées par Vigie et par les moteurs de ses pages."""
    lignes = subprocess.run(["ps", "-Axco", "pid=,time=,comm="],
                            stdout=subprocess.PIPE).stdout.decode().splitlines()
    total = {}
    for ligne in lignes:
        pid, duree, nom = ligne.split(None, 2)
        if int(pid) == os.getpid() or nom.startswith("com.apple.WebKit"):
            minutes, secondes = duree.rsplit(":", 1)
            nom = "Vigie" if int(pid) == os.getpid() else nom.rsplit(".", 1)[-1]
            total[nom] = total.get(nom, 0) + int(minutes.split(":")[-1]) * 60 + float(
                secondes.replace(",", "."))
    return total


def consommation(situation, secondes=8):
    time.sleep(4)  # laisse les animations se calmer
    js = v.principale.evaluate_js
    js("window.images = 0; eau.apres = ((f) => (dt) => { images++; f(dt); })(window.apres0 ??= eau.apres)")
    avant, debut = temps_processeur(), time.time()
    time.sleep(secondes)
    apres, ecoule = temps_processeur(), time.time() - debut
    print("consommation,", situation, ":", ", ".join(
        "%s %.1f %%" % (n, 100 * (t - avant.get(n, 0)) / ecoule) for n, t in sorted(apres.items())),
        "et %.0f images/s" % (js("images") / ecoule), flush=True)


def couts():
    """Temps de processeur que chaque mesure coûte à Vigie, en millisecondes."""
    def cout(f):
        debut = time.thread_time()
        for _ in range(3):
            f()
        return "%.1f" % ((time.thread_time() - debut) * 1000 / 3)
    c = v.collecteur
    print("coût des mesures (ms) :", {n: cout(getattr(c, n)) for n in (
        "_ram", "_disque", "_debits", "_gpu", "_thermique", "_processus")})
    print("coût d'une commande (ms) : dupliquée", cout(lambda: subprocess.run(
        ["vm_stat"], stdout=subprocess.PIPE)), "directe", cout(lambda: mesures.commande("vm_stat")))


def vraie_souris(bouton, panneau):
    """De vrais clics, si ce Mac autorise l'essai à piloter la souris."""
    import Quartz
    if not Quartz.CGPreflightPostEventAccess():
        print("souris non pilotable ici, clics réels non vérifiés")
        return
    haut = AppKit.NSScreen.screens()[0].frame().size.height

    def clic(x, y, droit=False):
        genres = ((Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp) if droit
                  else (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp))
        for genre in (Quartz.kCGEventMouseMoved,) + genres:
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(
                None, genre, (x, y), Quartz.kCGMouseButtonRight if droit else 0))
            time.sleep(0.08)
    f = bouton.window().frame()
    icone = (f.origin.x + f.size.width / 2, haut - f.origin.y - f.size.height / 2)
    clic(*icone)
    verifier("clic réel sur l'icône", attendre(lambda: panneau.isVisible(), 5))
    time.sleep(1)
    verifier("le panneau reste ouvert", panneau.isVisible())
    c = panneau.frame()
    ici = (c.origin.x + c.size.width / 2, haut - c.origin.y - c.size.height + 90)
    clic(*ici)
    verifier("clic réel sur la mémoire", attendre(
        lambda: v.widget.evaluate_js("choix") == "ram" and panneau.isVisible(), 5))
    clic(*icone)
    verifier("clic réel sur l'icône : fermeture", attendre(lambda: not panneau.isVisible(), 5))
    time.sleep(0.6)
    clic(*icone)
    attendre(lambda: panneau.isVisible(), 5)
    time.sleep(1)
    clic(300, haut - 200)
    verifier("clic réel ailleurs : fermeture", attendre(lambda: not panneau.isVisible(), 5))


def essai():
    js = v.principale.evaluate_js
    texte = lambda s: js("document.querySelector(%s).textContent" % json.dumps(s))  # noqa: E731
    verifier("mesures reçues", attendre(lambda: v.collecteur.instantane()))
    verifier("fiche lue", attendre(v.collecteur.machine, 60))
    verifier("interface vivante", attendre(lambda: "%" in (texte("#cpu-total") or "")))
    for f in (v.principale, v.widget):
        print("erreurs de page :", f.evaluate_js("JSON.stringify([document.readyState, erreurs])"))
    print(json.dumps({k: x for k, x in v.collecteur.instantane().items()
                      if k != "historique"}, ensure_ascii=False, indent=1))
    fiche = dict(v.collecteur.machine())
    fiche.pop("serie", None)
    print(json.dumps(fiche, ensure_ascii=False))
    m = v.collecteur.instantane()
    verifier("mémoire détaillée", m["ram"]["reservee"] > 0 and m["ram"]["compressee"] >= 0)
    verifier("processus listés", len(m["processus"]["cpu"]), 8)

    w, p, b = v.widget.native, v.principale.native, v._barre
    dans = v.widget.evaluate_js
    bouton = b.element.button()
    ecran = AppKit.NSScreen.mainScreen().frame().size
    f = bouton.window().frame()
    print("icône : position %d sur %d, largeur %d, affichée : %s" % (
        f.origin.x, ecran.width, f.size.width, b.vue))
    verifier("icône compacte", f.size.width < 45)
    verifier("icône affichée", attendre(lambda: b.vue, 5))
    verifier("niveaux dans l'icône", all(n > 1 for n in b.icone.niveaux))
    verifier("description lue par VoiceOver", "mémoire" in bouton.accessibilityLabel())
    verifier("panneau fermé au départ", not w.isVisible())

    cliquer = lambda: AppHelper.callAfter(bouton.performClick_, None)  # noqa: E731
    cliquer()
    verifier("un clic ouvre le panneau", attendre(lambda: w.isVisible() and w.alphaValue() > 0.99, 5))
    print("verre :", w.contentView().className(), "transparence réduite :", AppKit.NSWorkspace
          .sharedWorkspace().accessibilityDisplayShouldReduceTransparency())
    c = w.frame()
    verifier("panneau sous l'icône", c.origin.x - 1 <= f.origin.x <= c.origin.x + c.size.width
             and 0 < f.origin.y - c.origin.y - c.size.height < 20)
    verifier("panneau animé", attendre(lambda: not dans("document.hidden"), 5))
    verifier("applications du panneau", attendre(
        lambda: dans("document.querySelectorAll('#detail .ligne').length") == 3, 5))
    time.sleep(3)
    print("panneau :", dans("[...document.querySelectorAll('.bac strong, .ligne')].map(n => "
                            "n.textContent + (n.querySelector('img')?.naturalWidth ?? '')).join(' | ')"))
    print("erreurs du panneau :", dans("JSON.stringify(erreurs)"), "carte graphique :", dans("!!eau.gl"))
    dans("document.querySelector('#ram').click()")
    time.sleep(2)
    cliquer()
    verifier("un second clic le ferme", attendre(lambda: not w.isVisible(), 5))
    time.sleep(0.5)

    dans("pywebview.api.epingler(true)")
    verifier("panneau épinglé", attendre(
        lambda: w.isVisible() and w.level() == AppKit.NSFloatingWindowLevel, 5))
    verifier("bouton épinglé", attendre(lambda: dans("epingle"), 5))
    verifier("premier clic direct", barre.vue_web(v.widget).acceptsFirstMouse_(None))

    def deborder():
        z = AppKit.NSScreen.mainScreen().frame()
        w.setFrameOrigin_((z.origin.x + z.size.width - 224, w.frame().origin.y))
        barre.ramener(w)
    AppHelper.callAfter(deborder)
    z = AppKit.NSScreen.mainScreen().visibleFrame()
    verifier("panneau ramené à l'écran", attendre(lambda: abs(
        w.frame().origin.x + w.frame().size.width - z.origin.x - z.size.width) < 1, 5))
    consommation("fenêtre et panneau épinglé")

    politique = AppKit.NSApp.activationPolicy
    AppHelper.callAfter(p.performClose_, None)
    verifier("fermer masque la fenêtre", attendre(lambda: not p.isVisible(), 5))
    verifier("Vigie quitte le Dock", attendre(
        lambda: politique() == AppKit.NSApplicationActivationPolicyAccessory, 5))
    consommation("panneau épinglé seul")
    v.epingler(False)
    verifier("panneau rangé", attendre(lambda: not w.isVisible(), 5))
    verifier("icône toujours là", b.visible())
    consommation("icône seule")
    cliquer()
    verifier("le panneau s'ouvre sans la fenêtre", attendre(lambda: w.isVisible(), 5))
    consommation("panneau ouvert")

    print("carte graphique utilisée :", js("!!eau.gl"))
    dans("pywebview.api.ouvrir('cpu')")
    verifier("le panneau ouvre un réservoir", attendre(lambda: js("ouvert") == "cpu", 5))
    verifier("la fenêtre revient", attendre(lambda: p.isVisible(), 5))
    verifier("et le panneau se referme", attendre(lambda: not w.isVisible(), 5))
    verifier("Vigie revient dans le Dock", politique(), AppKit.NSApplicationActivationPolicyRegular)
    verifier("applications listées", attendre(
        lambda: js("document.querySelectorAll('#procs-cpu li').length") == 8, 5))
    AppHelper.callAfter(p.performClose_, None)
    attendre(lambda: not p.isVisible(), 5)
    AppHelper.callAfter(AppKit.NSApp.delegate().applicationShouldHandleReopen_hasVisibleWindows_,
                        AppKit.NSApp, False)
    verifier("ouvrir l'app rouvre la fenêtre", attendre(lambda: p.isVisible(), 5))
    AppHelper.callAfter(b.basculerChiffres_, None)
    verifier("chiffres dans la barre", attendre(lambda: "%" in bouton.title(), 5))
    print("largeur avec les chiffres :", bouton.window().frame().size.width)
    time.sleep(1.5)
    AppHelper.callAfter(b.basculerChiffres_, None)
    verifier("puis sans", attendre(lambda: not bouton.title(), 5))
    vraie_souris(bouton, w)

    couts()

    r = v.entretien.scanner()
    verifier("recherche de caches", len(r["categories"]), 3)
    print(json.dumps(r, ensure_ascii=False)[:1500])
    js("document.querySelector('#t-stockage').click()")
    verifier("espace libre affiché", attendre(lambda: "libres" in texte("#st-titre"), 5))

    # L'analyse complète, par son bouton, sur les vrais dossiers de ce Mac.
    debut = time.time()
    js("document.querySelector('#analyser').click()")
    verifier("analyse terminée", attendre(lambda: texte("#analyser") == "Relancer l'analyse", 420))
    r = v.entretien.etat_analyse()
    print("analyse en %d s :" % (time.time() - debut), texte("#st-note"),
          [(d["nom"], round(d["octets"] / 1e9, 1)) for d in r.get("dossiers", [])],
          "reste", round(r.get("reste", 0) / 1e9, 1))
    verifier("analyse sans erreur", r["etat"], "fini")
    dossier = os.path.expanduser("~/Library")
    du = int(subprocess.run(["du", "-skx", dossier], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL).stdout.split()[0]) * 1024
    vigie = nettoyage.parcourir(dossier)[0]
    verifier("même total que du (%.2f et %.2f Go)" % (vigie / 1e9, du / 1e9),
             abs(vigie - du) < 0.03 * du)


def fil():
    try:
        essai()
    except Exception:
        traceback.print_exc()
        rates.append("exception")
    print("Bilan :", rates or "tout est bon", flush=True)
    if rates:
        os._exit(1)
    # Dernière vérification : Quitter doit arrêter le processus (sinon délai dépassé).
    AppHelper.callAfter(AppKit.NSApp.terminate_, None)
    time.sleep(15)
    print("ÉCHEC Quitter n'a pas arrêté l'app", flush=True)
    os._exit(1)


threading.Thread(target=fil, daemon=True).start()
v.lancer()
