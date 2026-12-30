#!/usr/bin/env python3
"""Programa principal do integrador de dados do PNCP (arquitetura.md, seção 3).

Uso:
    python pncp_integrator.py contratacoes
"""
from __future__ import annotations

import argparse
import sys
from typing import Callable, Dict

import pyodbc

from config import ConfiguracaoExecucao, carregar_configuracao
from integracoes.anexos_contratacao import IntegracaoAnexosContratacao
from integracoes.base import IntegracaoBase
from integracoes.contratacoes import ErroConsultaPNCP, IntegracaoContratacoes
from integracoes.itens_contratacao import (
    IntegracaoItensContratacao,
    NumeroControlePNCPInvalido,
)
from log_config import configurar_log

# Códigos de saída do processo.
EXIT_OK = 0
EXIT_ARGUMENTO_INVALIDO = 1
EXIT_ERRO_API = 2
EXIT_ERRO_BANCO = 3

# Fábricas das classes de integração suportadas, por tipo de informação (seção 4 da
# arquitetura). "contratacoes" (PRJ-2), "itens" (PRJ-6, itens das contratações) e
# "anexos" (PRJ-7, documentos/anexos das contratações).
FABRICAS_INTEGRACAO: Dict[str, Callable[..., IntegracaoBase]] = {
    "contratacoes": IntegracaoContratacoes,
    "itens": IntegracaoItensContratacao,
    "anexos": IntegracaoAnexosContratacao,
}


def _criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pncp_integrator",
        description="Integrador de dados do PNCP.",
    )
    parser.add_argument(
        "tipo",
        choices=sorted(FABRICAS_INTEGRACAO),
        help="Tipo de informação do PNCP a recuperar.",
    )
    parser.add_argument(
        "--data-inicial",
        dest="data_inicial",
        help="Data inicial do período de busca, no formato AAAAMMDD.",
    )
    parser.add_argument(
        "--data-final",
        dest="data_final",
        help="Data final do período de busca, no formato AAAAMMDD.",
    )
    parser.add_argument(
        "--modalidades",
        dest="modalidades",
        help=(
            "Códigos de modalidade de contratação a percorrer, separados por vírgula "
            "(ex.: 6,8). Valores válidos: 1 a 13."
        ),
    )
    parser.add_argument(
        "--numero-controle-pncp",
        dest="numero_controle_pncp",
        help=(
            "Número de controle PNCP (ex.: 99999999999999-1-999999/9999) de uma "
            "contratação específica para buscar e gravar seus itens/anexos. "
            "Válido apenas para os tipos 'itens' e 'anexos'; se omitido, todas as "
            "contratações já gravadas são processadas (varredura)."
        ),
    )
    return parser


def _parse_argumentos(argv) -> argparse.Namespace:
    parser = _criar_parser()
    args = parser.parse_args(argv)

    if args.tipo in ("itens", "anexos"):
        # --numero-controle-pncp é opcional (varredura quando omitido, AC2).
        return args

    if not (args.data_inicial or args.data_final or args.modalidades):
        parser.print_help()
        parser.exit(EXIT_ARGUMENTO_INVALIDO)

    return args


def _conectar_banco(config: ConfiguracaoExecucao):
    return pyodbc.connect(config.banco.string_conexao())


def _instanciar_integracao(
    tipo: str,
    logger,
    conexao_banco,
    config: ConfiguracaoExecucao,
    numero_controle_pncp: str = None,
) -> IntegracaoBase:
    fabrica = FABRICAS_INTEGRACAO[tipo]
    if tipo == "itens":
        return fabrica(logger, conexao_banco, numero_controle_pncp=numero_controle_pncp)
    if tipo == "anexos":
        return fabrica(
            logger,
            conexao_banco,
            numero_controle_pncp=numero_controle_pncp,
            diretorio_anexos=config.diretorio_anexos_contratacoes,
        )
    return fabrica(
        logger,
        conexao_banco,
        config.data_inicial,
        config.data_final,
        modalidades=config.modalidades,
    )


def main(argv=None) -> int:
    args = _parse_argumentos(argv)
    logger = configurar_log()

    try:
        config = carregar_configuracao(
            data_inicial=args.data_inicial,
            data_final=args.data_final,
            modalidades=args.modalidades,
        )
    except ValueError as exc:  # período/modalidade inválidos informados na chamada (AC4)
        logger.error("Argumento inválido: %s", exc)
        return EXIT_ARGUMENTO_INVALIDO
    except Exception as exc:  # configuração inválida não deve travar sem mensagem
        logger.error("Falha ao carregar configuração: %s", exc)
        return EXIT_ARGUMENTO_INVALIDO

    if args.tipo in ("itens", "anexos"):
        numero_controle_pncp = getattr(args, "numero_controle_pncp", None)
        if numero_controle_pncp:
            logger.info(
                "Iniciando integração '%s' para a contratação %s",
                args.tipo, numero_controle_pncp,
            )
        else:
            logger.info(
                "Iniciando integração '%s' (varredura de contratações)", args.tipo
            )
    else:
        numero_controle_pncp = None
        logger.info(
            "Iniciando integração '%s' para o período %s a %s",
            args.tipo, config.data_inicial, config.data_final,
        )

    try:
        conexao_banco = _conectar_banco(config)
    except pyodbc.Error as exc:
        logger.error("Falha ao conectar ao banco de dados: %s", exc)
        return EXIT_ERRO_BANCO

    try:
        integracao = _instanciar_integracao(
            args.tipo, logger, conexao_banco, config, numero_controle_pncp=numero_controle_pncp
        )
        total_lidos, total_gravados = integracao.executar()
    except ErroConsultaPNCP as exc:
        logger.error("Erro ao consultar a API do PNCP: %s", exc)
        return EXIT_ERRO_API
    except NumeroControlePNCPInvalido as exc:
        logger.error("Argumento inválido: %s", exc)
        return EXIT_ARGUMENTO_INVALIDO
    except pyodbc.Error as exc:
        logger.error("Erro ao gravar dados no banco de dados: %s", exc)
        return EXIT_ERRO_BANCO
    finally:
        conexao_banco.close()

    if total_lidos == 0:
        if args.tipo == "itens":
            logger.info("Nenhum item encontrado para gravar.")
        elif args.tipo == "anexos":
            logger.info("Nenhum anexo encontrado para baixar.")
        else:
            logger.info("Nenhuma contratação encontrada no período informado.")

    logger.info(
        "Execução concluída. Registros lidos: %d. Registros gravados: %d.",
        total_lidos, total_gravados,
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
