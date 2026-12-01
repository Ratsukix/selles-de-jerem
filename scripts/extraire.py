#!/usr/bin/env python3
"""Extrait le modèle HTML et les fichiers YAML depuis index.html."""

from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import yaml


BASE_CMS = Path(__file__).resolve().parent.parent


class DumperPropre(yaml.SafeDumper):
    """Dumper YAML lisible en UTF-8 sans guillemets superflus."""


def _rep_str(dumper: yaml.Dumper, data: str) -> yaml.ScalarNode:
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


DumperPropre.add_representer(str, _rep_str)


def trouver_source() -> Path:
    """Retourne le chemin vers le fichier index.html d'origine."""
    if BASE_CMS.name != "cms" and (BASE_CMS / "index.html").is_file():
        return BASE_CMS / "index.html"
    return BASE_CMS.parent / "index.html"


def extraire() -> None:
    """Lit index.html, produit modele/index.html et contenu/*.yml."""
    source_path = trouver_source()
    if not source_path.is_file():
        print(f"Erreur : fichier source introuvable : {source_path}", file=sys.stderr)
        sys.exit(1)

    contenu_html = source_path.read_bytes().decode("utf-8")

    # 1. Héros
    m_heros = re.search(
        r'(<header class="heros" id="haut">.*?<div class="bloc">\r?\n)'
        r'    <p class="surtitre">(.*?)</p>\r?\n'
        r'    <h1>(.*?)</h1>\r?\n'
        r'    <p class="texte">(.*?)</p>',
        contenu_html,
        re.DOTALL,
    )
    if not m_heros:
        sys.exit("Erreur : bloc héros introuvable dans index.html")
    heros = {
        "surtitre": html.unescape(m_heros.group(2)),
        "titre": html.unescape(m_heros.group(3)),
        "texte": html.unescape(m_heros.group(4)),
    }
    modele = contenu_html.replace(
        m_heros.group(0),
        f'{m_heros.group(1)}'
        '    <p class="surtitre">{{HEROS_SURTITRE}}</p>\r\n'
        '    <h1>{{HEROS_TITRE}}</h1>\r\n'
        '    <p class="texte">{{HEROS_TEXTE}}</p>',
        1,
    )

    # 2. Points forts
    m_points = re.search(
        r'(<section class="points" aria-label="Points forts">\r?\n  <div class="conteneur"><ul>\r?\n)'
        r'(.*?)'
        r'(\r?\n  </ul></div>\r?\n</section>)',
        modele,
        re.DOTALL,
    )
    if not m_points:
        sys.exit("Erreur : bloc points forts introuvable")
    points_forts = []
    for li in re.finditer(r"<li><b>(.*?)</b><span>(.*?)</span></li>", m_points.group(2)):
        points_forts.append({
            "titre": html.unescape(li.group(1)),
            "texte": html.unescape(li.group(2)),
        })
    modele = modele.replace(
        m_points.group(0),
        f"{m_points.group(1)}{{{{POINTS_FORTS}}}}{m_points.group(3)}",
        1,
    )

    # 3. Réalisations + Galerie + Appel
    m_real = re.search(
        r'(<section id="realisations">\r?\n  <div class="conteneur">\r?\n)'
        r'    <p class="surtitre">(.*?)</p>\r?\n'
        r'    <h2>(.*?)</h2>\r?\n'
        r'    <p class="chapo">(.*?)</p>\r?\n'
        r'    <div class="galerie">\r?\n'
        r'(.*?)'
        r'      <div class="appel">\r?\n'
        r'        <h3>(.*?)</h3>\r?\n'
        r'        <p>(.*?)</p>\r?\n'
        r'        <a class="bouton" href="#devis">Demander un devis</a>\r?\n'
        r'      </div>',
        modele,
        re.DOTALL,
    )
    if not m_real:
        sys.exit("Erreur : bloc réalisations/galerie introuvable")

    realisations = {
        "surtitre": html.unescape(m_real.group(2)),
        "titre": html.unescape(m_real.group(3)),
        "chapo": html.unescape(m_real.group(4)),
    }

    pieces = []
    bloc_pieces = m_real.group(5)
    pat_piece = re.compile(
        r'<button class="([^"]+)" data-photos="([^"]+)" aria-label="([^"]+)">\r?\n'
        r'(?:\s*<span class="nb">\d+ photos</span>\r?\n)?'
        r'\s*<img src="([^"]+)" loading="lazy" alt="([^"]*)">\r?\n'
        r'\s*<span class="legende"><strong>(.*?)</strong><small>(.*?)</small></span>\r?\n'
        r'\s*</button>',
        re.DOTALL,
    )
    for mp in pat_piece.finditer(bloc_pieces):
        classes = mp.group(1).split()
        fmt = "normal"
        for c in ("haute", "large"):
            if c in classes:
                fmt = c
                break
        photos = [p.strip() for p in html.unescape(mp.group(2)).split(",") if p.strip()]
        titre_piece = html.unescape(mp.group(6))
        aria = html.unescape(mp.group(3))
        entry: dict[str, object] = {
            "titre": titre_piece,
            "descriptif": html.unescape(mp.group(7)),
            "format": fmt,
            "photos": photos,
            "alt": html.unescape(mp.group(5)),
        }
        if aria != f"Agrandir : {titre_piece}":
            entry["aria_label"] = aria
        pieces.append(entry)

    appel = {
        "titre": html.unescape(m_real.group(6)),
        "texte": html.unescape(m_real.group(7)),
    }

    modele = modele.replace(
        m_real.group(0),
        f'{m_real.group(1)}'
        '    <p class="surtitre">{{REALISATIONS_SURTITRE}}</p>\r\n'
        '    <h2>{{REALISATIONS_TITRE}}</h2>\r\n'
        '    <p class="chapo">{{REALISATIONS_CHAPO}}</p>\r\n'
        '    <div class="galerie">\r\n'
        '{{GALERIE_PIECES}}\r\n'
        '      <div class="appel">\r\n'
        '        <h3>{{APPEL_TITRE}}</h3>\r\n'
        '        <p>{{APPEL_TEXTE}}</p>\r\n'
        '        <a class="bouton" href="#devis">Demander un devis</a>\r\n'
        '      </div>',
        1,
    )

    # 4. Avant / après
    m_avap = re.search(
        r'(<section class="avap" id="avant-apres">\r?\n  <div class="conteneur duo">\r?\n    <div>\r?\n)'
        r'      <p class="surtitre">(.*?)</p>\r?\n'
        r'      <h2>(.*?)</h2>\r?\n'
        r'      <p class="chapo">(.*?)</p>\r?\n'
        r'    </div>\r?\n'
        r'    <div class="paire">\r?\n'
        r'      <figure><img src="(.*?)" loading="lazy" alt="(.*?)"><figcaption>(.*?)</figcaption></figure>\r?\n'
        r'      <figure><img src="(.*?)" loading="lazy" alt="(.*?)"><figcaption>(.*?)</figcaption></figure>\r?\n'
        r'    </div>',
        modele,
        re.DOTALL,
    )
    if not m_avap:
        sys.exit("Erreur : bloc avant/après introuvable")
    avant_apres = {
        "surtitre": html.unescape(m_avap.group(2)),
        "titre": html.unescape(m_avap.group(3)),
        "chapo": html.unescape(m_avap.group(4)),
        "avant_photo": html.unescape(m_avap.group(5)),
        "avant_alt": html.unescape(m_avap.group(6)),
        "avant_legende": html.unescape(m_avap.group(7)),
        "apres_photo": html.unescape(m_avap.group(8)),
        "apres_alt": html.unescape(m_avap.group(9)),
        "apres_legende": html.unescape(m_avap.group(10)),
    }
    modele = modele.replace(
        m_avap.group(0),
        f'{m_avap.group(1)}'
        '      <p class="surtitre">{{AVAP_SURTITRE}}</p>\r\n'
        '      <h2>{{AVAP_TITRE}}</h2>\r\n'
        '      <p class="chapo">{{AVAP_CHAPO}}</p>\r\n'
        '    </div>\r\n'
        '    <div class="paire">\r\n'
        '      <figure><img src="{{AVAP_AVANT_PHOTO}}" loading="lazy" alt="{{AVAP_AVANT_ALT}}"><figcaption>{{AVAP_AVANT_LEGENDE}}</figcaption></figure>\r\n'
        '      <figure><img src="{{AVAP_APRES_PHOTO}}" loading="lazy" alt="{{AVAP_APRES_ALT}}"><figcaption>{{AVAP_APRES_LEGENDE}}</figcaption></figure>\r\n'
        '    </div>',
        1,
    )

    # 5. Prestations
    m_presta = re.search(
        r'(<section id="prestations">\r?\n  <div class="conteneur">\r?\n)'
        r'    <p class="surtitre">(.*?)</p>\r?\n'
        r'    <h2>(.*?)</h2>\r?\n'
        r'    <p class="chapo">(.*?)</p>\r?\n'
        r'    <div class="presta">\r?\n'
        r'(.*?)'
        r'(\r?\n    </div>)',
        modele,
        re.DOTALL,
    )
    if not m_presta:
        sys.exit("Erreur : bloc prestations introuvable")
    prestations_liste = []
    for ma in re.finditer(r"<article><h3>(.*?)</h3>(?:<p>(.*?)</p>)?</article>", m_presta.group(5)):
        item: dict[str, str] = {"titre": html.unescape(ma.group(1))}
        if ma.group(2):
            item["descriptif"] = html.unescape(ma.group(2))
        else:
            item["descriptif"] = ""
        prestations_liste.append(item)
    prestations = {
        "surtitre": html.unescape(m_presta.group(2)),
        "titre": html.unescape(m_presta.group(3)),
        "chapo": html.unescape(m_presta.group(4)),
        "liste": prestations_liste,
    }
    modele = modele.replace(
        m_presta.group(0),
        f'{m_presta.group(1)}'
        '    <p class="surtitre">{{PRESTATIONS_SURTITRE}}</p>\r\n'
        '    <h2>{{PRESTATIONS_TITRE}}</h2>\r\n'
        '    <p class="chapo">{{PRESTATIONS_CHAPO}}</p>\r\n'
        '    <div class="presta">\r\n'
        '{{PRESTATIONS_LISTE}}'
        f'{m_presta.group(6)}',
        1,
    )

    # 6. L'artisan
    m_art = re.search(
        r'(<section id="jeremy"[^>]*>.*?<div>\r?\n)'
        r'      <p class="surtitre">(.*?)</p>\r?\n'
        r'      <h2>(.*?)</h2>\r?\n'
        r'(      <!--.*?-->\r?\n)'
        r'      <p class="chapo" style="margin-bottom:0">(.*?)</p>',
        modele,
        re.DOTALL,
    )
    if not m_art:
        sys.exit("Erreur : bloc artisan introuvable")
    artisan = {
        "surtitre": html.unescape(m_art.group(2)),
        "titre": html.unescape(m_art.group(3)),
        "texte": html.unescape(m_art.group(5)),
    }
    modele = modele.replace(
        m_art.group(0),
        f'{m_art.group(1)}'
        '      <p class="surtitre">{{ARTISAN_SURTITRE}}</p>\r\n'
        '      <h2>{{ARTISAN_TITRE}}</h2>\r\n'
        f'{m_art.group(4)}'
        '      <p class="chapo" style="margin-bottom:0">{{ARTISAN_TEXTE}}</p>',
        1,
    )

    # Écriture du modèle (CRLF conservé)
    modele_dir = BASE_CMS / "modele"
    modele_dir.mkdir(parents=True, exist_ok=True)
    (modele_dir / "index.html").write_bytes(modele.encode("utf-8"))

    # Écriture des YAML
    contenu_dir = BASE_CMS / "contenu"
    contenu_dir.mkdir(parents=True, exist_ok=True)

    accueil_data = {
        "heros": heros,
        "points_forts": points_forts,
        "realisations": realisations,
        "avant_apres": avant_apres,
        "prestations": prestations,
        "artisan": artisan,
    }
    galerie_data = {
        "pieces": pieces,
        "appel": appel,
    }

    (contenu_dir / "accueil.yml").write_text(
        yaml.dump(accueil_data, Dumper=DumperPropre, allow_unicode=True, sort_keys=False, width=1000),
        encoding="utf-8",
    )
    (contenu_dir / "galerie.yml").write_text(
        yaml.dump(galerie_data, Dumper=DumperPropre, allow_unicode=True, sort_keys=False, width=1000),
        encoding="utf-8",
    )
    print(f"Extraction réussie : {len(pieces)} pièces, {len(points_forts)} points forts, {len(prestations_liste)} prestations.")


if __name__ == "__main__":
    extraire()
