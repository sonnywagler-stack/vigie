"""Lancer avec : python3 -m unittest discover tests"""

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vigie import (VERSION, applications, bilan, causes, doublons, energie, maj, mesures, nettoyage,  # noqa: E402
                   disques, montage, oublies, restes, suivi)

VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               10000.
Pages active:                            300000.
Pages wired down:                        100000.
Pages purgeable:                          20000.
"Translation faults":                 987654321.
File-backed pages:                       150000.
Anonymous pages:                         320000.
Pages occupied by compressor:             50000.
"""


def octets(chemin, taille, age_jours=0):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "wb") as f:
        f.write(os.urandom(taille))
    date = time.time() - age_jours * 86400
    os.utime(chemin, (date, date))


class Lecture(unittest.TestCase):
    def test_vm_stat(self):
        r = mesures.lire_vm_stat(VM_STAT)
        self.assertEqual(r["app"], 300000 * 16384)
        self.assertEqual(r["utilisee"], 450000 * 16384)
        self.assertEqual(r["cache"], 170000 * 16384)
        self.assertIsNone(mesures.lire_vm_stat(""))

    def test_batterie_en_decharge(self):
        brut = plistlib.dumps([{"CycleCount": 87, "Temperature": 3050, "Voltage": 12000,
                                "InstantAmperage": 2 ** 64 - 1000}])
        r = mesures.lire_batterie(brut)
        self.assertEqual(r, {"cycles": 87, "temperature": 30.5, "watts": -12.0})
        self.assertEqual(mesures.lire_batterie(b""), {})

    def test_gpu(self):
        brut = plistlib.dumps([{"PerformanceStatistics": {"Device Utilization %": 37}}])
        self.assertEqual(mesures.lire_gpu(brut), 37)
        self.assertIsNone(mesures.lire_gpu(b"pas un plist"))

    def test_ps_garde_les_noms_avec_espaces(self):
        r = mesures.lire_ps("  PID  %CPU    RSS COMM\n 12  3.5 2048 Google Chrome Helper\n"
                            " 13 40.0 1024 python3\n 14 99.0 10 ps\n")
        self.assertEqual([p["nom"] for p in r["cpu"]], ["python3", "Google Chrome Helper"])
        self.assertEqual(r["memoire"][0]["memoire"], 2048 * 1024)

    def test_regroupe_les_processus_d_une_application(self):
        chrome = "/Applications/Google Chrome.app/Contents/"
        chemins = {1: chrome + "MacOS/Google Chrome", 2: chrome + "Frameworks/X.framework/"
                   "Helpers/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper", 3: ""}
        procs = mesures.lire_processus(
            "PID %CPU RSS COMM\n1 5.0 1000 Google Chrome\n2 7.5 3000 Google Chrome Helper\n"
            "3 9.0 500 WindowServer\n")
        apps, dossiers = mesures.regrouper(
            procs, lambda p: mesures.application(chemins[p["pid"]], p["nom"]))
        premiers = mesures.gourmands(apps, 3)["cpu"]
        self.assertEqual([(a["nom"], a["cpu"]) for a in premiers],
                         [("Google Chrome", 12.5), ("Affichage de macOS", 9.0)])
        self.assertEqual(premiers[0]["memoire"], 4000 * 1024)
        self.assertEqual(dossiers, {"Google Chrome": "/Applications/Google Chrome.app"})

    def test_noms_techniques_raccourcis(self):
        self.assertEqual(mesures.application("", "com.apple.audio.SandboxHelper")[0],
                         "SandboxHelper")
        self.assertEqual(mesures.application("/usr/bin/x", "com.apple.WebKit.GPU")[0], "Pages web")
        self.assertEqual(mesures.application(None, "python3.11")[0], "python3.11")
        xcode = "/Applications/Xcode_26.6.app"
        python = (xcode + "/Contents/Developer/Library/Frameworks/Python3.framework/Versions/3.9"
                  "/Resources/Python.app")
        self.assertEqual(mesures.application(python + "/Contents/MacOS/Python", "Python"),
                         ("Python", python))
        self.assertEqual(mesures.application(xcode + "/Contents/MacOS/Xcode", "Xcode"),
                         ("Xcode_26.6", xcode))

    def test_debits_par_application(self):
        """Les deux formats de nettop, avec ou sans colonne d'heure."""
        avant = mesures.lire_nettop(",bytes_in,bytes_out,\nGoogle Chrome H.41,1000,50,\n"
                                    "Spotify.7,0,0,\nlaunchd.1,5,5,\n")
        apres = mesures.lire_nettop("time,,bytes_in,bytes_out,\n12:00:01.123456,Google Chrome H"
                                    ".41,401000,20050,\n12:00:01.123456,Spotify.7,6000,0,\n"
                                    "12:00:01.123456,launchd.1,5,5,\n")
        self.assertEqual(avant[41], (1000, 50))
        self.assertEqual(mesures.debits_par_application(
            avant, apres, 2, {41: "Google Chrome", 7: "Spotify", 1: "launchd"}),
            [{"nom": "Google Chrome", "recu": 200000, "envoye": 10000},
             {"nom": "Spotify", "recu": 3000, "envoye": 0}])

    def test_batterie_des_accessoires(self):
        brut = json.dumps({"SPBluetoothDataType": [{"device_connected": [
            {"AirPods Pro": {"device_batteryLevelCase": "10%", "device_batteryLevelLeft": "90%",
                             "device_batteryLevelRight": "70%"}},
            {"Magic Mouse": {"device_batteryLevelMain": "55%"}},
            {"Enceinte": {"device_minorType": "Speaker"}}]}]})
        self.assertEqual(mesures.lire_accessoires(brut), [
            {"nom": "AirPods Pro", "pourcentage": 70}, {"nom": "Magic Mouse", "pourcentage": 55}])
        self.assertEqual(mesures.lire_accessoires(b""), [])

    def test_liaison(self):
        ports = ("\nHardware Port: Ethernet Adapter (en4)\nDevice: en4\nEthernet Address: x\n"
                 "\nHardware Port: Wi-Fi\nDevice: en0\nEthernet Address: y\n")
        self.assertEqual(mesures.lire_liaison("  interface: en0\n", ports), ("en0", "Wi-Fi"))
        self.assertEqual(mesures.lire_liaison("  interface: utun4\n", ports), ("utun4", "VPN"))
        self.assertEqual(mesures.lire_liaison("route: not in table", ports), (None, None))

    def test_niveau_du_reseau(self):
        self.assertEqual([round(mesures.niveau_debit(v)) for v in (0, 900, 1e4, 1e6, 1e8, 1e9)],
                         [0, 0, 20, 60, 100, 100])

    def test_chiffre_a_cote_de_l_icone(self):
        m = {"disque": {"disponible": 131e9}, "reseau": {"recu": 1.84e6},
             "niveaux": {"cpu": 15.6, "batterie": None}}
        self.assertEqual([mesures.chiffre(m, c) for c in ("cpu", "disque", "net", "batterie", None)],
                         ["15\u202f%", "131 Go", "↓ 1,8 Mo/s", None, None])
        m["reseau"]["recu"] = 400
        self.assertEqual(mesures.chiffre(m, "net"), "↓ 0 Ko/s")

    def test_journal_d_une_journee(self):
        with tempfile.TemporaryDirectory() as d:
            heure = [1_000_000 * 60.0]
            fichier = os.path.join(d, "sous", "historique.json")
            j = mesures.Journal(fichier, lambda: heure[0])
            for cpu in (10, 30):
                j.ajouter({"cpu": cpu, "ram": 50})
            heure[0] += 60
            j.ajouter({"cpu": 40})
            heure[0] += 180  # le Mac a dormi deux minutes
            j.ajouter({"cpu": 60})
            s = j.serie(["cpu", "ram"], 5)
            self.assertEqual(s["valeurs"]["cpu"], [20, 40, None, None, 60])
            self.assertEqual(s["valeurs"]["ram"], [50, None, None, None, None])
            self.assertEqual((s["debut"], s["pas"]), (1_000_000 * 60, 60))
            jour = j.serie(["cpu"], 1440)
            self.assertEqual((len(jour["valeurs"]["cpu"]), jour["valeurs"]["cpu"][-1]), (288, 40))
            j.enregistrer()
            # Relu à l'ouverture suivante, puis oublié après 24 heures.
            j = mesures.Journal(fichier, lambda: heure[0])
            self.assertEqual(j.serie(["cpu"], 5)["valeurs"]["cpu"][:2], [20, 40])
            heure[0] += 86400
            for _ in range(2):
                j.ajouter({"cpu": 1})
                heure[0] += 60
            self.assertEqual(len(j._minutes), 1)
            with open(fichier, "w") as f:
                f.write("{abîmé")
            self.assertEqual(mesures.Journal(fichier).serie(["cpu"], 5)["valeurs"]["cpu"],
                             [None] * 5)

    def test_veilleur_previent_sans_insister(self):
        v, grave, moyen = mesures.Veilleur(), {"ram": ("critique", "", "")}, {
            "batterie": ("attention", "", "")}
        self.assertEqual(v.examiner(grave, 10_000), "ram")
        self.assertIsNone(v.examiner(grave, 10_001))
        self.assertIsNone(v.examiner({}, 10_002))
        self.assertIsNone(v.examiner(grave, 10_003))       # revenu trop vite
        v.examiner({}, 12_000)
        self.assertEqual(v.examiner(grave, 12_001), "ram")
        self.assertEqual(v.examiner(moyen, 12_002), "batterie")
        pire = {"batterie": ("critique", "", "")}
        self.assertEqual(v.examiner(pire, 12_003), "batterie")  # s'aggrave : on prévient
        self.assertIsNone(v.examiner(pire, 12_004))

    def test_urgences(self):
        m = {"ram": {"pression": "elevee"}, "thermique": 0, "historique": {"cpu": [95] * 60},
             "disque": {"disponible": 40e9, "total": 1000e9},
             "batterie": {"secteur": False, "pourcentage": 12, "minutes": 25},
             "applications": {"cpu": [{"nom": "Figma"}], "memoire": []}}
        self.assertEqual(mesures.urgences(m), {
            "disque": ("critique", "Stockage presque plein", "Il reste 40 Go."),
            "batterie": ("attention", "Batterie faible", "Il reste 12 %, soit 25 min.")})
        m["historique"]["cpu"] = [95] * 120
        self.assertEqual(mesures.urgences(m)["cpu"][2], "Figma est l'application la plus active.")

    def test_alertes_par_reservoir(self):
        m = {"ram": {"pression": "elevee"}, "disque": {"disponible": 4, "total": 100},
             "thermique": 0, "historique": {"cpu": [95.0] * 20}}
        self.assertEqual(mesures.alertes(m),
                         {"cpu": "attention", "ram": "attention", "disque": "critique",
                          "batterie": None, "net": None})
        m = {"ram": {"pression": "normale"}, "disque": {"disponible": 40, "total": 100},
             "thermique": None, "historique": {"cpu": [95.0] * 3}}
        self.assertEqual(set(mesures.alertes(m).values()), {None})

    def test_profil_absent(self):
        self.assertEqual(mesures.lire_profil(b""), {})
        self.assertIsNone(mesures.lire_profil(b"{}")["puce"])

    def test_mesure_complete(self):
        c = mesures.Collecteur()
        c.mesurer()
        m = c.mesurer()
        self.assertGreater(m["ram"]["total"], 0)
        self.assertTrue(0 < m["disque"]["pourcentage"] <= 100)
        self.assertIn(m["verdict"]["niveau"], ("bon", "attention", "critique"))


class Nettoyage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.maison = os.path.realpath(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.e = nettoyage.Entretien(
            self.maison, os.path.join(self.maison, "Applications"))

    def chemin(self, *p):
        return os.path.join(self.maison, *p)

    def scanner(self):
        r = self.e.scanner()
        return r, {x["nom"]: x["id"] for c in r["categories"] for x in c["elements"]}

    def test_supprime_seulement_ce_qui_est_choisi(self):
        octets(self.chemin("Library/Caches/AppA/x"), 300000)
        octets(self.chemin("Library/Caches/AppB/x"), 300000)
        octets(self.chemin("Library/Caches/com.apple.Safari/x"), 300000)
        octets(self.chemin("Documents/important.txt"), 300000)
        _, ids = self.scanner()
        self.assertEqual(set(ids), {"AppA", "AppB"})
        r = self.e.nettoyer([ids["AppA"], "c999", "/etc/passwd"])
        self.assertGreaterEqual(r["libere"], 300000)
        self.assertEqual(os.listdir(self.chemin("Library/Caches/AppA")), [])
        for reste in ("Library/Caches/AppB/x", "Library/Caches/com.apple.Safari/x",
                      "Documents/important.txt"):
            self.assertTrue(os.path.exists(self.chemin(reste)), reste)

    def test_ne_suit_pas_les_liens(self):
        octets(self.chemin("Documents/photos/a.jpg"), 300000)
        octets(self.chemin("Library/Caches/AppA/x"), 300000)
        os.symlink(self.chemin("Documents/photos"), self.chemin("Library/Caches/AppA/lien"))
        os.symlink(self.chemin("Documents"), self.chemin("Library/Caches/Piege"))
        _, ids = self.scanner()
        self.assertNotIn("Piege", ids)
        self.e.nettoyer(ids.values())
        self.assertTrue(os.path.exists(self.chemin("Documents/photos/a.jpg")))

    def test_cible_remplacee_par_un_lien_apres_le_scan(self):
        octets(self.chemin("Library/Caches/AppA/x"), 300000)
        octets(self.chemin("Documents/a"), 300000)
        _, ids = self.scanner()
        os.rename(self.chemin("Library/Caches/AppA"), self.chemin("ailleurs"))
        os.symlink(self.chemin("Documents"), self.chemin("Library/Caches/AppA"))
        self.assertEqual(self.e.nettoyer([ids["AppA"]])["echecs"], 1)
        self.assertTrue(os.path.exists(self.chemin("Documents/a")))

    def test_garde_les_journaux_recents(self):
        octets(self.chemin("Library/Logs/App/vieux.log"), 300000, age_jours=30)
        octets(self.chemin("Library/Logs/App/neuf.log"), 300000)
        _, ids = self.scanner()
        self.e.nettoyer([ids["App"]])
        self.assertEqual(os.listdir(self.chemin("Library/Logs/App")), ["neuf.log"])

    def test_app_ouverte_laissee_de_cote(self):
        octets(self.chemin("Library/Caches/Google/x"), 300000)
        with mock.patch.object(nettoyage, "applications_ouvertes", return_value={"google"}):
            r, ids = self.scanner()
        self.assertEqual((ids, r["ignores"]), ({}, ["Google"]))

    def test_app_ouverte_apres_le_scan(self):
        octets(self.chemin("Library/Caches/Google/x"), 300000)
        _, ids = self.scanner()
        with mock.patch.object(nettoyage, "applications_ouvertes", return_value={"google"}):
            self.assertEqual(self.e.nettoyer(ids.values())["echecs"], 1)
        self.assertTrue(os.path.exists(self.chemin("Library/Caches/Google/x")))

    def test_gros_fichiers_sans_ouvrir_les_phototheques(self):
        octets(self.chemin("Movies/film.mov"), 400000)
        octets(self.chemin("Pictures/P.photoslibrary/originals/b.mov"), 400000)
        octets(self.chemin("Documents/.git/pack"), 400000)
        with mock.patch.object(nettoyage, "GROS_FICHIER", 200000):
            self.e.analyser(10 ** 12)
            while self.e.etat_analyse()["etat"] == "en_cours":
                time.sleep(0.02)
        r = self.e.etat_analyse()
        self.assertEqual(r["etat"], "fini", r)
        self.assertEqual([f["nom"] for f in r["fichiers"]], ["film.mov"])
        images = next(d for d in r["dossiers"] if d["nom"] == "Images")
        self.assertGreaterEqual(images["octets"], 400000)


    def analyser(self):
        self.e.analyser(10 ** 12)
        while self.e.etat_analyse()["etat"] == "en_cours":
            time.sleep(0.01)
        return self.e.etat_analyse()

    def test_dossier_qui_casse_en_cours_de_lecture(self):
        """Un iPhone relié à Xcode ouvre ses dossiers, puis refuse de les lire."""
        octets(self.chemin("Library", "avant", "a"), 50000)
        octets(self.chemin("Library", "telephone", "b"), 50000)
        octets(self.chemin("Library", "zapres", "c"), 50000)
        ouvrir = os.scandir

        class Casse:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def __iter__(self):
                raise OSError(22, "Invalid argument")

        with mock.patch.object(os, "scandir", lambda d: (
                Casse() if str(d).endswith("telephone") else ouvrir(d))):
            r = self.analyser()
        self.assertEqual(r["etat"], "fini", r)
        self.assertEqual(r["illisibles"], 1)
        self.assertGreaterEqual(r["dossiers"][0]["octets"], 100000)

    @unittest.skipUnless(sys.platform == "darwin", "demande une image disque")
    def test_ignore_un_autre_volume(self):
        """Ce qui est monté dans un dossier n'occupe pas le disque du Mac."""
        point = self.chemin("Library", "appareil")
        os.makedirs(point)
        octets(self.chemin("Library", "a"), 50000)
        image = self.chemin("image.dmg")
        subprocess.run(["hdiutil", "create", "-quiet", "-size", "20m", "-fs", "HFS+",
                        "-volname", "Essai", image], check=True)
        subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", point, image],
                       check=True)
        try:
            octets(os.path.join(point, "gros"), 5000000)
            r = self.analyser()
        finally:
            subprocess.run(["hdiutil", "detach", "-quiet", "-force", point])
        donnees = next(d for d in r["dossiers"] if d["nom"] == "Données des applications")
        self.assertLess(donnees["octets"], 1000000)

    def test_releve_pour_le_bilan(self):
        """Chaque dossier compte pour lui-même, et le reste du dossier personnel aussi."""
        octets(self.chemin("Library/Caches/Outil/vieux"), 300000, age_jours=30)
        for nom in ("Library/Caches/Outil/sous/neuf", "Movies/film.mov", ".cache/modeles/a/b",
                    "Projets/site/x", "Applications/Jeu.app/Contents/x", ".Trash/jete"):
            octets(self.chemin(nom), 300000)
        os.symlink(self.chemin("Movies"), self.chemin("raccourci"))
        recus = []
        self.e.a_la_fin = recus.append
        with mock.patch.object(nettoyage, "PART", 200000):
            r = self.analyser()
        lieux = {c.replace(self.chemin(), ""): v for c, v in recus[0]["lieux"].items()}
        self.assertEqual(set(lieux), {
            "~/Library/Caches/Outil", "~/Movies/film.mov", "~/.cache/modeles", "~/Projets/site",
            "~/Applications/Jeu.app"})
        total, neufs = lieux["~/Library/Caches/Outil"]
        self.assertGreaterEqual(total, 600000)
        self.assertLess(neufs, total)
        tailles = {d["nom"]: d["octets"] for d in r["dossiers"]}
        self.assertLess(tailles["Autres dossiers personnels"], 900000)  # rien compté deux fois

    def test_dossier_de_caches_illisible(self):
        with mock.patch.object(os, "listdir", side_effect=PermissionError(1, "refus")):
            self.assertEqual(self.e._vider(self.chemin()), 1)


class BilanHebdomadaire(unittest.TestCase):
    JOUR = 86400

    def setUp(self):
        self.maison = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.maison)
        # Un mercredi à midi, heure locale.
        self.heure = time.mktime((2026, 12, 30, 12, 0, 0, 0, 0, -1))
        self.b = self.ouvrir()

    def ouvrir(self):
        return bilan.Bilan(os.path.join(self.maison, "d"), lambda: self.heure, self.maison)

    def tourner(self, secondes, cpu=50, utilise=100e9, batterie=None, apps=()):
        for _ in range(secondes // 10 + 1):
            self.b.ajouter(cpu, 1000, 100, utilise, batterie)
            self.b.applications([{"nom": n, "cpu": c, "memoire": m} for n, c, m in apps], {}, 4)
            self.heure += 10

    def releve(self, il_y_a, lieux, bloques=()):
        self.b.relever({"date": self.heure - il_y_a * self.JOUR, "bloques": list(bloques),
                        "lieux": {c: [o, o] for c, o in lieux.items()}})

    def test_additionne_et_survit_a_un_redemarrage(self):
        self.tourner(600, apps=[("python", 200, 1e9), ("Mail", 0, 1e8)])
        self.b.enregistrer()
        self.b = self.ouvrir()
        r = self.b.resume()
        self.assertEqual((r["suivi"], r["recu"], r["envoye"]), (600, 600000, 60000))
        self.assertEqual(r["jours"][-1]["travail"], 300)
        self.assertEqual([(a["nom"], a["part"], a["travail"], a["memoire"])
                          for a in r["applications"]], [("python", 100, 300, 1e9)])
        self.assertEqual((r["complet"], r["avant"], r["croissance"]), (False, None, None))

    def test_le_sommeil_ne_compte_pas(self):
        self.tourner(100)
        self.heure += 7200
        self.tourner(100)
        self.assertEqual(self.b.resume()["suivi"], 200)

    def test_semaine_glissante(self):
        for jour, utilise in enumerate([80e9] * 7 + [90e9, 91e9, 95e9, 95e9, 99e9, 99e9, 103e9]):
            self.tourner(100, utilise=utilise)
            self.heure += self.JOUR - 110
        self.heure -= self.JOUR
        r = self.b.resume()
        self.assertEqual(len(r["jours"]), 7)
        self.assertTrue(r["complet"])
        self.assertAlmostEqual(r["disque"], 13e9)
        self.assertEqual((r["suivi"], r["avant"]["suivi"]), (700, 700))
        self.heure += 20 * self.JOUR
        self.tourner(100)
        self.assertEqual([bool(j["suivi"]) for j in self.b.resume()["jours"]], [False] * 6 + [True])

    def test_autonomie_reelle(self):
        for charge in range(80, 59, -1):
            self.tourner(290, batterie={"pourcentage": charge, "secteur": False})
        self.assertAlmostEqual(self.b.resume()["autonomie"], 30000, delta=1600)
        self.tourner(300, batterie={"pourcentage": 60, "secteur": True})
        self.assertAlmostEqual(self.b.resume()["autonomie"], 30000, delta=1600)

    def test_croissance(self):
        for nom in ("Movies/rendus", "Documents/a", "Downloads/x"):
            os.makedirs(os.path.join(self.maison, nom))
        self.releve(9, {"~/Movies/rendus": 1e9})
        self.assertFalse(self.b.resume()["croissance"]["compare"])
        self.releve(7, {"~/Movies/rendus": 2e9, "~/vieux": 5e9, "~/efface": 1e9}, ["~/Documents"])
        self.releve(3, {"~/Movies/rendus": 7e9})
        # Documents vient d'être autorisé, « efface » a grossi puis disparu.
        self.releve(0, {"~/Movies/rendus": 8e9, "~/Documents/a": 9e9, "~/efface": 4e9,
                        "~/Downloads/x": 5e7})
        c = self.b.resume()["croissance"]
        self.assertTrue(c["compare"])
        self.assertEqual([(p["nom"], p["lieu"], p["octets"]) for p in c["plus"]],
                         [("rendus", "~/Movies", 6e9)])
        self.assertEqual((c["libere"], c["moins"]), (5e9, ["vieux"]))
        # Le numéro reste valable quand le bilan est relu entre-temps.
        ident = c["plus"][0]["id"]
        self.assertEqual(self.b.resume()["croissance"]["plus"][0]["id"], ident)
        with mock.patch.object(bilan, "reveler") as voir:
            self.b.montrer(ident)
            self.b.montrer("/etc")
        self.assertEqual([a[0][0] for a in voir.call_args_list],
                         [os.path.join(self.maison, "Movies/rendus"), None])

    def test_une_analyse_par_jour(self):
        for n in (0, 0, 1):
            self.releve(n, {"~/a": 1e9 + n})
        self.assertEqual(len(self.ouvrir()._releves), 2)

    def test_amorce_et_fichiers_abimes(self):
        minute = int(self.heure // 60)
        champs = dict.fromkeys(mesures.Journal.CHAMPS)
        self.b.amorcer({minute - 1: dict(champs, cpu=50, recu=1000, disque=40.0),
                        minute: dict(champs, cpu=100, recu=0, disque=41.0)}, 1000e9)
        r = self.b.resume()
        self.assertEqual((r["jours"][-1]["travail"], r["recu"], r["disque"]), (90, 60000, 10e9))
        self.b.enregistrer()
        for nom in ("bilan.json", "analyses.json"):
            with open(os.path.join(self.maison, "d", nom), "w") as f:
                f.write("{abîmé")
        self.b = self.ouvrir()
        self.assertEqual(self.b.resume()["suivi"], 0)
        self.assertIsNone(self.b.annonce())

    def test_icone_d_une_application_fermee(self):
        app = os.path.join(self.maison, "Applications", "Figma.app")
        os.makedirs(app)
        self.assertEqual(self.b.dossier("Figma"), app)
        self.b.applications([], {"Figma": self.maison}, 4)
        self.assertEqual(self.b.dossier("Figma"), self.maison)
        self.assertIsNone(self.b.dossier("ffmpeg"))

    def test_annonce(self):
        for utilise in (90e9, 95e9, 102.4e9):
            self.tourner(100, utilise=utilise, apps=[("python", 200, 1e9)])
            self.heure += self.JOUR - 110
        self.heure -= self.JOUR
        self.assertEqual(self.b.annonce(), (
            "Votre semaine en bref", "12 Go de plus sur le disque, python en tête."))
        self.heure -= 6 * 3600  # trop tôt le matin
        self.assertIsNone(self.b.annonce())


class PourquoiCaRame(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.heure = [1.7e9 // 60 * 60]
        self.echange = 0
        self.c, self.j = self.ouvrir(), mesures.Journal(None, lambda: self.heure[0])

    def ouvrir(self):
        return causes.Causes(os.path.join(self.tmp, "causes.json"), lambda: self.heure[0], 8)

    def vivre(self, secondes, cpu, apps=(), pression="normale", chaleur=0, echange=0, pas=1):
        """`apps` : (nom, part du processeur entier en %, mémoire en Mo)."""
        for s in range(0, secondes, pas):
            self.echange += echange * 1e6 * pas / 60
            self.c.ajouter(cpu, pression, chaleur, self.echange)
            self.j.ajouter({"cpu": cpu, "ram": 60})
            if s % 3 == 0:
                self.c.applications([{"nom": n, "cpu": 8 * p, "memoire": m * 1e6}
                                     for n, p, m in apps])
            self.heure[0] += pas

    CALME = (("Safari", 6, 900), ("Figma", 3, 700))

    def test_journee_ordinaire(self):
        self.vivre(1800, 40, self.CALME, "elevee")  # la pression seule ne ralentit rien
        self.vivre(60, 60, self.CALME)
        self.vivre(15, 100, self.CALME)  # trop court pour se sentir
        self.vivre(45, 10, self.CALME)
        self.assertEqual(self.c.ralentissements(), [])

    def test_processeur(self):
        self.vivre(300, 10, self.CALME)
        debut = self.heure[0] // 60
        self.vivre(120, 97, (("ffmpeg", 80, 500), ("Safari", 6, 900)))
        self.vivre(120, 20, self.CALME)  # une accalmie ne coupe pas l'épisode en deux
        self.vivre(60, 97, (("ffmpeg", 80, 500),))
        self.vivre(300, 10, self.CALME)
        self.vivre(60, 10, self.CALME)
        self.vivre(25, 95, (("Spotlight", 70, 100),))
        self.vivre(95, 5)
        long, court = self.c.ralentissements()
        self.assertEqual((long["debut"], long["fin"], long["secondes"], long["cause"],
                          long["nom"]), (debut, debut + 4, 300, "cpu", "ffmpeg"))
        self.assertIn(long["pic"], (debut, debut + 1, debut + 4))
        self.assertEqual(long["phrase"], "ffmpeg faisait l'essentiel du travail du processeur.")
        self.assertEqual((court["secondes"], court["nom"]), (25, "Spotlight"))
        self.assertIn("indexait vos fichiers", court["conseil"])

    def test_plusieurs_ou_inconnues(self):
        self.vivre(60, 100, (("A", 35, 1), ("B", 30, 1), ("C", 25, 1), ("D", 5, 1)))
        self.vivre(600, 10)
        self.vivre(60, 100, (("cc", 6, 1),))
        self.vivre(60, 10)
        plusieurs, inconnues = self.c.ralentissements()
        self.assertEqual(plusieurs["phrase"], "Plusieurs applications travaillaient à la fois, "
                                              "surtout A, B et C.")
        self.assertIsNone(inconnues["nom"])
        self.assertIn("ne sait pas nommer", inconnues["phrase"])

    def test_memoire_et_chaleur(self):
        gros = (("Final Cut Pro", 30, 9800), ("Safari", 5, 2000), ("Figma", 2, 700))
        self.vivre(120, 50, gros, "elevee", echange=600)
        self.vivre(600, 10, self.CALME)
        self.vivre(60, 50, gros, "critique")
        self.vivre(600, 10, self.CALME)
        self.vivre(120, 95, (("Blender", 90, 100),), chaleur=2)
        self.vivre(60, 10)
        lente, critique, chaude = self.c.ralentissements()
        self.assertEqual((lente["cause"], lente["nom"], lente["secondes"]),
                         ("ram", "Final Cut Pro", 120))
        self.assertIn("occupait 9,1 Go de mémoire, devant Safari (1,9 Go) et Figma (668 Mo)",
                      lente["phrase"])
        self.assertIn("a écrit 1,1 Go de mémoire sur le disque", lente["phrase"])
        self.assertNotIn("disque", critique["phrase"])
        self.assertEqual((chaude["cause"], chaude["nom"]), ("chaleur", "Blender"))
        self.assertIn("refroidir", chaude["conseil"])

    def test_mac_deborde_ou_endormi(self):
        self.vivre(60, 100, (("X", 90, 1),), pas=10)  # une mesure toutes les dix secondes
        self.assertEqual(self.c.ralentissements()[0]["secondes"] >= 50, True)
        self.heure[0] += 3600 * 5
        self.vivre(5, 100, (("X", 90, 1),))  # le réveil : la nuit ne compte pas
        self.assertEqual(len(self.c.ralentissements()), 1)

    def test_garde_un_jour(self):
        self.vivre(120, 97, (("ffmpeg", 80, 500),))
        self.vivre(60, 10, self.CALME)
        self.c.enregistrer()
        autre = self.ouvrir()
        self.assertEqual(autre.ralentissements(), self.c.ralentissements())
        self.heure[0] += 86400
        autre.ajouter(10, None, None, 0)
        self.assertEqual(autre.ralentissements(), [])
        for abime in ("[]", '{"noms": [], "minutes": [[1, 2]]}', "{", '{"noms": 1}'):
            with open(os.path.join(self.tmp, "causes.json"), "w") as f:
                f.write(abime)
            self.assertEqual(self.ouvrir().ralentissements(), [])

    def test_journee(self):
        vide = causes.Causes().journee(mesures.Journal())
        self.assertEqual((vide["ralentissements"], vide["depuis"], len(vide["cpu"])),
                         ([], None, 1440))
        self.vivre(120, 97, (("ffmpeg", 80, 500), ("Safari", 6, 900)))
        self.vivre(600, 10, self.CALME)
        j = json.loads(json.dumps(self.c.journee(self.j)))
        self.assertEqual({len(j[c]) for c in ("cpu", "ram", "apps", "memoires")}, {1440})
        pic = j["ralentissements"][0]["pic"] - j["debut"]
        self.assertEqual((j["cpu"][pic], j["ram"][pic]), (97, 60))
        self.assertEqual({j["noms"][i]: v for i, v in j["apps"][pic]}, {"ffmpeg": 80, "Safari": 6})
        self.assertIsNone(j["apps"][0])
        self.assertEqual(j["depuis"], j["ralentissements"][0]["debut"])

    def test_pire_minute(self):
        debut = self.heure[0]
        self.vivre(120, 10, self.CALME)
        self.vivre(60, 97, (("ffmpeg", 80, 500),))
        self.vivre(180, 10, self.CALME)
        self.assertEqual(self.c.pire_minute(debut, 300), debut + 120)
        self.assertEqual(self.c.pire_minute(debut + 180, 60), debut + 180)
        self.assertEqual(self.c.pire_minute(debut - 6000, 300), debut - 6000)  # rien de connu

    def test_dix_plus_longs(self):
        for i in range(12):
            self.vivre(60 * (1 + i % 3), 97, (("ffmpeg", 80, 500),))
            self.vivre(300, 10)
        tous = self.c.journee(self.j)["ralentissements"]
        self.assertEqual((len(tous), sum("liste" in e for e in tous)), (12, 10))

    def test_points_d_une_courbe(self):
        self.vivre(600, 10, self.CALME)
        serie = self.j.serie(("cpu",), 60)
        points = self.c.a_chaque_point("apps", serie)
        self.assertEqual(len(points), len(serie["valeurs"]["cpu"]))
        self.assertEqual((points[0], points[-2]), (None, [("Safari", 6), ("Figma", 3)]))
        jour = self.c.a_chaque_point("memoires", self.j.serie(("ram",), 1440))
        self.assertEqual((len(jour), jour[-1][0]), (288, ("Safari", 900)))


class CeQuiVideLaBatterie(unittest.TestCase):
    """Un Mac simulé : tant de watts au repos, et tant par point d'impact énergétique."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.heure, self.charge, self.vrai = [1.7e9 // 60 * 60], 96.0, {}
        self.e = self.ouvrir()

    def ouvrir(self):
        return energie.Energie(os.path.join(self.tmp, "energie.json"), lambda: self.heure[0])

    def vivre(self, minutes, apps, repos=4.5, facteur=.04, top=True, watts=True, pas=5):
        puissance = repos + facteur * sum(apps.values())
        for s in range(0, minutes * 60, pas):
            self.charge -= puissance * pas / 3600
            for nom, v in apps.items():
                self.vrai[nom] = self.vrai.get(nom, 0) + facteur * v * pas / 3600
            self.e.ajouter({"pourcentage": round(self.charge), "secteur": False,
                            "watts": -puissance if watts else None})
            self.e.applications([{"nom": n, "cpu": v} for n, v in apps.items()])
            if top and s % 60 == 20:
                self.e.impacts(dict(apps))
            self.heure[0] += pas

    def brancher(self, minutes, charge):
        self.e.ajouter({"pourcentage": round(self.charge), "secteur": True, "watts": 40.0})
        self.heure[0] += minutes * 60
        self.charge = charge
        self.e.ajouter({"pourcentage": charge, "secteur": True, "watts": 0.0})

    CALME = {"Safari": 12, "Affichage de macOS": 9}
    CHARGE = {"Google Chrome": 90, "Safari": 5, "Affichage de macOS": 25}
    MONTAGE = {"Final Cut Pro": 250, "Affichage de macOS": 30}

    def journee(self, **options):
        for _ in range(4):
            self.vivre(20, self.CALME, **options)
            self.vivre(15, self.CHARGE, **options)
            self.vivre(10, self.MONTAGE, **options)

    def test_lecture_de_top(self):
        texte = ("Processes: 612 total\n\nPID    POWER\n1      0.0\n412    0.0\n\n"
                 "Processes: 613 total\nLoad Avg: 2.1, 2.0, 1.9\n\nPID    POWER \n"
                 "412    61.3 \n97345* 4.0  \n0      0.0\n1      12\n")
        self.assertEqual(mesures.lire_impacts(texte), {412: 61.3, 97345: 4, 0: 0, 1: 12})
        self.assertEqual(mesures.lire_impacts(""), {})
        self.assertEqual(mesures.lire_impacts("invalid argument -- power"), {})

    def test_impacts_par_application(self):
        c = mesures.Collecteur(energie=self.e)
        c._noms = {7: "Safari", 8: "Safari", 9: "Figma"}
        for sortie, attendu in (
                (b"PID POWER\n7 0.0\n\nPID POWER\n7 2.5\n8 1.5\n9 3.0\n55 1.0\n0 0.5\n",
                 {"Safari": 4, "Figma": 3, None: 1, "Noyau de macOS": .5}),
                (b"PID POWER\n7 0.0\n9 0.0\n", None), (b"", None)):
            self.e._lecture = None
            with mock.patch.object(mesures.subprocess, "Popen") as lance:
                lance.return_value.communicate.return_value = (sortie, None)
                c._lire_impacts()
            self.assertEqual(self.e._lecture and self.e._lecture[1], attendu)
        self.assertGreater(c._impacts_apres, time.monotonic() + 1000)

    def test_part_de_chacune(self):
        self.journee()
        vue = self.e.decharges()["vue"]
        parts = {p["nom"] or p["genre"]: p["points"] for p in vue["parts"]}
        self.assertEqual((vue["de"], vue["a"]), (96, round(self.charge)))
        self.assertAlmostEqual(sum(parts.values()), vue["utilise"], delta=.1)
        for nom in ("Google Chrome", "Final Cut Pro", "Safari"):  # batterie de 100 Wh
            self.assertAlmostEqual(parts[nom], self.vrai[nom], delta=.15 * self.vrai[nom] + .3)
        self.assertEqual(vue["parts"][0]["genre"], "systeme")
        self.assertIn("Sans Final Cut Pro, la batterie aurait tenu environ", vue["phrase"])
        self.assertIn("baisser la luminosité", vue["phrase"])
        self.assertEqual(vue["actives"], 180)

    def test_apprend_ce_que_vaut_ce_mac(self):
        """Sur un Mac Intel, le même travail coûte bien plus cher."""
        for facteur in (.02, .1):
            self.setUp()
            self.journee(facteur=facteur)
            groupes = [[m for _, m in g] for g in self.e._seances()[0].values()]
            self.assertAlmostEqual(energie.etalonner(groupes), facteur, delta=.15 * facteur)
        self.assertEqual(energie.etalonner([]), energie.PAR_IMPACT)

    def test_sans_puissance_ni_impact(self):
        self.journee(top=False, watts=False)
        vue = self.e.decharges()["vue"]
        self.assertEqual([p["nom"] for p in vue["parts"] if p["genre"] == "app"],
                         ["Final Cut Pro", "Google Chrome", "Safari"])
        self.assertAlmostEqual(sum(p["points"] for p in vue["parts"]), vue["utilise"], delta=.1)

    def test_veille(self):
        self.vivre(60, self.CALME)
        avant = round(self.charge)
        self.heure[0] += 5 * 3600
        self.charge -= 9
        self.vivre(30, self.CALME)
        vue = self.e.decharges()["vue"]
        veille = next(p for p in vue["parts"] if p["genre"] == "veille")
        self.assertAlmostEqual(veille["points"], 9, delta=1)
        self.assertEqual((veille["minutes"], vue["actives"]), (300, 90))
        self.assertIn("En veille, ce Mac a perdu", vue["conseil"])
        self.assertEqual([p[3] for p in vue["points"] if p[3]], [energie.VEILLE])
        self.assertLess(vue["a"], avant - 8)

    def test_recharge_en_dormant(self):
        self.vivre(40, self.CHARGE)
        self.heure[0] += 3600
        self.charge = 94
        self.vivre(40, self.CHARGE)
        d = self.e.decharges()["decharges"]
        self.assertEqual([(x["de"], x["en_cours"]) for x in d], [(94, True), (96, False)])

    def test_branche_puis_debranche(self):
        self.vivre(40, self.MONTAGE)
        self.brancher(60, 100)
        r = self.e.decharges()
        self.assertEqual((r["sur_batterie"], len(r["decharges"])), (False, 1))
        self.assertIsNone(self.e.en_ce_moment())
        self.vivre(2, self.CALME)
        r = self.e.decharges()
        # À peine débranché, la décharge d'avant en dit plus long.
        self.assertEqual((r["vue"]["de"], r["decharges"][0]["en_cours"]), (96, True))
        ancienne = r["decharges"][1]["debut"]
        self.vivre(30, self.CALME)
        self.assertEqual(self.e.decharges()["vue"]["de"], 100)
        self.assertEqual(self.e.decharges(ancienne)["vue"]["debut"], ancienne)
        self.assertEqual(self.e.decharges(12)["vue"]["de"], 100)

    def test_vigie_rouverte(self):
        self.vivre(30, self.CHARGE)
        self.e.enregistrer()
        self.heure[0] += 1800
        self.charge -= 3
        self.e = self.ouvrir()
        self.vivre(30, self.CHARGE)
        r = self.e.decharges()
        self.assertEqual((len(r["decharges"]), r["vue"]["de"]), (1, 96))
        fermee = next(p for p in r["vue"]["parts"] if p["genre"] == "fermee")
        self.assertAlmostEqual(fermee["points"], 3, delta=1)
        self.e.enregistrer()
        self.heure[0] += 20 * 3600  # trop long pour savoir ce qui s'est passé
        self.charge -= 5
        self.e = self.ouvrir()
        self.vivre(30, self.CHARGE)
        self.assertEqual(len(self.e.decharges()["decharges"]), 2)

    def test_reveil_sur_secteur(self):
        """La batterie lue juste au réveil date d'avant la veille."""
        self.vivre(30, self.CHARGE)
        fin = self.e.decharges()["vue"]["fin"]
        self.heure[0] += 8 * 3600
        self.e.ajouter({"pourcentage": round(self.charge), "secteur": False, "watts": -5.0})
        self.heure[0] += 2
        self.brancher(1, 100)
        self.assertEqual(self.e.decharges()["vue"]["fin"], fin)

    def test_garde_une_semaine(self):
        vide = self.e.decharges()
        self.assertEqual((vide["decharges"], vide["vue"]), ([], None))
        self.journee()
        self.brancher(30, 100)
        pareil = self.e.decharges()
        self.assertEqual(self.ouvrir().decharges(), pareil)
        json.dumps(pareil)
        self.heure[0] += 8 * 86400
        self.vivre(20, self.CALME)
        self.assertEqual(len(self.e.decharges()["decharges"]), 1)
        self.assertEqual(len(self.e._departs), 1)
        for abime in ("[]", "{", '{"noms": 1}', '{"noms": [], "departs": {}, "minutes": '
                      '[[1, 1, 90, 5, 1, 2, 0, []]]}'):
            with open(os.path.join(self.tmp, "energie.json"), "w") as f:
                f.write(abime)
            self.assertEqual(self.ouvrir().decharges()["decharges"], [])

    def test_en_ce_moment(self):
        self.assertIsNone(self.e.en_ce_moment())
        self.journee()
        direct = self.e.en_ce_moment()
        self.assertEqual(direct["apps"][0]["nom"], "Final Cut Pro")
        self.assertAlmostEqual(direct["apps"][0]["watts"], 10, delta=1.5)
        self.assertAlmostEqual(direct["systeme"], 5.7, delta=1.5)
        b = {"pourcentage": 9, "minutes": 20, "secteur": False, "partage": direct}
        self.assertEqual(mesures._plus_gourmande(b), " Final Cut Pro consomme le plus.")
        self.assertEqual(mesures._plus_gourmande(dict(b, partage=None)), "")

    def test_points_d_une_courbe(self):
        journal = mesures.Journal(None, lambda: self.heure[0])
        for _ in range(30):
            journal.ajouter({"batterie": self.charge})
            self.vivre(1, self.CHARGE)
        serie = journal.serie(("batterie",), 60)
        points = self.e.a_chaque_point(serie)
        self.assertEqual(len(points), len(serie["valeurs"]["batterie"]))
        self.assertIsNone(points[0])
        self.assertEqual(points[-2][0][0], "Google Chrome")


class PrevenirALaFin(unittest.TestCase):
    """Des processus simulés, lus toutes les trois secondes comme dans Vigie."""

    def setUp(self):
        self.heure = [1.7e9]
        self.s = suivi.Suivi(lambda: self.heure[0])
        self.procs, self.parents = {}, {}  # pid: (application, % d'un cœur)
        self.logiciels = {"Final Cut Pro": "/Applications/Final Cut Pro.app",
                          "Python": "/opt/homebrew/Python.framework/Resources/Python.app"}

    def vivre(self, secondes, **_):
        """Laisse passer le temps. Renvoie la première fin : (après combien de secondes, fin)."""
        debut, vue = self.heure[0], None
        while self.heure[0] < debut + secondes:
            self.heure[0] += 3
            self.s.lire([{"pid": p, "nom": n, "cpu": c, "memoire": 1}
                         for p, (n, c) in self.procs.items()],
                        {p: n for p, (n, _) in self.procs.items()},
                        {n: d for n, d in self.logiciels.items()
                         if n in [x for x, _ in self.procs.values()]}, self.parents.get)
            nouvelles = self.s.nouvelles()
            if nouvelles and not vue:
                vue = self.heure[0] - debut, nouvelles[0]
        return vue

    def suivre(self, nom):
        self.vivre(3)
        self.assertTrue(self.s.suivre(nom))

    def test_une_commande_s_arrete(self):
        self.procs = {5: ("ffmpeg", 640), 6: ("Safari", 20)}
        self.suivre("ffmpeg")
        self.assertIsNone(self.vivre(600))
        self.assertTrue(self.s.occupe())
        del self.procs[5]
        fini = self.heure[0]
        apres, fin = self.vivre(60)
        self.assertLessEqual(apres, 27)
        self.assertEqual(fin["comment"], "terminee")
        self.assertAlmostEqual(fin["fin"], fini, delta=4)
        titre, detail = suivi.annoncer([fin])
        self.assertEqual(titre, "ffmpeg a terminé")
        self.assertRegex(detail, r"^À \d\d:\d\d, après 10 min de suivi\.$")
        self.assertFalse(self.s.occupe())
        self.assertIsNone(self.vivre(60))  # une seule annonce

    def test_export_dans_un_logiciel_qui_reste_ouvert(self):
        self.procs = {5: ("Final Cut Pro", 420)}
        self.suivre("Final Cut Pro")
        for _ in range(20):  # un export n'est pas régulier
            self.procs[5] = ("Final Cut Pro", 420)
            self.assertIsNone(self.vivre(90))
            self.procs[5] = ("Final Cut Pro", 12)
            self.assertIsNone(self.vivre(30))
        self.procs[5] = ("Final Cut Pro", 420)
        self.vivre(60)
        self.procs[5], fini = ("Final Cut Pro", 7), self.heure[0]
        apres, fin = self.vivre(200)
        self.assertLessEqual(apres, 96)
        self.assertEqual(fin["comment"], "calme")
        self.assertAlmostEqual(fin["fin"], fini, delta=6)
        self.assertEqual(suivi.annoncer([fin])[0], "Final Cut Pro semble avoir fini")
        self.assertIn("Au calme depuis", suivi.annoncer([fin])[1])

    def test_export_confie_a_la_puce(self):
        """Avec l'encodeur matériel, le processeur travaille peu : tout est relatif."""
        self.procs = {5: ("Final Cut Pro", 28)}
        self.suivre("Final Cut Pro")
        self.assertIsNone(self.vivre(400))
        self.procs[5] = ("Final Cut Pro", 2)
        self.assertLessEqual(self.vivre(200)[0], 60)

    def test_suivie_avant_de_commencer(self):
        self.procs = {5: ("Final Cut Pro", 3)}
        self.suivre("Final Cut Pro")
        self.assertIsNone(self.vivre(900))
        self.assertEqual(self.s.etat()["apps"][0]["etat"], "attente")
        self.assertFalse(self.s.occupe())  # attendre n'empêche pas le Mac de dormir
        self.procs[5] = ("Final Cut Pro", 150)  # un menu qui s'ouvre
        self.vivre(6)
        self.procs[5] = ("Final Cut Pro", 3)
        self.assertIsNone(self.vivre(300))
        self.procs[5] = ("Final Cut Pro", 300)
        self.assertIsNone(self.vivre(120))
        self.assertEqual(self.s.etat()["apps"][0]["etat"], "travail")
        self.procs[5] = ("Final Cut Pro", 3)
        self.assertEqual(self.vivre(120)[1]["comment"], "calme")

    def test_logiciel_ferme(self):
        self.procs = {5: ("Final Cut Pro", 200), 6: ("Final Cut Pro", 5), 7: ("Safari", 1)}
        self.suivre("Final Cut Pro")
        del self.procs[5]
        self.assertIsNone(self.vivre(20))
        del self.procs[6]
        self.assertEqual(suivi.annoncer([self.vivre(30)[1]])[0], "Final Cut Pro s'est fermé")

    def test_script_qui_enchaine_les_commandes(self):
        """ffmpeg lancé dix fois par un script Python, qui réfléchit entre deux vidéos."""
        self.procs = {50: ("Python", 2)}
        self.parents = {n: (50, "Python") for n in range(100, 110)}
        for n in range(100, 110):
            self.procs[n] = ("ffmpeg", 500)
            if n == 100:
                self.suivre("ffmpeg")
            self.assertIsNone(self.vivre(60))
            del self.procs[n]
            self.assertIsNone(self.vivre(150))
        self.procs = {7: ("Safari", 1)}
        self.assertEqual(self.vivre(30)[1]["comment"], "terminee")

    def test_script_qui_fait_ensuite_autre_chose(self):
        self.procs = {50: ("Python", 90), 51: ("ffmpeg", 500)}
        self.parents = {51: (50, "python3.11")}
        self.suivre("ffmpeg")
        self.vivre(300)
        del self.procs[51]
        fini = self.heure[0]
        apres, fin = self.vivre(600)
        self.assertEqual(fin["comment"], "calme")
        self.assertAlmostEqual(apres, 300, delta=20)
        self.assertAlmostEqual(fin["fin"], fini, delta=4)

    def test_lance_depuis_le_terminal(self):
        """Le terminal qui a lancé la commande, lui, reste ouvert."""
        self.procs = {40: ("zsh", 0), 51: ("ffmpeg", 500)}
        self.parents = {51: (40, "zsh")}
        self.suivre("ffmpeg")
        self.vivre(30)
        del self.procs[51]
        self.assertLessEqual(self.vivre(60)[0], 27)

    def test_serveur_python_a_cote_du_script(self):
        self.procs = {20: ("Python", .4), 21: ("Python", 98)}
        self.suivre("Python")
        self.assertIsNone(self.vivre(120))
        del self.procs[21]
        self.assertEqual(self.vivre(60)[1]["comment"], "terminee")

    def test_script_qui_attend_le_reseau(self):
        """Il ne travaille jamais vraiment : seul son arrêt compte."""
        self.procs = {21: ("Python", 1), 7: ("Safari", 1)}
        self.suivre("Python")
        self.assertIsNone(self.vivre(3600))
        del self.procs[21]
        self.assertEqual(self.vivre(60)[1]["comment"], "terminee")

    def test_mac_endormi_ou_lecture_ratee(self):
        self.procs = {5: ("Final Cut Pro", 300)}
        self.suivre("Final Cut Pro")
        self.vivre(120)
        self.procs[5] = ("Final Cut Pro", 2)
        self.vivre(12)
        self.heure[0] += 3600  # le Mac dort : ce n'est pas une heure de calme
        self.procs[5] = ("Final Cut Pro", 300)
        self.assertIsNone(self.vivre(60))
        procs, self.procs = self.procs, {}
        self.assertIsNone(self.vivre(60))
        self.procs = procs
        self.assertIsNone(self.vivre(60))

    def test_choix(self):
        self.procs = {n: ("app%d" % n, 50) for n in range(8)}
        self.procs[20] = ("Noyau de macOS", 50)
        self.vivre(3)
        self.assertFalse(self.s.suivre("Noyau de macOS"))
        self.assertFalse(self.s.suivre("inconnue"))
        self.assertEqual([self.s.suivre("app%d" % n) for n in range(7)], [True] * 5 + [False] * 2)
        self.assertTrue(self.s.suivre("app1"))  # déjà suivie : rien ne recommence
        self.s.arreter("app1")
        self.assertTrue(self.s.suivre("app6"))
        self.assertNotIn("app1", [a["nom"] for a in self.s.etat()["apps"]])
        self.vivre(25 * 3600)
        self.assertEqual(self.s.etat()["apps"], [])  # oubliées après un jour, sans annonce
        self.assertEqual(self.s.etat()["finies"], [])

    def test_fins_affichees_puis_effacees(self):
        self.procs = {1: ("ffmpeg", 200), 2: ("HandBrakeCLI", 200), 3: ("Safari", 1)}
        self.suivre("ffmpeg")
        self.s.suivre("HandBrakeCLI")
        self.vivre(60)
        del self.procs[1], self.procs[2]
        for _ in range(8):
            self.heure[0] += 3
            self.s.lire([{"pid": 3, "nom": "Safari", "cpu": 1}], {3: "Safari"}, {}, {}.get)
        fins = self.s.nouvelles()
        titre, detail = suivi.annoncer(fins, str.upper)
        self.assertEqual(titre, "2 applications ont fini")
        self.assertRegex(detail, r"^FFMPEG à \d\d:\d\d, HANDBRAKECLI à \d\d:\d\d$")
        self.vivre(7200)  # personne devant l'écran : elles restent
        etat = self.s.etat()
        self.assertEqual([f["titre"] for f in etat["finies"]],
                         ["HandBrakeCLI a terminé", "ffmpeg a terminé"])
        json.dumps(etat)
        self.s.arreter("ffmpeg")
        self.s.vues()
        self.vivre(300)
        self.assertEqual(len(self.s.etat()["finies"]), 1)
        self.vivre(330)
        self.assertEqual(self.s.etat()["finies"], [])

    def test_parent_d_un_processus(self):
        pid, nom = mesures.Collecteur._parent(os.getpid())
        self.assertEqual(pid, os.getppid())
        self.assertTrue(nom)
        self.assertIsNone(mesures.Collecteur._parent(2 ** 22 + 12345))


class Desinstallation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.maison = os.path.realpath(tmp.name)
        self.jetes = []
        self.a = applications.Applications(
            self.maison, [self.chemin("Applications")], self.jeter)

    def chemin(self, *p):
        return os.path.join(self.maison, *p)

    def jeter(self, chemin):
        self.jetes.append(os.path.relpath(chemin, self.maison))
        os.rename(chemin, self.chemin("corbeille%d" % len(self.jetes)))

    def app(self, lieu, ident, version="1.0"):
        octets(self.chemin("Applications", lieu, "Contents", "MacOS", "x"), 300000)
        with open(self.chemin("Applications", lieu, "Contents", "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleIdentifier": ident,
                           "CFBundleShortVersionString": version}, f)

    def lister(self):
        self.a.lister()
        while self.a.etat()["etat"] != "fini":
            time.sleep(0.01)
        return {x["nom"]: x for x in self.a.etat()["apps"]}

    def test_liste(self):
        self.app("Figma.app", "com.figma.Desktop", "126.1")
        self.app("Suite/Outil.app", "org.suite.outil")
        self.app("Vigie.app", "fr.vigie.app")
        self.app("Trop/Loin/Cachee.app", "a.b")
        os.makedirs(self.chemin("Applications/Cassee.app"))
        os.symlink(self.chemin("Applications/Figma.app"), self.chemin("Applications/Lien.app"))
        apps = self.lister()
        self.assertEqual(sorted(apps), ["Cassee", "Figma", "Outil"])
        self.assertEqual(apps["Figma"]["version"], "126.1")
        self.assertGreaterEqual(apps["Figma"]["octets"], 300000)
        self.assertNotIn("chemin", apps["Figma"])

    def test_dates(self):
        self.assertEqual(applications.lire_dates(b"2026-12-20 10:00:00 +0000\0(null)", 3),
                         [1797760800, None, None])

    def test_fichiers_associes_exacts(self):
        self.app("Figma.app", "com.figma.Desktop")
        self.app("Autre.app", "com.figma.Desktop.beta")
        for f in ("Caches/com.figma.Desktop/a", "Preferences/com.figma.Desktop.plist",
                  "Application Support/Figma/projet", "Caches/com.figma.Desktop.beta/a",
                  "Application Support/Figma Mirror/a", "Caches/Autre/a"):
            octets(self.chemin("Library", f), 200000)
        octets(self.chemin("Documents/Figma/a"), 1000)
        os.makedirs(self.chemin("Library/Logs"))
        os.symlink(self.chemin("Documents"), self.chemin("Library/Logs/Figma"))
        r = self.a.associes(self.lister()["Figma"]["id"])
        self.assertEqual(r["traces"]["lieux"], ["~/Library/Caches/com.figma.Desktop",
                                                "~/Library/Preferences/com.figma.Desktop.plist"])
        self.assertEqual(r["donnees"]["lieux"], ["~/Library/Application Support/Figma"])
        self.assertGreaterEqual(r["donnees"]["octets"], 200000)

    def test_garde_ce_qui_sert_a_une_autre_copie(self):
        self.app("Figma.app", "com.figma.Desktop")
        self.app("Ancien/Figma.app", "com.figma.Desktop")
        octets(self.chemin("Library/Caches/com.figma.Desktop/a"), 200000)
        octets(self.chemin("Library/Application Support/Figma/a"), 200000)
        self.lister()
        idents = [x["id"] for x in self.a.etat()["apps"]]
        self.assertEqual(len(idents), 2)
        for ident in idents:
            r = self.a.associes(ident)
            self.assertEqual((r["traces"]["lieux"], r["donnees"]["lieux"]), ([], []))

    def test_desinstalle_seulement_ce_qui_est_choisi(self):
        self.app("Figma.app", "com.figma.Desktop")
        octets(self.chemin("Library/Caches/com.figma.Desktop/a"), 200000)
        octets(self.chemin("Library/Application Support/Figma/a"), 200000)
        ident = self.lister()["Figma"]["id"]
        for faux in ("a", self.chemin("Applications/Figma.app"), "../Documents"):
            self.assertFalse(self.a.desinstaller(faux, True, True)["ok"])
        r = self.a.desinstaller(ident, True, False)
        self.assertTrue(r["ok"], r)
        self.assertGreaterEqual(r["octets"], 500000)
        self.assertEqual(self.jetes, ["Applications/Figma.app", "Library/Caches/com.figma.Desktop"])
        self.assertTrue(os.path.exists(self.chemin("Library/Application Support/Figma/a")))
        self.assertEqual(self.a.etat()["apps"], [])

    def test_un_ancien_numero_ne_designe_plus_rien(self):
        self.app("Figma.app", "com.figma.Desktop")
        ancien = self.lister()["Figma"]["id"]
        self.app("Autre.app", "com.autre.App")
        self.lister()
        self.assertFalse(self.a.desinstaller(ancien, True, True)["ok"])
        self.assertEqual(self.jetes, [])

    def test_ne_touche_a_rien_en_cas_de_doute(self):
        self.app("Figma.app", "com.figma.Desktop")
        octets(self.chemin("Library/Caches/com.figma.Desktop/a"), 200000)
        ident = self.lister()["Figma"]["id"]
        with mock.patch.object(applications, "applications_en_cours",
                               return_value={self.chemin("Applications/Figma.app")}):
            self.assertIn("ouverte", self.a.desinstaller(ident, True, True)["message"])
        with mock.patch.object(self.a, "_jeter", return_value="Refus."):
            self.assertIn("Refus.", self.a.desinstaller(ident, True, True)["message"])
        self.app("Figma.app", "com.autre.App")  # remplacée depuis la liste
        self.assertIn("Actualisez", self.a.desinstaller(ident, True, True)["message"])
        self.assertEqual(self.jetes, [])


class FichiersEnDouble(unittest.TestCase):
    def setUp(self):
        self.maison = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.maison)
        self.jetes = []
        self.d = doublons.Doublons(self.maison, self.corbeille)
        self.contenu = os.urandom(1200000)

    def corbeille(self, chemin):
        os.unlink(chemin)
        self.jetes.append(os.path.relpath(chemin, self.maison))
        return True

    def poser(self, *noms, contenu=None, age_jours=0):
        for nom in noms:
            octets(os.path.join(self.maison, nom), 0)
            with open(os.path.join(self.maison, nom), "wb") as f:
                f.write(contenu or self.contenu)

    def chercher(self):
        self.d.chercher()
        while self.d.etat()["etat"] == "en_cours":
            time.sleep(0.01)
        e = self.d.etat()
        self.assertEqual(e["etat"], "fini", e)
        ids = {c["lieu"][2:] + "/" + c["nom"]: c["id"] for g in e["groupes"] for c in g["copies"]}
        return e, ids

    def test_contenu_entier_compare(self):
        """Même taille, même début, même milieu et même fin ne suffisent pas."""
        presque = bytearray(self.contenu)
        presque[200000] ^= 1
        self.poser("Movies/a.mov", "Documents/b.mov")
        self.poser("Movies/presque.mov", contenu=bytes(presque))
        self.poser("Movies/petit", "Documents/petit", contenu=b"x" * 5000)
        e, ids = self.chercher()
        self.assertEqual(set(ids), {"Movies/a.mov", "Documents/b.mov"})
        self.assertEqual(len(e["groupes"]), 1)

    def test_lieux_laisses_de_cote(self):
        self.poser("Movies/original.mov")
        self.poser("Library/Caches/a", "Applications/A.app/b", ".cache/c",
                   "Projets/site/.git/d", "Projets/site/images/e", "Projets/x/node_modules/f",
                   "Pictures/P.photoslibrary/g", "Movies/CapCut/h", "miniconda3/lib/i",
                   "miniconda3/conda-meta/j", "Music/Music/Media.localized/k", "outils/l.dylib")
        os.symlink(os.path.join(self.maison, "Movies/original.mov"),
                   os.path.join(self.maison, "raccourci.mov"))
        os.link(os.path.join(self.maison, "Movies/original.mov"),
                os.path.join(self.maison, "Movies/lien.mov"))
        os.makedirs(os.path.join(self.maison, ".git"))  # réglages versionnés : on cherche quand même
        self.assertEqual(self.chercher()[0]["groupes"], [])
        self.poser("Projets/copie.mov")
        self.assertEqual(len(self.chercher()[0]["groupes"]), 1)

    def test_garde_et_coche_d_avance(self):
        self.poser("Downloads/film.mov")  # le plus ancien, mais de passage
        self.poser("Movies/film copie.mov")
        time.sleep(0.02)
        self.poser("Movies/film.mov", "Documents/projet/plan.mov")
        copies = self.chercher()[0]["groupes"][0]["copies"]
        self.assertEqual(copies[-1]["lieu"], "~/Downloads")
        self.assertIn(copies[0]["nom"], ("film.mov", "plan.mov"))
        coches = {c["lieu"] + "/" + c["nom"]: c["coche"] for c in copies}
        self.assertFalse(coches["~/Documents/projet/plan.mov"])
        self.assertTrue(coches["~/Downloads/film.mov"])

    def test_noms_de_copies(self):
        for nom, attendu in (("a copie", 1), ("a copie 2", 1), ("a (1)", 1), ("a 2", 1),
                             ("a copy", 1), ("photocopie", 0), ("IMG_2", 0), ("a", 0)):
            self.assertEqual(bool(doublons.COPIE.search(nom)), bool(attendu), nom)

    def test_ne_jette_jamais_le_dernier(self):
        self.poser("Movies/a.mov", "Movies/b.mov", "Movies/c.mov")
        _, ids = self.chercher()
        r = self.d.jeter(ids.values())
        self.assertEqual((r["nombre"], r["echecs"], self.jetes), (0, 3, []))
        r = self.d.jeter([ids["Movies/a.mov"], "/etc/passwd", "d0"])
        self.assertEqual((r["nombre"], r["echecs"], self.jetes), (1, 0, ["Movies/a.mov"]))
        self.assertEqual(len(self.d.etat()["groupes"][0]["copies"]), 2)
        # Le numéro jeté ne désigne plus rien, et la liste s'arrête à un seul exemplaire.
        self.assertEqual(self.d.jeter([ids["Movies/a.mov"]])["nombre"], 0)
        self.assertEqual(self.d.jeter([ids["Movies/b.mov"]])["nombre"], 1)
        self.assertEqual(self.d.etat()["groupes"], [])
        self.assertEqual(self.d.jeter([ids["Movies/c.mov"]])["nombre"], 0)
        self.assertTrue(os.path.exists(os.path.join(self.maison, "Movies/c.mov")))

    def test_fichier_change_depuis_la_recherche(self):
        self.poser("Movies/a.mov", "Movies/b.mov")
        _, ids = self.chercher()
        time.sleep(0.02)
        self.poser("Movies/a.mov", contenu=os.urandom(1200000))
        # « a » n'est plus une copie de « b » : ni l'un ni l'autre ne part.
        self.assertEqual(self.d.jeter([ids["Movies/b.mov"]])["echecs"], 1)
        self.assertEqual(self.d.jeter([ids["Movies/a.mov"]])["echecs"], 1)
        self.assertEqual(self.jetes, [])

    def test_copies_qui_partagent_leur_place(self):
        self.poser("Movies/a.mov", "Movies/a copie.mov", "Documents/a.mov")
        numeros = {"a.mov": 7, "a copie.mov": 7}
        with mock.patch.object(doublons, "flux", lambda c: 9 if "Documents" in c
                               else numeros[os.path.basename(c)]):
            e, ids = self.chercher()
            copies = e["groupes"][0]["copies"]
            self.assertEqual([(c["nom"], c["lieu"], c["fixe"]) for c in copies],
                             [("a.mov", "~/Movies", True), ("a.mov", "~/Documents", False)])
            self.assertEqual(e["partages"], 1)
            self.assertEqual(self.d.jeter([ids["Movies/a.mov"]])["nombre"], 0)
            self.assertEqual(self.d.jeter([ids["Documents/a.mov"]])["nombre"], 1)
            e, _ = self.chercher()
            self.assertEqual((e["groupes"], e["partages"]), ([], 1))

    @unittest.skipUnless(sys.platform == "darwin", "clones APFS")
    def test_vrais_clones(self):
        self.poser("Movies/a.mov", "Movies/b.mov")
        a, b, clone = (os.path.join(self.maison, "Movies", n) for n in ("a.mov", "b.mov", "c.mov"))
        subprocess.run(["cp", "-c", a, clone], check=True)
        self.assertEqual(doublons.flux(a), doublons.flux(clone))
        self.assertNotEqual(doublons.flux(a), doublons.flux(b))
        self.assertIsNone(doublons.flux(a + "absent"))
        e, _ = self.chercher()
        self.assertEqual((e["partages"], len(e["groupes"][0]["copies"])), (1, 2))

    def test_arret(self):
        self.poser("Movies/a.mov", "Movies/b.mov")
        depart, suite = threading.Event(), threading.Event()

        def lent(chemin, taille):
            depart.set()
            suite.wait(5)
            return b""
        with mock.patch.object(self.d, "_apercu", lent):
            self.d.chercher()
            depart.wait(5)
            self.d.arreter()
            suite.set()
            while self.d.etat()["etat"] == "en_cours":
                time.sleep(0.01)
        self.assertEqual(self.d.etat()["etat"], "arrete")
        self.assertEqual(len(self.chercher()[0]["groupes"]), 1)


class FichiersOublies(unittest.TestCase):
    JOUR = 86400

    def setUp(self):
        self.maison = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.maison)
        self.jetes = []
        # Les fichiers sont créés maintenant : c'est l'horloge de Vigie qui avance de 400 jours.
        self.o = oublies.Oublies(self.maison, self.corbeille,
                                 lambda: time.time() + 400 * self.JOUR)
        for nom, valeur in (("MINI", 50000), ("MINI_TELECHARGE", 10000),
                            ("venu_d_internet", lambda c: "web" in c)):
            m = mock.patch.object(oublies, nom, valeur)
            m.start()
            self.addCleanup(m.stop)

    def corbeille(self, chemin):
        (shutil.rmtree if os.path.isdir(chemin) else os.unlink)(chemin)
        self.jetes.append(os.path.relpath(chemin, self.maison))
        return True

    def poser(self, chemin, taille=100000, il_y_a=None):
        """`il_y_a` : jours depuis la dernière utilisation, sinon 400."""
        chemin = os.path.join(self.maison, chemin)
        octets(chemin, taille)
        if il_y_a is not None:
            os.utime(chemin, (time.time() + (400 - il_y_a) * self.JOUR,) * 2)
        return chemin

    def trouver(self, mois=6, sauf=()):
        r = self.o.trier(mois, sauf)
        return {c["cle"]: [e["nom"] for e in c["elements"]] for c in r["categories"]}

    def ident(self, nom):
        return next(e["id"] for c in self.o.trier(6)["categories"] for e in c["elements"]
                    if e["nom"] == nom)

    def test_range_par_genre(self):
        self.poser("Movies/vieux.mov", 200000)
        self.poser("Movies/petit.mov", 20000)
        self.poser("Movies/hier.mov", il_y_a=1)
        self.poser("Downloads/archive.zip", 20000)
        self.poser("Downloads/web.dmg")
        self.poser("Downloads/coffre.dmg")
        for exclu in ("Library/x", ".cache/x", "code/.git/x", "code/rendu.mov",
                      "Movies/CapCut/x", "Pictures/P.photoslibrary/x"):
            self.poser(exclu)
        os.symlink(os.path.join(self.maison, "Movies/vieux.mov"),
                   os.path.join(self.maison, "Movies/lien.mov"))
        self.o.chercher()
        self.assertEqual(self.trouver(), {
            "installateurs": ["web.dmg"], "telechargements": ["coffre.dmg", "archive.zip"],
            "fichiers": ["vieux.mov"], "voisins": []})
        cochees = [c["cle"] for c in self.o.trier(6)["categories"] if c["precoche"]]
        self.assertEqual(cochees, ["installateurs"])

    def test_periodes(self):
        for jours in (80, 100, 200, 390):
            self.poser("Movies/%d.mov" % jours, il_y_a=jours)
        self.o.chercher()
        trouves = {m: sorted(self.trouver(m)["fichiers"]) for m in (3, 6, 12, "x")}
        self.assertEqual(trouves[3], ["100.mov", "200.mov", "390.mov"])
        self.assertEqual(trouves[6], ["200.mov", "390.mov"])
        self.assertEqual(trouves[12], ["390.mov"])
        self.assertEqual(trouves["x"], trouves[6])

    def test_voisins_d_un_projet_en_cours(self):
        self.poser("Movies/Clip/rushes/cam1/a.mov")
        self.poser("Movies/Clip/montage.prproj", 100, il_y_a=2)
        self.poser("Movies/Fini/rushes/b.mov")
        self.poser("Movies/Fini/montage.prproj", 100)
        self.poser("Movies/notes.txt", 100, il_y_a=2)  # à la racine de Movies : ne dit rien
        self.poser("Downloads/lot/c.zip")
        self.poser("Downloads/lot/plus/bas/d.txt", 100, il_y_a=2)
        self.o.chercher()
        s = self.trouver()
        self.assertEqual((sorted(s["voisins"]), s["fichiers"]), (["a.mov", "c.zip"], ["b.mov"]))

    def test_un_paquet_est_un_seul_document(self):
        self.poser("Movies/Vieux.fcpbundle/a/x", 80000)
        self.poser("Movies/Vieux.fcpbundle/b/y", 80000)
        self.poser("Movies/Actuel.fcpbundle/a/x", 80000)
        self.poser("Movies/Actuel.fcpbundle/b/z", 100, il_y_a=3)
        self.o.chercher()
        self.assertEqual(self.trouver()["fichiers"], ["Vieux.fcpbundle"])
        ident = self.ident("Vieux.fcpbundle")
        self.poser("Movies/Vieux.fcpbundle/c", 9000)  # rouvert depuis la recherche
        self.assertEqual(self.o.jeter([ident])["echecs"], 1)
        os.unlink(os.path.join(self.maison, "Movies/Vieux.fcpbundle/c"))
        self.assertEqual(self.o.jeter([ident])["nombre"], 1)
        self.assertEqual(self.jetes, ["Movies/Vieux.fcpbundle"])

    def test_jeter(self):
        change = self.poser("Movies/change.mov")
        for nom in ("a", "b"):
            self.poser("Movies/%s.mov" % nom)
        self.o.chercher()
        idents = [self.ident(n) for n in ("change.mov", "a.mov")]
        octets(change, 120000)
        r = self.o.jeter(idents + ["o999999", "../../etc/passwd"])
        self.assertEqual((r["nombre"], r["echecs"], self.jetes), (1, 1, ["Movies/a.mov"]))
        self.assertEqual(self.trouver()["fichiers"].count("a.mov"), 0)
        self.assertEqual(self.o.jeter(idents[1:])["nombre"], 0)

    def test_les_doubles_se_trient_ailleurs(self):
        a = self.poser("Movies/a.mov")
        self.poser("Movies/b.mov")
        self.o.chercher()
        self.assertEqual(self.trouver(sauf={a})["fichiers"], ["b.mov"])
        self.assertEqual(self.o.trier(6, {a})["doubles"], 1)
        os.unlink(a)  # parti avec les doublons : plus rien à proposer
        self.assertEqual(self.trouver()["fichiers"], ["b.mov"])

    def test_une_precision_absente_n_arrete_rien(self):
        self.poser("Movies/a.mov")
        with mock.patch.object(oublies, "MAC", True), mock.patch.dict(
                sys.modules, {"Foundation": None}), mock.patch("sys.stderr"):
            self.o.chercher()
            fiche = [e for c in self.o.trier(6)["categories"] for e in c["elements"]]
        self.assertEqual([(e["nom"], e["icloud"]) for e in fiche], [("a.mov", False)])

    def test_liste_bornee(self):
        for i in range(5):
            self.poser("Movies/%d.mov" % i, 60000 + i * 10000)
        self.o.chercher()
        with mock.patch.object(oublies, "LISTE", 2):
            r = self.o.trier(6)
            self.assertEqual((self.trouver()["fichiers"], r["autres"]), (["4.mov", "3.mov"], 3))


class MontageVideo(unittest.TestCase):
    ADOBE = "Library/Application Support/Adobe/Common/"
    DISQUE = "Library/Caches/Adobe/After Effects/25.0/Adobe After Effects Disk Cache - mac.noindex"

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.maison, self.jetes, self.ouvertes = os.path.join(self.tmp, "moi"), [], set()
        self.avance = 400  # jours d'avance de l'horloge de Vigie sur les fichiers créés ici
        self.m = montage.Montage(self.maison, self.corbeille,
                                 lambda: time.time() + self.avance * 86400)
        for nom, valeur in (("MINI", 50000), ("applications_ouvertes", lambda: self.ouvertes)):
            m = mock.patch.object(montage, nom, valeur)
            m.start()
            self.addCleanup(m.stop)

    def corbeille(self, chemin):
        os.rename(chemin, os.path.join(self.tmp, "jete%d" % len(self.jetes)))
        self.jetes.append(os.path.relpath(chemin, self.maison))
        return True

    def poser(self, *chemins, taille=100000):
        for c in chemins:
            octets(os.path.join(self.maison, c), taille)

    def existe(self, chemin):
        return os.path.exists(os.path.join(self.maison, chemin))

    def trouver(self):
        r = self.m.chercher()
        return r, {e["nom"]: e for c in r["categories"] for e in c["elements"]}

    def test_trouve_les_caches_connus(self):
        self.poser(self.ADOBE + "Media Cache Files/a.cfa", self.ADOBE + "Peak Files/a.pek",
                   self.ADOBE + "Motion Graphics Templates/x.mogrt", self.DISQUE + "/x",
                   "Library/Caches/Adobe/After Effects/25.0/autre/x",
                   "Movies/CacheClip/projet/a.dvcc", "Movies/CacheClip/OptimizedMedia/b",
                   "Movies/ProxyMedia/c.mov", "Movies/.gallery/d.dpx", "Movies/rush.mov",
                   "Projets/Clip/Adobe Premiere Pro Video Previews/clip.PRV/e.mpeg",
                   "Projets/Clip/Adobe Premiere Pro Audio Previews/clip.PRV/e.cfa",
                   "Projets/Clip/Adobe Premiere Pro Auto-Save/clip.prproj",
                   "Projets/Clip/Adobe Premiere Pro Captured Audio/voix.wav")
        r, e = self.trouver()
        rendus, proxys = ([x["nom"] for x in c["elements"]] for c in r["categories"])
        self.assertEqual(sorted(rendus), [
            "After Effects, cache disque", "DaVinci Resolve, cache de rendu",
            "Premiere Pro et After Effects, cache média", "Premiere Pro, aperçus de « Clip »"])
        self.assertEqual(sorted(proxys),
                         ["DaVinci Resolve, OptimizedMedia", "DaVinci Resolve, ProxyMedia"])
        self.assertEqual([c["precoche"] for c in r["categories"]], [True, False])
        self.assertTrue(all(x["coche"] for x in e.values()))
        self.assertGreater(e["Premiere Pro et After Effects, cache média"]["octets"], 200000)
        self.assertEqual((r["ignores"], r["logiciels"]), ([], []))
        bilan = self.m.jeter([x["id"] for x in e.values()])
        self.assertEqual((bilan["nombre"], bilan["echecs"]), (6, 0))
        for garde in ("Movies/.gallery/d.dpx", "Movies/rush.mov",
                      "Projets/Clip/Adobe Premiere Pro Auto-Save/clip.prproj",
                      "Projets/Clip/Adobe Premiere Pro Captured Audio/voix.wav",
                      self.ADOBE + "Motion Graphics Templates/x.mogrt",
                      "Library/Caches/Adobe/After Effects/25.0/autre/x"):
            self.assertTrue(self.existe(garde), garde)
        for vide in (self.ADOBE + "Media Cache Files", "Movies/CacheClip", self.DISQUE):
            self.assertTrue(self.existe(vide), vide)
        self.assertEqual(self.trouver()[1], {})

    def test_projets_ranges_par_premiere(self):
        dossier = "Documents/Adobe/Premiere Pro/25.0/"
        self.poser(dossier + "Adobe Premiere Pro Video Previews/clip.PRV/a.mpeg",
                   dossier + "clip.prproj")
        _, e = self.trouver()
        self.assertEqual(list(e), ["Premiere Pro, aperçus de « 25.0 »"])
        self.assertEqual(self.m.jeter([x["id"] for x in e.values()])["nombre"], 1)
        self.assertEqual(self.jetes, [dossier + "Adobe Premiere Pro Video Previews"])
        self.assertTrue(self.existe(dossier + "clip.prproj"))

    def test_garder_les_medias_optimises(self):
        self.poser("Movies/.CacheClip/projet/a.dvcc", "Movies/.CacheClip/OptimizedMedia/b")
        _, e = self.trouver()
        self.assertEqual(self.m.jeter([e["DaVinci Resolve, cache de rendu"]["id"]])["nombre"], 1)
        self.assertEqual(self.jetes, ["Movies/.CacheClip/projet"])
        self.assertTrue(self.existe("Movies/.CacheClip/OptimizedMedia/b"))

    def test_logiciel_ouvert(self):
        self.poser("Movies/CacheClip/a", self.ADOBE + "Media Cache Files/a")
        self.ouvertes = {"com.adobe.acc.adobecreativecloud", "adobe", "creative cloud"}
        _, e = self.trouver()
        self.assertEqual(len(e), 2)  # l'assistant Creative Cloud ne compte pas
        self.ouvertes = {"com.blackmagic-design.davinciresolve", "com.adobe.premierepro.25"}
        bilan = self.m.jeter([x["id"] for x in e.values()])
        self.assertEqual((bilan["nombre"], bilan["echecs"], self.jetes), (0, 2, []))
        r, e = self.trouver()
        self.assertEqual((e, r["ignores"]), ({}, ["Adobe", "DaVinci Resolve"]))

    def test_servi_recemment_n_est_pas_coche(self):
        self.poser("Movies/CacheClip/a")
        self.avance = 5
        self.assertFalse(self.trouver()[1]["DaVinci Resolve, cache de rendu"]["coche"])

    def test_bibliotheques_seulement_mesurees(self):
        self.poser("Movies/Clip.fcpbundle/Jour 1/Render Files/High Quality Media/a.mov",
                   "Movies/Clip.fcpbundle/Jour 1/Transcoded Media/Proxy Media/b.mov",
                   "Movies/Clip.fcpbundle/Jour 1/Original Media/c.mov",
                   "Movies/Vide.fcpbundle/Jour 1/Original Media/c.mov",
                   "Movies/iMovie.imovielibrary/Film/Render Files/d.mov",
                   "Movies/CapCut/User Data/Cache/effect/e",
                   "Movies/CapCut/User Data/Projects/com.lveditor.draft/f")
        r, e = self.trouver()
        self.assertEqual(e, {})
        self.assertEqual({x["nom"]: (x["logiciel"], round(x["octets"], -5))
                          for x in r["logiciels"]}, {
            "Clip.fcpbundle": ("Final Cut Pro", 200000),
            "iMovie.imovielibrary": ("iMovie", 100000), "CapCut, cache": ("CapCut", 100000)})
        idents = [x["id"] for x in r["logiciels"]]
        self.assertEqual(self.m.jeter(idents + ["m999", "../x"]),
                         {"octets": 0, "nombre": 0, "echecs": 0})
        self.assertEqual(self.jetes, [])

    def test_ni_double_ni_oublie_ni_cache_ordinaire(self):
        self.poser("Movies/CacheClip/a", self.DISQUE + "/x", "Library/Caches/Autre/x",
                   "Projets/Adobe Premiere Pro Video Previews/b")
        self.assertEqual([c for c, _ in doublons.personnels(self.maison)], [])
        self.trouver()
        e = nettoyage.Entretien(self.maison, os.path.join(self.tmp, "rien"))
        for sauf, attendu in ((), ["Adobe", "Autre"]), (self.m.chemins(), ["Autre"]):
            noms = [x["nom"] for c in e.scanner(sauf)["categories"] for x in c["elements"]]
            self.assertEqual(sorted(noms), attendu)

    def test_disque_externe(self):
        ssd, bloque = (os.path.join(self.tmp, n) for n in ("ssd", "bloque"))
        for c in ("Film/CacheClip/a", "Film/CacheClip/OptimizedMedia/b", "Film/rush.mov",
                  "Adobe/Media Cache Files/a.cfa", "Adobe/Media Cache/b", "Divers/Media Cache/c",
                  "AE/Adobe After Effects Disk Cache - mac.noindex/x", "Users/moi/CacheClip/a",
                  "Film/Clip.fcpbundle/Jour/Render Files/r"):
            octets(os.path.join(ssd, c), 100000)
        self.poser("Movies/CacheClip/a")
        os.makedirs(os.path.join(bloque, "Backups.backupdb"))
        self.assertEqual(len(self.trouver()[1]), 1)  # sans choix, seulement ce Mac
        r = self.m.chercher([("SSD", ssd), ("Sauvegardes", bloque), ("Parti", ssd + "?")])
        lieux = sorted((e["nom"], e["lieu"]) for c in r["categories"] for e in c["elements"])
        self.assertEqual(lieux, [
            ("After Effects, cache disque", "SSD/AE"), ("DaVinci Resolve, OptimizedMedia",
                                                        "SSD/Film/CacheClip"),
            ("DaVinci Resolve, cache de rendu", "SSD/Film"),
            ("DaVinci Resolve, cache de rendu", "~/Movies"),
            ("Premiere Pro et After Effects, cache média", "SSD/Adobe")])
        self.assertEqual([x["nom"] for x in r["logiciels"]], ["Clip.fcpbundle"])
        self.assertEqual((r["refuses"], r["arrete"]), (["Sauvegardes", "Parti"], False))
        b = self.m.jeter([e["id"] for c in r["categories"] for e in c["elements"]])
        self.assertEqual((b["nombre"], b["echecs"]), (5, 0))
        for garde in ("Film/rush.mov", "Divers/Media Cache/c", "Users/moi/CacheClip/a"):
            self.assertTrue(os.path.exists(os.path.join(ssd, garde)), garde)

    def test_arreter_la_recherche(self):
        self.poser("Movies/CacheClip/a")
        with mock.patch.object(montage.externes, "ouvrir", lambda racine: self.m.arreter()):
            r = self.m.chercher([("SSD", self.maison)])
        self.assertTrue(r["arrete"])
        self.assertFalse(self.m.chercher()["arrete"])

    def test_lien_symbolique(self):
        self.poser("Documents/rushs/a")
        os.makedirs(os.path.join(self.maison, "Movies"))
        os.symlink(os.path.join(self.maison, "Documents/rushs"),
                   os.path.join(self.maison, "Movies/CacheClip"))
        self.assertEqual(self.trouver()[1], {})


class DisquesExternes(unittest.TestCase):
    USB = {"BusProtocol": "USB", "Internal": False, "RemovableMediaOrExternalDevice": True,
           "SolidState": True, "FilesystemType": "apfs", "VolumeName": "SSD",
           "VolumeUUID": "U-1", "ParentWholeDisk": "disk5",
           "APFSPhysicalStores": [{"APFSPhysicalStore": "disk4s2"}]}

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.ssd = os.path.join(self.tmp, "SSD")
        os.makedirs(self.ssd)
        self.montes, self.jetes = [("/dev/disk5s1", self.ssd, False)], []
        self.infos = {self.ssd: self.USB}
        for nom, valeur in (
                ("montes", lambda: self.montes), ("RELIRE", 0),
                ("lire_fiche", lambda e: disques.interpreter(self.infos[e], e))):
            m = mock.patch.object(disques, nom, valeur)
            m.start()
            self.addCleanup(m.stop)
        self.d = disques.Disques(lambda c: self.jetes.append(c) or os.unlink(c) or True)

    def attendre(self, condition):
        for _ in range(300):
            r = condition()
            if r:
                return r
            time.sleep(0.01)
        self.fail("rien n'est venu")

    def analyser(self):
        ident = self.attendre(self.d.lister)[0]["id"]
        self.assertTrue(self.d.analyser(ident))
        self.attendre(lambda: self.d.etat()["etat"] != "en_cours")
        return ident, self.d.etat()

    def test_interpreter(self):
        f = disques.interpreter(self.USB, "/Volumes/SSD")
        self.assertEqual((f["nom"], f["physique"], f["lien"], f["ssd"], f["format"], f["uuid"]),
                         ("SSD", "disk4", "USB", True, "APFS", "U-1"))
        cle = dict(self.USB, FilesystemType="exfat", ParentWholeDisk="disk6")
        del cle["APFSPhysicalStores"], cle["SolidState"]
        f = disques.interpreter(cle, "/Volumes/CLE", {"/Volumes/CLE"})
        self.assertEqual((f["physique"], f["ssd"], f["format"], f["sauvegarde"]),
                         ("disk6", False, "ExFAT", True))
        for a_taire in ({"BusProtocol": "Disk Image"},
                        {"Internal": True, "RemovableMediaOrExternalDevice": False}):
            self.assertIsNone(disques.interpreter(dict(self.USB, **a_taire), "/Volumes/X"))
        vide = disques.interpreter({}, "/Volumes/Sans nom")  # diskutil n'a rien répondu
        self.assertEqual((vide["nom"], vide["physique"]), ("Sans nom", None))

    def test_lister(self):
        autre = os.path.join(self.tmp, "Archives")
        os.makedirs(autre)
        self.montes.append(("/dev/disk5s2", autre, True))
        self.infos[autre] = dict(self.USB, VolumeName="Archives", VolumeUUID="U-2")
        self.attendre(lambda: len(self.d.lister()) == 2)
        archives, ssd = self.d.fiches(["U-1"])
        self.assertEqual((archives["nom"], archives["lecture_seule"], archives["voisins"],
                          archives["montage"]), ("Archives", True, ["SSD"], False))
        self.assertEqual((ssd["montage"], ssd["voisins"]), (True, ["Archives"]))
        self.assertNotIn("chemin", ssd)
        self.assertGreater(ssd["total"], 0)
        self.assertEqual(self.d.corbeilles(), [])  # rien lu, rien demandé à macOS
        self.assertEqual(self.d.pour_montage(["U-1", "U-2"]), [("SSD", self.ssd)])
        self.assertEqual(self.d.corbeilles(),
                         [os.path.join(self.ssd, ".Trashes", str(os.getuid()))])
        del self.montes[0]
        self.assertEqual([d["nom"] for d in self.d.lister()], ["Archives"])
        self.assertEqual(self.d.corbeilles(), [])

    def test_analyse(self):
        jetes = os.path.join(".Trashes", str(os.getuid()), "vieux")
        for chemin, taille in (("Films/a.mov", 900000), ("Films/2024/b.mov", 400000),
                               ("System/c.dyld", 700000), ("Divers/d", 100000),
                               (".Spotlight-V100/index", 600000), (jetes, 500000)):
            octets(os.path.join(self.ssd, chemin), taille)
        with mock.patch.object(nettoyage, "GROS_FICHIER", 300000):
            ident, e = self.analyser()
        self.assertEqual((e["etat"], e["disque"]), ("fini", ident))
        self.assertEqual([d["nom"] for d in e["dossiers"]],
                         ["Films", "System", "Corbeille", "Divers"])
        self.assertEqual([(f["nom"], f["lieu"]) for f in e["fichiers"]],
                         [("a.mov", "SSD/Films"), ("b.mov", "SSD/Films/2024")])
        cle = e["fichiers"][0]["id"]
        self.assertTrue(self.d.jeter(cle)["ok"])
        self.assertEqual(self.jetes, [os.path.join(self.ssd, "Films/a.mov")])
        self.assertFalse(self.d.jeter(cle)["ok"])
        self.d._corbeille = lambda c: False
        self.assertFalse(self.d.jeter(e["fichiers"][1]["id"])["ok"])
        self.assertTrue(os.path.exists(os.path.join(self.ssd, "Films/2024/b.mov")))

    def test_sauvegardes_intouchees(self):
        for nom in ("2026-12-01-101010.previous", "Backups.backupdb", "backup_manifest.plist"):
            os.makedirs(os.path.join(self.ssd, nom))
            _, e = self.analyser()
            self.assertIn("Time Machine", e["message"])
            os.rmdir(os.path.join(self.ssd, nom))
        self.assertFalse(disques.contient_des_sauvegardes(["2026-12-01 mariage", "Films"]))

    def test_acces_refuse_et_disque_parti(self):
        with mock.patch.object(disques.os, "listdir", side_effect=PermissionError):
            self.assertIn("Réglages Système", self.analyser()[1]["message"])
        with mock.patch.object(disques, "ouvrir", lambda racine: self.montes.clear()):
            self.assertIn("débranché", self.analyser()[1]["message"])

    def test_arreter(self):
        octets(os.path.join(self.ssd, "a/b"), 1000)
        with mock.patch.object(disques, "ouvrir", lambda racine: self.d.arreter()):
            self.assertEqual(self.analyser()[1]["etat"], "arrete")

    def test_ejecter(self):
        ident = self.attendre(self.d.lister)[0]["id"]
        lances = []

        def lancer(ligne, **_):
            lances.append(ligne[1:])
            return mock.Mock(returncode=self.code, stdout=self.sortie.encode())
        with mock.patch.object(disques.subprocess, "run", lancer):
            self.code, self.sortie = 1, (
                "Unmount of disk4 failed: at least one volume could not be unmounted\n"
                "Unmount was dissented by PID 512 (/Applications/Final Cut Pro.app/Contents/"
                "MacOS/Final Cut Pro)\nDissenter parent PPID 1 (/sbin/launchd)\n")
            r = self.d.ejecter(ident)
            self.assertEqual((r["ok"], r["court"]), (False, "Utilisé par Final Cut Pro"))
            self.code = 0
            self.assertTrue(self.d.ejecter(ident)["ok"])
        self.assertEqual(lances, [["eject", "disk4"]] * 2)  # le vrai disque, jamais « force »
        self.assertFalse(self.d.ejecter("v999")["ok"])

    def test_expliquer(self):
        def court(chemin, pid=77):
            return disques.expliquer("dissented by PID %d (%s)" % (pid, chemin))[0]
        self.assertEqual(court("/System/Library/x/mds_stores"), "Indexation en cours")
        self.assertEqual(court("/Applications/Outil (2).app/Contents/MacOS/x"),
                         "Utilisé par Outil (2)")
        self.assertEqual(court("/usr/bin/rsync"), "Utilisé par rsync")
        self.assertEqual(court("/usr/bin/python3", os.getpid()), "Lecture en cours")
        self.assertEqual(disques.expliquer("Volume failed to eject")[0], "En cours d'utilisation")

    def test_corbeille_du_disque(self):
        maison, sienne = os.path.join(self.tmp, "moi"), os.path.join(self.ssd, ".Trashes/1")
        os.makedirs(os.path.join(maison, ".Trash"))
        octets(os.path.join(sienne, "a"), 100000)
        e = nettoyage.Entretien(maison, os.path.join(self.tmp, "rien"))
        self.assertTrue(e.corbeille()["vide"])
        c = e.corbeille([sienne, os.path.join(self.tmp, "absente")])
        self.assertFalse(c["vide"])
        self.assertGreaterEqual(c["octets"], 100000)


class RestesDApplications(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.maison, self.racine = os.path.join(self.tmp, "moi"), os.path.join(self.tmp, "disque")
        self.jetes = []
        self.r = restes.Restes(self.maison, self.racine, self.corbeille)
        # Le Mac qui lance ces tests ne doit pas s'en mêler.
        for nom, valeur in (("commande", lambda *a, **k: b""),
                            ("applications_en_cours", lambda: set())):
            m = mock.patch.object(restes, nom, valeur)
            m.start()
            self.addCleanup(m.stop)
        m = mock.patch.object(self.r, "_connue_de_macos", lambda i: i in self.connues)
        self.connues = set()
        m.start()
        self.addCleanup(m.stop)

    def corbeille(self, chemin):
        os.rename(chemin, os.path.join(self.tmp, "jete%d" % len(self.jetes)))
        self.jetes.append(os.path.relpath(chemin, os.path.join(self.maison, "Library")))
        return True

    def installer(self, nom, ident, racine=None):
        dossier = os.path.join(racine or os.path.join(self.racine, "Applications"), nom, "Contents")
        os.makedirs(dossier)
        with open(os.path.join(dossier, "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleIdentifier": ident}, f)

    def laisser(self, *chemins, taille=200000, age_jours=90):
        for c in chemins:
            chemin = os.path.join(self.maison, "Library", c)
            octets(chemin, taille, age_jours)
            date = time.time() - age_jours * 86400
            if os.path.dirname(c).count("/"):
                os.utime(os.path.dirname(chemin), (date, date))

    def scanner(self):
        r = self.r.scanner()["categories"]
        return {c["cle"]: {e["identifiant"]: e for e in c["elements"]} for c in r}

    def test_un_reste_ne_compte_pas_aussi_comme_cache(self):
        self.laisser("Caches/com.spotify.client/x", "Caches/autre/x",
                     "Preferences/com.spotify.client.plist")
        self.scanner()
        e = nettoyage.Entretien(self.maison, os.path.join(self.tmp, "rien"))
        for sauf, attendu in ((), ["autre", "com.spotify.client"]), (self.r.chemins(), ["autre"]):
            noms = [x["nom"] for c in e.scanner(sauf)["categories"] for x in c["elements"]]
            self.assertEqual(sorted(noms), attendu)

    def test_trouve_ce_qui_reste(self):
        self.laisser("Preferences/com.spotify.client.plist", taille=2000)
        self.laisser("Caches/com.spotify.client/x", "Caches/com.spotify.client.helper/x",
                     "Application Support/Spotify/y", "Logs/autre/z")
        s = self.scanner()
        traces, donnees = s["traces"]["com.spotify.client"], s["donnees"]["com.spotify.client"]
        self.assertEqual(traces["lieux"], [
            "~/Library/Caches/com.spotify.client", "~/Library/Caches/com.spotify.client.helper",
            "~/Library/Preferences/com.spotify.client.plist"])
        self.assertEqual((donnees["nom"], donnees["lieux"]),
                         ("Spotify", ["~/Library/Application Support/Spotify"]))
        self.assertTrue(traces["coche"])
        r = self.r.jeter([traces["id"], "/etc", "r0"])
        self.assertEqual((r["nombre"], r["echecs"], len(self.jetes)), (1, 0, 3))
        self.assertTrue(os.path.exists(os.path.join(
            self.maison, "Library/Application Support/Spotify/y")))
        self.assertEqual(self.r.jeter([traces["id"]])["nombre"], 0)

    def test_laisse_ce_qui_peut_encore_servir(self):
        self.installer("Autre.app", "com.editeur.autre")
        self.installer("Rangé/Joueur.app", "tv.joueur.mac")
        self.installer("Synthe.component", "com.synthe.module",
                       os.path.join(self.racine, "Library/Audio/Plug-Ins/Components"))
        self.installer("Hote.app", "com.hote.app")
        self.installer("Aide.app", "org.aide.interne", os.path.join(
            self.racine, "Applications/Hote.app/Contents/Library/LoginItems"))
        octets(os.path.join(self.racine, "Library/PrivilegedHelperTools/com.outil.pilote"), 10)
        self.connues = {"com.ailleurs.app"}
        self.laisser(*("Application Support/%s/x" % i for i in (
            "com.apple.sharedfilelist", "com.editeur.disparue", "tv.joueur.mac", "com.synthe.prefs",
            "org.aide.interne", "com.outil.reglages", "com.ailleurs.app", "org.cups.PrintingPrefs",
            "fr.vigie.app", "draw.io", "Mes projets", "4AB.com.equipe.app", "sans-point")))
        self.assertEqual(self.scanner(), {"traces": {}, "donnees": {}})

    def test_nom_partage_avec_une_application_presente(self):
        self.installer("Notion.app", "notion.id")
        self.laisser("Preferences/com.tiers.Notion.plist", "Application Support/Notion/x")
        s = self.scanner()
        self.assertEqual(s["donnees"], {})
        self.assertEqual(s["traces"]["com.tiers.Notion"]["lieux"],
                         ["~/Library/Preferences/com.tiers.Notion.plist"])

    def test_petits_et_recents(self):
        self.laisser("Preferences/com.petit.app.plist", taille=3000)
        self.laisser("Caches/com.recent.app/x", "Preferences/com.recent.app.plist", age_jours=2)
        s = self.scanner()
        self.assertEqual(set(s["traces"]), {"com.recent.app"})
        self.assertFalse(s["traces"]["com.recent.app"]["coche"])

    def test_lancement_dont_le_programme_a_disparu(self):
        agents = os.path.join(self.maison, "Library/LaunchAgents")
        os.makedirs(agents)
        for ident, programme in (("com.parti.agent", "/Applications/Parti.app/x"),
                                 ("com.present.agent", sys.executable), ("com.vague.agent", "sh")):
            with open(os.path.join(agents, ident + ".plist"), "wb") as f:
                plistlib.dump({"Label": ident, "ProgramArguments": [programme, "-x"]}, f)
        self.assertEqual(set(self.scanner()["traces"]), {"com.parti.agent"})

    def test_reinstallee_entre_temps(self):
        self.laisser("Caches/com.spotify.client/x", "HTTPStorages/com.spotify.client/x")
        ident = self.scanner()["traces"]["com.spotify.client"]["id"]
        self.installer("Spotify.app", "com.spotify.client")
        self.assertEqual(self.r.jeter([ident]), {"octets": 0, "nombre": 0, "echecs": 1})
        self.assertEqual(self.jetes, [])

    def test_lien_symbolique(self):
        self.laisser("Preferences/com.spotify.client.plist")
        octets(os.path.join(self.maison, "Documents/a"), 300000)
        os.makedirs(os.path.join(self.maison, "Library/Application Support"))
        os.symlink(os.path.join(self.maison, "Documents"),
                   os.path.join(self.maison, "Library/Application Support/Spotify"))
        self.assertEqual(self.scanner()["donnees"], {})


class MiseAJour(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.maj = maj.MiseAJour(os.path.join(self.tmp, "Application Support"))

    def essayer(self, version=None, script="exit 3"):
        """Publie une fausse archive et renvoie le message affiché."""
        source = os.path.join(self.tmp, "depot-Principal")
        os.makedirs(os.path.join(source, "vigie"), exist_ok=True)
        with open(os.path.join(source, "installer.sh"), "w") as f:
            f.write(script)
        with open(os.path.join(source, "vigie", "__init__.py"), "w") as f:
            f.write('"""x"""\n\nVERSION = "%s"\n' % version if version else "")
        archive = os.path.join(self.tmp, "a.tar.gz")
        with tarfile.open(archive, "w:gz") as t:
            t.add(source, "depot-Principal")
        with mock.patch.object(maj, "ARCHIVE", "file://" + archive):
            return self.maj.lancer()["message"]

    def test_numeros(self):
        self.assertGreater(maj.numero("1.10"), maj.numero("1.9"))

    def test_deja_a_jour_n_installe_rien(self):
        temoin = os.path.join(self.tmp, "temoin")
        for version in (VERSION, "0.9"):
            self.assertIn("est à jour", self.essayer(version, "touch '%s'" % temoin))
        self.assertFalse(os.path.exists(temoin))

    def test_version_recente_lance_son_installateur(self):
        temoin = os.path.join(self.tmp, "temoin")
        message = self.essayer("99.0", "touch '%s'; exit 3" % temoin)
        self.assertTrue(os.path.exists(temoin))
        self.assertIn("reste en place", message)  # l'installateur a rendu la main

    def test_archive_incomplete(self):
        self.assertIn("incomplète", self.essayer())

    def test_pas_de_connexion(self):
        with mock.patch.object(maj, "ARCHIVE", "http://127.0.0.1:1/a"):
            self.assertIn("joindre GitHub", self.maj.lancer()["message"])

    def chercher(self, contenu):
        """Publie une liste de nouveautés et renvoie (réponse, numéros à installer)."""
        fichier = os.path.join(self.tmp, "n.json")
        with open(fichier, "w", encoding="utf-8") as f:
            f.write(contenu if isinstance(contenu, str) else json.dumps(contenu))
        with mock.patch.object(maj, "NOUVEAUTES", "file://" + fichier):
            return self.maj.chercher(), [n["version"] for n in self.maj.publiees]

    def test_nouvelles_versions(self):
        n = [{"version": v, "points": ["Texte."]} for v in ("0.9", VERSION, "99.2", "99.10")]
        self.assertEqual(self.chercher(n), (True, ["99.10", "99.2"]))
        self.assertEqual(self.chercher(n[:2]), (True, []))

    def test_liste_illisible(self):
        self.chercher([{"version": "99.0", "points": ["a"]}])
        for texte in ("", "<html>", "{}", "[]", "[" * 100000, '[1, {"version": "x"}]'):
            self.assertEqual(self.chercher(texte), (False, ["99.0"]), texte[:20])
        with mock.patch.object(maj, "NOUVEAUTES", "http://127.0.0.1:1/a"):
            self.assertFalse(self.maj.chercher())

    def test_liste_deformee(self):
        lue = maj.nouveautes(json.dumps([
            {"version": "99.0", "points": ["a" * 5000, 3, "  ", None, " b "] + ["c"] * 50},
            {"version": 99.1, "points": ["a"]}, {"version": "99.2; rm", "points": []},
            {"version": "99.3", "points": "a"}, None]))
        self.assertEqual([n["version"] for n in lue], ["99.0"])
        self.assertEqual((len(lue[0]["points"][0]), lue[0]["points"][1]), (300, "b"))
        self.assertLessEqual(len(lue[0]["points"]), 8)

    def test_nouveautes_de_cette_version(self):
        with open(os.path.join(os.path.dirname(maj.__file__), "nouveautes.json"),
                  encoding="utf-8") as f:
            liste = json.load(f)
        self.assertEqual(liste[0]["version"], VERSION)  # à décrire avant de publier
        self.assertEqual(liste, maj.nouveautes(json.dumps(liste)))
        self.assertEqual(maj.nouveautes_installees(), liste[0]["points"][0])

    def test_deja_a_jour_retire_l_annonce(self):
        self.chercher([{"version": "99.0", "points": ["a"]}])
        self.essayer(VERSION)
        self.assertEqual(self.maj.publiees, [])

    def test_depot_prive(self):
        class Refus(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_error(404)

            def log_message(self, *_):
                pass
        serveur = HTTPServer(("127.0.0.1", 0), Refus)
        self.addCleanup(serveur.server_close)
        threading.Thread(target=serveur.handle_request, daemon=True).start()
        with mock.patch.object(maj, "ARCHIVE", "http://127.0.0.1:%d/a" % serveur.server_port), \
                mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"}):
            self.assertIn("public", self.maj.lancer()["message"])


if __name__ == "__main__":
    unittest.main()
