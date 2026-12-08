"""Les sigles de l'écran, expliqués (ISO/IEC/IEEE 24765, GLOSSAIRE.md).

KTA, PDP, KTSP, DVE : un interne qui arrive ou un infirmier remplaçant ne
les connaît pas tous. Le filtre `sigles` des gabarits entoure chaque sigle
connu d'un `<abbr title="…">` — le développé s'affiche au survol sur un
poste, et la page « Sigles », liée en pied de chaque page, les donne tous
pour un téléphone, qui n'a pas de survol.

La liste vit dans `referentiels/sigles.json` : un sigle nouveau s'y ajoute
sans toucher au code.
"""

from __future__ import annotations

import re
from functools import lru_cache

from markupsafe import Markup, escape

from .. import referentiels


@lru_cache(maxsize=1)
def table() -> tuple[tuple[str, str], ...]:
    """(sigle, développé), dans l'ordre du référentiel."""
    return tuple((s, d) for s, d in referentiels.charger("sigles"))


@lru_cache(maxsize=1)
def _motif() -> re.Pattern:
    # Le plus long d'abord : « PAS » avant « PA », « KT central » avant tout.
    cles = sorted((re.escape(str(escape(s))) for s, _d in table()), key=len, reverse=True)
    # Ni lettre ni chiffre collé de part et d'autre : « PAS » dans « PASSAGE »
    # n'est pas un sigle, « J28 » dans « J280 » non plus.
    return re.compile(r"(?<![\w-])(" + "|".join(cles) + r")(?![\w])")


def expliquer(texte) -> Markup:
    """Le texte, échappé, avec chaque sigle connu dans son `<abbr>`."""
    if texte is None:
        return Markup("")
    developpes = {str(escape(s)): d for s, d in table()}
    sur = str(escape(texte))
    return Markup(_motif().sub(
        lambda m: f'<abbr title="{escape(developpes[m.group(1)])}">{m.group(1)}</abbr>', sur))
