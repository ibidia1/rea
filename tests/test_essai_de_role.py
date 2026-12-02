"""Essayer un rôle sans changer d'identité (SPEC §2.5).

Un administrateur qui met le service en route veut vérifier ce que chacun
trouve à son écran. Les deux seuls moyens jusqu'ici étaient mauvais : créer un
compte d'essai par rôle — qui encombre la liste d'ouverture de comptes qui ne
soignent personne — ou demander son code à quelqu'un, ce qui apprend au
service à se prêter les codes.

Ce que ces tests tiennent, c'est la seule propriété qui compte vraiment :
**l'essai change ce qu'on voit, jamais qui signe.** Une observation signée du
nom d'un infirmier qui ne l'a pas écrite serait un faux dans un dossier
médical.
"""

import pathlib


class _Requete:
    """Le strict nécessaire de `request` : la session."""

    def __init__(self, essai=None):
        self.session = {"role_essai": essai} if essai else {}


def _compte(role="admin"):
    return {"id": "u1", "nom": "Dr Karaa", "role": role}


def _essai(compte, essai):
    from rea.web import session

    requete = _Requete(essai)
    return session.avec_essai(requete, compte), requete


def _peut(compte, droit):
    from rea.web import session

    return session.peut(compte, droit)


# -- ce que l'essai change --------------------------------------------------

def test_l_essai_change_les_droits_vus_par_les_ecrans(base):
    vu, _ = _essai(_compte(), "infirmier")
    assert vu["role"] == "infirmier"
    assert _peut(vu, "comptes") is False        # un infirmier ne gère pas les comptes
    assert _peut(vu, "dossier_ecrire") is False  # ni ne modifie le prescrit
    assert _peut(vu, "constantes") is True       # mais note la surveillance


def test_quitter_l_essai_rend_ses_droits(base):
    from rea.web import session

    vu, requete = _essai(_compte(), "surveillant")
    assert _peut(vu, "comptes") is False
    session.commencer_essai(requete, None)
    assert session.avec_essai(requete, _compte())["role"] == "admin"


def test_l_identite_qui_signe_ne_change_pas(base):
    """Ce que l'administrateur écrit pendant l'essai reste signé de son nom."""
    vu, _ = _essai(_compte(), "infirmier")
    assert vu["id"] == "u1" and vu["nom"] == "Dr Karaa"
    assert vu["role_reel"] == "admin"


def test_seul_un_administrateur_peut_essayer(base):
    vu, requete = _essai(_compte("senior"), "infirmier")
    assert vu["role"] == "senior" and "role_essai" not in requete.session


def test_un_role_inconnu_est_refuse(base):
    vu, requete = _essai(_compte(), "pirate")
    assert vu["role"] == "admin" and "role_essai" not in requete.session


def test_l_essai_ne_donne_jamais_plus_que_le_compte(base):
    """L'administrateur a déjà tous les droits : l'essai ne peut qu'en retirer."""
    from rea.models import droits

    for role in droits.roles():
        vu, _ = _essai(_compte(), role)
        assert droits.droits_du_role(vu["role"]) <= droits.droits_du_role("admin")


def test_se_deconnecter_efface_l_essai(base):
    from rea.web import session

    _, requete = _essai(_compte(), "infirmier")
    session.fermer_session(requete)
    assert "role_essai" not in requete.session


# -- ce qui se voit ------------------------------------------------------------

GABARIT = (pathlib.Path(__file__).resolve().parent.parent / "rea" / "web" / "templates"
           / "base.html").read_text(encoding="utf-8")


def test_le_bandeau_d_essai_est_permanent_et_dit_qui_signe():
    """Sur toutes les pages (le gabarit commun), tant que l'essai dure."""
    assert "Essai du rôle" in GABARIT
    assert "reste signé de votre nom" in GABARIT
    assert "Revenir à mon rôle" in GABARIT


def test_l_acces_admin_est_dans_la_bande_du_haut():
    """À portée depuis n'importe quel écran : dans le menu de l'en-tête."""
    menu = GABARIT[GABARIT.index('<nav class="entete-menu"'):GABARIT.index("</nav>")]
    assert 'href="/administration"' in menu
