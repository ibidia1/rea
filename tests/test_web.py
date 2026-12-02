"""La nouvelle interface web (FastAPI + HTMX), vue par le navigateur :
connexion, droits, jeton anti-falsification, tableau des lits, pancarte et
impression. Voir ARCHITECTURE.md.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

AUJOURDHUI = date.today()


@pytest.fixture()
def client(base):
    from fastapi.testclient import TestClient

    from rea.web.app import creer_app

    app = creer_app(lambda: base, cle="cle-de-test")
    with TestClient(app, follow_redirects=False) as c:
        yield c


def _jeton(client, url="/connexion") -> str:
    page = client.get(url)
    trouve = re.search(r'name="csrf" value="([^"]+)"', page.text)
    assert trouve, page.text[:500]
    return trouve.group(1)


def _compte(base, nom="Dr Test", role="senior", code="code-1234"):
    from rea.services import utilisateurs

    return utilisateurs.creer(base, nom, role, code=code)


def _entrer(client, nom="Dr Test", code="code-1234"):
    r = client.post("/connexion", data={"nom": nom, "code": code, "csrf": _jeton(client)})
    assert r.status_code == 303, r.text[:400]
    return r


def _patient(base, lit=3, nom="Patient Web"):
    from rea.services import prescriptions, sejours

    pid = sejours.creer_patient(base, matricule=f"W-{lit}", nom_affichage=nom,
                                date_naissance="1960-01-01", sexe="M")
    sid = sejours.creer_sejour(base, patient_id=pid, lit_admission=lit,
                               date_admission=(AUJOURDHUI - timedelta(days=3)).isoformat())
    prescriptions.ajouter_ligne(
        base, sejour_id=sid, voie="IV", produit="Imipénème",
        date_debut=(AUJOURDHUI - timedelta(days=2)).isoformat(),
        dose=1, unite="g", rythme="x3", duree_prevue_jours=7)
    sejours.ajouter_antecedent(base, patient_id=pid, categorie="allergie",
                               libelle="Pénicilline")
    return sid


# -- connexion ---------------------------------------------------------------------

def test_sans_session_on_arrive_a_la_connexion(client):
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/connexion"
    assert client.get("/lits").headers["location"] == "/connexion"


def test_premiere_ouverture_puis_code_de_depart_a_remplacer(client, base):
    page = client.get("/connexion")
    assert "Première ouverture" in page.text
    r = client.post("/connexion/premier-compte",
                    data={"mode": "initial", "csrf": _jeton(client)})
    assert r.status_code == 303
    # Le code de départ est public : rien ne s'ouvre avant d'en changer.
    assert client.get("/lits").headers["location"] == "/connexion/code"
    jeton = _jeton(client, "/connexion/code")
    r = client.post("/connexion/code", data={"code": "nouveau-code-1", "confirmation": "autre",
                                             "csrf": jeton})
    assert r.status_code == 400 and "différents" in r.text
    r = client.post("/connexion/code", data={"code": "nouveau-code-1",
                                             "confirmation": "nouveau-code-1", "csrf": jeton})
    assert r.status_code == 303
    assert client.get("/lits").status_code == 200


def test_mauvais_code_sans_dire_ce_qui_est_faux(client, base):
    _compte(base)
    r = client.post("/connexion", data={"nom": "Dr Test", "code": "faux",
                                        "csrf": _jeton(client)})
    assert r.status_code == 400
    assert "Nom ou code d&#39;accès incorrect." in r.text
    _entrer(client)
    assert client.get("/lits").status_code == 200


def test_trop_d_essais_bloquent_le_compte(client, base):
    from rea.services import utilisateurs

    _compte(base, nom="Dr Bloque")
    for _ in range(10):
        utilisateurs.noter_echec("Dr Bloque")
    r = client.post("/connexion", data={"nom": "Dr Bloque", "code": "code-1234",
                                        "csrf": _jeton(client)})
    assert r.status_code == 429 and "Trop d&#39;essais" in r.text
    utilisateurs.oublier_echecs("Dr Bloque")


def test_un_formulaire_sans_jeton_est_refuse(client, base):
    _compte(base)
    r = client.post("/connexion", data={"nom": "Dr Test", "code": "code-1234"})
    assert r.status_code == 400 and "Formulaire expiré" in r.text
    r = client.post("/connexion", data={"nom": "Dr Test", "code": "code-1234",
                                        "csrf": "pas-le-bon"})
    assert r.status_code == 400


def test_un_compte_desactive_perd_l_acces_a_la_requete_suivante(client, base):
    from rea.services import utilisateurs

    _compte(base, nom="Admin", role="admin")
    cible = _compte(base)
    _entrer(client)
    assert client.get("/lits").status_code == 200
    utilisateurs.desactiver(base, cible)
    assert client.get("/lits").headers["location"] == "/connexion"


def test_se_deconnecter(client, base):
    _compte(base)
    _entrer(client)
    r = client.post("/deconnexion", data={"csrf": _jeton(client, "/lits")})
    assert r.status_code == 303
    assert client.get("/lits").headers["location"] == "/connexion"


def test_en_tetes_de_securite(client):
    r = client.get("/connexion")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"


# -- tableau des lits et pancarte ----------------------------------------------------

def test_tableau_des_lits(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get("/lits")
    assert page.status_code == 200
    assert "Patient Web" in page.text
    assert f"/sejour/{sid}/prescrit" in page.text
    assert "Allergie" in page.text
    demain = (AUJOURDHUI + timedelta(days=1)).strftime("%d/%m")
    assert f"Pancartes du {demain} · 1 à préparer" in page.text


def test_la_pancarte_affiche_compteur_produit_dose(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/prescrit")
    assert page.status_code == 200
    assert "Imipénème" in page.text
    assert "J3/7" in page.text
    assert '<span class="ligne-dose">1g x3' in page.text
    assert "Allergie : Pénicilline" in page.text
    assert "Intraveineux" in page.text or "INTRAVEINEUX" in page.text.upper()


def test_preparer_valider_imprimer_la_pancarte_du_lendemain(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    jour = AUJOURDHUI.isoformat()
    url = f"/sejour/{sid}/prescrit?jour={jour}"
    # Imprimer avant d'avoir validé : refusé, et dit pourquoi.
    r = client.post(f"/sejour/{sid}/pancarte/imprimer",
                    data={"jour": jour, "pour": "demain", "csrf": _jeton(client, url)})
    assert r.status_code == 409 and "validée" in r.text

    for etape in ("preparer", "valider"):
        r = client.post(f"/sejour/{sid}/pancarte/{etape}",
                        data={"jour": jour, "csrf": _jeton(client, url)})
        assert r.status_code == 303, r.text[:300]
    assert "Imprimer la pancarte du" in client.get(url).text

    r = client.post(f"/sejour/{sid}/pancarte/imprimer",
                    data={"jour": jour, "pour": "demain", "csrf": _jeton(client, url)})
    assert r.status_code == 303 and r.headers["location"].startswith("/impression/")
    feuille = client.get(r.headers["location"])
    assert feuille.status_code == 200
    assert "Patient Web" in feuille.text or "PATIENT WEB" in feuille.text.upper()
    assert "version 1" in client.get(url).text


def test_un_infirmier_lit_la_pancarte_mais_ne_la_prepare_pas(client, base):
    _compte(base, nom="IDE", role="infirmier")
    sid = _patient(base)
    _entrer(client, nom="IDE")
    url = f"/sejour/{sid}/prescrit"
    page = client.get(url)
    assert page.status_code == 200
    assert "Préparer la pancarte" not in page.text
    r = client.post(f"/sejour/{sid}/pancarte/preparer",
                    data={"jour": AUJOURDHUI.isoformat(), "csrf": _jeton(client, url)})
    assert r.status_code == 403


def test_sejour_inconnu(client, base):
    _compte(base)
    _entrer(client)
    assert client.get("/sejour/inexistant/prescrit").status_code == 404
    assert client.get("/impression/inexistant").status_code == 404


def test_un_jour_illisible_revient_a_aujourd_hui(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/prescrit?jour=n-importe-quoi")
    assert page.status_code == 200
    assert f'value="{AUJOURDHUI.strftime("%d/%m/%Y")}"' in page.text


def test_le_jour_se_tape_a_la_francaise(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/prescrit?jour=05/03/2026")
    assert 'value="05/03/2026"' in page.text


def test_virgule_decimale_dans_les_doses():
    from rea.web.modules.prescrit.vue import virgule

    assert virgule("0.5mg/cc 25 cc/h") == "0,5mg/cc 25 cc/h"
    assert virgule("Pansement. Rien") == "Pansement. Rien"


def test_les_polices_et_htmx_sont_servis_sans_internet(client):
    assert client.get("/static/rea.css").status_code == 200
    assert client.get("/static/htmx-2.0.4.min.js").status_code == 200
    assert client.get("/static/polices/IBMPlexSans-400.woff2").status_code == 200


def test_toutes_les_dependances_sont_epinglees_et_installees_a_cette_version():
    """La règle de requirements.txt, étendue aux paquets de la nouvelle
    interface : le service fait tourner exactement ce qui a été vérifié."""
    from importlib.metadata import version
    from pathlib import Path

    exigences = (Path(__file__).resolve().parent.parent / "requirements.txt").read_text(
        encoding="utf-8")
    lignes = [l.strip() for l in exigences.splitlines() if l.strip() and not l.startswith("#")]
    assert len(lignes) >= 6
    for ligne in lignes:
        nom, _, epingle = ligne.partition("==")
        assert epingle, f"{ligne} : version non épinglée"
        assert version(nom) == epingle, f"{nom} installé en {version(nom)}, livré en {epingle}"


# -- étape 2 : prescrire -----------------------------------------------------------------

def _url_prescrit(sid, jour=None):
    return f"/sejour/{sid}/prescrit?jour={(jour or AUJOURDHUI).isoformat()}"


def _lignes(base, sid):
    from rea.services import prescriptions

    return prescriptions.toutes_les_lignes(base, sid)


def test_ajouter_une_ligne_iv(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    url = _url_prescrit(sid)
    r = client.post(f"/sejour/{sid}/lignes", data={
        "csrf": _jeton(client, url), "jour": AUJOURDHUI.isoformat(), "voie": "IV",
        "date_debut": AUJOURDHUI.strftime("%d/%m/%Y"), "produit": "Vancomycine",
        "dose": "1,5", "unite": "g", "rythme": "x2/j", "heures": "",
        "indication": "bactériémie", "duree_prevue": "10"})
    assert r.status_code == 303, r.text[:500]
    ligne = next(l for l in _lignes(base, sid) if l["produit"] == "Vancomycine")
    assert ligne["dose"] == 1.5 and ligne["unite"] == "g" and ligne["duree_prevue_jours"] == 10
    assert ligne["horaires_override"] == "8,20"       # horaire habituel du rythme
    page = client.get(r.headers["location"])
    assert "Ajouté à la pancarte : Vancomycine." in page.text
    assert "1,5g x2/j" in page.text


def test_une_entree_sans_debit_est_refusee_et_le_formulaire_garde_ses_valeurs(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    r = client.post(f"/sejour/{sid}/lignes", data={
        "csrf": _jeton(client, _url_prescrit(sid)), "jour": AUJOURDHUI.isoformat(),
        "voie": "ENTREES", "date_debut": AUJOURDHUI.strftime("%d/%m/%Y"),
        "produit": "Sérum glucosé 5 %", "additif": "kcl", "qte_kcl": "2"})
    assert r.status_code == 400
    assert "bilan hydrique" in r.text
    assert 'value="Sérum glucosé 5 %"' in r.text
    assert 'value="kcl" checked' in r.text


def test_une_dose_sans_unite_connue_est_refusee(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    r = client.post(f"/sejour/{sid}/lignes", data={
        "csrf": _jeton(client, _url_prescrit(sid)), "jour": AUJOURDHUI.isoformat(),
        "voie": "PO", "date_debut": AUJOURDHUI.strftime("%d/%m/%Y"),
        "produit": "Molécule inconnue du catalogue", "dose": "3", "rythme": "x1/j"})
    assert r.status_code == 400 and "Choisir l&#39;unité" in r.text


def test_un_debut_avant_l_admission_passe_avec_un_avertissement(client, base):
    """« Improbable », pas « impossible » (models/coherence.py) : la ligne
    s'enregistre, et l'avertissement s'affiche sur la page suivante."""
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    r = client.post(f"/sejour/{sid}/lignes", data={
        "jour": AUJOURDHUI.isoformat(), "voie": "PO", "produit": "Paracétamol",
        "date_debut": (AUJOURDHUI - timedelta(days=30)).strftime("%d/%m/%Y"),
        "dose": "1", "unite": "g", "rythme": "x4/j", "csrf": _jeton(client, _url_prescrit(sid))})
    assert r.status_code == 303
    assert any(l["produit"] == "Paracétamol" for l in _lignes(base, sid))
    assert "commence avant l&#39;admission" in client.get(r.headers["location"]).text


def test_arreter_une_ligne(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    ligne = _lignes(base, sid)[0]
    r = client.post(f"/ligne/{ligne['id']}/arreter",
                    data={"jour": AUJOURDHUI.isoformat(), "csrf": _jeton(client, _url_prescrit(sid))})
    assert r.status_code == 303
    assert next(l for l in _lignes(base, sid) if l["id"] == ligne["id"])["statut"] == "arretee"


def test_changer_la_dose_garde_le_compteur(client, base):
    from rea.services import prescriptions

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    ligne = _lignes(base, sid)[0]
    page = client.get(_url_prescrit(sid) + f"&posologie={ligne['id']}")
    assert "Changer la dose" in page.text
    r = client.post(f"/ligne/{ligne['id']}/posologie", data={
        "jour": AUJOURDHUI.isoformat(), "dose": "500", "unite": "mg", "rythme": "x3/j",
        "motif": "fonction rénale", "csrf": _jeton(client, _url_prescrit(sid))})
    assert r.status_code == 303
    assert len(prescriptions.posologies(base, ligne["id"])) == 2
    page = client.get(r.headers["location"])
    assert "J3/7" in page.text and "500mg x3/j" in page.text


def test_noter_une_vitesse_et_refuser_la_pompe_d_un_autre(client, base):
    from rea.services import prescriptions, vitesses

    _compte(base)
    sid = _patient(base)
    autre = _patient(base, lit=4, nom="Autre")
    _entrer(client)
    pse = prescriptions.ajouter_ligne(
        base, sejour_id=sid, voie="PSE", produit="Noradrénaline",
        date_debut=AUJOURDHUI.isoformat(), dilution="0,5 mg/cc", vitesse=2)
    jeton = _jeton(client, _url_prescrit(sid))
    r = client.post(f"/sejour/{sid}/vitesses", data={
        "jour": AUJOURDHUI.isoformat(), "cible": "prescription_ligne", "cible_id": pse,
        "heure": "16", "vitesse": "1,5", "csrf": jeton})
    assert r.status_code == 303
    assert [v["vitesse"] for v in vitesses.reglages(base, "prescription_ligne", pse)] == [1.5]
    r = client.post(f"/sejour/{autre}/vitesses", data={
        "jour": AUJOURDHUI.isoformat(), "cible": "prescription_ligne", "cible_id": pse,
        "heure": "16", "vitesse": "9", "csrf": jeton})
    assert len(vitesses.reglages(base, "prescription_ligne", pse)) == 1


def test_bilans_a_prelever(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    r = client.post(f"/sejour/{sid}/bilans", data={
        "jour": AUJOURDHUI.isoformat(), "examen": ["nfs", "crp", "inconnu"], "heure": "6h",
        "csrf": _jeton(client, _url_prescrit(sid))})
    assert r.status_code == 303
    page = client.get(r.headers["location"])
    assert "06:00" in page.text and "NFS" in page.text and "CRP" in page.text


def test_le_meme_examen_a_plusieurs_heures(client, base):
    """Hb toutes les 6 h : demander la NFS de 4 h n'efface plus celle de 23 h."""
    from rea.services import prelevements

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    jour = AUJOURDHUI.isoformat()
    for heure in ("23:00", "04:00"):
        client.post(f"/sejour/{sid}/bilans", data={
            "jour": jour, "examen": "nfs", "heure": heure, "csrf": _jeton(client, _url_prescrit(sid))})
    # Gaz du sang (lactates) à 10 h puis toutes les 4 h jusqu'à la fin de la journée.
    client.post(f"/sejour/{sid}/bilans", data={
        "jour": jour, "examen": "gds", "heure": "10h", "toutes_les": "4",
        "csrf": _jeton(client, _url_prescrit(sid))})
    demandes = [(d["examen_code"], d["heure"]) for d in prelevements.demandes_du_jour(base, sid, jour)]
    assert ("nfs", 23) in demandes and ("nfs", 4) in demandes
    assert sorted(h for c, h in demandes if c == "gds") == [2, 6, 10, 14, 18, 22]
    # Redemander ne duplique pas ; retirer n'enlève que celle-là.
    client.post(f"/sejour/{sid}/bilans", data={
        "jour": jour, "examen": "nfs", "heure": "23:00", "csrf": _jeton(client, _url_prescrit(sid))})
    assert sum(1 for d in prelevements.demandes_du_jour(base, sid, jour) if d["examen_code"] == "nfs") == 2
    page = client.get(_url_prescrit(sid)).text
    import re as _re
    nfs_23 = _re.search(r'<span class="num">23:00</span> NFS\s*<form method="post" action="(/sejour/[^"]+/retirer)"', page)
    assert nfs_23, page[page.find("demandes-bilans"):][:800]
    client.post(nfs_23.group(1), data={"jour": jour, "csrf": _jeton(client, _url_prescrit(sid))})
    restantes = [d["heure"] for d in prelevements.demandes_du_jour(base, sid, jour)
                 if d["examen_code"] == "nfs"]
    assert restantes == [4]


def test_les_aides_htmx(client, base):
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    debut = (AUJOURDHUI - timedelta(days=2)).strftime("%d/%m/%Y")
    r = client.get(f"/sejour/{sid}/prescrit/apercu-jour?jour={AUJOURDHUI.isoformat()}"
                   f"&date_debut={debut}")
    assert "J3" in r.text
    r = client.get("/prescrit/unite-usuelle?produit=Imipénème")
    assert r.status_code == 200


def test_un_infirmier_ne_prescrit_pas(client, base):
    _compte(base, nom="IDE", role="infirmier")
    sid = _patient(base)
    _entrer(client, nom="IDE")
    page = client.get(_url_prescrit(sid))
    assert "Ajouter une ligne" not in page.text and "Arrêter" not in page.text
    r = client.post(f"/sejour/{sid}/lignes", data={
        "jour": AUJOURDHUI.isoformat(), "voie": "PO", "produit": "X",
        "date_debut": AUJOURDHUI.strftime("%d/%m/%Y"), "csrf": _jeton(client, _url_prescrit(sid))})
    assert r.status_code == 403


# -- l'architecture vaut aussi pour la nouvelle interface ---------------------------------

def _fichiers_web():
    from pathlib import Path

    return sorted((Path(__file__).resolve().parent.parent / "rea" / "web").rglob("*.py"))


def test_la_nouvelle_interface_ne_contient_ni_sql_ni_ecriture_directe():
    import ast

    for chemin in _fichiers_web():
        texte = chemin.read_text(encoding="utf-8")
        assert not re.findall(r"\b(SELECT\s+\w|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b",
                              texte, re.I), chemin.name
        ecritures = [n for n in ast.walk(ast.parse(texte))
                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                     and n.func.attr in ("inserer", "mettre_a_jour", "supprimer_logiquement")]
        assert not ecritures, chemin.name


def test_la_nouvelle_interface_ne_depend_pas_de_streamlit():
    """Elle doit survivre au retrait de Streamlit : aucun import de Streamlit
    ni de l'ancienne interface (`rea/ui`)."""
    import ast

    for chemin in _fichiers_web():
        for n in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Import):
                noms = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                noms = [n.module or ""] + [a.name for a in n.names]
            else:
                continue
            for nom in noms:
                assert "streamlit" not in nom, (chemin.name, nom)
                assert not (nom == "ui" or nom.startswith("ui.") or ".ui." in nom
                            or nom.endswith(".ui")), (chemin.name, nom)


def test_le_numero_de_version_du_logiciel_n_est_jamais_masque():
    """Une page qui passait « version » à son gabarit remplaçait le numéro du
    logiciel en pied de page (« Version nouvelle »)."""
    import ast
    from pathlib import Path

    for chemin in (Path(__file__).resolve().parent.parent / "rea" / "web").rglob("*.py"):
        for n in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Dict):
                cles = [k.value for k in n.keys if isinstance(k, ast.Constant)]
                assert "version" not in cles or "nb_lits" in cles, chemin.name
