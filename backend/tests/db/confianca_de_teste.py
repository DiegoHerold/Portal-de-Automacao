"""A cadeia de confiança DE TESTE da publicação assinada (27/11/2026), para os testes de banco.

A raiz de verdade (``contracts/release/v1/raiz/raiz.pem``) ainda não existe e nenhum teste a cria: o
``tests/db/conftest.py`` aponta ``confianca.CAMINHO_RAIZ`` para um arquivo temporário com a raiz daqui
(e o Portal de verdade dos testes de ponta a ponta sobe por ``tests/db/app_de_teste.py``, que faz o
mesmo). As chaves "do Key Vault" (agent e conteúdo) também são locais: o Key Vault simulado
(``tests/db/cofre_simulado.py``) assina com elas.

- ``garantir_declaracao(db)``: a declaração vigente no banco é desta raiz e declara as duas chaves (se
  não for, grava uma nova com a sequência seguinte).
- ``assinar_versao(db, version_id, pacote=None)``: o envelope assinado da versão, como a publicação pelo
  Portal deixaria (para os testes que precisam de uma versão que vai ao Agent sem passar pelo login).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import text
from sqlalchemy.orm import Session

from modules.catalog.domain.publicacao import chave_da_automacao, entrada_da_versao
from modules.shared.infrastructure import confianca

RAIZ = ec.generate_private_key(ec.SECP256R1())
AGENT = ec.generate_private_key(ec.SECP256R1())
CONTEUDO = ec.generate_private_key(ec.SECP256R1())
RAIZ_PEM = confianca.pem_da_chave(RAIZ.public_key())
CHAVE_AGENT = "chave-agent-teste"
CHAVE_CONTEUDO = "chave-conteudo-teste"


def key_id(privada: ec.EllipticCurvePrivateKey) -> str:
    return confianca.key_id(privada.public_key())


def declaracao(sequencia: int, *, chaves: tuple[tuple[ec.EllipticCurvePrivateKey, str], ...] = ((AGENT, "agent"), (CONTEUDO, "conteudo")),
               raiz: ec.EllipticCurvePrivateKey = RAIZ, emitida_em: datetime | None = None,
               valida_ate: datetime | None = None) -> dict[str, Any]:
    """Uma declaração assinada pela raiz (de teste, ou outra), como a ferramenta da raiz grava."""
    emitida = emitida_em or datetime.now(UTC) - timedelta(minutes=5)
    corpo = {
        "formato": confianca.FORMATO_DECLARACAO,
        "emitida_em": confianca.formatar_data(emitida),
        "valida_ate": confianca.formatar_data(valida_ate or emitida + timedelta(days=365)),
        "sequencia": sequencia,
        "chaves": [{"key_id": key_id(c), "papel": p, "chave_publica": confianca.pem_da_chave(c.public_key())} for c, p in chaves],
    }
    return {"declaracao": corpo, "assinatura": {"key_id": key_id(raiz), "alg": confianca.ALG,
                                                "assinatura": confianca.assinar(raiz, corpo)}}


def texto(documento: dict[str, Any]) -> bytes:
    return json.dumps(documento, ensure_ascii=False, indent=2).encode("utf-8")


def maior_sequencia(db: Session) -> int:
    return int(db.execute(text("SELECT coalesce(max(sequencia), 0) FROM catalogo_declaracoes_de_chaves")).scalar())


def gravar_declaracao(db: Session, documento: dict[str, Any]) -> None:
    """Direto no banco (sem a rota): para preparar o cenário."""
    corpo = documento["declaracao"]
    bruto = texto(documento)
    db.execute(text(
        "INSERT INTO catalogo_declaracoes_de_chaves (id, sequencia, emitida_em, valida_ate, raiz_key_id, documento,"
        " documento_sha256, chaves) VALUES (:i, :s, :e, :v, :r, :d, :h, CAST(:c AS jsonb))"),
        {"i": f"dcl_{uuid.uuid4().hex[:24]}", "s": corpo["sequencia"], "e": confianca.ler_data(corpo["emitida_em"]),
         "v": confianca.ler_data(corpo["valida_ate"]), "r": documento["assinatura"]["key_id"], "d": bruto.decode("utf-8"),
         "h": hashlib.sha256(bruto).hexdigest(),
         "c": json.dumps([{"key_id": c["key_id"], "papel": c["papel"]} for c in corpo["chaves"]])})
    db.commit()


def garantir_declaracao(db: Session) -> int:
    """A vigente é desta raiz, válida e com as duas chaves de teste; senão grava a seguinte. Devolve a sequência."""
    vigente = db.execute(text("SELECT documento, sequencia FROM catalogo_declaracoes_de_chaves ORDER BY sequencia DESC LIMIT 1")).first()
    if vigente is not None:
        try:
            lida = confianca.verificar_declaracao(vigente[0], raiz=RAIZ_PEM, sequencia_vista=vigente[1])
            if {key_id(AGENT), key_id(CONTEUDO)} <= set(lida.chaves):
                return vigente[1]
        except confianca.PublicacaoRecusada:
            pass
    sequencia = maior_sequencia(db) + 1
    gravar_declaracao(db, declaracao(sequencia))
    return sequencia


def assinar_versao(db: Session, version_id: int, pacote: bytes | None = None, *,
                   chave: ec.EllipticCurvePrivateKey = CONTEUDO) -> dict[str, Any]:
    """Envelope assinado da versão com o pacote registrado (SHA-256 e tamanho do banco; com ``pacote``,
    também a lista de arquivos do ZIP). Troca o envelope que já houver. Devolve o envelope."""
    sequencia = garantir_declaracao(db)
    linha = db.execute(text(
        "SELECT a.key, a.slug, v.version, p.id, p.sha256, p.size_bytes, v.manifest FROM automation_versions v"
        " JOIN automations a ON a.id = v.automation_id JOIN automation_packages p ON p.id = v.package_id WHERE v.id = :v"),
        {"v": version_id}).one()
    manifesto: dict[str, Any] = {
        "formato": confianca.FORMATO_MANIFESTO, "tipo": "automacao", "chave": chave_da_automacao(linha[0], linha[6], linha[1]),
        "versao": linha[2],
        "versao_minima": "0.0.0", "publicado_em": confianca.formatar_data(datetime.now(UTC)),
        "pacote": {"sha256": linha[4], "tamanho": linha[5]},
        # Como rodar (o Agent só aprende pela entrada assinada): a do automation.yaml da versão.
        "entrada": entrada_da_versao(linha[6]),
    }
    if pacote is not None:
        manifesto["arquivos"] = confianca.arquivos_do_zip(pacote)
    envelope = confianca.montar_envelope(manifesto, [{"key_id": key_id(chave), "assinatura": confianca.assinar(chave, manifesto)}])
    db.execute(text("DELETE FROM catalogo_publicacoes WHERE automation_version_id = :v"), {"v": version_id})
    db.execute(text(
        "INSERT INTO catalogo_publicacoes (id, automation_version_id, package_id, tipo, chave, versao, envelope, manifesto_sha256,"
        " key_id, declaracao_sequencia) VALUES (:i, :v, :p, 'automacao', :c, :ve, CAST(:e AS jsonb), :h, :k, :s)"),
        {"i": f"pub_{uuid.uuid4().hex[:24]}", "v": version_id, "p": linha[3], "c": manifesto["chave"], "ve": linha[2],
         "e": json.dumps(envelope), "h": confianca.digest(manifesto).hex(), "k": key_id(chave), "s": sequencia})
    db.execute(text("UPDATE automation_packages SET signature = :a, signature_algorithm = 'ES256', signing_key_id = :k WHERE id = :p"),
               {"a": envelope["assinaturas"][0]["assinatura"], "k": key_id(chave), "p": linha[3]})
    db.commit()
    return envelope
