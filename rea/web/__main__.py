"""Lance le logiciel : `python -m rea.web`.

Adresse et port viennent de `rea/config.py` (`REA_HOTE`, `REA_PORT` : la
boucle locale et le 8501 par défaut — ceux de l'ancienne interface, pour que
les raccourcis et les marque-pages du service continuent de marcher).
`REA_PORT_WEB`, s'il est posé, l'emporte sur `REA_PORT`.
"""

from __future__ import annotations

import os

import uvicorn

from .. import config


def main() -> None:
    port = int(os.environ.get("REA_PORT_WEB") or config.PORT)
    uvicorn.run("rea.web.app:creer_app", factory=True, host=config.HOTE, port=port,
                log_level="warning", proxy_headers=False)


if __name__ == "__main__":
    main()
