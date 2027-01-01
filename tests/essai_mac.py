"""Essai de l'app complète sur un vrai Mac : barre des menus, panneau, fenêtre.

À lancer avec le Python de l'installation. Ne touche qu'aux fichiers
qu'il a créés, sauf sur un Mac jetable d'intégration continue (variable CI).
"""

import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import AppKit  # noqa: E402
from PyObjCTools import AppHelper  # noqa: E402
from vigie import app, barre, disques, maj, mesures, nettoyage  # noqa: E402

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
    print("OK   " if ok else "ÉCHEC", nom, "=>", repr(valeur)[:400], flush=True)
    if not ok:
        rates.append(nom)


def attendre(condition, secondes=20):
    """Ce que renvoie la condition dès qu'elle est vraie, sinon False."""
    fin = time.time() + secondes
    while time.time() < fin:
        valeur = condition()
        if valeur:
            return valeur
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
    js("window.images = 0; relief.apres = ((f) => (dt) => { images++; f(dt); })(window.apres0 ??= relief.apres)")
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


def capture(nom):
    """Photo de l'écran, seulement si CAPTURES donne un dossier."""
    if os.environ.get("CAPTURES"):
        subprocess.run(["screencapture", "-x", os.path.join(os.environ["CAPTURES"], nom + ".png")])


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
    v.widget.evaluate_js("choisir('cpu')")  # la mémoire est alors le premier petit relief
    f = bouton.window().frame()
    icone = (f.origin.x + f.size.width / 2, haut - f.origin.y - f.size.height / 2)
    clic(*icone)
    verifier("clic réel sur l'icône", attendre(lambda: panneau.isVisible(), 5))
    time.sleep(1)
    verifier("le panneau reste ouvert", panneau.isVisible())
    c = panneau.frame()
    ici = (c.origin.x + 240, haut - c.origin.y - c.size.height + 90)  # le relief de la mémoire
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


def nouveautes(bouton, panneau):
    """Réglages, alertes, réseau, historique, fermeture d'une application."""
    b, dans = v._barre, v.widget.evaluate_js
    AppHelper.callAfter(b.deplier, "reglages")
    verifier("les réglages s'ouvrent", attendre(
        lambda: panneau.isVisible() and dans("document.querySelector('h1').textContent") == "Réglages"
        and dans("document.querySelectorAll('#o-barre button').length") == 5, 5))
    pied = dans("document.querySelector('#options footer').getBoundingClientRect().bottom + ' ' + innerHeight")
    print("bas des réglages, hauteur du panneau :", pied)
    verifier("réglages entiers", float(pied.split()[0]) <= float(pied.split()[1]) - 8)
    capture("5-reglages")
    etroite = bouton.window().frame().size.width
    dans("document.querySelector('#o-barre [data-cle=net]').click()")
    verifier("repère réseau ajouté", attendre(lambda: b.icone.cles[-1:] == ["net"], 5))
    dans("document.querySelector('#o-couleur').click()")
    verifier("icône en couleur", attendre(lambda: b.icone.couleur, 5))
    dans("document.querySelector('#o-chiffre [data-cle=net]').click()")
    verifier("débit dans la barre", attendre(lambda: "o/s" in (b.titre or ""), 5))
    time.sleep(1.5)
    print("largeur :", etroite, "puis", bouton.window().frame().size.width, repr(b.titre))
    capture("6-icone")
    places = []
    for recu in (0, 12.3e6, 456e3):
        m = dict(v.collecteur.instantane(), reseau={"recu": recu, "envoye": 0})
        fait = []
        AppHelper.callAfter(lambda: fait.append((
            b._ecrire(m), bouton.window().frame().size.width, b.icone.frame().origin.x,
            b.titre, b.icone.frame().size.width, b.icone.texte.frame().size.width)[1:]))
        attendre(lambda: fait, 5)
        print("chiffre dans la barre (élément, départ, texte, icône, chiffre) :", fait[0])
        places.append(fait[0][:2])
    verifier("le chiffre ne fait pas bouger la barre", len(set(places)) == 1)
    capture("6-chiffre")
    dans("document.querySelector('#o-chiffre [data-cle=\"\"]').click()")
    verifier("puis sans", attendre(lambda: not b.titre and bouton.window().frame().size.width < 53, 5))
    dans("document.querySelector('#o-demarrage').click()")
    verifier("ouverture à la connexion", attendre(v.au_demarrage, 5))
    dans("document.querySelector('#o-demarrage').click()")
    verifier("puis annulée", attendre(lambda: not v.au_demarrage(), 5))

    c = v.collecteur
    for cle in ("net", "disque", "batterie"):
        debut = time.time()
        d = c.details(cle)
        if cle == "net":
            d = dict(d, adresse=bool(d["adresse"]))
        print("détails", cle, "en %.1f s :" % (time.time() - debut), json.dumps(d, ensure_ascii=False))
    verifier("connexion reconnue", c.details("net")["liaison"])
    AppHelper.callAfter(b.deplier, "net")
    subprocess.Popen(["curl", "-sL", "--limit-rate", "2M", "--max-time", "14", "-o", "/dev/null",
                      "https://nodejs.org/dist/v22.11.0/node-v22.11.0.pkg"])
    verifier("applications sur le réseau", attendre(lambda: "curl" in (
        dans("document.querySelector('#detail').textContent") or ""), 15))
    print("réseau :", dans("document.querySelector('#detail').innerText + ' | ' + "
                           "document.querySelector('#chiffres').children.length"))
    capture("7-reseau")
    dans("montrerVue('disque')")
    time.sleep(2)
    capture("8-stockage")
    dans("montrerVue('cpu'); etendre(60)")
    verifier("courbe d'une heure", attendre(lambda: dans("passe?.valeurs.cpu?.filter(x => x != null).length ?? 0") > 1, 70))
    c.journal.enregistrer()
    verifier("historique enregistré", os.path.getsize(os.path.join(app.DONNEES, "historique.json")) > 20)
    capture("9-heure")
    print("erreurs du panneau :", dans("JSON.stringify(erreurs)"))
    AppHelper.callAfter(b.panneau.fermer)
    attendre(lambda: not panneau.isVisible(), 5)

    # Une fausse urgence, donnée par le même chemin que les vraies.
    vraies = mesures.urgences
    mesures.urgences = lambda m: {"ram": ("critique", "Mémoire saturée", "Essai en occupe le plus.")}
    verifier("la bulle d'alerte descend", attendre(lambda: b.bulle.ouverte(), 5))
    time.sleep(0.6)
    capture("10-alerte")
    AppHelper.callAfter(b.bulle.n.contentView().hitTest_((60, 20)).mouseUp_, None)
    verifier("un clic dessus ouvre la mémoire", attendre(
        lambda: panneau.isVisible() and dans("choix") == "ram", 5))
    verifier("et la bulle s'efface", attendre(lambda: not b.bulle.ouverte(), 5))
    time.sleep(2)
    verifier("sans se répéter", not b.bulle.ouverte())
    mesures.urgences = vraies
    AppHelper.callAfter(b.panneau.fermer)
    attendre(lambda: not panneau.isVisible(), 5)

    subprocess.run(["open", "-g", "-a", "Calculator"])
    verifier("Calculette vue", attendre(lambda: c.dossier_application("Calculator"), 25))
    dossier = c.dossier_application("Calculator")
    fiche = barre.fiche_application(dossier)
    print("fiche :", fiche["nom"], len(fiche["image"]), fiche["quittable"])
    verifier("quittable", fiche["quittable"])
    verifier("Finder protégé", not barre.fiche_application(
        "/System/Library/CoreServices/Finder.app")["quittable"])
    verifier("fermeture demandée", v.quitter_application("Calculator"))
    verifier("Calculette fermée", attendre(lambda: subprocess.run(
        ["pgrep", "-x", "Calculator"], stdout=subprocess.DEVNULL).returncode == 1, 10))

    v.regler("raccourci", True)
    time.sleep(1)
    verifier("raccourci accepté", v.prefs["raccourci"])
    import Quartz
    if Quartz.CGPreflightPostEventAccess():
        def touche():
            for appui in (True, False):
                e = Quartz.CGEventCreateKeyboardEvent(None, 9, appui)
                Quartz.CGEventSetFlags(e, Quartz.kCGEventFlagMaskControl
                                       | Quartz.kCGEventFlagMaskAlternate)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
                time.sleep(0.05)
        touche()
        verifier("⌃⌥V ouvre le panneau", attendre(panneau.isVisible, 5))
        time.sleep(1)
        touche()
        verifier("⌃⌥V le referme", attendre(lambda: not panneau.isVisible(), 5))
        v.regler("raccourci", False)
        time.sleep(1)
        touche()
        time.sleep(1)
        verifier("raccourci désactivé", not panneau.isVisible())


def batterie_simulee(bouton, panneau):
    """Les Mac de test n'ont pas de batterie : celle-ci passe par le même chemin qu'une vraie."""
    b, c, dans = v._barre, v.collecteur, v.widget.evaluate_js
    c._batterie = lambda: {"pourcentage": 64, "secteur": False, "minutes": 252, "cycles": 143,
                           "temperature": 31.2, "watts": -8.4}
    verifier("batterie prise en compte", attendre(lambda: c.instantane()["batterie"], 5))
    v.regler("barre", ["cpu", "ram", "disque", "batterie", "net"])
    v.regler("chiffre", "batterie")
    verifier("cinq repères dans la barre", attendre(
        lambda: len(b.icone.cles) == 5 and (b.titre or "").startswith("64"), 5))
    verifier("largeur raisonnable", bouton.window().frame().size.width < 100)
    AppHelper.callAfter(b.deplier, "batterie")
    verifier("panneau sur la batterie", attendre(lambda: panneau.isVisible() and dans(
        "choix + document.querySelector('#batterie').hidden") == "batteriefalse", 5))
    time.sleep(3)
    print("batterie :", dans("[...document.querySelectorAll('#chiffres div, #batterie')]"
                             ".map(n => n.textContent).join(' | ')"))
    capture("11-batterie")
    c._batterie = lambda: {"pourcentage": 9, "secteur": False, "minutes": 21, "cycles": 143,
                           "temperature": 31.2, "watts": -8.4}
    AppHelper.callAfter(b.panneau.fermer)
    verifier("alerte de batterie faible", attendre(lambda: b.bulle.ouverte(), 8))
    time.sleep(0.6)
    capture("12-batterie-faible")
    AppHelper.callAfter(b.bulle.fermer)
    del c._batterie
    v.regler("chiffre", None)
    v.regler("barre", ["cpu", "ram", "disque"])
    verifier("retour à trois repères", attendre(lambda: len(b.icone.cles) == 3, 5))


def bilan_semaine(js, bouton):
    """Après une première analyse : relevé, comparaison, puis bulle du lundi."""
    b = v._barre
    js("document.querySelector('#t-bilan').click();"
       "document.querySelector('[data-epoque=semaine]').click()")
    verifier("sept jours", attendre(lambda: js("document.querySelectorAll('#bi-jours li').length") == 7, 8))
    r = v.bilan.resume()
    print("bilan :", {c: r[c] for c in ("suivi", "recu", "envoye", "disque", "autonomie", "complet")},
          [(a["nom"], round(a["part"]), round(a["travail"])) for a in r["applications"]])
    verifier("applications du bilan", len(r["applications"]) >= 3)
    verifier("relevé gardé", bool(v.bilan.dernier_releve()))
    verifier("fichiers récents, à défaut de comparaison", r["croissance"]["compare"], False)
    print("récents :", [(p["nom"], p["lieu"], p["octets"] // 10 ** 6) for p in r["croissance"]["plus"]])
    verifier("empreinte de l'app", v.prefs["acces"] is not None and v.prefs["acces"] == v._empreinte())

    # Une semaine plus tard : l'analyse d'avant vieillit, et un dossier y était plus petit.
    ancien = v.bilan.dernier_releve()
    plus_gros = max(ancien["lieux"], key=lambda c: ancien["lieux"][c][0])
    ancien["date"] -= 7 * 86400
    if platform.machine() == "arm64":  # la même partout, et longue sur Intel
        debut = time.time()
        v._releve_apres = 0
        # Mac de test : pas de batterie, donc sur secteur.
        verifier("relevé en arrière-plan", attendre(
            lambda: v.bilan.dernier_releve() is not ancien, 400))
        nouveau = v.bilan.dernier_releve()
        communs = set(ancien["lieux"]) & set(nouveau["lieux"])
        print("relevé en %d s, %d dossiers, %d communs" % (
            time.time() - debut, len(nouveau["lieux"]), len(communs)))
        verifier("mêmes dossiers", len(communs) > 0.9 * len(ancien["lieux"]))
    else:
        v.bilan.relever(dict(ancien, date=time.time(), lieux=dict(ancien["lieux"])))
    ancien["lieux"][plus_gros] = [ancien["lieux"][plus_gros][0] - 2 * 10 ** 9, 0]
    js("void lireBilan()")
    verifier("dossier qui a grossi", attendre(lambda: os.path.basename(plus_gros) in (
        js("document.querySelector('#bi-plus').innerText") or ""), 8))
    js("document.querySelector('#bilan').scrollTop = 0")
    time.sleep(3)
    print("textes :", js("['titre', 'detail', 'note', 'chiffres'].map(n => document.querySelector('#bi-' + n).innerText).join(' | ')"))
    capture("15-bilan")
    js("document.querySelector('#bi-apps').scrollIntoView()")
    verifier("icônes du bilan", attendre(lambda: js("document.querySelectorAll('#bi-apps img').length") > 0, 8))
    time.sleep(1)
    capture("16-bilan-applications")

    js("document.querySelector('#t-direct').click()")
    AppHelper.callAfter(b.panneau.fermer)
    print("clavier ou souris récents :", barre.present())
    barre.present = lambda: True
    v.bilan.annonce = lambda: ("Votre semaine en bref", "12 Go de plus sur le disque, python en tête.")
    v.prefs["semaine"], b._annonce_apres = "2000-01", 0
    verifier("bulle du lundi", attendre(b.bulle.ouverte, 8))
    verifier("une seule fois", v.prefs["semaine"], v.bilan.semaine())
    time.sleep(0.6)
    capture("17-lundi")
    AppHelper.callAfter(lambda: b.bulle.n.contentView().hitTest_((20, 20)) and b.bulle._cliquee("bilan"))
    verifier("la bulle ouvre le bilan", attendre(lambda: js("vue") == "bilan", 8))


def annonce_de_version(js):
    """Une version est publiée : bulle, bouton, menu, puis ce qu'elle change."""
    b, present, adresse = v._barre, barre.present, maj.NOUVEAUTES
    AppHelper.callAfter(b.panneau.fermer)
    verifier("panneau fermé", attendre(lambda: not b.panneau.ouvert(), 5))
    barre.present = lambda: True
    print("vraie adresse :", v.maj.chercher(), [n["version"] for n in v.maj.publiees])
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump([{"version": "99.1", "points": ["Un premier changement.", "Un second."]}], f)
    maj.NOUVEAUTES = "file://" + f.name
    v.regler("versions", True)  # comme en réactivant le réglage : lu tout de suite
    bouton = lambda: js("document.querySelector('#maj').textContent")  # noqa: E731
    verifier("bouton coloré", attendre(lambda: bouton() == "Installer la 99.1", 10))
    b._annonce_apres = 0
    verifier("bulle de la version", attendre(b.bulle.ouverte, 8))
    verifier("annoncée une fois", (v.prefs["annoncee"], v.annonce_version()), ("99.1", None))
    time.sleep(0.6)
    capture("21-bulle-version")
    AppHelper.callAfter(b.cocher)
    attendre(lambda: not b.nouvelle.isHidden(), 5)
    verifier("ligne du menu", b.nouvelle.title(), "Installer Vigie 99.1…")
    AppHelper.callAfter(b.bulle._cliquee, "version")
    ouverte = "document.querySelector('#nouveautes').open"
    verifier("la bulle montre ce qui change", attendre(lambda: js(ouverte), 8))
    verifier("deux points", js("document.querySelectorAll('#nouveautes li').length"), 2)
    time.sleep(0.6)
    capture("22-nouveautes")
    js("document.querySelector('#nouveautes button').click()")
    verifier("plus tard ferme", js(ouverte), False)
    AppHelper.callAfter(b.deplier)
    verifier("flèche dans le panneau", attendre(
        lambda: v.widget.evaluate_js("!document.querySelector('#nouvelle').hidden"), 8))
    time.sleep(1)
    capture("23-panneau-version")
    AppHelper.callAfter(b.panneau.fermer)
    v.regler("versions", False)
    verifier("réglage coupé, plus d'annonce", attendre(lambda: bouton() == "Mettre à jour", 8))
    AppHelper.callAfter(b.cocher)
    verifier("menu sans la ligne", attendre(b.nouvelle.isHidden, 5))
    maj.NOUVEAUTES, barre.present = adresse, present
    v.maj.publiees = []
    v.regler("versions", True)


def cocher_et_jeter(js, mode):
    """Lance une recherche de l'onglet Nettoyage et attend son résultat."""
    texte = lambda s: js("document.querySelector(%s).textContent" % json.dumps(s))  # noqa: E731
    js("document.querySelector('#t-nettoyage').click();"
       "document.querySelector('[data-mode=%s]').click();"
       "document.querySelector('#scanner').click()" % mode)
    debut = time.time()
    verifier("recherche finie : " + mode, attendre(
        lambda: not js("document.querySelector('#net-relire').hidden")
        or "nouveau" in texte("#scanner"), 240))
    print("en %.1f s :" % (time.time() - debut), texte("#net-titre"), "/", texte("#net-detail"),
          "/", texte("#scanner"))

    def jeter(nom):
        js("document.querySelector('#scanner').click()")
        verifier("confirmation " + mode, attendre(
            lambda: js("document.querySelector('#confirmer').open"), 8))
        time.sleep(0.6)
        capture(nom)
        js("document.querySelector('#confirmer .principal').click()")
    return jeter


def doublons_et_restes(js):
    maison = os.path.expanduser("~")
    films = os.path.join(maison, "Movies", "Essai Vigie")
    original, copie, clone, ailleurs = (os.path.join(films, n) for n in (
        "plan.mov", "plan copie.mov", "clone.mov", "montage.mov"))
    os.makedirs(films)
    contenu = os.urandom(300 * 10 ** 6)
    for chemin in (original, copie, ailleurs):
        with open(chemin, "wb") as f:
            f.write(contenu)
        time.sleep(0.05)
    subprocess.run(["cp", "-c", original, clone], check=True)
    jeter = cocher_et_jeter(js, "doublons")
    e = v.doublons.etat()
    print("doublons :", [(g["nom"], g["octets"] // 10 ** 6, [
        (c["lieu"], c["nom"], c["coche"], c["fixe"]) for c in g["copies"]]) for g in e["groupes"]][:12],
        e["partages"], "partagés,", e["illisibles"], "illisibles,", e["autres"], "autres")
    verifier("un dossier à nous", len([g for g in e["groupes"] if g["nom"] == "plan.mov"]), 1)
    # Ne toucher qu'aux fichiers de l'essai.
    js("document.querySelectorAll('.doublon').forEach(d => { if (!d.innerText.includes('Essai Vigie'))"
       " d.querySelectorAll('input').forEach(x => { if (x.checked) x.click(); }); })")
    time.sleep(1)
    jeter("18-doublons")
    verifier("copie partie", attendre(lambda: not os.path.exists(copie), 15))
    verifier("les autres restent", all(map(os.path.exists, (original, clone, ailleurs))))
    time.sleep(1.5)
    print("message :", js("document.querySelector('#message').textContent"))
    capture("19-doublons-apres")
    shutil.rmtree(films)

    ident, vieux = "com.essaivigie.Disparue", time.time() - 90 * 86400
    lieux = [os.path.join(maison, "Library", *c.split("/")) for c in (
        "Caches/" + ident, "Application Support/Disparue")]
    for lieu in lieux:
        os.makedirs(lieu)
        with open(os.path.join(lieu, "x"), "wb") as f:
            f.write(contenu[:5 * 10 ** 6])
        os.utime(lieu, (vieux, vieux))
    reglages = os.path.join(maison, "Library", "Preferences", ident + ".plist")
    with open(reglages, "wb") as f:
        plistlib.dump({"essai": True}, f)
    os.utime(reglages, (vieux, vieux))
    jeter = cocher_et_jeter(js, "restes")
    # Tout ce que Vigie proposerait sur ce Mac, pour y chercher des erreurs.
    print("restes :", js("JSON.stringify([...document.querySelectorAll('#restes .elements li')].map("
                         "l => [l.querySelector('small').title, l.querySelector('b').textContent]))"))
    trouves = js("[...document.querySelectorAll('#restes input[data-nom=Disparue]')].map(x => x.checked).join()")
    verifier("cache coché, données non", trouves, "true,false")
    js("document.querySelectorAll('#restes .elements input').forEach("
       "x => { if (x.checked !== (x.dataset.nom === 'Disparue')) x.click(); })")
    time.sleep(1)
    jeter("20-restes")
    verifier("restes partis", attendre(
        lambda: not any(map(os.path.exists, lieux + [reglages])), 15))
    time.sleep(1.5)
    print("message :", js("document.querySelector('#message').textContent"))
    js("document.querySelector('#t-direct').click()")


def tout_verifier(js):
    """Toutes les recherches d'un coup, puis un seul nettoyage, sur nos fichiers seulement."""
    maison = os.path.expanduser("~")
    films = os.path.join(maison, "Movies", "Essai Vigie")
    caches = os.path.join(maison, "Library", "Caches")
    original, copie = (os.path.join(films, n) for n in ("plan.mov", "plan copie.mov"))
    reste, ordinaire = (os.path.join(caches, n) for n in (
        "com.essaivigie.Disparue", "essai-vigie-cache"))
    os.makedirs(films)
    contenu = os.urandom(20 * 10 ** 6)
    for chemin in (original, copie):
        with open(chemin, "wb") as f:
            f.write(contenu)
        time.sleep(0.05)
    for dossier, taille in ((reste, 5), (ordinaire, 3)):
        os.makedirs(dossier)
        with open(os.path.join(dossier, "x"), "wb") as f:
            f.write(contenu[:taille * 10 ** 6])
        os.utime(dossier, (time.time() - 90 * 86400,) * 2)
    reglages = os.path.join(maison, "Library", "Preferences", "com.essaivigie.Disparue.plist")
    with open(reglages, "wb") as f:
        plistlib.dump({"essai": True}, f)
    os.utime(reglages, (time.time() - 90 * 86400,) * 2)

    js("document.querySelector('#t-nettoyage').click();"
       "document.querySelector('[data-mode=tout]').click();"
       "document.querySelector('#scanner').click()")
    debut = time.time()
    verifier("tout est vérifié", attendre(
        lambda: not js("document.querySelector('#net-relire').hidden"), 240))
    print("en %.1f s :" % (time.time() - debut), js(
        "[...document.querySelectorAll('.carte')].map(c => c.innerText.replace(/\\n+/g, ' ')).join(' | ')"
        " + ' => ' + document.querySelector('#net-titre').textContent"))
    noms = lambda cle: js("casesDe('%s').map(c => c.dataset.nom).join('/')" % cle).split("/")  # noqa: E731
    verifier("un reste ne compte qu'une fois", ("com.essaivigie.Disparue" in noms("caches"),
                                                "Disparue" in noms("restes")), (False, True))
    verifier("cache ordinaire trouvé", "essai-vigie-cache" in noms("caches"))
    time.sleep(1)
    capture("24-tout")
    # Ne garder que nos fichiers.
    js("for (const [cle, notre] of [['caches', (c) => c.dataset.nom === 'essai-vigie-cache'],"
       " ['restes', (c) => c.dataset.nom === 'Disparue'],"
       " ['oublies', () => false],"
       " ['doublons', (c) => c.closest('.doublon').textContent.includes('Essai Vigie')]])"
       " for (const c of casesDe(cle)) if (c.checked && !notre(c)) c.click()")
    verifier("nos fichiers seuls", attendre(
        lambda: js("document.querySelector('#scanner').textContent") == "Nettoyer 28 Mo", 5))
    js("document.querySelector('#scanner').click()")
    verifier("un seul accord", attendre(lambda: js("document.querySelector('#confirmer').open"), 8))
    time.sleep(0.6)
    capture("25-tout-confirmer")
    js("document.querySelector('#confirmer .principal').click()")
    verifier("tout est parti", attendre(lambda: not os.path.exists(copie)
                                        and not os.path.exists(reste)
                                        and not os.path.exists(reglages)
                                        and not os.listdir(ordinaire), 20))
    verifier("l'original reste", os.path.exists(original))
    verifier("relu ensuite", attendre(lambda: not js(
        "document.querySelector('#net-titre').textContent").endswith("en cours"), 60))
    print("message :", js("document.querySelector('#message').textContent"))
    time.sleep(1)
    capture("26-tout-apres")
    shutil.rmtree(films)
    os.rmdir(ordinaire)
    js("document.querySelector('#t-direct').click()")


def fichiers_oublies(js):
    """L'horloge de Vigie avance de 400 jours : ce qui est créé ici paraît vieux d'autant."""
    maison, futur = os.path.expanduser("~"), time.time() + 400 * 86400
    film, projet = (os.path.join(maison, "Movies", n) for n in ("Essai Vigie", "Essai projet"))
    vieux, rush = os.path.join(film, "vieux.mov"), os.path.join(projet, "rushes", "a.mov")
    installateur = os.path.join(maison, "Downloads", "essai-vigie.dmg")
    contenu = os.urandom(60 * 10 ** 6)
    for i, chemin in enumerate((vieux, rush, installateur)):
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "wb") as f:
            f.write(contenu + bytes(i + 1))
    subprocess.run(["xattr", "-w", "com.apple.quarantine", "0083;5f000000;Safari;",
                    installateur], check=True)
    montage = os.path.join(projet, "montage.txt")
    with open(montage, "w") as f:
        f.write("en cours")
    os.utime(montage, (futur, futur))
    genres = lambda: {e["nom"]: c["cle"] for c in v.oublies.trier(6)["categories"]  # noqa: E731
                      for e in c["elements"]}
    v.oublies.chercher()
    verifier("rien d'oublié parmi nos fichiers neufs",
             {"vieux.mov", "a.mov", "essai-vigie.dmg"} & set(genres()), set())
    v.oublies._horloge = lambda: time.time() + 400 * 86400
    jeter = cocher_et_jeter(js, "oublies")
    print("oubliés :", js("[...document.querySelectorAll('#oublies .elements li')].map("
                          "l => l.innerText.replace(/\\n+/g, ' ')).join(' | ')")[:1500])
    g = genres()
    verifier("genres", (g.get("vieux.mov"), g.get("a.mov"), g.get("essai-vigie.dmg")),
             ("fichiers", "voisins", "installateurs"))
    js("casesDe('oublies').forEach(c => { const notre ="
       " ['vieux.mov', 'essai-vigie.dmg'].includes(c.dataset.nom);"
       " if (c.checked !== notre) c.click(); })")
    time.sleep(1)
    capture("27-oublies")
    jeter("28-oublies-confirmer")
    verifier("oubliés partis", attendre(
        lambda: not os.path.exists(vieux) and not os.path.exists(installateur), 15))
    verifier("le rush du projet reste", os.path.exists(rush))
    time.sleep(1.5)
    print("message :", js("document.querySelector('#message').textContent"))
    v.oublies._horloge = time.time
    shutil.rmtree(film)
    shutil.rmtree(projet)
    js("document.querySelector('#t-direct').click()")


def caches_montage(js):
    """De faux caches de montage : leurs dossiers doivent renaître vides, les rushes rester."""
    maison = os.path.expanduser("~")
    film = os.path.join(maison, "Movies", "Essai montage")
    cache = os.path.join(film, "CacheClip")
    rush, proxy = os.path.join(film, "rush.mov"), os.path.join(film, "ProxyMedia", "p.mov")
    biblio = os.path.join(film, "Essai.fcpbundle", "Jour 1", "Render Files", "r.mov")
    for chemin in (os.path.join(cache, "projet", "a.dvcc"), rush, proxy, biblio):
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "wb") as f:
            f.write(os.urandom(20 * 10 ** 6))
    trouve = v.montage.chercher()
    e = {x["lieu"]: x for c in trouve["categories"] for x in c["elements"]
         if "Essai montage" in x["lieu"]}
    print("montage :", trouve)
    verifier("cache et proxy trouvés", len([x for c in trouve["categories"]
             for x in c["elements"] if "Essai montage" in x["lieu"]]), 2)
    verifier("un cache tout neuf n'est pas coché", any(x["coche"] for x in e.values()), False)
    verifier("bibliothèque mesurée", [x["nom"] for x in trouve["logiciels"]
             if x["nom"] == "Essai.fcpbundle"], ["Essai.fcpbundle"])
    v.montage._horloge = lambda: time.time() + 400 * 86400
    jeter = cocher_et_jeter(js, "montage")
    js("casesDe('montage').forEach(c => { const notre = c.closest('li').innerText"
       ".includes('Essai montage') && c.closest('li').innerText.includes('cache de rendu');"
       " if (c.checked !== notre) c.click(); })")
    time.sleep(1)
    capture("29-montage")
    jeter("30-montage-confirmer")
    verifier("cache vidé, dossier recréé", attendre(
        lambda: os.path.isdir(cache) and not os.listdir(cache), 15))
    verifier("rush et proxy restent", os.path.exists(rush) and os.path.exists(proxy))
    time.sleep(1.5)
    print("message :", js("document.querySelector('#message').textContent"))
    v.montage._horloge = time.time
    shutil.rmtree(film)
    js("document.querySelector('#t-direct').click()")


def disque_externe(js):
    """Une image disque, présentée comme un disque USB : analyse, éjection refusée puis faite."""
    dossier = tempfile.mkdtemp()
    image, nom = os.path.join(dossier, "essai.dmg"), "Essai Vigie"
    volume = os.path.join(disques.VOLUMES, nom)
    for ligne in (["create", "-size", "300m", "-fs", "APFS", "-volname", nom, image],
                  ["attach", "-nobrowse", image]):
        subprocess.run(["hdiutil"] + ligne, check=True, timeout=90)
    cache = os.path.join(volume, "Film", "CacheClip")
    for chemin in (os.path.join(cache, "a.dvcc"), os.path.join(volume, "Film", "rush.mov")):
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "wb") as f:
            f.write(os.urandom(40 * 10 ** 6))
    vrai, gros = disques.interpreter, nettoyage.GROS_FICHIER
    verifier("une image disque n'est pas un disque externe", disques.lire_fiche(volume), None)
    disques.interpreter = lambda infos, *a: vrai(
        dict(infos, BusProtocol="USB", Internal=False), *a)
    nettoyage.GROS_FICHIER = 20 * 10 ** 6
    print("montés :", disques.montes())
    print("fiche :", disques.lire_fiche(volume))
    v.disques._fiches.clear()
    ident = attendre(lambda: next((d["id"] for d in v.disques.lister() if d["nom"] == nom), None))
    verifier("disque vu", bool(ident))
    js("document.querySelector('#t-stockage').click()")
    time.sleep(1.5)
    js("choisirDisque('%s'); document.querySelector('#ex-analyser').click()" % ident)
    attendre(lambda: v.disques.etat()["etat"] not in ("vide", "en_cours"), 60)
    e = v.disques.etat()
    print("analyse :", e)
    verifier("dossiers et fichiers", ([d["nom"] for d in e.get("dossiers", ())],
             sorted(f["nom"] for f in e.get("fichiers", ()))), (["Film"], ["a.dvcc", "rush.mov"]))
    time.sleep(1.5)
    capture("31-disque-externe")
    js("window.pywebview.api.choisir_disque('%s', true)" % ident)
    verifier("disque retenu pour la suite", attendre(lambda: v.prefs["montage"], 5))
    trouve = v.montage.chercher(v.disques.pour_montage(v.prefs["montage"]))
    ids = [x["id"] for c in trouve["categories"] for x in c["elements"]
           if x["lieu"] == nom + "/Film"]
    verifier("cache trouvé sur le disque", len(ids), 1)
    print("jeté :", v.montage.jeter(ids))
    verifier("cache du disque vidé", os.path.isdir(cache) and not os.listdir(cache))
    verifier("corbeille du disque lue", bool(v.disques.corbeilles()) and all(
        os.path.isdir(c) for c in v.disques.corbeilles()))
    lecteur = subprocess.Popen(["tail", "-f", os.path.join(volume, "Film", "rush.mov")],
                               stdout=subprocess.DEVNULL)
    for _ in range(6):  # macOS peut aussi retenir le disque, le temps de l'indexer
        time.sleep(2)
        r = v.disques.ejecter(ident)
        print("retenu :", r)
        if r["ok"] or r["court"] == "Utilisé par tail":
            break
    verifier("éjection refusée, logiciel nommé", (r["ok"], r["court"]), (False, "Utilisé par tail"))
    lecteur.kill()
    lecteur.wait()
    r = {}
    for _ in range(5):  # macOS peut indexer le disque pendant quelques secondes
        r = v.disques.ejecter(ident)
        print("éjecté :", r)
        if r["ok"]:
            break
        time.sleep(4)
    verifier("disque éjecté", r["ok"] and not os.path.ismount(volume))
    verifier("retour à ce Mac", attendre(lambda: js("choisi === null"), 10))
    disques.interpreter, nettoyage.GROS_FICHIER = vrai, gros
    if os.path.ismount(volume):
        subprocess.run(["hdiutil", "detach", "-force", volume], timeout=60)
    shutil.rmtree(dossier)
    js("document.querySelector('#t-direct').click()")


def pourquoi_ca_rame(js):
    """Tous les cœurs occupés une minute : Vigie doit nommer Python, ou avouer ne pas savoir."""
    calcul = [subprocess.Popen([sys.executable, "-c", "while True: pass"])
              for _ in range(os.cpu_count() or 1)]
    debut = time.time() // 60
    try:
        trouve = attendre(lambda: [r for r in v.causes.ralentissements()
                                   if r["fin"] >= debut and r["secondes"] >= 40], 100)
    finally:
        for p in calcul:
            p.kill()
            p.wait()
    print("ralentissements :", v.causes.ralentissements())
    verifier("ralentissement vu", bool(trouve))
    verifier("Python nommé", "python" in (trouve[-1]["nom"] or "").lower() if trouve else None)
    js("journeeLue = -1e9; document.querySelector('.vers-pourquoi').click()")
    attendre(lambda: js("jourVu() && !!journee.ralentissements.length"), 8)
    js("choisirMoment(journee.ralentissements.at(-1).pic)")
    time.sleep(3)
    print("page :", js("['titre', 'detail', 'quand', 'phrase', 'apps', 'memoires', 'liste']"
                       ".map(n => document.querySelector('#pq-' + n).innerText).join(' | ')"))
    capture("32-pourquoi")
    js("document.querySelector('#t-direct').click()")
    v.epingler(True)
    attendre(lambda: not v.widget.evaluate_js("document.hidden"), 5)
    v.widget.evaluate_js("choisir('cpu'); etendre(60)")
    # Un point par minute : en version courte, Vigie ne tourne que depuis deux minutes.
    verifier("applications d'une heure", attendre(lambda: v.widget.evaluate_js(
        "(passe?.applications ?? []).filter(Boolean).length"), 8))
    v.epingler(False)
    v.pont_essai = app.Pont(v)
    v.pont_essai.ouvrir_moment(int(time.time()) - 120)
    verifier("le panneau ouvre le moment", attendre(
        lambda: js("vue === 'bilan' && epoque === 'jour' && choisie !== null"), 8))
    js("document.querySelector('#t-direct').click()")


def ce_qui_vide_la_batterie(js):
    """Le Mac d'essai n'a pas de batterie : on lui en prête une, qui se vide pour de vrai."""
    debut = time.time()
    lus = mesures.lire_impacts(mesures.commande(
        "top", "-l", "2", "-s", "3", "-F", "-R", "-stats", "pid,power",
        delai=40).decode("utf-8", "replace"))
    print("top : %d processus en %.1f s, impacts %s" % (
        len(lus), time.time() - debut, sorted(lus.values())[-5:]))
    verifier("impacts énergétiques", len(lus) > 50 and max(lus.values()) > 0)
    lire, charge = v.collecteur._batterie, [80.0]

    def batterie():
        charge[0] -= .05
        return {"pourcentage": round(charge[0]), "secteur": False, "minutes": 200, "watts": -9.0,
                "cycles": 87, "temperature": 30.5}
    with v.energie._verrou:  # oublier la batterie prêtée plus haut
        v.energie._minutes.clear()
        v.energie._departs.clear()
        v.energie._seance = v.energie._cours = v.energie._lecture = None
    v.collecteur._impacts_apres = 0
    calcul = subprocess.Popen([sys.executable, "-c", "while True: pass"])
    v.collecteur._batterie = batterie
    try:
        lecture = attendre(lambda: v.energie._lecture, 60)
        print("lecture :", lecture and sorted(
            ((n, round(x, 1)) for n, x in lecture[1].items() if n), key=lambda a: -a[1])[:8])
        verifier("applications reconnues", bool(lecture) and sum(
            1 for n in lecture[1] if n) > 10)
        verifier("batterie entamée", attendre(
            lambda: (v.energie.decharges()["vue"] or {}).get("utilise", 0) >= 4, 100))
    finally:
        calcul.kill()
        calcul.wait()
    vue = v.energie.decharges()["vue"]
    print("décharge :", {c: x for c, x in vue.items() if c not in ("points", "noms")})
    print("en direct :", v.energie.en_ce_moment())
    verifier("Python consomme", "python" in " ".join(
        p["nom"].lower() for p in vue["parts"] if p["nom"]))
    js("document.querySelector('#t-direct').click(); montrerBac('batterie')")
    time.sleep(3)
    capture("33-batterie-direct")
    js("document.querySelector('#vers-batterie').click()")
    verifier("page de la batterie", attendre(
        lambda: js("document.querySelectorAll('#en-parts li').length") >= 2, 8))
    time.sleep(3)
    print("page :", js("['titre', 'detail', 'quand', 'phrase', 'parts']"
                       ".map(n => document.querySelector('#en-' + n).innerText).join(' | ')"))
    capture("34-batterie")
    v.collecteur._batterie = lire
    attendre(lambda: not v.collecteur.instantane()["batterie"], 5)
    js("document.querySelector('#t-direct').click()")


def prevenir_a_la_fin(js):
    """Un script lance deux commandes de suite, et TextEdit se ferme : deux fins, une bulle."""
    b, present = v._barre, barre.present
    barre.present = lambda: False  # personne devant l'écran
    eveil = lambda: "Vigie attend" in subprocess.run(  # noqa: E731
        ["pmset", "-g", "assertions"], capture_output=True, text=True).stdout
    verifier("rien ne retient la veille", eveil(), False)
    subprocess.run(["open", "-g", "-a", "TextEdit"], check=True)
    script = subprocess.Popen([sys.executable, "-c", (
        "import subprocess, time\n"
        "for pause in (30, 0):\n"
        "    p = subprocess.Popen(['yes'], stdout=subprocess.DEVNULL)\n"
        "    time.sleep(28); p.kill(); p.wait(); time.sleep(pause)")])
    try:
        js("document.querySelector('#t-direct').click(); montrerBac('cpu')")
        la_ligne = ("[...document.querySelectorAll('#procs-cpu li')]"
                    ".find(l => l.querySelector('span').textContent === 'yes')")
        verifier("la commande est listée", attendre(lambda: js("!!" + la_ligne), 12))
        js(la_ligne + ".querySelector('.cloche').click()")
        verifier("TextEdit suivi", attendre(lambda: v.suivi.suivre("TextEdit"), 15))
        verifier("la commande est suivie", attendre(
            lambda: js("document.querySelector('#suivis-liste').innerText.includes('yes')"), 5))
        verifier("le Mac reste éveillé", attendre(eveil, 12))
        print("suivi :", v.suivi.etat())
        capture("35-suivi")
        v.regler("eveil", False)
        verifier("réglage coupé", attendre(lambda: not eveil(), 5))
        v.regler("eveil", True)
        verifier("script reconnu", bool(v.suivi._taches["yes"]._parents))
        verifier("la première commande s'arrête", attendre(
            lambda: v.suivi._taches["yes"].cpu == 0, 40))
        subprocess.run(["pkill", "-x", "TextEdit"])
        verifier("bulle de TextEdit", attendre(b.bulle.ouverte, 25))
        verifier("seule", [f["nom"] for f in b._annoncees], ["TextEdit"])
        time.sleep(.6)
        capture("36-bulle-fermee")
        script.wait(90)
        verifier("le script a fini", attendre(lambda: len(b._annoncees) == 2, 40))
    finally:
        script.kill()
        script.wait()
    print("fins :", v.suivi.etat()["finies"])
    verifier("le Mac peut dormir", attendre(lambda: not eveil(), 5))
    time.sleep(12)
    verifier("la bulle attend", b.bulle.ouverte())
    capture("37-bulle-deux-fins")
    AppHelper.callAfter(b.bulle.n.contentView().hitTest_((60, 20)).mouseUp_, None)
    verifier("le panneau montre la fin", attendre(lambda: "yes a terminé" in (
        v.widget.evaluate_js("document.querySelector('#detail').innerText") or ""), 8))
    time.sleep(1)
    capture("38-panneau-fin")
    AppHelper.callAfter(b.panneau.fermer)
    attendre(lambda: not b.panneau.ouvert(), 5)
    AppHelper.callAfter(lambda: b.bulle.montrer(
        b.element.button(), "fin", "Essai", "", "fin", attendre=v.suivi.vues))
    time.sleep(11)
    verifier("toujours là", b.bulle.ouverte())
    barre.present = lambda: True
    verifier("partie une fois vue", attendre(lambda: not b.bulle.ouverte(), 15))
    barre.present = present


def tous_les_onglets(js):
    """Des applications apparaissent pendant qu'un autre onglet est ouvert (vu sur un vrai Mac)."""
    for onglet in ("stockage", "nettoyage", "machine", "bilan"):
        js("document.querySelector('#t-%s').click()" % onglet)
        time.sleep(1.5)
        js("relief.definirGroupes(0, [{id: '%s', part: .1, nom: '', valeur: ''}]);"
           "relief.definirGroupes(1, [{id: '%s', part: .1, nom: '', valeur: ''}])" % (onglet, onglet))
    js("document.querySelector('#t-direct').click()")
    time.sleep(2)
    verifier("relief intact", js("!relief.gl || relief.socles.every(s => s.h0.every(Number.isFinite))"
                                 " && relief.groupes.every(g => Number.isFinite(g.x + g.y))"))


def desinstallation(js):
    maison, ident = os.path.expanduser("~"), "fr.essai.jetable"
    dossier = os.path.join(maison, "Applications", "Essai Jetable.app")
    lieux = {n: os.path.join(maison, "Library", *n.split("/")) for n in (
        "Caches/" + ident, "Application Support/Essai Jetable")}
    os.makedirs(os.path.join(dossier, "Contents", "MacOS"), exist_ok=True)
    with open(os.path.join(dossier, "Contents", "Info.plist"), "wb") as f:
        plistlib.dump({"CFBundleIdentifier": ident, "CFBundleShortVersionString": "2.0",
                       "CFBundlePackageType": "APPL"}, f)
    for lieu in lieux.values():
        os.makedirs(lieu, exist_ok=True)
        with open(os.path.join(lieu, "x"), "wb") as f:
            f.write(os.urandom(300000))
    debut = time.time()
    js("document.querySelector('#t-applications').click()")
    verifier("applications mesurées", attendre(
        lambda: v.applications.etat()["etat"] == "fini", 300))  # lent sur le Mac Intel
    apps = v.applications.etat()["apps"]
    print("applications en %d s :" % (time.time() - debut),
          [(a["nom"], a["version"], round((a["octets"] or 0) / 1e6), a["ouverte"]) for a in apps])
    noms = {a["nom"]: a["id"] for a in apps}
    verifier("application de l'essai listée", "Essai Jetable" in noms)
    verifier("ni Vigie ni Safari", not {"Vigie", "Safari"} & set(noms))
    verifier("page remplie", attendre(lambda: js("document.querySelectorAll('#ap-liste li').length") == len(apps), 5))
    verifier("icônes lues", attendre(lambda: js("document.querySelectorAll('#ap-liste img').length") > 0, 8))
    time.sleep(3)
    capture("13-applications")

    js("void desinstaller('%s')" % noms["Essai Jetable"])
    verifier("confirmation demandée", attendre(lambda: js("document.querySelector('#confirmer').open"), 8))
    verifier("données non cochées", js("[...document.querySelectorAll('#confirmer input')].map(c => c.checked).join()"), "true,false")
    verifier("rien ne bouge avant", os.path.isdir(dossier))
    time.sleep(0.6)
    capture("14-desinstaller")
    js("document.querySelector('#confirmer .principal').click()")
    verifier("application partie", attendre(lambda: not os.path.exists(dossier), 15))
    verifier("cache parti", attendre(lambda: not os.path.exists(lieux["Caches/" + ident]), 5))
    verifier("données gardées", os.path.exists(lieux["Application Support/Essai Jetable"]))
    time.sleep(1)
    print("message :", js("document.querySelector('#message').textContent"))
    shutil.rmtree(lieux["Application Support/Essai Jetable"])

    # Une vraie application signée, sur ces Mac jetables seulement.
    vraies = [n for n in ("Firefox", "Google Chrome", "Microsoft Edge") if n in noms]
    if os.environ.get("CI") and vraies:
        chemin = v.applications.dossier(noms[vraies[0]])
        infos = os.stat(chemin)
        debut = time.time()
        r = v.applications.desinstaller(noms[vraies[0]], True, False)
        print("vraie application :", vraies[0], "propriétaire", infos.st_uid, "moi", os.getuid(),
              "en %.1f s" % (time.time() - debut), r)
        verifier("vraie application à la corbeille", r["ok"] and not os.path.exists(chemin))
    js("document.querySelector('#t-direct').click()")


def allure(js):
    """Photos de la fenêtre, du panneau et de l'icône, en sombre puis en clair."""
    bouton, w = v._barre.element.button(), v.widget.native
    AppHelper.callAfter(AppKit.NSApp.activateIgnoringOtherApps_, True)
    time.sleep(6)
    capture("40-fenetre")
    js("document.querySelector('.bac[data-cle=cpu] .prise').click()")
    verifier("un relief s'ouvre", attendre(lambda: js("ouvert") == "cpu", 5))
    time.sleep(3)
    capture("41-processeur")
    for onglet in ("stockage", "nettoyage", "machine"):
        js("document.querySelector('#t-%s').click()" % onglet)
        time.sleep(3)
        capture("42-" + onglet)
    js("document.querySelector('#t-direct').click()")
    vraie_souris(bouton, w)
    time.sleep(1)  # un clic qui suit de près une fermeture ne rouvre pas le panneau
    for apparence in ("Aqua", "DarkAqua"):
        AppHelper.callAfter(AppKit.NSApp.setAppearance_, AppKit.NSAppearance.appearanceNamed_(
            "NSAppearanceName" + apparence))
        if not w.isVisible():
            AppHelper.callAfter(bouton.performClick_, None)
        verifier("panneau ouvert", attendre(w.isVisible, 5))
        time.sleep(4)
        capture("43-panneau-" + apparence)
    print("erreurs du panneau :", v.widget.evaluate_js("JSON.stringify(erreurs)"))
    AppHelper.callAfter(v._barre.panneau.fermer)
    attendre(lambda: not w.isVisible(), 5)


def essai_court():
    """Seulement ce qui vient de changer : les minutes de Mac sont comptées."""
    js = v.principale.evaluate_js
    verifier("mesures reçues", attendre(lambda: v.collecteur.instantane()))
    verifier("interface vivante", attendre(lambda: "%" in (
        js("document.querySelector('#cpu-total').textContent") or "")))
    for f in (allure, prevenir_a_la_fin):
        try:
            f(js)
        except Exception:
            traceback.print_exc()
            rates.append("exception dans " + f.__name__)
    print("erreurs de la fenêtre :", js("JSON.stringify(erreurs)"))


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
    verifier("applications actives", len(m["applications"]["cpu"]), 8)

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
    print("erreurs du panneau :", dans("JSON.stringify(erreurs)"), "carte graphique :", dans("!!relief.gl"))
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

    print("carte graphique utilisée :", js("!!relief.gl"))
    dans("pywebview.api.ouvrir('cpu')")
    verifier("le panneau ouvre le détail", attendre(lambda: js("ouvert") == "cpu", 5))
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
    vraie_souris(bouton, w)
    nouveautes(bouton, w)
    batterie_simulee(bouton, w)
    annonce_de_version(js)
    desinstallation(js)
    doublons_et_restes(js)
    tout_verifier(js)
    fichiers_oublies(js)
    caches_montage(js)
    disque_externe(js)
    pourquoi_ca_rame(js)
    prevenir_a_la_fin(js)
    ce_qui_vide_la_batterie(js)
    tous_les_onglets(js)
    print("erreurs de la fenêtre :", js("JSON.stringify(erreurs)"))

    couts()
    if os.environ.get("SANS_ANALYSE"):
        return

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
    bilan_semaine(js, bouton)


def fil():
    try:
        essai_court() if os.environ.get("ESSAI") == "court" else essai()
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
