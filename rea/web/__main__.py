"""Lance le logiciel : `python -m rea.web`.

Adresse et port viennent de `rea/config.py` (`REA_HOTE`, `REA_PORT` : la
boucle locale et le 8501 par défaut — ceux de l'ancienne interface, pour que
les raccourcis et les marque-pages du service continuent de marcher).
`REA_PORT_WEB`, s'il est posé, l'emporte sur `REA_PORT`.

HTTPS si un certificat et sa clé sont posés (`rea/web/https.py`).
"""

from __future__ import annotations

import os

import uvicorn

from .. import config
from . import https


def main() -> None:
    port = int(os.environ.get("REA_PORT_WEB") or config.PORT)
    chiffrement = {}
    paire = https.fichiers()
    if paire:
        chiffrement = {"ssl_certfile": str(paire[0]), "ssl_keyfile": str(paire[1])}
    schema = "https" if paire else "http"
    print(f"Reanimation : {schema}://{config.HOTE}:{port}", flush=True)
    uvicorn.run("rea.web.app:creer_app", factory=True, host=config.HOTE, port=port,
                log_level="warning", proxy_headers=False, **chiffrement)


if __name__ == "__main__":
    main()
