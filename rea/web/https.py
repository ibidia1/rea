"""Le HTTPS du réseau du service, s'il est posé (VERIFICATION.md, plan
d'action n° 4 ; FEUILLE_DE_ROUTE.md, souhaitable n° 4).

En HTTP, les codes d'accès circulent en clair sur le Wi-Fi du service : un
téléphone branché sur le même réseau peut les lire. Il suffit de déposer un
certificat et sa clé dans `C:\\ReaService\\https\\` (`certificat.pem`,
`cle.pem`) — ou d'en donner les chemins par `REA_CERTIFICAT` et
`REA_CLE_CERTIFICAT` — pour que le logiciel serve en HTTPS au démarrage
suivant. Sans eux, rien ne change. INSTALLATION.md §2.8 dit comment faire
le certificat (mkcert) et le faire accepter par les téléphones.
"""

from __future__ import annotations

import os
from pathlib import Path

from .. import config


def fichiers() -> tuple[Path, Path] | None:
    """(certificat, clé) s'ils existent tous les deux ; None : HTTP."""
    certificat = os.environ.get("REA_CERTIFICAT")
    cle = os.environ.get("REA_CLE_CERTIFICAT")
    if certificat and cle:
        paire = (Path(certificat), Path(cle))
    else:
        dossier = config.RACINE / "https"
        paire = (dossier / "certificat.pem", dossier / "cle.pem")
    return paire if all(p.is_file() for p in paire) else None


def actif() -> bool:
    return fichiers() is not None
