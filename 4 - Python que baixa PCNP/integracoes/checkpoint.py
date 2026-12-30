"""Arquivo de controle (checkpoint) para recuperação em caso de falha (US-PRJ-3).

Registra em disco, por dia e por modalidade dentro do período configurado, quais
páginas da API do PNCP ainda faltam ser buscadas. Isso permite que, se o processo
for interrompido, a próxima execução retome exatamente de onde parou em vez de
reprocessar o período inteiro (ver AC1-AC5 do card).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


class ArquivoControle:
    """Representa o arquivo de controle (JSON) de progresso de uma execução."""

    def __init__(
        self,
        caminho: Path,
        data_inicial: str,
        data_final: str,
        dados: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.caminho = caminho
        self.dados: Dict[str, Any] = dados if dados is not None else {
            "data_inicial": data_inicial,
            "data_final": data_final,
            "dias": {},
        }

    @classmethod
    def carregar_ou_criar(cls, caminho: Path, data_inicial: str, data_final: str) -> "ArquivoControle":
        """Carrega o arquivo de controle existente para o mesmo período ou cria um novo (AC3).

        Se o arquivo existir mas se referir a outro período (`data_inicial`/`data_final`
        diferentes da execução atual), ele é descartado e uma nova execução começa do
        zero, para evitar retomar progresso de um período diferente por engano.
        """
        if caminho.exists():
            with caminho.open("r", encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
            if dados.get("data_inicial") == data_inicial and dados.get("data_final") == data_final:
                return cls(caminho, data_inicial, data_final, dados)
        return cls(caminho, data_inicial, data_final)

    def _salvar(self) -> None:
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        arquivo_temporario = self.caminho.with_suffix(self.caminho.suffix + ".tmp")
        with arquivo_temporario.open("w", encoding="utf-8") as arquivo:
            json.dump(self.dados, arquivo, ensure_ascii=False, indent=2)
        arquivo_temporario.replace(self.caminho)

    def _info_dia(self, dia: str, criar: bool = True) -> Optional[Dict[str, Any]]:
        dias = self.dados["dias"]
        if dia not in dias:
            if not criar:
                return None
            dias[dia] = {"concluido": False, "modalidades": {}}
        return dias[dia]

    def _info_modalidade(self, dia: str, modalidade: int, criar: bool = True) -> Optional[Dict[str, Any]]:
        info_dia = self._info_dia(dia, criar=criar)
        if info_dia is None:
            return None
        modalidades = info_dia.setdefault("modalidades", {})
        chave = str(modalidade)
        if chave not in modalidades:
            if not criar:
                return None
            modalidades[chave] = {"concluido": False, "paginas_pendentes": []}
        return modalidades[chave]

    def dia_concluido(self, dia: str) -> bool:
        info = self._info_dia(dia, criar=False)
        return bool(info and info.get("concluido", False))

    def modalidade_concluida(self, dia: str, modalidade: int) -> bool:
        info = self._info_modalidade(dia, modalidade, criar=False)
        return bool(info and info.get("concluido", False))

    def proxima_pagina(self, dia: str, modalidade: int) -> int:
        """Página pela qual retomar a leitura da modalidade no dia (AC3/AC5)."""
        info = self._info_modalidade(dia, modalidade, criar=False)
        pendentes = info.get("paginas_pendentes") if info else None
        if not pendentes:
            return 1
        return min(pendentes)

    def registrar_paginas_restantes(
        self, dia: str, modalidade: int, pagina_atual: int, paginas_restantes: int
    ) -> None:
        """Ao receber a 1ª página, grava a lista de páginas restantes a buscar (AC1)."""
        if pagina_atual != 1:
            return
        info = self._info_modalidade(dia, modalidade)
        total_paginas = pagina_atual + paginas_restantes
        pendentes = list(range(pagina_atual + 1, total_paginas + 1))
        info["paginas_pendentes"] = pendentes
        info["concluido"] = not pendentes
        self._salvar()

    def marcar_pagina_concluida(self, dia: str, modalidade: int, pagina: int) -> None:
        """Marca a página (e o dia/modalidade, se for a última) como processada (AC2)."""
        info = self._info_modalidade(dia, modalidade)
        pendentes = info.setdefault("paginas_pendentes", [])
        if pagina in pendentes:
            pendentes.remove(pagina)
        if not pendentes:
            info["concluido"] = True
        self._salvar()

    def marcar_dia_concluido(self, dia: str) -> None:
        info = self._info_dia(dia)
        info["concluido"] = True
        self._salvar()

    def primeiro_dia_pendente(self, dias: List[str]) -> Optional[str]:
        """Primeiro dia do período ainda não concluído; usado para retomar (AC3)."""
        for dia in dias:
            if not self.dia_concluido(dia):
                return dia
        return None

    def concluido(self, dias: List[str]) -> bool:
        return all(self.dia_concluido(dia) for dia in dias)

    def excluir(self) -> None:
        """Remove o arquivo de controle do disco quando o período é 100% lido (AC4)."""
        if self.caminho.exists():
            self.caminho.unlink()
