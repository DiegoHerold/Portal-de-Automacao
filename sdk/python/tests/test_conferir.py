"""``portal-automacoes conferir``: tudo de uma vez, por seção dos critérios, e o veredito certo."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from portal_automacoes.conferir import (CODIGOS_POR_SECAO, ERRO, NO_PORTAL, OK, PULADO, REVISAR, SECOES, conferir,
                                        formatar, secao_do_codigo)
from portal_automacoes.modelo import criar
from portal_automacoes.trabalhador import main

RAIZ_SDK = Path(__file__).resolve().parents[1]
RAIZ_REPO = RAIZ_SDK.parents[1]


@pytest.fixture
def com_sdk_no_caminho(monkeypatch: pytest.MonkeyPatch) -> None:
    """Os processos filhos (pytest do projeto, a automação, a prontidão) acham o SDK deste repositório."""
    atual = os.environ.get("PYTHONPATH")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, [str(RAIZ_SDK), atual])))


def linhas(relatorio, secao: str, situacao: str | None = None) -> list[str]:
    return [l.texto for l in relatorio.secoes[secao] if situacao is None or l.situacao == situacao]


def test_projeto_novo_pode_publicar_e_cada_secao_diz_algo(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "notas"
    criar(pasta, nome="Notas", item="Empresa", modo="segundo_plano", python="3.12")
    relatorio = conferir(pasta)
    assert relatorio.pode_publicar, formatar(relatorio)
    assert relatorio.contar(ERRO) == 0
    assert "competência em 'competencia' (mes_ano)" in linhas(relatorio, "pedido", OK)
    assert "testes do projeto passaram" in linhas(relatorio, "resultado", OK)
    assert "Cada item do job foi feito" in linhas(relatorio, "resultado", OK)
    assert any(t.startswith("prontidão: ") for t in linhas(relatorio, "maquina", OK))
    assert any(t.startswith("pacote: ") for t in linhas(relatorio, "identidade", OK))
    # O que ninguém confere sozinho fica para a pessoa garantir, e o Portal tem o que configurar.
    assert any("pede ajuda a uma pessoa" in t for t in linhas(relatorio, "pessoa", REVISAR))
    assert any(t.startswith("Técnico › Como roda") for t in linhas(relatorio, "portal", NO_PORTAL))
    texto = formatar(relatorio)
    for _, titulo in SECOES:
        assert titulo in texto
    assert texto.rstrip().splitlines()[-2].startswith("Pode publicar")


def test_automacao_de_tela_so_roda_quando_pedem(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "tela"
    criar(pasta, modo="tela", python="3.12")
    sem = conferir(pasta, prontidao=False, pytest=False)
    assert any("abre o programa de verdade" in t for t in linhas(sem, "resultado", PULADO))
    assert not any(t == "Cada item do job foi feito" for t in linhas(sem, "resultado"))
    # Tela sem fechar nada ao cancelar: alguém precisa olhar.
    assert "nada fecha o programa ou o navegador ao cancelar" in linhas(sem, "parar", REVISAR)
    com = conferir(pasta, rodar=True, prontidao=False, pytest=False)
    assert "Cada item do job foi feito" in linhas(com, "resultado", OK)


def test_erro_do_validador_impede_e_pula_os_testes(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "quebrada"
    criar(pasta, python="3.12")
    yaml = pasta / "automation.yaml"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("module: quebrada.principal", "module: quebrada.nao_existe"),
                    encoding="utf-8")
    relatorio = conferir(pasta, prontidao=False)
    assert not relatorio.pode_publicar
    assert any(l.codigo == "ENTRADA_NAO_ENCONTRADA" for l in relatorio.secoes["identidade"])
    assert any("corrija antes os erros do validador" in t for t in linhas(relatorio, "resultado", PULADO))
    assert formatar(relatorio).rstrip().endswith("erro(s).")


def test_competencia_com_outro_nome_e_apontada_no_pedido(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "mes"
    criar(pasta, python="3.12")
    yaml = pasta / "automation.yaml"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("- chave: competencia", "- chave: mes_de_referencia"),
                    encoding="utf-8")
    relatorio = conferir(pasta, rodar=False, prontidao=False, pytest=False)
    achado = next(l for l in relatorio.secoes["pedido"] if l.codigo == "COMPETENCIA_COM_OUTRO_NOME")
    assert "mes_de_referencia" in achado.texto and achado.detalhe == "automation.yaml:22"
    assert relatorio.pode_publicar  # aviso: não impede


def test_arquivo_entregue_aparece_no_resultado(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "entrega"
    criar(pasta, python="3.12")
    principal = pasta / "entrega" / "principal.py"
    principal.write_text(principal.read_text(encoding="utf-8").replace(
        '        a.resumo(f"competência {competencia} feita")',
        '        saida = a.pasta_de_dados() / f"{item.chave}.txt"\n'
        '        saida.parent.mkdir(parents=True, exist_ok=True)\n'
        '        saida.write_text("ok", encoding="utf-8")\n'
        '        a.arquivo(saida)\n'
        '        a.resumo(f"competência {competencia} feita")'), encoding="utf-8")
    relatorio = conferir(pasta, prontidao=False, pytest=False)
    assert "1 arquivo(s) entregue(s) ao Portal: 1.txt" in linhas(relatorio, "resultado", OK), formatar(relatorio)


def test_json_tem_todas_as_secoes_e_o_comando_sai_com_o_veredito(tmp_path: Path, com_sdk_no_caminho: None,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    pasta = tmp_path / "json_ok"
    criar(pasta, python="3.12")
    assert main(["conferir", str(pasta), "--json", "--sem-prontidao", "--sem-pytest"]) == 0
    dados = json.loads(capsys.readouterr().out)
    assert dados["pode_publicar"] is True
    assert [s["chave"] for s in dados["secoes"]] == [chave for chave, _ in SECOES]


def test_codigos_de_cada_secao_existem_no_validador() -> None:
    fontes = [RAIZ_SDK / "portal_automacoes" / nome for nome in
              ("conformidade/regras.py", "pacote.py", "dependencias.py")]
    existentes = {c for f in fontes for c in re.findall(r'Achado\(\s*"([A-Z_]+)"', f.read_text(encoding="utf-8"))}
    for secao, codigos in CODIGOS_POR_SECAO.items():
        assert codigos <= existentes, (secao, codigos - existentes)
    assert secao_do_codigo("DEPENDENCIA_SEM_HASH") == "identidade"
