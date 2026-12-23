"""Essai de l'app complète sur un vrai Mac : fenêtres, widget, barre des menus.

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
    verifier("widget rempli", attendre(lambda: "%" in v.widget.evaluate_js(
        "document.querySelector('#ram strong').textContent")))
    m = v.collecteur.instantane()
    verifier("mémoire détaillée", m["ram"]["reservee"] > 0 and m["ram"]["compressee"] >= 0)
    verifier("processus listés", len(m["processus"]["cpu"]), 8)

    w, p = v.widget.native, v.principale.native
    verifier("widget visible", w.isVisible())
    verifier("widget devant", w.level(), AppKit.NSFloatingWindowLevel)
    v.placer_widget(False)
    verifier("widget sur le bureau", attendre(lambda: w.level() == -1, 5))
    v.placer_widget(True)
    v.afficher_widget(False)
    verifier("widget masqué", attendre(lambda: not w.isVisible(), 5))
    v.afficher_widget(True)
    verifier("widget réaffiché", attendre(lambda: w.isVisible(), 5))
    verifier("barre des menus", attendre(
        lambda: "CPU" in v._barre.element.button().title(), 5))
    verifier("premier clic direct", v.widget.native.contentView().acceptsFirstMouse_(None))

    AppHelper.callAfter(p.performClose_, None)
    verifier("fermer masque la fenêtre", attendre(lambda: not p.isVisible(), 5))
    AppHelper.callAfter(AppKit.NSApp.delegate().applicationShouldHandleReopen_hasVisibleWindows_,
                        AppKit.NSApp, False)
    verifier("le Dock rouvre la fenêtre", attendre(lambda: p.isVisible(), 5))

    print("carte graphique utilisée :", js("!!eau.gl"))
    v.widget.evaluate_js("pywebview.api.ouvrir('cpu')")
    verifier("le widget ouvre un réservoir", attendre(lambda: js("ouvert") == "cpu", 5))
    verifier("applications listées", attendre(
        lambda: js("document.querySelectorAll('#procs-cpu li').length") == 8, 5))
    def deborder():
        z = AppKit.NSScreen.mainScreen().frame()
        w.setFrameOrigin_((z.origin.x + z.size.width - 224, w.frame().origin.y))
        barre.ramener(w)
    AppHelper.callAfter(deborder)
    z = AppKit.NSScreen.mainScreen().visibleFrame()
    verifier("widget ramené à l'écran", attendre(lambda: abs(
        w.frame().origin.x + w.frame().size.width - z.origin.x - z.size.width) < 1, 5))
    consommation("fenêtre et widget")
    AppHelper.callAfter(p.performClose_, None)
    consommation("widget seul")
    v.afficher_widget(False)
    consommation("tout masqué")
    v.afficher_widget(True)
    AppHelper.callAfter(v.ouvrir)

    couts()

    r = v.entretien.scanner()
    verifier("recherche de caches", len(r["categories"]), 3)
    print(json.dumps(r, ensure_ascii=False)[:1500])
    js("document.querySelector('#t-stockage').click()")
    verifier("espace libre affiché", attendre(lambda: "libres" in texte("#st-titre"), 5))

    # L'analyse complète, par son bouton, sur les vrais dossiers de ce Mac.
    debut = time.time()
    js("document.querySelector('#analyser').click()")
    verifier("analyse terminée", attendre(lambda: texte("#analyser") == "Relancer l'analyse", 200))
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
