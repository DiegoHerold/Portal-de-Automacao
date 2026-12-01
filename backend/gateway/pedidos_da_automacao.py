"""O que a automação pede ao Portal durante a execução, igual nos dois modos (ADR-018): e-mail pelo Portal e registro
do e-mail mandado pela máquina. O modo direto chega pelo token do job (``gateway/direct_gateway``); o modo agente, pelo
núcleo do Agent, com a sessão dele e a tentativa (``gateway/agent_gateway/pedidos.py``). Quem chama monta o
``Contexto`` (tirado da credencial, nunca do corpo) e lê o corpo JSON.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

LIMITE_CORPO = 1_000_000
LIMITE_CORPO_DO_EMAIL = 4_000_000  # 2,5 MB de anexos em base64 e o corpo


def erro(codigo: int, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=codigo, content={"erro": mensagem})


async def corpo_json(request: Request, limite: int = LIMITE_CORPO) -> dict[str, Any] | JSONResponse:
    if not (request.headers.get("content-type") or "").startswith("application/json"):
        return erro(415, "envie Content-Type: application/json")
    tamanho = int(request.headers.get("content-length") or 0)
    if tamanho > limite:
        return erro(413, f"corpo acima de {limite} bytes")
    corpo = b""
    async for parte in request.stream():
        corpo += parte
        if len(corpo) > limite:  # Content-Length mentiroso não passa
            return erro(413, f"corpo acima de {limite} bytes")
    try:
        dados = json.loads(corpo or b"{}")
    except ValueError:
        return erro(400, "JSON inválido")
    return dados if isinstance(dados, dict) else erro(400, "esperado um objeto JSON")


def pedir_email(db: Session, contexto: Any, corpo: dict[str, Any]) -> JSONResponse:
    """A automação pede um e-mail; o Portal manda pelo Graph. Corpo: ``para``, ``cc``, ``cco``, ``assunto``, ``html`` ou
    ``texto``, ``anexos`` (``[{"nome", "tipo", "conteudo_base64"}]``), ``responder_para``, ``tipo``,
    ``chave_idempotencia``, ``continuar``. Domínio fora da lista: 422 (registrado)."""
    import base64
    import binascii
    from dataclasses import replace

    from modules.telemetry.correio.api import build_correio
    from modules.telemetry.correio.correio import EmailInvalido, validar

    try:
        brutos = corpo.get("anexos") or []
        if not isinstance(brutos, list):
            raise EmailInvalido("anexos: lista de {nome, tipo, conteudo_base64}.")
        anexos = []
        for a in brutos:
            try:
                anexos.append((str(a.get("nome") or ""), str(a.get("tipo") or ""), base64.b64decode(str(a.get("conteudo_base64") or ""), validate=True)))
            except (AttributeError, binascii.Error) as exc:
                raise EmailInvalido("anexo com conteudo_base64 inválido.") from exc
        mensagem = validar(corpo, anexos)
        tipo = str(corpo.get("tipo") or "mensagem").strip().lower()[:40] or "mensagem"
        continuar = corpo.get("continuar") or []
        if not isinstance(continuar, list) or len(continuar) > 500:
            raise EmailInvalido("continuar: lista com as chaves dos itens (até 500).")
        aviso = None
        if continuar:  # o botão "Continuar processo" no e-mail da automação (13/11/2026)
            from modules.orchestration.pendencias.api import pendencias as _pendencias

            servico = _pendencias(db)
            aviso = servico.preparar_aviso_da_automacao(contexto.execution_id, contexto.automation_id, [str(c) for c in continuar],
                                                        [*mensagem.para, *mensagem.cc])
            if aviso is not None:
                from modules.orchestration.pendencias.aplicacao import injetar_botao

                mensagem.html = injetar_botao(mensagem.html or (mensagem.texto or "").replace("\n", "<br>"), servico.link(aviso.id),
                                              len(aviso.item_keys))
                tipo = "pendencia"
        registro = build_correio(db).pedir(replace(contexto, tipo=tipo), mensagem, corpo.get("chave_idempotencia"))
        if aviso is not None:
            from modules.orchestration.pendencias.repositorio import SqlAlchemyPendencias

            SqlAlchemyPendencias(db).ligar_email(aviso, registro.id)
        db.commit()
    except EmailInvalido as exc:
        db.rollback()
        return erro(422, str(exc))
    resposta = {"email_id": registro.id, "situacao": registro.situacao, "motivo": registro.motivo,
                **({"erro": registro.motivo} if registro.situacao == "recusado" else {})}
    return JSONResponse(status_code=422 if registro.situacao == "recusado" else 201, content=resposta)


def registrar_email(db: Session, contexto: Any, corpo: dict[str, Any]) -> JSONResponse:
    """A automação mandou pela máquina (Outlook, SMTP) e avisa. Corpo: ``para``, ``cc``, ``cco``, ``assunto``, ``meio``
    (outlook, smtp, outro), ``enviado_em``, ``anexos`` (só os nomes), ``resumo``."""
    from modules.telemetry.correio.api import build_correio
    from modules.telemetry.correio.correio import EmailInvalido

    try:
        registro = build_correio(db).registrar_da_maquina(contexto, corpo)
        db.commit()
    except EmailInvalido as exc:
        db.rollback()
        return erro(422, str(exc))
    return JSONResponse(status_code=201, content={"email_id": registro.id, "situacao": registro.situacao})
