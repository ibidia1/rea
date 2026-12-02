"""Les règles d'interface communes avec NéoParcours (décision D48 de son
dossier de construction), tenues par des tests plutôt que par la vigilance.

* une seule couleur d'alerte, jamais porteuse seule du sens ;
* pas de couleur décorative, pas d'emoji ;
* des dates écrites en clair, dans un seul format (JJ/MM/AAAA) ;
* la virgule décimale ;
* les polices livrées avec le logiciel, qui tourne sans Internet.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
WEB = RACINE / "rea" / "web"
ECRANS = sorted(WEB.rglob("*.py"))
GABARITS = sorted(WEB.rglob("*.html"))
CSS = (WEB / "static" / "rea.css").read_text(encoding="utf-8")
EMOJI = re.compile("[\U0001F000-\U0001FFFF✅❌️]")


def _chaines(chemin: Path):
    """Les chaînes du code, docstrings exclues : c'est ce qui s'affiche, pas
    ce qui s'explique."""
    arbre = ast.parse(chemin.read_text(encoding="utf-8"))
    docstrings = set()
    for n in ast.walk(arbre):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            premier = n.body[0] if n.body else None
            if isinstance(premier, ast.Expr) and isinstance(premier.value, ast.Constant):
                docstrings.add(id(premier.value))
    for n in ast.walk(arbre):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings:
            yield n.lineno, n.value


def test_aucun_emoji_a_l_ecran():
    """Un emoji change d'un poste à l'autre et se lit comme une décoration
    (règle D48 : ni emoji ni dégradé)."""
    trouves = [f"{c.name}:{l}" for c in ECRANS for l, t in _chaines(c) if EMOJI.search(t)]
    trouves += [c.name for c in GABARITS if EMOJI.search(c.read_text(encoding="utf-8"))]
    assert not trouves, trouves


def test_toute_date_saisie_s_affiche_jour_mois_annee():
    """Le champ date du navigateur affiche « 11/30/2026 » sur un poste réglé
    en anglais : les dates se tapent en texte, jj/mm/aaaa, partout."""
    fautifs = [c.name for c in GABARITS if 'type="date"' in c.read_text(encoding="utf-8")]
    assert not fautifs, fautifs


def test_une_seule_couleur_d_alerte():
    """Le rouge est l'alerte, et l'alerte n'a qu'une couleur ; une voie de
    prescription n'est jamais colorée comme une alerte."""
    from rea.web import couleurs

    assert couleurs.ALERTE not in couleurs.COULEUR_VOIE.values()
    rouges = set(re.findall(r"--alerte:\s*(#[0-9a-fA-F]{6})", CSS))
    assert rouges == {couleurs.ALERTE}


def test_la_couleur_ne_porte_jamais_seule_le_hors_norme():
    from rea.web import couleurs

    assert "haut" in couleurs.hors_norme("haut")
    assert "bas" in couleurs.hors_norme("bas")
    assert ">H<" in couleurs.hors_norme("haut", court=True)
    assert ">B<" in couleurs.hors_norme("bas", court=True)
    assert couleurs.hors_norme(None) == ""


def test_seuls_les_etats_marquent_la_bordure_d_un_bloc():
    from rea.web import couleurs

    for couleur in (couleurs.ALERTE, couleurs.ATTENTION, couleurs.OK):
        assert couleur in couleurs.style_bordure(couleur)
    for couleur in (couleurs.NEUTRE, couleurs.DISCRET, couleurs.ACCENT):
        assert couleurs.style_bordure(couleur) == ""


def test_virgule_decimale():
    from rea.web.gabarits import nombre

    assert nombre(2.5) == "2,5"
    assert nombre(0.25) == "0,25"


def test_les_polices_sont_livrees_avec_le_logiciel():
    """Le poste du service n'a pas toujours Internet : chaque police déclarée
    dans la feuille de style existe dans static/fonts, que le serveur sert."""
    urls = re.findall(r'url\("/static/polices/([^"]+)"\)', CSS)
    assert {"IBM Plex Sans", "IBM Plex Mono"} <= set(re.findall(r'font-family: "([^"]+)"', CSS))
    assert urls
    for nom in urls:
        assert (RACINE / "static" / "fonts" / nom).is_file(), nom
    assert (RACINE / "static" / "fonts" / "OFL.txt").is_file(), "licence de la police"


def test_un_bouton_principal_garde_son_fond():
    """Son texte est blanc : sans fond coloré, il deviendrait invisible
    (« Prendre », sur le poste infirmier)."""
    regle = re.search(r"\.bouton\.principal \{([^}]*)\}", CSS).group(1)
    assert "background: var(--accent)" in regle and "color: #fff" in regle
