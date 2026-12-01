"""Les alertes de la surveillance horaire : une valeur hors norme ne
disparaît jamais seule (règle d'interface D48 de NéoParcours)."""

from __future__ import annotations

from datetime import date

import pytest

JOUR = date.today().isoformat()


@pytest.fixture()
def sejour(base):
    from rea.services import sejours

    pid = sejours.creer_patient(base, matricule="A-1", nom_affichage="Patient Alerte",
                                date_naissance="1960-01-01", sexe="M")
    return sejours.creer_sejour(base, patient_id=pid, lit_admission=4, date_admission=JOUR)


def test_les_normes_se_lisent_en_mots():
    from rea.models import surveillance as dom

    assert dom.norme("temperature").texte == "36–38,3 °C"
    assert dom.norme("spo2").texte == "≥ 92 %"
    assert dom.interpreter("pas", 85) == ("bas", "sous 90 mmHg")
    assert dom.interpreter("dextro", 2.1) == ("haut", "au-dessus de 1,8 g/L")
    assert dom.interpreter("fc", 80) == (None, "")
    assert dom.pam(100, 50) == 67
    assert (dom.tendance(3, 2), dom.tendance(2, 3), dom.tendance(2, 2), dom.tendance(2, None)) == \
        ("↑", "↓", "→", "")
    assert not dom.normes_signees()  # proposées, à faire signer par un senior


def test_une_valeur_hors_norme_ouvre_une_alerte_et_une_seule(base, sejour):
    from rea.services import alertes, constantes

    constantes.enregistrer(base, sejour, JOUR, 10, {"pas": 85, "pad": 40, "fc": 80})
    messages = sorted(a["message"] for a in alertes.ouvertes(base))
    assert messages == ["PA syst. 85 mmHg — sous 90 mmHg", "PAM 55 mmHg — sous 65 mmHg"]
    constantes.enregistrer(base, sejour, JOUR, 10, {"pas": 85, "pad": 40, "fc": 80})
    assert len(alertes.ouvertes(base)) == 2


def test_une_valeur_corrigee_ne_ferme_pas_l_alerte(base, sejour):
    from rea.services import alertes, constantes

    constantes.enregistrer(base, sejour, JOUR, 10, {"spo2": 82})
    constantes.enregistrer(base, sejour, JOUR, 10, {"spo2": 96})
    constantes.enregistrer(base, sejour, JOUR, 11, {"spo2": 97})
    [a] = alertes.ouvertes(base)
    assert a["message"] == "SpO₂ 82 % — sous 92 %" and a["lit_admission"] == 4


def test_la_chute_du_glasgow_alerte_meme_sans_borne(base, sejour):
    from rea.services import alertes, constantes

    constantes.enregistrer(base, sejour, JOUR, 22, {"glasgow": 14})
    constantes.enregistrer(base, sejour, JOUR, 23, {"glasgow": 13})
    assert alertes.ouvertes(base) == []
    # 2 h du matin, rangé sous le même jour de service : comparé à 23 h.
    constantes.enregistrer(base, sejour, JOUR, 2, {"glasgow": 10})
    [a] = alertes.ouvertes(base)
    assert a["message"] == "Glasgow 10 — baisse de 3 points (précédent 13)"


def test_conduite_infirmier_puis_medecin(base, sejour):
    from rea.services import alertes, constantes, utilisateurs

    inf = utilisateurs.creer(base, "Inf", "infirmier")
    med = utilisateurs.creer(base, "Dr", "senior")
    constantes.enregistrer(base, sejour, JOUR, 10, {"temperature": 39.2}, utilisateur_id=inf)
    [a] = alertes.ouvertes(base)
    with pytest.raises(ValueError):
        alertes.noter_conduite(base, a["id"], "traitement_adapte", qui="infirmier",
                               utilisateur_id=inf)
    assert alertes.noter_conduite(base, a["id"], "medecin_prevenu", qui="infirmier",
                                  utilisateur_id=inf) == "signalee"
    [a] = alertes.ouvertes(base)
    assert a["statut"] == "signalee" and a["signalee_par_nom"] == "Inf"
    with pytest.raises(ValueError):
        alertes.noter_conduite(base, a["id"], "autre", "", qui="medecin", utilisateur_id=med)
    assert alertes.noter_conduite(base, a["id"], "traitement_adapte", "paracétamol",
                                  qui="medecin", utilisateur_id=med) == "traitee"
    assert alertes.ouvertes(base) == []
    [jour] = alertes.du_sejour(base, sejour, JOUR)
    assert jour["traitee_par_nom"] == "Dr"
    assert jour["conduite_texte"] == "Traitement adapté (voir le prescrit) — paracétamol"
    with pytest.raises(ValueError):
        alertes.noter_conduite(base, a["id"], "attendu", qui="medecin", utilisateur_id=med)


def test_un_patient_sorti_ne_garde_pas_d_alerte_a_l_ecran(base, sejour):
    from rea.services import alertes, constantes, sejours

    constantes.enregistrer(base, sejour, JOUR, 10, {"fc": 150})
    sejours.cloturer_sejour(base, sejour, date_heure_sortie=f"{JOUR}T12:00", mode_sortie="domicile")
    assert alertes.ouvertes(base) == []
