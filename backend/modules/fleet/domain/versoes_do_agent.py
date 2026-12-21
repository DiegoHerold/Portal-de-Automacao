"""Versões do Portal Biason (o Agent) e anéis de atualização (Fase 4 do plano do Agent, seções 5.4 e 9).

As versões vêm do projeto: ``agent/versoes/<versao>/`` com ``nucleo.zip`` e ``manifesto-assinado.json``, assinados no
PC de quem monta (``tools/publicacao``, D1 de 30/11/2026). O Portal confere cada uma pela cadeia inteira
(raiz → declaração → manifesto → pacote) e só distribui: quem invadir o Portal não publica código.

Anéis (seção 9.3 e D16):

- ``piloto`` recebe a maior versão válida que não está pausada, assim que ela aparece;
- ``estavel`` recebe a maior versão **promovida** que não está pausada. A promoção é automática 24 h depois de a
  versão entrar no piloto, se pelo menos uma máquina já roda essa versão; ou manual, pelo botão "Promover".
- O primeiro retorno à versão anterior numa máquina **pausa** a versão: ela sai dos dois anéis (o anel volta para a
  anterior) até alguém retomar. Retomar recomeça a contagem das 24 h.

Uma máquina nunca volta de versão por ordem do Portal (seção 5.4): quem está numa versão acima do alvo fica nela. O
piso (``minimum_version`` do estado desejado) é a maior ``versao_minima`` entre as versões válidas.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cmp_to_key
from typing import Any, Iterable, Mapping

from modules.shared.infrastructure.confianca import comparar_versoes

CHAVE = "portal-biason"
PILOTO = "piloto"
ESTAVEL = "estavel"
ANEIS = (PILOTO, ESTAVEL)
ANEL_PADRAO = ESTAVEL
PROMOVER_DEPOIS = timedelta(hours=24)
PISO_INICIAL = "0.0.0"

# Situação de uma versão na tela.
NO_PILOTO = "piloto"
PROMOVIDA = "estavel"
PAUSADA = "pausada"
RECUSADA = "recusada"

# Códigos do Portal além dos do contrato (``confianca.Recusa``).
SEM_DECLARACAO = "SEM_DECLARACAO"
PASTA_INCOMPLETA = "PASTA_INCOMPLETA"
OUTRA_VERSAO = "OUTRA_VERSAO"          # o manifesto é de outra versão, de outro tipo ou de outra chave

# O que a máquina conta em ``agent.desired_state.status`` (contracts/desired-state/v1).
VOLTOU_PARA_ANTERIOR = "voltou_para_anterior"
EM_OBSERVACAO = "em_observacao"


class AnelInvalido(ValueError):
    pass


def validar_anel(valor: Any) -> str:
    if valor not in ANEIS:
        raise AnelInvalido("anel: use 'piloto' ou 'estavel'.")
    return valor


@dataclass(frozen=True)
class VersaoNoProjeto:
    """Uma pasta de ``agent/versoes``. ``recusa``: o código quando ela não vale (a tela mostra; não vai a máquina)."""

    versao: str
    recusa: str | None = None
    detalhe: str | None = None
    versao_minima: str | None = None
    publicado_em: str | None = None
    commit: str | None = None
    tamanho: int | None = None
    assinado_por: str | None = None

    @property
    def valida(self) -> bool:
        return self.recusa is None


@dataclass(frozen=True)
class AndamentoDaVersao:
    """O que o Portal guarda de cada versão válida: desde quando está no piloto, promoção e pausa."""

    versao: str
    vista_em: datetime
    piloto_desde: datetime
    promovida_em: datetime | None = None
    promovida_por: str | None = None
    pausada_em: datetime | None = None
    pausada_por: str | None = None
    motivo_da_pausa: str | None = None

    @property
    def situacao(self) -> str:
        if self.pausada_em is not None:
            return PAUSADA
        return PROMOVIDA if self.promovida_em is not None else NO_PILOTO


def ordenar(versoes: Iterable[str]) -> list[str]:
    """Da maior para a menor (SemVer)."""
    return sorted(versoes, key=cmp_to_key(comparar_versoes), reverse=True)


def alvos(validas: Iterable[str], andamentos: Mapping[str, AndamentoDaVersao]) -> dict[str, str | None]:
    """A versão que cada anel recebe agora (``None``: nenhuma)."""
    ativas = [v for v in ordenar(validas) if v in andamentos and andamentos[v].pausada_em is None]
    piloto = ativas[0] if ativas else None
    estavel = next((v for v in ativas if andamentos[v].promovida_em is not None), None)
    return {PILOTO: piloto, ESTAVEL: estavel}


def piso(versoes: Iterable[VersaoNoProjeto]) -> str:
    """A maior ``versao_minima`` entre as válidas (o piso que vai no estado desejado)."""
    minimas = [v.versao_minima for v in versoes if v.valida and v.versao_minima]
    return ordenar(minimas)[0] if minimas else PISO_INICIAL


def pronta_para_promover(andamento: AndamentoDaVersao, agora: datetime, maquinas_nela: int) -> bool:
    """24 h no piloto sem pausa e pelo menos uma máquina rodando a versão (sem isso ninguém testou)."""
    return (andamento.pausada_em is None and andamento.promovida_em is None and maquinas_nela > 0
            and agora - andamento.piloto_desde >= PROMOVER_DEPOIS)


def versao_desejada(alvo: str | None, atual: str | None) -> str | None:
    """O que vai no estado desejado: o alvo do anel; sem alvo, a versão que a máquina já tem (nada muda)."""
    return alvo or atual


def horario_no_contrato(horario: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """``{dias, inicio, fim}`` da máquina → ``{days, start, end}`` de ``desired-state.schema.json``."""
    if not horario:
        return None
    return {"days": list(horario["dias"]), "start": horario["inicio"], "end": horario["fim"]}


# Fase 4: o que este Portal entende além do contrato básico (o Agent só usa o que é novo quando o recurso vem).
# Agent 0.5.0: 'ambiente' (o Portal entrega as variáveis de ambiente pela rota do preparo).
RECURSOS = ("inventario", "implantacao", "ambiente", "dados")
# Daqui em diante o Agent só aceita a versão que terminou a implantação na máquina (ADR-063).
VERSAO_QUE_EXIGE_IMPLANTACAO = "0.5.0"


def exige_implantacao(versao_do_agent: str | None) -> bool:
    """Versão desconhecida ou fora do formato: não se afirma nada (a oferta vai e o Agent decide)."""
    try:
        return comparar_versoes(str(versao_do_agent or ""), VERSAO_QUE_EXIGE_IMPLANTACAO) >= 0
    except Exception:  # noqa: BLE001 - texto que não é versão
        return False


def documento_do_estado_desejado(*, machine_id: str, tipo: str, anel: str, versao: str, minimo: str,
                                 horario: Mapping[str, Any] | None, simultaneas: int,
                                 automacoes: list[dict[str, Any]] | None = None,
                                 runtimes: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """O estado desejado sem ``revision`` e ``issued_at`` (é o que se compara para saber se mudou)."""
    return {
        "machine_id": machine_id,
        "machine_type": tipo,
        "ring": anel,
        "agent": {"version": versao, "minimum_version": minimo},
        "runtimes": runtimes or [],
        "browsers": [],
        "automations": automacoes or [],
        "person_hours": horario_no_contrato(horario) if tipo == "pc_funcionario" else None,
        "background_concurrency": simultaneas,
        "recursos": list(RECURSOS),
    }


def item_do_agent(andamento: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """O item ``kind: agent`` do último ``agent.desired_state.status`` da máquina."""
    for item in (andamento or {}).get("items") or []:
        if isinstance(item, Mapping) and item.get("kind") == "agent":
            return dict(item)
    return None
