"""La nouvelle interface : sortie et devenir à J28."""

from __future__ import annotations

from datetime import timedelta

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, _patient, client  # noqa: F401


def test_cloturer_le_sejour(client, base):
    from rea.services import lits, sejours

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/sortie"
    assert client.get(url).status_code == 200
    r = client.post(url, data={
        "mode_sortie": "domicile", "jour": AUJOURDHUI.strftime("%d/%m/%Y"), "heure": "15h",
        "complication": "absente", "ordonnance": "Paracétamol", "csrf": _jeton(client, url)})
    assert r.status_code == 303, r.text[:500]
    sejour = sejours.sejour_avec_patient(base, sid)
    assert sejour["date_sortie"].startswith(AUJOURDHUI.isoformat()) and sejour["mode_sortie"] == "domicile"
    assert 3 in lits.lits_libres(base)
    page = client.get(url)
    assert "Séjour clôturé" in page.text and "Compte rendu de sortie" in page.text


def test_une_sortie_avant_l_admission_se_confirme(client, base):
    from rea.services import sejours

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/sortie"
    donnees = {"mode_sortie": "domicile", "heure": "10:00",
               "jour": (AUJOURDHUI - timedelta(days=20)).strftime("%d/%m/%Y")}
    r = client.post(url, data={**donnees, "csrf": _jeton(client, url)})
    assert r.status_code == 400 and "Clôturer malgré tout" in r.text
    assert sejours.sejour_avec_patient(base, sid)["date_sortie"] is None
    r = client.post(url, data={**donnees, "forcer": "1", "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert any("forcage" in str(j.get("action")) for j in base.journal(limite=50))


def test_noter_le_devenir_a_j28(client, base):
    from rea.services import sejours

    _compte(base)
    sid = _patient(base)
    sejours.cloturer_sejour(base, sid, date_heure_sortie=f"{AUJOURDHUI.isoformat()}T10:00",
                            mode_sortie="domicile")
    _entrer(client)
    url = f"/sejour/{sid}/sortie"
    r = client.post(f"/sejour/{sid}/j28", data={"statut": "vivant", "date": AUJOURDHUI.strftime("%d/%m/%Y"),
                                               "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert sejours.sejour_avec_patient(base, sid)["statut_j28"] == "vivant"
    assert "Vivant à J28" in client.get(url).text
