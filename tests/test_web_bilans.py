"""La nouvelle interface : bilans, gaz du sang, microbiologie, suppression."""

from __future__ import annotations

from datetime import timedelta

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, _patient, client  # noqa: F401


def _saisie(**valeurs):
    return {"jour": AUJOURDHUI.strftime("%d/%m/%Y"), "heure": "06h30", **valeurs}


def test_saisir_un_bilan_et_le_relire(client, base):
    from rea.services import bilans

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/bilans"
    assert client.get(url).status_code == 200
    r = client.post(f"/sejour/{sid}/bilans/resultats", data={
        **_saisie(a_k="5,9", a_na="138", mode="vac", g_fio2="40", g_pao2="80", g_ph="7,31"),
        "action": "enregistrer", "csrf": _jeton(client, url)})
    assert r.status_code == 303, r.text[:600]
    assert bilans.historique_analyte(base, sid, "k")[-1]["valeur_num"] == 5.9
    gaz = bilans.dernier_gaz_du_sang(base, sid)
    assert gaz["ph"] == 7.31 and gaz["mode_ventilatoire"] == "vac"
    lecture = client.get(url + "?mode=lecture")
    assert "5,9" in lecture.text and "au-dessus de 5" in lecture.text


def test_verifier_montre_les_signalements_sans_enregistrer(client, base):
    from rea.services import bilans

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/bilans"
    r = client.post(f"/sejour/{sid}/bilans/resultats", data={
        **_saisie(a_k="6,2"), "action": "verifier", "csrf": _jeton(client, url)})
    assert r.status_code == 200 and "au-dessus de la plage usuelle" in r.text
    assert 'value="6,2"' in r.text
    assert not bilans.historique_analyte(base, sid, "k")


def test_une_valeur_impossible_demande_de_forcer(client, base):
    from rea.services import bilans

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/bilans"
    donnees = {**_saisie(a_k="55"), "action": "enregistrer"}
    r = client.post(f"/sejour/{sid}/bilans/resultats", data={**donnees, "csrf": _jeton(client, url)})
    assert r.status_code == 400 and "Forcer l&#39;enregistrement" in r.text
    assert not bilans.historique_analyte(base, sid, "k")
    r = client.post(f"/sejour/{sid}/bilans/resultats",
                    data={**donnees, "forcer": "1", "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert bilans.historique_analyte(base, sid, "k")[-1]["valeur_num"] == 55


def test_rien_a_enregistrer_et_valeur_illisible(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/bilans"
    r = client.post(f"/sejour/{sid}/bilans/resultats", data={**_saisie(), "action": "enregistrer",
                                                            "csrf": _jeton(client, url)})
    assert r.status_code == 400 and "aucune valeur saisie" in r.text
    r = client.post(f"/sejour/{sid}/bilans/resultats", data={**_saisie(a_na="cent"), "action": "enregistrer",
                                                            "csrf": _jeton(client, url)})
    assert r.status_code == 400 and "n&#39;est pas un nombre" in r.text


def test_les_parametres_suivent_le_mode_ventilatoire(client, base):
    _compte(base)
    _entrer(client)
    vac = client.get("/bilans/ventilation?mode=vac").text
    assert "g_pep" in vac and "g_ai" not in vac
    air = client.get("/bilans/ventilation?mode=").text
    assert "g_pep" not in air


def test_supprimer_un_bilan_errone(client, base):
    from rea.services import bilans

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    date_heure = f"{AUJOURDHUI.isoformat()}T06:30"
    bilans.enregistrer_resultats(base, sid, date_heure, {"k": 9.9, "na": 140})
    url = f"/sejour/{sid}/bilans"
    page = client.get(url)
    assert "Supprimer un bilan erroné" in page.text
    ligne_k = next(r for r in bilans.resultats_du_sejour(base, sid) if r["analyte"] == "k")
    r = client.post(f"/sejour/{sid}/bilans/supprimer", data={
        "prelevement": date_heure, "valeur": f"resultat:{ligne_k['id']}", "motif": "erreur d'unité",
        "confirmer": "1", "csrf": _jeton(client, url)})
    assert r.status_code == 303
    restants = {r["analyte"] for r in bilans.resultats_du_sejour(base, sid)}
    assert "k" not in restants and "na" in restants


def test_microbiologie(client, base):
    from rea.services import microbiologie

    _compte(base)
    sid = _patient(base)
    autre = _patient(base, lit=4, nom="Autre")
    _entrer(client)
    url = f"/sejour/{sid}/bilans"
    r = client.post(f"/sejour/{sid}/microbiologie/prelevements", data={
        "date": AUJOURDHUI.strftime("%d/%m/%Y"), "type_prelevement": "hemoculture",
        "csrf": _jeton(client, url)})
    assert r.status_code == 303
    ligne = microbiologie.en_attente(base, sid)[0]
    # Le résultat d'un prélèvement ne se saisit pas depuis le dossier d'un autre.
    r = client.post(f"/sejour/{autre}/microbiologie/{ligne['id']}/resultat", data={
        "resultat": "positif", "csrf": _jeton(client, url)})
    assert r.status_code == 404
    r = client.post(f"/sejour/{sid}/microbiologie/{ligne['id']}/resultat", data={
        "resultat": "positif", "germe": "E. coli", "sensibles": ["amoxicilline"],
        "resistants": ["amox_clav"], "csrf": _jeton(client, url)})
    assert r.status_code == 303
    rendu = microbiologie.du_sejour(base, sid)[0]
    assert rendu["germe"] == "E. coli" and rendu["antibiogramme"]
    r = client.post(f"/sejour/{sid}/microbiologie/infections", data={
        "type_infection": "pavm", "date": AUJOURDHUI.strftime("%d/%m/%Y"), "germe": "E. coli",
        "csrf": _jeton(client, url)})
    assert r.status_code == 303 and microbiologie.infections_du_sejour(base, sid)


def test_catalogue_des_bilans_du_service(client, base):
    from rea.services import analytes_locaux

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/bilans"
    r = client.post("/bilans/analytes", data={"libelle": "Troponine", "unite": "ng/L",
                                              "sejour_id": sid, "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert any(a["libelle"] == "Troponine" for a in analytes_locaux.tous(base))
    assert "Troponine" in client.get(url).text


def test_un_infirmier_relit_les_bilans_sans_les_saisir(client, base):
    _compte(base, nom="IDE", role="infirmier")
    sid = _patient(base)
    _entrer(client, nom="IDE")
    page = client.get(f"/sejour/{sid}/bilans")
    assert page.status_code == 200 and "Enregistrer le bilan" not in page.text
