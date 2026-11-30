#!/usr/bin/env python3
"""Ferramenta da raiz de confiança das publicações do Portal de Automações (Biason).

Roda de qualquer PC com Python 3.9+ e o pacote ``cryptography`` (nada do Portal). Contrato em
``contracts/release/v1`` (README e vetores de teste).

    python raiz.py criar --pasta E:\\
    python raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\\raiz-privada.pem [--raiz-publica E:\\raiz.pem]
    python raiz.py conferir --raiz-publica raiz.pem [--declaracao declaracao.json] [--raiz E:\\raiz-privada.pem]

- ``criar``: gera a raiz (ECDSA P-256), grava a privada em PKCS#8 PEM cifrada com a senha (PBES2:
  PBKDF2-HMAC-SHA256 com 600 000 iterações e AES-256-CBC) e a pública ``raiz.pem``, que vai para o
  repositório em ``contracts/release/v1/raiz/raiz.pem``. Nunca sobrescreve uma raiz.
- ``assinar``: lê o pedido que o Portal gerou, mostra cada chave (papel e key_id), pede confirmação e a
  senha, e grava ``declaracao.json`` (validade de no máximo 366 dias).
- ``conferir``: confere uma declaração contra a raiz pública e/ou se a privada abre com a senha.

A privada nunca é gravada nem mostrada em claro. A senha é lida sem eco e precisa de 16 caracteres ou mais.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TextIO

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

NOME_PRIVADA = "raiz-privada.pem"
NOME_PUBLICA = "raiz.pem"
NOME_DECLARACAO = "declaracao.json"
SENHA_MINIMA = 16
SENHA_MAXIMA = 1024
ITERACOES = 600_000
VALIDADE_MAXIMA_DIAS = 366
LIMITE_JSON = 65_536
MAIOR_INTEIRO = 2**53 - 1
PAPEIS = ("agent", "conteudo")
FORMATO_PEDIDO = "biason-pedido-de-chaves/1"
FORMATO_DECLARACAO = "biason-chaves/1"
_ORDEM_P256 = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_DATA = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z")
_KEY_ID = re.compile(r"[0-9a-f]{16}")
_B64URL = re.compile(r"[A-Za-z0-9_-]{1,128}")
_INVISIVEIS = re.compile("[\u0000-\u001f\u007f-\u009f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_SURROGATE = re.compile("[\ud800-\udfff]")


class Falha(Exception):
    """Para a ferramenta com uma mensagem para a pessoa (sai com código 1)."""


class Recusada(Falha):
    """A declaração não vale. ``codigo`` é o de ``contracts/release/v1/codigos-de-recusa.json``."""

    def __init__(self, codigo: str, detalhe: str) -> None:
        super().__init__(f"{codigo}: {detalhe}")
        self.codigo = codigo


# ------------------------------------------------------------------------- JSON e JCS


def _recusar_decimal(texto: str) -> Any:
    raise Recusada("MANIFESTO_INVALIDO", "número com casa decimal ou expoente")


def _recusar_constante(texto: str) -> Any:
    raise Recusada("MANIFESTO_INVALIDO", f"{texto} não é JSON")


def _sem_repeticao(pares: List[Any]) -> Dict[str, Any]:
    objeto: Dict[str, Any] = {}
    for chave, valor in pares:
        if chave in objeto:
            raise Recusada("MANIFESTO_INVALIDO", f"chave JSON repetida: {_visivel(chave)}")
        objeto[chave] = valor
    return objeto


def ler_json(conteudo: Any) -> Any:
    """JSON no perfil do contrato: UTF-8, sem casa decimal, sem chave repetida, até 64 KB."""
    if isinstance(conteudo, (bytes, bytearray)):
        if len(conteudo) > LIMITE_JSON:
            raise Recusada("MANIFESTO_INVALIDO", "arquivo grande demais")
        try:
            conteudo = bytes(conteudo).decode("utf-8")
        except UnicodeDecodeError:
            raise Recusada("MANIFESTO_INVALIDO", "o arquivo não é UTF-8") from None
    if len(conteudo) > LIMITE_JSON:
        raise Recusada("MANIFESTO_INVALIDO", "arquivo grande demais")
    try:
        valor = json.loads(conteudo, parse_float=_recusar_decimal, parse_constant=_recusar_constante, object_pairs_hook=_sem_repeticao)
    except Recusada:
        raise
    except (ValueError, RecursionError):
        raise Recusada("MANIFESTO_INVALIDO", "JSON ilegível") from None
    canonicalizar(valor)  # confere inteiros, textos e tipos
    return valor


def _texto_jcs(texto: str) -> str:
    if _SURROGATE.search(texto):
        raise Recusada("MANIFESTO_INVALIDO", "texto com surrogate solto")
    saida = ['"']
    for caractere in texto:
        if caractere == '"':
            saida.append('\\"')
        elif caractere == "\\":
            saida.append("\\\\")
        elif caractere in "\b\f\n\r\t":
            saida.append({"\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}[caractere])
        elif caractere < " ":
            saida.append("\\u%04x" % ord(caractere))
        else:
            saida.append(caractere)
    saida.append('"')
    return "".join(saida)


def _jcs(valor: Any) -> str:
    if valor is None:
        return "null"
    if valor is True:
        return "true"
    if valor is False:
        return "false"
    if isinstance(valor, int):
        if abs(valor) > MAIOR_INTEIRO:
            raise Recusada("MANIFESTO_INVALIDO", "inteiro acima de 2^53-1")
        return str(int(valor))
    if isinstance(valor, str):
        return _texto_jcs(valor)
    if isinstance(valor, (list, tuple)):
        return "[" + ",".join(_jcs(item) for item in valor) + "]"
    if isinstance(valor, dict):
        if not all(isinstance(chave, str) for chave in valor):
            raise Recusada("MANIFESTO_INVALIDO", "chave de objeto que não é texto")
        textos = {chave: _texto_jcs(chave) for chave in valor}
        # RFC 8785, 3.2.3: ordem pelas unidades UTF-16 (não pelos code points).
        chaves = sorted(valor, key=lambda chave: chave.encode("utf-16-be"))
        return "{" + ",".join(textos[chave] + ":" + _jcs(valor[chave]) for chave in chaves) + "}"
    raise Recusada("MANIFESTO_INVALIDO", f"valor que não é JSON ({type(valor).__name__})")


def canonicalizar(valor: Any) -> bytes:
    """JCS (RFC 8785) no perfil do contrato: chaves pela ordem UTF-16, sem número com casa decimal."""
    return _jcs(valor).encode("utf-8")


# --------------------------------------------------------------------- chaves e assinatura


def chave_publica(pem: Any) -> ec.EllipticCurvePublicKey:
    if not isinstance(pem, str) or not pem.strip() or len(pem) > 1024:
        raise ValueError("chave pública ausente ou grande demais")
    try:
        chave = serialization.load_pem_public_key(pem.encode("ascii"))
    except (ValueError, UnicodeEncodeError, TypeError):
        raise ValueError("chave pública ilegível") from None
    if not isinstance(chave, ec.EllipticCurvePublicKey) or not isinstance(chave.curve, ec.SECP256R1):
        raise ValueError("a chave precisa ser ECDSA P-256")
    return chave


def pem_publico(chave: ec.EllipticCurvePublicKey) -> str:
    return chave.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")


def key_id(chave: ec.EllipticCurvePublicKey) -> str:
    """16 primeiros hex de SHA-256 do DER da SubjectPublicKeyInfo."""
    der = chave.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()[:16]


def _b64url(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def assinar(chave: ec.EllipticCurvePrivateKey, documento: Any) -> str:
    """ES256 sobre o JCS; P1363 (r||s, 64 bytes) em base64url sem padding."""
    r, s = decode_dss_signature(chave.sign(canonicalizar(documento), ec.ECDSA(hashes.SHA256())))
    return _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def assinatura_confere(chave: ec.EllipticCurvePublicKey, documento: Any, assinatura: Any) -> bool:
    if not isinstance(assinatura, str) or not _B64URL.fullmatch(assinatura) or len(assinatura) % 4 == 1:
        return False
    bruta = base64.urlsafe_b64decode(assinatura + "=" * (-len(assinatura) % 4))
    if len(bruta) != 64 or _b64url(bruta) != assinatura:
        return False
    r, s = int.from_bytes(bruta[:32], "big"), int.from_bytes(bruta[32:], "big")
    if not (0 < r < _ORDEM_P256 and 0 < s < _ORDEM_P256):
        return False
    try:
        chave.verify(encode_dss_signature(r, s), canonicalizar(documento), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


# ------------------------------------------------- privada cifrada (PKCS#8, PBES2)

# OIDs em DER: PBES2, PBKDF2, HMAC-SHA256 e AES-256-CBC (RFC 8018).
_OID_PBES2 = bytes.fromhex("06092a864886f70d01050d")
_OID_PBKDF2 = bytes.fromhex("06092a864886f70d01050c")
_OID_HMAC_SHA256 = bytes.fromhex("06082a864886f70d0209")
_OID_AES256_CBC = bytes.fromhex("060960864801650304012a")


def _der(tag: int, conteudo: bytes) -> bytes:
    tamanho = len(conteudo)
    if tamanho < 0x80:
        cabecalho = bytes([tamanho])
    else:
        bytes_do_tamanho = tamanho.to_bytes((tamanho.bit_length() + 7) // 8, "big")
        cabecalho = bytes([0x80 | len(bytes_do_tamanho)]) + bytes_do_tamanho
    return bytes([tag]) + cabecalho + conteudo


def _sequencia(*partes: bytes) -> bytes:
    return _der(0x30, b"".join(partes))


def _inteiro(numero: int) -> bytes:
    return _der(0x02, numero.to_bytes(numero.bit_length() // 8 + 1, "big"))


def cifrar_privada(chave: ec.EllipticCurvePrivateKey, senha: str, iteracoes: int = ITERACOES) -> bytes:
    """PEM ``ENCRYPTED PRIVATE KEY`` (PKCS#8, PBES2: PBKDF2-HMAC-SHA256 + AES-256-CBC). O texto em claro
    só existe na memória. Abre com ``openssl pkcs8`` ou ``load_pem_private_key`` com a mesma senha."""
    sal, iv = os.urandom(16), os.urandom(16)
    chave_aes = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sal, iterations=iteracoes).derive(senha.encode("utf-8"))
    em_claro = chave.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    preenchedor = padding.PKCS7(128).padder()
    cifrador = Cipher(algorithms.AES(chave_aes), modes.CBC(iv)).encryptor()
    cifrado = cifrador.update(preenchedor.update(em_claro) + preenchedor.finalize()) + cifrador.finalize()
    algoritmo = _sequencia(
        _OID_PBES2,
        _sequencia(
            _sequencia(_OID_PBKDF2, _sequencia(_der(0x04, sal), _inteiro(iteracoes), _sequencia(_OID_HMAC_SHA256, b"\x05\x00"))),
            _sequencia(_OID_AES256_CBC, _der(0x04, iv)),
        ),
    )
    corpo = base64.b64encode(_sequencia(algoritmo, _der(0x04, cifrado))).decode("ascii")
    linhas = [corpo[i:i + 64] for i in range(0, len(corpo), 64)]
    return ("-----BEGIN ENCRYPTED PRIVATE KEY-----\n" + "\n".join(linhas) + "\n-----END ENCRYPTED PRIVATE KEY-----\n").encode("ascii")


def abrir_privada(conteudo: bytes, senha: str) -> ec.EllipticCurvePrivateKey:
    if b"ENCRYPTED PRIVATE KEY" not in conteudo:
        raise Falha("o arquivo da raiz não é uma chave cifrada")
    try:
        chave = serialization.load_pem_private_key(conteudo, password=senha.encode("utf-8"))
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise Falha("senha errada ou arquivo da raiz danificado") from None
    if not isinstance(chave, ec.EllipticCurvePrivateKey) or not isinstance(chave.curve, ec.SECP256R1):
        raise Falha("o arquivo da raiz não tem uma chave ECDSA P-256")
    return chave


# ----------------------------------------------------------------- pedido e declaração


def _data(texto: Any, campo: str, codigo: str = "MANIFESTO_INVALIDO") -> datetime:
    if not isinstance(texto, str) or not _DATA.fullmatch(texto):
        raise Recusada(codigo, f"{campo}: data fora do formato AAAA-MM-DDTHH:MM:SSZ")
    try:
        return datetime.strptime(texto, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise Recusada(codigo, f"{campo}: data que não existe") from None


def _formatar(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _inteiro_do_json(valor: Any, campo: str, minimo: int, maximo: int) -> int:
    if not isinstance(valor, int) or isinstance(valor, bool) or not minimo <= valor <= maximo:
        raise Recusada("MANIFESTO_INVALIDO", f"{campo}: inteiro de {minimo} a {maximo}")
    return valor


def _campos(objeto: Any, onde: str, obrigatorios: tuple, opcionais: tuple = ()) -> Dict[str, Any]:
    if not isinstance(objeto, dict):
        raise Recusada("MANIFESTO_INVALIDO", f"{onde}: precisa ser um objeto")
    faltando = [campo for campo in obrigatorios if campo not in objeto]
    sobrando = [campo for campo in objeto if campo not in obrigatorios + opcionais]
    if faltando or sobrando:
        raise Recusada("MANIFESTO_INVALIDO", f"{onde}: faltando {faltando or '-'}, a mais {[_visivel(c) for c in sobrando] or '-'}")
    return objeto


def _chaves(itens: Any, onde: str, com_descricao: bool) -> List[Dict[str, Any]]:
    if not isinstance(itens, list) or not 1 <= len(itens) <= 8:
        raise Recusada("MANIFESTO_INVALIDO", f"{onde}: de 1 a 8 chaves")
    vistas = set()
    chaves = []
    for indice, item in enumerate(itens):
        lugar = f"{onde}[{indice}]"
        _campos(item, lugar, ("key_id", "papel", "chave_publica"), ("descricao",) if com_descricao else ())
        if item["papel"] not in PAPEIS:
            raise Recusada("MANIFESTO_INVALIDO", f"{lugar}: papel precisa ser agent ou conteudo")
        if not isinstance(item["key_id"], str) or not _KEY_ID.fullmatch(item["key_id"]):
            raise Recusada("MANIFESTO_INVALIDO", f"{lugar}: key_id fora do formato")
        try:
            chave = chave_publica(item["chave_publica"])
        except ValueError as exc:
            raise Recusada("MANIFESTO_INVALIDO", f"{lugar}: {exc}") from None
        calculado = key_id(chave)
        if calculado != item["key_id"]:
            raise Recusada("MANIFESTO_INVALIDO", f"{lugar}: o key_id {item['key_id']} não é o da chave ({calculado})")
        if calculado in vistas:
            raise Recusada("MANIFESTO_INVALIDO", f"{lugar}: chave repetida ({calculado})")
        vistas.add(calculado)
        descricao = item.get("descricao")
        if descricao is not None and (not isinstance(descricao, str) or not 1 <= len(descricao) <= 200 or _INVISIVEIS.search(descricao)):
            raise Recusada("MANIFESTO_INVALIDO", f"{lugar}: descrição com caracteres de controle ou grande demais")
        chaves.append({"key_id": calculado, "papel": item["papel"], "chave_publica": pem_publico(chave), "descricao": descricao})
    return chaves


def ler_pedido(conteudo: bytes) -> Dict[str, Any]:
    """Confere o pedido do Portal (``pedido-de-declaracao.schema.json``) sem confiar em nada dele:
    recalcula cada key_id da chave pública."""
    pedido = _campos(ler_json(conteudo), "pedido", ("formato", "gerado_em", "sequencia", "validade_dias", "chaves"))
    if pedido["formato"] != FORMATO_PEDIDO:
        raise Recusada("MANIFESTO_INVALIDO", f"formato do pedido precisa ser {FORMATO_PEDIDO}")
    _data(pedido["gerado_em"], "gerado_em")
    _inteiro_do_json(pedido["sequencia"], "sequencia", 1, MAIOR_INTEIRO)
    if not isinstance(pedido["validade_dias"], int) or isinstance(pedido["validade_dias"], bool) or pedido["validade_dias"] < 1:
        raise Recusada("MANIFESTO_INVALIDO", "validade_dias precisa ser um inteiro positivo")
    if pedido["validade_dias"] > VALIDADE_MAXIMA_DIAS:
        raise Falha(f"validade acima de 1 ano ({pedido['validade_dias']} dias; o máximo é {VALIDADE_MAXIMA_DIAS})")
    pedido["chaves"] = _chaves(pedido["chaves"], "chaves", com_descricao=True)
    return pedido


def conferir_declaracao(documento: Any, raiz: ec.EllipticCurvePublicKey, agora: datetime, sequencia_vista: int = 0) -> Dict[str, Any]:
    """Mesma ordem e mesmos códigos do Portal e do Agent: forma -> assinatura da raiz -> validade -> sequência."""
    documento = _campos(documento, "documento", ("declaracao", "assinatura"))
    corpo = _campos(documento["declaracao"], "declaracao", ("formato", "emitida_em", "valida_ate", "sequencia", "chaves"))
    if corpo["formato"] != FORMATO_DECLARACAO:
        raise Recusada("MANIFESTO_INVALIDO", f"formato precisa ser {FORMATO_DECLARACAO}")
    emitida_em, valida_ate = _data(corpo["emitida_em"], "emitida_em"), _data(corpo["valida_ate"], "valida_ate")
    if valida_ate <= emitida_em:
        raise Recusada("MANIFESTO_INVALIDO", "valida_ate não é depois de emitida_em")
    if valida_ate - emitida_em > timedelta(days=VALIDADE_MAXIMA_DIAS):
        raise Recusada("MANIFESTO_INVALIDO", "validade acima de 366 dias")
    _inteiro_do_json(corpo["sequencia"], "sequencia", 1, MAIOR_INTEIRO)
    chaves = _chaves(corpo["chaves"], "chaves", com_descricao=False)
    assinatura = _campos(documento["assinatura"], "assinatura", ("key_id", "alg", "assinatura"))
    if assinatura["alg"] != "ES256" or not isinstance(assinatura["assinatura"], str) or not _B64URL.fullmatch(assinatura["assinatura"]):
        raise Recusada("MANIFESTO_INVALIDO", "assinatura fora do formato (ES256, base64url)")
    if not isinstance(assinatura["key_id"], str) or not _KEY_ID.fullmatch(assinatura["key_id"]):
        raise Recusada("MANIFESTO_INVALIDO", "key_id da assinatura fora do formato")

    if assinatura["key_id"] != key_id(raiz):
        raise Recusada("RAIZ_INVALIDA", f"assinada por {assinatura['key_id']}, a raiz é {key_id(raiz)}")
    if not assinatura_confere(raiz, corpo, assinatura["assinatura"]):
        raise Recusada("RAIZ_INVALIDA", "a assinatura da raiz não confere")
    if agora > valida_ate:
        raise Recusada("DECLARACAO_VENCIDA", f"venceu em {corpo['valida_ate']}")
    if corpo["sequencia"] < sequencia_vista:
        raise Recusada("DECLARACAO_ANTIGA", f"sequência {corpo['sequencia']}, já vista {sequencia_vista}")
    return {"sequencia": corpo["sequencia"], "emitida_em": emitida_em, "valida_ate": valida_ate, "chaves": chaves}


# ----------------------------------------------------------------------------- arquivos


def _visivel(texto: Any) -> str:
    """Sem caracteres de controle nem de direção de texto: o terminal mostra o que está escrito."""
    return _INVISIVEIS.sub("?", str(texto))


def _ler(caminho: Path, o_que: str) -> bytes:
    try:
        return caminho.read_bytes()
    except FileNotFoundError:
        raise Falha(f"{o_que} não encontrado: {caminho}") from None
    except OSError as exc:
        raise Falha(f"não consegui ler {o_que} ({caminho}): {exc.strerror}") from None


def _gravar_novo(caminho: Path, conteudo: bytes, sobrescrever: bool = False) -> None:
    """Grava sem nunca sobrescrever (a não ser que pedido), com permissão só do dono onde há."""
    bandeiras = os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0) | (os.O_TRUNC if sobrescrever else os.O_EXCL)
    try:
        descritor = os.open(str(caminho), bandeiras, 0o600)
    except FileExistsError:
        raise Falha(f"já existe {caminho}; nada foi sobrescrito") from None
    except OSError as exc:
        raise Falha(f"não consegui gravar {caminho}: {exc.strerror}") from None
    with os.fdopen(descritor, "wb") as arquivo:
        arquivo.write(conteudo)


def _publica_do_arquivo(caminho: Path) -> ec.EllipticCurvePublicKey:
    try:
        return chave_publica(_ler(caminho, "raiz pública").decode("ascii", "replace"))
    except ValueError as exc:
        raise Falha(f"{caminho}: {exc}") from None


# ------------------------------------------------------------------------------ comandos


class Ferramenta:
    def __init__(self, *, ler_senha: Callable[[str], str], perguntar: Callable[[str], str], agora: Callable[[], datetime],
                 saida: TextIO, iteracoes: int) -> None:
        self.ler_senha = ler_senha
        self.perguntar = perguntar
        self.agora = agora
        self.saida = saida
        self.iteracoes = iteracoes

    def escrever(self, texto: str = "") -> None:
        self.saida.write(texto + "\n")
        self.saida.flush()

    def _agora(self) -> datetime:
        return self.agora().astimezone(timezone.utc).replace(microsecond=0)

    def criar(self, pasta: Path) -> None:
        if not pasta.is_dir():
            raise Falha(f"a pasta não existe: {pasta}")
        privada, publica = pasta / NOME_PRIVADA, pasta / NOME_PUBLICA
        for arquivo in (privada, publica):
            if arquivo.exists():
                raise Falha(f"já existe {arquivo}. A ferramenta nunca sobrescreve uma raiz.")
        senha = self.ler_senha(f"Senha da raiz (mínimo {SENHA_MINIMA} caracteres, não aparece): ")
        if len(senha) < SENHA_MINIMA:
            raise Falha(f"senha curta: {len(senha)} caracteres; o mínimo é {SENHA_MINIMA}. Nada foi criado.")
        if len(senha) > SENHA_MAXIMA:
            raise Falha("senha longa demais. Nada foi criado.")
        if self.ler_senha("Repita a senha: ") != senha:
            raise Falha("as senhas não são iguais. Nada foi criado.")

        chave = ec.generate_private_key(ec.SECP256R1())
        cifrada = cifrar_privada(chave, senha, self.iteracoes)
        if key_id(abrir_privada(cifrada, senha).public_key()) != key_id(chave.public_key()):
            raise Falha("a chave cifrada não abriu igual; nada foi gravado")
        _gravar_novo(privada, cifrada)
        _gravar_novo(publica, pem_publico(chave.public_key()).encode("ascii"))
        self.escrever(f"Raiz criada. key_id: {key_id(chave.public_key())}")
        self.escrever(f"  privada (cifrada com a senha): {privada}")
        self.escrever(f"  pública: {publica}")
        self.escrever("Próximos passos:")
        self.escrever(f"  1. Copie {NOME_PUBLICA} para contracts/release/v1/raiz/raiz.pem no repositório.")
        self.escrever(f"  2. Faça uma cópia de {NOME_PRIVADA} em outro pendrive, guardado no cofre.")
        self.escrever("  3. Guarde a senha separada dos pendrives.")

    def assinar(self, pedido_caminho: Path, raiz_caminho: Path, publica_caminho: Optional[Path], saida_caminho: Optional[Path],
                dias: Optional[int], sobrescrever: bool) -> None:
        pedido = ler_pedido(_ler(pedido_caminho, "pedido"))
        validade = pedido["validade_dias"] if dias is None else dias
        if validade > VALIDADE_MAXIMA_DIAS:
            raise Falha(f"validade acima de 1 ano ({validade} dias; o máximo é {VALIDADE_MAXIMA_DIAS})")
        if validade < 1:
            raise Falha("a validade precisa ser de pelo menos 1 dia")
        destino = saida_caminho or pedido_caminho.with_name(NOME_DECLARACAO)
        if destino.exists() and not sobrescrever:
            raise Falha(f"já existe {destino}; use --saida para outro nome ou --sobrescrever")
        publica = _publica_do_arquivo(publica_caminho) if publica_caminho else None
        cifrada = _ler(raiz_caminho, "arquivo da raiz")

        agora = self._agora()
        valida_ate = agora + timedelta(days=validade)
        self.escrever("Declaração de chaves a assinar")
        self.escrever(f"  sequência: {pedido['sequencia']}")
        self.escrever(f"  vale de {_formatar(agora)} até {_formatar(valida_ate)} ({validade} dias)")
        self.escrever(f"  chaves ({len(pedido['chaves'])}):")
        for chave in pedido["chaves"]:
            self.escrever(f"    - papel {chave['papel']:<8}  key_id {chave['key_id']}" + (f"  ({_visivel(chave['descricao'])})" if chave["descricao"] else ""))
        for papel in PAPEIS:
            if not any(chave["papel"] == papel for chave in pedido["chaves"]):
                self.escrever(f"  ATENÇÃO: nenhuma chave de papel {papel}; o que for assinado com esse papel deixa de valer.")
        self.escrever("Confira cada key_id com o que o Portal mostra em Configurações > Publicação.")
        if self.perguntar("Digite SIM para assinar: ").strip() != "SIM":
            raise Falha("cancelado: nada foi assinado")

        chave_raiz = abrir_privada(cifrada, self.ler_senha("Senha da raiz: "))
        raiz = chave_raiz.public_key()
        if publica is not None and key_id(publica) != key_id(raiz):
            raise Falha(f"a privada é da raiz {key_id(raiz)}, não da {key_id(publica)} informada em --raiz-publica")
        corpo = {
            "formato": FORMATO_DECLARACAO,
            "emitida_em": _formatar(agora),
            "valida_ate": _formatar(valida_ate),
            "sequencia": pedido["sequencia"],
            "chaves": [{"key_id": c["key_id"], "papel": c["papel"], "chave_publica": c["chave_publica"]} for c in pedido["chaves"]],
        }
        documento = {"declaracao": corpo, "assinatura": {"key_id": key_id(raiz), "alg": "ES256", "assinatura": assinar(chave_raiz, corpo)}}
        conferir_declaracao(documento, raiz, agora)
        _gravar_novo(destino, (json.dumps(documento, ensure_ascii=False, indent=2) + "\n").encode("utf-8"), sobrescrever)
        self.escrever(f"Assinada pela raiz {key_id(raiz)} e gravada em {destino}.")
        self.escrever("Envie esse arquivo no Portal (Configurações > Publicação); o Portal confere com a raiz antes de valer.")

    def conferir(self, publica_caminho: Path, declaracao_caminho: Optional[Path], raiz_caminho: Optional[Path]) -> None:
        publica = _publica_do_arquivo(publica_caminho)
        self.escrever(f"Raiz pública: key_id {key_id(publica)}")
        if declaracao_caminho is not None:
            agora = self._agora()
            info = conferir_declaracao(ler_json(_ler(declaracao_caminho, "declaração")), publica, agora)
            restante = info["valida_ate"] - agora
            self.escrever(f"Declaração válida: sequência {info['sequencia']}, emitida em {_formatar(info['emitida_em'])}, "
                          f"vale até {_formatar(info['valida_ate'])} (faltam {restante.days} dias)")
            for chave in info["chaves"]:
                self.escrever(f"    - papel {chave['papel']:<8}  key_id {chave['key_id']}")
        if raiz_caminho is not None:
            privada = abrir_privada(_ler(raiz_caminho, "arquivo da raiz"), self.ler_senha("Senha da raiz: "))
            if key_id(privada.public_key()) != key_id(publica):
                raise Falha(f"a privada é da raiz {key_id(privada.public_key())}, não desta raiz pública")
            self.escrever("A privada abre com a senha e é desta raiz.")


def _argumentos() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="raiz.py", description="Raiz de confiança das publicações do Portal de Automações.")
    comandos = parser.add_subparsers(dest="comando", required=True)
    criar = comandos.add_parser("criar", help="gera a raiz e grava a privada cifrada e a pública")
    criar.add_argument("--pasta", required=True, type=Path, help="pasta do pendrive")
    assinar_ = comandos.add_parser("assinar", help="assina o pedido de declaração do Portal")
    assinar_.add_argument("--pedido", required=True, type=Path, help="pedido-de-declaracao.json baixado do Portal")
    assinar_.add_argument("--raiz", required=True, type=Path, help=f"{NOME_PRIVADA} (cifrada)")
    assinar_.add_argument("--raiz-publica", type=Path, help=f"{NOME_PUBLICA}: confere que a privada é desta raiz")
    assinar_.add_argument("--saida", type=Path, help=f"onde gravar (padrão: {NOME_DECLARACAO} ao lado do pedido)")
    assinar_.add_argument("--dias", type=int, help=f"validade em dias (padrão: a do pedido; máximo {VALIDADE_MAXIMA_DIAS})")
    assinar_.add_argument("--sobrescrever", action="store_true", help="sobrescreve a declaração de saída se já existir")
    conferir = comandos.add_parser("conferir", help="confere uma declaração e/ou se a privada abre com a senha")
    conferir.add_argument("--raiz-publica", required=True, type=Path, help=NOME_PUBLICA)
    conferir.add_argument("--declaracao", type=Path, help=NOME_DECLARACAO)
    conferir.add_argument("--raiz", type=Path, help=f"{NOME_PRIVADA}: pede a senha e confere que abre")
    return parser


def main(argv: Optional[List[str]] = None, *, ler_senha: Callable[[str], str] = getpass.getpass, perguntar: Callable[[str], str] = input,
         agora: Callable[[], datetime] = lambda: datetime.now(timezone.utc), saida: Optional[TextIO] = None, iteracoes: int = ITERACOES) -> int:
    args = _argumentos().parse_args(argv)
    ferramenta = Ferramenta(ler_senha=ler_senha, perguntar=perguntar, agora=agora, saida=saida or sys.stdout, iteracoes=iteracoes)
    try:
        if args.comando == "criar":
            ferramenta.criar(args.pasta)
        elif args.comando == "assinar":
            ferramenta.assinar(args.pedido, args.raiz, args.raiz_publica, args.saida, args.dias, args.sobrescrever)
        else:
            ferramenta.conferir(args.raiz_publica, args.declaracao, args.raiz)
    except Recusada as recusa:
        ferramenta.escrever(f"RECUSADA ({recusa.codigo}): {_visivel(recusa)}")
        return 1
    except Falha as falha:
        ferramenta.escrever(f"ERRO: {_visivel(falha)}")
        return 1
    except (KeyboardInterrupt, EOFError):
        ferramenta.escrever("Cancelado: nada foi gravado.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
