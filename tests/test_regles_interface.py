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
import tomllib
from pathlib import Path

from rea.ui import champs, theme

RACINE = Path(__file__).resolve().parent.parent
ECRANS = sorted((RACINE / "rea" / "ui").glob("*.py"))
EMOJI = re.compile("[\U0001F000-\U0001FFFF✅❌️]")


def _chaines(chemin: Path):
    """Les chaînes du code, docstrings et commentaires exclus : c'est ce qui
    s'affiche, pas ce qui s'explique."""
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
    """Une icône d'interface est une icône Material (« :material/warning: »),
    dessinée dans la même police partout ; un emoji change d'un poste à
    l'autre et se lit comme une décoration."""
    trouves = [
        f"{chemin.name}:{ligne}"
        for chemin in ECRANS
        for ligne, texte in _chaines(chemin)
        if EMOJI.search(texte)
    ]
    assert not trouves, trouves


def test_toute_date_saisie_s_affiche_jour_mois_annee():
    """Streamlit affiche par défaut « 2026/11/30 » ; l'écran Visite écrivait
    « 30/11/2026 » juste à côté. Un seul format, celui qu'on lit en France."""
    sans_format = []
    for chemin in ECRANS:
        for n in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "date_input"):
                formats = [k.value for k in n.keywords if k.arg == "format"]
                if not formats or not (isinstance(formats[0], ast.Constant)
                                       and formats[0].value == "DD/MM/YYYY"):
                    sans_format.append(f"{chemin.name}:{n.lineno}")
    assert not sans_format, sans_format


def test_une_seule_couleur_d_alerte():
    """Le rouge est l'alerte, et l'alerte n'a qu'une couleur : les anciens
    noms en sont des alias, aucune autre teinte rouge ne circule."""
    assert theme.ROUGE == theme.ALERTE
    assert theme.VIOLET == theme.NEUTRE, "le violet ne portait aucun sens"
    assert theme.COULEUR_DISPOSITIF == {}, "un dispositif est un état, pas une alerte"
    assert theme.ALERTE not in theme.COULEUR_VOIE.values()


def test_la_couleur_ne_porte_jamais_seule_le_hors_norme():
    assert "haut" in theme.hors_norme("haut")
    assert "bas" in theme.hors_norme("bas")
    assert ">H<" in theme.hors_norme("haut", court=True)
    assert ">B<" in theme.hors_norme("bas", court=True)
    assert theme.hors_norme(None) == ""


def test_seuls_les_etats_marquent_la_bordure_d_un_bloc():
    for couleur in (theme.ALERTE, theme.ATTENTION, theme.OK):
        assert couleur in theme.style_bordure(couleur)
    for couleur in (theme.NEUTRE, theme.DISCRET, theme.ACCENT):
        assert theme.style_bordure(couleur) == ""


def test_virgule_decimale():
    assert champs.format_valeur(2.5) == "2,5"
    assert theme._virgule(0.25) == "0,25"


def test_les_polices_sont_livrees_avec_le_logiciel():
    """Le poste du service n'a pas toujours Internet : chaque police déclarée
    dans le thème doit exister dans static/, et le serveur doit servir ce
    dossier. Sans quoi Streamlit retombe en silence sur une autre police."""
    reglages = tomllib.loads((RACINE / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert reglages["server"]["enableStaticServing"] is True
    polices = reglages["theme"]["fontFaces"]
    assert {p["family"] for p in polices} == {"IBM Plex Sans", "IBM Plex Mono"}
    for p in polices:
        assert p["url"].startswith("app/static/"), p["url"]
        fichier = RACINE / "static" / p["url"].removeprefix("app/static/")
        assert fichier.is_file(), fichier
    assert (RACINE / "static" / "fonts" / "OFL.txt").is_file(), "licence de la police"
    assert reglages["theme"]["primaryColor"].lower() == theme.ACCENT


def test_un_bouton_principal_garde_son_fond():
    """Le fond blanc des boutons ordinaires ne doit pas atteindre le bouton
    principal : son texte est blanc, il devenait invisible (« Prendre », sur
    le poste infirmier)."""
    for regle in theme.CSS.split("}"):
        if f"background: {theme.FOND_CARTE}" in regle and 'stButton"] > button' in regle:
            assert ':not([kind="primary"])' in regle, regle
