"""La nouvelle interface : dispositifs, explorations et actes."""

from __future__ import annotations

from datetime import timedelta

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, _patient, client  # noqa: F401


def _etats(base, sid):
    from rea.services import dispositifs

    return dispositifs.etats(base, sid)


def test_poser_et_retirer_avec_motif(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/actes"
    assert client.get(url).status_code == 200
    r = client.post(f"/sejour/{sid}/dispositifs", data={
        "type": "intubation", "date_pose": (AUJOURDHUI - timedelta(days=2)).strftime("%d/%m/%Y"),
        "taille_sonde": "7,5", "reperage_cm": "22", "csrf": _jeton(client, url)})
    assert r.status_code == 303, r.text[:500]
    intubation = next(e for e in _etats(base, sid) if e.type == "intubation")
    assert intubation.en_place and intubation.details.get("taille_sonde") == 7.5
    r = client.post(f"/dispositif/{intubation.id}/retirer", data={
        "date_retrait": AUJOURDHUI.strftime("%d/%m/%Y"), "motif_retrait": "accidentelle",
        "csrf": _jeton(client, url)})
    assert r.status_code == 303
    retire = next(e for e in _etats(base, sid) if e.id == intubation.id)
    assert not retire.en_place and retire.motif_retrait == "accidentelle"


def test_un_retrait_avant_la_pose_se_confirme(client, base):
    from rea.services import dispositifs

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    did = dispositifs.poser(base, sejour_id=sid, type_="sonde_urinaire",
                            date_pose=AUJOURDHUI.isoformat())
    url = f"/sejour/{sid}/actes"
    donnees = {"date_retrait": (AUJOURDHUI - timedelta(days=5)).strftime("%d/%m/%Y")}
    r = client.post(f"/dispositif/{did}/retirer", data={**donnees, "csrf": _jeton(client, url)})
    assert r.status_code == 400 and "malgré tout" in r.text
    assert next(e for e in _etats(base, sid) if e.id == did).en_place
    r = client.post(f"/dispositif/{did}/retirer", data={**donnees, "forcer": "1", "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert not next(e for e in _etats(base, sid) if e.id == did).en_place


def test_la_canule_propose_de_clore_l_intubation(client, base):
    from rea.services import dispositifs

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    dispositifs.poser(base, sejour_id=sid, type_="intubation",
                      date_pose=(AUJOURDHUI - timedelta(days=3)).isoformat())
    url = f"/sejour/{sid}/actes?pose=tracheotomie"
    assert "relais par trachéotomie" in client.get(url).text
    r = client.post(f"/sejour/{sid}/dispositifs", data={
        "type": "tracheotomie", "date_pose": AUJOURDHUI.strftime("%d/%m/%Y"), "relais": "1",
        "csrf": _jeton(client, url)})
    assert r.status_code == 303, r.text[:400]
    intubation = next(e for e in _etats(base, sid) if e.type == "intubation")
    assert not intubation.en_place and intubation.motif_retrait == "tracheotomie"


def test_le_rappel_intubation_et_son_bouton(client, base):
    from rea.services import dispositifs

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    dispositifs.poser(base, sejour_id=sid, type_="intubation",
                      date_pose=(AUJOURDHUI - timedelta(days=3)).isoformat())
    dispositifs.poser(base, sejour_id=sid, type_="tracheotomie", date_pose=AUJOURDHUI.isoformat())
    url = f"/sejour/{sid}/actes"
    assert "retirer l&#39;intubation" in client.get(url).text
    r = client.post(f"/sejour/{sid}/relais-tracheotomie", data={"csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert not next(e for e in _etats(base, sid) if e.type == "intubation").en_place


def test_drain_de_nature_autre_doit_etre_precise(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/actes?pose=drain_abdominal"
    r = client.post(f"/sejour/{sid}/dispositifs", data={
        "type": "drain_abdominal", "date_pose": AUJOURDHUI.strftime("%d/%m/%Y"),
        "site": "Pelvis", "nature_drain": "autre", "csrf": _jeton(client, url)})
    assert r.status_code == 400 and "la préciser" in r.text


def test_vitesse_de_sedation(client, base):
    from rea.services import dispositifs

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    did = dispositifs.poser(base, sejour_id=sid, type_="sedation", date_pose=AUJOURDHUI.isoformat(),
                            details={"molecules": "Midazolam", "vitesse": 5})
    r = client.post(f"/dispositif/{did}/vitesse", data={"vitesse": "3", "csrf": _jeton(client, f"/sejour/{sid}/actes")})
    assert r.status_code == 303
    assert next(e for e in _etats(base, sid) if e.id == did).details.get("vitesse") == 3


def test_exploration_et_cinetique(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/actes?exploration=dtc"
    for jour, ip in ((AUJOURDHUI - timedelta(days=1), "1,4"), (AUJOURDHUI, "1,1")):
        r = client.post(f"/sejour/{sid}/explorations", data={
            "type": "dtc", "date": jour.strftime("%d/%m/%Y"), "heure": "10h", "v_ip_droit": ip,
            "conclusion": "RAS", "csrf": _jeton(client, url)})
        assert r.status_code == 303, r.text[:400]
    page = client.get(f"/sejour/{sid}/actes?cinetique=dtc:ip_droit")
    assert "<svg" in page.text and "min 1,1" in page.text


def test_le_dispositif_d_un_autre_dossier_est_introuvable(client, base):
    _compte(base)
    _entrer(client)
    r = client.post("/dispositif/inexistant/retirer", data={
        "date_retrait": AUJOURDHUI.strftime("%d/%m/%Y"), "csrf": _jeton(client, "/lits")})
    assert r.status_code == 404
