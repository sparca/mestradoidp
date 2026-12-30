"""Carrega e expõe a configuração do integrador a partir de variáveis de ambiente (`.env`)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional

from dotenv import load_dotenv

# Modalidades previstas na tabela de domínio (docs/integracao_pncp.md, seção 14.2).
MODALIDADES_CONHECIDAS = tuple(range(1, 14))


@dataclass(frozen=True)
class ConfiguracaoBancoDados:
    servidor: str
    porta: str
    nome_banco: str
    usuario: str
    senha: str
    driver: str

    def string_conexao(self) -> str:
        return (
            f"DRIVER={{{self.driver}}};"
            f"SERVER={self.servidor},{self.porta};"
            f"DATABASE={self.nome_banco};"
            f"UID={self.usuario};"
            f"PWD={self.senha}"
        )


@dataclass(frozen=True)
class ConfiguracaoExecucao:
    banco: ConfiguracaoBancoDados
    data_inicial: str
    data_final: str
    modalidades: List[int] = field(default_factory=lambda: list(MODALIDADES_CONHECIDAS))
    diretorio_anexos_contratacoes: str = "./anexos_contratacoes"


def _periodo_padrao() -> str:
    """Sem período informado, consulta o dia anterior à execução (AAAAMMDD)."""
    return (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")


def _validar_data(valor: str, nome_parametro: str) -> str:
    """Valida que `valor` está no formato AAAAMMDD e representa uma data real."""
    try:
        datetime.strptime(valor, "%Y%m%d")
    except ValueError as exc:
        raise ValueError(
            f"Valor inválido para '{nome_parametro}': '{valor}'. "
            "Informe uma data no formato AAAAMMDD."
        ) from exc
    return valor


def _parse_modalidades(valor: Optional[str]) -> List[int]:
    """Converte a string de códigos de modalidade (ex.: '6,8') em uma lista de inteiros,
    validando que cada código pertence ao domínio conhecido (1 a 13)."""
    if not valor or not valor.strip():
        return list(MODALIDADES_CONHECIDAS)

    modalidades: List[int] = []
    for codigo in valor.split(","):
        codigo = codigo.strip()
        if not codigo:
            continue
        try:
            codigo_int = int(codigo)
        except ValueError as exc:
            raise ValueError(
                f"Valor inválido para 'modalidades': '{codigo}'. "
                "Informe códigos numéricos separados por vírgula."
            ) from exc
        if codigo_int not in MODALIDADES_CONHECIDAS:
            raise ValueError(
                f"Valor inválido para 'modalidades': '{codigo_int}'. "
                f"Códigos válidos: {MODALIDADES_CONHECIDAS[0]} a {MODALIDADES_CONHECIDAS[-1]}."
            )
        modalidades.append(codigo_int)
    return modalidades


def carregar_configuracao(
    dotenv_path: Optional[str] = None,
    data_inicial: Optional[str] = None,
    data_final: Optional[str] = None,
    modalidades: Optional[str] = None,
) -> ConfiguracaoExecucao:
    """Carrega o `.env` (se existir) e monta a configuração de execução.

    O período (`data_inicial`/`data_final`) e as modalidades de contratação são
    informados pela chamada do programa (parâmetros de linha de comando), não mais
    por variáveis de ambiente. Quando omitidos, aplica os padrões: dia anterior à
    execução para o período e todas as modalidades conhecidas (1 a 13).
    """
    load_dotenv(dotenv_path=dotenv_path)

    banco = ConfiguracaoBancoDados(
        servidor=os.environ.get("DB_SERVER", ""),
        porta=os.environ.get("DB_PORT", "1433"),
        nome_banco=os.environ.get("DB_NAME", ""),
        usuario=os.environ.get("DB_USER", ""),
        senha=os.environ.get("DB_PASSWORD", ""),
        driver=os.environ.get("DB_DRIVER", "ODBC Driver 17 for SQL Server"),
    )

    data_padrao = _periodo_padrao()
    data_inicial_final = (
        _validar_data(data_inicial, "data_inicial") if data_inicial else data_padrao
    )
    data_final_final = (
        _validar_data(data_final, "data_final") if data_final else data_padrao
    )
    modalidades_final = _parse_modalidades(modalidades)

    diretorio_anexos_contratacoes = os.environ.get(
        "DIRETORIO_ANEXOS_CONTRATACOES", "./anexos_contratacoes"
    )

    return ConfiguracaoExecucao(
        banco=banco,
        data_inicial=data_inicial_final,
        data_final=data_final_final,
        modalidades=modalidades_final,
        diretorio_anexos_contratacoes=diretorio_anexos_contratacoes,
    )
