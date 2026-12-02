"""Un même examen à plusieurs heures de la journée (Hb toutes les 6 h)."""

from __future__ import annotations

from datetime import date

JOUR = date.today().isoformat()


def _sejour(base, lit=2):
    from rea.services import sejours

    pid = sejours.creer_patient(base, matricule=f"R-{lit}", nom_affichage=f"Patient {lit}",
                                date_naissance="1960-01-01", sexe="M")
    return sejours.creer_sejour(base, patient_id=pid, lit_admission=lit, date_admission=JOUR)


def test_une_base_ancienne_perd_l_index_d_un_examen_par_jour(base):
    from rea.services import prelevements, prescriptions

    # La base telle que la laissait la version précédente.
    base.connexion.execute("DROP INDEX IF EXISTS idx_bilan_demande_heure")
    base.connexion.execute(
        "CREATE UNIQUE INDEX idx_bilan_demande_unique ON bilan_demande(journee_id, examen_code)")
    base._initialiser_schema()
    sid = _sejour(base)
    assert prescriptions.ajouter_bilans_demandes(base, sid, JOUR, ["nfs"], ["23:00", "04:00"]) == 2
    assert sorted(d["heure"] for d in prelevements.demandes_du_jour(base, sid, JOUR)) == [4, 23]


def test_ajouter_ne_duplique_pas_et_retirer_vise_une_seule_demande(base):
    from rea.services import prelevements, prescriptions

    sid, autre = _sejour(base), _sejour(base, lit=3)
    prescriptions.ajouter_bilans_demandes(base, sid, JOUR, ["nfs", "crp"], ["08:00"])
    assert prescriptions.ajouter_bilans_demandes(base, sid, JOUR, ["nfs"], ["08:00", "14:00"]) == 1
    journee = prescriptions.pancarte_du_jour(base, sid, JOUR)["bilans_demandes"]
    nfs_8 = next(d for d in journee if d["examen_code"] == "nfs" and d["heure_prelevement"] == "08:00")
    # Une demande d'un autre patient ne se retire pas d'ici.
    assert not prescriptions.retirer_bilan_demande(base, autre, nfs_8["id"])
    assert prescriptions.retirer_bilan_demande(base, sid, nfs_8["id"])
    assert sorted((d["examen_code"], d["heure"]) for d in prelevements.demandes_du_jour(base, sid, JOUR)) \
        == [("crp", 8), ("nfs", 14)]
    # Redemandée, elle reprend sa ligne.
    assert prescriptions.ajouter_bilans_demandes(base, sid, JOUR, ["nfs"], ["08:00"]) == 1


def test_les_heures_repetees_s_arretent_a_la_fin_de_la_journee():
    from rea.models import prescription as dom

    assert dom.heures_repetees(23, 6) == (23, 5)
    assert dom.heures_repetees(8, 4) == (8, 12, 16, 20, 0, 4)
    assert dom.heures_repetees(10, None) == (10,)
    assert dom.heures_repetees(7, 2) == (7,)  # 7 h est la dernière heure de la feuille
