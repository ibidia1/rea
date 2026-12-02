"""Ce que le mode Visite montre, et sous quel titre.

Un écran de visite se lit debout, au lit du malade, dans l'ordre où les
questions se posent. Ces tests lisent la source plutôt que le rendu : les
écrans Streamlit ne s'exécutent pas hors du navigateur, et un bloc qui
disparaît d'un écran ne casse aucun test — c'est ainsi qu'un tableau des
variations était tombé sans qu'un seul des mille tests s'en aperçoive.
"""

from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
MODULES = RACINE / "rea" / "web" / "modules"
VISITE = (MODULES / "visite" / "vue.py").read_text(encoding="utf-8")
SURVEILLANCE = (MODULES / "surveillance" / "vue.py").read_text(encoding="utf-8")
PRESCRIT = (MODULES / "prescrit" / "vue.py").read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# La sédation, qui n'est pas prescrite en ligne
# --------------------------------------------------------------------------

def test_la_sedation_s_affiche_dans_le_bloc_pse_de_la_visite():
    """Elle est posée comme dispositif : sans reprise explicite, la seule
    vitesse qu'un infirmier règle sur une pompe n'apparaît pas du tout."""
    assert "prescrit_vue.sedation(" in VISITE
    assert 'code_voie == "PSE"' in VISITE


def test_la_ligne_de_sedation_est_publique_et_partagee():
    """Une seconde copie dans la visite finirait par diverger de l'original
    (celui du Prescrit)."""
    assert "def sedation(" in PRESCRIT
    assert "def sedation(" not in VISITE


def test_un_patient_sedate_sans_autre_traitement_voit_quand_meme_son_bloc():
    """Le bloc PSE ne doit pas être sauté quand la sédation est seule."""
    assert "if not lignes and not synthetique:" in VISITE
    assert "if not any(par_voie.values()) and not sedation:" in VISITE


# --------------------------------------------------------------------------
# Les blocs de l'écran
# --------------------------------------------------------------------------

@pytest.mark.parametrize("titre", [
    "Bilan entrées / sorties",
    "Bilan infectieux",
    "Avis spécialisés",
    "Explorations faites",
])
def test_chaque_bloc_demande_existe(titre):
    assert f'"{titre}' in VISITE, f"le bloc « {titre} » a disparu de la visite"


def test_les_avis_ne_sont_plus_ranges_sous_l_infectieux():
    """Un avis de chirurgie sous un titre qui parle de germes se cherche là
    où personne n'aurait l'idée de le chercher."""
    assert '"Infectieux et avis"' not in VISITE
    assert "def _avis(" in VISITE
    assert "def _infectieux(" in VISITE
    # Les avis sont bien sortis de la fonction infectieux.
    debut = VISITE.index("def _infectieux(")
    fin = VISITE.index("def _avis(")
    assert "avis_service" not in VISITE[debut:fin]


def _ordre() -> dict[str, list[str]]:
    from rea.web.modules.visite import vue

    return {cle: [f.__name__ for f in fonctions] for cle, fonctions in vue.ordre_des_blocs()}


def test_l_infectieux_suit_immediatement_la_biologie():
    """Une CRP et une hémoculture se lisent l'une contre l'autre."""
    droite = _ordre()["droite"]
    assert droite.index("_infectieux") == droite.index("_biologie") + 1


def test_le_bilan_est_sous_les_traitements():
    """Les entrées viennent des traitements : les séparer obligerait à
    remonter l'écran pour savoir d'où sort le chiffre."""
    assert _ordre()["gauche"] == ["_traitements", "_bilan_entrees_sorties"]


def test_explorations_et_avis_sont_cote_a_cote_sous_les_colonnes():
    """Demande du service, 2 décembre : ils allongeaient la colonne de droite."""
    assert _ordre()["dessous"] == ["_explorations", "_avis"]


def test_le_bilan_donne_une_ligne_par_drain():
    """Deux redons qui donnent 90 et 410 ne se lisent pas comme deux qui
    donnent 250 chacun."""
    assert "bilan.detail_drains" in VISITE


def test_le_bilan_dit_ce_qui_manque_au_lieu_d_afficher_un_chiffre_faux():
    assert "motif_indisponible" in VISITE


# --------------------------------------------------------------------------
# Le tableau de surveillance
# --------------------------------------------------------------------------

def test_le_tableau_montre_les_drains_et_pas_seulement_la_diurese():
    assert "drains_du_jour(" in SURVEILLANCE
    assert "cle_drain(" in SURVEILLANCE


def test_les_drains_du_tableau_portent_un_nom_lisible():
    """« drain:8f3a-… » ne se lit pas au lit du malade : la rangée porte le
    nom que le service donne au drain."""
    assert 'd["libelle"]' in SURVEILLANCE


# --------------------------------------------------------------------------
# Demande du 27 septembre
# --------------------------------------------------------------------------

def test_le_bilan_entrees_sorties_est_resume():
    """Entrées, sorties, net : plus de ligne par soluté à la visite."""
    debut = VISITE.index("def _bilan_entrees_sorties(")
    fin = VISITE.index("def ", debut + 10)
    assert "detail_entrees" not in VISITE[debut:fin]
    assert '"Sorties"' in VISITE[debut:fin]


def test_les_explorations_montrent_les_dernieres_de_chaque_type():
    """Un DTC se compare au précédent : les trois derniers de chaque type."""
    assert "DERNIERS_PAR_TYPE = 3" in VISITE
    assert "par_type" in VISITE
