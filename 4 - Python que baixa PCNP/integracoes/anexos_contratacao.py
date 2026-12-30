"""Integração responsável por baixar e armazenar em disco os anexos (documentos)
das contratações do PNCP (PRJ-7).

Endpoints de referência (ver docs/integracao_pncp.md, seção 9, item 6.3.8 do Manual
de Integração do PNCP):

- `GET /v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/arquivos` — lista os metadados
  dos documentos publicados para a contratação (inclui `sequencialDocumento` e
  `titulo`).
- `GET /v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/arquivos/{sequencialDocumento}`
  — baixa o conteúdo binário de um documento específico.

Assim como `itens_contratacao.py` (PRJ-6), esses endpoints fazem parte da API
pública do PNCP (`https://pncp.gov.br/api/pncp`), não da API de Consultas usada
por `IntegracaoContratacoes`.
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import requests

from .base import IntegracaoBase
from .contratacoes import ErroConsultaPNCP
from .itens_contratacao import NumeroControlePNCPInvalido, _decompor_numero_controle

BASE_URL = "https://pncp.gov.br/api/pncp"
ENDPOINT_LISTA_TEMPLATE = "/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/arquivos"
ENDPOINT_ARQUIVO_TEMPLATE = (
    "/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/arquivos/{sequencial_documento}"
)

TIMEOUT_SEGUNDOS = 60
MAX_TENTATIVAS = 3
ESPERA_ENTRE_TENTATIVAS_SEGUNDOS = 5

DIRETORIO_ANEXOS_PADRAO = "./anexos_contratacoes"

SQL_TODAS_CONTRATACOES = """
SELECT numeroControlePNCP
FROM dbo.Contratacoes
ORDER BY numeroControlePNCP;
"""

# Caracteres inválidos em nomes de arquivo/diretório nos sistemas de arquivos usuais.
_CARACTERES_INVALIDOS_NOME = re.compile(r'[\\/:*?"<>|]')


def _nome_diretorio_contratacao(numero_controle_pncp: str) -> str:
    """Converte o numeroControlePNCP em um nome de diretório válido (AC2).

    O numeroControlePNCP contém '/' (separador do ano), inválido como nome de um
    único nível de diretório; o caractere é substituído por '-' para preservar o
    código legível (ex.: '01612612000106-1-000001-2024').
    """
    return _CARACTERES_INVALIDOS_NOME.sub("-", (numero_controle_pncp or "").strip())


def _nome_arquivo_seguro(titulo: Optional[str], sequencial_documento: int) -> str:
    """Sanitiza o título do documento retornado pela API para uso como nome de arquivo."""
    nome_limpo = _CARACTERES_INVALIDOS_NOME.sub("_", (titulo or "").strip())
    return nome_limpo or f"documento_{sequencial_documento}"


class IntegracaoAnexosContratacao(IntegracaoBase):
    """Baixa e grava em disco os anexos (documentos) de contratações do PNCP.

    Em modo de varredura (`numero_controle_pncp` omitido), percorre todas as
    contratações já gravadas em `dbo.Contratacoes`; uma falha pontual é registrada
    em log e não interrompe o processamento das demais (AC5). Em modo sob demanda
    (`numero_controle_pncp` informado), processa apenas essa contratação e propaga
    eventual erro da API para o chamador (mesmo padrão de
    `IntegracaoItensContratacao`, PRJ-6).
    """

    def __init__(
        self,
        logger: logging.Logger,
        conexao_banco: Any,
        numero_controle_pncp: Optional[str] = None,
        diretorio_anexos: Optional[Any] = None,
        sessao_http: Optional[Any] = None,
        **_ignorados: Any,
    ) -> None:
        super().__init__(logger)
        self._conexao_banco = conexao_banco
        self._numero_controle_pncp = numero_controle_pncp
        self._diretorio_anexos = Path(diretorio_anexos or DIRETORIO_ANEXOS_PADRAO)
        self._http = sessao_http or requests

    def buscar_dados(self) -> List[Any]:
        """Baixa os anexos contratação a contratação.

        A gravação em disco acontece dentro deste método, por isso devolve lista
        vazia: assim o fluxo padrão de `IntegracaoBase.executar` (que chama
        `processar_dados`/`gravar_dados` novamente sobre o retorno) não repete o
        processamento (mesmo padrão de `IntegracaoContratacoes`/
        `IntegracaoItensContratacao`).
        """
        if self._numero_controle_pncp:
            numeros_controle = [self._numero_controle_pncp]
            continuar_em_erro = False
        else:
            numeros_controle = self._buscar_todas_contratacoes()
            continuar_em_erro = True

        for numero_controle in numeros_controle:
            self._processar_contratacao(numero_controle, continuar_em_erro)

        self.logger.info("Anexos de contratação lidos da API do PNCP: %d", self.total_lidos)
        return []

    def _buscar_todas_contratacoes(self) -> List[str]:
        cursor = self._conexao_banco.cursor()
        cursor.execute(SQL_TODAS_CONTRATACOES)
        numeros_controle = [linha[0] for linha in cursor.fetchall()]
        self.logger.info(
            "Contratações encontradas para recuperação de anexos: %d", len(numeros_controle)
        )
        return numeros_controle

    def _processar_contratacao(self, numero_controle: str, continuar_em_erro: bool) -> None:
        try:
            documentos = self._consultar_documentos(numero_controle)
        except (ErroConsultaPNCP, NumeroControlePNCPInvalido) as exc:
            if continuar_em_erro:  # AC5: registra e segue para a próxima contratação
                self.logger.error(
                    "Falha ao buscar anexos da contratação %s: %s", numero_controle, exc
                )
                return
            raise

        if not documentos:
            return  # AC4: sem anexos publicados, nenhum diretório é criado

        self.total_lidos += len(documentos)
        self._baixar_documentos(numero_controle, documentos)

    def _consultar_documentos(self, numero_controle: str) -> List[Dict[str, Any]]:
        partes = _decompor_numero_controle(numero_controle)
        endpoint = ENDPOINT_LISTA_TEMPLATE.format(
            cnpj=partes["cnpj"], ano=partes["ano"], sequencial=int(partes["sequencial"])
        )
        return self._requisitar_lista(endpoint) or []

    def _baixar_documentos(
        self, numero_controle: str, documentos: Iterable[Dict[str, Any]]
    ) -> None:
        partes = _decompor_numero_controle(numero_controle)
        diretorio_contratacao = self._diretorio_anexos / _nome_diretorio_contratacao(
            numero_controle
        )
        diretorio_criado = False
        total_salvos = 0

        for documento in documentos:
            sequencial_documento = documento.get("sequencialDocumento")
            if sequencial_documento is None:
                self.logger.warning(
                    "Documento sem sequencialDocumento ignorado (contratação %s): %s",
                    numero_controle, documento,
                )
                continue

            endpoint_arquivo = ENDPOINT_ARQUIVO_TEMPLATE.format(
                cnpj=partes["cnpj"], ano=partes["ano"], sequencial=int(partes["sequencial"]),
                sequencial_documento=sequencial_documento,
            )
            try:
                conteudo = self._requisitar_binario(endpoint_arquivo)
            except ErroConsultaPNCP as exc:
                # AC5: falha em um anexo específico não interrompe os demais.
                self.logger.error(
                    "Falha ao baixar anexo %s da contratação %s: %s",
                    sequencial_documento, numero_controle, exc,
                )
                continue

            if not diretorio_criado:
                diretorio_contratacao.mkdir(parents=True, exist_ok=True)  # AC2
                diretorio_criado = True

            nome_arquivo = _nome_arquivo_seguro(documento.get("titulo"), sequencial_documento)
            (diretorio_contratacao / nome_arquivo).write_bytes(conteudo)
            total_salvos += 1

        self.total_gravados += total_salvos
        self.logger.info(
            "Anexos gravados em disco para a contratação %s: %d", numero_controle, total_salvos
        )

    def _requisitar_lista(self, endpoint: str) -> Optional[List[Dict[str, Any]]]:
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
                return None  # contratação sem anexos publicados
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

        raise ErroConsultaPNCP(f"Falha ao consultar {endpoint}: {ultimo_erro}")

    def _requisitar_binario(self, endpoint: str) -> bytes:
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
                        f"Falha de rede ao baixar {endpoint}: {exc}"
                    ) from exc
                self.logger.warning(
                    "Falha de rede ao baixar anexo do PNCP (tentativa %d/%d): %s",
                    tentativa, MAX_TENTATIVAS, exc,
                )
                time.sleep(ESPERA_ENTRE_TENTATIVAS_SEGUNDOS)
                continue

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
                    f"{resposta.text[:500] if hasattr(resposta, 'text') else ''}"
                )
            return resposta.content

        raise ErroConsultaPNCP(f"Falha ao baixar {endpoint}: {ultimo_erro}")

    def processar_dados(self, registros: Iterable[Any]) -> Iterable[Any]:
        """Não utilizado: o processamento ocorre dentro de `buscar_dados` (ver docstring)."""
        return registros

    def gravar_dados(self, registros: Iterable[Any]) -> None:
        """Não utilizado: a gravação em disco ocorre dentro de `buscar_dados` (ver docstring)."""
        return None
