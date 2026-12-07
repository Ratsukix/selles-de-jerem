#!/usr/bin/env python3
"""Tests automatisés du CMS Les Selles de Jerem."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import yaml

BASE_CMS = Path(__file__).resolve().parent.parent
RACINE = BASE_CMS if (BASE_CMS / "img").is_dir() else BASE_CMS.parent   # dossier du dépôt (index.html et img/)
SCRIPTS_DIR = BASE_CMS / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import generer  # noqa: E402
import reduire_photos  # noqa: E402


class TestCMS(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-cms-"))
        self.cms = self.tmp / "cms"
        self.cms.mkdir()
        shutil.copytree(BASE_CMS / "modele", self.cms / "modele")
        shutil.copytree(BASE_CMS / "contenu", self.cms / "contenu")
        self.img_dir = self.cms / "img"
        shutil.copytree(RACINE / "img", self.img_dir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_identite_octet_par_octet(self) -> None:
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        original = (RACINE / "index.html").read_bytes()
        self.assertEqual(sortie.read_bytes(), original)

    def test_modifier_un_titre(self) -> None:
        generer.generer_html(self.cms, img_dir=self.img_dir)
        avant = (self.cms / "index.html").read_text(encoding="utf-8")

        accueil_path = self.cms / "contenu" / "accueil.yml"
        data = yaml.safe_load(accueil_path.read_text(encoding="utf-8"))
        ancien_titre = data["heros"]["titre"]
        nouveau_titre = "Selles sur mesure en Bourgogne"
        data["heros"]["titre"] = nouveau_titre
        accueil_path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

        generer.generer_html(self.cms, img_dir=self.img_dir)
        apres = (self.cms / "index.html").read_text(encoding="utf-8")
        self.assertEqual(apres, avant.replace(f"<h1>{ancien_titre}</h1>", f"<h1>{nouveau_titre}</h1>"))

    def test_piece_3_photos(self) -> None:
        galerie_path = self.cms / "contenu" / "galerie.yml"
        data = yaml.safe_load(galerie_path.read_text(encoding="utf-8"))
        data["pieces"].append({
            "titre": "Ducati Monster",
            "descriptif": "Selle sur mesure",
            "format": "normal",
            "photos": ["img/ktm-1.jpg", "img/ktm-2.jpg", "img/gsxf.jpg"],
            "alt": "Selle Ducati",
        })
        galerie_path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        html_out = sortie.read_text(encoding="utf-8")
        self.assertIn('<span class="nb">3 photos</span>', html_out)
        self.assertIn("<strong>Ducati Monster</strong>", html_out)

    def test_titre_vide_ignore(self) -> None:
        galerie_path = self.cms / "contenu" / "galerie.yml"
        data = yaml.safe_load(galerie_path.read_text(encoding="utf-8"))
        nb_avant = len(data["pieces"])
        data["pieces"].insert(0, {
            "titre": "   ",
            "descriptif": "Invalide",
            "format": "normal",
            "photos": ["img/ktm-1.jpg"],
            "alt": "test",
        })
        galerie_path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        html_out = sortie.read_text(encoding="utf-8")
        self.assertEqual(html_out.count('class="piece'), nb_avant)

    def test_yaml_casse_laisse_index_intact(self) -> None:
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        avant = sortie.read_bytes()
        (self.cms / "contenu" / "accueil.yml").write_text("heros:\n  titre: [cassé\n", encoding="utf-8")

        with self.assertRaises(generer.ErreurGeneration):
            generer.generer_html(self.cms, img_dir=self.img_dir)
        self.assertEqual(sortie.read_bytes(), avant)

    def test_echappement_html_et_apostrophe(self) -> None:
        accueil_path = self.cms / "contenu" / "accueil.yml"
        data = yaml.safe_load(accueil_path.read_text(encoding="utf-8"))
        data["heros"]["titre"] = "L'atelier & <création> > top"
        accueil_path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        html_out = sortie.read_text(encoding="utf-8")
        self.assertIn("<h1>L'atelier &amp; &lt;création&gt; &gt; top</h1>", html_out)

    def test_photo_introuvable_erreur(self) -> None:
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        avant = sortie.read_bytes()

        galerie_path = self.cms / "contenu" / "galerie.yml"
        data = yaml.safe_load(galerie_path.read_text(encoding="utf-8"))
        data["pieces"][0]["photos"] = ["img/inexistante.jpg"]
        galerie_path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

        with self.assertRaises(generer.ErreurGeneration):
            generer.generer_html(self.cms, img_dir=self.img_dir)
        self.assertEqual(sortie.read_bytes(), avant)

    def test_longueur_max_depassee(self) -> None:
        accueil_path = self.cms / "contenu" / "accueil.yml"
        data = yaml.safe_load(accueil_path.read_text(encoding="utf-8"))
        data["heros"]["titre"] = "A" * 121
        accueil_path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

        with self.assertRaises(generer.ErreurGeneration):
            generer.generer_html(self.cms, img_dir=self.img_dir)

    def test_option_verifier_necrit_pas(self) -> None:
        cible = self.cms / "index.html"
        self.assertFalse(cible.exists())
        generer.generer_html(self.cms, img_dir=self.img_dir, verifier_seulement=True)
        self.assertFalse(cible.exists())

    def test_lecteur_yaml_secours(self) -> None:
        texte = (self.cms / "contenu" / "galerie.yml").read_text(encoding="utf-8")
        donnees_secours = generer._parser_yaml_simple(texte)
        donnees_pyyaml = yaml.safe_load(texte)
        self.assertEqual(donnees_secours, donnees_pyyaml)

    def test_reduire_photos_et_idempotence(self) -> None:
        # Créer une grande image PNG (> 1800 px) référencée dans galerie.yml
        grande_png = self.img_dir / "grande-test.png"
        Image.new("RGB", (2400, 1200), (180, 60, 40)).save(grande_png, format="PNG")

        galerie_path = self.cms / "contenu" / "galerie.yml"
        data = yaml.safe_load(galerie_path.read_text(encoding="utf-8"))
        data["pieces"][0]["photos"].append("img/grande-test.png")
        galerie_path.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

        nb1, nb_yml1 = reduire_photos.reduire_dossier(self.img_dir, self.cms / "contenu")
        self.assertGreaterEqual(nb1, 1)
        self.assertEqual(nb_yml1, 1)
        self.assertFalse(grande_png.exists())
        cible_jpg = self.img_dir / "grande-test.jpg"
        self.assertTrue(cible_jpg.is_file())
        with Image.open(cible_jpg) as im:
            self.assertEqual(max(im.size), 1800)
        self.assertIn("img/grande-test.jpg", galerie_path.read_text(encoding="utf-8"))

        # 2e passage : idempotent
        nb2, nb_yml2 = reduire_photos.reduire_dossier(self.img_dir, self.cms / "contenu")
        self.assertEqual(nb2, 0)
        self.assertEqual(nb_yml2, 0)

    def _artisan(self, **champs) -> None:
        chemin = self.cms / "contenu" / "accueil.yml"
        data = yaml.safe_load(chemin.read_text(encoding="utf-8"))
        data["artisan"].update(champs)
        chemin.write_text(yaml.dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def test_photo_artisan_vide_page_inchangee(self) -> None:
        self._artisan(photo="", photo_alt="ignorée")
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        self.assertEqual(sortie.read_bytes(), (RACINE / "index.html").read_bytes())

    def test_photo_artisan_verticale(self) -> None:
        Image.new("RGB", (900, 1600), (120, 80, 40)).save(self.img_dir / "essai-portrait.jpg")  # format iPhone vertical
        self._artisan(photo="img/essai-portrait.jpg", photo_alt='Jérémy & son "atelier"')
        html_out = generer.generer_html(self.cms, img_dir=self.img_dir).read_text(encoding="utf-8")
        self.assertIn('<img class="portrait" src="img/essai-portrait.jpg" alt="Jérémy &amp; son &quot;atelier&quot;" loading="lazy">', html_out)
        self.assertEqual(html_out.count('class="portrait"'), 1)
        self.assertIn("Moi, c'est Jérémy", html_out)

    def test_photo_artisan_sans_description(self) -> None:
        Image.new("RGB", (1600, 900), (10, 10, 10)).save(self.img_dir / "essai-paysage.png")
        self._artisan(photo="/img/essai-paysage.png", photo_alt="")
        html_out = generer.generer_html(self.cms, img_dir=self.img_dir).read_text(encoding="utf-8")
        self.assertIn('src="img/essai-paysage.png" alt="Jérémy, artisan sellier"', html_out)

    def test_photo_artisan_introuvable_erreur(self) -> None:
        self._artisan(photo="img/absente.jpg")
        avant = (self.cms / "index.html").read_bytes() if (self.cms / "index.html").exists() else None
        with self.assertRaises(generer.ErreurGeneration):
            generer.generer_html(self.cms, img_dir=self.img_dir)
        apres = (self.cms / "index.html").read_bytes() if (self.cms / "index.html").exists() else None
        self.assertEqual(avant, apres)

    def test_matieres_panneau(self) -> None:
        """Photos allégées, miniatures, fiches masquées ou incomplètes ignorées sans bloquer le site."""
        photos, fiches = self.img_dir / "matieres", self.cms / "contenu" / "matieres"
        photos.mkdir(exist_ok=True)
        fiches.mkdir(exist_ok=True)
        for ancienne in fiches.glob("*.yml"):
            ancienne.unlink()
        exif = Image.Exif()
        exif[0x010F] = "AppareilTest"
        Image.new("RGB", (3000, 2000), (90, 20, 20)).save(photos / "grande.jpg", exif=exif)
        Image.new("RGBA", (500, 400), (0, 80, 0, 200)).save(photos / "verte.png")
        (photos / "cassee.jpg").write_bytes(b"pas une image")

        def fiche(nom_fichier: str, **champs) -> None:
            (fiches / nom_fichier).write_text(yaml.safe_dump(champs, allow_unicode=True), encoding="utf-8")

        fiche("a.yml", nom="Rouge R1", photo="img/matieres/grande.jpg", categorie="Cuir")
        fiche("b.yml", nom="Verte <V2>", photo="img/matieres/verte.png", categorie="Cuir", disponible=True)
        fiche("c.yml", nom="Masquée", photo="img/matieres/grande.jpg", disponible=False)
        fiche("d.yml", nom="Sans photo", photo="img/matieres/absente.jpg")
        reduire_photos.reduire_dossier(self.img_dir, self.cms / "contenu")
        with Image.open(photos / "grande.jpg") as im:
            self.assertEqual(max(im.size), 1200)
            self.assertEqual(len(im.getexif()), 0)
        self.assertFalse((photos / "verte.png").exists())
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        liste = json.loads((sortie.parent / "matieres.json").read_text(encoding="utf-8"))
        self.assertEqual([m["nom"] for m in liste], ["Rouge R1", "Verte <V2>"])
        self.assertEqual(liste[1]["photo"], "img/matieres/verte.jpg")
        for m in liste:
            with Image.open(self.cms / m["mini"]) as im:
                self.assertEqual(im.size, (360, 360))
        fiche("b.yml", nom="Verte <V2>", photo="img/matieres/verte.png", categorie="Cuir")   # fiche enregistrée après la conversion
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        self.assertEqual(len(json.loads((sortie.parent / "matieres.json").read_text(encoding="utf-8"))), 2)
        (photos / "verte.jpg").unlink()
        reduire_photos.reduire_dossier(self.img_dir, self.cms / "contenu")
        self.assertEqual(len(list((photos / "mini").glob("*.jpg"))), 1)

    def test_champs_facultatifs_des_matieres(self) -> None:
        photo = next((self.img_dir / "matieres").glob("*.jpg"))
        fiches = self.cms / "contenu" / "matieres"
        styles = ["Vintage", "cross", "routière", "X" * 40, *(f"style {n}" for n in range(6))]
        trop_de_styles = ", ".join(["' Vintage '", "vintage", "''", *styles[1:3], "X" * 41, *styles[4:], "en trop"])
        cas = {
            "absents": "",
            "vides": "matiere_type:\nstyles: []\nspecificite: []\nreco: null\ncoup_de_coeur:\n",
            "inconnus": "matiere_type: plastique\nreco: [toit, flancs, flancs, assise pilote]\n",
            "vrai": f"matiere_type: cuir\nstyles: [{trop_de_styles}]\nspecificite: [grainé, Grainé, perforé]\ncoup_de_coeur: true\n",
            "faux": "matiere_type: simili cuir\ncoup_de_coeur: false\nreco:\n  - passepoil\n",
            "antiderapant": "matiere_type: anti-dérapant\n",
            "texte-false": 'coup_de_coeur: "false"\nstyles:\n  - custom\n  - Custom\n',
            "texte-true": 'coup_de_coeur: "true"\n',
        }
        for nom, champs in cas.items():
            (fiches / f"{nom}.yml").write_text(
                f"nom: {nom}\nphoto: img/matieres/{photo.name}\n{champs}", encoding="utf-8"
            )

        def meta(**champs):
            return {"matiere_type": None, "styles": [], "specificite": [], "reco": [], **champs}

        cles = ("matiere_type", "styles", "specificite", "reco", "coup_de_coeur")
        attendu = {
            "absents": meta(),
            "vides": meta(),
            "inconnus": meta(reco=["flancs", "assise pilote"]),
            "vrai": meta(matiere_type="cuir", styles=styles, specificite=["grainé", "perforé"], coup_de_coeur=True),
            "faux": meta(matiere_type="simili cuir", reco=["passepoil"]),
            "antiderapant": meta(matiere_type="anti-dérapant"),
            "texte-false": meta(styles=["custom"]),
            "texte-true": meta(),
        }
        for lecteur in (yaml, None):
            with self.subTest(lecteur=lecteur), patch.object(generer, "_pyyaml", lecteur):
                messages = io.StringIO()
                with redirect_stderr(messages):
                    sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
                entrees = json.loads((sortie.parent / "matieres.json").read_text(encoding="utf-8"))
                self.assertEqual({
                    entree["id"]: {champ: entree[champ] for champ in cles if champ in entree}
                    for entree in entrees if entree["id"] in cas
                }, attendu)
                self.assertIn("matiere_type ('plastique')", messages.getvalue())
                self.assertIn("reco ('toit')", messages.getvalue())
                self.assertIn("coup_de_coeur ('true')", messages.getvalue())

    def test_panneaux_fils_et_surpiqures(self) -> None:
        """Même fonctionnement que les matières ; « Aucune » et « Autre » entourent toujours les surpiqûres."""
        for panneau in ("fils", "surpiqures"):
            photos, fiches = self.img_dir / panneau, self.cms / "contenu" / panneau
            photos.mkdir(exist_ok=True)
            fiches.mkdir(exist_ok=True)
            for ancienne in fiches.glob("*.yml"):
                ancienne.unlink()
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        lire = lambda n: json.loads((sortie.parent / n).read_text(encoding="utf-8"))
        self.assertEqual(lire("fils.json"), [])
        self.assertEqual([x["id"] for x in lire("surpiqures.json")], ["aucune", "autre"])
        for panneau in ("fils", "surpiqures"):
            Image.new("RGB", (2000, 1500), (10, 10, 90)).save(self.img_dir / panneau / "bleu.png")
            (self.cms / "contenu" / panneau / "a.yml").write_text(
                yaml.safe_dump({"nom": "Bleu", "photo": f"img/{panneau}/bleu.png", "legende": "Essai"}, allow_unicode=True), encoding="utf-8")
        reduire_photos.reduire_dossier(self.img_dir, self.cms / "contenu")
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        self.assertEqual([x["nom"] for x in lire("fils.json")], ["Bleu"])
        self.assertEqual([x["id"] for x in lire("surpiqures.json")], ["aucune", "a", "autre"])
        for fichier, taille in (("fils.json", (480, 360)), ("surpiqures.json", (480, 360))):
            entree = next(x for x in lire(fichier) if x["id"] == "a")
            self.assertTrue(entree["photo"].endswith("bleu.jpg"))
            with Image.open(self.cms / entree["mini"]) as im:
                self.assertEqual(im.size, taille)

    def test_cli_code_sortie_erreur(self) -> None:
        res = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "generer.py"), "--verifier"],
            cwd=str(BASE_CMS),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0)

    def test_partenaires_vide_et_absent(self) -> None:
        """Section cachée et JSON vide quand contenu/partenaires est vide ou absent."""
        dossier = self.cms / "contenu" / "partenaires"
        dossier.mkdir(exist_ok=True)
        for f in dossier.glob("*.yml"):
            f.unlink()
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        self.assertEqual(json.loads((sortie.parent / "partenaires.json").read_text(encoding="utf-8")), [])
        self.assertNotIn("Ils me font confiance", sortie.read_text(encoding="utf-8"))

        shutil.rmtree(dossier)
        sortie = generer.generer_html(self.cms, img_dir=self.img_dir)
        self.assertEqual(json.loads((sortie.parent / "partenaires.json").read_text(encoding="utf-8")), [])
        self.assertNotIn("Ils me font confiance", sortie.read_text(encoding="utf-8"))

    def test_partenaires_validation_liens_doublons_et_ordre(self) -> None:
        """Liens http/javascript refusés, doublons filtrés, valeurs inconnues non bloquantes, tri par ordre."""
        logos = self.img_dir / "partenaires"
        logos.mkdir(exist_ok=True)
        Image.new("RGB", (240, 120), (200, 60, 40)).save(logos / "a.png")
        Image.new("RGB", (240, 120), (40, 120, 200)).save(logos / "b.png")
        fiches = self.cms / "contenu" / "partenaires"
        fiches.mkdir(exist_ok=True)
        for f in fiches.glob("*.yml"):
            f.unlink()

        (fiches / "01-http.yml").write_text(
            "nom: Lien HTTP\nlogo: img/partenaires/a.png\nlien: http://example.org\n", encoding="utf-8"
        )
        (fiches / "02-js.yml").write_text(
            "nom: Lien JS\nlogo: img/partenaires/a.png\nlien: javascript:alert(1)\n", encoding="utf-8"
        )
        (fiches / "03-b.yml").write_text(
            "nom: Garage B\nlogo: img/partenaires/b.png\nlien: https://garage-b.example.org\nordre: 2\nchamp_inconnu: x\n",
            encoding="utf-8",
        )
        (fiches / "04-a.yml").write_text(
            "nom: Atelier A\nlogo: img/partenaires/a.png\nlien: https://atelier-a.example.org\nordre: 1\n",
            encoding="utf-8",
        )
        (fiches / "05-doublon-nom.yml").write_text(
            "nom: atelier a\nlogo: img/partenaires/b.png\nlien: https://autre.example.org\n", encoding="utf-8"
        )
        (fiches / "06-doublon-lien.yml").write_text(
            "nom: Autre Nom\nlogo: img/partenaires/b.png\nlien: https://garage-b.example.org/\n", encoding="utf-8"
        )
        (fiches / "07-ordre-invalide.yml").write_text(
            "nom: Sans Ordre Valide\nlogo: img/partenaires/a.png\nlien: https://sans-ordre.example.org\nordre: abc\n",
            encoding="utf-8",
        )

        messages = io.StringIO()
        with redirect_stderr(messages):
            sortie = generer.generer_html(self.cms, img_dir=self.img_dir)

        liste = json.loads((sortie.parent / "partenaires.json").read_text(encoding="utf-8"))
        self.assertEqual([p["nom"] for p in liste], ["Atelier A", "Garage B", "Sans Ordre Valide"])
        err = messages.getvalue()
        self.assertIn("http://example.org", err)
        self.assertIn("javascript:alert(1)", err)
        self.assertIn("Doublon ignoré", err)
        self.assertIn("champ_inconnu", err)
        self.assertIn("ordre ('abc')", err)

        html_out = sortie.read_text(encoding="utf-8")
        self.assertIn("Ils me font confiance", html_out)
        self.assertIn('href="https://atelier-a.example.org" target="_blank" rel="noopener noreferrer"', html_out)
        self.assertIn('alt="Atelier A"', html_out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
