"""Chaque page de l'interface web s'ouvre, pour chaque rôle, sur la base de
démonstration chargée à fond — l'application entière, pas un module.

Repris de l'ancien `tests/test_ecrans.py` (interface Streamlit, conservé sur
la branche `streamlit`). Pourquoi ce fichier (audit du 27 septembre 2026) :
un module renommé faisait planter l'application juste après la connexion, et
aucun test ne lançait le point d'entrée. Ce n'est pas une recette — une page
qui s'ouvre n'est pas forcément juste — mais une page qui plante ne peut plus
passer inaperçue.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

from test_web import _entrer, _jeton, client  # noqa: F401  (fixture)

RACINE = Path(__file__).resolve().parent.parent

PAGES_DU_SEJOUR = ("visite", "identite", "prescrit", "actes", "bilans", "evolution",
                   "sortie", "surveillance")
PAGES_DE_SERVICE = ("/", "/lits", "/alertes", "/poste", "/poste/malades", "/surveillant",
                    "/recherche", "/mon-code", "/admission")
PAGES_D_ADMINISTRATION = ("/administration", "/administration/comptes",
                          "/administration/essai", "/administration/etiquettes",
                          "/administration/fiches", "/administration/journal",
                          "/administration/molecules", "/administration/protocoles",
                          "/administration/referentiels", "/administration/regles",
                          "/administration/sauvegardes")


def test_chaque_import_du_depot_designe_un_module_qui_existe():
    """Un `import rea.xxx` qui ne mène nulle part — module renommé, déplacé —
    ne se voit qu'à l'exécution de la ligne. On les vérifie tous, d'avance."""
    manquants = []
    fichiers = [*RACINE.joinpath("rea").rglob("*.py"), *RACINE.joinpath("outils").glob("*.py")]
    for fichier in fichiers:
        arbre = ast.parse(fichier.read_text(encoding="utf-8"))
        paquet = ".".join(fichier.relative_to(RACINE).with_suffix("").parts[:-1])
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.ImportFrom):
                if noeud.level:
                    base_paquet = paquet.split(".")
                    base_paquet = base_paquet[:len(base_paquet) - noeud.level + 1]
                    module = ".".join(base_paquet + ([noeud.module] if noeud.module else []))
                else:
                    module = noeud.module or ""
                candidats = [module] if noeud.module or not noeud.level else []
                # `from . import x` : x est un sous-module (ou un nom du paquet).
                candidats += [f"{module}.{alias.name}" for alias in noeud.names
                              if importlib.util.find_spec(module) is not None
                              and not hasattr(importlib.import_module(module), alias.name)]
            elif isinstance(noeud, ast.Import):
                candidats = [alias.name for alias in noeud.names]
            else:
                continue
            for nom in candidats:
                if nom.split(".")[0] != "rea":
                    continue
                if importlib.util.find_spec(nom) is None:
                    manquants.append(f"{fichier.relative_to(RACINE)} : {nom}")
    assert not manquants, "Imports vers des modules inexistants :\n" + "\n".join(manquants)


@pytest.fixture()
def demonstration(base):
    """La base que charge l'icône « Réanimation - Démonstration »."""
    sys.path.insert(0, str(RACINE / "outils"))
    import base_demonstration

    return base_demonstration.construire(base)


def test_la_demonstration_tient_dans_ses_blocs(demonstration, base):
    """La démonstration montre une feuille remplie comme le service la
    remplit : chaque ligne dans le bloc de sa voie, aucune ne déborde."""
    import patient_demonstration

    from rea.printing import feuille
    from rea.services import feuille_dossier

    dossier = feuille_dossier.rassembler(base, demonstration["polytrauma"],
                                         patient_demonstration.AUJ)
    html = feuille.generer(dossier)
    assert feuille.COULEUR_VOIE_EMPRUNTEE not in html
    assert "⚠" not in feuille.contexte(dossier)["pied"]


def _ouvrir(client, url: str) -> int:  # noqa: F811
    reponse = client.get(url)
    if reponse.status_code >= 500:
        pytest.fail(f"{url} : {reponse.status_code}\n{reponse.text[:600]}")
    return reponse.status_code


@pytest.mark.parametrize("nom", ["Démo — Administrateur", "Démo — Senior", "Démo — Résident",
                                 "Démo — Interne", "Démo — Surveillant",
                                 "Démo — Infirmière de jour"])
def test_chaque_page_s_ouvre_pour_chaque_role(client, demonstration, nom):  # noqa: F811
    """Aucune page ne plante (5xx) ; une page interdite au rôle répond 403
    ou renvoie ailleurs, jamais une erreur du serveur."""
    import base_demonstration

    _entrer(client, nom, base_demonstration.CODE_DEMONSTRATION)
    urls = [*PAGES_DE_SERVICE, *PAGES_D_ADMINISTRATION]
    for sid in (demonstration["polytrauma"], demonstration["patiente"]):
        urls += [f"/sejour/{sid}/{page}" for page in PAGES_DU_SEJOUR]
        urls += [f"/poste/sejour/{sid}", f"/sejour/{sid}/admission/modifier"]
    urls += [f"/lit/{lit}" for lit in (1, 2, 3)]
    codes = {url: _ouvrir(client, url) for url in urls}
    assert codes["/"] in (200, 303)
    assert codes["/lits"] == 200


def test_chaque_vue_de_la_recherche_s_ouvre(client, demonstration):  # noqa: F811
    import base_demonstration

    from rea.web.modules.recherche.vue import VUES

    _entrer(client, "Démo — Senior", base_demonstration.CODE_DEMONSTRATION)
    for vue, libelle in VUES:
        page = client.get(f"/recherche?vue={vue}")
        assert page.status_code == 200, (vue, page.text[:600])
        assert libelle.replace("'", "&#39;") in page.text, vue


def test_la_page_de_connexion_s_ouvre_et_porte_son_jeton(client):  # noqa: F811
    assert _jeton(client)
