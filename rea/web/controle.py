"""Les garde-fous de cohérence d'un formulaire (bloc 4), tels que l'interface
actuelle les applique (`rea/ui/contexte.controle`) :

* un avertissement « improbable » s'affiche et laisse enregistrer ;
* un « impossible » — sortie avant l'admission, début avant l'admission —
  demande de confirmer : le formulaire revient avec ses valeurs et un bouton
  « Enregistrer malgré tout » ;
* ce passage en force est journalisé, sans quoi rien dans le dossier ne dirait
  qu'un garde-fou a été franchi.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import Request

from . import session


@dataclass
class Verdict:
    enregistrer: bool
    impossibles: list = field(default_factory=list)
    improbables: list = field(default_factory=list)


def controler(request: Request, avertissements: list, *, forcer: bool, cible: str,
              ligne_id: str | None, utilisateur_id: str) -> Verdict:
    impossibles = [a for a in avertissements if a.gravite == "impossible"]
    improbables = [a for a in avertissements if a.gravite != "impossible"]
    if impossibles and not forcer:
        return Verdict(False, impossibles, improbables)
    if impossibles:
        session.base(request).journaliser_forcage(
            cible=cible, avertissements=avertissements,
            utilisateur_id=utilisateur_id, ligne_id=ligne_id,
        )
    for a in improbables:
        session.annoncer(request, a.message, "attention")
    return Verdict(True, impossibles, improbables)
