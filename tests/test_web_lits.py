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


def test_les_lits_libres_tiennent_une_ligne_et_la_carte_dit_ce_qui_attend(client, base):
    """Dix cartes « Libre » prenaient les deux tiers de l'écran ; une carte
    occupée dit maintenant ses relevés hors norme et sa pancarte à préparer."""
    from test_web import _compte, _entrer, _patient

    from rea.models import vacations
    from rea.services import constantes

    _compte(base)
    sid = _patient(base, lit=3)
    jour, heure = vacations.jour_de_vacation()[1].isoformat(), vacations.heures_du_jour()[0]
    constantes.enregistrer(base, sid, jour, heure, {"temperature": 39.6})
    _entrer(client)
    page = client.get("/lits").text
    libres = page.split('class="lits-libres"')[1].split("</div>")[0]
    assert "11 lits libres" in libres and 'href="/admission?lit=1"' in libres
    assert 'href="/admission?lit=3"' not in libres
    carte = page.split('class="carte lit occupe"')[1].split('class="lits-libres"')[0]
    assert "1 relevé hors norme" in carte and "pancarte à préparer" in carte
