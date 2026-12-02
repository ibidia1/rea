"""L'ordre des voies : entrées, PSE, IV, PO, SC, aérosols, soins locaux, kiné.

C'est l'ordre de la visite — on commence par ce qui coule, on finit par ce
qui se fait au lit — demandé par le service le 10 septembre 2026. Il vaut
partout où les traitements se suivent : écran Prescrit, mode Visite,
regroupement par voie du service, observation générée.
"""


from rea import listes
from rea.services import prescriptions as prescriptions_service

ORDRE_DEMANDE = ("ENTREES", "PSE", "IV", "PO", "SC", "AEROSOL", "SOINS", "KINE")


def test_l_ordre_du_referentiel_est_celui_du_service():
    assert listes.ORDRE_VOIES == ORDRE_DEMANDE


def test_toutes_les_voies_declarees_sont_dans_l_ordre():
    """Une voie oubliée dans « ordre » ne s'afficherait nulle part."""
    assert set(listes.ORDRE_VOIES) == set(listes.VOIES)


def test_le_regroupement_par_voie_suit_cet_ordre():
    lignes = [
        {"voie": "PO", "produit": "Paracétamol"},
        {"voie": "ENTREES", "produit": "SG5"},
        {"voie": "IV", "produit": "Imipénème"},
        {"voie": "PSE", "produit": "Noradrénaline"},
    ]
    groupes = prescriptions_service.lignes_par_voie(lignes)
    assert list(groupes) == list(ORDRE_DEMANDE)


def test_une_voie_inconnue_ne_perd_pas_sa_ligne():
    """Un ancien enregistrement dont la voie a disparu du référentiel reste
    affiché, à la fin, plutôt que d'être escamoté."""
    groupes = prescriptions_service.lignes_par_voie([{"voie": "XXX", "produit": "?"}])
    assert groupes["XXX"] == [{"voie": "XXX", "produit": "?"}]


def test_aucun_selecteur_n_est_colore_par_son_rang():
    """Le sélecteur de voie était coloré bouton par bouton, par leur rang
    (`nth-of-type`) : les onglets de la Recherche portaient les couleurs des
    voies. Les voies n'ont plus de couleur (règles d'interface communes avec
    NéoParcours) ; aucune règle ne vise un bouton par son rang."""
    from pathlib import Path

    from rea.web import couleurs

    css = (Path(__file__).resolve().parent.parent / "rea" / "web" / "static"
           / "rea.css").read_text(encoding="utf-8")
    assert ":nth-of-type(" not in css
    assert set(couleurs.COULEUR_VOIE) == set(listes.ORDRE_VOIES)
    assert len(set(couleurs.COULEUR_VOIE.values())) == 1, "une voie ne se reconnaît pas à sa couleur"
    assert couleurs.ALERTE not in couleurs.COULEUR_VOIE.values()


def test_les_ecrans_ne_reordonnent_pas_les_voies_dans_leur_code():
    """Règle R2 : l'ordre se change dans le référentiel, pas dans le code."""
    from pathlib import Path

    modules = Path(__file__).resolve().parent.parent / "rea" / "web" / "modules"
    for chemin in [modules / "prescrit" / "vue.py", modules / "visite" / "vue.py"]:
        source = chemin.read_text(encoding="utf-8")
        assert "ORDRE_VOIES" in source, chemin.name
        assert "sorted(listes.ORDRE_VOIES" not in source, chemin.name
