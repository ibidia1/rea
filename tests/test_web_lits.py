"""La nouvelle interface : le tableau des lits et la vue de la visite."""

from __future__ import annotations

from datetime import timedelta

from test_web import AUJOURDHUI, _compte, _entrer, _patient, client  # noqa: F401


def test_synoptique_echeances_et_dispositifs_anciens(client, base):
    from rea.services import dispositifs, prescriptions

    _compte(base)
    sid = _patient(base)
    prescriptions.ajouter_ligne(base, sejour_id=sid, voie="IV", produit="Amikacine",
                                date_debut=(AUJOURDHUI - timedelta(days=2)).isoformat(),
                                dose=1, unite="g", rythme="x1", duree_prevue_jours=3)
    dispositifs.poser(base, sejour_id=sid, type_="intubation",
                      date_pose=(AUJOURDHUI - timedelta(days=8)).isoformat())
    _entrer(client)
    page = client.get("/lits").text
    assert "Synoptique du service" in page
    assert "Imipénème J3/7" in page
    assert "Amikacine — dernier jour (J3/3)" in page
    assert "Dispositifs de 7 jours ou plus" in page and "Aucun." not in page
    assert f'href="/sejour/{sid}/visite"' in page


def test_service_vide(client, base):
    _compte(base)
    _entrer(client)
    page = client.get("/lits").text
    assert "Synoptique du service" not in page
    assert "Aucune échéance" in page
