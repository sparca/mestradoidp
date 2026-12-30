"""Integração responsável por recuperar os itens das contratações do PNCP (PRJ-6).

Endpoint de referência: `GET /v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/itens`
(ver docs/integracao_pncp.md, seção 9 - "Outros serviços de contratação", item
6.3.13 do Manual de Integração do PNCP). Esse endpoint não faz parte da API de
Consultas (`${BASE_URL}` = `https://pncp.gov.br/api/consulta`) usada pelas demais
integrações, mas sim da API pública do PNCP (`https://pncp.gov.br/api/pncp`), e
devolve diretamente uma lista de itens, sem o envelope de paginação
(`data`/`paginasRestantes`) dos outros serviços.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, Iterable, List, Optional

import requests

from .base import IntegracaoBase
from .contratacoes import ErroConsultaPNCP

BASE_URL = "https://pncp.gov.br/api/pncp"
ENDPOINT_TEMPLATE = "/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/itens"

TIMEOUT_SEGUNDOS = 60
MAX_TENTATIVAS = 3
ESPERA_ENTRE_TENTATIVAS_SEGUNDOS = 5

# Máscara do numeroControlePNCP de contratações (docs/integracao_pncp.md, seção 3):
# CNPJ do órgão (14) + marcador "1" + sequencial (6) + ano (4).
_REGEX_NUMERO_CONTROLE = re.compile(
    r"^(?P<cnpj>\d{14})-1-(?P<sequencial>\d{6})/(?P<ano>\d{4})$"
)

SQL_CONTRATACOES_SEM_ITENS = """
SELECT c.numeroControlePNCP
FROM dbo.Contratacoes AS c
WHERE NOT EXISTS (
    SELECT 1 FROM dbo.ContratacoesItens AS i
    WHERE i.numeroControlePNCP = c.numeroControlePNCP
)
ORDER BY c.numeroControlePNCP;
"""

SQL_MERGE_ITEM = """
MERGE dbo.ContratacoesItens AS destino
USING (SELECT ? AS numeroControlePNCP, ? AS numeroItem) AS origem
    ON destino.numeroControlePNCP = origem.numeroControlePNCP
    AND destino.numeroItem = origem.numeroItem
WHEN MATCHED THEN UPDATE SET
    descricao = ?,
    materialOuServico = ?,
    materialOuServicoNome = ?,
    valorUnitarioEstimado = ?,
    valorTotal = ?,
    quantidade = ?,
    unidadeMedida = ?,
    orcamentoSigiloso = ?,
    itemCategoriaId = ?,
    itemCategoriaNome = ?,
    criterioJulgamentoId = ?,
    criterioJulgamentoNome = ?,
    situacaoCompraItem = ?,
    situacaoCompraItemNome = ?,
    tipoBeneficio = ?,
    tipoBeneficioNome = ?,
    incentivoProdutivoBasico = ?,
    dataInclusao = ?,
    dataAtualizacao = ?,
    temResultado = ?,
    informacaoComplementar = ?
WHEN NOT MATCHED THEN INSERT (
    numeroControlePNCP, numeroItem, descricao, materialOuServico,
    materialOuServicoNome, valorUnitarioEstimado, valorTotal, quantidade,
    unidadeMedida, orcamentoSigiloso, itemCategoriaId, itemCategoriaNome,
    criterioJulgamentoId, criterioJulgamentoNome, situacaoCompraItem,
    situacaoCompraItemNome, tipoBeneficio, tipoBeneficioNome,
    incentivoProdutivoBasico, dataInclusao, dataAtualizacao, temResultado,
    informacaoComplementar
) VALUES (
    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
);
"""


class NumeroControlePNCPInvalido(ValueError):
    """numeroControlePNCP fora do formato esperado (CNPJ-1-sequencial/ano)."""


def _decompor_numero_controle(numero_controle_pncp: str) -> Dict[str, str]:
    match = _REGEX_NUMERO_CONTROLE.match((numero_controle_pncp or "").strip())
    if not match:
        raise NumeroControlePNCPInvalido(
            f"numeroControlePNCP inválido: '{numero_controle_pncp}'. "
            "Formato esperado: 99999999999999-1-999999/9999."
        )
    return match.groupdict()


class IntegracaoItensContratacao(IntegracaoBase):
    """Busca e grava os itens de contratações do PNCP.

    Em modo de varredura (`numero_controle_pncp` omitido, AC2), percorre todas as
    contratações já gravadas em `dbo.Contratacoes` sem itens correspondentes; uma
    falha pontual é registrada em log e não interrompe o processamento das demais
    (AC5). Em modo sob demanda (`numero_controle_pncp` informado, AC3), processa
    apenas essa contratação e propaga eventual erro da API para o chamador.
    """

    def __init__(
        self,
        logger: logging.Logger,
        conexao_banco: Any,
        numero_controle_pncp: Optional[str] = None,
        sessao_http: Optional[Any] = None,
        **_ignorados: Any,
    ) -> None:
        super().__init__(logger)
        self._conexao_banco = conexao_banco
        self._numero_controle_pncp = numero_controle_pncp
        self._http = sessao_http or requests

    def buscar_dados(self) -> List[Any]:
        """Busca e grava os itens contratação a contratação.

        A gravação acontece dentro deste método, contratação a contratação, por
        isso devolve lista vazia: assim o fluxo padrão de `IntegracaoBase.executar`
        (que chama `processar_dados`/`gravar_dados` novamente sobre o retorno) não
        grava os registros uma segunda vez (mesmo padrão de `IntegracaoContratacoes`).
        """
        if self._numero_controle_pncp:
            numeros_controle = [self._numero_controle_pncp]
            continuar_em_erro = False
        else:
            numeros_controle = self._buscar_contratacoes_sem_itens()
            continuar_em_erro = True

        for numero_controle in numeros_controle:
            self._processar_contratacao(numero_controle, continuar_em_erro)

        self.logger.info("Itens de contratação lidos da API do PNCP: %d", self.total_lidos)
        return []

    def _buscar_contratacoes_sem_itens(self) -> List[str]:
        cursor = self._conexao_banco.cursor()
        cursor.execute(SQL_CONTRATACOES_SEM_ITENS)
        numeros_controle = [linha[0] for linha in cursor.fetchall()]
        self.logger.info(
            "Contratações pendentes de itens encontradas: %d", len(numeros_controle)
        )
        return numeros_controle

    def _processar_contratacao(self, numero_controle: str, continuar_em_erro: bool) -> None:
        try:
            itens_brutos = self._consultar_itens(numero_controle)
        except (ErroConsultaPNCP, NumeroControlePNCPInvalido) as exc:
            if continuar_em_erro:  # AC5: registra e segue para a próxima contratação
                self.logger.error(
                    "Falha ao buscar itens da contratação %s: %s", numero_controle, exc
                )
                return
            raise

        registros = self.processar_dados(itens_brutos, numero_controle=numero_controle)
        self.gravar_dados(registros)
        self.total_lidos += len(itens_brutos)

    def _consultar_itens(self, numero_controle: str) -> List[Dict[str, Any]]:
        partes = _decompor_numero_controle(numero_controle)
        endpoint = ENDPOINT_TEMPLATE.format(
            cnpj=partes["cnpj"], ano=partes["ano"], sequencial=int(partes["sequencial"])
        )
        return self._requisitar(endpoint) or []

    def _requisitar(self, endpoint: str) -> Optional[List[Dict[str, Any]]]:
        ultimo_erro: Optional[Exception] = None
        for tentativa in range(1, MAX_TENTATIVAS + 1):
            try:
                resposta = self._http.get(
                    f"{BASE_URL}{endpoint}",
                    headers={"accept": "*/*"},
                    timeout=TIMEOUT_SEGUNDOS,
                )
            except requests.RequestException as exc:
                ultimo_erro = exc
                if tentativa == MAX_TENTATIVAS:
                    raise ErroConsultaPNCP(
                        f"Falha de rede ao consultar {endpoint}: {exc}"
                    ) from exc
                self.logger.warning(
                    "Falha de rede ao consultar o PNCP (tentativa %d/%d): %s",
                    tentativa, MAX_TENTATIVAS, exc,
                )
                time.sleep(ESPERA_ENTRE_TENTATIVAS_SEGUNDOS)
                continue

            if resposta.status_code in (204, 404):
                return None  # contratação sem itens cadastrados no PNCP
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
                    f"PNCP retornou status {resposta.status_code} para {endpoint}: "
                    f"{resposta.text[:500]}"
                )
            return resposta.json()

        # Esgotadas as tentativas sem sucesso explícito (não deveria ocorrer, pois os
        # ramos acima sempre retornam ou lançam exceção na última tentativa).
        raise ErroConsultaPNCP(f"Falha ao consultar {endpoint}: {ultimo_erro}")

    def processar_dados(
        self,
        registros: Iterable[Dict[str, Any]],
        numero_controle: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        print('processando dados de itens: ')
        processados = []
        for registro in registros:
            if registro.get("numeroItem") is None:
                self.logger.warning(
                    "Item sem numeroItem ignorado (contratação %s): %s",
                    numero_controle, registro,
                )
                continue
            item = dict(registro)
            item["numeroControlePNCP"] = numero_controle
            processados.append(item)
        return processados

    def gravar_dados(self, registros: Iterable[Dict[str, Any]]) -> None:
        """Grava (upsert) os itens recebidos, tipicamente de uma contratação (AC4)."""
        registros = list(registros)
        if not registros:
            self.logger.debug("Nenhum item de contratação para gravar.")
            return

        cursor = self._conexao_banco.cursor()
        for registro in registros:
            cursor.execute(SQL_MERGE_ITEM, _parametros_merge(registro))
        self._conexao_banco.commit()
        self.total_gravados += len(registros)
        self.logger.info("Itens de contratação gravados no banco: %d", len(registros))


def _parametros_merge(registro: Dict[str, Any]) -> tuple:
    """Monta os parâmetros posicionais do MERGE a partir de um item da API.

    numeroControlePNCP e numeroItem são usados tanto na cláusula `USING` quanto no
    `INSERT`/`UPDATE`, por isso os valores comuns aparecem duplicados na tupla (ver
    SQL_MERGE_ITEM).
    """
    numero_controle = registro.get("numeroControlePNCP")
    numero_item = registro.get("numeroItem")
    valores_comuns = (
        registro.get("descricao"),
        registro.get("materialOuServico"),
        registro.get("materialOuServicoNome"),
        registro.get("valorUnitarioEstimado"),
        registro.get("valorTotal"),
        registro.get("quantidade"),
        registro.get("unidadeMedida"),
        registro.get("orcamentoSigiloso"),
        registro.get("itemCategoriaId"),
        registro.get("itemCategoriaNome"),
        registro.get("criterioJulgamentoId"),
        registro.get("criterioJulgamentoNome"),
        registro.get("situacaoCompraItem"),
        registro.get("situacaoCompraItemNome"),
        registro.get("tipoBeneficio"),
        registro.get("tipoBeneficioNome"),
        registro.get("incentivoProdutivoBasico"),
        registro.get("dataInclusao"),
        registro.get("dataAtualizacao"),
        registro.get("temResultado"),
        registro.get("informacaoComplementar"),
    )
    # USING(2) + UPDATE SET(21 campos) + INSERT VALUES(numeroControlePNCP + numeroItem + 21 campos)
    return (numero_controle, numero_item) + valores_comuns +(numero_controle, numero_item)+ valores_comuns
