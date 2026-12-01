"""Assinar uma versão de automação neste PC (``tools/publicacao assinar-automacao``, Fase 5): a ferramenta lê o
``pedido-de-assinatura.json`` do Portal, confere com o contrato, assina com a chave de conteúdo (cifrada com
senha) e o envelope passa na mesma conferência do Portal (``confianca.verificar_publicacao``)."""

from __future__ import annotations

import io
import json
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from modules.shared.infrastructure import confianca
from modules.shared.infrastructure.contracts import validate_document

FERRAMENTAS = Path(__file__).resolve().parents[3] / "tools"
sys.path.insert(0, str(FERRAMENTAS / "publicacao"))
sys.path.insert(0, str(FERRAMENTAS / "raiz"))

import publicacao  # noqa: E402
import raiz  # noqa: E402

SENHA = "senha-de-teste-bem-longa"
AGORA = datetime.now(UTC).replace(microsecond=0)


def _pacote() -> bytes:
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as zip_:
        zip_.writestr("rodar.ps1", "param([string]$Competencia)\nWrite-Output $Competencia\n")
        zip_.writestr("dados/modelo.json", "{}\n")
    return saida.getvalue()


PACOTE = _pacote()
ENTRADA = {"modo": "tela", "tipo": "powershell-script", "caminho": "rodar.ps1", "argumentos": ["-Competencia", "2026-11"]}


def _pedido(**mudancas) -> dict:
    manifesto = confianca.montar_manifesto(tipo="automacao", chave="conferencia-guias", versao="1.0.0", versao_minima="0.0.0",
                                           publicado_em=AGORA, pacote=PACOTE, listar_arquivos=True, entrada=ENTRADA)
    documento = {"formato": "biason-pedido-de-assinatura/1", "pedido": "pas_" + "a" * 24, "versao_id": 7,
                 "automacao": "Conferência de guias", "gerado_em": confianca.formatar_data(AGORA),
                 "valido_ate": confianca.formatar_data(AGORA + timedelta(hours=24)),
                 "hash_do_manifesto": confianca.digest(manifesto).hex(), "manifesto": manifesto}
    documento.update(mudancas)
    return documento


def _declaracao(raiz_privada: ec.EllipticCurvePrivateKey, chave_publica: str, papel: str = "conteudo") -> dict:
    corpo = {"formato": confianca.FORMATO_DECLARACAO, "emitida_em": confianca.formatar_data(AGORA - timedelta(minutes=1)),
             "valida_ate": confianca.formatar_data(AGORA + timedelta(days=30)), "sequencia": 1,
             "chaves": [{"key_id": confianca.key_id(chave_publica), "papel": papel, "chave_publica": chave_publica}]}
    return {"declaracao": corpo, "assinatura": {"key_id": confianca.key_id(raiz_privada.public_key()), "alg": "ES256",
                                                "assinatura": confianca.assinar(raiz_privada, corpo)}}


@pytest.fixture
def chave(tmp_path: Path) -> tuple[Path, Path]:
    return publicacao.criar_chave("conteudo", tmp_path / "chaves", SENHA, iteracoes=1000)


def _rodar(tmp_path: Path, chave_privada: Path, pedido: dict | bytes, *, resposta: str = "SIM", saida: str = "manifesto-assinado.json",
           senha: str = SENHA) -> tuple[int, Path, list[str]]:
    arquivo = tmp_path / "pedido-de-assinatura.json"
    arquivo.write_bytes(pedido if isinstance(pedido, bytes) else json.dumps(pedido, ensure_ascii=False, indent=2).encode("utf-8"))
    perguntas: list[str] = []

    def perguntar(texto: str) -> str:
        perguntas.append(texto)
        return resposta

    codigo = publicacao.main(["assinar-automacao", "--pedido", str(arquivo), "--saida", str(tmp_path / saida),
                              "--chave", str(chave_privada)], ler_senha=lambda _: senha, perguntar=perguntar)
    return codigo, tmp_path / saida, perguntas


def test_automacao_assinada_neste_pc_passa_na_conferencia_do_portal(tmp_path, chave, capsys) -> None:
    privada, publica = chave
    pedido = _pedido()
    assert validate_document("release/v1/pedido-de-assinatura.schema.json", pedido) is None

    codigo, saida, perguntas = _rodar(tmp_path, privada, pedido)

    assert codigo == 0 and perguntas == ["Digite SIM para assinar: "]
    mostrado = capsys.readouterr().out
    for esperado in ("Conferência de guias", "conferencia-guias", "1.0.0", confianca.digest(pedido["manifesto"]).hex(),
                     "powershell-script rodar.ps1 (modo tela) com argumentos '-Competencia' '2026-11'", "arquivos:   2"):
        assert esperado in mostrado, esperado
    envelope = json.loads(saida.read_text(encoding="utf-8"))
    assert envelope["manifesto"] == pedido["manifesto"]
    raiz_privada = ec.generate_private_key(ec.SECP256R1())
    verificado = confianca.verificar_publicacao(envelope, PACOTE, declaracao=_declaracao(raiz_privada, publica.read_text(encoding="ascii")),
                                                raiz=confianca.pem_da_chave(raiz_privada.public_key()))
    assert verificado.entrada == ENTRADA and verificado.digest_hex == pedido["hash_do_manifesto"]

    # Nunca sobrescreve: o mesmo destino de novo é recusado e o arquivo fica como estava.
    antes = saida.read_bytes()
    assert _rodar(tmp_path, privada, pedido)[0] == 1
    assert saida.read_bytes() == antes


def test_recusas_da_ferramenta_nada_e_gravado(tmp_path, chave, capsys) -> None:
    privada, _ = chave
    pedido = _pedido()
    alterado = json.loads(json.dumps(pedido))
    alterado["manifesto"]["versao"] = "1.0.1"  # o hash não bate mais com o que a tela mostrou
    fora = _pedido()
    fora["manifesto"]["entrada"] = {"modo": "tela", "tipo": "executable", "caminho": "robo.exe"}
    fora["hash_do_manifesto"] = confianca.digest(fora["manifesto"]).hex()
    casos = {
        "hash diferente": alterado,
        "caminho fora dos arquivos": fora,
        "vencido": _pedido(valido_ate=confianca.formatar_data(AGORA - timedelta(seconds=1))),
        "de agent": {**pedido, "manifesto": {**pedido["manifesto"], "tipo": "agent"}},
        "outro formato": _pedido(formato="biason-pedido-de-chaves/1"),
        "casa decimal": json.dumps(pedido).replace(f'"tamanho": {pedido["manifesto"]["pacote"]["tamanho"]}',
                                                   f'"tamanho": {pedido["manifesto"]["pacote"]["tamanho"]}.0').encode("utf-8"),
    }
    for nome, caso in casos.items():
        codigo, saida, perguntas = _rodar(tmp_path, privada, caso, saida=f"{nome}.json")
        assert codigo == 1 and not saida.exists() and perguntas == [], nome

    # Não digitou SIM, ou a senha está errada: nada é gravado.
    codigo, saida, _ = _rodar(tmp_path, privada, pedido, resposta="sim, claro", saida="sem-sim.json")
    assert codigo == 1 and not saida.exists() and "cancelado" in capsys.readouterr().err
    codigo, saida, _ = _rodar(tmp_path, privada, pedido, senha="outra-senha-qualquer-longa", saida="senha-errada.json")
    assert codigo == 1 and not saida.exists()
    # Sem a chave de conteúdo: diz como criar.
    codigo, _, _ = _rodar(tmp_path, tmp_path / "nao-existe.pem", pedido, saida="sem-chave.json")
    assert codigo == 1 and "criar-chave --papel conteudo" in capsys.readouterr().err


def test_pedido_de_declaracao_exige_as_duas_chaves(tmp_path, capsys) -> None:
    pasta = tmp_path / "chaves"
    publicacao.criar_chave("agent", pasta, SENHA, iteracoes=1000)
    saida = tmp_path / "pedido-de-declaracao.json"
    argumentos = ["pedido", "--pasta", str(pasta), "--sequencia", "2", "--saida", str(saida)]

    assert publicacao.main(argumentos) == 1 and not saida.exists()
    assert "criar-chave --papel conteudo" in capsys.readouterr().err

    publicacao.criar_chave("conteudo", pasta, SENHA, iteracoes=1000)
    assert publicacao.main(argumentos) == 0
    lido = raiz.ler_pedido(saida.read_bytes())
    assert sorted(chave["papel"] for chave in lido["chaves"]) == ["agent", "conteudo"]
    with pytest.raises(raiz.Falha):
        publicacao.criar_chave("conteudo", pasta, SENHA, iteracoes=1000)  # nunca sobrescreve
