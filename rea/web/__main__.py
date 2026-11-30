"""Lance la nouvelle interface : `python -m rea.web`.

Même adresse d'écoute que l'interface actuelle (`REA_HOTE`, la boucle locale
par défaut), port 8502 pendant la transition — l'interface Streamlit garde le
8501. `REA_PORT_WEB` le change.
"""

from __future__ import annotations

import os

import uvicorn

from .. import config


def main() -> None:
    port = int(os.environ.get("REA_PORT_WEB", "8502"))
    uvicorn.run("rea.web.app:creer_app", factory=True, host=config.HOTE, port=port,
                log_level="warning", proxy_headers=False)


if __name__ == "__main__":
    main()
