"""La surveillance horaire, ouverte au médecin (SPEC §5.8).

L'infirmier remplit vingt-quatre lignes par jour ; jusqu'ici personne d'autre
ne les voyait. Le médecin ouvrait son évolution avec une seule valeur par
constante — celle qu'on lui disait à la visite — alors que les vingt-quatre
étaient dans la base (demande du service, 10 septembre).

Ce qui se vérifie ici n'est pas l'affichage, c'est ce qui le rendrait faux :
l'ordre des heures, le résumé de fin de ligne, et le fait que les deux écrans
du médecin appellent réellement ce rendu — un bloc écrit mais jamais branché
est le bug que la suite de tests ne voit pas.
"""

import ast
import importlib
import pathlib


MODULES = pathlib.Path(__file__).resolve().parent.parent / "rea" / "web" / "modules"


def _source(module: str) -> str:
    """`surveillance` (la grille du médecin), `evolution`, `visite`…"""
    return (MODULES / module / "vue.py").read_text(encoding="utf-8")


def _extremes(valeurs):
    from rea.web.modules.surveillance import vue

    return vue._rangee("fc", "FC", "/min", valeurs)["extremes"]


# -- l'ordre des heures ----------------------------------------------------

def test_la_journee_commence_a_la_prise_de_poste_du_matin():
    """7 h → 6 h, pas minuit → minuit.

    Les relevés d'une nuit sont rangés sous le jour où l'équipe a pris son
    poste : une diurèse notée à 3 h appartient à la journée de la veille. Une
    grille partant de minuit afficherait la fin de la nuit **avant** le matin
    qui l'a précédée — la courbe se lirait à l'envers.
    """
    vacations = importlib.import_module("rea.models.vacations")
    heures = vacations.heures_du_jour()
    assert len(heures) == 24
    assert len(set(heures)) == 24
    assert heures[0] == 7
    assert heures[-1] == 6
    # La nuit se lit d'une traite : 23 h vient juste avant 0 h.
    assert heures.index(23) + 1 == heures.index(0)


# -- la colonne de synthèse ------------------------------------------------

def test_les_constantes_se_resument_par_leurs_extremes():
    """Les deux chiffres qui décident : le plus bas et le plus haut. Une PA
    moyenne à 75 ne dit pas qu'on a passé la nuit à 55."""
    assert _extremes([60.0, 110.0, 90.0]) == "60–110"


def test_une_valeur_unique_ne_s_affiche_pas_comme_un_intervalle():
    assert _extremes([None, 88.0, None]) == "88"


def test_une_ligne_sans_aucune_mesure_ne_produit_pas_de_resume():
    assert _extremes([None, None]) == ""


def test_les_recueils_ne_passent_pas_par_le_resume_des_constantes():
    """Un recueil n'a pas de min-max : sa case porte un niveau, et ce qu'on
    veut en lire est le volume calculé. Les deux familles ne se rendent donc
    pas de la même façon, et c'est le seul endroit où l'écart se voit."""
    constantes = importlib.import_module("rea.services.constantes")
    vitales = {c for c, _l, _u in constantes.VITALES}
    assert not (vitales & set(constantes.CLES_NIVEAU))
    assert "diurese" in constantes.CLES_NIVEAU


# -- le branchement --------------------------------------------------------

def test_les_deux_ecrans_du_medecin_affichent_le_releve_infirmier():
    """Le bug que rien d'autre ne voit : un bloc écrit et jamais appelé.
    « Visite » pour le lire au pied du lit, l'onglet « Surveillance » pour
    le consulter en entier."""
    visite = (MODULES / "visite" / "templates" / "visite" / "visite.html").read_text(encoding="utf-8")
    onglet = (MODULES / "surveillance" / "templates" / "surveillance" / "onglet.html").read_text(
        encoding="utf-8")
    for gabarit in (visite, onglet):
        assert '{% include "surveillance/_grille.html" %}' in gabarit


def test_l_ecran_medecin_ne_modifie_pas_le_releve_infirmier():
    """La saisie appartient à celui qui est au lit du malade. Un médecin qui
    corrige à distance un relevé qu'il n'a pas fait écrase une observation."""
    for fichier in ("surveillance/routes.py", "surveillance/vue.py", "visite/routes.py"):
        arbre = ast.parse((MODULES / fichier).read_text(encoding="utf-8"))
        appels = {n.func.attr for n in ast.walk(arbre)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        for ecriture in ("enregistrer", "supprimer", "mettre_a_jour", "inserer"):
            assert ecriture not in appels, (fichier, ecriture)


def test_le_total_infirmier_est_propose_au_medecin_pas_ecrit_a_sa_place():
    """Le chiffre des 24 h reste celui du médecin : le relevé peut porter des
    trous, et un total partiel affiché comme une mesure entrerait tel quel
    dans le bilan hydrique."""
    source = _source("evolution")
    assert "Relevé infirmier" in source
    evo = importlib.import_module("rea.web.modules.evolution.vue")
    assert set(evo.RELEVE_HORAIRE) == {"diurese_24h"}


def test_le_medecin_voit_les_volumes_calcules_pas_les_niveaux_seuls():
    """Afficher les seuls niveaux ferait prendre « 900 à 13 h » pour une
    diurèse horaire de 900 mL."""
    assert "sorties_du_jour(" in _source("surveillance")


def test_un_total_incomplet_le_dit_au_medecin():
    """Un total amputé qui se présente comme complet est pire qu'un total
    absent : il se recopie dans l'observation."""
    assert "incomplet" in _source("evolution")
    # La grille dit ce qui empêche de lire un total comme une mesure.
    assert "s.anomalie" in _source("surveillance") and "reserves" in _source("surveillance")
