"""Le carnet des calculs : l'IGS II et la courbe du SOFA que la Recherche
demande pour chaque séjour, à chaque vue, sont calculés une fois — et oubliés
dès que le dossier du séjour bouge.

Un score gardé à tort est un chiffre faux sans aucun symptôme. Technique de
test : transitions d'état (ISO/IEC/IEEE 29119-4, §5.2.8) — chaque événement
qui peut changer la base est essayé (écriture dans le séjour, dans un autre
séjour, chez le patient, au milieu d'un calcul, dans une transaction,
restauration, barème rechargé, écriture qu'on ne sait pas rattacher), et l'on
compte les calculs refaits.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RACINE = Path(__file__).resolve().parent.parent


@pytest.fixture()
def dossiers(base, monkeypatch):
    """Deux patients admis le 1er septembre, et le compte des calculs."""
    from rea.services import scores, sejours

    calcules: list[str] = []
    vrai = scores._faits_du_jour

    def compter(b, sejour_id, jour):
        calcules.append(sejour_id)
        return vrai(b, sejour_id, jour)

    monkeypatch.setattr(scores, "_faits_du_jour", compter)

    def admettre(matricule: str, lit: int) -> tuple[str, str]:
        pid = sejours.creer_patient(base, matricule=matricule, nom_affichage=matricule,
                                    date_naissance="1954-01-01", sexe="M")
        sid = sejours.creer_sejour(base, patient_id=pid, date_admission="2026-09-01",
                                   lit_admission=lit, type_admission="medicale",
                                   maladie_chronique_igs2="aucune")
        base.mettre_a_jour("sejour", sid, {"date_sortie": "2026-09-05"})
        return pid, sid

    (pid, sid), (_autre_pid, autre) = admettre("C-1", 1), admettre("C-2", 2)
    return SimpleNamespace(base=base, scores=scores, pid=pid, sid=sid, autre=autre,
                           calcules=calcules)


def _uree(d, sejour_id: str, valeur: float) -> None:
    from rea.services import bilans

    bilans.enregistrer_resultats(d.base, sejour_id=sejour_id, date_heure="2026-09-01T06:00",
                                 valeurs={"uree": valeur})


def test_l_igs2_n_est_calcule_qu_une_fois_tant_que_rien_ne_bouge(dossiers):
    d = dossiers
    premier = d.scores.igs2(d.base, d.sid)
    assert d.scores.igs2(d.base, d.sid) is premier
    d.scores.mortalite_predite(d.base, d.sid)
    assert d.calcules == [d.sid]


def test_une_ecriture_dans_le_dossier_fait_recalculer_ce_sejour_seulement(dossiers):
    d = dossiers
    avant = d.scores.igs2(d.base, d.sid).total
    d.scores.igs2(d.base, d.autre)
    _uree(d, d.sid, 35)
    apres = d.scores.igs2(d.base, d.sid).total
    assert apres == avant + 10, "l'urée ≥ 30 mmol/L vaut 10 points"
    d.scores.igs2(d.base, d.autre)
    assert d.calcules == [d.sid, d.autre, d.sid], "l'autre séjour n'est pas recalculé"


def test_une_ecriture_chez_le_patient_fait_recalculer_ses_sejours(dossiers):
    """L'âge compte dans l'IGS II : une date de naissance corrigée change le
    score de tous les séjours du patient."""
    d = dossiers
    d.scores.igs2(d.base, d.sid)
    d.base.mettre_a_jour("patient", d.pid, {"date_naissance": "1930-01-01"})
    d.scores.igs2(d.base, d.sid)
    assert d.calcules == [d.sid, d.sid]


def test_une_ligne_rattachee_par_une_autre_table_est_retrouvee(dossiers):
    """Un bilan demandé est rangé sous une journée, pas sous un séjour."""
    from rea.services import prescriptions

    d = dossiers
    d.scores.igs2(d.base, d.sid)
    d.scores.igs2(d.base, d.autre)
    prescriptions.definir_bilans_demandes(d.base, d.sid, "2026-09-02", [("uree", "06:00")])
    d.scores.igs2(d.base, d.sid)
    d.scores.igs2(d.base, d.autre)
    assert d.calcules == [d.sid, d.autre, d.sid]


def test_un_calcul_pendant_lequel_un_autre_poste_ecrit_n_est_pas_garde(dossiers, monkeypatch):
    """Le calcul a lu l'urée d'avant ; l'urée d'après arrive pendant qu'il
    finit. Le ranger donnerait un score périmé jusqu'à la prochaine écriture."""
    d = dossiers
    compter = d.scores._faits_du_jour
    deja = []

    def ecrire_pendant(b, sejour_id, jour):
        faits = compter(b, sejour_id, jour)
        if not deja:
            deja.append(1)
            _uree(d, d.sid, 35)
        return faits

    monkeypatch.setattr(d.scores, "_faits_du_jour", ecrire_pendant)
    perime = d.scores.igs2(d.base, d.sid).total
    juste = d.scores.igs2(d.base, d.sid).total
    assert juste == perime + 10
    assert d.calcules == [d.sid, d.sid]


def test_rien_n_est_garde_au_milieu_d_une_transaction(dossiers):
    """Ce qu'on lit dans une transaction peut encore être annulé."""
    d = dossiers
    with pytest.raises(RuntimeError):
        with d.base.transaction():
            _uree(d, d.sid, 35)
            assert d.scores.igs2(d.base, d.sid).total > 0
            d.scores.igs2(d.base, d.sid)
            raise RuntimeError("annulée")
    sans_uree = d.scores.igs2(d.base, d.sid)
    assert all(c.code != "uree" or not c.renseignee for c in sans_uree.composantes)
    assert d.calcules == [d.sid, d.sid, d.sid]


def test_une_restauration_vide_le_carnet(dossiers):
    d = dossiers
    sauvegarde = d.base.sauvegarder(motif="manuelle")
    _uree(d, d.sid, 35)
    avec_uree = d.scores.igs2(d.base, d.sid).total
    d.base.restaurer(sauvegarde)
    assert d.scores.igs2(d.base, d.sid).total == avec_uree - 10
    assert d.calcules == [d.sid, d.sid]


def test_un_bareme_recharge_fait_tout_recalculer(dossiers):
    """Un barème corrigé sur place (Administration → Règles) est rechargé."""
    from rea import aides

    d = dossiers
    d.scores.igs2(d.base, d.sid)
    aides.recharger()
    d.scores.igs2(d.base, d.sid)
    assert d.calcules == [d.sid, d.sid]


def test_une_ecriture_qu_on_ne_sait_pas_rattacher_vide_tout(dossiers):
    d = dossiers
    d.scores.igs2(d.base, d.sid)
    d.base.journaliser_evenement(action="essai", details={})
    d.scores.igs2(d.base, d.sid)
    assert d.calcules == [d.sid, d.sid]


def test_la_courbe_du_sofa_est_gardee_et_rendue_en_copie(dossiers):
    d = dossiers
    from rea.services import evolution

    evolution.enregistrer_elements(d.base, d.sid, "2026-09-02", {"glasgow": 8})
    courbe = d.scores.evolution_sofa(d.base, d.sid)
    calculs = len(d.calcules)
    courbe.append(("2099-01-01", 99))
    assert d.scores.evolution_sofa(d.base, d.sid) == courbe[:-1]
    assert len(d.calcules) == calculs, "la courbe n'est pas recalculée"


def test_les_ecritures_cliniques_se_rattachent_toutes_a_un_sejour(base):
    """Sinon chaque relevé viderait le carnet entier, et la Recherche
    redeviendrait lente pendant la journée : toutes les écritures que la
    base de démonstration laisse au journal sont rattachées à leur séjour."""
    sys.path.insert(0, str(RACINE / "outils"))
    import base_demonstration

    base_demonstration.construire(base)
    tables = base.requete(
        "SELECT table_cible, MAX(ligne_id) AS ligne_id FROM journal "
        "WHERE action != 'restauration' AND table_cible != 'systeme' GROUP BY table_cible"
    )
    assert len(tables) > 10
    perdues = [t["table_cible"] for t in tables
               if t["table_cible"] not in base._SANS_SEJOUR
               and base._sejours_de(t["table_cible"], t["ligne_id"]) is None]
    assert not perdues
