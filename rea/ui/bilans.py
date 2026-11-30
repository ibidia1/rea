"""Onglet Bilans — saisie des résultats, cinétique, microbiologie.
"""

from __future__ import annotations

from datetime import date, datetime

import streamlit as st

from .. import analytes as cat, listes
from ..models import calculs, coherence
from ..models.dates import age_ans, format_date_fr
from ..services import analytes_locaux
from ..services import bilans as bilans_service, microbiologie as micro_service
from . import contexte, theme

from . import champs


def _plage_normale(a) -> str:
    """Texte gris affiché dans le champ vide : la plage attendue."""
    if a.borne_basse is not None and a.borne_haute is not None:
        return f"{champs.format_valeur(a.borne_basse)} – {champs.format_valeur(a.borne_haute)}"
    if a.borne_haute is not None:
        return f"< {champs.format_valeur(a.borne_haute)}"
    if a.borne_basse is not None:
        return f"> {champs.format_valeur(a.borne_basse)}"
    return ""


def _champ_analyte(a, cle_widget: str) -> float | None:
    """Un champ de saisie : vide au départ, la plage normale en gris dedans,
    un signalement rouge sous le champ si la valeur en sort."""
    texte = st.text_input(
        f"{a.libelle} ({a.unite})" if a.unite else a.libelle,
        value="",
        placeholder=_plage_normale(a),
        key=cle_widget,
    )
    if not texte.strip():
        return None
    valeur = champs.nombre_saisi(texte)
    if valeur is None:
        st.markdown(
            f"<span style='color:{theme.ROUGE};font-size:.74rem'>valeur non numérique</span>",
            unsafe_allow_html=True,
        )
        return None

    # Deux niveaux, comme le veut le bloc 4 : « anormal » n'est pas
    # « impossible ». Le premier informe, le second alerte.
    impossible = coherence.verifier_bilan({a.id: valeur})
    if impossible:
        st.markdown(
            f"<span style='color:{theme.ROUGE};font-size:.74rem;font-weight:700'>"
            f"⚠ hors bornes physiologiques</span>",
            unsafe_allow_html=True,
        )
    else:
        alerte = a.hors_bornes(valeur)
        if alerte:
            fleche = "↑" if alerte == "haut" else "↓"
            st.markdown(
                f"<span style='color:{theme.ROUGE};font-size:.74rem;font-weight:600'>"
                f"{fleche} hors plage usuelle</span>",
                unsafe_allow_html=True,
            )
    return valeur


def onglet_bilans(sejour: dict) -> None:
    """Deux usages qui ne se lisent pas pareil : taper un résultat qui vient
    de tomber, avec le DMI ouvert à côté, ou relire ce qui a déjà été saisi.
    Un bandeau au-dessus choisit lequel s'affiche, plutôt que d'empiler les
    deux — la saisie à elle seule porte près de trente champs, ce qui noyait
    la cinétique et le texte généré en dessous.
    """
    mode = st.radio(
        "Mode", ["Saisir un bilan", "Visualiser"], horizontal=True,
        key=f"bilans_mode_{sejour['id']}",
    )
    if mode == "Saisir un bilan":
        saisie_bilan(sejour)
        supprimer_bilan(sejour)
        # La microbiologie est une saisie, pas une relecture : un prélèvement
        # se note quand on le fait, et son résultat quand il revient (demande
        # du service, 8 septembre). En mode « Visualiser », elle obligeait à
        # changer d'onglet pour taper trois mots.
        st.divider()
        panneau_microbiologie(sejour)
    else:
        vue_cinetique(sejour)
        supprimer_bilan(sejour)

        st.subheader("Texte généré")
        date_affichee = st.date_input("Jour", value=date.today(), key="date_bilan_texte", format="DD/MM/YYYY")
        texte = bilans_service.texte_genere(contexte.base(), sejour["id"], str(date_affichee))
        st.text_area(
            "Prêt à coller dans l'évolution",
            value=texte or "(aucun bilan ce jour-là)",
            height=200,
        )


#: Ce qu'on lit d'un gaz du sang pour le reconnaître dans la liste.
_RESUME_GAZ = (("ph", "pH"), ("pao2", "PaO₂"), ("paco2", "PaCO₂"),
               ("hco3", "HCO₃⁻"), ("lactate", "Lact."))


def _resume_gaz(gaz: dict) -> str:
    morceaux = [f"{libelle} {champs.format_valeur(gaz[cle])}"
                for cle, libelle in _RESUME_GAZ if gaz.get(cle) is not None]
    return "Gaz du sang" + (f" — {' · '.join(morceaux)}" if morceaux else "")


def supprimer_bilan(sejour: dict) -> None:
    """Retirer un bilan saisi à tort — une concentration fausse, validée trop
    vite (demande du service, 27 septembre).

    On choisit le prélèvement, on coche la ou les valeurs fausses (ou tout le
    prélèvement), on dit pourquoi, on confirme. Rien n'est effacé de la base :
    la valeur quitte la cinétique, la visite et la feuille, et le journal garde
    qui l'a retirée et pourquoi. Pour corriger, on retire la valeur fausse puis
    on ressaisit la bonne à la même heure.
    """
    from . import utilisateur as utilisateur_ui

    if not utilisateur_ui.peut("dossier_ecrire"):
        return
    prelevements = bilans_service.prelevements_du_sejour(contexte.base(), sejour["id"])
    if not prelevements:
        return
    with st.expander("Supprimer un bilan erroné"):
        st.caption(
            "Pour une valeur fausse déjà enregistrée. Elle disparaît de la "
            "cinétique, de la visite et de la feuille ; le journal garde la "
            "trace. Pour corriger : supprimer la valeur fausse, puis ressaisir "
            "la bonne à la même heure."
        )
        par_heure = {p["date_heure"]: p for p in prelevements}
        choisi = st.selectbox(
            "Prélèvement", list(par_heure),
            format_func=lambda dh: (
                f"{format_date_fr(dh)[:5]} à {dh[11:16]} — "
                f"{len(par_heure[dh]['resultats'])} valeur(s)"
                + (" + gaz du sang" if par_heure[dh]["gaz"] else "")
            ),
            key=f"suppr_bilan_prelevement_{sejour['id']}",
        )
        prelevement = par_heure[choisi]
        cle = f"suppr_bilan_{sejour['id']}_{choisi}"
        tout = st.checkbox("Tout le prélèvement", key=f"{cle}_tout")
        resultats, gaz = [], []
        colonnes = st.columns(3)
        for i, ligne in enumerate(prelevement["resultats"]):
            a = cat.analyte(ligne["analyte"])
            etiquette = (f"{a.libelle} {champs.format_valeur(ligne['valeur_num'])}"
                         f" {a.unite or ''}").strip()
            with colonnes[i % 3]:
                if st.checkbox(etiquette, value=tout, disabled=tout,
                               key=f"{cle}_r_{ligne['id']}"):
                    resultats.append(ligne["id"])
        for ligne in prelevement["gaz"]:
            if st.checkbox(_resume_gaz(ligne), value=tout, disabled=tout,
                           key=f"{cle}_g_{ligne['id']}"):
                gaz.append(ligne["id"])
        if tout:
            resultats = [l["id"] for l in prelevement["resultats"]]
            gaz = [l["id"] for l in prelevement["gaz"]]
        motif = st.text_input(
            "Motif", key=f"{cle}_motif",
            placeholder="ex. erreur de concentration, mauvais patient",
        )
        confirme = st.checkbox(
            f"Je confirme la suppression de {len(resultats) + len(gaz)} valeur(s)",
            key=f"{cle}_confirme", disabled=not (resultats or gaz),
        )
        if st.button("Supprimer", key=f"{cle}_ok", type="primary",
                     disabled=not (confirme and (resultats or gaz))):
            try:
                n = bilans_service.supprimer_valeurs(
                    contexte.base(), sejour["id"], resultats=resultats, gaz=gaz,
                    motif=motif, utilisateur_id=contexte.utilisateur_id(),
                )
            except ValueError as erreur:
                st.error(str(erreur))
                return
            st.success(f"{n} valeur(s) supprimée(s).")
            st.rerun()


def _antibiogramme_saisi(ligne_id: str) -> dict[str, list[str]]:
    """Trois listes à cocher plutôt qu'un champ libre (demande du service,
    8 septembre) : sensible, intermédiaire, résistant.

    L'antibiogramme se tapait à la main, molécule par molécule, avec autant
    d'orthographes que de gardes — impossible d'en tirer le moindre profil de
    résistance du service ensuite. Les molécules viennent maintenant d'une
    liste fermée ; ce qui n'est pas rendu par le laboratoire reste simplement
    décoché.
    """
    molecules = listes.codes(listes.ANTIBIOTIQUES_ANTIBIOGRAMME)
    st.caption("Antibiogramme")
    colonnes = st.columns(3)
    etiquettes = ("Sensible", "Intermédiaire", "Résistant")
    cles = [nom for _lettre, nom in micro_service.CATEGORIES_ANTIBIOGRAMME]
    choix: dict[str, list[str]] = {}
    for colonne, etiquette, cle in zip(colonnes, etiquettes, cles):
        with colonne:
            choix[cle] = st.multiselect(
                etiquette, molecules,
                format_func=lambda c: listes.libelle(listes.ANTIBIOTIQUES_ANTIBIOGRAMME, c),
                placeholder="Aucun", key=f"atb_{cle}_{ligne_id}",
            )
    return choix


def panneau_microbiologie(sejour: dict) -> None:
    """Prélèvements et infections acquises (bloc 14).

    Un prélèvement dont le résultat n'est jamais revenu est ce qu'on oublie le
    plus sûrement : les prélèvements en attente sont donc affichés en premier
    et en orange, tant qu'ils ne sont pas complétés.
    """
    st.markdown("##### Microbiologie")
    lignes = micro_service.du_sejour(contexte.base(), sejour["id"])
    attente = [l for l in lignes if l["resultat"] == "en_cours"]

    gauche, droite = st.columns([1, 1.2], gap="large")
    with gauche:
        with st.form(f"micro_{sejour['id']}"):
            c1, c2 = st.columns(2)
            date_prelevement = c1.date_input("Date", value=date.today(),
                                             key="micro_date", format="DD/MM/YYYY")
            type_prelevement = c2.selectbox(
                "Prélèvement", listes.codes(listes.PRELEVEMENTS),
                format_func=lambda c: listes.libelle(listes.PRELEVEMENTS, c),
            )
            if st.form_submit_button("Enregistrer le prélèvement"):
                micro_service.enregistrer(
                    contexte.base(), sejour_id=sejour["id"], date_prelevement=str(date_prelevement),
                    type_prelevement=type_prelevement, utilisateur_id=contexte.utilisateur_id(),
                )
                st.rerun()

        with st.expander("Déclarer une infection acquise"):
            with st.form(f"nosoco_{sejour['id']}"):
                type_infection = st.selectbox(
                    "Type", listes.codes(listes.INFECTIONS_NOSOCOMIALES),
                    format_func=lambda c: listes.libelle(listes.INFECTIONS_NOSOCOMIALES, c),
                )
                date_diagnostic = st.date_input("Date du diagnostic", value=date.today(), format="DD/MM/YYYY")
                germe_nosoco = st.text_input("Germe (si connu)")
                if st.form_submit_button("Déclarer"):
                    micro_service.declarer_infection_nosocomiale(
                        contexte.base(), sejour_id=sejour["id"], type_=type_infection,
                        date_diagnostic=str(date_diagnostic),
                        germe=germe_nosoco or None, utilisateur_id=contexte.utilisateur_id(),
                    )
                    st.rerun()
            st.caption(
                "Seules les infections diagnostiquées au moins 48 h après "
                "l'admission comptent dans les taux du service : avant, "
                "l'infection est réputée importée."
            )

    with droite:
        if attente:
            for ligne in attente:
                with st.form(f"resultat_{ligne['id']}"):
                    st.markdown(
                        f"**{listes.libelle(listes.PRELEVEMENTS, ligne['type_prelevement'])}** "
                        f"du {format_date_fr(ligne['date_prelevement'])} — en attente"
                    )
                    c1, c2 = st.columns([1, 1.4])
                    resultat = c1.selectbox(
                        "Résultat", listes.codes(listes.RESULTATS_MICROBIO),
                        format_func=lambda c: listes.libelle(listes.RESULTATS_MICROBIO, c),
                        key=f"res_{ligne['id']}",
                    )
                    germe = c2.text_input("Germe", key=f"germe_{ligne['id']}")
                    choix = _antibiogramme_saisi(ligne["id"])
                    if st.form_submit_button("Enregistrer le résultat"):
                        micro_service.completer(
                            contexte.base(), ligne["id"],
                            {"resultat": resultat, "germe": germe or None,
                             "antibiogramme": micro_service.texte_antibiogramme(**choix)},
                            utilisateur_id=contexte.utilisateur_id(),
                        )
                        st.rerun()
        rendus = [l for l in lignes if l["resultat"] != "en_cours"]
        if rendus:
            theme.bloc(
                "Résultats rendus",
                [
                    f"{format_date_fr(l['date_prelevement'])} · "
                    f"{listes.libelle(listes.PRELEVEMENTS, l['type_prelevement'])} — "
                    f"{listes.libelle(listes.RESULTATS_MICROBIO, l['resultat'])}"
                    + (f" : {l['germe']}" if l["germe"] else "")
                    + (f"<br><span style='color:{theme.GRIS};font-size:.78rem'>"
                       f"{l['antibiogramme']}</span>" if l.get("antibiogramme") else "")
                    for l in rendus
                ],
                theme.VIOLET,
            )
        infections = micro_service.infections_du_sejour(contexte.base(), sejour["id"])
        if infections:
            theme.bloc(
                "Infections déclarées",
                [
                    f"{format_date_fr(i['date_diagnostic'])} · "
                    f"{listes.libelle(listes.INFECTIONS_NOSOCOMIALES, i['type'])}"
                    + (f" ({i['germe']})" if i["germe"] else "")
                    + ("" if micro_service.acquise_en_reanimation(sejour, i)
                       else " — présente à l'admission, non comptée comme acquise")
                    for i in infections
                ],
                theme.ROUGE,
            )
        if not lignes and not micro_service.infections_du_sejour(contexte.base(), sejour["id"]):
            st.caption("Aucun prélèvement enregistré pour ce séjour.")


def _saisie_gaz_du_sang() -> tuple[str, float | None, dict[str, float | None]]:
    """Le gaz du sang, en tête de la saisie (demande du service, 8 septembre).

    C'est le seul bilan qu'on refait plusieurs fois dans la même journée : le
    chercher sous trente champs de biologie, à chaque fois, coûtait plus que
    tout le reste de l'écran.
    """
    codes_modes = listes.codes(listes.MODES_VENTILATOIRES)
    mode_vent = st.selectbox(
        "Mode ventilatoire", codes_modes,
        format_func=lambda c: listes.libelle(listes.MODES_VENTILATOIRES, c),
        index=None, placeholder="Choisir le mode", key="gds_mode",
    )
    # Chaque mode déclare les paramètres qui ont un sens pour lui : afficher
    # une PEP sous air ambiant, ou une AI en VAC, c'est proposer des cases qui
    # n'existent pas cliniquement — et qu'on finit par remplir avec le
    # paramètre d'à côté (demande du service, 9 septembre).
    parametres = listes.parametres_du_mode(mode_vent)
    gaz: dict[str, float | None] = {}
    debit_o2 = None
    if "debit_o2" in parametres:
        debit_o2 = champs.nombre_saisi(st.text_input(
            "Débit O₂ (L/min)", value="", placeholder="ex. 6", key="gds_debit",
        ))
    elif mode_vent is None:
        st.caption("Choisir le mode ventilatoire fait apparaître ses paramètres.")

    champs_ventilation = [
        ("fio2", "FiO₂ (%)", "21 – 100"), ("pep", "PEP (cmH₂O)", "0 – 20"),
        ("fr", "FR (/min)", "12 – 25"), ("vt", "Vt (mL)", "6-8 mL/kg"),
        ("ai", "AI (cmH₂O)", "5 – 20"),
    ]
    # Le gaz du sang lui-même ne dépend d'aucun mode : c'est une seringue de
    # sang artériel, qu'on soit ventilé ou en air ambiant.
    champs_sang = [
        ("ph", "pH", "7,35 – 7,45"), ("pao2", "PaO₂ (mmHg)", "80 – 100"),
        ("paco2", "PaCO₂ (mmHg)", "35 – 45"), ("hco3", "HCO₃⁻ (mmol/L)", "22 – 26"),
        ("lactate", "Lactates (mmol/L)", "< 2"), ("sao2", "SaO₂ (%)", "≥ 94"),
        ("spo2", "SpO₂ (%)", "≥ 94"),
    ]
    champs_gaz = [c for c in champs_ventilation if c[0] in parametres] + champs_sang
    colonnes_gaz = st.columns(2)
    for i, (cle, libelle, plage) in enumerate(champs_gaz):
        with colonnes_gaz[i % 2]:
            texte = st.text_input(libelle, value="", placeholder=plage, key=f"gds_{cle}")
            valeur = champs.nombre_saisi(texte)
            if texte.strip() and valeur is None:
                st.markdown(
                    f"<span style='color:{theme.ROUGE};font-size:.74rem'>valeur non numérique</span>",
                    unsafe_allow_html=True,
                )
            elif valeur is not None and coherence.verifier_gaz_du_sang({cle: valeur}):
                st.markdown(
                    f"<span style='color:{theme.ROUGE};font-size:.74rem;font-weight:700'>"
                    f"⚠ hors bornes physiologiques</span>",
                    unsafe_allow_html=True,
                )
            gaz[cle] = valeur
    return mode_vent, debit_o2, gaz


def _panneau_ajouter_analyte() -> None:
    """Ajouter au catalogue un bilan que le service dose et que le logiciel ne
    connaît pas encore (demande du service, 9 septembre).

    Sans ça, une troponine se note dans un commentaire libre : le résultat ne
    se compare pas d'un jour à l'autre, ne trace aucune courbe et ne sort dans
    aucune statistique. Attendre une nouvelle version du logiciel pour doser
    quelque chose n'est pas une option dans un service.
    """
    st.divider()
    st.markdown("**Bilans du service**")
    existants = analytes_locaux.tous(contexte.base())
    for a in existants:
        col1, col2 = st.columns([5, 1])
        unite = f" ({a['unite']})" if a["unite"] else ""
        col1.caption(f"{a['libelle']}{unite} — code {a['code']}")
        if col2.button("X", key=f"analyte_retrait_{a['id']}",
                       help="Retirer de la liste à saisir"):
            analytes_locaux.retirer(contexte.base(), a["id"],
                                    utilisateur_id=contexte.utilisateur_id())
            st.rerun()

    with st.form("ajout_analyte"):
        c1, c2 = st.columns([3, 1])
        libelle = c1.text_input("Nouveau bilan", value="", placeholder="ex. Troponine")
        unite = c2.text_input("Unité", value="", placeholder="ng/L")
        c3, c4 = st.columns(2)
        basse = champs.nombre_saisi(c3.text_input(
            "Borne basse (facultatif)", value="", placeholder="si connue"))
        haute = champs.nombre_saisi(c4.text_input(
            "Borne haute (facultatif)", value="", placeholder="si connue"))
        if st.form_submit_button("Ajouter au catalogue du service"):
            try:
                analytes_locaux.ajouter(
                    contexte.base(), libelle=libelle, unite=unite or None,
                    borne_basse=basse, borne_haute=haute,
                    utilisateur_id=contexte.utilisateur_id(),
                )
            except ValueError as erreur:
                st.error(str(erreur))
            else:
                st.rerun()


def _saisie_groupe(groupe, valeurs: dict, unite_lipides: str) -> None:
    """Un groupe d'analytes, en deux colonnes — ce qui tient dans une fenêtre
    en demi-écran, à côté du DMI."""
    colonnes = st.columns(2)
    saisissables = [a for a in groupe.analytes if not a.calcule]
    for i, a in enumerate(saisissables):
        with colonnes[i % 2]:
            valeur = _champ_analyte(a, f"bilan_{a.id}")
            if groupe.code == "lipidique" and valeur is not None and unite_lipides == "g/L":
                valeur = bilans_service.gl_vers_mmol(a.id, valeur)
            valeurs[a.id] = valeur


def saisie_bilan(sejour: dict) -> None:
    st.markdown("##### Saisir un bilan")
    # Un jour et une heure séparés, plutôt qu'une ligne à l'anglaise
    # (« 2026-09-08T06:30 ») à corriger caractère par caractère : le bilan de
    # la garde se saisit le lendemain matin, et il doit porter l'heure du
    # prélèvement, pas celle de la frappe (demande du service, 8 septembre).
    c_jour, c_heure = st.columns([1, 1])
    jour = c_jour.date_input("Jour du prélèvement", value=date.today(), key="bilan_jour", format="DD/MM/YYYY")
    heure = c_heure.time_input("Heure", value=datetime.now().time(), key="bilan_heure")
    date_heure = f"{jour}T{heure:%H:%M}"
    if jour < date.today():
        st.caption(
            f"Bilan antidaté au {format_date_fr(str(jour))} — il se rangera à sa "
            "date, dans la colonne de ce jour-là."
        )

    # Gaz du sang, puis chimie, puis hémato, puis ce qui ne se demande pas
    # tous les jours : l'ordre de la visite, pas celui du catalogue.
    #
    # Chaque titre est replié : l'interne ouvre ce qu'il a à saisir — le gaz
    # du sang seul la nuit, la NFS et le iono le matin — au lieu de descendre
    # trente champs vides (demande du service, 27 septembre). Les valeurs
    # tapées restent en mémoire quand on replie un titre.
    st.caption("Cliquer sur un titre pour l'ouvrir et saisir.")
    with st.expander("Gaz du sang & ventilation"):
        mode_vent, debit_o2, gaz = _saisie_gaz_du_sang()

    valeurs: dict[str, float | None] = {}
    # Les analytes ajoutés par le service entrent au catalogue avant l'écran :
    # c'est ce qui leur donne leur libellé partout, saisie comme observation.
    analytes_locaux.charger_dans_le_catalogue(contexte.base())
    courants, occasionnels = cat.groupes_de_saisie()
    for groupe in courants:
        with st.expander(groupe.titre):
            _saisie_groupe(groupe, valeurs, "mmol/L")

    for groupe in occasionnels:
        with st.expander(groupe.titre):
            unite_lipides = "mmol/L"
            if groupe.code == "lipidique":
                unite_lipides = st.radio(
                    "Lipides en", ["mmol/L", "g/L"], horizontal=True, key="unite_lipides"
                )
            _saisie_groupe(groupe, valeurs, unite_lipides)
    with st.expander("Ajouter un bilan au catalogue du service"):
        _panneau_ajouter_analyte()

    # Valeurs dérivées, affichées dès que leurs ingrédients sont là.
    age = age_ans(sejour.get("date_naissance"))
    derivees = [
        v for v in calculs.toutes_les_valeurs(
            resultats=valeurs, gaz=gaz, poids_kg=sejour.get("poids_kg"),
            taille_cm=sejour.get("taille_cm"), age_ans=age, sexe=sejour.get("sexe"),
        )
        if v.disponible
    ]
    if derivees:
        theme.bloc(
            "Calculé automatiquement",
            [
                f"<b>{v.libelle}</b> : {champs.format_valeur(v.valeur)} {v.unite}"
                f" <span style='color:{theme.GRIS};font-size:.78rem'>— {v.formule}</span>"
                for v in derivees
            ],
            theme.BLEU,
        )
    if not sejour.get("poids_kg"):
        st.caption(
            "Poids non renseigné à l'admission : la clairance de la créatinine "
            "ne peut pas être calculée."
        )

    avertissements = (
        coherence.verifier_bilan(valeurs) + coherence.verifier_gaz_du_sang(gaz)
    )
    forcer = False
    if avertissements:
        for a in avertissements:
            st.warning(a.message)
        forcer = st.checkbox(
            "Forcer l'enregistrement malgré les avertissements",
            key="bilan_forcer",
            help="La valeur est enregistrée et marquée comme forcée, pour qu'un "
                 "relecteur puisse la retrouver.",
        )

    saisi = any(v is not None for v in valeurs.values()) or any(
        v is not None for v in gaz.values()
    ) or mode_vent is not None

    if st.button("Enregistrer le bilan", type="primary", use_container_width=True,
                 disabled=not saisi):
        if avertissements and not forcer:
            st.error(
                "Corrigez les valeurs signalées, ou cochez « Forcer "
                "l'enregistrement » puis validez à nouveau."
            )
            return
        bilans_service.enregistrer_resultats(
            contexte.base(), sejour["id"], date_heure, valeurs,
            utilisateur_id=contexte.utilisateur_id(), saisie_forcee=forcer,
        )
        if mode_vent is not None or any(v is not None for v in gaz.values()):
            bilans_service.enregistrer_gaz_du_sang(
                contexte.base(), sejour["id"], date_heure,
                mode_ventilatoire=mode_vent,
                debit_o2=debit_o2, utilisateur_id=contexte.utilisateur_id(), **gaz,
            )
        # Le jour et l'heure du prélèvement survivent à l'enregistrement : un
        # même prélèvement donne souvent deux panneaux saisis l'un après
        # l'autre, et les retaper à chaque fois est le meilleur moyen de les
        # voir diverger.
        for cle in list(st.session_state):
            if cle.startswith(("bilan_", "gds_")) and cle not in ("bilan_jour", "bilan_heure"):
                del st.session_state[cle]
        st.success("Bilan enregistré.")
        st.rerun()


def vue_cinetique(sejour: dict) -> None:
    """Ce qu'un clinicien regarde vraiment : la dernière valeur et sa
    variation depuis la veille, puis la ligne complète à travers les jours,
    puis la courbe. Dans cet ordre."""
    presents = bilans_service.analytes_renseignes(contexte.base(), sejour["id"])
    if not presents:
        st.caption("Aucun bilan enregistré pour ce séjour.")
        return

    st.subheader("Cinétique")

    panels = [(c, t, [a for a in ids if a in presents])
              for c, t, ids in bilans_service.PANELS]
    panels = [p for p in panels if p[2]]
    noms_panels = [t for _c, t, _ids in panels] + ["Tout"]
    choix_panel = st.radio(
        "Panneau", noms_panels, horizontal=True, key="panel_cinetique",
        label_visibility="collapsed",
    )
    if choix_panel == "Tout":
        ids_affiches = presents
    else:
        ids_affiches = next(ids for _c, t, ids in panels if t == choix_panel)

    # 1. Dernière valeur et variation depuis le prélèvement précédent
    variations = bilans_service.dernieres_variations(contexte.base(), sejour["id"], ids_affiches)
    variations = [v for v in variations if v.valeur is not None]
    if variations:
        colonnes = st.columns(min(len(variations), 5))
        for i, v in enumerate(variations):
            with colonnes[i % len(colonnes)]:
                st.metric(
                    f"{v.libelle} ({v.unite})" if v.unite else v.libelle,
                    champs.format_valeur(v.valeur),
                    delta=None if v.delta in (None, 0) else champs.format_valeur(v.delta),
                    delta_color="off",
                )
                if v.alerte:
                    couleur = theme.ALERTE
                    mot = "au-dessus" if v.alerte == "haut" else "en dessous"
                    a = cat.analyte(v.analyte)
                    borne = a.borne_haute if v.alerte == "haut" else a.borne_basse
                    st.markdown(
                        f"<span style='color:{couleur};font-size:.75rem;font-weight:600'>"
                        f"{mot} de {champs.format_valeur(borne)}</span>",
                        unsafe_allow_html=True,
                    )

    # 2. Le tableau analytes × dates — la lecture de fond
    dates, matrice = bilans_service.tableau_par_date(contexte.base(), sejour["id"], ids_affiches)
    if dates:
        import pandas as pd

        colonnes_dates = dates[-8:]  # les huit derniers prélèvements tiennent à l'écran
        tableau = {}
        for id_analyte in ids_affiches:
            if id_analyte not in matrice:
                continue
            a = cat.analyte(id_analyte)
            etiquette = f"{a.libelle} ({a.unite})" if a.unite else a.libelle
            tableau[etiquette] = [
                champs.format_valeur(matrice[id_analyte].get(d)) for d in colonnes_dates
            ]
        if tableau:
            entetes = [format_date_fr(d[:10]) + (f" {d[11:16]}" if len(d) >= 16 else "")
                       for d in colonnes_dates]
            st.dataframe(
                pd.DataFrame(tableau, index=entetes).T,
                use_container_width=True,
            )
            st.caption(
                "Valeurs telles que saisies. Les bornes usuelles servant à signaler "
                "une anomalie restent à valider par un senior (question ouverte 8)."
            )

    # 3. Les courbes, une par analyte du panneau
    traçables = [i for i in ids_affiches
                 if len(bilans_service.historique_analyte(contexte.base(), sejour["id"], i)) >= 2]
    if traçables:
        with st.expander("Courbes", expanded=len(traçables) <= 4):
            colonnes = st.columns(2)
            for i, id_analyte in enumerate(traçables):
                a = cat.analyte(id_analyte)
                historique = bilans_service.historique_analyte(contexte.base(), sejour["id"], id_analyte)
                with colonnes[i % 2]:
                    st.caption(f"{a.libelle} ({a.unite})" if a.unite else a.libelle)
                    theme.courbe(
                        [(h["date_heure"][:16].replace("T", " "), h["valeur_num"]) for h in historique],
                        hauteur=140,
                    )
