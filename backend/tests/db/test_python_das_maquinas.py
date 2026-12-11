"""Área Runtimes › Python das máquinas (Agent 0.5.0, ADR-068) de ponta a ponta na API, com o banco de teste e a pasta
dos runtimes da suíte (``AGENT_RUNTIMES_DIR``, nunca ``agent/runtimes`` do repositório): preparar do arquivo oficial,
assinar com a chave do Portal e uma senha, descontinuar e reativar, descartar, quem usa e os problemas."""

from __future__ import annotations

import io
import json
import os
import tarfile
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import text

from modules.catalog.application import runtimes as aplicacao
from tests.db.confianca_de_teste import CONTEUDO, garantir_declaracao, key_id
from tests.db.semente import automacao, novo
from tests.db.test_publicacao import SENHA_DA_CHAVE, chave_no_portal  # noqa: F401 - fixture
from tests.db.test_times_e_maquinas import _pessoa, com_login

API = "/api/v1/runtimes/python-das-maquinas"


def _arquivo_oficial(versao: str, *, sem_python: bool = False, link_para_fora: bool = False) -> bytes:
    """Um ``install_only.tar.gz`` de mentira com a forma do oficial (nada é executado no Portal)."""
    arquivos = {
        "python/include/patchlevel.h": f'#define PY_MAJOR_VERSION 3\n#define PY_VERSION "{versao}"\n'.encode(),
        "python/Lib/os.py": b"# os\n",
        "python/Lib/ensurepip/_bundled/pip-24.0-py3-none-any.whl": b"wheel do pip",
        "python/Lib/site-packages/README.txt": b"fora do runtime",
        "python/Lib/__pycache__/os.cpython-312.pyc": b"fora do runtime",
        "python/DLLs/_ssl.pyd": b"dll",
    }
    if not sem_python:
        arquivos["python/python.exe"] = b"MZ executavel de mentira"
    saida = io.BytesIO()
    with tarfile.open(fileobj=saida, mode="w:gz") as tar:
        for nome, conteudo in arquivos.items():
            info = tarfile.TarInfo(nome)
            info.size = len(conteudo)
            tar.addfile(info, io.BytesIO(conteudo))
        if link_para_fora:
            info = tarfile.TarInfo("python/Lib/fora")
            info.type = tarfile.SYMTYPE
            info.linkname = "../../../../fora-do-portal"
            tar.addfile(info)
    return saida.getvalue()


def _preparar(cliente, versao: str, conteudo: bytes, nome: str = "cpython-install_only.tar.gz", **kwargs):
    return cliente.post(f"{API}/preparar", data={"versao": versao}, files={"arquivo": (nome, conteudo, "application/gzip")},
                        **kwargs)


def _versao(cliente, versao: str) -> dict:
    lista = cliente.get(API)
    assert lista.status_code == 200, lista.text
    return next(v for v in lista.json()["versoes"] if v["versao"] == versao)


@pytest.fixture
def pasta_dos_runtimes() -> Path:
    return Path(os.environ["AGENT_RUNTIMES_DIR"])


def test_preparar_assinar_descontinuar_e_quem_usa(cliente, sessao, chave_no_portal, pasta_dos_runtimes) -> None:  # noqa: F811
    garantir_declaracao(sessao)
    versao = "3.12.97"
    # recusas do preparo: nada fica na pasta
    assert _preparar(cliente, "3.12", _arquivo_oficial(versao)).json()["erro"].startswith("Informe a versão exata")
    errada = _preparar(cliente, versao, _arquivo_oficial("3.12.96"))
    assert errada.status_code == 422 and "é do Python 3.12.96, não 3.12.97" in errada.json()["erro"]
    assert "python/python.exe" in _preparar(cliente, versao, _arquivo_oficial(versao, sem_python=True)).json()["erro"]
    fora = _preparar(cliente, versao, _arquivo_oficial(versao, link_para_fora=True))
    assert fora.status_code == 422 and "Não deu para abrir o arquivo" in fora.json()["erro"]
    assert not (pasta_dos_runtimes / "python" / versao).exists()
    assert not [p for p in pasta_dos_runtimes.glob(".preparo-*")], "a pasta temporária ficou para trás"

    # uma automação distribuída precisa desse Python antes de ele existir: aparece como problema
    machine_id = novo("mch")
    sessao.execute(text("INSERT INTO machines (id, name) VALUES (:i, 'MAQ-TESTE')"), {"i": machine_id})
    automation_id, version_id = automacao(sessao)
    sessao.execute(text("INSERT INTO preparos_de_automacao (machine_id, automation_version_id, python) VALUES (:m, :v, :p)"),
                   {"m": machine_id, "v": version_id, "p": versao})
    sessao.commit()
    problemas = [p for p in cliente.get(API).json()["problemas"] if p["python"] == versao]
    assert problemas and problemas[0]["codigo"] == "RUNTIME_UNAVAILABLE" and "não existe na área Runtimes" in problemas[0]["mensagem"]
    assert problemas[0]["maquinas"] == ["MAQ-TESTE"] and problemas[0]["erro_explicado"]["o_que_fazer"]

    preparado = _preparar(cliente, versao, _arquivo_oficial(versao), nome="cpython-3.12.97-install_only.tar.gz")
    assert preparado.status_code == 201, preparado.text
    corpo = preparado.json()
    assert corpo["situacao"] == "aguardando_assinatura" and corpo["preparo"]["origem"]["arquivo"] == "cpython-3.12.97-install_only.tar.gz"
    with zipfile.ZipFile(pasta_dos_runtimes / "python" / versao / "runtime.zip") as zip_:
        assert sorted(zip_.namelist()) == ["DLLs/_ssl.pyd", "Lib/ensurepip/_bundled/pip-24.0-py3-none-any.whl", "Lib/os.py",
                                           "python.exe"]
    assert _preparar(cliente, versao, _arquivo_oficial(versao)).json()["codigo"] == "JA_PREPARADA"
    pendente = _versao(cliente, versao)
    assert pendente["situacao"] == "aguardando_assinatura" and pendente["automacoes"][0]["automation_id"] == automation_id
    assert "está preparado mas ainda não foi assinado" in next(p for p in cliente.get(API).json()["problemas"]
                                                             if p["python"] == versao)["mensagem"]

    # assinar: senha errada não grava nada; a certa grava e a versão passa na conferência de quem entrega às máquinas
    errada = cliente.post(f"{API}/{versao}/assinar", json={"senha": "senha errada"})
    assert errada.status_code == 422 and errada.json()["codigo"] == "SENHA_INCORRETA"
    assert not (pasta_dos_runtimes / "python" / versao / "manifesto-assinado.json").exists()
    assinada = cliente.post(f"{API}/{versao}/assinar", json={"senha": SENHA_DA_CHAVE})
    assert assinada.status_code == 200, assinada.text
    assert assinada.json()["situacao"] == "pronto" and assinada.json()["key_id"] == key_id(CONTEUDO)
    assert not (pasta_dos_runtimes / "python" / versao / "manifesto-pendente.json").exists()
    from modules.catalog.infrastructure.publicacao import montar_runtimes

    assert montar_runtimes(sessao).conferir("python", versao).valido
    assert cliente.post(f"{API}/{versao}/assinar", json={"senha": SENHA_DA_CHAVE}).json()["codigo"] == "JA_PUBLICADA"
    assert not [p for p in cliente.get(API).json()["problemas"] if p["python"] == versao]

    # descontinuar: a versão sai das máquinas novas (a conferência recusa) e volta ao reativar
    descontinuada = cliente.post(f"{API}/{versao}/descontinuar", json={"motivo": "trocado pelo 3.12.98"})
    assert descontinuada.status_code == 200 and descontinuada.json()["situacao"] == "descontinuado"
    assert descontinuada.json()["descontinuado"]["motivo"] == "trocado pelo 3.12.98"
    assert montar_runtimes(sessao).conferir("python", versao).recusa == "DESCONTINUADO"
    assert "foi descontinuado" in next(p for p in cliente.get(API).json()["problemas"] if p["python"] == versao)["mensagem"]
    assert cliente.post(f"{API}/{versao}/reativar").json()["situacao"] == "pronto"
    assert montar_runtimes(sessao).conferir("python", versao).valido
    assert cliente.delete(f"{API}/{versao}/preparo").json()["codigo"] == "JA_PUBLICADA"

    # a auditoria tem cada passo, nunca a senha
    sessao.expire_all()
    acoes = [linha[0] for linha in sessao.execute(text(
        "SELECT action FROM audit_events WHERE resource_type = 'runtime' AND resource_id = :r ORDER BY occurred_at"),
        {"r": f"python/{versao}"})]
    assert acoes == ["runtime.preparado", "runtime.descontinuado", "runtime.reativado"], acoes
    tudo = json.dumps([list(map(str, linha)) for linha in sessao.execute(text(
        "SELECT action, metadata FROM audit_events WHERE action LIKE 'publicacao.%runtime%' OR action = 'publicacao.senha_recusada'"))])
    assert "publicacao.runtime_assinado_no_portal" in tudo and SENHA_DA_CHAVE not in tudo and "senha errada" not in tudo


def test_descartar_preparo_e_quem_so_ve(cliente, sessao, pasta_dos_runtimes, monkeypatch) -> None:
    from infrastructure.config import get_settings

    # Sem a chave no Portal (vazia: o backend/.env deste PC pode apontar para a chave de verdade).
    monkeypatch.setenv("PUBLICACAO_PASTA_DA_CHAVE", "")
    get_settings.cache_clear()
    versao = "3.11.95"
    assert _preparar(cliente, versao, _arquivo_oficial(versao)).status_code == 201
    assert cliente.post(f"{API}/{versao}/descontinuar", json={}).json()["codigo"] == "SEM_ASSINATURA"
    # sem a chave no Portal, assinar diz o que falta
    sem_chave = cliente.post(f"{API}/{versao}/assinar", json={"senha": "qualquer"})
    assert sem_chave.status_code == 404 and sem_chave.json()["codigo"] == "SEM_CHAVE_NO_PORTAL"
    assert cliente.get(API).json()["assinar_no_portal"] is False
    assert cliente.delete(f"{API}/{versao}/preparo").status_code == 204
    assert not (pasta_dos_runtimes / "python" / versao).exists()
    assert cliente.delete(f"{API}/{versao}/preparo").json()["codigo"] == "NAO_ENCONTRADO"
    assert cliente.post(f"{API}/3.11.95..%2F/reativar").status_code in (404, 422)

    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cabecalho:
        assert cliente.get(API, headers=cabecalho).status_code == 403
        assert _preparar(cliente, versao, _arquivo_oficial(versao), headers=cabecalho).status_code == 403


def test_as_regras_do_pacote_sao_as_da_ferramenta_do_pc() -> None:
    """O Portal e ``tools/publicacao assinar-runtime`` montam o mesmo ``runtime.zip``: as regras não podem divergir."""
    import importlib.util

    caminho = Path(__file__).resolve().parents[3] / "tools" / "publicacao" / "publicacao.py"
    especificacao = importlib.util.spec_from_file_location("publicacao_do_pc", caminho)
    ferramenta = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(ferramenta)
    assert ferramenta.FORA_DO_RUNTIME == aplicacao.FORA_DO_RUNTIME
    assert ferramenta.MAXIMO_DE_ARQUIVOS == aplicacao.MAXIMO_DE_ARQUIVOS
    assert ferramenta.DATA_FIXA_DO_ZIP == aplicacao.DATA_FIXA_DO_ZIP
    for caminho_relativo in ("python.exe", "Lib/os.py", "Lib/site-packages/x.py", "lib/test/a.py", "Lib/__pycache__/a.pyc",
                             "DLLs/a.pdb", "include/Python.h", "Scripts/pip.exe", "Lib/tkinter/__init__.py"):
        assert ferramenta.no_runtime(caminho_relativo) == aplicacao.no_runtime(caminho_relativo), caminho_relativo
