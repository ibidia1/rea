"""La nouvelle interface : administration, comptes et codes d'accès."""

from __future__ import annotations

import io
from datetime import date

import pytest

from test_web import _compte, _entrer, _jeton, _patient, client  # noqa: F401


def _admin(client, base, nom="Admin Test"):
    uid = _compte(base, nom=nom, role="admin")
    _entrer(client, nom=nom)
    return uid


def _poster(client, url, donnees=None, page="/administration/sauvegardes", **kw):
    return client.post(url, data={**(donnees or {}), "csrf": _jeton(client, page)}, **kw)


@pytest.fixture()
def dossiers_isoles(tmp_path, monkeypatch, base):
    """Ne jamais écrire dans les vrais regles/ ou protocoles/ du dépôt."""
    from rea import aides, protocoles

    regles = tmp_path / "regles"
    regles.mkdir()
    for fichier in aides.DOSSIER.glob("*.json"):
        (regles / fichier.name).write_text(fichier.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(aides, "DOSSIER", regles)
    aides.recharger()
    proto = tmp_path / "protocoles"
    proto.mkdir()
    monkeypatch.setattr(protocoles.config, "DOSSIER_PROTOCOLES", proto)
    protocoles._tous.cache_clear()
    yield regles, proto
    aides.recharger()
    protocoles._tous.cache_clear()


# -- accès -----------------------------------------------------------------------

def test_qui_voit_l_administration(client, base):
    _compte(base, nom="Interne", role="interne")
    _entrer(client, nom="Interne")
    assert "/administration" not in client.get("/lits").text
    assert client.get("/administration").status_code == 403
    assert client.get("/administration/sauvegardes").status_code == 403


def test_un_senior_signe_les_protocoles_mais_ne_gere_pas_les_comptes(client, base, dossiers_isoles):
    _compte(base, nom="Senior", role="senior")
    _entrer(client, nom="Senior")
    r = client.get("/administration")
    assert r.headers["location"] == "/administration/sauvegardes"
    page = client.get("/administration/sauvegardes").text
    assert "Protocoles" in page and "/administration/comptes" not in page
    assert client.get("/administration/comptes").status_code == 403
    assert client.get("/administration/essai").status_code == 403
    assert client.get("/administration/protocoles").status_code == 200


# -- comptes --------------------------------------------------------------------------

def test_creer_un_compte_avec_un_code_provisoire(client, base):
    from rea.services import utilisateurs

    _admin(client, base)
    r = _poster(client, "/administration/comptes", {
        "nom": "Inf Nadia", "role": "infirmier", "code": "provisoire-1", "provisoire": "1",
        "telephone": "55 123 456"}, page="/administration/comptes")
    assert r.status_code == 303
    cree = utilisateurs.par_nom(base, "Inf Nadia")
    assert cree["role"] == "infirmier" and cree["code_provisoire"] and cree["telephone"] == "55 123 456"
    assert "Compte « Inf Nadia » créé" in client.get("/administration/comptes").text


def test_un_code_trop_court_est_refuse_et_le_nom_reste(client, base):
    _admin(client, base)
    r = _poster(client, "/administration/comptes", {"nom": "Dr Court", "role": "interne",
                                                     "code": "12"}, page="/administration/comptes")
    assert r.status_code == 400
    assert 'value="Dr Court"' in r.text and "au moins" in r.text


def test_le_dernier_administrateur_ne_peut_pas_se_retirer(client, base):
    from rea.services import utilisateurs

    uid = _admin(client, base)
    r = _poster(client, f"/administration/comptes/{uid}/role", {"role": "senior"},
                page="/administration/comptes")
    assert r.status_code == 303
    assert utilisateurs.par_id(base, uid)["role"] == "admin"
    assert "dernier compte capable de gérer les comptes" in client.get("/administration/comptes").text


def test_poser_retirer_un_code_et_desactiver(client, base):
    from rea.services import utilisateurs

    _admin(client, base)
    cible = utilisateurs.creer(base, "Dr Cible", "interne")
    _poster(client, f"/administration/comptes/{cible}/code", {"code": "nouveau-99",
            "provisoire": "1", "action": "poser"}, page="/administration/comptes")
    assert utilisateurs.par_id(base, cible)["code_provisoire"]
    _poster(client, f"/administration/comptes/{cible}/code", {"action": "retirer"},
            page="/administration/comptes")
    assert utilisateurs.par_id(base, cible)["pin"] is None
    _poster(client, f"/administration/comptes/{cible}/desactiver", page="/administration/comptes")
    assert not utilisateurs.par_id(base, cible)["actif"]
    # Un identifiant inventé n'atteint aucun compte.
    assert _poster(client, "/administration/comptes/inconnu/desactiver",
                   page="/administration/comptes").status_code == 403


def test_code_oublie_puis_remise_a_zero_confirmee(client, base):
    from rea import config
    from rea.services import utilisateurs

    _admin(client, base)
    uid = utilisateurs.creer(base, "Inf Oubli", "infirmier", code="ancien-code")
    client.post("/deconnexion", data={"csrf": _jeton(client, "/lits")})

    r = client.post("/connexion/code-oublie", data={"nom": "Inf Oubli", "csrf": _jeton(client)})
    assert r.status_code == 303
    assert "Demande déposée" in client.get("/connexion").text
    [demande] = utilisateurs.demandes_de_code(base)

    _entrer(client, nom="Admin Test")
    page = client.get("/administration/comptes")
    assert "1 demande(s) de code oublié" in page.text
    confirmation = client.get(f"/administration/comptes?confirmer={demande['id']}").text
    assert f"Son code deviendra <code>{config.CODE_INITIAL}</code>" in confirmation
    _poster(client, f"/administration/demandes/{demande['id']}/remettre",
            page="/administration/comptes")
    compte = utilisateurs.par_id(base, uid)
    assert compte["code_provisoire"] and utilisateurs.code_correct(config.CODE_INITIAL, compte["pin"])
    assert not utilisateurs.demandes_de_code(base)


def test_mon_code(client, base):
    from rea.services import utilisateurs

    uid = _compte(base, nom="Dr Moi", role="interne")
    _entrer(client, nom="Dr Moi")
    assert 'href="/mon-code"' in client.get("/lits").text
    r = client.post("/mon-code", data={"actuel": "faux-code", "nouveau": "nouveau-123",
                                       "confirmation": "nouveau-123",
                                       "csrf": _jeton(client, "/mon-code")})
    assert r.status_code == 400 and "Code actuel incorrect" in r.text
    r = client.post("/mon-code", data={"actuel": "code-1234", "nouveau": "nouveau-123",
                                       "confirmation": "nouveau-124",
                                       "csrf": _jeton(client, "/mon-code")})
    assert r.status_code == 400 and "différents" in r.text
    r = client.post("/mon-code", data={"actuel": "code-1234", "nouveau": "nouveau-123",
                                       "confirmation": "nouveau-123",
                                       "csrf": _jeton(client, "/mon-code")})
    assert r.status_code == 303
    assert utilisateurs.code_correct("nouveau-123", utilisateurs.par_id(base, uid)["pin"])


def test_designer_un_administrateur_quand_il_n_y_en_a_aucun(client, base):
    from rea.services import utilisateurs

    uid = _compte(base, nom="Dr Seul", role="senior")
    page = client.get("/connexion").text
    assert "Aucun compte administrateur" in page
    # Un compte protégé : pas de raccourci « compte initial ».
    assert 'value="initial"' not in page
    r = client.post("/connexion/designer-administrateur", data={
        "mode": "existant", "nom": "Dr Seul", "code": "mauvais", "csrf": _jeton(client)})
    assert r.status_code == 400 and utilisateurs.par_id(base, uid)["role"] == "senior"
    r = client.post("/connexion/designer-administrateur", data={
        "mode": "existant", "nom": "Dr Seul", "code": "code-1234", "csrf": _jeton(client)})
    assert r.status_code == 303 and utilisateurs.par_id(base, uid)["role"] == "admin"
    assert client.get("/administration/comptes").status_code == 200
    # La porte se referme dès qu'un administrateur existe.
    client.post("/deconnexion", data={"csrf": _jeton(client, "/lits")})
    assert "Aucun compte administrateur" not in client.get("/connexion").text


# -- essayer un rôle ---------------------------------------------------------------------

def test_essayer_un_role_retire_des_droits_mais_signe_toujours_du_vrai_nom(client, base):
    from rea.services import prescriptions

    uid = _admin(client, base)
    sid = _patient(base)
    _poster(client, "/administration/essai", {"role": "infirmier"}, page="/administration/essai")
    page = client.get(f"/sejour/{sid}/prescrit")
    assert "Essai du rôle « Infirmier »" in page.text
    assert client.get("/administration").status_code == 403
    # L'infirmier ne prescrit pas : la porte est fermée pendant l'essai.
    assert client.post(f"/sejour/{sid}/lignes", data={
        "csrf": _jeton(client, f"/sejour/{sid}/prescrit")}).status_code == 403

    client.post("/essai/terminer", data={"csrf": _jeton(client, "/lits")})
    assert "Essai du rôle" not in client.get("/lits").text
    assert client.get("/administration/comptes").status_code == 200
    # Pendant l'essai d'un rôle qui écrit, c'est l'administrateur qui signe.
    _poster(client, "/administration/essai", {"role": "senior"}, page="/administration/essai")
    ligne = prescriptions.toutes_les_lignes(base, sid)[0]
    r = client.post(f"/ligne/{ligne['id']}/arreter", data={
        "csrf": _jeton(client, f"/sejour/{sid}/prescrit"), "jour": date.today().isoformat()})
    assert r.status_code == 303
    assert base.journal(limite=1)[0]["utilisateur_id"] == uid


# -- sauvegardes ---------------------------------------------------------------------------

def test_exporter_sauvegarder_restaurer(client, base):
    _admin(client, base)
    r = _poster(client, "/administration/sauvegardes/exporter")
    assert r.status_code == 200 and r.content[:15] == b"SQLite format 3"
    _poster(client, "/administration/sauvegardes/maintenant")
    page = client.get("/administration/sauvegardes").text
    assert "Sauvegarde écrite" in page and "(la dernière)" in page
    nom = base.sauvegardes_disponibles()[0]["nom"]
    # Sans la case cochée, rien ne bouge.
    _poster(client, "/administration/sauvegardes/restaurer", {"nom": nom})
    assert "Cocher la confirmation" in client.get("/administration/sauvegardes").text
    # Un nom qui n'est pas une sauvegarde est refusé — jamais un chemin libre.
    _poster(client, "/administration/sauvegardes/restaurer", {"nom": "../rea.db", "confirme": "1"})
    assert "Choisir une sauvegarde" in client.get("/administration/sauvegardes").text
    _poster(client, "/administration/sauvegardes/restaurer", {"nom": nom, "confirme": "1"})
    assert "Base restaurée" in client.get("/administration/sauvegardes").text


def test_importer_une_base(client, base, tmp_path):
    _admin(client, base)
    _patient(base)
    jeton = _jeton(client, "/administration/sauvegardes")
    r = client.post("/administration/sauvegardes/importer", data={"csrf": jeton},
                    files={"fichier": ("photo.db", io.BytesIO(b"pas une base"), "application/octet-stream")})
    assert r.status_code == 303
    assert "Fichier refusé" in client.get("/administration/sauvegardes").text

    copie = base.sauvegarder(motif="export")
    r = client.post("/administration/sauvegardes/importer", data={"csrf": jeton},
                    files={"fichier": ("../../ailleurs.db", copie.open("rb"), "application/x-sqlite3")})
    assert r.status_code == 200
    assert "<strong>1 patients</strong>" in r.text
    depot = r.text.split('name="depot" value="')[1].split('"')[0]
    assert depot.startswith("importe-") and "/" not in depot
    r = client.post("/administration/sauvegardes/installer",
                    data={"csrf": jeton, "depot": depot, "confirme": "1"})
    assert r.status_code == 303
    assert "Base installée" in client.get("/administration/sauvegardes").text
    assert client.post("/administration/sauvegardes/installer", data={
        "csrf": jeton, "depot": "../rea.db", "confirme": "1"}).status_code == 303
    assert "Fichier introuvable" in client.get("/administration/sauvegardes").text


# -- journal, fiches, référentiels, molécules -----------------------------------------------

def test_journal_fiches_referentiels(client, base):
    _admin(client, base)
    _patient(base)
    journal = client.get("/administration/journal")
    assert journal.status_code == 200 and "Création" in journal.text
    assert client.get("/administration/journal?table=sejour&limite=abc").status_code == 200
    assert "Aucune fiche" in client.get("/administration/fiches").text
    assert "roles.json" in client.get("/administration/referentiels").text


def test_corriger_et_retirer_une_molecule(client, base):
    from rea.services import medicaments

    _admin(client, base)
    mid = medicaments.apprendre(base, "Tienma", unite="g")
    assert "Tienma" in client.get("/administration/molecules").text
    _poster(client, f"/administration/molecules/{mid}", {"libelle": "Tienam", "unite": "g",
            "action": "corriger"}, page="/administration/molecules")
    assert medicaments.locales(base)[0]["libelle"] == "Tienam"
    _poster(client, f"/administration/molecules/{mid}", {"action": "retirer"},
            page="/administration/molecules")
    assert medicaments.locales(base) == []


# -- protocoles et règles ----------------------------------------------------------------------

def test_editer_un_protocole(client, base, dossiers_isoles):
    from rea import protocoles

    _, dossier = dossiers_isoles
    _admin(client, base)
    page = "/administration/protocoles"
    r = _poster(client, page, {"code": "../Choc Septique", "titre": "Choc septique",
                               "decl_type": "motif", "decl_valeur_motif": "choc_septique",
                               "l0_voie": "IV", "l0_produit": "Noradrénaline", "l0_dose": "",
                               "consignes": "Lactates à H2\n\n", "valide": "1"}, page=page)
    assert r.status_code == 303
    assert list(dossier.iterdir()) == [], "rien n'est écrit dans le programme"
    assert [p.name for p in protocoles.locaux.dossier("protocoles").glob("*.json")] == ["choc_septique.json"]
    contenu = protocoles.lire_fichier("choc_septique")
    assert contenu["lignes_prescription"] == [{"voie": "IV", "produit": "Noradrénaline"}]
    assert contenu["consignes"] == ["Lactates à H2"]
    # Coché sans signature : reste un brouillon.
    assert contenu["valide"] is False
    assert contenu["declencheur"] == {"type": "motif", "valeur": "choc_septique"}
    assert "reste un brouillon" in client.get(page).text

    edition = client.get(f"{page}?code=choc_septique").text
    assert 'value="Noradrénaline"' in edition
    _poster(client, page, {"existant": "choc_septique", "titre": "Choc septique",
                           "decl_type": "aucun", "valide": "1", "signe_par": "Dr Chef"}, page=page)
    assert protocoles.lire_fichier("choc_septique")["valide"] is True
    r = _poster(client, page, {"code": "choc_septique", "titre": "Doublon"}, page=page)
    assert r.status_code == 400 and "existe déjà" in r.text
    _poster(client, f"{page}/choc_septique/supprimer", page=page)
    assert protocoles.codes() == ()


def test_editer_une_regle(client, base, dossiers_isoles):
    from rea import aides

    _admin(client, base)
    page = "/administration/regles"
    _poster(client, f"{page}/nouveau-fichier", {"nom": "Mes rappels", "titre": "Mes rappels"},
            page=page)
    assert "mes_rappels" in aides.noms_fichiers()
    regle = {"code": "k_bas", "libelle": "Kaliémie basse", "message": "Kaliémie à {kaliemie}",
             "gravite": "attention", "combinaison": "et",
             "c0_fait": "kaliemie", "c0_op": "<", "c0_valeur": "3,5", "c0_test": "3,1"}
    r = _poster(client, f"{page}/mes_rappels", {**regle, "action": "tester"}, page=page)
    assert r.status_code == 200 and "se déclencherait avec ces valeurs" in r.text
    assert aides.lire_fichier("mes_rappels")["regles"] == []
    r = _poster(client, f"{page}/mes_rappels", {**regle, "message": "Administrer 1 mg/kg",
                                                "action": "enregistrer"}, page=page)
    assert r.status_code == 400 and "posologie" in r.text
    r = _poster(client, f"{page}/mes_rappels", {**regle, "action": "enregistrer"}, page=page)
    assert r.status_code == 303
    [enregistree] = aides.lire_fichier("mes_rappels")["regles"]
    assert enregistree["conditions"] == [{"fait": "kaliemie", "op": "<", "valeur": 3.5}]
    assert "k_bas" in {r.code for r in aides.toutes_les_regles()}
    _poster(client, f"{page}/mes_rappels/k_bas/supprimer", page=page)
    assert aides.lire_fichier("mes_rappels")["regles"] == []
    # Un fichier inconnu ne s'écrit pas.
    _poster(client, f"{page}/inconnu", {**regle, "action": "enregistrer"}, page=page)
    assert "inconnu" not in aides.noms_fichiers()


def test_la_planche_d_etiquettes_des_lits(client, base):
    _admin(client, base)
    # Depuis le serveur lui-même : pas d'étiquettes, on demande l'adresse du réseau.
    page = client.get("/administration/etiquettes", headers={"host": "localhost:8502"}).text
    assert "ouverte depuis le serveur lui-même" in page and "<svg" not in page
    page = client.get("/administration/etiquettes?adresse=http://192.168.1.10:8502").text
    assert page.count("<svg") == 12 and "http://192.168.1.10:8502/lit/12" in page
    # Une adresse avec un chemin ou un identifiant est refusée.
    for mauvaise in ("javascript:alert(1)", "http://x/y", "http://moi@hote:8502"):
        assert "Adresse refusée" in client.get(f"/administration/etiquettes?adresse={mauvaise}").text
