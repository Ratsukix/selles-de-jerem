# Panneau d'administration — Les Selles de Jerem

## Où est quoi ?
- `contenu/accueil.yml` : textes de la page d'accueil (en-tête, points forts, avant/après, prestations, présentation).
- `contenu/galerie.yml` : liste des réalisations de la galerie et carte d'appel finale.
- `.pages.yml` : configuration de l'éditeur en ligne Pages CMS (accès limité à `contenu/` et `img/`).
- `modele/index.html` : gabarit HTML fixe (design, formulaire de devis, mentions).
- `scripts/generer.py` : valide les YAML et génère `index.html`.
- `scripts/reduire_photos.py` : optimise les photos de `img/` (max 1800 px, 600 Ko).
- `.github/workflows/site.yml` : publie automatiquement `index.html` après chaque modification.

## Revenir en arrière
Chaque modification enregistrée depuis Pages CMS ou par l'Action crée un commit Git. Pour annuler une modification :
`git revert <identifiant-du-commit>` puis `git push`.

## Tester en local (Windows)
- Vérifier sans écrire : `py scripts\generer.py --verifier`
- Générer la page : `py scripts\generer.py`
- Lancer les tests : `py scripts\generer.py selftest`
