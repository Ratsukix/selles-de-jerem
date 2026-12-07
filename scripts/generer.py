#!/usr/bin/env python3
"""Génère index.html à partir du modèle et des fichiers YAML."""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

try:
    import yaml as _pyyaml
except ImportError:
    _pyyaml = None


MAX_TITRE = 120
MAX_DESCRIPTIF = 500
FORMATS_VALIDES = {"normal", "haute", "large"}
TYPES_MATIERE_VALIDES = ("simili cuir", "cuir", "anti-dérapant")
ALIASES_MATIERE_TYPE = {
    "similicuir": "simili cuir",
    "simili cuir": "simili cuir",
    "cuir": "cuir",
    "anti-dérapant": "anti-dérapant",
    "anti dérapant": "anti-dérapant",
    "antidérapant": "anti-dérapant",
    "simili cuir uni antidérapant": "anti-dérapant",
}
RECOS_VALIDES = ("assise pilote", "assise passager", "flancs", "passepoil")
MAX_STYLES = 10
MAX_LONGUEUR_STYLE = 40
COULEURS_VALIDES = {
    couleur.casefold(): couleur
    for couleur in (
        "Noir", "Blanc", "Gris", "Beige", "Marron", "Rouge", "Orange",
        "Jaune", "Vert", "Bleu", "Violet", "Rose", "Doré", "Argenté",
    )
}


class ErreurGeneration(Exception):
    """Erreur métier ou de validation lors de la génération."""


def _dequoter(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1].replace("''", "'")
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        return (
            val[1:-1]
            .replace('\\"', '"')
            .replace("\\n", "\n")
            .replace("\\\\", "\\")
        )
    return val


def _parser_yaml_simple(texte: str) -> Any:
    """Lecteur YAML minimaliste de secours (mappings, listes, scalaires)."""
    lignes: list[tuple[int, str]] = []
    for brut in texte.splitlines():
        sans_tab = brut.replace("\t", "  ")
        strip = sans_tab.lstrip(" ")
        if not strip or strip.startswith("#"):
            continue
        indent = len(sans_tab) - len(strip)
        lignes.append((indent, strip))

    if not lignes:
        return {}

    def lire_bloc_scalaire(idx: int, min_indent: int, style: str) -> tuple[str, int]:
        morceaux: list[str] = []
        while idx < len(lignes) and lignes[idx][0] > min_indent:
            morceaux.append(lignes[idx][1])
            idx += 1
        sep = " " if style.startswith(">") else "\n"
        texte_bloc = sep.join(morceaux)
        if not style.endswith("-") and texte_bloc:
            texte_bloc += "\n"
        return texte_bloc, idx

    def parse_bloc(idx: int, min_indent: int) -> tuple[Any, int]:
        if idx >= len(lignes):
            return {}, idx
        indent0, contenu0 = lignes[idx]
        if contenu0.startswith("- ") or contenu0 == "-":
            return parse_liste(idx, indent0)
        return parse_dict(idx, indent0)

    def parse_liste(idx: int, indent_liste: int) -> tuple[list[Any], int]:
        resultat: list[Any] = []
        while idx < len(lignes):
            indent, contenu = lignes[idx]
            if indent < indent_liste or not (contenu.startswith("- ") or contenu == "-"):
                break
            if indent > indent_liste:
                raise ErreurGeneration(f"Indentation YAML invalide près de : {contenu}")
            reste = contenu[2:].strip() if contenu.startswith("- ") else ""
            idx += 1
            if not reste:
                if idx < len(lignes) and lignes[idx][0] > indent_liste:
                    val, idx = parse_bloc(idx, lignes[idx][0])
                    resultat.append(val)
                else:
                    resultat.append(None)
            elif ":" in reste and not reste.startswith(("'", '"')):
                cle, _, val_str = reste.partition(":")
                item: dict[str, Any] = {}
                val_str = val_str.strip()
                if val_str in (">-", ">", "|-", "|"):
                    item[_dequoter(cle)], idx = lire_bloc_scalaire(idx, indent_liste, val_str)
                elif val_str:
                    item[_dequoter(cle)] = _dequoter(val_str)
                elif idx < len(lignes) and (
                    lignes[idx][0] > indent_liste
                    or (lignes[idx][0] == indent_liste and lignes[idx][1].startswith("- "))
                ):
                    sous, idx = parse_bloc(idx, lignes[idx][0])
                    item[_dequoter(cle)] = sous
                else:
                    item[_dequoter(cle)] = ""
                if idx < len(lignes) and lignes[idx][0] > indent_liste and not lignes[idx][1].startswith("- "):
                    suite, idx = parse_dict(idx, lignes[idx][0])
                    item.update(suite)
                resultat.append(item)
            else:
                resultat.append(_dequoter(reste))
        return resultat, idx

    def parse_dict(idx: int, indent_dict: int) -> tuple[dict[str, Any], int]:
        resultat: dict[str, Any] = {}
        while idx < len(lignes):
            indent, contenu = lignes[idx]
            if indent < indent_dict:
                break
            if indent > indent_dict:
                raise ErreurGeneration(f"Indentation YAML invalide près de : {contenu}")
            if contenu.startswith("- "):
                break
            if ":" not in contenu:
                raise ErreurGeneration(f"Syntaxe YAML invalide : {contenu}")
            cle, _, val_str = contenu.partition(":")
            cle = _dequoter(cle)
            val_str = val_str.strip()
            idx += 1
            if cle in ("couleur", "styles", "specificite", "reco") and val_str.startswith("[") and val_str.endswith("]"):
                # Accepte aussi les listes YAML écrites sur une seule ligne.
                scalaire = r'''"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s,\[\]{}'"][^,\[\]{}]*'''
                elements = val_str[1:-1].strip()
                if re.fullmatch(rf"(?:{scalaire})(?:\s*,\s*(?:{scalaire}))*\s*,?", elements):
                    resultat[cle] = [_dequoter(item.group()) for item in re.finditer(scalaire, elements)]
                else:
                    resultat[cle] = []
            elif cle == "coup_de_coeur" and val_str.lower() in ("true", "false"):
                resultat[cle] = val_str.lower() == "true"
            elif cle in ("coup_de_coeur", "matiere_type", "styles", "specificite", "reco") and val_str.lower() in ("null", "~"):
                resultat[cle] = None
            elif val_str in (">-", ">", "|-", "|"):
                resultat[cle], idx = lire_bloc_scalaire(idx, indent_dict, val_str)
            elif val_str:
                resultat[cle] = _dequoter(val_str)
            elif idx < len(lignes) and (
                lignes[idx][0] > indent_dict
                or (lignes[idx][0] == indent_dict and (lignes[idx][1].startswith("- ") or lignes[idx][1] == "-"))
            ):
                sous, idx = parse_bloc(idx, lignes[idx][0])
                resultat[cle] = sous
            else:
                resultat[cle] = ""
        return resultat, idx

    obj, _ = parse_bloc(0, lignes[0][0])
    return obj


def charger_yaml(chemin: Path) -> Any:
    """Charge un fichier YAML avec PyYAML ou le lecteur de secours."""
    if not chemin.is_file():
        raise ErreurGeneration(f"Fichier introuvable : {chemin}")
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        raise ErreurGeneration(f"Impossible de lire {chemin} : {exc}") from exc

    if _pyyaml is not None:
        try:
            donnees = _pyyaml.safe_load(texte)
        except _pyyaml.YAMLError as exc:
            raise ErreurGeneration(f"YAML invalide dans {chemin.name} : {exc}") from exc
    else:
        donnees = _parser_yaml_simple(texte)

    if not isinstance(donnees, dict):
        raise ErreurGeneration(f"Le fichier {chemin.name} doit contenir un objet YAML.")
    return donnees


def esc_texte(val: Any) -> str:
    """Échappe &, <, > dans les textes en laissant les apostrophes intactes."""
    return html.escape(str(val), quote=False)


def esc_attr(val: Any) -> str:
    """Échappe &, <, >, " dans les attributs HTML en laissant ' intact."""
    return html.escape(str(val), quote=False).replace('"', "&quot;")


def verifier_longueur(val: str, maximum: int, nom_champ: str) -> str:
    """Vérifie qu'un texte ne dépasse pas la longueur maximale autorisée."""
    if len(val) > maximum:
        raise ErreurGeneration(
            f"Le champ « {nom_champ} » dépasse {maximum} caractères ({len(val)})."
        )
    return val


def normaliser_chemin_photo(chemin_brut: str) -> str:
    """Normalise un chemin photo (retire un éventuel '/' initial)."""
    return str(chemin_brut).strip().lstrip("/")


def verifier_photo(chemin_rel: str, img_dir: Path, contexte: str) -> str:
    """Vérifie qu'une photo existe dans le dossier img/."""
    rel = normaliser_chemin_photo(chemin_rel)
    if not rel:
        raise ErreurGeneration(f"Chemin de photo vide ({contexte}).")
    if rel.startswith("img/"):
        cible = img_dir / rel[4:]
    else:
        cible = img_dir / rel
        rel = f"img/{rel}"
    if not cible.is_file():
        raise ErreurGeneration(f"Photo introuvable dans img/ : {rel} ({contexte}).")
    return rel


# Panneaux que Jeremy remplit seul : contenu/<panneau>/*.yml, photos dans img/<panneau>/, taille de la miniature.
PANNEAUX = {"matieres": (360, 360), "fils": (480, 360), "surpiqures": (480, 360)}


def nom_miniature(photo: str) -> str:
    """img/<panneau>/sous/a.jpg -> img/<panneau>/mini/sous--a.jpg.jpg (nom unique, quelle que soit l'extension)."""
    _, panneau, reste = photo.split("/", 2)
    return f"img/{panneau}/mini/{reste.replace('/', '--')}.jpg"


def champs_matiere(donnees: dict[str, Any], fiche: Path) -> dict[str, Any]:
    def signaler(champ: str, valeur: Any) -> None:
        print(f"Matière {fiche.name} : valeur ignorée pour {champ} ({valeur!r})", file=sys.stderr)

    def vide(valeur: Any) -> bool:
        return valeur is None or (isinstance(valeur, str) and not valeur.strip())

    def lire_liste(champ: str) -> list[Any]:
        valeur = donnees.get(champ)
        if isinstance(valeur, list):
            return valeur
        if not vide(valeur):
            signaler(champ, valeur)
        return []

    def lire_liste_textes(champ: str) -> list[str]:
        brut = donnees.get(champ)
        valeurs = brut if isinstance(brut, list) else ([brut] if isinstance(brut, str) else [])
        if not isinstance(brut, (list, str)) and not vide(brut):
            signaler(champ, brut)
            return []
        vus: dict[str, str] = {}
        for valeur in valeurs:
            if vide(valeur):
                continue
            if not isinstance(valeur, str):
                signaler(champ, valeur)
                continue
            propre = valeur.strip()[:MAX_LONGUEUR_STYLE].rstrip()
            vus.setdefault(propre.casefold(), propre)
            if len(vus) == MAX_STYLES:
                break
        return list(vus.values())

    matiere_type = donnees.get("matiere_type")
    if isinstance(matiere_type, str):
        matiere_type = ALIASES_MATIERE_TYPE.get(matiere_type.strip().casefold(), matiere_type)
    if matiere_type not in TYPES_MATIERE_VALIDES:
        if not vide(matiere_type):
            signaler("matiere_type", matiere_type)
        matiere_type = None
    if matiere_type is None and isinstance(donnees.get("categorie"), str):
        matiere_type = ALIASES_MATIERE_TYPE.get(donnees["categorie"].strip().casefold())

    styles = lire_liste_textes("styles")
    specificite = lire_liste_textes("specificite")

    reco: list[str] = []
    for valeur in lire_liste("reco"):
        if valeur in RECOS_VALIDES:
            if valeur not in reco:
                reco.append(valeur)
        elif not vide(valeur):
            signaler("reco", valeur)

    champs = {"matiere_type": matiere_type, "styles": styles, "specificite": specificite, "reco": reco}
    coup_de_coeur = donnees.get("coup_de_coeur")
    if coup_de_coeur is True:
        champs["coup_de_coeur"] = True
    elif coup_de_coeur is not False and not vide(coup_de_coeur) and coup_de_coeur != "false":
        signaler("coup_de_coeur", coup_de_coeur)
    return champs


def liste_panneau(base_cms: Path, img_dir: Path, panneau: str) -> list[dict[str, Any]]:
    """Fiches d'un panneau (une par fichier contenu/<panneau>/*.yml).

    Une fiche incomplète est ignorée avec un message : elle ne doit jamais bloquer la mise à jour du reste du site.
    """
    resultat: list[dict[str, Any]] = []
    for fiche in sorted((base_cms / "contenu" / panneau).glob("*.yml")):
        try:
            donnees = charger_yaml(fiche)
            if donnees.get("disponible") is False or str(donnees.get("disponible")).lower() == "false":
                continue
            nom = verifier_longueur(str(donnees.get("nom") or "").strip(), MAX_TITRE, "Nom ou référence")
            if not nom:
                raise ErreurGeneration("nom vide")
            brut = normaliser_chemin_photo(str(donnees.get("photo") or ""))
            # Photo PNG/WEBP déjà convertie en .jpg avant que la fiche soit enregistrée : on suit le nouveau nom.
            enjpg = str(Path(brut).with_suffix(".jpg").as_posix()) if brut else ""
            if brut.startswith("img/") and not (img_dir / brut[4:]).is_file() and (img_dir / enjpg[4:]).is_file():
                brut = enjpg
            photo = verifier_photo(brut, img_dir, nom)
        except ErreurGeneration as exc:
            print(f"Fiche ignorée ({panneau}/{fiche.name}) : {exc}", file=sys.stderr)
            continue
        mini = nom_miniature(photo) if photo.startswith(f"img/{panneau}/") else photo
        if not (img_dir / mini[4:]).is_file():
            mini = photo
        entree: dict[str, Any] = {"id": fiche.stem, "nom": nom, "photo": photo, "mini": mini}
        for champ, maximum in (("categorie", 60), ("legende", MAX_DESCRIPTIF)):
            valeur = str(donnees.get(champ) or "").strip()[:maximum]
            if valeur:
                entree[champ] = valeur
        if panneau == "matieres":
            brut_couleur = donnees.get("couleur")
            valeurs = brut_couleur if isinstance(brut_couleur, list) else [brut_couleur]
            couleurs: list[str] = []
            for valeur in valeurs:
                if not isinstance(valeur, str):
                    continue
                couleur = COULEURS_VALIDES.get(valeur.strip().casefold())
                if couleur and couleur not in couleurs:
                    couleurs.append(couleur)
            if couleurs:
                entree["couleurs"] = couleurs
            entree.update(champs_matiere(donnees, fiche))
        resultat.append(entree)
    return sorted(resultat, key=lambda m: ((m.get("matiere_type") or m.get("categorie") or "").casefold(), m["nom"].casefold()))


def _valider_url_https(url: str) -> str:
    """Valide qu'une URL utilise uniquement le schéma https:// avec un hôte non vide."""
    propre = str(url or "").strip()
    if not propre or any(c.isspace() for c in propre):
        raise ErreurGeneration("lien vide ou contenant des espaces")
    if not propre.lower().startswith("https://"):
        raise ErreurGeneration(f"lien refusé (https:// requis) : {propre!r}")
    parsed = urlsplit(propre)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ErreurGeneration(f"lien https invalide : {propre!r}")
    return propre


CHAMPS_PARTENAIRE_CONNUS = {"logo", "nom", "lien", "ordre"}


def liste_partenaires(base_cms: Path, img_dir: Path) -> list[dict[str, Any]]:
    """Fiches partenaires (contenu/partenaires/*.yml), validées et dédoublonnées sans jamais bloquer."""
    dossier = base_cms / "contenu" / "partenaires"
    if not dossier.is_dir():
        return []

    entrees: list[dict[str, Any]] = []
    for fiche in sorted(dossier.glob("*.yml")):
        try:
            donnees = charger_yaml(fiche)
            for cle in donnees:
                if cle not in CHAMPS_PARTENAIRE_CONNUS:
                    print(f"Partenaire {fiche.name} : champ inconnu ignoré ({cle!r})", file=sys.stderr)
            nom = verifier_longueur(str(donnees.get("nom") or "").strip(), MAX_TITRE, "Nom de l'entreprise")
            if not nom:
                raise ErreurGeneration("nom vide")
            lien = _valider_url_https(str(donnees.get("lien") or ""))
            brut_logo = normaliser_chemin_photo(str(donnees.get("logo") or ""))
            logo = verifier_photo(brut_logo, img_dir, nom)
        except ErreurGeneration as exc:
            print(f"Fiche ignorée (partenaires/{fiche.name}) : {exc}", file=sys.stderr)
            continue

        entree: dict[str, Any] = {"id": fiche.stem, "nom": nom, "logo": logo, "lien": lien}
        brut_ordre = donnees.get("ordre")
        if brut_ordre is not None and not (isinstance(brut_ordre, str) and not brut_ordre.strip()):
            if isinstance(brut_ordre, bool):
                print(f"Partenaire {fiche.name} : valeur ignorée pour ordre ({brut_ordre!r})", file=sys.stderr)
            else:
                try:
                    val = float(str(brut_ordre).strip())
                    if math.isnan(val) or math.isinf(val):
                        raise ValueError("non fini")
                    entree["ordre"] = int(val) if val.is_integer() else val
                except (ValueError, TypeError):
                    print(f"Partenaire {fiche.name} : valeur ignorée pour ordre ({brut_ordre!r})", file=sys.stderr)
        entrees.append(entree)

    entrees.sort(key=lambda p: (0 if "ordre" in p else 1, p.get("ordre", 0), p["nom"].casefold()))

    resultat: list[dict[str, Any]] = []
    vus_noms: set[str] = set()
    vus_liens: set[str] = set()
    for entree in entrees:
        cle_nom = entree["nom"].casefold()
        cle_lien = entree["lien"].rstrip("/").casefold()
        if cle_nom in vus_noms or cle_lien in vus_liens:
            print(f"Doublon ignoré (partenaires/{entree['id']}.yml) : {entree['nom']}", file=sys.stderr)
            continue
        vus_noms.add(cle_nom)
        vus_liens.add(cle_lien)
        resultat.append(entree)
    return resultat


def rendre_section_partenaires(partenaires: list[dict[str, Any]]) -> str:
    """Construit le HTML de la section « Ils me font confiance », ou '' si aucun partenaire."""
    if not partenaires:
        return ""
    liens = [
        '      <a class="partenaire-lien" href="' + esc_attr(p["lien"])
        + '" target="_blank" rel="noopener noreferrer"><img src="' + esc_attr(p["logo"])
        + '" alt="' + esc_attr(p["nom"]) + '" loading="lazy"></a>'
        for p in partenaires
    ]
    return "\r\n".join([
        "",
        '<section class="partenaires" id="partenaires">',
        '  <div class="conteneur">',
        '    <p class="surtitre">Partenaires</p>',
        '    <h2>Ils me font confiance</h2>',
        '    <div class="partenaires-grille">',
        *liens,
        '    </div>',
        '  </div>',
        '</section>',
    ])


# Les surpiqûres du devis gardent toujours « Aucune » et « Autre » autour des modèles de Jeremy.
SURPIQURE_AUCUNE = {"id": "aucune", "nom": "Aucune (selle unie)", "legende": "Selle unie, sans surpiqûre."}
SURPIQURE_AUTRE = {"id": "autre", "nom": "Autre / à définir avec toi", "legende": "Jeremy te recontacte pour définir le design."}


def fichiers_panneaux(base_cms: Path, img_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Contenu des fichiers JSON lus par le devis."""
    listes = {p: liste_panneau(base_cms, img_dir, p) for p in PANNEAUX}
    listes["surpiqures"] = [SURPIQURE_AUCUNE, *listes["surpiqures"], SURPIQURE_AUTRE]
    return listes


def generer_html(
    base_cms: Path,
    img_dir: Path | None = None,
    sortie: Path | None = None,
    verifier_seulement: bool = False,
) -> Path:
    """Valide les données, génère le HTML et l'écrit atomiquement."""
    modele_path = base_cms / "modele" / "index.html"
    accueil_path = base_cms / "contenu" / "accueil.yml"
    galerie_path = base_cms / "contenu" / "galerie.yml"

    if img_dir is None:
        img_dir = base_cms / "img" if (base_cms / "img").is_dir() else base_cms.parent / "img"
    if sortie is None:
        sortie = base_cms / "index.html"

    if not modele_path.is_file():
        raise ErreurGeneration(f"Modèle introuvable : {modele_path}")
    try:
        modele = modele_path.read_bytes().decode("utf-8")
    except OSError as exc:
        raise ErreurGeneration(f"Impossible de lire le modèle : {exc}") from exc

    accueil = charger_yaml(accueil_path)
    galerie = charger_yaml(galerie_path)

    # Validation & préparation des blocs d'accueil
    heros = accueil.get("heros") or {}
    if not isinstance(heros, dict):
        raise ErreurGeneration("Section « heros » invalide dans accueil.yml.")
    heros_surtitre = verifier_longueur(str(heros.get("surtitre", "")).strip(), MAX_TITRE, "heros.surtitre")
    heros_titre = verifier_longueur(str(heros.get("titre", "")).strip(), MAX_TITRE, "heros.titre")
    heros_texte = verifier_longueur(str(heros.get("texte", "")).strip(), MAX_DESCRIPTIF, "heros.texte")
    if not heros_titre:
        raise ErreurGeneration("Le titre principal (heros.titre) ne peut pas être vide.")

    points_raw = accueil.get("points_forts") or []
    if not isinstance(points_raw, list):
        raise ErreurGeneration("Section « points_forts » invalide dans accueil.yml.")
    lignes_points: list[str] = []
    for idx, pt in enumerate(points_raw, 1):
        if not isinstance(pt, dict):
            continue
        t = str(pt.get("titre", "")).strip()
        txt = str(pt.get("texte", "")).strip()
        if not t:
            print(f"Avertissement : point fort #{idx} ignoré (titre vide).", file=sys.stderr)
            continue
        verifier_longueur(t, MAX_TITRE, f"points_forts[{idx}].titre")
        verifier_longueur(txt, MAX_DESCRIPTIF, f"points_forts[{idx}].texte")
        lignes_points.append(f"    <li><b>{esc_texte(t)}</b><span>{esc_texte(txt)}</span></li>")
    if not lignes_points:
        raise ErreurGeneration("Aucun point fort valide dans accueil.yml.")

    real = accueil.get("realisations") or {}
    if not isinstance(real, dict):
        raise ErreurGeneration("Section « realisations » invalide dans accueil.yml.")
    real_surtitre = verifier_longueur(str(real.get("surtitre", "")).strip(), MAX_TITRE, "realisations.surtitre")
    real_titre = verifier_longueur(str(real.get("titre", "")).strip(), MAX_TITRE, "realisations.titre")
    real_chapo = verifier_longueur(str(real.get("chapo", "")).strip(), MAX_DESCRIPTIF, "realisations.chapo")

    avap = accueil.get("avant_apres") or {}
    if not isinstance(avap, dict):
        raise ErreurGeneration("Section « avant_apres » invalide dans accueil.yml.")
    avap_surtitre = verifier_longueur(str(avap.get("surtitre", "")).strip(), MAX_TITRE, "avant_apres.surtitre")
    avap_titre = verifier_longueur(str(avap.get("titre", "")).strip(), MAX_TITRE, "avant_apres.titre")
    avap_chapo = verifier_longueur(str(avap.get("chapo", "")).strip(), MAX_DESCRIPTIF, "avant_apres.chapo")
    avap_avant_photo = verifier_photo(str(avap.get("avant_photo", "")), img_dir, "avant_apres.avant_photo")
    avap_avant_alt = verifier_longueur(str(avap.get("avant_alt", "")).strip(), MAX_DESCRIPTIF, "avant_apres.avant_alt")
    avap_avant_leg = verifier_longueur(str(avap.get("avant_legende", "")).strip(), MAX_TITRE, "avant_apres.avant_legende")
    avap_apres_photo = verifier_photo(str(avap.get("apres_photo", "")), img_dir, "avant_apres.apres_photo")
    avap_apres_alt = verifier_longueur(str(avap.get("apres_alt", "")).strip(), MAX_DESCRIPTIF, "avant_apres.apres_alt")
    avap_apres_leg = verifier_longueur(str(avap.get("apres_legende", "")).strip(), MAX_TITRE, "avant_apres.apres_legende")

    presta = accueil.get("prestations") or {}
    if not isinstance(presta, dict):
        raise ErreurGeneration("Section « prestations » invalide dans accueil.yml.")
    presta_surtitre = verifier_longueur(str(presta.get("surtitre", "")).strip(), MAX_TITRE, "prestations.surtitre")
    presta_titre = verifier_longueur(str(presta.get("titre", "")).strip(), MAX_TITRE, "prestations.titre")
    presta_chapo = verifier_longueur(str(presta.get("chapo", "")).strip(), MAX_DESCRIPTIF, "prestations.chapo")
    presta_liste_raw = presta.get("liste") or []
    if not isinstance(presta_liste_raw, list):
        raise ErreurGeneration("Champ « prestations.liste » invalide dans accueil.yml.")
    lignes_presta: list[str] = []
    for idx, pr in enumerate(presta_liste_raw, 1):
        if not isinstance(pr, dict):
            continue
        t = str(pr.get("titre", "")).strip()
        desc = str(pr.get("descriptif", "") or "").strip()
        if not t:
            print(f"Avertissement : prestation #{idx} ignorée (titre vide).", file=sys.stderr)
            continue
        verifier_longueur(t, MAX_TITRE, f"prestations.liste[{idx}].titre")
        verifier_longueur(desc, MAX_DESCRIPTIF, f"prestations.liste[{idx}].descriptif")
        if desc:
            lignes_presta.append(f"      <article><h3>{esc_texte(t)}</h3><p>{esc_texte(desc)}</p></article>")
        else:
            lignes_presta.append(f"      <article><h3>{esc_texte(t)}</h3></article>")
    if not lignes_presta:
        raise ErreurGeneration("Aucune prestation valide dans accueil.yml.")

    artisan = accueil.get("artisan") or {}
    if not isinstance(artisan, dict):
        raise ErreurGeneration("Section « artisan » invalide dans accueil.yml.")
    art_surtitre = verifier_longueur(str(artisan.get("surtitre", "")).strip(), MAX_TITRE, "artisan.surtitre")
    art_titre = verifier_longueur(str(artisan.get("titre", "")).strip(), MAX_TITRE, "artisan.titre")
    art_texte = verifier_longueur(str(artisan.get("texte", "")).strip(), MAX_DESCRIPTIF, "artisan.texte")
    # Photo facultative de l'artisan : vide = aucun changement dans la page.
    art_photo_brut = str(artisan.get("photo") or "").strip()
    art_photo_html = ""
    if art_photo_brut:
        art_photo = verifier_photo(art_photo_brut, img_dir, "artisan.photo")
        art_photo_alt = verifier_longueur(str(artisan.get("photo_alt") or "").strip(), MAX_DESCRIPTIF, "artisan.photo_alt")
        art_photo_html = (
            '\r\n      <img class="portrait" src="' + esc_attr(art_photo) + '" alt="'
            + esc_attr(art_photo_alt or "Jérémy, artisan sellier") + '" loading="lazy">'
        )

    # Validation & rendu de la galerie
    pieces_raw = galerie.get("pieces") or []
    if not isinstance(pieces_raw, list):
        raise ErreurGeneration("Section « pieces » invalide dans galerie.yml.")
    blocs_pieces: list[str] = []
    for idx, piece in enumerate(pieces_raw, 1):
        if not isinstance(piece, dict):
            continue
        t = str(piece.get("titre", "")).strip()
        if not t:
            print(f"Avertissement : pièce #{idx} ignorée (titre vide).", file=sys.stderr)
            continue
        verifier_longueur(t, MAX_TITRE, f"pieces[{idx}].titre")
        desc = verifier_longueur(str(piece.get("descriptif", "") or "").strip(), MAX_DESCRIPTIF, f"pieces[{idx}].descriptif")
        fmt = str(piece.get("format", "normal") or "normal").strip()
        if fmt not in FORMATS_VALIDES:
            raise ErreurGeneration(f"Format invalide « {fmt} » pour la pièce « {t} » (normal, haute ou large).")
        photos_raw = piece.get("photos")
        if not isinstance(photos_raw, list) or not photos_raw:
            raise ErreurGeneration(f"La pièce « {t} » doit contenir au moins une photo.")
        if len(photos_raw) > 6:
            raise ErreurGeneration(f"La pièce « {t} » contient trop de photos (maximum 6).")
        photos = [verifier_photo(str(p), img_dir, f"pièce « {t} »") for p in photos_raw]
        alt = verifier_longueur(str(piece.get("alt", "") or "").strip(), MAX_DESCRIPTIF, f"pieces[{idx}].alt")
        aria = str(piece.get("aria_label") or f"Agrandir : {t}").strip()

        classe = "piece" if fmt == "normal" else f"piece {fmt}"
        lignes_p = [
            f'      <button class="{classe}" data-photos="{esc_attr(",".join(photos))}" aria-label="{esc_attr(aria)}">'
        ]
        if len(photos) > 1:
            lignes_p.append(f'        <span class="nb">{len(photos)} photos</span>')
        lignes_p.append(f'        <img src="{esc_attr(photos[0])}" loading="lazy" alt="{esc_attr(alt)}">')
        lignes_p.append(
            f'        <span class="legende"><strong>{esc_texte(t)}</strong><small>{esc_texte(desc)}</small></span>'
        )
        lignes_p.append("      </button>")
        blocs_pieces.append("\r\n".join(lignes_p))

    if not blocs_pieces:
        raise ErreurGeneration("Aucune pièce valide dans galerie.yml.")

    appel = galerie.get("appel") or {}
    if not isinstance(appel, dict):
        raise ErreurGeneration("Section « appel » invalide dans galerie.yml.")
    appel_titre = verifier_longueur(str(appel.get("titre", "")).strip(), MAX_TITRE, "appel.titre")
    appel_texte = verifier_longueur(str(appel.get("texte", "")).strip(), MAX_DESCRIPTIF, "appel.texte")

    partenaires = liste_partenaires(base_cms, img_dir)

    # Remplacement des repères
    remplacements = {
        "{{HEROS_SURTITRE}}": esc_texte(heros_surtitre),
        "{{HEROS_TITRE}}": esc_texte(heros_titre),
        "{{HEROS_TEXTE}}": esc_texte(heros_texte),
        "{{POINTS_FORTS}}": "\r\n".join(lignes_points),
        "{{REALISATIONS_SURTITRE}}": esc_texte(real_surtitre),
        "{{REALISATIONS_TITRE}}": esc_texte(real_titre),
        "{{REALISATIONS_CHAPO}}": esc_texte(real_chapo),
        "{{GALERIE_PIECES}}": "\r\n".join(blocs_pieces),
        "{{APPEL_TITRE}}": esc_texte(appel_titre),
        "{{APPEL_TEXTE}}": esc_texte(appel_texte),
        "{{AVAP_SURTITRE}}": esc_texte(avap_surtitre),
        "{{AVAP_TITRE}}": esc_texte(avap_titre),
        "{{AVAP_CHAPO}}": esc_texte(avap_chapo),
        "{{AVAP_AVANT_PHOTO}}": esc_attr(avap_avant_photo),
        "{{AVAP_AVANT_ALT}}": esc_attr(avap_avant_alt),
        "{{AVAP_AVANT_LEGENDE}}": esc_texte(avap_avant_leg),
        "{{AVAP_APRES_PHOTO}}": esc_attr(avap_apres_photo),
        "{{AVAP_APRES_ALT}}": esc_attr(avap_apres_alt),
        "{{AVAP_APRES_LEGENDE}}": esc_texte(avap_apres_leg),
        "{{PRESTATIONS_SURTITRE}}": esc_texte(presta_surtitre),
        "{{PRESTATIONS_TITRE}}": esc_texte(presta_titre),
        "{{PRESTATIONS_CHAPO}}": esc_texte(presta_chapo),
        "{{PRESTATIONS_LISTE}}": "\r\n".join(lignes_presta),
        "{{ARTISAN_PHOTO}}": art_photo_html,
        "{{ARTISAN_SURTITRE}}": esc_texte(art_surtitre),
        "{{ARTISAN_TITRE}}": esc_texte(art_titre),
        "{{ARTISAN_TEXTE}}": esc_texte(art_texte),
        "{{PARTENAIRES}}": rendre_section_partenaires(partenaires),
    }

    resultat = modele
    for repere, valeur in remplacements.items():
        if repere not in resultat:
            raise ErreurGeneration(f"Repère manquant dans modele/index.html : {repere}")
        resultat = resultat.replace(repere, valeur)

    if "\r\n" not in modele:   # fins de ligne du modèle respectées (le dépôt stocke du LF) : sinon la page change d'octets sans changer d'aspect
        resultat = resultat.replace("\r\n", "\n")

    panneaux = fichiers_panneaux(base_cms, img_dir)
    panneaux["partenaires"] = partenaires

    if verifier_seulement:
        return sortie

    sortie.parent.mkdir(parents=True, exist_ok=True)
    for panneau, contenu in panneaux.items():
        (sortie.parent / f"{panneau}.json").write_bytes((json.dumps(contenu, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    fd, tmp_name = tempfile.mkstemp(prefix=".index-", suffix=".tmp", dir=str(sortie.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(resultat.encode("utf-8"))
        os.replace(tmp_name, sortie)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return sortie


def main() -> None:
    parser = argparse.ArgumentParser(description="Génère index.html depuis modele/ et contenu/.")
    parser.add_argument("action", nargs="?", choices=["selftest"], help="Optionnel : selftest")
    parser.add_argument("--verifier", action="store_true", help="Valide sans écrire index.html")
    args = parser.parse_args()

    if args.action == "selftest":
        import subprocess
        test_file = Path(__file__).resolve().parent.parent / "tests" / "test_cms.py"
        res = subprocess.run([sys.executable, str(test_file)], check=False)
        sys.exit(res.returncode)

    base_cms = Path(__file__).resolve().parent.parent
    try:
        cible = generer_html(base_cms, verifier_seulement=args.verifier)
        if args.verifier:
            print("Vérification réussie : aucune erreur détectée.")
        else:
            print(f"Page générée avec succès : {cible}")
    except ErreurGeneration as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
