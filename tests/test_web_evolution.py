"""La nouvelle interface : l'évolution du jour, ses rappels, ses avis."""

from __future__ import annotations

import re

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, _patient, client  # noqa: F401


def _jour_clos():
    from rea.models import prescription as dom

    return dom.dernier_jour_clos().isoformat()


def _version(page: str) -> str:
    return re.search(r'name="version" value="([^"]*)"', page).group(1)


def test_l_ecran_s_ouvre_sur_la_derniere_journee_close(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/evolution")
    assert page.status_code == 200
    assert f'name="jour" value="{_jour_clos()}"' in page.text


def test_enregistrer_l_evolution(client, base):
    from rea.services import evolution

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    jour = _jour_clos()
    url = f"/sejour/{sid}/evolution?jour={jour}"
    page = client.get(url)
    r = client.post(f"/sejour/{sid}/evolution", data={
        "jour": jour, "version": _version(page.text), "e_fc": "96", "e_temperature": "38,6",
        "e_glasgow": "15", "e_frissons": "present", "t_plan_infectieux": "Fièvre, hémocultures",
        "conduite": "Poursuite", "csrf": _jeton(client, url)})
    assert r.status_code == 303, r.text[:500]
    elements = evolution.elements_du_jour(base, sid, jour)
    assert elements["fc"] == 96 and elements["temperature"] == 38.6
    assert evolution.journee(base, sid, jour)["conduite"] == "Poursuite"
    page = client.get(r.headers["location"])
    assert 'value="38,6"' in page.text and "Copier le compte rendu" in page.text


def test_deux_internes_ne_s_ecrasent_pas(client, base):
    from rea.services import evolution

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    jour = _jour_clos()
    url = f"/sejour/{sid}/evolution?jour={jour}"
    version_lue = _version(client.get(url).text)
    # Un autre enregistre entre-temps.
    evolution.enregistrer_journee(base, sid, jour, elements={}, textes={"conduite": "Autre"})
    r = client.post(f"/sejour/{sid}/evolution", data={
        "jour": jour, "version": version_lue, "conduite": "La mienne", "csrf": _jeton(client, url)})
    assert r.status_code == 409 and "Rien n&#39;a été écrasé" in r.text
    assert "La mienne" in r.text
    assert evolution.journee(base, sid, jour)["conduite"] == "Autre"


def test_une_valeur_illisible_revient(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    jour = _jour_clos()
    url = f"/sejour/{sid}/evolution?jour={jour}"
    r = client.post(f"/sejour/{sid}/evolution", data={
        "jour": jour, "version": _version(client.get(url).text), "e_fc": "quatre-vingt",
        "csrf": _jeton(client, url)})
    assert r.status_code == 400 and "n&#39;est pas un nombre" in r.text


def test_avis_et_escarres(client, base):
    from rea.services import avis, evolution

    _compte(base)
    sid = _patient(base)
    autre = _patient(base, lit=4, nom="Autre")
    _entrer(client)
    jour = _jour_clos()
    url = f"/sejour/{sid}/evolution?jour={jour}"
    r = client.post(f"/sejour/{sid}/avis", data={
        "jour": jour, "specialite": "neurochirurgie", "nom": "Ben Salah", "grade": "senior",
        "date_avis": AUJOURDHUI.strftime("%d/%m/%Y"), "texte": "Pas d'indication",
        "csrf": _jeton(client, url)})
    assert r.status_code == 303
    a = avis.du_sejour(base, sid)[0]
    assert "Pas d&#39;indication" in client.get(url).text
    r = client.post(f"/sejour/{autre}/avis/{a['id']}/supprimer", data={"jour": jour, "csrf": _jeton(client, url)})
    assert r.status_code == 404
    r = client.post(f"/sejour/{sid}/escarres", data={
        "jour": jour, "localisation": "Sacrum", "grade": "2", "csrf": _jeton(client, url)})
    assert r.status_code == 303
    e = evolution.escarres(base, sid)[0]
    assert e["grade"] == 2
    client.post(f"/sejour/{sid}/escarres/{e['id']}/guerie", data={"jour": jour, "csrf": _jeton(client, url)})
    assert evolution.escarres(base, sid)[0]["date_guerison"] == jour


def test_definitions_et_scores_s_affichent(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/evolution?infection=1&lactate=4,2")
    assert page.status_code == 200 and "Sepsis" in page.text and "SOFA" in page.text


def test_un_infirmier_lit_l_evolution_sans_l_ecrire(client, base):
    _compte(base, nom="IDE", role="infirmier")
    sid = _patient(base)
    _entrer(client, nom="IDE")
    page = client.get(f"/sejour/{sid}/evolution")
    assert page.status_code == 200 and "Enregistrer l&#39;évolution" not in page.text
