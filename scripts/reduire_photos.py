#!/usr/bin/env python3
"""Réduit les photos trop grandes ou trop lourdes dans img/ (idempotent)."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from generer import PANNEAUX, nom_miniature

MAX_COTE = 1800
MAX_POIDS = 600 * 1024  # 600 Ko
QUALITE_JPEG = 82
EXTENSIONS_IMAGE = {".jpg", ".jpeg", ".png"}
# Photos des panneaux (img/matieres/, img/fils/, img/surpiqures/) : plus petites, informations de la photo (lieu, appareil)
# retirées, miniature à la taille du panneau.
PANNEAU_COTE = 1200
PANNEAU_POIDS = 300 * 1024
EXTENSIONS_PANNEAU = EXTENSIONS_IMAGE | {".webp"}


def _vers_rgb(im: Image.Image) -> Image.Image:
    """Convertit une image en RGB en gérant la transparence."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        fond = Image.new("RGB", im.size, (255, 255, 255))
        rgba = im.convert("RGBA")
        fond.paste(rgba, mask=rgba.split()[3])
        return fond
    if im.mode != "RGB":
        return im.convert("RGB")
    return im


def _mettre_a_jour_yaml(contenu_dir: Path, remplacements: dict[str, str]) -> list[Path]:
    """Met à jour les chemins d'images renommées dans contenu/*.yml."""
    if not remplacements or not contenu_dir.is_dir():
        return []
    modifies: list[Path] = []
    for yml in sorted(contenu_dir.rglob("*.yml")):
        texte = yml.read_text(encoding="utf-8")
        nouveau = texte
        for ancien, cible in remplacements.items():
            nouveau = nouveau.replace(ancien, cible)
        if nouveau != texte:
            yml.write_text(nouveau, encoding="utf-8")
            modifies.append(yml)
    return modifies


def reduire_dossier(img_dir: Path, contenu_dir: Path) -> tuple[int, int]:
    """Parcourt img_dir et optimise les images dépassant 1800 px ou 600 Ko."""
    if not img_dir.is_dir():
        raise FileNotFoundError(f"Dossier d'images introuvable : {img_dir}")

    nb_reduites = 0
    remplacements: dict[str, str] = {}

    for chemin in sorted(img_dir.iterdir()) + [p for nom in PANNEAUX for p in _photos_panneau(img_dir, nom)]:
        panneau = chemin.parent != img_dir
        if not chemin.is_file() or chemin.suffix.lower() not in (EXTENSIONS_PANNEAU if panneau else EXTENSIONS_IMAGE):
            continue
        max_cote, max_poids = (PANNEAU_COTE, PANNEAU_POIDS) if panneau else (MAX_COTE, MAX_POIDS)

        poids = chemin.stat().st_size
        try:
            im_orig = Image.open(chemin)
            im_orig.load()
        except Exception as exc:
            if not panneau:
                raise
            print(f"Photo illisible, ignorée : {chemin.name} ({exc})", file=sys.stderr)
            continue
        with im_orig:
            a_convertir = panneau and chemin.suffix.lower() not in {".jpg", ".jpeg"}
            infos = panneau and len(im_orig.getexif()) > 0
            im = ImageOps.exif_transpose(im_orig)
            largeur, hauteur = im.size
            plus_grand = max(largeur, hauteur)

            if plus_grand <= max_cote and poids <= max_poids and not a_convertir and not infos:
                continue

            if plus_grand > max_cote:
                echelle = max_cote / plus_grand
                nouvelle_taille = (
                    max(1, round(largeur * echelle)),
                    max(1, round(hauteur * echelle)),
                )
                im = im.resize(nouvelle_taille, Image.Resampling.LANCZOS)

            im_rgb = _vers_rgb(im)
            est_png = chemin.suffix.lower() == ".png" or a_convertir   # à enregistrer sous un nom en .jpg

            if est_png:
                cible = chemin.with_suffix(".jpg")
                compteur = 1
                while cible.exists() and cible != chemin:
                    cible = chemin.with_name(f"{chemin.stem}-{compteur}.jpg")
                    compteur += 1
            else:
                cible = chemin

            fd, tmp_path = tempfile.mkstemp(prefix=".img-", suffix=".jpg", dir=str(chemin.parent))
            os.close(fd)
            try:
                im_rgb.save(tmp_path, format="JPEG", quality=QUALITE_JPEG, optimize=True)
                os.replace(tmp_path, cible)
            except Exception:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
                raise

        if est_png and cible != chemin:
            chemin.unlink()
            remplacements[f"img/{chemin.relative_to(img_dir).as_posix()}"] = f"img/{cible.relative_to(img_dir).as_posix()}"

        nb_reduites += 1

    yml_modifies = _mettre_a_jour_yaml(contenu_dir, remplacements)
    for nom, taille in PANNEAUX.items():
        _fabriquer_miniatures(img_dir, nom, taille)
    return nb_reduites, len(yml_modifies)


def _photos_panneau(img_dir: Path, nom: str) -> list[Path]:
    """Toutes les photos de img/<panneau>/ (sous-dossiers compris), sans les miniatures."""
    base = img_dir / nom
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*")
                  if p.is_file() and p.suffix.lower() in EXTENSIONS_PANNEAU and p.relative_to(base).parts[0] != "mini")


def _fabriquer_miniatures(img_dir: Path, nom: str, taille: tuple[int, int]) -> None:
    """Miniature de chaque photo d'un panneau ; retire les miniatures sans photo."""
    voulues: set[Path] = set()
    for photo in _photos_panneau(img_dir, nom):
        cible = img_dir.parent / nom_miniature(f"img/{photo.relative_to(img_dir).as_posix()}")
        try:
            with Image.open(photo) as im:
                mini = ImageOps.fit(_vers_rgb(ImageOps.exif_transpose(im)), taille, Image.Resampling.LANCZOS)
        except Exception as exc:
            print(f"Miniature impossible : {photo.name} ({exc})", file=sys.stderr)
            continue
        cible.parent.mkdir(parents=True, exist_ok=True)
        mini.info.clear()
        mini.save(cible, format="JPEG", quality=78, optimize=True)
        voulues.add(cible)
    dossier = img_dir / nom / "mini"
    if dossier.is_dir():
        for ancienne in dossier.glob("*.jpg"):
            if ancienne not in voulues:
                ancienne.unlink()


def main() -> None:
    base_cms = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Optimise les photos dans img/.")
    parser.add_argument("--img-dir", type=Path, default=base_cms / "img", help="Dossier des images")
    parser.add_argument("--contenu-dir", type=Path, default=base_cms / "contenu", help="Dossier des YAML")
    args = parser.parse_args()

    try:
        nb_img, nb_yml = reduire_dossier(args.img_dir, args.contenu_dir)
    except Exception as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Optimisation terminée : {nb_img} image(s) réduite(s), {nb_yml} fichier(s) YAML mis à jour.")


if __name__ == "__main__":
    main()
