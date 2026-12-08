"""Chaque preuve citée par le registre des risques existe.

Une parade dont le test a été renommé ou supprimé ne prouve plus rien,
sans que personne le voie : ce test le voit (REGISTRE_DES_RISQUES.md)."""

from __future__ import annotations

import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent


def test_chaque_test_cite_comme_preuve_existe():
    registre = (RACINE / "REGISTRE_DES_RISQUES.md").read_text(encoding="utf-8")
    cites = set(re.findall(r"`(test_[a-z0-9_]+)`", registre))
    assert len(cites) > 20
    definis = set()
    for fichier in (RACINE / "tests").glob("test_*.py"):
        definis |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", fichier.read_text(encoding="utf-8"),
                                  re.M))
    manquants = sorted(cites - definis)
    assert not manquants, f"Preuves introuvables : {manquants}"


def test_chaque_risque_a_un_numero_unique():
    registre = (RACINE / "REGISTRE_DES_RISQUES.md").read_text(encoding="utf-8")
    numeros = re.findall(r"^\| (R-\d\d) \|", registre, re.M)
    assert numeros and len(numeros) == len(set(numeros))
