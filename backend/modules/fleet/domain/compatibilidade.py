"""Compatibilidade de uma máquina com uma versão, antes de distribuir (Fase 3, 09/12/2026).

Cada requisito vira um motivo ``{requisito, situacao, detalhe}``:

- ``impeditivo``: sistema ou arquitetura fora do ``compatibility`` do manifesto; modo tela ou navegador numa máquina
  sem sessão interativa; memória total abaixo de ``resources.memory_mb``.
- ``intervencao``: programa obrigatório ausente ou fora da faixa com o componente de instalação ``manual``;
  componente fora do catálogo (não conferido); Python exato não publicado no Portal.
- ``instalar``: Python exato publicado no Portal e ainda não preparado na máquina; componente ``portal`` ausente.
- ``a_conferir``: acessos (só a máquina sabe) e o que a máquina não informou. Não muda a classe.
- ``opcional_ausente``: programa com ``obrigatorio: false`` que falta. Não muda a classe.
- ``ok``.

A classe é a pior situação (impeditivo → ``incompativel``, intervencao → ``requer_intervencao``, instalar →
``compativel_com_instalacao``, senão ``compativel``); por cima, ``nao_verificada`` (sem inventário ou com mais de
24 h) e, antes de tudo, ``offline`` (o Agent não está conectado agora; os motivos ainda saem do último inventário).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from modules.fleet.domain.deteccao import detectar
from modules.fleet.domain.requisitos import NAVEGADOR, TELA, Exigencias

COMPATIVEL = "compativel"
COMPATIVEL_COM_INSTALACAO = "compativel_com_instalacao"
REQUER_INTERVENCAO = "requer_intervencao"
INCOMPATIVEL = "incompativel"
OFFLINE = "offline"
NAO_VERIFICADA = "nao_verificada"
CLASSES = (COMPATIVEL, COMPATIVEL_COM_INSTALACAO, REQUER_INTERVENCAO, INCOMPATIVEL, OFFLINE, NAO_VERIFICADA)

OK = "ok"
INSTALAR = "instalar"
INTERVENCAO = "intervencao"
IMPEDITIVO = "impeditivo"
A_CONFERIR = "a_conferir"
OPCIONAL_AUSENTE = "opcional_ausente"
SITUACOES = (OK, INSTALAR, INTERVENCAO, IMPEDITIVO, A_CONFERIR, OPCIONAL_AUSENTE)

INVENTARIO_VALE_POR = timedelta(hours=24)
_PESO = {OK: 0, A_CONFERIR: 0, OPCIONAL_AUSENTE: 0, INSTALAR: 1, INTERVENCAO: 2, IMPEDITIVO: 3}
_CLASSE_PELO_PESO = {0: COMPATIVEL, 1: COMPATIVEL_COM_INSTALACAO, 2: REQUER_INTERVENCAO, 3: INCOMPATIVEL}
CADASTRE = "Não conferido: cadastre em Runtimes › Componentes."


@dataclass(frozen=True)
class MaquinaAvaliada:
    """O que o Portal sabe da máquina: se o Agent está conectado e o último perfil (``agent.profile.updated``)."""

    online: bool
    perfil: Mapping[str, Any] | None = None
    observado_em: datetime | None = None


@dataclass(frozen=True)
class Avaliacao:
    classe: str
    motivos: tuple[dict[str, str], ...]

    @property
    def incompativel(self) -> bool:
        return self.classe == INCOMPATIVEL or any(m["situacao"] == IMPEDITIVO for m in self.motivos)

    def impeditivos(self) -> list[dict[str, str]]:
        return [{"requisito": m["requisito"], "detalhe": m["detalhe"]} for m in self.motivos if m["situacao"] == IMPEDITIVO]


def _motivo(requisito: str, situacao: str, detalhe: str) -> dict[str, str]:
    return {"requisito": requisito[:120], "situacao": situacao, "detalhe": detalhe[:300]}


def inventario_do_perfil(perfil: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    bloco = (perfil or {}).get("inventario")
    return bloco if isinstance(bloco, Mapping) else None


def desatualizado(observado_em: datetime | None, agora: datetime) -> bool:
    return observado_em is None or agora - observado_em > INVENTARIO_VALE_POR


def _sistema(exigencias: Exigencias, perfil: Mapping[str, Any]) -> list[dict[str, str]]:
    motivos = []
    if exigencias.sistemas:
        sistema = perfil.get("operating_system")
        pedido = ", ".join(exigencias.sistemas)
        if not isinstance(sistema, str) or not sistema.strip():
            motivos.append(_motivo("sistema", A_CONFERIR, f"A versão pede {pedido}; a máquina não informou o sistema."))
        elif any(s in sistema.lower() for s in exigencias.sistemas):
            motivos.append(_motivo("sistema", OK, sistema))
        else:
            motivos.append(_motivo("sistema", IMPEDITIVO, f"A versão pede {pedido}; a máquina tem {sistema}."))
    if exigencias.arquiteturas:
        arquitetura = perfil.get("architecture")
        pedido = ", ".join(exigencias.arquiteturas)
        if not isinstance(arquitetura, str) or not arquitetura:
            motivos.append(_motivo("arquitetura", A_CONFERIR, f"A versão pede {pedido}; a máquina não informou a arquitetura."))
        elif arquitetura.lower() in exigencias.arquiteturas:
            motivos.append(_motivo("arquitetura", OK, arquitetura))
        else:
            motivos.append(_motivo("arquitetura", IMPEDITIVO, f"A versão pede {pedido}; a máquina é {arquitetura}."))
    if exigencias.memoria_mb is not None:
        memoria = perfil.get("total_memory_mb")
        if not isinstance(memoria, int) or isinstance(memoria, bool):
            motivos.append(_motivo("memória", A_CONFERIR, f"A versão pede {exigencias.memoria_mb} MB; a máquina não informou a memória."))
        elif memoria < exigencias.memoria_mb:
            motivos.append(_motivo("memória", IMPEDITIVO,
                                   f"A versão pede {exigencias.memoria_mb} MB de memória; a máquina tem {memoria} MB."))
        else:
            motivos.append(_motivo("memória", OK, f"{memoria} MB"))
    if exigencias.modo in (TELA, NAVEGADOR):
        sessao = perfil.get("interactive_session_supported")
        nome = "tela" if exigencias.modo == TELA else "navegador"
        if sessao is False:
            motivos.append(_motivo("sessão interativa", IMPEDITIVO,
                                   f"Automação de {nome} precisa de sessão interativa, e esta máquina não tem."))
        elif sessao is True:
            motivos.append(_motivo("sessão interativa", OK, "A máquina abre sessão interativa."))
        else:
            motivos.append(_motivo("sessão interativa", A_CONFERIR, "A máquina não informou se abre sessão interativa."))
    return motivos


def _python(exigencias: Exigencias, inventario: Mapping[str, Any]) -> list[dict[str, str]]:
    python = exigencias.python
    if not python:
        return []
    requisito = f"Python {python}"
    runtimes = inventario.get("runtimes") if isinstance(inventario.get("runtimes"), list) else []
    preparado = any(isinstance(r, Mapping) and r.get("chave") == "python" and r.get("versao") == python
                    and r.get("origem") == "portal" for r in runtimes)
    if preparado:
        return [_motivo(requisito, OK, "Já preparado pelo Portal Biason.")]
    if exigencias.python_publicado:
        return [_motivo(requisito, INSTALAR, "O Portal Biason prepara este Python na máquina.")]
    return [_motivo(requisito, INTERVENCAO, f"O Python {python} não está publicado no Portal: publique em Runtimes.")]


def _programas(exigencias: Exigencias, inventario: Mapping[str, Any]) -> list[dict[str, str]]:
    motivos = []
    for programa in exigencias.programas:
        componente = exigencias.componentes.get(programa["chave"])
        requisito = programa.get("nome") or programa["chave"]
        faixa = programa.get("versao")
        obrigatorio = programa.get("obrigatorio", True)
        deteccao = detectar(programa, inventario)
        if deteccao.atende is None:
            situacao = INTERVENCAO if obrigatorio else A_CONFERIR
            detalhe = CADASTRE if componente is None else "Componente desativado no catálogo: não conferido."
            motivos.append(_motivo(requisito, situacao, detalhe))
            continue
        if deteccao.atende:
            motivos.append(_motivo(requisito, OK, f"Achado{f' (versão {deteccao.versao})' if deteccao.versao else ''}."))
            continue
        if deteccao.encontrado:
            achado = f"a versão {deteccao.versao}" if deteccao.versao else "uma versão desconhecida"
            falta = f"Achado com {achado}, fora da faixa {faixa}."
        else:
            falta = "Não encontrado na máquina."
        if not obrigatorio:
            motivos.append(_motivo(requisito, OPCIONAL_AUSENTE, f"{falta} É opcional."))
        elif componente is not None and componente.instalacao == "portal":
            motivos.append(_motivo(requisito, INSTALAR, f"{falta} O Portal Biason instala."))
        else:
            instrucoes = f" {componente.instrucoes}" if componente is not None and componente.instrucoes else ""
            motivos.append(_motivo(requisito, INTERVENCAO, f"{falta} Instale na máquina.{instrucoes}"))
    return motivos


def avaliar(exigencias: Exigencias, maquina: MaquinaAvaliada, agora: datetime) -> Avaliacao:
    inventario = inventario_do_perfil(maquina.perfil)
    if maquina.perfil is None or inventario is None:
        detalhe = ("A máquina ainda não mandou o inventário." if maquina.perfil is None
                   else "A máquina mandou o perfil sem o inventário: atualize o Portal Biason dela.")
        motivos = (_motivo("inventário", A_CONFERIR, detalhe),)
        return Avaliacao(OFFLINE if not maquina.online else NAO_VERIFICADA, motivos)
    motivos = _sistema(exigencias, maquina.perfil) + _python(exigencias, inventario) + _programas(exigencias, inventario)
    motivos += [_motivo(acesso, A_CONFERIR, "Só a máquina confere se alcança este endereço.") for acesso in exigencias.acessos]
    classe = _CLASSE_PELO_PESO[max((_PESO[m["situacao"]] for m in motivos), default=0)]
    if desatualizado(maquina.observado_em, agora):
        classe = NAO_VERIFICADA
    if not maquina.online:
        classe = OFFLINE
    return Avaliacao(classe, tuple(motivos))
