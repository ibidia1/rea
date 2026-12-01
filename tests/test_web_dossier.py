"""La nouvelle interface : admission, identité et antécédents, transfert,
suppression d'une admission par erreur."""

from __future__ import annotations

from datetime import date, timedelta

from test_web import AUJOURDHUI, _compte, _entrer, _jeton, _patient, client  # noqa: F401


def _admission(lit=5, **extra):
    donnees = {
        "lit": str(lit), "matricule": "M-555", "nom": "Patient Admis",
        "date_naissance": "12/04/1970", "sexe": "M", "groupe": "A+", "poids": "72,5",
        "taille": "175", "glasgow": "14", "date_admission": AUJOURDHUI.strftime("%d/%m/%Y"),
        "heure_admission": "18h20", "provenance": "urgences", "type_admission": "medicale",
        "maladie_chronique": "aucune", "traumatique": "0", "motif_principal": "choc_septique",
        "motif_associe": ["sdra"],
    }
    donnees.update(extra)
    return donnees


def _sejour_au_lit(base, lit):
    from rea.services import lits

    return next((l for l in lits.etat_des_lits(base) if l["lit"] == lit and l["occupe"]), None)


def test_admettre_un_patient(client, base):
    from rea.services import sejours

    _compte(base)
    _entrer(client)
    assert client.get("/admission?lit=5").status_code == 200
    r = client.post("/admission", data={**_admission(), "csrf": _jeton(client, "/admission?lit=5")})
    assert r.status_code == 303, r.text[:600]
    lit = _sejour_au_lit(base, 5)
    assert lit and r.headers["location"] == f"/sejour/{lit['sejour_id']}/identite"
    sejour = sejours.sejour_avec_patient(base, lit["sejour_id"])
    assert sejour["poids_kg"] == 72.5 and sejour["heure_admission"] == "18:20"
    assert sejour["glasgow_initial"] == 14 and sejour["date_naissance"] == "1970-04-12"
    codes = {m["code"]: m["principal"] for m in sejours.motifs_du_sejour(base, lit["sejour_id"])}
    assert codes.get("choc_septique") and "sdra" in codes
    page = client.get(r.headers["location"])
    assert "Séjour créé — lit 5." in page.text and "Choc septique" in page.text


def test_admission_traumatique_polytraumatise(client, base):
    _compte(base)
    _entrer(client)
    r = client.post("/admission", data={
        **_admission(lit=6, traumatique="1", motif_principal="", motif_associe=[]),
        "region": ["cranien", "thoracique"], "precision_cranien": "HED droit", "mecanisme": "avp_pieton",
        "csrf": _jeton(client, "/admission?lit=6")})
    assert r.status_code == 303, r.text[:600]
    page = client.get(r.headers["location"])
    assert "Polytraumatisé (calculé)" in page.text and "HED droit" in page.text


def test_admission_refusee_garde_les_valeurs(client, base):
    _compte(base)
    _entrer(client)
    r = client.post("/admission", data={**_admission(matricule=""), "csrf": _jeton(client, "/admission?lit=5")})
    assert r.status_code == 400 and "matricule est obligatoire" in r.text
    assert 'value="Patient Admis"' in r.text and 'value="72,5"' in r.text
    r = client.post("/admission", data={**_admission(poids="soixante"), "csrf": _jeton(client, "/admission?lit=5")})
    assert r.status_code == 400 and "n&#39;est pas un nombre" in r.text
    assert _sejour_au_lit(base, 5) is None


def test_naissance_apres_l_admission_se_force_et_se_journalise(client, base):
    _compte(base)
    _entrer(client)
    demain = (AUJOURDHUI + timedelta(days=400)).strftime("%d/%m/%Y")
    donnees = _admission(date_naissance=demain)
    r = client.post("/admission", data={**donnees, "csrf": _jeton(client, "/admission?lit=5")})
    assert r.status_code == 400 and "Enregistrer malgré tout" in r.text
    assert _sejour_au_lit(base, 5) is None
    r = client.post("/admission", data={**donnees, "forcer": "1", "csrf": _jeton(client, "/admission?lit=5")})
    assert r.status_code == 303
    assert any("forcage" in str(j.get("action")) for j in base.journal(limite=50))


def test_patient_non_identifie(client, base):
    _compte(base)
    _entrer(client)
    r = client.post("/admission", data={**_admission(lit=7, matricule="", nom="", date_naissance=""),
                                        "non_identifie": "1", "csrf": _jeton(client, "/admission?lit=7")})
    assert r.status_code == 303, r.text[:400]
    lit = _sejour_au_lit(base, 7)
    assert lit["nom_affichage"] == "Non identifié"


def test_un_lit_occupe_ne_s_admet_pas(client, base):
    _compte(base)
    _patient(base, lit=3)
    _entrer(client)
    r = client.get("/admission?lit=3")
    assert r.status_code == 303
    r = client.post("/admission", data={**_admission(lit=3), "csrf": _jeton(client, "/lits")})
    assert r.status_code == 400 and "n&#39;est plus libre" in r.text


def test_protocoles_proposes(client, base):
    _compte(base)
    _entrer(client)
    r = client.get("/admission/protocoles?traumatique=1&region=cranien")
    assert r.status_code == 200


def test_modifier_l_admission(client, base):
    from rea.services import sejours

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/admission/modifier")
    assert page.status_code == 200 and 'value="W-3"' in page.text
    r = client.post(f"/sejour/{sid}/admission/modifier", data={
        "matricule": "W-3", "nom": "Patient Corrigé", "date_admission":
        (AUJOURDHUI - timedelta(days=3)).strftime("%d/%m/%Y"), "poids": "80", "traumatique": "0",
        "motif_principal": "choc_septique", "csrf": _jeton(client, f"/sejour/{sid}/identite")})
    assert r.status_code == 303, r.text[:500]
    sejour = sejours.sejour_avec_patient(base, sid)
    assert sejour["nom_affichage"] == "Patient Corrigé" and sejour["poids_kg"] == 80


def test_antecedents(client, base):
    from rea.services import sejours

    _compte(base)
    sid = _patient(base)
    autre = _patient(base, lit=4, nom="Autre")
    _entrer(client)
    url = f"/sejour/{sid}/identite"
    assert client.get(url).status_code == 200
    r = client.post(f"/sejour/{sid}/antecedents", data={
        "categorie": "personnel", "code": ["hta", "diabete_2"], "autres": "Goutte ; BPCO",
        "csrf": _jeton(client, url)})
    assert r.status_code == 303
    r = client.post(f"/sejour/{sid}/habitudes", data={
        "habitude": "tabagisme", "paquets_annees": "20", "csrf": _jeton(client, url)})
    patient = sejours.sejour_avec_patient(base, sid)["patient_id"]
    libelles = {a["libelle"]: a for a in sejours.antecedents_du_patient(base, patient)}
    assert {"HTA", "Diabète type 2", "Goutte", "BPCO", "Tabagisme"} <= set(libelles)
    assert libelles["Tabagisme"]["quantification_valeur"] == 20
    hta = libelles["HTA"]["id"]
    client.post(f"/antecedent/{hta}/precision", data={
        "sejour_id": sid, "precision": "sous trithérapie", "csrf": _jeton(client, url)})
    assert "HTA — sous trithérapie" in client.get(url).text
    # L'antécédent d'un patient ne se retire pas depuis le dossier d'un autre.
    r = client.post(f"/antecedent/{hta}/supprimer", data={"sejour_id": autre, "csrf": _jeton(client, url)})
    assert r.status_code == 404
    r = client.post(f"/antecedent/{hta}/supprimer", data={"sejour_id": sid, "csrf": _jeton(client, url)})
    assert r.status_code == 303
    assert "HTA" not in {a["libelle"] for a in sejours.antecedents_du_patient(base, patient)}
    r = client.post(f"/sejour/{sid}/habitudes", data={"habitude": "toxicomanie", "csrf": _jeton(client, url)})
    assert "préciser la ou les substances" in client.get(r.headers["location"]).text


def test_transferer(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    r = client.post(f"/sejour/{sid}/transferer", data={"lit": "9", "csrf": _jeton(client, f"/sejour/{sid}/identite")})
    assert r.status_code == 303
    assert _sejour_au_lit(base, 9)["sejour_id"] == sid


def test_supprimer_une_admission_reserve_a_l_administrateur(client, base):
    _compte(base)
    _compte(base, nom="Admin", role="admin")
    sid = _patient(base)
    _entrer(client)
    url = f"/sejour/{sid}/identite"
    assert "Supprimer cette admission" not in client.get(url).text
    r = client.post(f"/sejour/{sid}/supprimer", data={"motif": "x", "confirmer": "1", "csrf": _jeton(client, url)})
    assert r.status_code == 403
    client.post("/deconnexion", data={"csrf": _jeton(client, url)})
    _entrer(client, nom="Admin")
    r = client.post(f"/sejour/{sid}/supprimer", data={"motif": "", "confirmer": "1", "csrf": _jeton(client, url)})
    assert _sejour_au_lit(base, 3) is not None
    r = client.post(f"/sejour/{sid}/supprimer", data={"motif": "doublon", "confirmer": "1", "csrf": _jeton(client, url)})
    assert r.status_code == 303 and _sejour_au_lit(base, 3) is None
