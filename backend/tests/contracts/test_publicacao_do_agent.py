"""A ferramenta de publicação do Portal Biason (``tools/publicacao``, Fase 4): a chave fica neste PC, cifrada com
senha; a versão assinada por ela passa na mesma conferência do Portal (``confianca.verificar_publicacao``)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from modules.shared.infrastructure import confianca

FERRAMENTAS = Path(__file__).resolve().parents[3] / "tools"
sys.path.insert(0, str(FERRAMENTAS / "publicacao"))
sys.path.insert(0, str(FERRAMENTAS / "raiz"))

import publicacao  # noqa: E402
import raiz  # noqa: E402

SENHA = "senha-de-teste-bem-longa"


def _declaracao(raiz_privada: ec.EllipticCurvePrivateKey, chave_publica: str) -> dict:
    agora = datetime.now(UTC)
    corpo = {"formato": confianca.FORMATO_DECLARACAO, "emitida_em": confianca.formatar_data(agora - timedelta(minutes=1)),
             "valida_ate": confianca.formatar_data(agora + timedelta(days=30)), "sequencia": 1,
             "chaves": [{"key_id": confianca.key_id(chave_publica), "papel": "agent", "chave_publica": chave_publica}]}
    return {"declaracao": corpo, "assinatura": {"key_id": confianca.key_id(raiz_privada.public_key()), "alg": "ES256",
                                                "assinatura": confianca.assinar(raiz_privada, corpo)}}


def test_versao_assinada_neste_pc_passa_na_conferencia_do_portal(tmp_path) -> None:
    # A chave do Agent: cifrada com senha; a errada não abre.
    privada, publica = publicacao.criar_chave("agent", tmp_path / "chaves", SENHA, iteracoes=1000)
    assert b"ENCRYPTED PRIVATE KEY" in privada.read_bytes()
    with pytest.raises(raiz.Falha):
        raiz.abrir_privada(privada.read_bytes(), "outra-senha-qualquer-longa")
    with pytest.raises(raiz.Falha):
        publicacao.criar_chave("agent", tmp_path / "chaves", SENHA, iteracoes=1000)  # nunca sobrescreve
    chave = raiz.abrir_privada(privada.read_bytes(), SENHA)

    # O pedido traz a chave pública com o key_id certo, no formato que a ferramenta da raiz lê.
    pedido = publicacao.montar_pedido([(publica, "agent")], sequencia=1)
    lido = raiz.ler_pedido(json.dumps(pedido).encode("utf-8"))
    assert lido["chaves"][0]["key_id"] == confianca.key_id(publica.read_text(encoding="ascii"))

    # O núcleo publicado vira ZIP + manifesto assinado.
    nucleo = tmp_path / "nucleo"
    (nucleo / "runtimes").mkdir(parents=True)
    (nucleo / "PortalBiason.Nucleo.exe").write_bytes(b"MZ nucleo")
    (nucleo / "runtimes" / "e_sqlite3.dll").write_bytes(b"sqlite")
    destino = publicacao.assinar_versao(nucleo, "0.3.0", "0.2.0", chave, tmp_path / "versoes" / "0.3.0", commit="a" * 40)
    envelope = json.loads(destino.read_text(encoding="utf-8"))
    pacote = (tmp_path / "versoes" / "0.3.0" / "nucleo.zip").read_bytes()
    assert [a["caminho"] for a in envelope["manifesto"]["arquivos"]] == ["PortalBiason.Nucleo.exe", "runtimes/e_sqlite3.dll"]

    raiz_privada = ec.generate_private_key(ec.SECP256R1())
    declaracao = _declaracao(raiz_privada, publica.read_text(encoding="ascii"))
    verificado = confianca.verificar_publicacao(envelope, pacote, declaracao=declaracao,
                                                raiz=confianca.pem_da_chave(raiz_privada.public_key()))
    assert (verificado.tipo, verificado.chave, verificado.versao) == ("agent", "portal-biason", "0.3.0")

    # O mesmo conteúdo dá o mesmo ZIP (dá para conferir de novo); versão publicada não muda.
    publicacao.montar_pacote(nucleo, tmp_path / "de-novo.zip")
    assert (tmp_path / "de-novo.zip").read_bytes() == pacote
    with pytest.raises(raiz.Falha):
        publicacao.assinar_versao(nucleo, "0.3.0", "0.2.0", chave, tmp_path / "versoes" / "0.3.0")

    # Um arquivo trocado dentro do ZIP não passa.
    publicacao.montar_pacote(nucleo, tmp_path / "trocado.zip")
    (nucleo / "PortalBiason.Nucleo.exe").write_bytes(b"MZ outro")
    publicacao.montar_pacote(nucleo, tmp_path / "trocado.zip")
    with pytest.raises(confianca.PublicacaoRecusada):
        confianca.verificar_publicacao(envelope, (tmp_path / "trocado.zip").read_bytes(), declaracao=declaracao,
                                       raiz=confianca.pem_da_chave(raiz_privada.public_key()))


def test_runtime_python_assinado_neste_pc_leva_so_o_que_a_maquina_usa(tmp_path) -> None:
    """``assinar-runtime`` (Fase 5): confere a versão do python.exe, deixa de fora testes, IDLE, Tk, documentação,
    Scripts, site-packages e __pycache__, e o envelope (tipo runtime, chave python, piso 0.0.0) passa na conferência."""
    chave = ec.generate_private_key(ec.SECP256R1())
    python = tmp_path / "python"
    for arquivo in ("python.exe", "python312.dll", "DLLs/_ssl.pyd", "Lib/os.py", "Lib/ensurepip/__init__.py",
                    "Lib/test/test_os.py", "Lib/idlelib/idle.py", "Lib/site-packages/pip/x.py", "Lib/__pycache__/os.cpython-312.pyc",
                    "Scripts/pip.exe", "Doc/html/index.html", "include/Python.h", "tcl/tcl8.6/init.tcl"):
        (python / arquivo).parent.mkdir(parents=True, exist_ok=True)
        (python / arquivo).write_bytes(arquivo.encode())

    with pytest.raises(raiz.Falha, match="3.12.9"):
        publicacao.assinar_runtime(python, "3.12.10", chave, tmp_path / "saida", versao_do_python=lambda _: "3.12.9")
    destino = publicacao.assinar_runtime(python, "3.12.10", chave, tmp_path / "saida", versao_do_python=lambda _: "3.12.10")
    envelope = json.loads(destino.read_text(encoding="utf-8"))
    manifesto = envelope["manifesto"]
    assert (manifesto["tipo"], manifesto["chave"], manifesto["versao"], manifesto["versao_minima"]) == ("runtime", "python", "3.12.10", "0.0.0")
    assert [a["caminho"] for a in manifesto["arquivos"]] == ["DLLs/_ssl.pyd", "Lib/ensurepip/__init__.py", "Lib/os.py", "python.exe", "python312.dll"]

    raiz_privada = ec.generate_private_key(ec.SECP256R1())
    publica = confianca.pem_da_chave(chave.public_key())
    corpo = {"formato": confianca.FORMATO_DECLARACAO, "emitida_em": confianca.formatar_data(datetime.now(UTC) - timedelta(minutes=1)),
             "valida_ate": confianca.formatar_data(datetime.now(UTC) + timedelta(days=30)), "sequencia": 1,
             "chaves": [{"key_id": confianca.key_id(publica), "papel": "conteudo", "chave_publica": publica}]}
    declaracao = {"declaracao": corpo, "assinatura": {"key_id": confianca.key_id(raiz_privada.public_key()), "alg": "ES256",
                                                      "assinatura": confianca.assinar(raiz_privada, corpo)}}
    verificado = confianca.verificar_publicacao(envelope, tmp_path / "saida" / "runtime.zip", declaracao=declaracao,
                                                raiz=confianca.pem_da_chave(raiz_privada.public_key()))
    assert verificado.tipo == "runtime"

    with pytest.raises(raiz.Falha, match="não muda"):
        publicacao.assinar_runtime(python, "3.12.10", chave, tmp_path / "saida", versao_do_python=lambda _: "3.12.10")
    with pytest.raises(raiz.Falha, match="python.exe"):
        publicacao.assinar_runtime(tmp_path / "vazia", "3.12.10", chave, tmp_path / "outra", versao_do_python=lambda _: "3.12.10")
