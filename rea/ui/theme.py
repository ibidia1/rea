"""Habillage visuel commun (CSS injecté une fois par page).

Trois contraintes, dans cet ordre :

1. **Densité** — un écran de réanimation doit montrer beaucoup d'un coup.
   On préfère toujours élargir plutôt qu'allonger : le défilement fait
   perdre le fil, la largeur non.
2. **Contraste** — l'écran est lu debout, parfois de loin, dans une pièce
   éclairée.
3. **Les règles d'interface communes avec NéoParcours** (décision D48 de son
   dossier de construction, établie sur les normes d'affichage des valeurs
   critiques et de la fatigue d'alarme) :

   * fonds gris neutres, cartes blanches, UN accent bleu encre — pour les
     actions et ce que le logiciel calcule (compteurs, totaux) ;
   * le rouge réservé à l'alerte — allergie, valeur hors norme, décès — et
     jamais porté par la seule couleur : un mot ou un signe l'accompagne
     toujours (« haut », « bas », « Allergie : … ») ;
   * l'orange pour ce qui attend une action : échéance, tâche due, retrait
     d'un dispositif ;
   * le vert pour « rien à signaler » ;
   * tout le reste en gris : pas de couleur décorative. Les voies et les
     familles de dispositifs ne se reconnaissent plus à leur couleur mais à
     leur titre — huit couleurs pour huit voies noyaient l'alerte, la seule
     qui doive sauter aux yeux ;
   * IBM Plex Sans pour le texte, IBM Plex Mono à chasse fixe pour les
     chiffres qu'on compare en colonne (doses, valeurs, compteurs J) ;
   * pas d'emoji, pas de dégradé, pas d'animation en boucle.
"""

from __future__ import annotations

import html

import streamlit as st

from .. import listes

# ---- Palette (les valeurs de NéoParcours) -------------------------------
ALERTE = "#b8352b"      # hors norme, allergie, décès — toujours avec un texte
ATTENTION = "#8f5400"   # échéance, tâche due
ACCENT = "#2a5a8c"      # bleu encre : actions, valeurs calculées
OK = "#2f7f52"          # rien à signaler
NEUTRE = "#54534e"      # titres et textes secondaires
DISCRET = "#6c6b66"     # légendes, valeurs anciennes
BORDURE = "#e2e2de"
LIGNE = "#ececea"       # séparateurs à l'intérieur d'une carte
FOND_CARTE = "#ffffff"
FOND_RELEVE = "#efefec"
POLICE_CHIFFRES = "'IBM Plex Mono', ui-monospace, Consolas, monospace"

# Les anciens noms, gardés pour tous les écrans qui les emploient : ils
# désignent désormais un SENS et non plus une teinte. Le violet, qui ne
# portait aucun sens propre (« examens »), rejoint le gris.
ROUGE = ALERTE
ORANGE = ATTENTION
BLEU = ACCENT
VERT = OK
VIOLET = NEUTRE
GRIS = DISCRET

# Les voies d'administration ne portent plus de couleur. Elles en avaient
# huit — l'intraveineux en rouge, la couleur de l'alerte — et le panneau
# « Ajouter une ligne » les reportait, bouton par bouton, sur le sélecteur
# de voie… et, par fuite, sur TOUS les sélecteurs de l'application (les
# onglets de la Recherche se retrouvaient cerclés d'orange, de rouge et de
# violet). La voie se lit à son titre, en tête de bloc.
COULEUR_VOIE = {voie: NEUTRE for voie in listes.ORDRE_VOIES}

# Idem pour les familles de dispositifs : l'intubation n'est pas une alerte,
# c'est un état. Ce qui appelle une action (retirer la sonde d'intubation
# après la trachéotomie, un cathéter ancien) le dit en toutes lettres.
COULEUR_DISPOSITIF: dict[str, str] = {}

CSS = f"""
<style>
/* ---- Occuper la largeur, économiser la hauteur ---------------------- */
.block-container {{
    /* 2.6rem en haut : moins que le défaut, mais assez pour passer sous la
       barre d'outils fixe de Streamlit, qui masquerait le premier titre. */
    padding: 2.6rem 1.5rem 2rem 1.5rem !important;
    max-width: 100% !important;
}}

/* ---- La barre d'outils de Streamlit ----------------------------------
   On retire ses ACTIONS de droite (« Deploy », le menu ⋮), pour deux raisons :
   « Deploy » n'a aucun sens dans un service — le logiciel tourne déjà sur le
   PC de la réanimation — et elles occupent le coin en haut à droite,
   précisément là où se trouve notre accès Admin, qui passait dessous.

   Mais on NE cache PAS toute la barre d'outils : c'est elle qui, à gauche,
   porte la flèche pour rouvrir la barre latérale une fois repliée. La cacher,
   c'était la replier sans pouvoir la rouvrir — exactement le piège que le
   service a signalé (11 septembre). On vise donc « Deploy » et le menu ⋮
   nommément, et non leur conteneur. */
div[data-testid="stToolbarActions"],
div[data-testid="stAppDeployButton"],
div[data-testid="stMainMenu"],
[data-testid="stMainMenuButton"] {{ display: none !important; }}
/* Grille de 4 px : les écarts sont des multiples de 4. */
div[data-testid="stVerticalBlock"] {{ gap: 8px; }}
div[data-testid="stHorizontalBlock"] {{ gap: 12px; }}

/* ---- La poignée qui plie et déplie la barre latérale -----------------
   Elle existe déjà, mais Streamlit la dessine minuscule et pâle : le service
   ne la trouvait pas, et croyait la barre disparue. On la rend bien visible —
   entourée, plus grande — sans jamais la masquer, pour qu'on puisse toujours
   replier la barre et la rouvrir (demande du service, 11 septembre).

   La flèche qui rouvre la barre une fois repliée (en haut à gauche) reçoit le
   même traitement : c'est elle qu'on cherche quand l'écran paraît vide. */
button[data-testid="stSidebarCollapseButton"],
button[data-testid="stExpandSidebarButton"],
div[data-testid="stSidebarCollapsedControl"] button,
div[data-testid="collapsedControl"] button {{
    border: 1px solid {ACCENT} !important;
    border-radius: 8px !important;
    color: {ACCENT} !important;
    background: {FOND_CARTE} !important;
    width: 2rem !important; height: 2rem !important;
    opacity: 1 !important;
}}

/* ---- Échelle typographique -------------------------------------------
   Volontairement plus petite que le défaut de Streamlit : les cartes sont
   étroites (six par rangée), un texte trop grand les fait paraître pleines
   à craquer alors qu'elles portent trois informations. Graisse 600 au plus
   pour les titres : la hiérarchie vient de la taille et de l'espace, pas
   du noir. */
html, body, [class*="css"] {{ font-size: 15px; }}
h1 {{ font-size: 1.45rem !important; font-weight: 600 !important; margin-bottom: 4px !important;
     letter-spacing: -.005em; }}
h2 {{ font-size: 1.1rem !important; font-weight: 600 !important; margin: 4px 0 4px 0 !important; }}
h3, h4, h5 {{ font-size: .95rem !important; font-weight: 600 !important; margin: 4px 0 !important; }}
hr {{ margin: 8px 0 !important; border-color: {BORDURE} !important; }}
p, li, .stMarkdown {{ font-size: .86rem; }}
label, .stSelectbox label, .stTextInput label {{ font-size: .82rem !important; }}

/* Les chiffres qu'on compare d'une ligne à l'autre : chasse fixe, tous les
   chiffres de la même largeur, la virgule tombe toujours au même endroit. */
.rea-num, code {{ font-family: {POLICE_CHIFFRES}; font-variant-numeric: tabular-nums; }}

/* ---- Boutons compacts ------------------------------------------------ */
div[data-testid="stButton"] > button,
div[data-testid="stDownloadButton"] > button {{
    padding: 4px 12px; font-size: .84rem; border-radius: 6px; min-height: 0;
}}
/* Le fond blanc et le survol bleu, pour les boutons ordinaires SEULEMENT :
   un bouton principal a un texte blanc, sur fond blanc il disparaissait. */
div[data-testid="stButton"] > button:not([kind="primary"]):not([data-testid="stBaseButton-primary"]),
div[data-testid="stDownloadButton"] > button:not([kind="primary"]):not([data-testid="stBaseButton-primary"]) {{
    border: 1px solid {BORDURE}; background: {FOND_CARTE};
}}
div[data-testid="stButton"] > button:not([kind="primary"]):not([data-testid="stBaseButton-primary"]):hover,
div[data-testid="stDownloadButton"] > button:not([kind="primary"]):not([data-testid="stBaseButton-primary"]):hover {{
    border-color: {ACCENT}; color: {ACCENT};
}}
div[data-testid="stExpander"] details {{ border-radius: 8px; border-color: {BORDURE};
    background: {FOND_CARTE}; }}
div[data-testid="stExpander"] summary p {{ font-size: .86rem; }}

/* ---- Métriques : une carte blanche, le chiffre en chasse fixe -------- */
div[data-testid="stMetric"] {{
    background: {FOND_CARTE}; border: 1px solid {BORDURE}; border-radius: 8px;
    padding: 8px 12px;
}}
div[data-testid="stMetricLabel"] p {{ font-size: .72rem !important; color: {NEUTRE};
    font-weight: 500; }}
div[data-testid="stMetricValue"] {{ font-size: 1.15rem !important; font-weight: 500;
    font-family: {POLICE_CHIFFRES}; font-variant-numeric: tabular-nums; }}
div[data-testid="stMetricDelta"] {{ font-size: .74rem !important;
    font-family: {POLICE_CHIFFRES}; }}

/* ---- Cartes : blanches sur le fond gris, des bords nets -------------- */
div[data-testid="stVerticalBlockBorderWrapper"] {{
    border-radius: 8px !important; border-color: {BORDURE} !important;
}}
div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > div[data-testid="stVerticalBlock"]) {{
    background: {FOND_CARTE};
}}
div[data-testid="stVerticalBlockBorderWrapper"] > div > div[data-testid="stVerticalBlock"] {{
    padding: 4px 0;
}}

/* ---- Tuiles de lit --------------------------------------------------- */
.rea-lit {{ line-height: 1.3; }}
.rea-lit-num {{ font-size: .68rem; font-weight: 600; letter-spacing: .07em;
    text-transform: uppercase; color: {DISCRET}; }}
.rea-lit-nom {{ font-size: .92rem; font-weight: 600; margin: 4px 0 0 0;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.rea-lit-motif {{ font-size: .76rem; color: {NEUTRE}; margin-bottom: 4px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.rea-lit-libre {{ font-size: .84rem; color: {OK}; font-weight: 500; margin: 4px 0; }}

/* ---- Pastilles d'état ------------------------------------------------
   Rouge : alerte (allergie). Orange : une action attend. Bleu : ce que le
   logiciel compte. Gris : un état, sans plus — un dispositif en place. Le
   sens est toujours dans le texte de la pastille, la couleur ne fait que
   le souligner. */
.rea-chips {{ display: flex; flex-wrap: wrap; gap: 4px; margin: 0 0 8px 0; }}
.rea-chip {{
    display: inline-flex; align-items: center; padding: 0 8px; border-radius: 4px;
    font-size: .7rem; font-weight: 500; line-height: 1.7; border: 1px solid transparent;
    white-space: nowrap; max-width: 100%; overflow: hidden; text-overflow: ellipsis;
}}
.rea-chip.alerte    {{ background: rgba(184,53,43,.07); color: #9c2a21; border-color: rgba(184,53,43,.35);
    font-weight: 600; }}
.rea-chip.attention {{ background: rgba(208,138,26,.09); color: {ATTENTION}; border-color: rgba(176,111,8,.35); }}
.rea-chip.info      {{ background: rgba(42,90,140,.08); color: #234c76; border-color: rgba(42,90,140,.25); }}
.rea-chip.ok        {{ background: rgba(47,127,82,.08); color: #256541; border-color: rgba(47,127,82,.28); }}
.rea-chip.fort      {{ background: {FOND_CARTE}; color: #1c1c1a; border-color: rgba(28,28,26,.32);
    font-weight: 600; }}
.rea-chip.examen,
.rea-chip.neutre    {{ background: {FOND_CARTE}; color: {NEUTRE}; border-color: {BORDURE}; }}

/* Une valeur hors norme : la couleur ET le mot. */
.rea-hors {{ display: inline-block; margin-left: 4px; padding: 0 4px; border-radius: 3px;
    font-size: .68rem; font-weight: 600; letter-spacing: .04em; text-transform: uppercase;
    color: #9c2a21; background: rgba(184,53,43,.07); vertical-align: 1px;
    font-family: 'IBM Plex Sans', sans-serif; }}

/* ---- Blocs de section ----------------------------------------------- */
.rea-bloc {{
    border: 1px solid {BORDURE};
    border-radius: 8px; padding: 8px 12px; background: {FOND_CARTE}; margin-bottom: 8px;
}}
.rea-bloc-titre {{
    font-size: .66rem; font-weight: 600; letter-spacing: .08em;
    text-transform: uppercase; margin-bottom: 4px;
}}
.rea-bloc ul {{ margin: 0; padding-left: 1rem; }}
.rea-bloc li {{ font-size: .82rem; line-height: 1.55; }}
/* Variante « grand » — pour les trois blocs de tête de l'écran Identité, lus
   de loin et rarement plus de six lignes : la place est là (demande du
   service, 8 septembre). */
.rea-bloc.grand {{ padding: 12px 16px 8px 16px; }}
.rea-bloc.grand .rea-bloc-titre {{ font-size: .72rem; margin-bottom: 8px; }}
.rea-bloc.grand li {{ font-size: 1rem; line-height: 1.75; }}
.rea-bloc li.arretee, .rea-bloc li span.arretee, .arretee {{ text-decoration: line-through; color: {DISCRET}; }}
.rea-j {{ font-weight: 600; color: {ACCENT}; font-family: {POLICE_CHIFFRES};
    font-variant-numeric: tabular-nums; font-size: .92em; }}
/* Dernier jour d'une cure : une échéance, pas une alerte. */
.rea-fin {{ color: {ATTENTION}; font-weight: 600; }}

/* ---- Mode visite : lu debout, à un mètre de l'écran ------------------
   Le reste de l'application est lu assis, à cinquante centimètres, en train
   de saisir. La visite, c'est l'inverse : on ne tape rien, on lit un
   portable posé sur le chariot, et ce qu'on cherche est toujours la même
   chose — quel traitement, à quel jour, à quelle dose. D'où une échelle
   nettement plus grande et une seule colonne de valeurs alignées : l'œil
   descend, il ne balaie pas (demande du service, 9 septembre). */
.rea-v-bloc {{
    border: 1px solid {BORDURE};
    border-radius: 8px; background: {FOND_CARTE}; margin-bottom: 8px; overflow: hidden;
}}
.rea-v-titre {{
    font-size: .7rem; font-weight: 600; letter-spacing: .08em;
    text-transform: uppercase; padding: 8px 12px 4px 12px;
    border-bottom: 1px solid {LIGNE};
}}
.rea-v-ligne {{
    display: flex; align-items: baseline; gap: 12px;
    padding: 6px 12px; border-bottom: 1px solid {LIGNE}; font-size: 1.02rem;
}}
.rea-v-ligne:last-child {{ border-bottom: none; }}
.rea-v-ligne:nth-child(even) {{ background: #fbfbfa; }}
/* Le compteur de jours, en tête et de largeur fixe : c'est la colonne que
   l'œil suit pour trouver « J7/7 » sans lire les lignes une à une. */
.rea-v-j {{
    flex: none; min-width: 3.5rem; font-weight: 600; font-size: .84rem;
    color: {ACCENT}; text-align: right;
    font-family: {POLICE_CHIFFRES}; font-variant-numeric: tabular-nums;
}}
.rea-v-j.fin {{ color: {ATTENTION}; }}
.rea-v-produit {{ flex: 1 1 auto; font-weight: 500; }}
.rea-v-dose {{
    flex: none; font-variant-numeric: tabular-nums;
    font-weight: 600; color: #1c1c1a; white-space: nowrap;
}}
.rea-v-detail {{ font-size: .8rem; color: {DISCRET}; font-weight: 400;
    font-family: 'IBM Plex Sans', sans-serif; }}
.rea-v-ligne.arretee .rea-v-produit {{ text-decoration: line-through; color: {DISCRET}; }}
.rea-v-vide {{ padding: 8px 12px; font-size: .86rem; color: {DISCRET}; }}

/* Une valeur de biologie et sa précédente : le chiffre gros, la cinétique
   petite à côté. Une valeur seule ne dit pas si le rein décroche. */
.rea-v-mesure {{
    display: flex; align-items: baseline; gap: 8px;
    padding: 4px 12px; border-bottom: 1px solid {LIGNE}; font-size: .95rem;
}}
.rea-v-mesure:last-child {{ border-bottom: none; }}
.rea-v-nom {{ flex: 1 1 auto; color: {NEUTRE}; }}
.rea-v-val {{ font-weight: 500; font-size: 1.05rem;
    font-family: {POLICE_CHIFFRES}; font-variant-numeric: tabular-nums; }}
/* Hors norme, vers le haut comme vers le bas : une seule couleur d'alerte,
   et le mot « haut » ou « bas » à côté (voir `_mesure`). */
.rea-v-val.haut, .rea-v-val.bas {{ color: {ALERTE}; }}
.rea-v-avant {{ font-size: .78rem; color: {DISCRET};
    font-family: {POLICE_CHIFFRES}; font-variant-numeric: tabular-nums; }}
.rea-v-texte {{ padding: 8px 12px; font-size: .95rem; line-height: 1.55; }}

/* ---- Prescrit : la ligne de pancarte, lisible sans se pencher --------
   Elle était en .82rem, la taille d'une légende. C'est pourtant la ligne la
   plus lue du logiciel. */
.rea-p-ligne {{ display: flex; align-items: baseline; gap: 8px; font-size: .95rem; }}
.rea-p-produit {{ flex: 1 1 auto; }}
.rea-p-dose {{ flex: none; font-variant-numeric: tabular-nums; font-weight: 600; }}

/* ---- Tableaux plus denses ------------------------------------------- */
div[data-testid="stDataFrame"] {{ font-size: .8rem; }}
.rea-bloc table td, .rea-v-bloc table td {{ font-variant-numeric: tabular-nums; }}

/* ---- Sélecteurs segmentés --------------------------------------------
   Ils passent à la ligne plutôt que de déborder. Leur couleur est celle de
   l'accent, la même pour tous : plus aucune règle ne les vise par leur
   rang, ce qui colorait les onglets de la Recherche aux
   couleurs des voies. */
div[data-testid="stButtonGroup"] > div[role="radiogroup"] {{ flex-wrap: wrap; }}

/* ---- Au doigt, pas à la souris ---------------------------------------
   Les infirmiers ouvrent leur poste sur un téléphone, au lit du malade,
   parfois avec des gants. Une cible de 16 px se rate une fois sur trois —
   et se rater ici veut dire cocher le traitement du dessous. 44 px est le
   minimum recommandé pour le doigt ; on le tient sur tout ce qui se
   touche, pas seulement sur l'écran infirmier : les mêmes doigts ouvrent
   les autres écrans sur la même tablette. */
@media (max-width: 640px) {{
    /* Les marges latérales se resserrent, pas celle du haut : la barre
       d'outils de Streamlit est fixe et masquerait le titre de l'écran. */
    .block-container {{ padding: 2.6rem 12px 2rem 12px !important; }}
    button {{ min-height: 46px !important; }}
    input[type="text"], input[type="number"], input[type="password"] {{
        min-height: 44px !important;
        /* Sous 16 px, iOS zoome de lui-même à chaque champ touché, et la
           page reste zoomée ensuite. */
        font-size: 16px !important;
    }}
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {{
        min-height: 44px !important;
    }}
    div[data-testid="stCheckbox"] label {{ min-height: 40px; align-items: center; }}
    h1 {{ font-size: 1.35rem !important; }}
    h2, h3 {{ font-size: 1.1rem !important; }}
    /* Un tableau large défile seul plutôt que d'élargir la page. */
    .rea-bloc table {{ min-width: max-content; }}
}}
</style>
"""


def style_bordure(couleur: str) -> str:
    """La bordure gauche d'un bloc ne se marque que pour un ÉTAT — alerte,
    action attendue, rien à signaler. Un bloc d'information garde le liseré
    neutre de toutes les cartes : un trait de couleur sur chaque bloc ne
    signalait plus rien."""
    if couleur in (ALERTE, ATTENTION, OK):
        return f"border-left:3px solid {couleur}"
    return ""


def hors_norme(sens: str | None, *, court: bool = False) -> str:
    """Le mot qui accompagne une valeur hors norme : la couleur seule ne
    porte jamais le sens (règle commune avec NéoParcours). `court` donne
    « H » / « B », pour une cellule de tableau étroite."""
    if sens not in ("haut", "bas"):
        return ""
    mot = ("H" if sens == "haut" else "B") if court else sens
    titre = "au-dessus de la norme" if sens == "haut" else "en dessous de la norme"
    return f'<span class="rea-hors" title="{titre}">{mot}</span>'


def appliquer() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def chips(elements: list[tuple[str, str]]) -> None:
    """Bandeau de pastilles. `elements` : (texte, style) où style vaut
    alerte / attention / info / ok / examen / neutre."""
    if not elements:
        return
    st.markdown(
        '<div class="rea-chips">'
        + "".join(f'<span class="rea-chip {s}">{t}</span>' for t, s in elements)
        + "</div>",
        unsafe_allow_html=True,
    )


def bloc(titre: str, lignes_html: list[str], couleur: str = GRIS, *, grand: bool = False) -> None:
    """Bloc de section : un titre coloré et une liste. Bien plus compact
    qu'un `st.subheader` suivi de `st.write` ligne à ligne.

    `grand` agrandit le texte : réservé aux blocs qu'on lit de loin et qui
    tiennent en quelques lignes (les trois blocs de tête de l'écran Identité).
    """
    corps = "".join(f"<li>{l}</li>" for l in lignes_html) if lignes_html else ""
    classe = "rea-bloc grand" if grand else "rea-bloc"
    st.markdown(
        f'<div class="{classe}" style="{style_bordure(couleur)}">'
        f'<div class="rea-bloc-titre" style="color:{couleur}">{titre}</div>'
        f"<ul>{corps}</ul></div>",
        unsafe_allow_html=True,
    )


def bloc_html(titre: str, contenu: str, couleur: str = GRIS) -> None:
    st.markdown(
        f'<div class="rea-bloc" style="{style_bordure(couleur)}">'
        f'<div class="rea-bloc-titre" style="color:{couleur}">{titre}</div>'
        f"{contenu}</div>",
        unsafe_allow_html=True,
    )


def courbe(points: list[tuple[str, float]], *, hauteur: int = 160, couleur: str = BLEU) -> None:
    """Une courbe simple en SVG — pas `st.line_chart` (Altair), dont une
    version incompatible avec l'environnement Python du poste peut planter
    tout l'écran (remarque du service, 6 septembre). Chaque poste installe
    ses dépendances lui-même ; ce logiciel ne doit dépendre que de ce qui
    est indispensable.

    `points` : (étiquette, valeur), dans l'ordre chronologique.
    """
    valeurs = [v for _e, v in points]
    if len(valeurs) < 2:
        st.caption("Pas assez de points pour tracer une courbe.")
        return
    minimum, maximum = min(valeurs), max(valeurs)
    etendue = (maximum - minimum) or 1
    largeur, marge = 600, 8
    pas = (largeur - 2 * marge) / (len(points) - 1)

    def xy(i: int, v: float) -> tuple[float, float]:
        x = marge + i * pas
        y = hauteur - marge - ((v - minimum) / etendue) * (hauteur - 2 * marge)
        return x, y

    coords = [xy(i, v) for i, v in enumerate(valeurs)]
    polyligne = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
    cercles = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{couleur}"/>' for x, y in coords
    )
    st.markdown(
        f'<svg viewBox="0 0 {largeur} {hauteur}" style="width:100%;height:{hauteur}px" '
        'preserveAspectRatio="none">'
        f'<line x1="{marge}" y1="{hauteur - marge}" x2="{largeur - marge}" y2="{hauteur - marge}" '
        f'stroke="{BORDURE}" stroke-width="1"/>'
        f'<polyline points="{polyligne}" fill="none" stroke="{couleur}" stroke-width="2" '
        'vector-effect="non-scaling-stroke"/>'
        f"{cercles}</svg>",
        unsafe_allow_html=True,
    )
    st.caption(
        f"{points[0][0]} → {points[-1][0]} · min {_virgule(minimum)} · "
        f"max {_virgule(maximum)}"
    )


def carte_controle(points, centre: float, *, hauteur: int = 240) -> None:
    """Carte de contrôle p en SVG : la bande des limites, la moyenne en
    pointillé, la série, et les signaux en rouge. Du SVG et non Altair, pour
    la même raison que `courbe` (remarque du service, 6 septembre).

    `points` : objets portant periode, n, proportion, limite_basse,
    limite_haute, signal (voir `models.inference.carte_p`)."""
    points = [p for p in points if p.n and p.proportion is not None]
    if len(points) < 2:
        st.caption("Pas assez de mois pour tracer une carte.")
        return
    largeur, gauche, droite, haut, bas = 720, 40, 12, 10, 36
    plafond = min(1.0, max(max(p.limite_haute for p in points),
                           max(p.proportion for p in points)) * 1.1) or 1.0
    pas = (largeur - gauche - droite) / (len(points) - 1)

    def x(i: int) -> float:
        return gauche + i * pas

    def y(v: float) -> float:
        return haut + (1 - v / plafond) * (hauteur - haut - bas)

    bande = " ".join(f"{x(i):.1f},{y(p.limite_haute):.1f}" for i, p in enumerate(points))
    bande += " " + " ".join(
        f"{x(i):.1f},{y(p.limite_basse):.1f}" for i, p in reversed(list(enumerate(points))))
    serie = " ".join(f"{x(i):.1f},{y(p.proportion):.1f}" for i, p in enumerate(points))
    cercles = "".join(
        f'<circle cx="{x(i):.1f}" cy="{y(p.proportion):.1f}" r="4.5" '
        f'fill="{ROUGE if p.signal else BLEU}"><title>{html.escape(p.periode)} : '
        f"{p.evenements}/{p.n} ({p.proportion * 100:.0f} %)"
        f"{' — ' + html.escape(p.signal) if p.signal else ''}</title></circle>"
        for i, p in enumerate(points)
    )
    graduations = "".join(
        f'<text x="{gauche - 6}" y="{y(v) + 4:.1f}" font-size="11" text-anchor="end" '
        f'fill="{GRIS}">{v * 100:.0f} %</text>'
        f'<line x1="{gauche}" y1="{y(v):.1f}" x2="{largeur - droite}" y2="{y(v):.1f}" '
        f'stroke="{BORDURE}" stroke-width="0.5"/>'
        for v in (0, plafond / 2, plafond)
    )
    etiquettes = "".join(
        f'<text x="{x(i):.1f}" y="{hauteur - bas + 16}" font-size="10" '
        f'text-anchor="middle" fill="{GRIS}">{html.escape(p.periode[2:])}</text>'
        for i, p in enumerate(points)
    )
    st.markdown(
        f'<svg viewBox="0 0 {largeur} {hauteur}" style="width:100%;max-width:{largeur}px">'
        f"{graduations}"
        f'<polygon points="{bande}" fill="{GRIS}" fill-opacity="0.16"/>'
        f'<line x1="{gauche}" y1="{y(centre):.1f}" x2="{largeur - droite}" '
        f'y2="{y(centre):.1f}" stroke="{GRIS}" stroke-dasharray="5 4"/>'
        f'<polyline points="{serie}" fill="none" stroke="{BLEU}" stroke-width="2"/>'
        f"{cercles}{etiquettes}</svg>",
        unsafe_allow_html=True,
    )


def courbe_escalier(temps: list[float], valeurs: list[float], *, unite_x: str = "j",
                    hauteur: int = 200) -> None:
    """Une courbe en marches (Kaplan-Meier), l'axe des x proportionnel au
    temps — `courbe` espace ses points régulièrement, ce qui déformerait les
    délais. `valeurs` en pourcentage (0 à 100)."""
    if not temps:
        st.caption("Pas de point à tracer.")
        return
    largeur, gauche, droite, haut, bas = 720, 40, 12, 10, 28
    t_max = max(temps) or 1

    def x(t: float) -> float:
        return gauche + t / t_max * (largeur - gauche - droite)

    def y(v: float) -> float:
        return haut + (1 - v / 100) * (hauteur - haut - bas)

    coords = [(x(0), y(0))]
    precedent = 0.0
    for t, v in zip(temps, valeurs):
        coords += [(x(t), y(precedent)), (x(t), y(v))]
        precedent = v
    marches = " ".join(f"{a:.1f},{b:.1f}" for a, b in coords)
    graduations = "".join(
        f'<text x="{gauche - 6}" y="{y(v) + 4:.1f}" font-size="11" text-anchor="end" '
        f'fill="{GRIS}">{v} %</text>'
        f'<line x1="{gauche}" y1="{y(v):.1f}" x2="{largeur - droite}" y2="{y(v):.1f}" '
        f'stroke="{BORDURE}" stroke-width="0.5"/>'
        for v in (0, 50, 100)
    )
    axe = "".join(
        f'<text x="{x(t):.1f}" y="{hauteur - 8}" font-size="10" text-anchor="middle" '
        f'fill="{GRIS}">{_virgule(t)} {unite_x}</text>'
        for t in sorted(set(temps))
    )
    st.markdown(
        f'<svg viewBox="0 0 {largeur} {hauteur}" style="width:100%;max-width:{largeur}px">'
        f'{graduations}<polyline points="{marches}" fill="none" stroke="{BLEU}" '
        f'stroke-width="2"/>{axe}</svg>',
        unsafe_allow_html=True,
    )


def _virgule(valeur: float) -> str:
    from . import champs

    return champs.format_valeur(valeur).replace(".", ",")
