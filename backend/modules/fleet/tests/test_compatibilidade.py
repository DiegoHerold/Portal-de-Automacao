"""Compatibilidade da máquina com a versão, requisitos do estado desejado e estados da distribuição (Fase 3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from modules.fleet.domain import distribuicao as dist
from modules.fleet.domain.compatibilidade import (
    A_CONFERIR,
    CADASTRE,
    COMPATIVEL,
    COMPATIVEL_COM_INSTALACAO,
    IMPEDITIVO,
    INCOMPATIVEL,
    INSTALAR,
    INTERVENCAO,
    NAO_VERIFICADA,
    OFFLINE,
    OK,
    OPCIONAL_AUSENTE,
    REQUER_INTERVENCAO,
    MaquinaAvaliada,
    avaliar,
)
from modules.fleet.domain.requisitos import (
    ComponenteConhecido,
    exigencias_da_versao,
    modo_do_manifesto,
    programas_do_manifesto,
    requisitos_para_o_agent,
)

AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)

COMPONENTES = {
    "excel": ComponenteConhecido("excel", "Microsoft Excel", ({"tipo": "executavel", "padrao": "excel.exe"},),
                                 "manual", "Peça a licença ao TI."),
    "dominio": ComponenteConhecido("dominio", "Domínio Contábil", ({"tipo": "programa", "padrao": "^Dom[ií]nio"},)),
    "vcredist": ComponenteConhecido("vcredist", "Visual C++", ({"tipo": "programa", "padrao": "Visual C\\+\\+ 2015"},),
                                    "portal"),
    "desligado": ComponenteConhecido("desligado", "Antigo", ({"tipo": "executavel", "padrao": "x.exe"},), ativo=False),
}


def _perfil(**mudancas) -> dict:
    perfil = {
        "operating_system": "Windows 11 Pro", "architecture": "x64", "total_memory_mb": 16384,
        "interactive_session_supported": True,
        "inventario": {
            "programas": [{"nome": "Microsoft Visual C++ 2015-2022 Redistributable (x64)", "versao": "14.40.33810.0"}],
            "executaveis": [{"nome": "EXCEL.EXE", "versao": "16.0.18129.20158"}],
            "runtimes": [{"chave": "python", "versao": "3.12.10", "origem": "portal"}],
            "servicos": [], "drivers_odbc": [], "automacoes": [],
        },
    }
    perfil.update(mudancas)
    return perfil


def _exigencias(manifesto: dict | None = None, *, python: str | None = None, publicado: bool = False):
    return exigencias_da_versao(manifesto or {}, COMPONENTES, python=python, python_publicado=publicado)


def _maquina(perfil: dict | None = None, *, online: bool = True, idade: timedelta = timedelta(minutes=5)) -> MaquinaAvaliada:
    return MaquinaAvaliada(online, perfil, AGORA - idade if perfil is not None else None)


def _situacoes(avaliacao) -> dict[str, str]:
    return {m["requisito"]: m["situacao"] for m in avaliacao.motivos}


def test_compativel_quando_tudo_esta_na_maquina() -> None:
    manifesto = {"requisitos": {"programas": [{"id": "excel", "versao": ">=16"}]}}
    avaliacao = avaliar(_exigencias(manifesto, python="3.12.10", publicado=True), _maquina(_perfil()), AGORA)
    assert avaliacao.classe == COMPATIVEL
    assert _situacoes(avaliacao) == {"Microsoft Excel": OK, "Python 3.12.10": OK}


def test_com_instalacao_python_publicado_e_componente_do_portal() -> None:
    perfil = _perfil()
    perfil["inventario"] = {**perfil["inventario"], "runtimes": [], "programas": []}
    manifesto = {"requisitos": {"programas": ["vcredist"]}}
    avaliacao = avaliar(_exigencias(manifesto, python="3.13.1", publicado=True), _maquina(perfil), AGORA)
    assert avaliacao.classe == COMPATIVEL_COM_INSTALACAO
    assert _situacoes(avaliacao) == {"Python 3.13.1": INSTALAR, "Visual C++": INSTALAR}


@pytest.mark.parametrize("manifesto, python, publicado, requisito, detalhe", [
    ({"requisitos": {"programas": [{"id": "excel", "versao": ">=17"}]}}, None, False, "Microsoft Excel", "fora da faixa"),
    ({"requisitos": {"programas": ["dominio"]}}, None, False, "Domínio Contábil", "Não encontrado"),
    ({"requisitos": {"programas": ["sap-gui"]}}, None, False, "sap-gui", CADASTRE),
    ({}, "3.11.9", False, "Python 3.11.9", "não está publicado"),
])
def test_requer_intervencao(manifesto, python, publicado, requisito, detalhe) -> None:
    avaliacao = avaliar(_exigencias(manifesto, python=python, publicado=publicado), _maquina(_perfil()), AGORA)
    assert avaliacao.classe == REQUER_INTERVENCAO
    motivo = next(m for m in avaliacao.motivos if m["requisito"] == requisito)
    assert motivo["situacao"] == INTERVENCAO and detalhe in motivo["detalhe"]


def test_intervencao_manual_traz_as_instrucoes_do_catalogo() -> None:
    manifesto = {"requisitos": {"programas": [{"id": "excel", "versao": ">=17"}]}}
    avaliacao = avaliar(_exigencias(manifesto), _maquina(_perfil()), AGORA)
    assert "Peça a licença ao TI." in avaliacao.motivos[0]["detalhe"]


@pytest.mark.parametrize("manifesto, perfil, requisito", [
    ({"compatibility": {"os": ["linux"]}}, _perfil(), "sistema"),
    ({"compatibility": {"architectures": ["arm64"]}}, _perfil(), "arquitetura"),
    ({"resources": {"memory_mb": 32768}}, _perfil(), "memória"),
    ({"execution": {"mode": "tela"}}, _perfil(interactive_session_supported=False), "sessão interativa"),
    ({"entrypoint": {"type": "browser-playwright"}}, _perfil(interactive_session_supported=False), "sessão interativa"),
])
def test_incompativel(manifesto, perfil, requisito) -> None:
    avaliacao = avaliar(_exigencias(manifesto), _maquina(perfil), AGORA)
    assert avaliacao.classe == INCOMPATIVEL and avaliacao.incompativel
    assert _situacoes(avaliacao)[requisito] == IMPEDITIVO
    assert avaliacao.impeditivos()[0]["requisito"] == requisito


def test_offline_vence_e_os_motivos_saem_do_ultimo_inventario() -> None:
    manifesto = {"compatibility": {"os": ["linux"]}}
    avaliacao = avaliar(_exigencias(manifesto), _maquina(_perfil(), online=False), AGORA)
    assert avaliacao.classe == OFFLINE
    assert _situacoes(avaliacao)["sistema"] == IMPEDITIVO
    assert avaliacao.incompativel  # bloqueia mesmo offline: o impeditivo vem do inventário


def test_offline_sem_inventario() -> None:
    avaliacao = avaliar(_exigencias(), _maquina(None, online=False), AGORA)
    assert avaliacao.classe == OFFLINE
    assert avaliacao.motivos[0]["situacao"] == A_CONFERIR


def test_nao_verificada_sem_inventario_ou_com_mais_de_24h() -> None:
    assert avaliar(_exigencias(), _maquina(None), AGORA).classe == NAO_VERIFICADA
    sem_bloco = _perfil()
    del sem_bloco["inventario"]
    assert avaliar(_exigencias(), _maquina(sem_bloco), AGORA).classe == NAO_VERIFICADA
    velho = avaliar(_exigencias(), _maquina(_perfil(), idade=timedelta(hours=25)), AGORA)
    assert velho.classe == NAO_VERIFICADA


def test_a_conferir_e_opcional_ausente_nao_mudam_a_classe() -> None:
    manifesto = {"requisitos": {"programas": [{"id": "dominio", "obrigatorio": False}, "desligado"],
                                "acessos": ["https://sefaz.rs.gov.br"]}}
    perfil = _perfil()
    del perfil["interactive_session_supported"]
    avaliacao = avaliar(_exigencias({**manifesto, "execution": {"mode": "tela"}}), _maquina(perfil), AGORA)
    situacoes = _situacoes(avaliacao)
    assert situacoes["Domínio Contábil"] == OPCIONAL_AUSENTE
    assert situacoes["https://sefaz.rs.gov.br"] == A_CONFERIR
    assert situacoes["sessão interativa"] == A_CONFERIR
    # componente desativado: não conferido; obrigatório → intervenção
    assert situacoes["Antigo"] == INTERVENCAO
    assert avaliacao.classe == REQUER_INTERVENCAO


def test_requisitos_para_o_agent() -> None:
    manifesto = {"execution": {"mode": "interactive"},
                 "requisitos": {"programas": ["excel", {"id": "dominio", "versao": ">=10", "obrigatorio": False},
                                              "fora-do-catalogo", "desligado", "excel", "Maiuscula"],
                                "acessos": ["https://sefaz.rs.gov.br", "sql.local:1433", "ftp://x"]}}
    requisitos = requisitos_para_o_agent(manifesto, COMPONENTES)
    assert requisitos == {
        "modo": "tela",
        "programas": [
            {"chave": "excel", "nome": "Microsoft Excel", "obrigatorio": True,
             "regras": [{"tipo": "executavel", "padrao": "excel.exe"}]},
            {"chave": "dominio", "nome": "Domínio Contábil", "versao": ">=10", "obrigatorio": False,
             "regras": [{"tipo": "programa", "padrao": "^Dom[ií]nio"}]},
            {"chave": "fora-do-catalogo", "obrigatorio": True, "regras": []},
            {"chave": "desligado", "nome": "Antigo", "obrigatorio": True, "regras": []},
        ],
        "acessos": ["https://sefaz.rs.gov.br", "sql.local:1433"],
    }
    assert requisitos_para_o_agent({"execution": {"mode": "tela"}}, COMPONENTES) is None
    assert modo_do_manifesto({"execution": {"mode": "background"}}) == "segundo_plano"
    assert programas_do_manifesto({"requisitos": {"programas": "excel"}}) == []


def test_estados_da_distribuicao() -> None:
    assert dist.situacao(["pronta", "pronta"], cancelada=False) == dist.CONCLUIDA
    assert dist.situacao(["pronta", "baixando"], cancelada=False) == dist.EM_ANDAMENTO
    assert dist.situacao(["pronta", "falhou"], cancelada=False) == dist.COM_PROBLEMAS
    assert dist.situacao(["baixando"], cancelada=True) == dist.SITUACAO_CANCELADA
    assert dist.contagem(["na_fila", "na_fila", "pronta"]) == {"na_fila": 2, "pronta": 1}
    historico: list = []
    for i in range(60):
        historico = dist.com_historico(historico, "baixando", AGORA, f"passo {i}")
    assert len(historico) == dist.MAXIMO_NO_HISTORICO and historico[-1]["detalhe"] == "passo 59"


def test_maquinas_da_distribuicao() -> None:
    assert dist.conferir_maquinas(["m1", "m2"]) == ["m1", "m2"]
    with pytest.raises(dist.DistribuicaoInvalida, match="de 1 a 200"):
        dist.conferir_maquinas([])
    with pytest.raises(dist.DistribuicaoInvalida, match="de 1 a 200"):
        dist.conferir_maquinas([f"m{i}" for i in range(201)])
    with pytest.raises(dist.DistribuicaoInvalida, match="mais de uma vez"):
        dist.conferir_maquinas(["m1", "m1"])


def test_mudanca_pelo_andamento() -> None:
    assert dist.mudanca_pelo_andamento({"state": "baixando", "progresso": 40})["progresso"] == 40
    assert dist.mudanca_pelo_andamento({"state": "ok"})["estado"] == dist.PRONTA
    nao_atende = dist.mudanca_pelo_andamento({"state": "nao_atende", "motivos": [{"requisito": "excel", "detalhe": "x"}]})
    assert nao_atende["estado"] == dist.NAO_ATENDE and nao_atende["motivos"] == [{"requisito": "excel", "detalhe": "x"}]
    falhou = dist.mudanca_pelo_andamento({"state": "falhou", "error_code": "SIGNATURE_INVALID"})
    assert falhou["erro_codigo"] == "SIGNATURE_INVALID" and "SIGNATURE_INVALID" in falhou["erro"]
    assert dist.mudanca_pelo_andamento({"state": "aguardando_maquina_livre"}) is None
