"""Remplissage de la feuille de réanimation du service (couche C3).

La maquette est un fichier fourni par le service — `modeles/feuille_reanimation
_kairouan.html` — et ce module n'y met que des valeurs. Il ne dessine rien, ne
décide rien, et surtout **ne remplit jamais ce que le service écrit à la
main** : les constantes horaires, les bilans de la garde et les zones libres
restent vides sur la feuille imprimée.

Ce qu'il apporte de vraiment nouveau par rapport à une feuille vierge :

* les **bilans des deux derniers jours** déjà reportés, colonne par jour, la
  colonne du jour restant libre pour la garde ;
* les **examens demandés la veille** inscrits à leur ligne, avec l'heure à
  cocher ;
* un **rond par prise** sur la ligne du médicament, à l'heure calculée : c'est
  l'infirmier qui le coche, le logiciel ne fait que placer les ronds.

Le logiciel n'imprime que ce qui a été prescrit. Il ne propose ni ne calcule
aucune dose (SPEC §3.1) : la colonne « dose » restitue ce que le médecin a
saisi, telle quelle.
"""

from __future__ import annotations

import base64
import html
from datetime import timedelta
from pathlib import Path

from .. import analytes, config, listes, referentiels
from ..models import avis as dom_avis
from ..models import calculs, prescription as dom
from ..models import dispositifs as dom_dispositifs
from ..models.dates import age_ans, format_date_fr, jour_hospitalisation, parse_date
from .gabarit import Brut, rendre

MODELE = Path(__file__).resolve().parent.parent.parent / "modeles" / "feuille_reanimation_kairouan.html"

# Nombre de lignes pré-imprimées par bloc : c'est la maquette qui commande.
# Dépasser ferait déborder la page, alors on remplit et on complète à vide.
LIGNES_PAR_VOIE = {
    "ENTREES": ("entRows", 3),
    "PSE": ("pseRows", 6),
    "IV": ("ivRows", 8),
    "SC": ("scRows", 2),
    "PO": ("poRows", 5),
    "AEROSOL": ("aeroRows", 2),
    "KINE": ("kineRows", 2),
    "SOINS": ("soinsRows", 2),
}
LIGNES_MICROBIO = 6
NB_JOURS_BIOLOGIE = 3       # deux jours remplis + le jour en cours, laissé libre
NB_CRENEAUX_PAR_JOUR = 4
# La largeur du récapitulatif de biologie, en colonnes. Elle ne bouge pas : la
# maquette est imprimée, et une page ne s'élargit pas.
NB_COLONNES_BIOLOGIE = NB_JOURS_BIOLOGIE * NB_CRENEAUX_PAR_JOUR
# Ce que le jour en cours garde, quoi qu'il arrive : la garde y écrit ses
# bilans à la main pendant la nuit, et lui reprendre ses créneaux reviendrait à
# lui demander d'écrire dans la marge.
COLONNES_JOUR_EN_COURS = NB_CRENEAUX_PAR_JOUR
# Jusqu'où remonter pour remplir les colonnes restantes. Un séjour de trois
# mois ne justifie pas de parcourir trois mois de dates à chaque impression.
JOURS_REMONTEE_MAXIMALE = 60

# La journée du service commence à 8 h, pas à minuit (config.HEURE_DEBUT_
# JOURNEE) : la relève du matin ouvre la feuille, et la colonne « 0 » en tête
# n'a jamais rien voulu dire pour personne.
ORDRE_HEURES = dom.heures_de_la_journee()


# --------------------------------------------------------------------------
# Petits fragments de mise en forme
# --------------------------------------------------------------------------

def _grille_heures(heures: set[int], *, symbole: str = "○") -> Brut:
    """Vingt-quatre cases, un rond aux heures d'administration.

    Le rond est vide : c'est l'infirmier qui le coche après avoir administré.
    Le logiciel dit *quand*, il ne dit jamais que c'est fait.
    """
    # Le service écrit « 24 h » pour minuit ; la grille imprimée va de 0 à 23.
    # Sans ce repli, la prise de minuit d'un ×4/j n'apparaîtrait nulle part.
    heures = {h % 24 for h in heures}
    cases = []
    for heure in ORDRE_HEURES:
        contenu = (
            f'<span style="font-size:19px;font-weight:700;line-height:1;'
            f'color:#14595c">{symbole}</span>'
            if heure in heures else ""
        )
        cases.append(
            '<div style="display:flex;align-items:center;justify-content:center">'
            f"{contenu}</div>"
        )
    return Brut(
        '<div style="position:absolute;inset:0;display:grid;'
        'grid-template-columns:repeat(24,1fr)">' + "".join(cases) + "</div>"
    )


def _grille_vitesses(par_heure: dict[int, float]) -> Brut:
    """Vingt-quatre cases, la vitesse écrite aux heures où elle est réglée.

    Un rond dit « donner à cette heure-ci » ; un nombre dit « la pompe est à
    tant ». La vitesse d'ouverture s'écrit à 8 h, et chaque changement de la
    journée à son heure : « 25 » à 8 h, « 15 » à 16 h se relit d'un coup d'œil,
    là où la colonne dose ne pouvait montrer qu'un seul chiffre.
    """
    cases = []
    for heure in ORDRE_HEURES:
        vitesse = par_heure.get(heure % 24)
        contenu = (
            '<span style="font-size:9px;font-weight:700;line-height:1;'
            f'color:#14595c">{html.escape(_nombre(vitesse))}</span>'
            if vitesse is not None else ""
        )
        cases.append(
            '<div style="display:flex;align-items:center;justify-content:center">'
            f"{contenu}</div>"
        )
    return Brut(
        '<div style="position:absolute;inset:0;display:grid;'
        'grid-template-columns:repeat(24,1fr)">' + "".join(cases) + "</div>"
    )


def _cellules_valeurs(
    valeurs: list[str], colonnes: int, bornes: set[int] | None = None
) -> Brut:
    """Une valeur par créneau, chaque case portant son propre filet.

    Les traits étaient dessinés par un dégradé de fond régulier, ce qui
    supposait des colonnes toutes de la même largeur. Depuis que chaque jour
    prend autant de colonnes qu'il a de bilans, les séparateurs de jour ne
    tombent plus à intervalle fixe : ce sont les cases elles-mêmes qui les
    portent, à `bornes` — un trait fin entre deux créneaux d'un même jour, un
    trait épais quand le jour change.

    Une valeur longue — « 184 (32) » pour une créatinine et sa clairance —
    passe en plus petit plutôt que d'être coupée : une clairance tronquée se
    lit comme un autre nombre.
    """
    bornes = bornes or set()
    cases = []
    for i in range(colonnes):
        texte = html.escape(valeurs[i]) if i < len(valeurs) and valeurs[i] else ""
        # Une valeur longue passe en plus petit plutôt que d'être coupée :
        # « 184 (41) » pour une créatinine et sa clairance, « 2,05/0,62/0,71 »
        # pour trois ions lus ensemble. Un chiffre tronqué se lit comme un
        # autre chiffre, ce qui est pire que de le lire en petit.
        taille = 6 if len(texte) > 10 else 7 if len(texte) > 6 else 8
        if i == 0:
            filet = ""
        elif i in bornes:
            filet = "border-left:1.5px solid #16201f;"
        else:
            filet = "border-left:1px solid #c3cfce;"
        cases.append(
            f'<div style="{filet}display:flex;align-items:center;'
            f'justify-content:center;font-size:{taille}px;line-height:1;'
            'overflow:hidden">'
            f"{texte}</div>"
        )
    return Brut(
        '<div style="position:absolute;inset:0;display:grid;'
        f'grid-template-columns:repeat({colonnes},1fr)">' + "".join(cases) + "</div>"
    )


def _ligne_vide(numero: str = "") -> dict:
    return {"numero": numero, "jour": "", "produit": "", "dose": "", "grille": Brut("")}


#: Couleur du compteur le dernier jour prévu d'une cure, et au-delà : c'est ce
#: jour-là qu'il faut se demander si on arrête.
COULEUR_FIN_DE_CURE = "#c0392b"


def _compteur(texte: str, *, alerte: bool = False) -> Brut | str:
    """« J4 » ou « J4/7 » devant le nom du traitement : combien de jours il a
    reçus (demande du service, 29 septembre). Le même compte que l'écran
    Visite. En rouge le dernier jour prévu et au-delà."""
    if not texte:
        return ""
    couleur = COULEUR_FIN_DE_CURE if alerte else "#5e6d6c"
    return Brut(
        f'<span style="flex:none;margin-right:5px;font-size:9px;font-weight:700;'
        f'color:{couleur};white-space:nowrap">{html.escape(texte)}</span>'
    )


def _compteur_ligne(ligne: dict, date_jour: str) -> Brut | str:
    if not ligne.get("date_debut"):
        return ""
    etiquette = dom.etiquette_jour(ligne, date_jour)
    texte = (f"J{etiquette.jour}/{etiquette.duree_prevue}" if etiquette.duree_prevue
             else f"J{max(etiquette.jour, 1)}")
    return _compteur(texte, alerte=etiquette.dernier_jour or etiquette.echue)


def _nombre(valeur) -> str:
    if valeur is None:
        return ""
    if isinstance(valeur, float):
        texte = f"{valeur:.2f}".rstrip("0").rstrip(".")
    else:
        texte = str(valeur)
    return texte.replace(".", ",")


# --------------------------------------------------------------------------
# Les blocs
# --------------------------------------------------------------------------

def _lignes_dispositifs_pse(dossier) -> list[dict]:
    """Les dispositifs qui coulent, reportés dans le bloc P.S.E.

    Ils sont déjà cochés dans les abords, avec leur compteur de jours : c'est
    la lecture clinique. Mais la vitesse qui les fait couler est aussi une
    consigne infirmière, au même titre qu'une noradrénaline prescrite en
    ligne — elle doit donc être là où les seringues électriques se règlent,
    pas seulement dans la case des dispositifs.

    La sédation était le seul cas, et cette fonction ne connaissait qu'elle.
    Une péridurale thoracique coule exactement pareil et l'anesthésique local
    n'apparaissait nulle part sur la pancarte (demande du service,
    8 septembre) : c'est le fichier des types qui déclare maintenant lesquels
    y vont, avec `pse`.
    """
    lignes = []
    for etat in dossier.etats_dispositifs:
        if not etat.en_place:
            continue
        config = listes.TYPES_DISPOSITIF.get(etat.type, {})
        if not config.get("pse"):
            continue
        details = etat.details or {}
        # Le site n'est pas répété ici : il est déjà sur le bandeau des abords,
        # en haut de la même page, pour le même dispositif. L'écrire deux fois
        # faisait passer la ligne sur deux hauteurs et cassait la grille des
        # seringues — la ligne P.S.E. répond à « qu'est-ce qui coule, à quel
        # débit », le bandeau répond à « où ».
        produit = details.get("molecules") or config.get("libelle", etat.type)
        suffixe = config.get("suffixe_pse") or config.get("libelle", "").lower()
        # Ce qui coule en continu s'écrit heure par heure, comme une seringue
        # prescrite : une sédation qu'on allège et une péridurale qu'on
        # descend se relisent de la même façon.
        par_heure = dossier.vitesses.get(etat.id) or {}
        lignes.append({
            "numero": str(len(lignes) + 1),
            "jour": _compteur(f"J{etat.jour}") if etat.jour else "",
            "produit": Brut(
                f'{html.escape(produit)} <span style="font-size:7.5px;color:#5e6d6c">'
                f"— {html.escape(suffixe)}</span>"
            ),
            "dose": f"{_nombre(details['vitesse'])} cc/h" if details.get("vitesse") else "",
            "grille": _grille_vitesses(par_heure) if par_heure else Brut(""),
        })
    return lignes


#: Le nom court de chaque voie, écrit entre parenthèses derrière un traitement
#: rangé dans les lignes libres d'un autre bloc.
VOIE_COURTE = {
    "ENTREES": "Entrée", "PSE": "PSE", "IV": "IV", "SC": "SC", "PO": "PO",
    "AEROSOL": "Aérosol", "KINE": "Kiné", "SOINS": "Soins locaux",
}
#: La couleur vive de cette mention : elle doit sauter aux yeux, parce que
#: c'est elle — et non le titre du bloc — qui dit par où passe le produit.
COULEUR_VOIE_EMPRUNTEE = "#e8590c"

#: Où ranger un traitement en trop, dans l'ordre. D'abord les blocs à prises
#: horaires qui restent souvent vides — un rond reste un rond sous « S/C » —,
#: les blocs qui coulent (Entrées, P.S.E.) en dernier : leurs cases portent un
#: débit, et un rond d'antibiotique au milieu des vitesses se lirait mal.
#: Pour ce qui coule, l'ordre inverse : une seringue en trop va d'abord là où
#: les cases portent déjà des débits.
HOTES_PRISES = ("SC", "AEROSOL", "KINE", "SOINS", "PO", "IV", "ENTREES", "PSE")
HOTES_DEBITS = ("ENTREES", "PSE", "SC", "AEROSOL", "KINE", "SOINS", "PO", "IV")


def _ligne_rendue(dossier, voie: str, ligne: dict, avant, *, emprunt: bool) -> dict:
    """Une ligne de traitement telle qu'elle s'imprime : produit, dose, grille."""
    arretee = ligne["statut"] != "active"
    heures = () if arretee else dom.horaires_pour_rythme(
        ligne.get("rythme"), ligne.get("horaires_override")
    )
    produit = ligne.get("produit") or ""
    if voie == "ENTREES":
        # Le sous-type — « perfusion », « nutrition parentérale » — ne
        # s'accole plus au produit : il alourdissait la ligne sans rien dire
        # que le nom du produit ne dise déjà (demande du service, 15
        # septembre). Les additifs, eux, restent : ils disent ce qu'on a mis
        # dans le flacon (demande du service, 8 septembre).
        if ligne.get("additifs"):
            produit = f"{produit} {ligne['additifs']}"
    texte = html.escape(produit)
    if arretee:
        texte = (
            '<span class="arretee" style="text-decoration:line-through;'
            f'color:#6d7c7b">{texte}</span>'
            '<span style="font-size:8px;color:#a33b2a;margin-left:5px">ARRÊTÉ</span>'
        )
    if emprunt:
        # Rangé sous le titre d'un autre bloc : la voie s'écrit en couleur
        # vive, sans quoi un IV sous « S/C » serait lu comme sous-cutané
        # (demande du service, 29 septembre).
        texte += (f' <b style="color:{COULEUR_VOIE_EMPRUNTEE};white-space:nowrap">'
                  f"({html.escape(VOIE_COURTE.get(voie, voie))})</b>")
    # Le jour de l'admission, une prise tombée avant l'arrivée se décide
    # ligne par ligne (option D) : la feuille écrit la décision — ou qu'il
    # en manque une — et porte la première dose à son heure.
    ajoutees: set[int] = set()
    note = ""
    if not arretee and ligne["id"] in dossier.premieres_prises:
        decision = dossier.premieres_prises[ligne["id"]]
        if decision and decision["choix"] == dom.PREMIERE_DONNER and decision["heure"] is not None:
            ajoutees.add(decision["heure"])
        couleur = "#a33b2a" if decision is None else "#14595c"
        note = (f'<span style="font-size:8px;font-weight:700;color:{couleur};margin-left:5px;'
                f'white-space:nowrap">{html.escape(dom.texte_premiere_prise(decision))}</span>')
        texte += note
    # Ce qui coule porte sa vitesse dans les cases, ce qui se donne à heure
    # fixe porte un rond : deux consignes différentes, deux écritures.
    par_heure = {} if arretee else (dossier.vitesses.get(ligne["id"]) or {})
    return {
        "jour": _compteur_ligne(ligne, dossier.date_jour),
        # Du texte simple quand il n'y a rien à mettre en forme : le gabarit
        # l'échappe lui-même. Sinon un seul <span> : la case est une boîte
        # flexible, qui mangerait l'espace entre le nom et la voie.
        "produit": Brut(f"<span>{texte}</span>") if (arretee or emprunt or note) else produit,
        "dose": _dose(ligne),
        "grille": _grille_vitesses(par_heure) if par_heure
                  else _grille_heures({h for h in heures if h % 24 not in avant} | ajoutees),
    }


def _lignes_prescription(dossier) -> dict:
    """Une ligne par prescription active, un rond par prise.

    Les trente lignes de la feuille sont **partagées entre les blocs**
    (demande du service, 29 septembre). Chaque bloc se remplit d'abord avec
    ses propres traitements ; ce qui dépasse — le onzième IV d'un choc
    septique — va dans les lignes restées libres d'un autre bloc, avec sa
    voie écrite entre parenthèses en couleur vive. Avant, ce traitement
    n'était **pas imprimé du tout**, et seul un avertissement en bas de page
    le disait. Ne reste en débordement que ce qui dépasse les trente lignes.
    """
    par_voie = dossier.lignes_par_voie
    debordements: list[str] = []

    # La sédation posée comme dispositif occupe une ligne du bloc P.S.E. avant
    # les lignes prescrites — elle vient du dossier, pas d'une prescription.
    lignes_synthetiques = {"PSE": _lignes_dispositifs_pse(dossier)}

    # Le jour de l'admission, rien avant l'arrivée : une prise de 8 h sur la
    # feuille d'un patient arrivé à 18 h serait cochée « non donnée » ou,
    # pire, donnée deux fois (demande du service, 27 septembre).
    avant = dom.heures_avant_admission(dossier.admission)

    # 1. Chaque bloc avec ses propres lignes. Les lignes arrêtées ce jour-là
    #    restent imprimées, barrées : une ligne qui disparaît sans trace,
    #    c'est une administration poursuivie par habitude.
    rendues: dict[str, list] = {}
    en_trop: list[tuple[str, dict]] = []
    for voie, (nom_liste, nb_lignes) in LIGNES_PAR_VOIE.items():
        bloc = list(lignes_synthetiques.get(voie, []))[:nb_lignes]
        for ligne in par_voie.get(voie, []):
            if len(bloc) < nb_lignes:
                bloc.append(_ligne_rendue(dossier, voie, ligne, avant, emprunt=False))
            else:
                en_trop.append((voie, ligne))
        rendues[nom_liste] = bloc

    # 2. Ce qui dépasse va dans les lignes libres des autres blocs, dans
    #    l'ordre de HOTES_PRISES (HOTES_DEBITS pour ce qui coule).
    for voie, ligne in en_trop:
        ordre = HOTES_DEBITS if voie in ("PSE", "ENTREES") else HOTES_PRISES
        hote = next(
            (LIGNES_PAR_VOIE[v][0] for v in ordre
             if v != voie and len(rendues[LIGNES_PAR_VOIE[v][0]]) < LIGNES_PAR_VOIE[v][1]),
            None,
        )
        if hote is None:
            debordements.append(voie)
            continue
        rendues[hote].append(_ligne_rendue(dossier, voie, ligne, avant, emprunt=True))

    blocs: dict[str, list] = {}
    taux_remplissage: dict[str, float] = {}
    for voie, (nom_liste, nb_lignes) in LIGNES_PAR_VOIE.items():
        bloc = rendues[nom_liste]
        # Plus de la moitié des lignes prévues sont vides : un texte plus
        # grand se lit mieux depuis le pied du lit.
        taux_remplissage[nom_liste] = len(bloc) / nb_lignes if nb_lignes else 1.0
        for rang, ligne in enumerate(bloc):
            ligne.setdefault("numero", str(rang + 1))
            ligne["numero"] = str(rang + 1)
        while len(bloc) < nb_lignes:
            bloc.append(_ligne_vide(str(len(bloc) + 1)))
        blocs[nom_liste] = bloc

    messages = []
    for voie in dict.fromkeys(debordements):
        n = debordements.count(voie)
        messages.append(f"{listes.VOIES[voie]['titre']} : {n} ligne(s) de plus que la feuille")
    return {"blocs": blocs, "debordements": messages, "taux_remplissage": taux_remplissage}


def _dose(ligne: dict) -> str:
    """Ce que le médecin a saisi, restitué tel quel — jamais recalculé.

    Une vitesse de seringue électrique prime sur tout le reste : c'est le
    seul nombre qu'un infirmier règle sur la pompe. Sinon, le nombre de
    comprimés ou d'ampoules par prise s'affiche à côté du dosage — le mot
    suit la voie (comprimé en PO, ampoule ailleurs) — parce qu'un dosage en
    milligrammes ne dit pas combien de boîtes ouvrir.
    """
    if ligne.get("vitesse"):
        # Une seringue électrique écrit son débit heure par heure dans la
        # grille : la colonne dose ne le répète pas, elle ne porte que la
        # dilution — ce qu'il y a dans la seringue (demande du service,
        # 15 septembre).
        return str(ligne["dilution"]) if ligne.get("dilution") else ""

    morceaux = []
    if ligne.get("dose"):
        dose = _nombre(ligne["dose"]) + (f" {ligne['unite']}" if ligne.get("unite") else "")
        # « 1 g × 3 » plutôt que « 1 g » : la dose d'une prise ne dit pas la
        # dose de la journée, et c'est celle-là qu'on relit pour juger d'une
        # posologie (demande du service, 8 septembre). Une prise unique ne
        # gagne rien à porter un « × 1 » ; un jour sur deux non plus.
        prises = dom.nb_prises_par_jour(ligne.get("rythme"))
        if prises >= 2 and float(prises).is_integer():
            dose += f" × {int(prises)}"
        morceaux.append(dose)
    if ligne.get("nb_ampoules"):
        mot = "cp" if ligne.get("voie") == "PO" else "amp"
        morceaux.append(f"{_nombre(ligne['nb_ampoules'])} {mot}")
    if ligne.get("volume_24h"):
        morceaux.append(f"{_nombre(ligne['volume_24h'])} mL")
    if ligne.get("dilution") and not morceaux:
        morceaux.append(str(ligne["dilution"]))
    return " · ".join(morceaux)


#: Abréviations des bilans sur la grille du recto : la place y est comptée, et
#: le service les lit ainsi (« GDS », « Rthorax », « Hémoc », « PCT »…). Un code
#: absent garde son libellé complet.
_ABREGE_BILAN = {
    "gds": "GDS",
    "rx_thorax": "Rthorax",
    "hemoculture": "Hémoc",
    "procalcitonine": "PCT",
    "ionogramme": "Iono",
    "creatinine": "Créat",
    "uree": "Urée",
    "bilan_hepatique": "BH",
    "tp_inr": "TP/INR",
    "echo_tdm": "Écho/TDM",
    "bilan_complet": "Bilan complet",
    "acsos": "ACSOS",
}


def _abrege_bilan(code: str) -> str:
    return _ABREGE_BILAN.get(
        code, listes.libelle(listes.EXAMENS_A_DEMANDER, code, code)
    )


def _bande_bilans(dossier) -> Brut:
    """Les bilans demandés, écrits à leur heure sur la grille du recto.

    Une seule bande de 24 h : à chaque heure prélevée, un carré à cocher et,
    juste à côté sur fond blanc, le nom du bilan — on lit sur la grille même ce
    qui est demandé, sans colonne de nom à gauche (demande du service, 12
    septembre). Le panel de 8 h vit dans « Bilan du jour » ; ici on porte les
    prélèvements des autres heures (lactate de contrôle, CRP du soir, Rx…).
    """
    demandes = dossier.pancarte["bilans_demandes"]
    avant = dom.heures_avant_admission(dossier.admission)
    heure_defaut = int(config.HEURE_PRELEVEMENT_DEFAUT.split(":")[0])
    par_heure: dict[int, list[str]] = {}
    for demande in demandes:
        heure = demande.get("heure_prelevement") or config.HEURE_PRELEVEMENT_DEFAUT
        try:
            h = int(str(heure).split(":")[0]) % 24
        except (ValueError, TypeError):
            h = heure_defaut
        if h == heure_defaut:
            continue  # le prélèvement de 8 h est déjà dans « Bilan du jour »
        if h in avant:
            continue  # avant l'arrivée du patient
        libelle = _abrege_bilan(demande["examen_code"])
        par_heure.setdefault(h, []).append(libelle)
    if not par_heure:
        return Brut("")
    total = len(ORDRE_HEURES)
    blocs = []
    for h in sorted(par_heure, key=ORDRE_HEURES.index):
        col = ORDRE_HEURES.index(h)
        a_droite = col >= total * 2 / 3   # près du bord : l'étiquette part à gauche
        cote = (f"right:{(total - col) / total * 100:.4f}%" if a_droite
                else f"left:{col / total * 100:.4f}%")
        sens = "row-reverse" if a_droite else "row"
        aligne = "flex-end" if a_droite else "flex-start"
        etiquettes = "".join(
            '<span style="background:#fff;box-shadow:0 0 0 1px #fff;font-size:9.5px;'
            'font-weight:700;line-height:1.15;color:#33403f;padding:0 3px;'
            f'white-space:nowrap">{html.escape(l)}</span>'
            for l in par_heure[h]
        )
        blocs.append(
            f'<div style="position:absolute;top:2px;bottom:2px;{cote};display:flex;'
            f'flex-direction:{sens};align-items:flex-start;gap:3px">'
            '<span style="font-size:13px;font-weight:700;line-height:1;'
            'color:#14595c">◻</span>'
            f'<span style="display:flex;flex-direction:column;gap:1px;'
            f'align-items:{aligne}">{etiquettes}</span></div>'
        )
    return Brut('<div style="position:absolute;inset:0">' + "".join(blocs) + "</div>")


#: Largeur des colonnes à gauche de la grille horaire, en pixels, telle que la
#: maquette la dessine : n° + médicament + dose au recto, libellé au verso.
LARGEUR_LIBELLES_RECTO = 22 + 252 + 90
LARGEUR_LIBELLES_VERSO = 186


def _bande_admission(dossier, largeur_libelles: int) -> Brut:
    """La bande « ADMISSION » posée sur la grille horaire du premier jour.

    Un trait rouge vertical à l'heure exacte d'arrivée, le mot ADMISSION et
    l'heure écrits le long du trait en haut de la grille, et les heures
    d'avant hachurées : on voit d'un coup d'œil que la journée de ce patient
    commence à 18 h, pas à 8 h (demande du service, 27 septembre).
    """
    if not dossier.admission:
        return Brut("")
    heure, minute = dossier.admission
    rang = ORDRE_HEURES.index(heure) + minute / 60
    fraction = rang / len(ORDRE_HEURES)
    position = f"calc({largeur_libelles}px + (100% - {largeur_libelles}px) * {fraction:.5f})"
    hachures = (
        f'<div style="position:absolute;top:0;bottom:0;left:{largeur_libelles}px;'
        f'width:calc((100% - {largeur_libelles}px) * {fraction:.5f});'
        'background:repeating-linear-gradient(135deg,rgba(110,124,123,.16) 0 2px,'
        'transparent 2px 7px)"></div>'
        if rang > 0 else ""
    )
    cote_etiquette = ("margin-left:-1px;transform:translateX(-100%) rotate(180deg);"
                      if rang >= 1 else "margin-left:1px;transform:rotate(180deg);")
    return Brut(
        '<div style="position:absolute;inset:0;pointer-events:none;z-index:2">'
        f"{hachures}"
        f'<div style="position:absolute;top:0;bottom:0;left:{position};'
        'width:0;border-left:2.5px solid #a33b2a"></div>'
        # L'étiquette part sous la ligne des heures : l'heure de la colonne
        # reste lisible au-dessus d'elle. Elle se pose du côté hachuré, où
        # rien ne s'écrit : du côté de l'arrivée, elle couvrait les vitesses
        # de la première heure — « 100 » cc/h se lisait « 00 » (exemple
        # d'admission à 18 h, 1er octobre). Une admission à 8 h, sans heure
        # hachurée, la garde à droite du trait.
        f'<div style="position:absolute;top:28px;left:{position};'
        f'{cote_etiquette}'
        'background:#a33b2a;color:#fff;font-size:9px;font-weight:700;'
        'letter-spacing:.12em;padding:4px 1px;writing-mode:vertical-rl;'
        'white-space:nowrap;line-height:1">'
        f"ADMISSION {heure:02d}h{minute:02d}</div>"
        "</div>"
    )


def _repartition_biologie(dossier, date_jour: str, source: str) -> list[dict]:
    """Comment les douze colonnes du récapitulatif se partagent les jours.

    Douze colonnes, toujours : la page est imprimée, elle ne s'élargit pas.
    Quatre restent au jour en cours, vides — la garde y écrit ses bilans de la
    nuit. Les huit autres vont aux jours passés, **chacun prenant autant de
    colonnes qu'il a réellement de prélèvements** (demande du service,
    8 septembre).

    Avant, chaque jour prenait quatre colonnes qu'il ait eu un bilan ou
    quatre : deux jours suffisaient à remplir la page, et un patient prélevé
    une fois par jour perdait six colonnes sur huit en cases vides. En
    remontant plus loin quand les jours récents sont maigres, la feuille montre
    une semaine de cinétique au lieu de deux jours — et une cinétique de
    créatinine sur une semaine, c'est ce qui fait voir une insuffisance rénale
    qui s'installe.

    Un jour qui ne tient pas en entier n'est pas montré du tout : une date
    au-dessus d'une partie seulement de ses prélèvements se lirait comme le
    jour complet.

    Un jour sans aucun prélèvement ne prend aucune colonne : il n'aurait rien
    à y écrire, et sa place sert à montrer un jour plus ancien qui, lui, a des
    valeurs. Si le séjour est trop court pour remplir les huit, les colonnes
    qui restent sont laissées libres devant les autres, en papier réglé.
    """
    aujourdhui = parse_date(date_jour)
    admission = parse_date((dossier.sejour or {}).get("date_admission")) or aujourdhui
    restant = NB_COLONNES_BIOLOGIE - COLONNES_JOUR_EN_COURS

    passes: list[dict] = []
    for recul in range(1, JOURS_REMONTEE_MAXIMALE + 1):
        if restant <= 0:
            break
        jour = aujourdhui - timedelta(days=recul)
        if jour < admission:
            break
        nombre = _nb_prelevements_du_jour(dossier, jour.isoformat(), source)
        if nombre == 0:
            continue
        if nombre > restant:
            # Un jour s'imprime en entier ou pas du tout. Coupé, il perdait ses
            # derniers prélèvements sans rien dire, sous une date qui laissait
            # croire qu'il n'y en avait pas eu d'autre ce jour-là (démonstration
            # du 29 septembre : le gaz de 22 h du jour d'admission avait
            # disparu). Les colonnes restantes vont au jour en cours.
            break
        passes.append({"jour": jour.isoformat(), "colonnes": nombre,
                       "en_cours": False})
        restant -= nombre

    repartition = list(reversed(passes))          # du plus ancien au plus récent
    # Ce qui reste — séjour trop court, ou pas encore de bilan — va au jour en
    # cours, qui est le seul à avoir de vraies raisons d'avoir des cases
    # libres : la garde y écrit ses bilans de la nuit. Il n'y a donc aucune
    # colonne anonyme sur la feuille. Un bloc sans date entre le 07 et le 08 se
    # lisait comme un jour manquant, ce qui est exactement ce qu'il ne fallait
    # pas laisser croire.
    repartition.append({"jour": date_jour,
                        "colonnes": COLONNES_JOUR_EN_COURS + max(restant, 0),
                        "en_cours": True})
    return repartition


def _bornes_de_jour(repartition: list[dict]) -> set[int]:
    """Les colonnes qui ouvrent un jour : c'est là que le trait épais tombe."""
    bornes, position = set(), 0
    for groupe in repartition:
        bornes.add(position)
        position += groupe["colonnes"]
    return bornes


def _nb_prelevements_du_jour(dossier, jour: str, source: str) -> int:
    """Combien de fois ce tableau-là a quelque chose à écrire, ce jour-là.

    Compté **par source**, et c'est tout le point. En comptant les bilans et
    les gaz du sang ensemble, un jour à deux bilans et deux gaz recevait
    quatre colonnes dans le récapitulatif de chimie, qui n'en remplissait que
    deux : la troisième restait vide au milieu d'un jour, pendant qu'un autre
    jour, faute de place, n'était pas montré du tout.
    """
    lignes = dossier.resultats if source == "bilan" else dossier.gaz_du_sang
    return len({
        l["date_heure"] for l in lignes
        if (l["date_heure"] or "").startswith(jour)
    })


def _entetes_jours(repartition: list[dict]) -> list[dict]:
    """Les colonnes de jours, larges de ce que leur jour a de prélèvements.

    Un jour n'a plus ses quatre créneaux numérotés quoi qu'il arrive : il en a
    autant qu'il a de bilans, et ils ne sont numérotés que s'il y en a
    plusieurs — un « 1 » solitaire au-dessus d'une seule valeur n'apprend rien.
    Le jour en cours garde ses quatre créneaux numérotés : il est manuscrit
    d'un bout à l'autre, et les quatre disent justement combien de bilans y
    tiennent.
    """
    entetes = []
    for groupe in repartition:
        colonnes = groupe["colonnes"]
        # Le groupe sans date est du papier réglé : le numéroter promettrait
        # des créneaux d'un jour qui n'existe pas.
        numerote = groupe["en_cours"] or (colonnes > 1 and groupe["jour"])
        entetes.append({
            "libelle": format_date_fr(groupe["jour"])[:5] if groupe["jour"] else "",
            "poids": str(colonnes),
            "slots": [str(i + 1) for i in range(colonnes)] if numerote
                     else [""] * colonnes,
        })
    return entetes


def _valeurs_biologie(
    dossier, repartition: list[dict], lignes_spec: list[tuple], source: str,
) -> list[dict]:
    """Une ligne par paramètre, ses valeurs rangées par jour et par créneau.

    Le jour en cours porte les bilans **déjà saisis dans le logiciel**, puis des
    cases libres pour ceux que la garde écrira à la main pendant la nuit. Avant,
    ce jour était laissé entièrement vide et un bilan entré le matin même
    n'apparaissait que sur la pancarte du lendemain — le service imprimait alors
    une feuille sans ses propres résultats du jour (demande du service,
    11 septembre). Ce qui a été saisi s'imprime ; la place restante reste
    réglée pour la suite.

    `lignes_spec` : (code, libellé) ou (codes, libellé) — une ligne peut
    combiner plusieurs paramètres (« TP / INR », « Ca²⁺ / Mg²⁺ / Phosphore »),
    affichés côte à côte dans la même case, séparés par « / » (remarque du
    service, 6 septembre : une ligne par paramètre isolé prenait trop de place
    pour des valeurs toujours lues ensemble).
    """
    bornes = _bornes_de_jour(repartition)
    lignes = []
    for codes, libelle in lignes_spec:
        if isinstance(codes, str):
            codes = (codes,)
        cellules_par_code = []
        for code in codes:
            cellules: list[str] = []
            for groupe in repartition:
                if groupe["jour"] is None:
                    cellules.extend([""] * groupe["colonnes"])
                else:
                    # Le jour en cours passe par le même chemin : ses bilans
                    # déjà saisis remplissent les premières cases, et
                    # `_creneaux_du_jour` complète en blanc jusqu'au nombre de
                    # colonnes — la place que la garde remplit à la main.
                    cellules.extend(_creneaux_du_jour(
                        dossier, groupe["jour"], code, source, groupe["colonnes"]
                    ))
            cellules_par_code.append(cellules)
        cellules_combinees = [
            "/".join(v for v in valeurs_du_creneau if v)
            for valeurs_du_creneau in zip(*cellules_par_code)
        ]
        lignes.append({
            "libelle": libelle,
            "valeurs": _cellules_valeurs(
                cellules_combinees, NB_COLONNES_BIOLOGIE, bornes
            ),
        })
    return lignes


def _creneaux_du_jour(
    dossier, jour: str, code: str, source: str, colonnes: int
) -> list[str]:
    """Les valeurs d'un paramètre un jour donné, dans l'ordre des heures."""
    if source == "bilan":
        lignes = [
            l for l in dossier.resultats
            if l["analyte"] == code and (l["date_heure"] or "").startswith(jour)
        ]
        if code == "creat":
            # La clairance suit la créatinine entre parenthèses (demande du
            # service, 8 septembre) : c'est elle qui dit si le rein décroche,
            # et une créatinine à 120 ne veut pas dire la même chose chez un
            # homme de 40 ans de 90 kg et chez une femme de 80 ans de 45.
            # Calculée, jamais saisie — et rien affiché quand il manque le
            # poids, l'âge ou le sexe.
            valeurs = [_creatinine_avec_clairance(dossier, l) for l in lignes]
        else:
            valeurs = [_nombre(l["valeur_num"]) for l in lignes]
    else:
        lignes = [
            g for g in dossier.gaz_du_sang
            if (g["date_heure"] or "").startswith(jour)
        ]
        if code == "mode_ventilatoire":
            # Le mode est enregistré sous son code : la feuille imprime le
            # sigle que le service emploie, pas « vs_ai ». Sous oxygène, le
            # débit le suit — « Masque 6L » : un masque ne se lit pas sans lui
            # (démonstration du 30 septembre).
            valeurs = [_mode_et_debit(g) for g in lignes]
        else:
            # Un paramètre qui n'a pas de sens pour ce mode-là n'est pas
            # imprimé même s'il traîne en base : une PEP sous air ambiant
            # viendrait forcément d'une saisie antérieure au filtrage.
            valeurs = [_nombre(listes.parametre_ventilatoire(g, code)) for g in lignes]
    valeurs = [v for v in valeurs if v]
    return (valeurs + [""] * colonnes)[:colonnes]


def _mode_et_debit(gaz: dict) -> str:
    mode = listes.libelle_mode_court(gaz.get("mode_ventilatoire"))
    debit = listes.parametre_ventilatoire(gaz, "debit_o2")
    if debit and "fio2" not in listes.parametres_du_mode(gaz.get("mode_ventilatoire")):
        return f"{mode} {_nombre(debit)}L"
    return mode


def _creatinine_avec_clairance(dossier, ligne: dict) -> str:
    """« 184 (32) » — la créatinine, puis sa clairance de Cockcroft-Gault.

    La clairance reste une grandeur physiologique : le logiciel ne déduit
    jamais de posologie de ce chiffre (SPEC §3.1). Il l'écrit parce que le
    recalculer de tête à chaque bilan est exactement l'arithmétique qu'on finit
    par ne plus faire.
    """
    texte = _nombre(ligne["valeur_num"])
    if not texte:
        return ""
    sejour = dossier.sejour or {}
    clairance = calculs.clairance_cockcroft_gault(
        creatinine_umol_l=ligne["valeur_num"],
        poids_kg=sejour.get("poids_kg"),
        age_ans=age_ans(sejour.get("date_naissance"), dossier.date_jour),
        sexe=sejour.get("sexe"),
    )
    if not clairance.disponible:
        return texte
    return f"{texte} ({_nombre(round(clairance.valeur))})"


def _rapport_pf(dossier, repartition: list[dict]) -> Brut:
    """Le rapport PaO₂/FiO₂, recalculé pour chaque gaz du sang.

    C'est le seul chiffre de la feuille qui n'est ni saisi ni recopié : il se
    déduit de deux valeurs déjà là, et le recalculer à la main à chaque gaz du
    sang est exactement le genre d'arithmétique qu'on finit par ne plus faire.

    Il n'est écrit que là où les deux ingrédients existent : une case vide dit
    « pas de gaz du sang », jamais « rapport normal ».
    La FiO₂ est celle de la ligne FiO₂ juste au-dessus, lue par la même règle :
    pas de rapport sans la FiO₂ imprimée qui permet de le vérifier.
    """
    cellules: list[str] = []
    for groupe in repartition:
        colonnes = groupe["colonnes"]
        if groupe["en_cours"] or groupe["jour"] is None:
            cellules.extend([""] * colonnes)     # le jour en cours reste à la garde
            continue
        valeurs = []
        for gaz in dossier.gaz_du_sang:
            if not (gaz["date_heure"] or "").startswith(groupe["jour"]):
                continue
            rapport = calculs.rapport_pao2_fio2(gaz.get("pao2"), listes.fio2_du_gaz(gaz))
            if rapport.disponible:
                valeurs.append(_nombre(rapport.valeur))
        cellules.extend((valeurs + [""] * colonnes)[:colonnes])
    return _cellules_valeurs(
        cellules, NB_COLONNES_BIOLOGIE, _bornes_de_jour(repartition)
    )


def _heure_transfusion(t: dict) -> str:
    return (t.get("date_heure") or "")[:16]


def _ligne_transfusions(dossier, repartition: list[dict]) -> dict | None:
    """La ligne « Transfusion » du récapitulatif, juste sous l'Hb et l'Ht.

    Une flèche « 2 CGR ➜ » posée entre la dernière Hb d'avant la transfusion
    et la première d'après : le médecin compare les deux sans chercher la date
    dans l'évolution (demande du service, 27 septembre). Seul ce qui est
    réellement passé au patient s'écrit — une réserve prête n'a rien changé à
    l'Hb. Rien à placer dans les jours affichés : pas de ligne du tout.
    """
    faites = [
        t for t in dossier.transfusions
        if (t.get("statut") or "Transfusé").strip() == "Transfusé"
        and _heure_transfusion(t)
    ]
    groupes = [g for g in repartition if g["jour"]]
    if not faites or not groupes:
        return None
    heures_hb = sorted(
        l["date_heure"][:16] for l in dossier.resultats
        if l["analyte"] == "hb" and l.get("valeur_num") is not None
        and l.get("date_heure")
    )
    par_borne: dict[int, dict[str, float]] = {}
    for t in faites:
        instant = _heure_transfusion(t)
        jour = instant[:10]
        if jour < groupes[0]["jour"]:
            continue                      # trop ancienne pour la feuille
        borne, position = None, 0
        for groupe in repartition:
            if groupe["jour"] and jour < groupe["jour"]:
                borne = position          # jour sans bilan : avant ce groupe
                break
            if groupe["jour"] == jour:
                avant = sum(1 for h in heures_hb if h.startswith(jour) and h <= instant)
                borne = position + min(avant, groupe["colonnes"])
                break
            position += groupe["colonnes"]
        if borne is None:
            continue
        try:
            poches = float(t.get("nb_poches") or 0)
        except (TypeError, ValueError):
            poches = 0
        produit = _abrege_produit_sanguin(t.get("produit"))
        cumul = par_borne.setdefault(borne, {})
        cumul[produit] = cumul.get(produit, 0) + poches
    if not par_borne:
        return None
    fond = _cellules_valeurs([], NB_COLONNES_BIOLOGIE, _bornes_de_jour(repartition)).html
    fleches = []
    for borne, produits in sorted(par_borne.items()):
        texte = " + ".join(
            f"{int(n) if float(n).is_integer() else _nombre(n)} {produit}"
            if n else produit
            for produit, n in produits.items()
        )
        # La flèche finit sur la frontière : ce qui est à sa gauche est l'Hb
        # d'avant, ce qui est à sa droite l'Hb d'après.
        if borne == 0:
            cote = "left:0"
        else:
            cote = f"right:{(NB_COLONNES_BIOLOGIE - borne) / NB_COLONNES_BIOLOGIE * 100:.4f}%"
        # Jamais plus large que les colonnes à sa gauche : « 4 CGR + 4 PFC +
        # 1 CUP » posé après la première colonne débordait sur le libellé
        # « Transfusion » (démonstration du 29 septembre). Trop long, il
        # revient à la ligne dans la hauteur de la case.
        largeur = max(borne, 1) / NB_COLONNES_BIOLOGIE * 100
        fleches.append(
            f'<div style="position:absolute;top:1px;bottom:1px;{cote};display:flex;'
            f'align-items:center;max-width:{largeur:.4f}%;box-sizing:border-box;'
            'background:#f6efda;border:1px solid #b9922e;border-radius:2px;'
            'padding:0 2px;font-size:7.5px;font-weight:700;color:#8c3a2b;'
            f'white-space:normal;text-align:right;line-height:1">'
            f'{html.escape(texte)} ➜</div>'
        )
    return {
        "libelle": "Transfusion",
        "valeurs": Brut(fond + "".join(fleches)),
    }


def _codes_des_lignes(*sections) -> set[str]:
    codes: set[str] = set()
    for section in sections:
        for code, _libelle in section:
            codes.update((code,) if isinstance(code, str) else code)
    return codes


#: Combien de lignes le report automatique prend au plus dans « Autres bilans
#: / examens » : le reste du cadre reste réglé pour l'écriture à la main. Des
#: lignes de 18 px, pour que les cinq tiennent dans les 94 px du cadre — à
#: 21 px, la cinquième était coupée (démonstration du 29 septembre).
LIGNES_AUTRES_BILANS = 5


def _autres_bilans(dossier, repartition: list[dict], deja_imprimes: set[str]) -> Brut:
    """Les bilans faits qui n'ont pas de ligne fixe — calcium, magnésium,
    phosphore, troponine… — reportés dans « Autres bilans / examens ».

    Ils ne se font pas tous les jours : une ligne fixe restait vide cinq jours
    sur six (demande du service, 27 septembre). Une ligne par jour de
    prélèvement affiché, la dernière valeur du jour pour chaque bilan.
    """
    jours = [g["jour"] for g in repartition if g["jour"]]
    par_jour: dict[str, dict[str, float]] = {}
    for l in dossier.resultats:
        jour = (l.get("date_heure") or "")[:10]
        code = l["analyte"]
        if (jour not in jours or code in deja_imprimes or l.get("valeur_num") is None
                or analytes.analyte(code).calcule):
            continue
        par_jour.setdefault(jour, {})[code] = l["valeur_num"]
    lignes = []
    for jour in sorted(par_jour)[-LIGNES_AUTRES_BILANS:]:
        valeurs = " · ".join(
            f"{analytes.analyte(code).libelle} {_nombre(v)}"
            for code, v in par_jour[jour].items()
        )
        lignes.append(
            '<div style="font-size:9px;line-height:17px;height:18px;padding:0 6px;'
            'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
            f"<b>{html.escape(format_date_fr(jour)[:5])}</b> : {html.escape(valeurs)}</div>"
        )
    return Brut("".join(lignes))


def _texte_abrege_dispositif(etat) -> str:
    """La forme compacte d'un dispositif pour la ligne « Abords » imprimée.

    Les écrans du logiciel gardent le libellé complet (`etat.texte`) — c'est
    seulement sur le papier, où la ligne est haute de deux centimètres, que la
    place manque. Les abréviations viennent d'un fichier
    (`referentiels/feuille_abreviations.json`), pas du code : le service peut
    en changer sans reprogrammer.
    """
    abrev_types = referentiels.charger("feuille_abreviations", "types")
    abrev_sites = referentiels.charger("feuille_abreviations", "sites")
    nom = abrev_types.get(etat.type, listes.libelle_dispositif(etat.type))
    config = listes.TYPES_DISPOSITIF.get(etat.type, {})
    if etat.en_place and etat.rang > 1 and config.get("en_cours_repete"):
        # « Réintubé », pas « Intubé » : après une extubation accidentelle,
        # c'est la première chose que la garde doit savoir du tube en place.
        nom = config["en_cours_repete"]
    site = abrev_sites.get(etat.site, etat.site) if etat.site else None
    details = etat.details or {}

    parametres: list[str] = []
    if etat.type == "intubation":
        if details.get("taille_sonde"):
            parametres.append(_nombre(details["taille_sonde"]))
        if details.get("reperage_cm"):
            parametres.append(f"{_nombre(details['reperage_cm'])}cm")
    elif etat.type == "tracheotomie" and details.get("taille_sonde"):
        parametres.append(f"n°{_nombre(details['taille_sonde'])}")
    elif etat.type == "sng" and details.get("fixation_cm"):
        if site:
            parametres.append(site)
        parametres.append(f"{_nombre(details['fixation_cm'])}cm")
    elif etat.type == "kt_central" and details.get("nb_voies"):
        if site:
            parametres.append(site)
        parametres.append(f"{_nombre(details['nb_voies'])} voies")
    elif site:
        parametres.append(site)

    texte = nom
    if parametres:
        texte += f" ({', '.join(parametres)})"
    if etat.jour:
        texte += f" J{etat.jour}"
    return texte


def _lignes_atcd(dossier) -> list[str]:
    """Un antécédent par ligne — pas une phrase à reparser, une liste à lire
    d'un coup d'œil. « Inconnu » et « sans antécédent connu » s'affichent
    identiquement à la garde — le tiret qui les distingue reste en base
    (SPEC §4.2 bis), pas sur une feuille que l'infirmier n'a pas à
    interpréter."""
    if not dossier.antecedents:
        return ["Non renseignés" if dossier.etat_antecedents == "non_renseigne" else "Aucun connu"]
    lignes = []
    for a in dossier.antecedents:
        texte = a["libelle"]
        details = []
        if a.get("quantification_valeur") is not None:
            details.append(f"{_nombre(a['quantification_valeur'])} "
                           f"{a.get('quantification_unite') or ''}".strip())
        if a.get("precision"):
            # « Diabète (sous insuline) » : le commentaire qualifie l'antécédent
            # (demande du service, 29 septembre).
            details.append(a["precision"].strip())
        if details:
            texte += f" ({', '.join(details)})"
        lignes.append(texte)
    return lignes


def _circonstances_texte(dossier) -> str | None:
    """Le mécanisme, en toutes lettres — absent si non traumatique ou si
    jamais renseigné (rien à afficher plutôt qu'une ligne vide)."""
    sejour = dossier.sejour
    if not sejour.get("traumatique") or not sejour.get("mecanisme"):
        return None
    if sejour["mecanisme"] == "non_renseigne":
        return None
    texte = listes.libelle(listes.MECANISMES, sejour["mecanisme"])
    if sejour.get("mecanisme_detail"):
        texte += f" — {sejour['mecanisme_detail']}"
    return texte


def _transport_texte(dossier) -> str:
    sejour = dossier.sejour
    libelle = listes.libelle(listes.PROVENANCES, sejour.get("provenance_type"), "Non renseignée")
    if sejour.get("provenance_detail"):
        libelle += f" ({sejour['provenance_detail']})"
    if sejour.get("est_readmission"):
        libelle += " — réadmission"
    return libelle


def _lignes_motif(dossier) -> list[str]:
    """Reprend le motif d'admission saisi une fois sur l'onglet Identité —
    l'interne n'a plus à le retranscrire à la main sur la feuille. Une
    région ou un motif associé par ligne, jamais recomposés en une seule
    phrase à virgules."""
    sejour = dossier.sejour
    if sejour.get("traumatique"):
        lignes = [
            listes.libelle(listes.REGIONS_TRAUMATIQUES, r["region"])
            + (f" : {r['precision']}" if r.get("precision") else "")
            for r in dossier.regions_traumatiques
        ] or ["Régions non précisées"]
        lignes += [
            listes.libelle_motif(m["code"]) for m in dossier.motifs if not m["principal"]
        ]
        return lignes
    principal = next((m for m in dossier.motifs if m["principal"]), None)
    lignes = [listes.libelle_motif(principal["code"])] if principal else []
    lignes += [listes.libelle_motif(m["code"]) for m in dossier.motifs if not m["principal"]]
    return lignes or ["Non renseigné"]


def _motif_transport_atcd(dossier) -> Brut:
    """Antécédents, circonstances, transport puis motif — un élément par
    ligne, comme demandé par le service (remarque du 6 septembre) : une
    phrase à tirets se relit mal au pied du lit, une liste se relit d'un
    coup d'œil."""
    sejour = dossier.sejour

    def bloc(titre: str, lignes: list[str]) -> str:
        corps = "".join(f"<div>{html.escape(l)}</div>" for l in lignes)
        return f'<div style="margin-bottom:2px"><b>{html.escape(titre)} :</b>{corps}</div>'

    def ligne(titre: str, valeur: str) -> str:
        return f'<div style="margin-bottom:2px"><b>{html.escape(titre)} :</b> {html.escape(valeur)}</div>'

    # Les antécédents sur une ligne, séparés par « / » — « Diabète (sous
    # insuline) / HTA / BPCO » se lit d'un trait, une liste verticale prenait
    # toute la case (demande du service, 29 septembre).
    corps = ligne("Antécédents", " / ".join(_lignes_atcd(dossier)))
    circonstances = _circonstances_texte(dossier)
    if circonstances:
        corps += ligne("Circonstances", circonstances)
    corps += ligne("Transport", _transport_texte(dossier))
    # Sous le transport, parce que c'est le même moment : ce que valait le
    # patient en arrivant. À J3 sous midazolam, personne ne sait plus s'il est
    # arrivé à 15 ou à 6, et c'est un facteur pronostique majeur du
    # traumatisme crânien (demande du service, 8 septembre).
    if sejour.get("glasgow_initial") is not None:
        corps += ligne("Glasgow initial", str(int(sejour["glasgow_initial"])))
    corps += bloc("Motif", _lignes_motif(dossier))
    ttt = sejour.get("traitement_habituel")
    if ttt:
        corps += ligne("Ttt habituel", ttt)
    return Brut(f'<div style="font-size:11px;line-height:1.4;overflow:hidden">{corps}</div>')


#: Combien d'avis la feuille imprime au plus. Le bloc partage sa hauteur avec
#: la conduite à tenir, qui reste manuscrite : au-delà, ce sont les plus
#: récents qui comptent pour la visite du jour.
LIGNES_AVIS = 6


def _avis_specialises(dossier) -> Brut:
    """« Avis CCVT (09/09) : Rsdt X : Pas d'indication chirurgicale ».

    Un avis n'annule jamais le précédent, même de la même spécialité : c'est la
    suite des avis qui raconte l'évolution d'une décision chirurgicale, et le
    second ne se comprend souvent qu'à la lumière du premier. Ils s'impriment
    donc tous, dans l'ordre où ils ont été donnés.

    Le bloc garde des lignes vides sous les avis : la conduite à tenir s'écrit
    à la main au même endroit, à la visite.
    """
    lignes = [dom_avis.ligne_avis(a) for a in dossier.avis][-LIGNES_AVIS:]
    if not lignes:
        return Brut("")
    # Un avis long revient à la ligne au lieu de filer hors du cadre : sur une
    # feuille imprimée, un texte coupé au bord n'est pas « un peu tronqué »,
    # il est perdu — et un avis chirurgical se lit en entier ou pas du tout
    # (demande du service, 11 septembre). `overflow-wrap:anywhere` casse aussi
    # un mot ou une référence trop longue plutôt que de déborder.
    #
    # En surbrillance sobre : un fond crème pâle et une police un peu plus
    # grande, parce qu'un avis pèse sur la conduite et se cherche du regard
    # (demande du service, 12 septembre). Sobre — pas un surligneur fluo qui
    # traverse la photocopie : une bande légère, lisible aussi en noir et blanc.
    corps = "".join(
        '<div style="font-size:10.5px;line-height:1.4;padding:2px 5px;'
        'border-bottom:1px solid #d3dcdb;background:#f6efda;'
        'border-left:2px solid #b9922e;white-space:normal;'
        'overflow-wrap:anywhere">'
        f"{html.escape(l)}</div>"
        for l in lignes
    )
    return Brut(corps)


def _abrege_produit_sanguin(produit: str | None) -> str:
    """« CGR (culot globulaire) » → « CGR » : la feuille écrit court."""
    return (produit or "").split(" (")[0].strip() or "?"


def _transfusions_par_date(dossier) -> list[str]:
    """Les transfusions faites, une ligne par date, produits regroupés.

    « 15/09 : 4 CGR + 5 PFC » : plusieurs poches d'un même jour se comptent
    ensemble par produit (demande du service, 15 septembre). Les réserves
    encore en attente — envoyée, prête — n'y figurent pas : seul ce qui est
    réellement passé au patient est reporté dans l'évolution.
    """
    par_date: dict[str, dict[str, float]] = {}
    for t in dossier.transfusions:
        statut = (t.get("statut") or "").strip()
        if statut and statut != "Transfusé":
            continue  # réserve encore en attente, pas encore transfusée
        jour = (t.get("date_heure") or "")[:10]
        if not jour:
            continue
        produit = _abrege_produit_sanguin(t.get("produit"))
        try:
            poches = float(t.get("nb_poches") or 0)
        except (TypeError, ValueError):
            poches = 0
        produits = par_date.setdefault(jour, {})
        produits[produit] = produits.get(produit, 0) + poches
    lignes = []
    for jour in sorted(par_date):
        morceaux = [
            f"{int(n) if float(n).is_integer() else _nombre(n)} {produit}"
            for produit, n in par_date[jour].items() if n
        ]
        if morceaux:
            lignes.append(f"{format_date_fr(jour)[:5]} : " + " + ".join(morceaux))
    return lignes


def _transfusions_box(dossier) -> Brut:
    """Le report des transfusions, épinglé au bas de la case « Évolution ».

    La case reste une zone d'écriture manuscrite ; ce report se pose sous les
    lignes, à part, pour que la date d'une transfusion se retrouve à la visite
    sans relire tout le dossier.
    """
    lignes = _transfusions_par_date(dossier)
    if not lignes:
        return Brut("")
    corps = "".join(
        f'<div style="font-size:9.5px;line-height:1.4">{html.escape(l)}</div>'
        for l in lignes
    )
    return Brut(
        '<div style="flex:none;border-top:1px solid #a9b6b5;padding:2px 5px;'
        'background:#f6efda">'
        '<div style="font-size:8px;font-weight:700;letter-spacing:.08em;'
        'text-transform:uppercase;color:#8a6d1f">Transfusions</div>'
        f"{corps}</div>"
    )


#: Combien de cures terminées la case garde au plus : les plus récentes.
LIGNES_CURES = 4


def _cures_box(dossier) -> Brut:
    """Les cures terminées, au bas de la case « Évolution », juste au-dessus
    des transfusions : « 10 J Imipénème (19/09 → 28/09) » (demande du service,
    29 septembre).

    Arrêtée, une cure quitte la grille du prescrit — et avec elle le compteur
    qui disait combien de jours elle avait duré. Or c'est la question qu'on se
    pose à chaque nouvelle infection : qu'a-t-il déjà reçu, et combien de
    temps ?
    """
    cures = dossier.cures_terminees[-LIGNES_CURES:]
    if not cures:
        return Brut("")
    corps = "".join(
        '<div style="font-size:9.5px;line-height:1.4">'
        f'<b>{c.jours} J</b> {html.escape(c.produit)} '
        f'<span style="color:#5e6d6c">({format_date_fr(c.debut)[:5]} → '
        f"{format_date_fr(c.fin)[:5]})</span></div>"
        for c in cures
    )
    return Brut(
        '<div style="flex:none;border-top:1px solid #a9b6b5;padding:2px 5px;'
        'background:#e8eef6">'
        '<div style="font-size:8px;font-weight:700;letter-spacing:.08em;'
        'text-transform:uppercase;color:#1749a8">Cures terminées</div>'
        f"{corps}</div>"
    )


def _escarres_box(dossier) -> Brut:
    """Les escarres, en rouge pastel, sur la première ligne de la case
    « Évolution » (demande du service, 29 septembre).

    Une escarre engage les soins de chaque garde — retournements, pansement,
    matelas : elle se lit en tête de case, d'un coup d'œil, pas au détour du
    texte d'évolution. Le compteur de jours part de la date du constat.
    """
    if not dossier.escarres:
        return Brut("")
    morceaux = []
    for e in dossier.escarres:
        texte = e["localisation"]
        if e.get("grade"):
            texte += f" stade {e['grade']}"
        constat = parse_date(e.get("date_constat"))
        jour = parse_date(dossier.date_jour)
        if constat and jour:
            texte += f" (J{(jour - constat).days + 1})"
        morceaux.append(html.escape(texte))
    return Brut(
        '<div style="flex:none;min-height:20px;box-sizing:border-box;padding:2px 6px;'
        'background:#f8dcd7;border-bottom:1px solid #e3a99f;font-size:10.5px;'
        'line-height:1.35;color:#8c2f22;overflow-wrap:anywhere">'
        '<b style="letter-spacing:.04em">Escarre'
        f'{"s" if len(morceaux) > 1 else ""} :</b> ' + " · ".join(morceaux) + "</div>"
    )


def _abords(dossier) -> list[dict]:
    """Les dispositifs en place, cochés, avec leur compteur de jours.

    Le compteur est calculé, jamais recopié : c'est la seule ligne de la
    feuille qu'un interne ne peut pas se tromper en reportant.

    Un dispositif retiré s'écrit sous son nom d'après — « Extubé J2 »,
    « Redon retiré J3 » — et non plus sous celui de la pose, qui laissait lire
    « Intubé J2 » grisé pour un patient extubé depuis deux jours. La sédation
    arrêtée s'écrit « J2 d'AS », en gras : c'est elle qu'on suit à la visite
    (demande du service, 29 septembre). Une intubation restée ouverte sous une
    trachéotomie est marquée en rouge, avec le rappel de la retirer.
    """
    etats = dom_dispositifs.etats_affiches(list(dossier.etats_dispositifs))
    a_retirer = dom_dispositifs.intubation_a_retirer(etats)
    lignes = []
    for etat in etats:
        if etat.en_place:
            texte = f"☑ {_texte_abrege_dispositif(etat)}"
            style = "font-weight:600;color:#16201f"
            if a_retirer is not None and etat.id == a_retirer.id:
                texte += " ⚠ à retirer (trachéo)"
                style = f"font-weight:700;color:{COULEUR_FIN_DE_CURE}"
        elif etat.type == "sedation":
            texte = f"☐ {etat.texte.split(' (')[0]}"
            style = "font-weight:700;color:#16201f"
        else:
            config = listes.TYPES_DISPOSITIF.get(etat.type, {})
            texte = f"☐ {config.get('apres', etat.type)} J{etat.jour}"
            style = "color:#6d7c7b"
        lignes.append({"texte": texte, "style": style})
    if not lignes:
        lignes.append({"texte": "☐ Aucun dispositif enregistré",
                       "style": "color:#6d7c7b"})
    return lignes


#: Coché d'office sur la feuille : au bilan de 8 h on prélève le panel complet
#: la plupart du temps, autant que la case parte cochée (demande du service,
#: 12 septembre). Les autres examens se cochent d'après la saisie.
COCHES_PAR_DEFAUT = {"bilan_complet"}


def _examens_demain(dossier) -> list[dict]:
    """Les cases du « Bilan du jour », cochées d'après la saisie — et « Bilan
    complet » cochée d'office, parce que c'est le prélèvement de 8 h."""
    demandes = {
        d["examen_code"]
        for d in dossier.pancarte_demain["bilans_demandes"]
    }
    lignes = []
    for codes, libelle in referentiels.charger("feuille_lignes", "examens_demain"):
        coche = bool(set(codes) & demandes) or bool(set(codes) & COCHES_PAR_DEFAUT)
        lignes.append({
            "case": "☑" if coche else "☐",
            "libelle": libelle,
            "style": "font-weight:700;color:#14595c" if coche else "",
        })
    return lignes


def _microbiologie(dossier) -> list[dict]:
    """« Bilans infectieux » : une ligne par type de prélèvement, avec sa
    cinétique — « 07/09 : 210 → 08/09 : 185 → 10/09 : 56 ».

    Le bloc listait les six derniers résultats tous types confondus, du plus
    récent au plus ancien. Deux hémocultures et une CRP suffisaient à faire
    disparaître l'ECBU de la veille, et la cinétique d'une CRP ne se lisait
    nulle part — alors que c'est elle, plus que sa valeur du jour, qui dit si
    l'antibiothérapie marche (demande du service, 8 septembre).

    Chaque ligne existe même vide : une ligne « PL » sans rien en face se lit
    « pas de ponction lombaire », ce qui est une information ; une ligne
    absente ne se lit pas du tout.
    """
    lignes = []
    for code, libelle, source in referentiels.charger("feuille_bilan_infectieux"):
        if source == "analyte":
            points = _cinetique_analyte(dossier, code)
        else:
            points = _cinetique_prelevement(dossier, code)
        lignes.append({
            "prelevement": libelle,
            "resultat": " → ".join(points[-LIMITE_CINETIQUE:]),
        })
    return lignes


#: Combien de résultats une ligne du bilan infectieux montre au plus. Au-delà,
#: ce sont les plus récents qui restent : une CRP d'il y a douze jours
#: n'éclaire plus l'antibiothérapie d'aujourd'hui, et la ligne déborderait.
LIMITE_CINETIQUE = 6


def _cinetique_analyte(dossier, code: str) -> list[str]:
    lignes = sorted(
        (l for l in dossier.resultats
         if l["analyte"] == code and l.get("valeur_num") is not None),
        key=lambda l: l["date_heure"] or "",
    )
    return [
        f"{format_date_fr(l['date_heure'])[:5]} : {_nombre(l['valeur_num'])}"
        for l in lignes
    ]


def _cinetique_prelevement(dossier, code: str) -> list[str]:
    lignes = sorted(
        (m for m in dossier.microbiologie if m["type_prelevement"] == code),
        key=lambda m: m["date_prelevement"] or "",
    )
    points = []
    for ligne in lignes:
        resultat = listes.libelle(listes.RESULTATS_MICROBIO, ligne["resultat"])
        if ligne["resultat"] == "positif" and ligne.get("germe"):
            resultat = ligne["germe"]
        points.append(f"{format_date_fr(ligne['date_prelevement'])[:5]} : {resultat}")
    return points


def _avec_date(libelle: str, date_heure: str) -> str:
    return f"{libelle} ({format_date_fr(date_heure)[:5]})"


# --------------------------------------------------------------------------
# Assemblage
# --------------------------------------------------------------------------

#: L'emplacement du logo, aux dimensions du cadre de l'en-tête (88 × 60 px).
_CADRE_LOGO = "width:110px;height:76px;flex:none"


def _cadre_logo() -> str:
    """Le cadre du logo : l'image de l'hôpital si elle a été déposée sur le
    poste, sinon le cadre pointillé qui montre où la déposer.

    On embarque l'image dans la page en base64 : la feuille est un seul fichier
    HTML qu'on imprime ou qu'on ouvre ailleurs, et un `<img src=fichier>` s'y
    afficherait cassé une fois le fichier parti. Lecture d'un fichier local,
    pas de la base : la règle R3 interdit à la couche rendu de requêter le
    dossier, pas de lire l'image que l'installateur a posée.

    Deux endroits, dans l'ordre : le dossier des données du poste
    (`config.RACINE`), pour qu'un service dépose SON logo, puis le dossier du
    programme (`config.RACINE_PROGRAMME`), qui porte le logo livré par défaut
    avec le logiciel. Le premier trouvé gagne : un logo propre au poste
    l'emporte sur le logo livré."""
    for racine in (config.RACINE, config.RACINE_PROGRAMME):
        for nom in config.NOMS_LOGO:
            try:
                donnees = (racine / nom).read_bytes()
            except OSError:
                continue
            mime = "image/png" if nom.endswith(".png") else "image/jpeg"
            b64 = base64.b64encode(donnees).decode("ascii")
            return (
                f'<div style="{_CADRE_LOGO};display:flex;align-items:center;'
                f'justify-content:center">'
                f'<img src="data:{mime};base64,{b64}" alt="Logo de l\'hôpital" '
                f'style="max-width:110px;max-height:76px;object-fit:contain"></div>'
            )
    # Aucune image : on garde le cadre pointillé, qui dit exactement où elle va.
    return (
        f'<div style="{_CADRE_LOGO};border:1px dashed #8a9998;display:flex;'
        'align-items:center;justify-content:center;text-align:center;'
        'font-family:ui-monospace,Menlo,monospace;font-size:9px;color:#6d7c7b;'
        'letter-spacing:.06em;line-height:1.3">LOGO<br>HÔPITAL</div>'
    )


def _logo() -> Brut:
    """Le logo, et sous lui le nom du responsable du service (config.NOM_
    RESPONSABLE) s'il est renseigné — vide, rien ne s'imprime."""
    nom = (getattr(config, "NOM_RESPONSABLE", "") or "").strip()
    sous_titre = (
        f'<div style="width:110px;text-align:center;font-size:10px;font-weight:600;'
        f'font-style:italic;color:#14595c;line-height:1.2;margin-top:2px;'
        f'overflow:hidden">{html.escape(nom)}</div>'
        if nom else ""
    )
    return Brut(
        '<div style="flex:none;display:flex;flex-direction:column;'
        f'align-items:center">{_cadre_logo()}{sous_titre}</div>'
    )


def contexte(dossier) -> dict:
    """Les valeurs à poser dans la maquette, à partir du dossier rassemblé.

    `dossier` est un `services.feuille_dossier.DossierFeuille` : tout est déjà
    lu. Ce module ne rouvre pas la base — c'est la règle R3.
    """
    sejour = dossier.sejour
    date_jour = dossier.date_jour

    prescrit = _lignes_prescription(dossier)
    # Deux tableaux, deux répartitions : le récapitulatif de chimie compte ses
    # bilans, le tableau des gaz du sang compte ses gaz. Une répartition
    # commune donnait à l'un des colonnes que l'autre remplissait.
    repartition = _repartition_biologie(dossier, date_jour, "bilan")
    repartition_gaz = _repartition_biologie(dossier, date_jour, "gaz")
    lignes_ref = referentiels.charger("feuille_lignes")

    ideal = calculs.poids_ideal_devine(
        taille_cm=sejour.get("taille_cm"), sexe=sejour.get("sexe")
    )
    allergies = dossier.allergies

    ctx = {
        # En-tête
        "logo": _logo(),
        "date_fr": format_date_fr(date_jour),
        "lit": sejour.get("lit_admission") or "",
        "jour_hosp": f"J{jour_hospitalisation(sejour['date_admission'], date_jour)}",
        "dossier": sejour.get("matricule") or "",
        "groupe_sanguin": sejour.get("groupe_sanguin") or "",
        "nom_patient": sejour.get("nom_affichage") or "",
        "age": _age(sejour, date_jour),
        "poids_ideal": f"{_nombre(ideal.valeur)} kg" if ideal.disponible else "",
        # Le mot « ALLERGIE » est écrit en toutes lettres : c'est la ligne
        # qu'un relecteur pressé doit voir sans la chercher.
        "allergies": (" · ".join(a["libelle"] for a in allergies)
                      if allergies else "ALLERGIE : non renseignée"),
        "scores": dossier.scores,
        "motifTransportAtcd": _motif_transport_atcd(dossier),
        "avisRows": _avis_specialises(dossier),
        "cures": _cures_box(dossier),
        "transfusions": _transfusions_box(dossier),
        "escarres": _escarres_box(dossier),
        "abords": _abords(dossier),
        "hours": [str(h) for h in ORDRE_HEURES],
        # Prescription
        **prescrit["blocs"],
        "bilanPrescRows": [{"grille": _bande_bilans(dossier)}],
        "bandeAdmission": _bande_admission(dossier, LARGEUR_LIBELLES_RECTO),
        "bandeAdmissionVerso": _bande_admission(dossier, LARGEUR_LIBELLES_VERSO),
        # Verso — surveillance laissée manuscrite
        "survRowsA": _lignes_manuscrites(lignes_ref["surveillance_a"]),
        "survRowsB": _lignes_manuscrites(lignes_ref["surveillance_b"]),
        "survRowsC": _lignes_manuscrites(lignes_ref["surveillance_c"]),
        "bilanRows": _lignes_sorties(dossier, lignes_ref["sorties_drains"]),
        # Verso — biologie reportée
        "days": _entetes_jours(repartition),
        "daysGaz": _entetes_jours(repartition_gaz),
        "bioHemato": _hemato_avec_transfusions(dossier, repartition, list(lignes_ref["hemato"])),
        "bioIono": _valeurs_biologie(dossier, repartition, list(lignes_ref["iono"]), "bilan"),
        "bioRenal": _valeurs_biologie(dossier, repartition, list(lignes_ref["renal"]), "bilan"),
        "bioHepat": _valeurs_biologie(dossier, repartition, list(lignes_ref["hepat"]), "bilan"),
        "bioAutres": _valeurs_biologie(dossier, repartition, list(lignes_ref["autres"]), "bilan"),
        "gdsGaz": _valeurs_biologie(dossier, repartition_gaz, list(lignes_ref["gaz"]), "gaz"),
        "pfRow": _rapport_pf(dossier, repartition_gaz),
        "gdsVent": _valeurs_biologie(dossier, repartition_gaz, list(lignes_ref["ventilation"]), "gaz"),
        "infRows": _microbiologie(dossier),
        "autresBilans": _autres_bilans(dossier, repartition, _codes_des_lignes(
            *(lignes_ref[cle] for cle in ("hemato", "iono", "renal", "hepat", "autres")),
            [(code, "") for code, _l, source in referentiels.charger("feuille_bilan_infectieux")
             if source == "analyte"],
        )),
        "examensDemain": _examens_demain(dossier),
        "pied": _pied(prescrit["debordements"]),
        "styleDynamique": _style_remplissage(prescrit["taux_remplissage"]),
    }
    return ctx


def _hemato_avec_transfusions(dossier, repartition, lignes_spec) -> list[dict]:
    """Les lignes d'hémato, et la ligne des transfusions glissée sous l'Ht
    (ou sous l'Hb) — là où l'œil compare l'avant et l'après."""
    lignes = _valeurs_biologie(dossier, repartition, lignes_spec, "bilan")
    transfusions = _ligne_transfusions(dossier, repartition)
    if transfusions:
        libelles = [l["libelle"] for l in lignes]
        rang = next((i + 1 for i in reversed(range(len(libelles)))
                     if libelles[i] in ("Hb", "Ht")), 0)
        lignes.insert(rang, transfusions)
    return lignes


_SLUGS_BLOCS = {
    "entRows": "ent", "pseRows": "pse", "ivRows": "iv", "scRows": "sc",
    "poRows": "po", "aeroRows": "aero", "kineRows": "kine", "soinsRows": "soins",
}
# (taux de remplissage maximal, taille de police) — la première ligne qui
# s'applique gagne. Un bloc largement vide n'a aucune raison de garder la
# petite taille prévue pour un bloc plein : la place est là, autant s'en servir.
_PALIERS_REMPLISSAGE = ((0.34, 15), (0.6, 13))
#: Taille de base des lignes de traitement, alignee sur le style en ligne de
#: la maquette. Un bloc a moitie vide grossit au-dela (paliers ci-dessus).
_TAILLE_DEFAUT = 11
#: Taille maximale du texte de la colonne dose, même dans un bloc peu rempli.
TAILLE_DOSE_MAX = 13


def _style_remplissage(taux_remplissage: dict[str, float]) -> Brut:
    """Agrandit le texte des blocs dont la moitié des lignes ou plus restent
    vides — lisible depuis le pied du lit, sans rien déborder de la page."""
    regles = []
    for nom_liste, taux in taux_remplissage.items():
        slug = _SLUGS_BLOCS.get(nom_liste)
        if not slug:
            continue
        taille = next((v for seuil, v in _PALIERS_REMPLISSAGE if taux <= seuil), _TAILLE_DEFAUT)
        if taille != _TAILLE_DEFAUT:
            # !important : la maquette porte une taille en ligne sur chaque
            # cellule, et un style en ligne l'emporte sur une regle de classe
            # sans cette marque — l'agrandissement des blocs vides resterait
            # sans effet.
            # La colonne dose est étroite (90 px) : au-delà de 13 px, une
            # dilution « 8 mg/50 mL » passait à la ligne et se faisait couper.
            regles.append(
                f".txt-produit-{slug}{{font-size:{taille}px !important}}"
                f".txt-dose-{slug}{{font-size:{min(taille, TAILLE_DOSE_MAX)}px !important}}"
            )
    return Brut("".join(regles))


def _lignes_sorties(dossier, codes) -> list[dict]:
    """Les lignes de sorties, dont les emplacements de drains sont nommés.

    Un drain porte son nom sur la feuille : « Drain thoracique (droit) », pas
    « Drain 2 ». Sur du papier rempli à la main toutes les heures, l'infirmière
    n'a rien pour savoir lequel des trois emplacements est le thoracique et
    lequel est le redon de l'abdomen — et deux volumes intervertis, c'est une
    reprise chirurgicale décidée sur un chiffre qui n'est pas le bon.

    Les emplacements que les drains en place n'occupent pas gardent leur
    libellé générique : un drain posé après l'impression doit pouvoir
    s'écrire quelque part.

    Les valeurs, elles, restent manuscrites comme le reste de la surveillance
    horaire — le volume relevé dans l'évolution est celui des 24 h, pas celui
    de chaque heure, et l'imprimer ici le ferait lire pour autre chose.
    """
    drains = [
        etat for etat in dossier.etats_dispositifs
        if etat.en_place and listes.TYPES_DISPOSITIF.get(etat.type, {}).get("draine")
    ]
    lignes = []
    restants = list(drains)
    for code, libelle in codes:
        if code.startswith("drain_") and restants:
            etat = restants.pop(0)
            nom = listes.libelle_dispositif(etat.type)
            if etat.site:
                nom += f" ({etat.site.lower()})"
            libelle = f"{nom} (ml)"
        lignes.append({"libelle": libelle, "valeurs": Brut("")})
    return lignes


def _lignes_manuscrites(codes) -> list[dict]:
    """Des lignes que le logiciel étiquette mais ne remplit pas : les
    constantes horaires sont relevées au lit du malade, sur le papier."""
    return [{"libelle": libelle, "valeurs": Brut("")} for _code, libelle in codes]


def _age(sejour: dict, date_jour: str) -> str:
    age = age_ans(sejour.get("date_naissance"), date_jour)
    return f"{age} ans" if age is not None else ""


def _pied(debordements: list[str]) -> str:
    if debordements:
        return "⚠ " + " · ".join(debordements)
    return ""


def generer(dossier) -> str:
    """La feuille complète, prête à imprimer.

    Prend un `services.feuille_dossier.DossierFeuille`, jamais une base : ce
    module ne lit rien et ne décide rien de médical (règle R3). C'est
    l'appelant qui rassemble ; ici on ne fait que remplir la maquette.
    """
    gabarit = MODELE.read_text(encoding="utf-8")
    corps = rendre(gabarit, contexte(dossier))
    return _document(corps, dossier.date_jour)


def _document(corps: str, date_jour: str) -> str:
    """L'enveloppe imprimable : A3 paysage, une page par section.

    Pas de police téléchargée ni de script : la feuille doit s'imprimer d'un
    poste hors ligne, tout de suite, sans que rien ne manque au chargement.
    """
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>Feuille de réanimation — {html.escape(format_date_fr(date_jour))}</title>
<style>
  @page {{ size: A3 landscape; margin: 0; }}
  html, body {{ margin: 0; padding: 0; background: #fff; }}
  section.page {{ page-break-after: always; break-after: page; }}
  section.page:last-of-type {{ page-break-after: auto; break-after: auto; }}
  @media screen {{
    body {{ background: #e8ebe9; padding: 12px; }}
    section.page {{ width: 420mm; margin: 0 auto 12px; box-shadow: 0 2px 10px #0003; }}
  }}
</style></head><body>
{corps}
</body></html>"""
