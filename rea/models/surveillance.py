"""Lire une valeur de surveillance : sa norme, sa tendance, ce qui alerte.

Règle d'interface D48 (NéoParcours) : la norme **réellement appliquée**
s'affiche à côté de chaque valeur, avec une flèche de tendance par rapport à
la mesure précédente ; une seule couleur d'alarme, toujours accompagnée d'un
texte (« sous 90 mmHg »).

Les seuils viennent de `referentiels/normes_surveillance.json` — proposés,
à faire signer par un senior. Ce module ne fait que les appliquer ; il ne
décide d'aucun traitement.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

#: Une baisse du Glasgow d'au moins ce nombre de points alerte (il n'a pas de
#: borne fixe : un 8 stable n'est pas un 13 qui tombe à 11).
CHUTE_GLASGOW = 2


@dataclass(frozen=True)
class Norme:
    cle: str
    bas: float | None
    haut: float | None
    unite: str
    source: str

    @property
    def texte(self) -> str:
        """« 36–38,3 °C », « ≥ 92 % », « ≤ 110 mmHg »."""
        if self.bas is not None and self.haut is not None:
            return f"{nombre(self.bas)}–{nombre(self.haut)} {self.unite}"
        if self.bas is not None:
            return f"≥ {nombre(self.bas)} {self.unite}"
        if self.haut is not None:
            return f"≤ {nombre(self.haut)} {self.unite}"
        return ""


def nombre(valeur: float | None) -> str:
    """À la française, sans zéro inutile : 38,3 ; 120 ; 0,7."""
    if valeur is None:
        return ""
    v = float(valeur)
    texte = str(int(v)) if v.is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")
    return texte.replace(".", ",")


@lru_cache(maxsize=1)
def _table() -> dict[str, Norme]:
    from .. import referentiels

    return {
        v[0]: Norme(cle=v[0], bas=v[1], haut=v[2], unite=v[3], source=v[4])
        for v in referentiels.charger("normes_surveillance")
    }


def normes_signees() -> bool:
    from .. import referentiels

    fichier = referentiels._fichier("normes_surveillance")
    return bool(fichier.get("valide") and fichier.get("signe_par"))


def norme(cle: str) -> Norme | None:
    return _table().get(cle)


def interpreter(cle: str, valeur: float | None) -> tuple[str | None, str]:
    """(« bas » | « haut » | None, texte) : le sens du dépassement, dit en
    mots — « sous 90 mmHg », « au-dessus de 38,3 °C »."""
    n = norme(cle)
    if n is None or valeur is None:
        return None, ""
    if n.bas is not None and valeur < n.bas:
        return "bas", f"sous {nombre(n.bas)} {n.unite}"
    if n.haut is not None and valeur > n.haut:
        return "haut", f"au-dessus de {nombre(n.haut)} {n.unite}"
    return None, ""


def pam(pas: float | None, pad: float | None) -> float | None:
    """La pression artérielle moyenne, calculée : (PAS + 2 × PAD) / 3."""
    if pas is None or pad is None:
        return None
    return round((pas + 2 * pad) / 3)


def tendance(valeur: float | None, precedente: float | None) -> str:
    """↑, ↓ ou → par rapport à la mesure précédente ; rien sans elle."""
    if valeur is None or precedente is None:
        return ""
    if valeur > precedente:
        return "↑"
    if valeur < precedente:
        return "↓"
    return "→"


def chute_glasgow(valeur: float | None, precedente: float | None) -> bool:
    return (valeur is not None and precedente is not None
            and precedente - valeur >= CHUTE_GLASGOW)
