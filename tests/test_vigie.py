"""Lancer avec : python3 -m unittest discover tests"""

import json
import os
import plistlib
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
from vigie import VERSION, maj, mesures, nettoyage  # noqa: E402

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
        self.assertLess(r["dossiers"][0]["octets"], 1000000)

    def test_dossier_de_caches_illisible(self):
        with mock.patch.object(os, "listdir", side_effect=PermissionError(1, "refus")):
            self.assertEqual(self.e._vider(self.chemin()), 1)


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
