"""A pasta de dados persistente (0.12.0; Agent 0.5.0): fora do pacote assinado, entregue em PORTAL_PASTA_DE_DADOS."""

from __future__ import annotations

from pathlib import Path

from portal_automacoes import Automacao
from portal_automacoes.configuracao import PASTA_DE_DADOS, pasta_de_dados


def test_na_maquina_vem_do_agent(tmp_path: Path) -> None:
    dados = tmp_path / "ProgramData" / "dados-das-automacoes" / "dominio.integracao_contabil"
    pasta = pasta_de_dados({PASTA_DE_DADOS: str(dados), "PORTAL_PASTA_DA_AUTOMACAO": str(tmp_path / "pacote")})
    assert pasta == dados
    assert pasta.is_dir()
    assert not (tmp_path / "pacote" / "dados").exists()


def test_fora_do_agent_e_a_pasta_dados_do_projeto(tmp_path: Path) -> None:
    pasta = pasta_de_dados({"PORTAL_PASTA_DA_AUTOMACAO": str(tmp_path)})
    assert pasta == tmp_path / "dados"
    assert pasta.is_dir()


def test_sem_criar_nao_toca_no_disco(tmp_path: Path) -> None:
    pasta = pasta_de_dados({PASTA_DE_DADOS: str(tmp_path / "x")}, criar=False)
    assert pasta == tmp_path / "x"
    assert not pasta.exists()


def test_a_automacao_entrega_a_mesma(tmp_path: Path) -> None:
    dados = tmp_path / "dados-da-automacao"
    a = Automacao.conectar(ambiente={"PORTAL_MODO": "desligado", PASTA_DE_DADOS: str(dados),
                                     "PORTAL_REGISTRO_ARQUIVO": str(tmp_path / "registro.jsonl"),
                                     "PORTAL_FILA_DIR": str(tmp_path / "fila")})
    try:
        assert a.pasta_de_dados() == dados
        assert dados.is_dir()
    finally:
        a.fechar()
