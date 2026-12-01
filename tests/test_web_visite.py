"""La nouvelle interface : la visite, en lecture seule."""

from __future__ import annotations

from test_web import AUJOURDHUI, _compte, _entrer, _patient, client  # noqa: F401


def test_la_visite_montre_traitements_et_biologie(client, base):
    from rea.services import bilans

    _compte(base)
    sid = _patient(base)
    bilans.enregistrer_resultats(base, sid, f"{AUJOURDHUI.isoformat()}T06:00", {"k": 6.1, "crp": 120})
    _entrer(client)
    page = client.get(f"/sejour/{sid}/visite")
    assert page.status_code == 200
    assert "Imipénème" in page.text and "J3/7" in page.text
    assert "Biologie" in page.text and "6,1" in page.text
    # Le hors-norme porte son mot, pas seulement sa couleur.
    assert 'class="rea-hors"' in page.text
    assert "<form" not in page.text.split('class="visite"')[1].split("</main>")[0]


def test_le_texte_du_dossier_est_echappe(client, base):
    from rea.services import prescriptions

    _compte(base)
    sid = _patient(base)
    prescriptions.ajouter_ligne(base, sejour_id=sid, voie="PO", produit="<script>x</script>",
                                date_debut=AUJOURDHUI.isoformat(), dose=1, unite="g", rythme="x1/j")
    _entrer(client)
    page = client.get(f"/sejour/{sid}/visite")
    assert "<script>x</script>" not in page.text and "&lt;script&gt;" in page.text
