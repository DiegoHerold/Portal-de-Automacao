"""Distribuição de uma versão para várias máquinas (Fase 3, 09/12/2026).

Cada máquina tem a sua implantação, independente das outras:

``na_fila`` (esperando vaga ou a máquina voltar) → ``enviada`` (está no estado desejado; esperando o Agent) →
``baixando`` (com progresso) → ``verificando`` → ``preparando`` → ``testando`` → ``pronta`` | ``falhou`` |
``nao_atende``. Mais: ``bloqueada`` (incompatível ao criar; nunca enviada) e ``cancelada`` (saiu da fila por
cancelamento).

Fase 4 (10/12/2026): ``testando`` (a máquina roda os testes de prontidão) e ``aguardando_configuracao`` (falta valor
obrigatório da configuração; aberta, "aguardando intervenção", sem ocupar vaga: corrigida a configuração, o Portal
manda uma revisão nova e a máquina segue). Cada linha guarda a ``etapa`` do último andamento (diagnostico ...
disponivel).

Ocupam vaga no limite ``distribuicao.simultaneas`` (do Portal todo): enviada, baixando, verificando, preparando e
testando, só de máquina com o Agent conectado. A linha já na máquina cuja versão saiu do estado desejado dela termina
como ``falhou`` (``RETIRADA_DOS_DESTINOS`` ou ``VERSAO_INDISPONIVEL``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

NA_FILA = "na_fila"
ENVIADA = "enviada"
BAIXANDO = "baixando"
VERIFICANDO = "verificando"
PREPARANDO = "preparando"
TESTANDO = "testando"
AGUARDANDO_CONFIGURACAO = "aguardando_configuracao"
PRONTA = "pronta"
FALHOU = "falhou"
NAO_ATENDE = "nao_atende"
BLOQUEADA = "bloqueada"
CANCELADA = "cancelada"
ESTADOS = (NA_FILA, ENVIADA, BAIXANDO, VERIFICANDO, PREPARANDO, TESTANDO, AGUARDANDO_CONFIGURACAO, PRONTA, FALHOU,
           NAO_ATENDE, BLOQUEADA, CANCELADA)

OCUPAM_VAGA = (ENVIADA, BAIXANDO, VERIFICANDO, PREPARANDO, TESTANDO)
# Já na máquina (a versão está no estado desejado dela) e ainda sem fim.
NA_MAQUINA = OCUPAM_VAGA + (AGUARDANDO_CONFIGURACAO,)
ABERTOS = (NA_FILA,) + NA_MAQUINA
TERMINAIS = (PRONTA, FALHOU, NAO_ATENDE, BLOQUEADA, CANCELADA)
PODEM_TENTAR_DE_NOVO = (FALHOU, NAO_ATENDE, BLOQUEADA)

EM_ANDAMENTO = "em_andamento"
CONCLUIDA = "concluida"
COM_PROBLEMAS = "com_problemas"
SITUACAO_CANCELADA = "cancelada"

MAXIMO_DE_MAQUINAS = 200
MAXIMO_NO_HISTORICO = 50

# O estado que a máquina conta (``agent.desired_state.status``) → o estado na distribuição. Os outros estados do
# contrato (aguardando_maquina_livre, aplicando...) não mudam a linha (só a etapa).
PELO_ANDAMENTO = {"baixando": BAIXANDO, "verificando": VERIFICANDO, "preparando": PREPARANDO, "testando": TESTANDO,
                  "aguardando_configuracao": AGUARDANDO_CONFIGURACAO, "ok": PRONTA, "falhou": FALHOU,
                  "nao_atende": NAO_ATENDE}
# Com motivos (um por requisito ou por campo da configuração: ``configuracao:<chave>``).
COM_MOTIVOS = (NAO_ATENDE, AGUARDANDO_CONFIGURACAO)
ETAPAS = ("diagnostico", "download", "integridade", "ambiente", "pre_instalacao", "dependencias", "configuracao",
          "testes", "registro", "disponivel")
# Mensagem da falha por código (o resto: "A máquina não conseguiu preparar a versão (<código>).").
ERROS_CONHECIDOS = {"READINESS_FAILED": "A versão foi reprovada nos testes de prontidão da máquina (READINESS_FAILED)."}


class DistribuicaoInvalida(ValueError):
    pass


def iso(momento: datetime) -> str:
    return momento.astimezone(UTC).isoformat().replace("+00:00", "Z")


def situacao(estados: Iterable[str], *, cancelada: bool) -> str:
    """``cancelada`` (alguém cancelou), ``em_andamento`` (alguma máquina ainda na fila, preparando, testando ou
    aguardando a configuração), ``concluida`` (todas prontas) ou ``com_problemas`` (acabou e alguma falhou, não atende
    ou foi bloqueada)."""
    lista = list(estados)
    if cancelada:
        return SITUACAO_CANCELADA
    if any(e in ABERTOS for e in lista):
        return EM_ANDAMENTO
    if lista and all(e == PRONTA for e in lista):
        return CONCLUIDA
    return COM_PROBLEMAS


def contagem(estados: Iterable[str]) -> dict[str, int]:
    saida: dict[str, int] = {}
    for estado in estados:
        saida[estado] = saida.get(estado, 0) + 1
    return saida


def com_historico(historico: list[dict[str, Any]] | None, estado: str, em: datetime,
                  detalhe: str | None = None) -> list[dict[str, Any]]:
    """Acrescenta a mudança de estado; ficam as últimas ``MAXIMO_NO_HISTORICO``."""
    entrada: dict[str, Any] = {"estado": estado, "em": iso(em), "detalhe": (detalhe or None) and detalhe[:300]}
    return (list(historico or []) + [entrada])[-MAXIMO_NO_HISTORICO:]


def conferir_maquinas(maquinas: Any) -> list[str]:
    """De 1 a 200 ids, sem repetir."""
    if (not isinstance(maquinas, list) or not 1 <= len(maquinas) <= MAXIMO_DE_MAQUINAS
            or any(not isinstance(m, str) or not 1 <= len(m) <= 80 for m in maquinas)):
        raise DistribuicaoInvalida(f"Escolha de 1 a {MAXIMO_DE_MAQUINAS} máquinas.")
    if len(set(maquinas)) != len(maquinas):
        raise DistribuicaoInvalida("A mesma máquina foi escolhida mais de uma vez.")
    return list(maquinas)


def etapa_do_andamento(item: Mapping[str, Any]) -> str | None:
    """A etapa da implantação que o item conta (Fase 4, só com o recurso implantacao)."""
    etapa = item.get("etapa")
    return etapa if etapa in ETAPAS else None


def mudanca_pelo_andamento(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """O que um item ``kind: automation`` do andamento muda numa linha aberta: ``{estado, progresso, motivos,
    erro_codigo, erro}``, ou ``None`` se o estado não muda a distribuição."""
    estado = PELO_ANDAMENTO.get(str(item.get("state")))
    if estado is None:
        return None
    progresso = item.get("progresso") if estado == BAIXANDO else None
    motivos = []
    if estado in COM_MOTIVOS:
        for motivo in item.get("motivos") or []:
            if isinstance(motivo, Mapping):
                motivos.append({"requisito": str(motivo.get("requisito") or "")[:120],
                                "detalhe": str(motivo.get("detalhe") or "")[:300]})
    codigo = item.get("error_code") if estado == FALHOU else None
    codigo = codigo if isinstance(codigo, str) else None
    erro = None
    if estado == FALHOU:
        erro = ERROS_CONHECIDOS.get(codigo or "", f"A máquina não conseguiu preparar a versão ({codigo}).")
    return {"estado": estado,
            "progresso": progresso if isinstance(progresso, int) and not isinstance(progresso, bool) else None,
            "motivos": motivos, "erro_codigo": codigo, "erro": erro}
