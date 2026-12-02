"""Confiança das publicações: manifesto assinado e declaração de chaves (``contracts/release/v1``).

Implementa o contrato da publicação assinada do jeito que o Agent (C#) também implementa, contra os
mesmos vetores (``contracts/release/v1/test-vectors.json``):

- JCS (RFC 8785) no perfil do contrato: só strings, inteiros (até 2^53-1), booleanos, null, listas e
  objetos. Número com casa decimal ou expoente, chave JSON repetida e texto que não é UTF-8 válido são
  recusados (``MANIFESTO_INVALIDO``).
- ``key_id`` = 16 primeiros hex de SHA-256 do DER da SubjectPublicKeyInfo.
- ES256 sobre SHA-256 do JCS, assinatura em IEEE P1363 (r||s, 64 bytes) em base64url sem padding.
- Cadeia (sempre nesta ordem): raiz pinada -> declaração (forma, assinatura da raiz, validade,
  sequência) -> envelope (forma) -> chave declarada -> papel -> assinatura -> versão e piso ->
  tamanho e SHA-256 do pacote, antes de abrir -> cada arquivo do ZIP (se o manifesto lista).

Fica em ``shared`` porque é a implementação de um contrato, sem estado nem entidade (como
``contracts.py``), e serve a mais de um contexto: Catalog monta e confere a publicação, o gateway só
entrega pacote com a cadeia válida e o simulador de Agent confere como o Agent. Quem guarda versões,
assinaturas e declarações é o Catalog.

A raiz pública fica em ``contracts/release/v1/raiz/raiz.pem`` (``CAMINHO_RAIZ``); enquanto não existir,
``carregar_raiz()`` devolve ``None`` e toda verificação recusa com ``RAIZ_INVALIDA``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, BinaryIO, Iterable, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, decode_dss_signature, encode_dss_signature

from modules.shared.infrastructure.contracts import CONTRACTS_ROOT, validate_document

PASTA_RELEASE = CONTRACTS_ROOT / "release" / "v1"
CAMINHO_RAIZ = PASTA_RELEASE / "raiz" / "raiz.pem"

SCHEMA_MANIFESTO = "release/v1/manifesto.schema.json"
SCHEMA_ENVELOPE = "release/v1/manifesto-assinado.schema.json"
SCHEMA_DECLARACAO = "release/v1/declaracao-de-chaves.schema.json"
SCHEMA_PEDIDO = "release/v1/pedido-de-declaracao.schema.json"

FORMATO_MANIFESTO = "biason-release/1"
FORMATO_DECLARACAO = "biason-chaves/1"
FORMATO_PEDIDO = "biason-pedido-de-chaves/1"
ALG = "ES256"
TIPOS = ("agent", "automacao", "pasta", "runtime", "navegador")
PAPEIS = ("agent", "conteudo")
PAPEL_DO_TIPO = MappingProxyType({"agent": "agent", "automacao": "conteudo", "pasta": "conteudo", "runtime": "conteudo",
                                  "navegador": "conteudo"})

VALIDADE_MAXIMA = timedelta(days=366)
LIMITE_ENVELOPE = 1_048_576
LIMITE_DECLARACAO = 65_536
LIMITE_PEM = 1024
MAIOR_INTEIRO = 2**53 - 1
_ORDEM_P256 = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_BLOCO = 1024 * 1024


class Recusa(StrEnum):
    """Códigos fixos (``contracts/release/v1/codigos-de-recusa.json``)."""

    MANIFESTO_INVALIDO = "MANIFESTO_INVALIDO"
    RAIZ_INVALIDA = "RAIZ_INVALIDA"
    DECLARACAO_VENCIDA = "DECLARACAO_VENCIDA"
    DECLARACAO_ANTIGA = "DECLARACAO_ANTIGA"
    CHAVE_DESCONHECIDA = "CHAVE_DESCONHECIDA"
    PAPEL_ERRADO = "PAPEL_ERRADO"
    ASSINATURA_INVALIDA = "ASSINATURA_INVALIDA"
    ABAIXO_DO_PISO = "ABAIXO_DO_PISO"
    TAMANHO_DIFERENTE = "TAMANHO_DIFERENTE"
    HASH_DIFERENTE = "HASH_DIFERENTE"


class PublicacaoRecusada(ValueError):
    """A verificação parou. ``codigo`` é o código fixo; ``detalhe`` é para log e auditoria."""

    def __init__(self, codigo: Recusa, detalhe: str) -> None:
        super().__init__(f"{codigo.value}: {detalhe}")
        self.codigo = codigo
        self.detalhe = detalhe


def _recusa(codigo: Recusa, detalhe: str) -> PublicacaoRecusada:
    return PublicacaoRecusada(codigo, detalhe)


# --------------------------------------------------------------------------- JSON e JCS


def _recusar_decimal(texto: str) -> Any:
    raise _recusa(Recusa.MANIFESTO_INVALIDO, f"número com casa decimal ou expoente: {texto[:40]}")


def _recusar_constante(texto: str) -> Any:
    raise _recusa(Recusa.MANIFESTO_INVALIDO, f"{texto} não é JSON")


def _objeto_sem_repeticao(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto: dict[str, Any] = {}
    for chave, valor in pares:
        if chave in objeto:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"chave JSON repetida: {chave[:60]!r}")
        objeto[chave] = valor
    return objeto


def _conferir_valores(valor: Any) -> None:
    """Só o que o JCS do contrato aceita: sem float, inteiros até 2^53-1, texto sem surrogate solto."""
    pilha = [valor]
    while pilha:
        atual = pilha.pop()
        if atual is None or isinstance(atual, bool):
            continue
        if isinstance(atual, int):
            if abs(atual) > MAIOR_INTEIRO:
                raise _recusa(Recusa.MANIFESTO_INVALIDO, "inteiro acima de 2^53-1")
        elif isinstance(atual, float):
            raise _recusa(Recusa.MANIFESTO_INVALIDO, "número com casa decimal")
        elif isinstance(atual, str):
            _conferir_texto(atual)
        elif isinstance(atual, Mapping):
            for chave, item in atual.items():
                if not isinstance(chave, str):
                    raise _recusa(Recusa.MANIFESTO_INVALIDO, "chave de objeto que não é texto")
                _conferir_texto(chave)
                pilha.append(item)
        elif isinstance(atual, (list, tuple)):
            pilha.extend(atual)
        else:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"valor que não é JSON: {type(atual).__name__}")


_SURROGATE = re.compile("[\ud800-\udfff]")


def _conferir_texto(texto: str) -> None:
    if _SURROGATE.search(texto):
        raise _recusa(Recusa.MANIFESTO_INVALIDO, "texto com surrogate solto (não é UTF-8 válido)")


def ler_json(conteudo: bytes | bytearray | str, *, limite: int = LIMITE_ENVELOPE) -> Any:
    """Lê JSON no perfil do contrato. Recusa (``MANIFESTO_INVALIDO``) acima do ``limite`` em bytes,
    texto que não é UTF-8, BOM, número com casa decimal ou expoente, NaN/Infinity, chave repetida,
    inteiro acima de 2^53-1 e surrogate solto."""
    if isinstance(conteudo, (bytes, bytearray, memoryview)):
        bruto = bytes(conteudo)
        if len(bruto) > limite:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"documento acima de {limite} bytes")
        try:
            texto = bruto.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, "o documento não é UTF-8") from exc
    elif isinstance(conteudo, str):
        texto = conteudo
        if len(texto) > limite or len(texto.encode("utf-8", "surrogatepass")) > limite:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"documento acima de {limite} bytes")
    else:
        raise TypeError("ler_json espera bytes ou str")
    try:
        valor = json.loads(
            texto,
            parse_float=_recusar_decimal,
            parse_constant=_recusar_constante,
            object_pairs_hook=_objeto_sem_repeticao,
        )
    except PublicacaoRecusada:
        raise
    except (ValueError, RecursionError) as exc:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, "JSON ilegível") from exc
    _conferir_valores(valor)
    return valor


_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _texto_jcs(texto: str) -> str:
    partes = ['"']
    for caractere in texto:
        if caractere in _ESCAPES:
            partes.append(_ESCAPES[caractere])
        elif caractere < " ":
            partes.append(f"\\u{ord(caractere):04x}")
        else:
            partes.append(caractere)
    partes.append('"')
    return "".join(partes)


def _ordem_utf16(chave: str) -> bytes:
    # RFC 8785, 3.2.3: as chaves são ordenadas pelas unidades UTF-16, não pelos code points.
    return chave.encode("utf-16-be")


def _jcs(valor: Any, saida: list[str]) -> None:
    if valor is None:
        saida.append("null")
    elif valor is True:
        saida.append("true")
    elif valor is False:
        saida.append("false")
    elif isinstance(valor, int):
        if abs(valor) > MAIOR_INTEIRO:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, "inteiro acima de 2^53-1")
        saida.append(str(int(valor)))
    elif isinstance(valor, float):
        raise _recusa(Recusa.MANIFESTO_INVALIDO, "número com casa decimal")
    elif isinstance(valor, str):
        _conferir_texto(valor)
        saida.append(_texto_jcs(valor))
    elif isinstance(valor, (list, tuple)):
        saida.append("[")
        for indice, item in enumerate(valor):
            if indice:
                saida.append(",")
            _jcs(item, saida)
        saida.append("]")
    elif isinstance(valor, Mapping):
        for chave in valor:
            if not isinstance(chave, str):
                raise _recusa(Recusa.MANIFESTO_INVALIDO, "chave de objeto que não é texto")
            _conferir_texto(chave)
        saida.append("{")
        for indice, chave in enumerate(sorted(valor, key=_ordem_utf16)):
            if indice:
                saida.append(",")
            saida.append(_texto_jcs(chave))
            saida.append(":")
            _jcs(valor[chave], saida)
        saida.append("}")
    else:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, f"valor que não é JSON: {type(valor).__name__}")


def canonicalizar(valor: Any) -> bytes:
    """JCS (RFC 8785) no perfil do contrato, em UTF-8."""
    saida: list[str] = []
    _jcs(valor, saida)
    return "".join(saida).encode("utf-8")


def digest(documento: Any) -> bytes:
    """SHA-256 do JCS: é o que a ES256 assina (e o que vai ao Key Vault)."""
    return hashlib.sha256(canonicalizar(documento)).digest()


# ------------------------------------------------------------------------ chaves e key_id


def carregar_chave_publica(pem: str) -> ec.EllipticCurvePublicKey:
    """Chave pública P-256 de um PEM SPKI. Outra curva, outro tipo ou texto ilegível: ``ValueError``."""
    if not isinstance(pem, str) or not pem.strip() or len(pem) > LIMITE_PEM:
        raise ValueError("chave pública ausente ou grande demais")
    try:
        chave = serialization.load_pem_public_key(pem.encode("ascii"))
    except (ValueError, UnicodeEncodeError, TypeError) as exc:
        raise ValueError("chave pública ilegível") from exc
    if not isinstance(chave, ec.EllipticCurvePublicKey) or not isinstance(chave.curve, ec.SECP256R1):
        raise ValueError("a chave precisa ser ECDSA P-256")
    # Só o ponto não comprimido (o que o Key Vault e a ferramenta da raiz geram). O Agent em C# não importa
    # o ponto comprimido; aceitar aqui faria o Portal publicar o que o Agent recusa.
    der_original = _der_do_pem(pem)
    if der_original is not None and der_original != chave.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo):
        raise ValueError("a chave precisa vir com o ponto não comprimido")
    return chave


def _der_do_pem(pem: str) -> bytes | None:
    linhas = [linha.strip() for linha in pem.strip().splitlines()]
    corpo = "".join(linha for linha in linhas if linha and not linha.startswith("-----"))
    try:
        return base64.b64decode(corpo, validate=True)
    except (ValueError, TypeError):
        return None


def _como_chave(chave: str | ec.EllipticCurvePublicKey) -> ec.EllipticCurvePublicKey:
    if isinstance(chave, ec.EllipticCurvePublicKey):
        if not isinstance(chave.curve, ec.SECP256R1):
            raise ValueError("a chave precisa ser ECDSA P-256")
        return chave
    return carregar_chave_publica(chave)


def der_da_chave(chave: str | ec.EllipticCurvePublicKey) -> bytes:
    """DER canônico da SubjectPublicKeyInfo (ponto não comprimido)."""
    return _como_chave(chave).public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def pem_da_chave(chave: str | ec.EllipticCurvePublicKey) -> str:
    """PEM SPKI normalizado (LF, linhas de 64, quebra no fim): o que vai na declaração."""
    return _como_chave(chave).public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")


def key_id(chave: str | ec.EllipticCurvePublicKey) -> str:
    """16 primeiros hex de SHA-256 do DER da SPKI. Não depende do texto do PEM nem do nome no Key Vault."""
    return hashlib.sha256(der_da_chave(chave)).hexdigest()[:16]


def carregar_raiz(caminho: Path | None = None) -> str | None:
    """PEM da raiz pinada, ou ``None`` se a raiz ainda não foi criada. Não confere o conteúdo: a
    verificação recusa com ``RAIZ_INVALIDA`` se não for P-256."""
    arquivo = CAMINHO_RAIZ if caminho is None else Path(caminho)
    try:
        return arquivo.read_text(encoding="ascii")
    except FileNotFoundError:
        return None


def raiz_criada(caminho: Path | None = None) -> bool:
    return carregar_raiz(caminho) is not None


def gravar_raiz(pem: str, caminho: Path | None = None) -> str:
    """Grava a raiz pública (PEM SPKI P-256, normalizado) só se ainda não houver nenhuma (ADR-043: a primeira
    configuração pela janela da máquina). A mesma raiz de novo: nada muda. Outra: ``ValueError``. Devolve o key_id."""
    chave = carregar_chave_publica(pem)
    arquivo = CAMINHO_RAIZ if caminho is None else Path(caminho)
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(arquivo, "x", encoding="ascii", newline="\n") as saida:
            saida.write(pem_da_chave(chave))
    except FileExistsError:
        atual = carregar_raiz(arquivo)
        if atual is None or key_id(atual) != key_id(chave):
            raise ValueError("já existe outra raiz") from None
    return key_id(chave)


# --------------------------------------------------------------------------- assinaturas

_B64URL = re.compile(r"[A-Za-z0-9_-]*")


def codificar_b64url(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def decodificar_b64url(texto: str) -> bytes:
    """base64url sem padding, estrito: outro alfabeto, '=' ou bits sobrando no fim dão ``ValueError``."""
    if not isinstance(texto, str) or not _B64URL.fullmatch(texto) or len(texto) % 4 == 1:
        raise ValueError("não é base64url sem padding")
    dados = base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))
    if codificar_b64url(dados) != texto:
        raise ValueError("base64url não canônico")
    return dados


def p1363_de_der(der: bytes) -> bytes:
    r, s = decode_dss_signature(der)
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def der_de_p1363(p1363: bytes) -> bytes:
    if len(p1363) != 64:
        raise ValueError("assinatura P1363 de P-256 tem 64 bytes")
    return encode_dss_signature(int.from_bytes(p1363[:32], "big"), int.from_bytes(p1363[32:], "big"))


def assinar(chave_privada: ec.EllipticCurvePrivateKey, documento: Any) -> str:
    """ES256 sobre o JCS do documento, em P1363 base64url. Para testes e para o dublê do Key Vault."""
    return codificar_b64url(p1363_de_der(chave_privada.sign(canonicalizar(documento), ec.ECDSA(hashes.SHA256()))))


def assinar_digest(chave_privada: ec.EllipticCurvePrivateKey, resumo: bytes) -> str:
    """Como o Key Vault: assina um SHA-256 já calculado (``POST /keys/{nome}/sign``, alg ES256)."""
    if len(resumo) != 32:
        raise ValueError("o digest de ES256 tem 32 bytes")
    der = chave_privada.sign(resumo, ec.ECDSA(Prehashed(hashes.SHA256())))
    return codificar_b64url(p1363_de_der(der))


def assinatura_confere(chave_publica: str | ec.EllipticCurvePublicKey, documento: Any, assinatura: str) -> bool:
    """A assinatura (P1363, base64url sem padding) é da chave sobre o JCS do documento?"""
    try:
        bruta = decodificar_b64url(assinatura)
        if len(bruta) != 64:
            return False
        r, s = int.from_bytes(bruta[:32], "big"), int.from_bytes(bruta[32:], "big")
        if not (0 < r < _ORDEM_P256 and 0 < s < _ORDEM_P256):
            return False
        chave = _como_chave(chave_publica)
        chave.verify(encode_dss_signature(r, s), canonicalizar(documento), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


# ------------------------------------------------------------------------------ versões

_SEMVER = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)


def eh_versao(texto: Any) -> bool:
    """Versão no SemVer 2.0 (o formato de ``versao`` no manifesto)."""
    return isinstance(texto, str) and _SEMVER.fullmatch(texto) is not None


def _partes_da_versao(versao: str) -> tuple[tuple[int, int, int], list[str]]:
    casou = _SEMVER.fullmatch(versao) if isinstance(versao, str) else None
    if casou is None:
        raise ValueError(f"versão fora do SemVer: {versao!r}")
    nucleo = (int(casou.group(1)), int(casou.group(2)), int(casou.group(3)))
    return nucleo, casou.group(4).split(".") if casou.group(4) else []


def _comparar_identificador(a: str, b: str) -> int:
    a_numero, b_numero = a.isdigit(), b.isdigit()
    if a_numero and b_numero:
        return (int(a) > int(b)) - (int(a) < int(b))
    if a_numero != b_numero:
        return -1 if a_numero else 1
    return (a > b) - (a < b)


def comparar_versoes(a: str, b: str) -> int:
    """Precedência do SemVer 2.0: -1, 0 ou 1. Metadados depois do '+' não contam."""
    nucleo_a, pre_a = _partes_da_versao(a)
    nucleo_b, pre_b = _partes_da_versao(b)
    if nucleo_a != nucleo_b:
        return -1 if nucleo_a < nucleo_b else 1
    if not pre_a or not pre_b:
        return (not pre_a) - (not pre_b)
    for parte_a, parte_b in zip(pre_a, pre_b):
        resultado = _comparar_identificador(parte_a, parte_b)
        if resultado:
            return resultado
    return (len(pre_a) > len(pre_b)) - (len(pre_a) < len(pre_b))


# ------------------------------------------------------------------------------- datas


def formatar_data(momento: datetime) -> str:
    """UTC até o segundo, com Z: o formato do contrato."""
    if momento.tzinfo is None:
        raise ValueError("data sem fuso")
    return momento.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def ler_data(texto: str) -> datetime:
    return datetime.strptime(texto, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _agora(agora: datetime | None) -> datetime:
    if agora is None:
        return datetime.now(timezone.utc)
    if agora.tzinfo is None:
        raise ValueError("agora sem fuso")
    return agora


# -------------------------------------------------------------------------- documentos


def _documento(conteudo: Any, limite: int) -> Any:
    if isinstance(conteudo, (bytes, bytearray, memoryview, str)):
        return ler_json(conteudo, limite=limite)
    _conferir_valores(conteudo)
    return conteudo


def _conferir_schema(schema: str, documento: Any) -> None:
    erro = validate_document(schema, documento)
    if erro is not None:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, f"{erro.path or '(raiz)'}: {erro.message}")


def _unicos(valores: Iterable[str], o_que: str) -> None:
    vistos: set[str] = set()
    for valor in valores:
        if valor in vistos:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"{o_que} repetido: {valor[:80]}")
        vistos.add(valor)


def _conferir_manifesto(manifesto: Any) -> None:
    """Forma do manifesto: schema + o que o schema não diz (caminhos e wheels únicos; o ``caminho`` da
    ``entrada`` é um dos arquivos do pacote)."""
    _conferir_schema(SCHEMA_MANIFESTO, manifesto)
    caminhos = [arquivo["caminho"] for arquivo in manifesto.get("arquivos", [])]
    _unicos(caminhos, "caminho")
    dependencias = manifesto.get("dependencias")
    if dependencias:
        _unicos((wheel["nome"] for wheel in dependencias["wheels"]), "wheel")
    caminho_da_entrada = (manifesto.get("entrada") or {}).get("caminho")
    if caminho_da_entrada is not None and caminho_da_entrada not in caminhos:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, f"entrada.caminho fora dos arquivos do pacote: {caminho_da_entrada[:80]}")


def _conferir_chaves_declaradas(chaves: Iterable[Mapping[str, Any]]) -> dict[str, "ChaveDeclarada"]:
    declaradas: dict[str, ChaveDeclarada] = {}
    for chave in chaves:
        try:
            calculado = key_id(chave["chave_publica"])
        except ValueError as exc:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"chave {chave['key_id']}: {exc}") from exc
        if calculado != chave["key_id"]:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"key_id {chave['key_id']} não é o da chave ({calculado})")
        if calculado in declaradas:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"key_id repetido: {calculado}")
        declaradas[calculado] = ChaveDeclarada(key_id=calculado, papel=chave["papel"], chave_publica=chave["chave_publica"])
    return declaradas


@dataclass(frozen=True)
class ChaveDeclarada:
    key_id: str
    papel: str
    chave_publica: str


@dataclass(frozen=True)
class DeclaracaoVerificada:
    """Declaração que passou pela raiz. ``documento`` é o documento inteiro, como veio (para servir ao Agent)."""

    sequencia: int
    emitida_em: datetime
    valida_ate: datetime
    chaves: Mapping[str, ChaveDeclarada]
    raiz_key_id: str
    documento: Mapping[str, Any]

    def chaves_do_papel(self, papel: str) -> list[ChaveDeclarada]:
        return [chave for chave in self.chaves.values() if chave.papel == papel]


def _chave_da_raiz(raiz: str | ec.EllipticCurvePublicKey | None) -> ec.EllipticCurvePublicKey:
    if raiz is None:
        raise _recusa(Recusa.RAIZ_INVALIDA, "raiz não criada")
    try:
        return _como_chave(raiz)
    except ValueError as exc:
        raise _recusa(Recusa.RAIZ_INVALIDA, f"raiz pinada: {exc}") from exc


def verificar_declaracao(
    documento: Any,
    *,
    raiz: str | ec.EllipticCurvePublicKey | None,
    agora: datetime | None = None,
    sequencia_vista: int = 0,
) -> DeclaracaoVerificada:
    """Confere a declaração de chaves contra a raiz pinada, nesta ordem: raiz (``RAIZ_INVALIDA``) ->
    forma (``MANIFESTO_INVALIDO``) -> assinatura da raiz (``RAIZ_INVALIDA``) -> validade
    (``DECLARACAO_VENCIDA``) -> sequência (``DECLARACAO_ANTIGA``, se menor que ``sequencia_vista``).

    ``documento``: bytes/str do arquivo (lido no perfil estrito) ou o objeto já lido. ``raiz``: PEM da
    raiz pinada (``carregar_raiz()``) ou ``None`` se ainda não existe."""
    chave_raiz = _chave_da_raiz(raiz)
    doc = _documento(documento, LIMITE_DECLARACAO)
    _conferir_schema(SCHEMA_DECLARACAO, doc)
    declaracao = doc["declaracao"]
    emitida_em, valida_ate = ler_data(declaracao["emitida_em"]), ler_data(declaracao["valida_ate"])
    if valida_ate <= emitida_em:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, "valida_ate não é depois de emitida_em")
    if valida_ate - emitida_em > VALIDADE_MAXIMA:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, "validade acima de 366 dias")
    chaves = _conferir_chaves_declaradas(declaracao["chaves"])

    raiz_key_id = key_id(chave_raiz)
    assinatura = doc["assinatura"]
    if assinatura["key_id"] != raiz_key_id:
        raise _recusa(Recusa.RAIZ_INVALIDA, f"assinada por {assinatura['key_id']}, a raiz pinada é {raiz_key_id}")
    if not assinatura_confere(chave_raiz, declaracao, assinatura["assinatura"]):
        raise _recusa(Recusa.RAIZ_INVALIDA, "a assinatura da raiz não confere")

    if _agora(agora) > valida_ate:
        raise _recusa(Recusa.DECLARACAO_VENCIDA, f"venceu em {declaracao['valida_ate']}")
    if declaracao["sequencia"] < sequencia_vista:
        raise _recusa(Recusa.DECLARACAO_ANTIGA, f"sequência {declaracao['sequencia']}, já vista {sequencia_vista}")
    return DeclaracaoVerificada(
        sequencia=declaracao["sequencia"],
        emitida_em=emitida_em,
        valida_ate=valida_ate,
        chaves=MappingProxyType(chaves),
        raiz_key_id=raiz_key_id,
        documento=doc,
    )


@dataclass(frozen=True)
class ManifestoVerificado:
    """Envelope que passou pela declaração. ``assinado_por``: key_id da assinatura que conferiu."""

    manifesto: Mapping[str, Any]
    tipo: str
    chave: str
    versao: str
    versao_minima: str
    pacote_sha256: str | None  # None no tipo pasta (Fase 5c): o código fica na pasta da máquina
    pacote_tamanho: int | None
    assinado_por: str
    digest_hex: str

    @property
    def arquivos(self) -> list[Mapping[str, Any]] | None:
        return self.manifesto.get("arquivos")

    @property
    def entrada(self) -> Mapping[str, Any] | None:
        """Como rodar (tipos ``automacao`` e ``pasta``): ``{modo, tipo, caminho?, modulo?, funcao?, argumentos?}``."""
        return self.manifesto.get("entrada")


def verificar_manifesto(envelope: Any, declaracao: DeclaracaoVerificada, *, piso: str | None = None) -> ManifestoVerificado:
    """Confere o envelope contra uma declaração já verificada: forma (``MANIFESTO_INVALIDO``) ->
    chave declarada (``CHAVE_DESCONHECIDA``) -> papel (``PAPEL_ERRADO``) -> assinatura
    (``ASSINATURA_INVALIDA``) -> ``versao >= versao_minima`` e ``>= piso`` (``ABAIXO_DO_PISO``).

    Vale se pelo menos uma assinatura de chave declarada com o papel do tipo confere. Não confere a
    validade da declaração de novo: para a cadeia inteira use ``verificar_publicacao``."""
    doc = _documento(envelope, LIMITE_ENVELOPE)
    _conferir_schema(SCHEMA_ENVELOPE, doc)
    manifesto = doc["manifesto"]
    _conferir_manifesto(manifesto)
    assinaturas = doc["assinaturas"]
    _unicos((assinatura["key_id"] for assinatura in assinaturas), "key_id da assinatura")
    if piso is not None:
        _partes_da_versao(piso)

    declaradas = [assinatura for assinatura in assinaturas if assinatura["key_id"] in declaracao.chaves]
    if not declaradas:
        raise _recusa(Recusa.CHAVE_DESCONHECIDA, "nenhuma assinatura é de chave declarada")
    papel = PAPEL_DO_TIPO[manifesto["tipo"]]
    do_papel = [assinatura for assinatura in declaradas if declaracao.chaves[assinatura["key_id"]].papel == papel]
    if not do_papel:
        raise _recusa(Recusa.PAPEL_ERRADO, f"tipo {manifesto['tipo']} exige chave de papel {papel}")
    assinado_por = next(
        (
            assinatura["key_id"]
            for assinatura in do_papel
            if assinatura_confere(declaracao.chaves[assinatura["key_id"]].chave_publica, manifesto, assinatura["assinatura"])
        ),
        None,
    )
    if assinado_por is None:
        raise _recusa(Recusa.ASSINATURA_INVALIDA, "nenhuma assinatura confere com o manifesto")

    if comparar_versoes(manifesto["versao"], manifesto["versao_minima"]) < 0:
        raise _recusa(Recusa.ABAIXO_DO_PISO, f"versão {manifesto['versao']} abaixo da mínima {manifesto['versao_minima']}")
    if piso is not None and comparar_versoes(manifesto["versao"], piso) < 0:
        raise _recusa(Recusa.ABAIXO_DO_PISO, f"versão {manifesto['versao']} abaixo do piso {piso}")
    return ManifestoVerificado(
        manifesto=manifesto,
        tipo=manifesto["tipo"],
        chave=manifesto["chave"],
        versao=manifesto["versao"],
        versao_minima=manifesto["versao_minima"],
        pacote_sha256=(manifesto.get("pacote") or {}).get("sha256"),
        pacote_tamanho=(manifesto.get("pacote") or {}).get("tamanho"),
        assinado_por=assinado_por,
        digest_hex=digest(manifesto).hex(),
    )


# ------------------------------------------------------------------------------ pacote

Pacote = bytes | bytearray | memoryview | str | Path | BinaryIO


def _resumo_do_fluxo(fluxo: BinaryIO, limite: int) -> tuple[int, str]:
    """Lê no máximo ``limite + 1`` bytes: o bastante para saber que passou do tamanho."""
    resumo, lidos = hashlib.sha256(), 0
    while lidos <= limite:
        bloco = fluxo.read(min(_BLOCO, limite + 1 - lidos))
        if not bloco:
            break
        lidos += len(bloco)
        resumo.update(bloco)
    return lidos, resumo.hexdigest()


def _conferir_fluxo(fluxo: BinaryIO, tamanho: int, sha256: str, o_que: str) -> None:
    lidos, resumo = _resumo_do_fluxo(fluxo, tamanho)
    if lidos != tamanho:
        raise _recusa(Recusa.TAMANHO_DIFERENTE, f"{o_que}: {'mais' if lidos > tamanho else lidos} bytes, declarado {tamanho}")
    if resumo != sha256:
        raise _recusa(Recusa.HASH_DIFERENTE, f"{o_que}: SHA-256 diferente do declarado")


def _conferir_zip(fluxo: BinaryIO, arquivos: list[Mapping[str, Any]]) -> None:
    declarados = {arquivo["caminho"]: arquivo for arquivo in arquivos}
    try:
        with zipfile.ZipFile(fluxo) as zip_:
            entradas = [info for info in zip_.infolist() if not info.is_dir()]
            nomes = [info.filename for info in entradas]
            if len(set(nomes)) != len(nomes):
                raise _recusa(Recusa.HASH_DIFERENTE, "o ZIP tem nome repetido")
            if set(nomes) != set(declarados):
                raise _recusa(Recusa.HASH_DIFERENTE, "os arquivos do ZIP não são exatamente os declarados")
            for info in entradas:
                esperado = declarados[info.filename]
                if info.file_size != esperado["tamanho"]:
                    raise _recusa(Recusa.TAMANHO_DIFERENTE, f"{info.filename}: tamanho diferente do declarado")
                with zip_.open(info) as conteudo:
                    _conferir_fluxo(conteudo, esperado["tamanho"], esperado["sha256"], info.filename)
    except PublicacaoRecusada:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, ValueError, OSError) as exc:
        raise _recusa(Recusa.HASH_DIFERENTE, "o pacote não abre como o ZIP declarado") from exc


def verificar_pacote(manifesto: ManifestoVerificado | Mapping[str, Any], pacote: Pacote) -> None:
    """Tamanho (``TAMANHO_DIFERENTE``) e SHA-256 (``HASH_DIFERENTE``) do pacote antes de abrir; depois,
    se o manifesto lista ``arquivos``, o ZIP precisa ter exatamente esses arquivos, cada um com o
    tamanho e o SHA-256 declarados. ``pacote``: bytes, caminho do arquivo ou arquivo binário com seek."""
    dados = manifesto.manifesto if isinstance(manifesto, ManifestoVerificado) else manifesto
    tamanho, sha256 = dados["pacote"]["tamanho"], dados["pacote"]["sha256"]
    arquivos = dados.get("arquivos")
    if isinstance(pacote, (bytes, bytearray, memoryview)):
        _conferir_pacote_aberto(io.BytesIO(bytes(pacote)), tamanho, sha256, arquivos)
    elif isinstance(pacote, (str, Path)):
        with open(pacote, "rb") as fluxo:
            _conferir_pacote_aberto(fluxo, tamanho, sha256, arquivos)
    else:
        _conferir_pacote_aberto(pacote, tamanho, sha256, arquivos)


def _conferir_pacote_aberto(fluxo: BinaryIO, tamanho: int, sha256: str, arquivos: list[Mapping[str, Any]] | None) -> None:
    inicio = fluxo.tell() if arquivos else 0
    _conferir_fluxo(fluxo, tamanho, sha256, "pacote")
    if arquivos:
        fluxo.seek(inicio)
        _conferir_zip(fluxo, arquivos)


def verificar_publicacao(
    envelope: Any,
    pacote: Pacote,
    *,
    declaracao: Any,
    raiz: str | ec.EllipticCurvePublicKey | None,
    agora: datetime | None = None,
    sequencia_vista: int = 0,
    piso: str | None = None,
) -> ManifestoVerificado:
    """A cadeia inteira (item 6 do desenho): raiz -> declaração -> envelope -> pacote -> arquivos.
    Levanta ``PublicacaoRecusada`` com o primeiro código que falhar; devolve o manifesto verificado."""
    verificada = verificar_declaracao(declaracao, raiz=raiz, agora=agora, sequencia_vista=sequencia_vista)
    manifesto = verificar_manifesto(envelope, verificada, piso=piso)
    verificar_pacote(manifesto, pacote)
    return manifesto


# ----------------------------------------------------------------------------- montagem


def _resumo_e_tamanho(pacote: bytes | bytearray | Path | str) -> tuple[str, int]:
    if isinstance(pacote, (bytes, bytearray)):
        return hashlib.sha256(pacote).hexdigest(), len(pacote)
    resumo, tamanho = hashlib.sha256(), 0
    with open(pacote, "rb") as fluxo:
        while bloco := fluxo.read(_BLOCO):
            resumo.update(bloco)
            tamanho += len(bloco)
    return resumo.hexdigest(), tamanho


def arquivos_do_zip(pacote: bytes | bytearray | Path | str) -> list[dict[str, Any]]:
    """``[{caminho, sha256, tamanho}]`` de cada arquivo do ZIP (pastas não entram), em ordem de caminho."""
    origem = io.BytesIO(bytes(pacote)) if isinstance(pacote, (bytes, bytearray)) else pacote
    arquivos = []
    with zipfile.ZipFile(origem) as zip_:
        for info in zip_.infolist():
            if info.is_dir():
                continue
            resumo = hashlib.sha256()
            with zip_.open(info) as conteudo:
                while bloco := conteudo.read(_BLOCO):
                    resumo.update(bloco)
            # ``orig_filename``: o nome como está no ZIP. No Windows o ``filename`` troca ``\`` por ``/``, e o
            # Portal aceitaria um nome que o Agent (que lê o nome cru) recusa.
            arquivos.append({"caminho": info.orig_filename, "sha256": resumo.hexdigest(), "tamanho": info.file_size})
    return sorted(arquivos, key=lambda arquivo: arquivo["caminho"])


def montar_manifesto_da_pasta(
    *,
    chave: str,
    versao: str,
    versao_minima: str,
    publicado_em: datetime,
    arquivos: list[Mapping[str, Any]],
    entrada: Mapping[str, Any],
) -> dict[str, Any]:
    """O manifesto de uma pasta local (Fase 5c, tipo ``pasta``): sem pacote; cada arquivo da pasta com o seu SHA-256
    e tamanho (em ordem de caminho) e a entrada. O que a chave de conteúdo assina, no PC de quem publica, pela janela."""
    manifesto: dict[str, Any] = {
        "formato": FORMATO_MANIFESTO,
        "tipo": "pasta",
        "chave": chave,
        "versao": versao,
        "versao_minima": versao_minima,
        "publicado_em": formatar_data(publicado_em),
        "arquivos": [{"caminho": a["caminho"], "sha256": str(a["sha256"]).lower(), "tamanho": a["tamanho"]}
                     for a in sorted(arquivos, key=lambda a: a["caminho"])],
        "entrada": {campo: (list(valor) if campo == "argumentos" else valor) for campo, valor in entrada.items()},
    }
    _conferir_valores(manifesto)
    _conferir_manifesto(manifesto)
    if comparar_versoes(versao, versao_minima) < 0:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, f"versão {versao} abaixo da mínima {versao_minima}")
    return manifesto


def montar_manifesto(
    *,
    tipo: str,
    chave: str,
    versao: str,
    versao_minima: str,
    publicado_em: datetime,
    pacote: bytes | bytearray | Path | str,
    commit: str | None = None,
    listar_arquivos: bool = False,
    dependencias: Mapping[str, Any] | None = None,
    entrada: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Monta o manifesto de uma versão (o que a chave de publicação vai assinar) a partir do pacote.
    ``listar_arquivos``: o pacote é um ZIP e o manifesto leva cada arquivo. ``entrada``: como rodar o
    pacote (obrigatória no tipo ``automacao``). Levanta ``PublicacaoRecusada(MANIFESTO_INVALIDO)`` se o
    resultado sai do contrato ou se a versão é menor que a mínima."""
    sha256, tamanho = _resumo_e_tamanho(pacote)
    manifesto: dict[str, Any] = {
        "formato": FORMATO_MANIFESTO,
        "tipo": tipo,
        "chave": chave,
        "versao": versao,
        "versao_minima": versao_minima,
        "publicado_em": formatar_data(publicado_em),
        "pacote": {"sha256": sha256, "tamanho": tamanho},
    }
    if commit is not None:
        manifesto["commit"] = commit
    if listar_arquivos:
        try:
            manifesto["arquivos"] = arquivos_do_zip(pacote)
        except (zipfile.BadZipFile, OSError) as exc:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, "listar_arquivos pede um pacote ZIP") from exc
    if dependencias is not None:
        manifesto["dependencias"] = {
            "lock_sha256": dependencias["lock_sha256"],
            "wheels": [{"nome": wheel["nome"], "sha256": wheel["sha256"]} for wheel in dependencias["wheels"]],
        }
    if entrada is not None:
        manifesto["entrada"] = {campo: (list(valor) if campo == "argumentos" else valor) for campo, valor in entrada.items()}
    _conferir_valores(manifesto)
    _conferir_manifesto(manifesto)
    if comparar_versoes(versao, versao_minima) < 0:
        raise _recusa(Recusa.MANIFESTO_INVALIDO, f"versão {versao} abaixo da mínima {versao_minima}")
    return manifesto


def digest_base64url(manifesto: Mapping[str, Any]) -> str:
    """O ``value`` do ``POST {vault}/keys/{chave}/sign`` (alg ES256): SHA-256 do JCS em base64url."""
    return codificar_b64url(digest(manifesto))


def montar_envelope(manifesto: Mapping[str, Any], assinaturas: Iterable[Mapping[str, str]]) -> dict[str, Any]:
    """``{manifesto, assinaturas}`` conferido contra o schema. Cada assinatura: ``{key_id, assinatura}``
    (o ``alg`` é sempre ES256)."""
    envelope = {
        "manifesto": dict(manifesto),
        "assinaturas": [
            {"key_id": assinatura["key_id"], "alg": ALG, "assinatura": assinatura["assinatura"]} for assinatura in assinaturas
        ],
    }
    _conferir_valores(envelope)
    _conferir_schema(SCHEMA_ENVELOPE, envelope)
    _conferir_manifesto(envelope["manifesto"])
    _unicos((assinatura["key_id"] for assinatura in envelope["assinaturas"]), "key_id da assinatura")
    return envelope


def montar_pedido_de_declaracao(
    *,
    chaves: Iterable[Mapping[str, str]],
    sequencia: int,
    gerado_em: datetime,
    validade_dias: int = 365,
) -> dict[str, Any]:
    """O ``pedido-de-declaracao.json`` que a ferramenta da raiz assina. Cada chave:
    ``{papel, chave_publica, descricao?}``; o key_id é calculado aqui e o PEM sai normalizado."""
    itens = []
    for chave in chaves:
        try:
            pem = pem_da_chave(chave["chave_publica"])
        except ValueError as exc:
            raise _recusa(Recusa.MANIFESTO_INVALIDO, f"chave de papel {chave.get('papel')}: {exc}") from exc
        item = {"key_id": key_id(pem), "papel": chave["papel"], "chave_publica": pem}
        if chave.get("descricao"):
            item["descricao"] = chave["descricao"]
        itens.append(item)
    pedido = {
        "formato": FORMATO_PEDIDO,
        "gerado_em": formatar_data(gerado_em),
        "sequencia": sequencia,
        "validade_dias": validade_dias,
        "chaves": itens,
    }
    _conferir_valores(pedido)
    _conferir_schema(SCHEMA_PEDIDO, pedido)
    _unicos((item["key_id"] for item in itens), "key_id")
    return pedido
