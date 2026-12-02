"""Como a automação inicia, lido do automation.yaml na inscrição (modo direto)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from portal_automacoes import trabalhador
from portal_automacoes.manifesto import ManifestoInvalido, comando_de_inicio, comando_do_manifesto


@pytest.mark.parametrize(("entrada", "comando"), [
    ({"type": "python-module", "module": "dominio_folha.pela_janela"}, "python -m dominio_folha.pela_janela"),
    ({"type": "python-function", "module": "eco", "function": "main"}, 'python -c "import eco; eco.main()"'),
    ({"type": "powershell-script", "path": "scripts/rodar.ps1"},
     "powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\rodar.ps1"),
    ({"type": "powershell-script", "path": "rodar.ps1"}, "powershell -NoProfile -ExecutionPolicy Bypass -File .\\rodar.ps1"),
    ({"type": "executable", "path": "bin/Minha Automacao.exe"}, '"bin\\Minha Automacao.exe"'),
])
def test_cada_tipo_de_entrypoint_vira_um_comando(entrada, comando) -> None:
    assert comando_do_manifesto({"entrypoint": entrada}) == comando


def test_direto_comando_vale_no_lugar_do_entrypoint() -> None:
    dados = {"entrypoint": {"type": "python-module", "module": "x"}, "direto": {"comando": " dfolha central trabalhar "}}
    assert comando_do_manifesto(dados) == "dfolha central trabalhar"


@pytest.mark.parametrize("dados", [
    [],
    {},
    {"entrypoint": {"type": "python-module", "module": "x; rm"}},
    {"entrypoint": {"type": "python-function", "module": "x"}},
    {"entrypoint": {"type": "executable", "path": "..\\fora.exe"}},
    {"entrypoint": {"type": "executable", "path": "C:\\Windows\\x.exe"}},
    {"entrypoint": {"type": "browser-playwright"}},
    {"direto": {"comando": "linha\noutra"}},
    {"direto": {"comando": "x" * 501}},
])
def test_manifesto_sem_comando_utilizavel_e_recusado(dados) -> None:
    with pytest.raises(ManifestoInvalido):
        comando_do_manifesto(dados)


def test_sem_automation_yaml_nao_ha_comando(tmp_path) -> None:
    assert comando_de_inicio(tmp_path) is None


def test_le_o_automation_yaml_da_pasta(tmp_path) -> None:
    (tmp_path / "automation.yaml").write_text("entrypoint:\n  type: python-module\n  module: eco\n", encoding="utf-8")
    assert comando_de_inicio(tmp_path) == "python -m eco"
    (tmp_path / "automation.yaml").write_text("isto: [nao fecha", encoding="utf-8")
    with pytest.raises(ManifestoInvalido):
        comando_de_inicio(tmp_path)


def _inscrever(monkeypatch, tmp_path, capsys):
    vistos = {}

    def inscrever(portal, **kw):
        vistos.update(kw)
        return SimpleNamespace(id="dri_1", status_da_inscricao="aprovada")

    monkeypatch.setattr(trabalhador.Instancia, "inscrever", inscrever)
    assert trabalhador.main(["inscrever", "--portal", "https://portal.teste", "--codigo", "ABCD-EFGH-JKLM-NPQR",
                             "--nome", "folha", "--pasta", str(tmp_path)]) == 0
    return vistos, capsys.readouterr()


def test_inscrever_manda_o_comando_do_yaml_ao_portal(monkeypatch, tmp_path, capsys) -> None:
    (tmp_path / "automation.yaml").write_text("entrypoint:\n  type: python-module\n  module: dominio_folha.pela_janela\n",
                                              encoding="utf-8")
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert vistos["inicio"] == "python -m dominio_folha.pela_janela"
    assert "Inicia com: python -m dominio_folha.pela_janela" in saida.out


def test_inscrever_sem_yaml_ou_com_yaml_ruim_segue_sem_comando(monkeypatch, tmp_path, capsys) -> None:
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert vistos["inicio"] is None and "Sem automation.yaml" in saida.out
    (tmp_path / "automation.yaml").write_text("entrypoint:\n  type: browser-playwright\n", encoding="utf-8")
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert vistos["inicio"] is None and "Aviso:" in saida.err
