"""La palette et les deux aides d'affichage communes, sans Streamlit —
copie de `rea/ui/theme.py` pour les vues qui composent encore du HTML
(la Visite). Mêmes sens : alerte, attention, accent, rien à signaler,
neutre ; pas de couleur décorative."""

from __future__ import annotations

from .. import listes

ALERTE = "#b8352b"
ATTENTION = "#8f5400"
ACCENT = "#2a5a8c"
OK = "#2f7f52"
NEUTRE = "#54534e"
DISCRET = "#6c6b66"
ROUGE, ORANGE, BLEU, VERT, VIOLET, GRIS = ALERTE, ATTENTION, ACCENT, OK, NEUTRE, DISCRET
COULEUR_VOIE = {voie: NEUTRE for voie in listes.ORDRE_VOIES}


def style_bordure(couleur: str) -> str:
    """La bordure gauche d'un bloc ne se marque que pour un état."""
    if couleur in (ALERTE, ATTENTION, OK):
        return f"border-left:3px solid {couleur}"
    return ""


def hors_norme(sens: str | None, *, court: bool = False) -> str:
    """Le mot qui accompagne une valeur hors norme : jamais la couleur seule."""
    if sens not in ("haut", "bas"):
        return ""
    mot = ("H" if sens == "haut" else "B") if court else sens
    titre = "au-dessus de la norme" if sens == "haut" else "en dessous de la norme"
    return f'<span class="rea-hors" title="{titre}">{mot}</span>'
