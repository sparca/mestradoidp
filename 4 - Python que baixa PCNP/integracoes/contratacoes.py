"""Integração responsável por recuperar contratações publicadas no PNCP.

Endpoint de referência: `GET /v1/contratacoes/publicacao`
(ver docs/integracao_pncp.md, seção 8).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import requests

from .base import IntegracaoBase
from .checkpoint import ArquivoControle
from log_config import LOG_DIR

BASE_URL = "https://pncp.gov.br/api/consulta"
ENDPOINT = "/v1/contratacoes/publicacao"

# O manual indica tamanho de página padrão de 50 para este serviço (ao contrário dos
# demais, cujo padrão é 500); informamos explicitamente para não depender do padrão
# (docs/integracao_pncp.md, seção 13).
TAMANHO_PAGINA = 50
TIMEOUT_SEGUNDOS = 60
MAX_TENTATIVAS = 3
ESPERA_ENTRE_TENTATIVAS_SEGUNDOS = 60

# Modalidades previstas na tabela de domínio (docs/integracao_pncp.md, seção 14.2).
# `codigoModalidadeContratacao` é obrigatório na API e nenhuma modalidade padrão de
# negócio foi definida para este card (PRJ-2); por isso, por padrão percorremos todas
# as modalidades conhecidas para não perder contratações do período.
MODALIDADES_PADRAO: Sequence[int] = tuple(range(1, 14))

SQL_MERGE_CONTRATACAO = """
MERGE dbo.Contratacoes AS destino
USING (SELECT ? AS numeroControlePNCP) AS origem
    ON destino.numeroControlePNCP = origem.numeroControlePNCP
WHEN MATCHED THEN UPDATE SET
    numeroCompra = ?,
    anoCompra = ?,
    processo = ?,
    tipoInstrumentoConvocatorioId = ?,
    tipoInstrumentoConvocatorioNome = ?,
    modalidadeId = ?,
    modalidadeNome = ?,
    modoDisputaId = ?,
    modoDisputaNome = ?,
    situacaoCompraId = ?,
    situacaoCompraNome = ?,
    objetoCompra = ?,
    informacaoComplementar = ?,
    srp = ?,
    amparoLegalCodigo = ?,
    amparoLegalNome = ?,
    amparoLegalDescricao = ?,
    valorTotalEstimado = ?,
    valorTotalHomologado = ?,
    dataAberturaProposta = ?,
    dataEncerramentoProposta = ?,
    dataPublicacaoPncp = ?,
    dataInclusao = ?,
    dataAtualizacao = ?,
    sequencialCompra = ?,
    orgaoEntidadeCnpj = ?,
    orgaoEntidadeRazaoSocial = ?,
    orgaoEntidadePoderId = ?,
    orgaoEntidadeEsferaId = ?,
    unidadeOrgaoCodigo = ?,
    unidadeOrgaoNome = ?,
    unidadeOrgaoCodigoIbge = ?,
    unidadeOrgaoMunicipioNome = ?,
    unidadeOrgaoUfSigla = ?,
    unidadeOrgaoUfNome = ?,
    usuarioNome = ?,
    linkSistemaOrigem = ?,
    justificativaPresencial = ?
WHEN NOT MATCHED THEN INSERT (
    numeroControlePNCP, numeroCompra, anoCompra, processo,
    tipoInstrumentoConvocatorioId, tipoInstrumentoConvocatorioNome,
    modalidadeId, modalidadeNome, modoDisputaId, modoDisputaNome,
    situacaoCompraId, situacaoCompraNome, objetoCompra, informacaoComplementar,
    srp, amparoLegalCodigo, amparoLegalNome, amparoLegalDescricao,
    valorTotalEstimado, valorTotalHomologado, dataAberturaProposta,
    dataEncerramentoProposta, dataPublicacaoPncp, dataInclusao, dataAtualizacao,
    sequencialCompra, orgaoEntidadeCnpj, orgaoEntidadeRazaoSocial,
    orgaoEntidadePoderId, orgaoEntidadeEsferaId, unidadeOrgaoCodigo,
    unidadeOrgaoNome, unidadeOrgaoCodigoIbge, unidadeOrgaoMunicipioNome,
    unidadeOrgaoUfSigla, unidadeOrgaoUfNome, usuarioNome, linkSistemaOrigem,
    justificativaPresencial
) VALUES (
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
);
"""


class ErroConsultaPNCP(Exception):
    """Erro ao consultar a API de Consultas do PNCP (rede ou resposta 4xx/5xx)."""


def _gerar_dias(data_inicial: str, data_final: str) -> List[str]:
    """Gera a lista de dias (AAAAMMDD) entre `data_inicial` e `data_final`, inclusive."""
    inicio = datetime.strptime(data_inicial, "%Y%m%d")
    fim = datetime.strptime(data_final, "%Y%m%d")
    dias = []
    atual = inicio
    while atual <= fim:
        dias.append(atual.strftime("%Y%m%d"))
        atual += timedelta(days=1)
    return dias


class IntegracaoContratacoes(IntegracaoBase):
    def __init__(
        self,
        logger: logging.Logger,
        conexao_banco: Any,
        data_inicial: str,
        data_final: str,
        modalidades: Sequence[int] = MODALIDADES_PADRAO,
        sessao_http: Optional[Any] = None,
        caminho_controle: Optional[Path] = None,
    ) -> None:
        super().__init__(logger)
        self._conexao_banco = conexao_banco
        self._data_inicial = data_inicial
        self._data_final = data_final
        self._modalidades = modalidades
        self._http = sessao_http or requests
        self._caminho_controle = caminho_controle or (LOG_DIR / "controle_contratacoes.json")

    def buscar_dados(self) -> List[Dict[str, Any]]:
        """Percorre dia a dia o período configurado, buscando/gravando página a página.

        O progresso (dias e páginas já lidos) é persistido em um arquivo de controle
        em disco (ver `integracoes/checkpoint.py`), permitindo que uma execução
        interrompida retome exatamente de onde parou (AC1-AC5). Como a gravação no
        banco já acontece página a página dentro deste método (AC5), ele devolve uma
        lista vazia para que o fluxo padrão de `IntegracaoBase.executar` (que chama
        `processar_dados`/`gravar_dados` novamente sobre o retorno) não grave os
        registros uma segunda vez.
        """
        dias = _gerar_dias(self._data_inicial, self._data_final)
        controle = ArquivoControle.carregar_ou_criar(
            self._caminho_controle, self._data_inicial, self._data_final
        )

        dia_retomada = controle.primeiro_dia_pendente(dias)
        if dia_retomada is None:
            self.logger.info(
                "Arquivo de controle indica que o período %s a %s já foi concluído.",
                self._data_inicial, self._data_final,
            )
        else:
            if dia_retomada != dias[0]:
                self.logger.info(
                    "Retomando a partir do dia %s (arquivo de controle encontrado).",
                    dia_retomada,
                )
            indice_retomada = dias.index(dia_retomada)
            for dia in dias[indice_retomada:]:
                if controle.dia_concluido(dia):
                    continue
                self._processar_dia(dia, controle)
                controle.marcar_dia_concluido(dia)

        if controle.concluido(dias):
            controle.excluir()  # AC4: período 100% lido, arquivo de controle some.

        self.logger.info("Contratações lidas da API do PNCP: %d", self.total_lidos)
        return []

    def _processar_dia(self, dia: str, controle: ArquivoControle) -> None:
        for codigo_modalidade in self._modalidades:
            if controle.modalidade_concluida(dia, codigo_modalidade):
                continue
            print('Consultando dia '+dia+' da modalidade '+str(codigo_modalidade))
            self._consultar_modalidade(dia, codigo_modalidade, controle)

    def _consultar_modalidade(
        self, dia: str, codigo_modalidade: int, controle: ArquivoControle
    ) -> None:
        pagina = controle.proxima_pagina(dia, codigo_modalidade)
        while True:
            params = {
                "dataInicial": dia,
                "dataFinal": dia,
                "codigoModalidadeContratacao": codigo_modalidade,
                "pagina": pagina,
                "tamanhoPagina": TAMANHO_PAGINA,
            }

            corpo = self._requisitar(params)

            if corpo is None:
                controle.registrar_paginas_restantes(dia, codigo_modalidade, pagina, 0)
                controle.marcar_pagina_concluida(dia, codigo_modalidade, pagina)
                return

            registros_brutos = corpo.get("data", [])
            paginas_restantes = corpo.get("paginasRestantes", 0)

            if pagina == 1:
                controle.registrar_paginas_restantes(
                    dia, codigo_modalidade, pagina, paginas_restantes
                )

            # AC5: a persistência no banco acontece página a página, não ao final
            # de todo o período, evitando chamadas desnecessárias à API em caso de
            # reprocessamento.
            registros = self.processar_dados(registros_brutos)
            self.gravar_dados(registros)
            self.total_lidos += len(registros_brutos)

            controle.marcar_pagina_concluida(dia, codigo_modalidade, pagina)

            if paginas_restantes <= 0:
                return

            pagina += 1

            time.sleep(ESPERA_ENTRE_TENTATIVAS_SEGUNDOS)

            if pagina % 10 == 0:
                print('simulando parada para sair do controle de recorrencia da API')
                time.sleep(15)
            
            

    def _requisitar(self, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ultimo_erro: Optional[Exception] = None
        for tentativa in range(1, MAX_TENTATIVAS + 1):
            try:
                resposta = self._http.get(
                    f"{BASE_URL}{ENDPOINT}",
                    params=params,
                    headers={"accept": "*/*"},
                    timeout=TIMEOUT_SEGUNDOS,
                )
            except requests.RequestException as exc:
                ultimo_erro = exc
                if tentativa == MAX_TENTATIVAS:
                    raise ErroConsultaPNCP(
                        f"Falha de rede ao consultar {ENDPOINT}: {exc}"
                    ) from exc
                self.logger.warning(
                    "Falha de rede ao consultar o PNCP (tentativa %d/%d): %s",
                    tentativa, MAX_TENTATIVAS, exc,
                )
                time.sleep(ESPERA_ENTRE_TENTATIVAS_SEGUNDOS)
                continue

            if resposta.status_code == 204:
                return None  # período/modalidade sem contratações (AC4)
            if resposta.status_code >= 500 and tentativa < MAX_TENTATIVAS:
                self.logger.warning(
                    "PNCP retornou status %d (tentativa %d/%d); nova tentativa em %ds",
                    resposta.status_code, tentativa, MAX_TENTATIVAS,
                    ESPERA_ENTRE_TENTATIVAS_SEGUNDOS,
                )
                time.sleep(ESPERA_ENTRE_TENTATIVAS_SEGUNDOS)
                continue
            if resposta.status_code >= 400:
                raise ErroConsultaPNCP(
                    f"PNCP retornou status {resposta.status_code} para {ENDPOINT}: "
                    f"{resposta.text[:500]}"
                )
            return resposta.json()

        # Esgotadas as tentativas sem sucesso explícito (não deveria ocorrer, pois os
        # ramos acima sempre retornam ou lançam exceção na última tentativa).
        raise ErroConsultaPNCP(f"Falha ao consultar {ENDPOINT}: {ultimo_erro}")

    def processar_dados(self, registros: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        processados = []
        for registro in registros:
            if not registro.get("numeroControlePNCP"):
                self.logger.warning(
                    "Registro sem numeroControlePNCP ignorado: %s", registro
                )
                continue
            processados.append(registro)
        return processados

    def gravar_dados(self, registros: Iterable[Dict[str, Any]]) -> None:
        """Grava os registros recebidos (tipicamente de uma única página, ver AC5).

        Soma ao total já gravado em vez de sobrescrevê-lo, pois este método é chamado
        uma vez por página lida com sucesso, não apenas uma vez ao final da execução.
        """
        registros = list(registros)
        if not registros:
            self.logger.debug("Nenhuma contratação para gravar nesta página.")
            return

        cursor = self._conexao_banco.cursor()
        for registro in registros:
            cursor.execute(SQL_MERGE_CONTRATACAO, _parametros_merge(registro))
        self._conexao_banco.commit()
        self.total_gravados += len(registros)
        self.logger.info("Contratações gravadas no banco: %d", len(registros))


def _get_aninhado(registro: Dict[str, Any], *chaves: str) -> Any:
    valor: Any = registro
    for chave in chaves:
        if not isinstance(valor, dict):
            return None
        valor = valor.get(chave)
    return valor


def _parametros_merge(registro: Dict[str, Any]) -> tuple:
    """Monta os parâmetros posicionais do MERGE a partir de um registro da API.

    O número de controle PNCP é usado tanto na cláusula `USING` quanto no `INSERT`,
    por isso aparece duplicado na tupla (ver SQL_MERGE_CONTRATACAO).
    """
    numero_controle = registro.get("numeroControlePNCP")
    valores_comuns = (
        registro.get("numeroCompra"),
        registro.get("anoCompra"),
        registro.get("processo"),
        registro.get("tipoInstrumentoConvocatorioId"),
        registro.get("tipoInstrumentoConvocatorioNome"),
        registro.get("modalidadeId"),
        registro.get("modalidadeNome"),
        registro.get("modoDisputaId"),
        registro.get("modoDisputaNome"),
        registro.get("situacaoCompraId"),
        registro.get("situacaoCompraNome"),
        registro.get("objetoCompra"),
        registro.get("informacaoComplementar"),
        registro.get("srp"),
        _get_aninhado(registro, "amparoLegal", "codigo"),
        _get_aninhado(registro, "amparoLegal", "nome"),
        _get_aninhado(registro, "amparoLegal", "descricao"),
        registro.get("valorTotalEstimado"),
        registro.get("valorTotalHomologado"),
        registro.get("dataAberturaProposta"),
        registro.get("dataEncerramentoProposta"),
        registro.get("dataPublicacaoPncp"),
        registro.get("dataInclusao"),
        registro.get("dataAtualizacao"),
        registro.get("sequencialCompra"),
        _get_aninhado(registro, "orgaoEntidade", "cnpj"),
        _get_aninhado(registro, "orgaoEntidade", "razaosocial"),
        _get_aninhado(registro, "orgaoEntidade", "poderId"),
        _get_aninhado(registro, "orgaoEntidade", "esferaId"),
        _get_aninhado(registro, "unidadeOrgao", "codigoUnidade"),
        _get_aninhado(registro, "unidadeOrgao", "nomeUnidade"),
        _get_aninhado(registro, "unidadeOrgao", "codigoIbge"),
        _get_aninhado(registro, "unidadeOrgao", "municipioNome"),
        _get_aninhado(registro, "unidadeOrgao", "ufSigla"),
        _get_aninhado(registro, "unidadeOrgao", "ufNome"),
        registro.get("usuarioNome"),
        registro.get("linkSistemaOrigem"),
        registro.get("justificativaPresencial"),
    )
    # USING(?) + UPDATE SET(37 campos) + INSERT VALUES(numeroControlePNCP + 37 campos)
    return (numero_controle,) + valores_comuns + (numero_controle,) + valores_comuns
