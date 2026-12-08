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


def test_explorations_et_avis_cote_a_cote_sous_les_deux_colonnes(client, base):
    """En bas de la colonne de droite, ils la faisaient descendre trois fois
    plus bas que celle de gauche (demande du service, 2 décembre) : ils
    passent sous les deux colonnes, côte à côte."""
    from rea.services import avis, explorations
    from rea.web.modules.visite import vue

    _compte(base)
    sid = _patient(base)
    jour = AUJOURDHUI.isoformat()
    explorations.enregistrer(base, sejour_id=sid, date_heure=f"{jour}T10:00", type_="ecg",
                             conclusion="Sinusal")
    avis.demander(base, sejour_id=sid, specialite="Cardiologie", texte="Pas d'indication",
                  date_avis=jour)
    sejour = base.une_ligne("SELECT * FROM sejour WHERE id = ?", (sid,))
    groupes = vue.blocs(base, sejour, jour)
    titres = {cle: [titre for titre, *_ in blocs] for cle, blocs in groupes.items()}
    assert titres["dessous"] == ["Explorations faites", "Avis spécialisés"]
    assert "Explorations faites" not in titres["droite"] + titres["gauche"]

    _entrer(client)
    page = client.get(f"/sejour/{sid}/visite").text
    paire = page.split('class="visite-paire"')[1].split("surveillance-visite")[0]
    assert "Explorations faites" in paire and "Avis spécialisés" in paire


def test_chaque_bloc_de_la_visite_se_replie(client, base):
    """Chaque bloc est un `<details>` ouvert par défaut, avec une clé pour que
    le poste se souvienne de ceux qu'on a repliés (rea.js)."""
    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/visite").text
    assert 'data-repliable="visite:Intraveineux"' in page
    assert page.count("<details class=\"rea-v-bloc") == page.count("data-repliable=\"visite:")
    assert 'data-repliable="visite:surveillance"' in page
    assert 'data-replier-tout="0"' in page and 'data-replier-tout="1"' in page
    # Ouverts par défaut : sans le script, rien n'est caché.
    assert all(" open " in morceau.split(">")[0]
               for morceau in page.split("<details class=\"rea-v-bloc")[1:])


def test_la_barre_de_liens_mene_a_chaque_bloc(client, base):
    """Une page de 3 700 px se parcourt par ses titres : un lien par bloc,
    les voies de traitement réunies sous « Traitements »."""
    import re

    _compte(base)
    sid = _patient(base)
    _entrer(client)
    page = client.get(f"/sejour/{sid}/visite").text
    barre = page.split('class="ancres-visite"')[1].split("</nav>")[0]
    cibles = re.findall(r'href="#(bloc-[a-z0-9-]+)"', barre)
    assert "Traitements" in barre and "Surveillance horaire" in barre
    assert barre.count("Traitements") == 1
    for cible in cibles:
        assert f'id="{cible}"' in page, cible


def test_les_sigles_s_expliquent(client, base):
    """Au survol sur un poste, et dans la page Sigles pour un téléphone."""
    from rea.web.sigles import expliquer

    assert str(expliquer("KTA J2 · PAS")) == (
        '<abbr title="Cathéter artériel">KTA</abbr> J2 · '
        '<abbr title="Pression artérielle systolique">PAS</abbr>')
    assert str(expliquer("PASSAGE <b>")) == "PASSAGE &lt;b&gt;"
    _compte(base)
    _entrer(client)
    page = client.get("/sigles").text
    assert "Prélèvement distal protégé" in page
    assert 'href="/sigles"' in client.get("/lits").text
