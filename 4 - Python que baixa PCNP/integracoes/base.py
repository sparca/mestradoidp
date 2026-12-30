"""Interface/contrato comum das classes de integração com o PNCP (arquitetura.md, seção 4)."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Iterable, Tuple


class IntegracaoBase(ABC):
    """Classe base para integrações por tipo de informação do PNCP.

    Cada subclasse implementa a busca na API, o processamento dos dados retornados
    e a gravação (idempotente) no banco de dados, mantendo os totais de registros
    lidos e gravados para o relatório final da execução.
    """

    def __init__(self, logger: logging.Logger) -> None:
        self.logger = logger
        self.total_lidos = 0
        self.total_gravados = 0

    @abstractmethod
    def buscar_dados(self) -> Iterable[Any]:
        """Busca os dados na API do PNCP, paginando até `paginasRestantes` igual a 0."""

    @abstractmethod
    def processar_dados(self, registros: Iterable[Any]) -> Iterable[Any]:
        """Valida/normaliza os registros retornados pela API."""

    @abstractmethod
    def gravar_dados(self, registros: Iterable[Any]) -> None:
        """Grava (de forma idempotente) os registros processados no banco de dados."""

    def executar(self) -> Tuple[int, int]:
        """Orquestra busca -> processamento -> gravação e devolve (lidos, gravados)."""
        registros_brutos = self.buscar_dados()
        registros = self.processar_dados(registros_brutos)
        self.gravar_dados(registros)
        return self.total_lidos, self.total_gravados
