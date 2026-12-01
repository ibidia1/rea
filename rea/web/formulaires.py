"""Lire ce qui est tapé dans un formulaire : nombres à virgule, dates à la
française, cases cochées. Commun à tous les modules.

Un champ vide reste vide (None), jamais zéro : un champ laissé blanc ne doit
pas devenir 0 dans un calcul de score ou une dose.
"""

from __future__ import annotations

from datetime import date, datetime

from fastapi import Request
from starlette.datastructures import FormData


class Illisible(ValueError):
    """Une valeur tapée qui ne se lit pas : le formulaire revient avec un
    message, plutôt que d'enregistrer autre chose que ce qui a été écrit."""


async def lire(request: Request) -> FormData:
    """Dépendance de route : le formulaire envoyé, avec ses champs multiples."""
    return await request.form()


def texte(formulaire, cle: str) -> str:
    return str(formulaire.get(cle) or "").strip()


def nombre(formulaire, cle: str, libelle: str) -> float | None:
    """« 9,2 » comme « 9.2 » ; vide → None ; illisible → `Illisible`."""
    brut = texte(formulaire, cle).replace(" ", "").replace(",", ".")
    if not brut:
        return None
    try:
        return float(brut)
    except ValueError:
        raise Illisible(f"{libelle} : « {texte(formulaire, cle)} » n'est pas un nombre.") from None


def entier(formulaire, cle: str, libelle: str) -> int | None:
    valeur = nombre(formulaire, cle, libelle)
    if valeur is None:
        return None
    if not float(valeur).is_integer():
        raise Illisible(f"{libelle} : un nombre entier est attendu.")
    return int(valeur)


def jour(valeur: str | None) -> date | None:
    """« 30/11/2026 », « 30/11/26 » ou « 2026-11-30 » ; None si vide ou
    illisible."""
    brut = (valeur or "").strip()
    if not brut:
        return None
    try:
        if "/" in brut:
            j, m, a = (int(x) for x in brut.split("/"))
            if a < 100:
                a += 2000
            return date(a, m, j)
        return date.fromisoformat(brut[:10])
    except ValueError:
        return None


def date_saisie(formulaire, cle: str, libelle: str, *, obligatoire: bool = True) -> date | None:
    brut = texte(formulaire, cle)
    if not brut:
        if obligatoire:
            raise Illisible(f"{libelle} : date obligatoire (jj/mm/aaaa).")
        return None
    lue = jour(brut)
    if lue is None:
        raise Illisible(f"{libelle} : « {brut} » n'est pas une date (jj/mm/aaaa).")
    return lue


def heure_saisie(formulaire, cle: str, libelle: str, *, obligatoire: bool = False) -> str | None:
    """« 14:30 », « 14h30 », « 14 » → « 14:30 » / « 14:00 »."""
    brut = texte(formulaire, cle).lower().replace("h", ":").replace(" ", "")
    if not brut:
        if obligatoire:
            raise Illisible(f"{libelle} : heure obligatoire (hh:mm).")
        return None
    if brut.endswith(":"):
        brut += "00"
    if ":" not in brut:
        brut += ":00"
    try:
        lue = datetime.strptime(brut, "%H:%M")
    except ValueError:
        raise Illisible(f"{libelle} : « {texte(formulaire, cle)} » n'est pas une heure.") from None
    return lue.strftime("%H:%M")


def coche(formulaire, cle: str) -> bool:
    return texte(formulaire, cle) in ("1", "on", "oui", "true")


def plusieurs(formulaire, cle: str) -> list[str]:
    return [str(v) for v in formulaire.getlist(cle) if str(v).strip()]
