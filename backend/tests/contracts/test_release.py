"""Publicação assinada (``contracts/release/v1``), sem banco.

A biblioteca do Portal (``modules/shared/infrastructure/confianca.py``) tem de passar em todos os vetores
de ``test-vectors.json``, inclusive recusar cada ataque com o código certo. O Agent .NET roda os mesmos.
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timezone

import pytest

from modules.shared.infrastructure.confianca import (
    CAMINHO_RAIZ,
    PublicacaoRecusada,
    Recusa,
    assinatura_confere,
    canonicalizar,
    carregar_chave_publica,
    carregar_raiz,
    codificar_b64url,
    comparar_versoes,
    digest,
    key_id,
    ler_json,
    verificar_declaracao,
    verificar_publicacao,
)
from modules.shared.infrastructure.contracts import CONTRACTS_ROOT, catalog

PASTA = CONTRACTS_ROOT / "release" / "v1"
VETORES = json.loads((PASTA / "test-vectors.json").read_text(encoding="utf-8"))
CODIGOS = json.loads((PASTA / "codigos-de-recusa.json").read_text(encoding="utf-8"))
SCHEMAS = ("manifesto", "manifesto-assinado", "declaracao-de-chaves", "pedido-de-declaracao", "pedido-de-assinatura")


def _data(texto: str) -> datetime:
    return datetime.strptime(texto, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# ------------------------------------------------------------------------------ contrato


def test_codigos_de_recusa_sao_os_da_biblioteca() -> None:
    assert [codigo.value for codigo in Recusa] == CODIGOS["enum"]
    assert set(CODIGOS["x-descricao"]) == set(CODIGOS["enum"])
    assert len(CODIGOS["enum"]) == 10


def test_cada_schema_da_release_tem_exemplo_valido_e_invalido() -> None:
    exemplos = CONTRACTS_ROOT / "examples"
    for nome in SCHEMAS:
        assert f"release/v1/{nome}.schema.json" in catalog().ids_by_path, nome
        for situacao in ("valid", "invalid"):
            arquivos = [p for p in (exemplos / situacao / "documents").glob("*.json") if p.stem.split("--")[0] == nome]
            assert arquivos, f"{situacao}/{nome}"


def test_exemplos_validos_da_release_sao_os_dos_vetores() -> None:
    exemplos = CONTRACTS_ROOT / "examples" / "valid" / "documents"
    caso = _caso_da_cadeia("valido-automacao")

    assert json.loads((exemplos / "manifesto-assinado.json").read_text(encoding="utf-8"))["documento"] == caso["envelope"]
    assert json.loads((exemplos / "declaracao-de-chaves.json").read_text(encoding="utf-8"))["documento"] == caso["declaracao"]


def test_raiz_do_repositorio_quando_existe_e_p256() -> None:
    raiz = carregar_raiz()
    if raiz is None:
        assert not CAMINHO_RAIZ.exists()
        return
    assert len(key_id(carregar_chave_publica(raiz))) == 16


# ----------------------------------------------------------------------------------- JCS


@pytest.mark.parametrize("vetor", VETORES["jcs"]["vetores"], ids=lambda v: v["descricao"][:50])
def test_jcs(vetor: dict) -> None:
    canonico = canonicalizar(ler_json(vetor["entrada"]))

    assert canonico == vetor["canonico"].encode("utf-8")
    assert hashlib.sha256(canonico).hexdigest() == vetor["sha256_hex"]
    # Idempotente: o canônico lido de novo dá o mesmo canônico.
    assert canonicalizar(ler_json(canonico)) == canonico


@pytest.mark.parametrize("vetor", VETORES["jcs"]["recusados"], ids=lambda v: v["descricao"])
def test_jcs_recusa(vetor: dict) -> None:
    with pytest.raises(PublicacaoRecusada) as recusa:
        canonicalizar(ler_json(vetor["entrada"]))

    assert recusa.value.codigo == vetor["codigo"] == Recusa.MANIFESTO_INVALIDO


def test_jcs_recusa_float_e_inteiro_grande_mesmo_ja_lidos() -> None:
    for valor in ({"tamanho": 1.0}, {"n": 2**53}, {"s": "\ud800"}, {1: "chave numérica"}):
        with pytest.raises(PublicacaoRecusada):
            canonicalizar(valor)


# -------------------------------------------------------------------------------- key_id


@pytest.mark.parametrize("vetor", VETORES["key_id"]["vetores"], ids=lambda v: v["descricao"][:40])
def test_key_id(vetor: dict) -> None:
    assert key_id(vetor["chave_publica"]) == vetor["key_id"]
    assert vetor["spki_der_sha256_hex"].startswith(vetor["key_id"])


# ---------------------------------------------------------------------------- assinatura

ASSINATURA = VETORES["assinatura"]


def test_digest_do_documento() -> None:
    documento = ASSINATURA["documento"]

    assert canonicalizar(documento).decode("utf-8") == ASSINATURA["documento_jcs"]
    assert digest(documento).hex() == ASSINATURA["digest_sha256_hex"]
    assert codificar_b64url(digest(documento)) == ASSINATURA["digest_base64url"]


@pytest.mark.parametrize("vetor", ASSINATURA["vetores"], ids=lambda v: v["descricao"][:50])
def test_assinatura(vetor: dict) -> None:
    assert assinatura_confere(ASSINATURA["chave_publica"], ASSINATURA["documento"], vetor["assinatura"]) is vetor["valida"]
    # Nenhuma vale para o documento alterado.
    assert assinatura_confere(ASSINATURA["chave_publica"], ASSINATURA["documento_alterado"], vetor["assinatura"]) is False


def test_vetores_de_assinatura_cobrem_os_formatos_errados() -> None:
    tamanhos = {len(base64.urlsafe_b64decode(v["assinatura"].rstrip("=") + "=" * (-len(v["assinatura"].rstrip("=")) % 4)))
                for v in ASSINATURA["vetores"] if "+" not in v["assinatura"] and "/" not in v["assinatura"]}

    assert sum(v["valida"] for v in ASSINATURA["vetores"]) == 2
    assert 64 in tamanhos and 63 in tamanhos and any(70 <= t <= 72 for t in tamanhos), tamanhos


# ------------------------------------------------------------------------------- versões


@pytest.mark.parametrize("vetor", VETORES["versoes"]["vetores"], ids=lambda v: f"{v['a']} vs {v['b']}")
def test_comparar_versoes(vetor: dict) -> None:
    assert comparar_versoes(vetor["a"], vetor["b"]) == vetor["comparacao"]
    assert comparar_versoes(vetor["b"], vetor["a"]) == -vetor["comparacao"]


@pytest.mark.parametrize("versao", VETORES["versoes"]["invalidas"])
def test_versao_invalida(versao: str) -> None:
    with pytest.raises(ValueError):
        comparar_versoes(versao, "1.0.0")


# ---------------------------------------------------------------------------- declaração


@pytest.mark.parametrize("caso", VETORES["declaracao"]["casos"], ids=lambda c: c["nome"])
def test_declaracao(caso: dict) -> None:
    def verificar():
        return verificar_declaracao(caso["declaracao"], raiz=caso["raiz"], agora=_data(caso["agora"]),
                                    sequencia_vista=caso["sequencia_vista"])

    if caso["resultado"] == "recusa":
        with pytest.raises(PublicacaoRecusada) as recusa:
            verificar()
        assert recusa.value.codigo == caso["codigo"], recusa.value.detalhe
        return

    verificada = verificar()
    assert verificada.sequencia == caso["declaracao"]["declaracao"]["sequencia"]
    assert verificada.raiz_key_id == key_id(caso["raiz"])
    conferencia = caso.get("conferencia")
    if conferencia:
        assert canonicalizar(caso["declaracao"]["declaracao"]).decode("utf-8") == conferencia["declaracao_jcs"]
        assert digest(caso["declaracao"]["declaracao"]).hex() == conferencia["digest_sha256_hex"]
        assert verificada.raiz_key_id == conferencia["raiz_key_id"]
        assert {k: c.papel for k, c in verificada.chaves.items()} == conferencia["chaves"]


def test_declaracao_lida_dos_bytes_do_arquivo() -> None:
    caso = VETORES["declaracao"]["casos"][0]
    bruto = json.dumps(caso["declaracao"], ensure_ascii=False, indent=2).encode("utf-8")

    verificada = verificar_declaracao(bruto, raiz=caso["raiz"], agora=_data(caso["agora"]))

    assert verificada.documento == caso["declaracao"]


# -------------------------------------------------------------------------------- cadeia


def _caso_da_cadeia(nome: str) -> dict:
    return next(caso for caso in VETORES["cadeia"]["casos"] if caso["nome"] == nome)


def _verificar_caso(caso: dict, envelope=None):
    return verificar_publicacao(
        envelope if envelope is not None else caso.get("envelope", caso.get("envelope_texto")),
        base64.b64decode(caso["pacote_base64"]),
        declaracao=caso["declaracao"],
        raiz=caso["raiz"],
        agora=_data(caso["agora"]),
        sequencia_vista=caso["sequencia_vista"],
        piso=caso["piso"],
    )


@pytest.mark.parametrize("caso", VETORES["cadeia"]["casos"], ids=lambda c: c["nome"])
def test_cadeia(caso: dict) -> None:
    if caso["resultado"] == "recusa":
        with pytest.raises(PublicacaoRecusada) as recusa:
            _verificar_caso(caso)
        assert recusa.value.codigo == caso["codigo"], recusa.value.detalhe
        return

    verificado = _verificar_caso(caso)
    conferencia = caso.get("conferencia", {})
    assert verificado.versao == caso["envelope"]["manifesto"]["versao"]
    if "assinado_por" in conferencia:
        assert verificado.assinado_por == conferencia["assinado_por"]
    if "manifesto_jcs" in conferencia:
        assert canonicalizar(caso["envelope"]["manifesto"]).decode("utf-8") == conferencia["manifesto_jcs"]
        assert verificado.digest_hex == conferencia["digest_sha256_hex"]
        assert codificar_b64url(bytes.fromhex(verificado.digest_hex)) == conferencia["digest_base64url"]


@pytest.mark.parametrize("caso", [c for c in VETORES["cadeia"]["casos"] if "envelope" in c], ids=lambda c: c["nome"])
def test_cadeia_com_o_envelope_em_bytes_da_o_mesmo_resultado(caso: dict) -> None:
    bruto = json.dumps(caso["envelope"], ensure_ascii=False).encode("utf-8")
    try:
        _verificar_caso(caso, envelope=bruto)
        resultado = "aceita"
    except PublicacaoRecusada as recusa:
        resultado = recusa.codigo

    assert resultado == caso.get("codigo", "aceita")


ATAQUES_DO_PLANO = {
    # Aceite da Fase 2 (docs/agent/plano.md) e pedido do Pacote A2.
    "sem-assinatura": "MANIFESTO_INVALIDO",
    "chave-errada": "ASSINATURA_INVALIDA",
    "arquivo-trocado": "HASH_DIFERENTE",
    "zip-truncado": "TAMANHO_DIFERENTE",
    "tamanho-maior": "TAMANHO_DIFERENTE",
    "abaixo-do-piso": "ABAIXO_DO_PISO",
    "chave-fora-da-declaracao": "CHAVE_DESCONHECIDA",
    "papel-errado-automacao": "PAPEL_ERRADO",
    "declaracao-vencida": "DECLARACAO_VENCIDA",
    "sequencia-menor": "DECLARACAO_ANTIGA",
    "assinatura-de-outra-versao": "ASSINATURA_INVALIDA",
    "assinatura-der": "ASSINATURA_INVALIDA",
}


def test_vetores_cobrem_a_entrada_da_automacao() -> None:
    # S3: o Agent só aprende a rodar a automação pela entrada assinada.
    casos = {caso["nome"]: caso for caso in VETORES["cadeia"]["casos"]}
    for nome in ("automacao-sem-entrada", "entrada-fora-dos-arquivos", "agent-com-entrada"):
        assert casos[nome]["resultado"] == "recusa" and casos[nome]["codigo"] == "MANIFESTO_INVALIDO", nome
    for caso in casos.values():
        if "envelope" in caso and caso["resultado"] == "aceita":
            manifesto = caso["envelope"]["manifesto"]
            assert ("entrada" in manifesto) == (manifesto["tipo"] == "automacao"), caso["nome"]

    verificado = _verificar_caso(casos["valido-powershell"])
    assert verificado.entrada == {"modo": "tela", "tipo": "powershell-script", "caminho": "rodar.ps1",
                                  "argumentos": ["-Competencia", "2026-11"]}
    assert verificado.entrada["caminho"] in [arquivo["caminho"] for arquivo in verificado.arquivos]


def test_vetores_cobrem_os_ataques_do_plano_e_todos_os_codigos() -> None:
    casos = {caso["nome"]: caso for caso in VETORES["cadeia"]["casos"]}
    codigos_usados = {caso.get("codigo") for caso in casos.values()} | {caso.get("codigo") for caso in VETORES["declaracao"]["casos"]}

    for nome, codigo in ATAQUES_DO_PLANO.items():
        assert casos[nome]["resultado"] == "recusa" and casos[nome]["codigo"] == codigo, nome
    assert set(CODIGOS["enum"]) <= codigos_usados
    assert (codigos_usados - {None}) <= set(CODIGOS["enum"])
    assert sum(caso["resultado"] == "aceita" for caso in casos.values()) >= 3
    # Cada caso traz tudo o que precisa: a raiz, a declaração, o envelope e o pacote.
    for caso in casos.values():
        assert {"raiz", "declaracao", "pacote_base64", "agora", "sequencia_vista", "piso", "resultado"} <= set(caso), caso["nome"]
        assert ("envelope" in caso) != ("envelope_texto" in caso), caso["nome"]
