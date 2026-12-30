"""Configuração do log da execução (console + arquivo), conforme arquitetura.md, seção 5."""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

LOG_DIR = Path("./log")


def configurar_log(momento: datetime | None = None) -> logging.Logger:
    """Cria `./log/` se necessário e configura log simultâneo em console e arquivo.

    O arquivo segue o padrão `log_AAAAMMDDHHMM.log` (um arquivo novo por execução).
    """
    momento = momento or datetime.now()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    arquivo_log = LOG_DIR / f"log_{momento.strftime('%Y%m%d%H%M')}.log"

    logger = logging.getLogger("pncp_integrator")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formato = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    handler_arquivo = logging.FileHandler(arquivo_log, encoding="utf-8")
    handler_arquivo.setFormatter(formato)
    logger.addHandler(handler_arquivo)

    handler_console = logging.StreamHandler()
    handler_console.setFormatter(formato)
    logger.addHandler(handler_console)

    return logger
