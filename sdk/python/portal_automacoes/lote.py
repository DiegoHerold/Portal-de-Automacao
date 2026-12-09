"""Lote padrão (0.10.0): o laço por item que toda automação escrevia à mão.

    from portal_automacoes import Automacao, ErroDeNegocio, ItemIgnorado

    def processar(item):
        if not item.atributos.get("ativo", True):
            raise ItemIgnorado("empresa inativa")
        with a.etapa("rubricas"):
            ...

    with Automacao.conectar() as a:
        a.rodar_lote(processar, preparar=abrir_programa, finalizar=lambda r: a.log(r.resumo()))

``rodar_lote`` lê os itens do job (``job_atual()``), põe cada grupo junto (o item que é o próprio grupo, ex.: a
matriz, primeiro), abre e fecha cada item no Portal, mostra o progresso e decide pelo tipo do erro:

- ``ItemIgnorado``: o item não precisava ser feito (situação ignorado, com o motivo); o lote segue.
- ``ErroDeNegocio`` (dado faltando, regra) e ``ErroTemporario`` (rede, tela lenta, já tentado): o item fica com erro e o
  lote segue. Qualquer outra exceção também, com o lugar do código no log.
- ``ErroFatal`` (programa não abre, senha errada): não adianta seguir; o lote para e a execução termina com erro.
- Parar depois do item (pedido no Portal): o item atual termina, o próximo não começa e a execução fica interrompida.

No fim: algum item com erro, a execução termina com atenção; nenhum item deu certo, com erro. O resumo ("8 ok,
1 com erro") vai para o Portal. ``finalizar(resultado)`` roda antes disso (menos no cancelamento), por exemplo para
mandar o e-mail do fim.

Execução continuada: o Portal manda só os itens que faltaram, cada um com ``retomada``; ``item.ja_feita("etapa")``
diz se a etapa terminou na execução anterior.
"""

from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Iterable

from .erros import ErroDeNegocio, ErroDoLote, ErroFatal, ErroTemporario, ItemIgnorado

if TYPE_CHECKING:
    from .automacao import Automacao


@dataclass
class Item:
    chave: str
    rotulo: str | None = None
    grupo: str | None = None
    configuracao: dict[str, Any] = field(default_factory=dict)
    atributos: dict[str, Any] = field(default_factory=dict)
    retomada: dict[str, Any] | None = None

    @classmethod
    def de(cls, dado: Any) -> "Item":
        if isinstance(dado, Item):
            return dado
        if not isinstance(dado, dict):
            return cls(chave=str(dado))
        grupo = dado.get("grupo")
        return cls(chave=str(dado.get("chave")), rotulo=dado.get("rotulo"), grupo=None if grupo is None else str(grupo),
                   configuracao=dado.get("configuracao") or {}, atributos=dado.get("atributos") or {},
                   retomada=dado.get("retomada") if isinstance(dado.get("retomada"), dict) else None)

    @property
    def nome(self) -> str:
        return self.rotulo or self.chave

    @property
    def e_continuacao(self) -> bool:
        return self.retomada is not None

    def ja_feita(self, etapa: str) -> bool:
        """A etapa terminou bem para este item na execução anterior (execução continuada)."""
        return etapa in ((self.retomada or {}).get("etapas_concluidas") or [])


@dataclass
class ResultadoDoLote:
    total: int = 0
    ok: list[str] = field(default_factory=list)
    atencao: list[str] = field(default_factory=list)
    erros: dict[str, str] = field(default_factory=dict)
    ignorados: dict[str, str] = field(default_factory=dict)
    parado: bool = False
    fatal: str | None = None

    @property
    def feitos(self) -> int:
        return len(self.ok) + len(self.atencao) + len(self.erros) + len(self.ignorados)

    def resumo(self) -> str:
        partes = [f"{len(self.ok)} ok"]
        if self.atencao:
            partes.append(f"{len(self.atencao)} com atenção")
        if self.erros:
            partes.append(f"{len(self.erros)} com erro")
        if self.ignorados:
            partes.append(f"{len(self.ignorados)} ignorado(s)")
        if self.feitos < self.total:
            partes.append(f"{self.total - self.feitos} não feito(s)")
        return ", ".join(partes)


def ordenar(itens: Iterable[Item]) -> list[Item]:
    """Cada grupo junto, na ordem em que aparece; dentro do grupo, o item que é o próprio grupo (a matriz) primeiro."""
    grupos: dict[str, list[Item]] = {}
    for item in itens:
        grupos.setdefault(item.grupo if item.grupo is not None else f"\0{item.chave}", []).append(item)
    saida: list[Item] = []
    for grupo, membros in grupos.items():
        saida += sorted(membros, key=lambda i: i.chave != grupo)  # sorted é estável: o resto mantém a ordem
    return saida


def rodar_lote(a: "Automacao", processar: Callable[[Item], Any], itens: Iterable[Any] | None = None, *,
               preparar: Callable[[], Any] | None = None, finalizar: Callable[[ResultadoDoLote], Any] | None = None,
               por_grupo: bool = True, grupo_depende_do_primeiro: bool = False) -> ResultadoDoLote:
    """Roda ``processar(item)`` para cada item (ver o módulo). ``itens``: padrão, os do job.
    ``grupo_depende_do_primeiro``: se o primeiro item do grupo (a matriz) der erro, os outros do grupo são ignorados."""
    lista = [Item.de(i) for i in (a.itens if itens is None else itens)]
    if por_grupo:
        lista = ordenar(lista)
    resultado = ResultadoDoLote(total=len(lista))
    if preparar is not None:
        preparar()
    grupo_com_erro: dict[str, str] = {}
    fatal: ErroFatal | None = None
    from .automacao import ParadaSolicitada

    try:
        for indice, item in enumerate(lista):
            a.progresso(indice, resultado.total, item.nome[:200])
            if item.grupo in grupo_com_erro and item.chave != item.grupo:
                motivo = f"o primeiro do grupo ({grupo_com_erro[item.grupo]}) deu erro"
                a.item_ignorado(item.chave, motivo)
                resultado.ignorados[item.chave] = motivo
                continue
            a.iniciar_item(item.chave, rotulo=item.rotulo, grupo=item.grupo, configuracao=item.configuracao or None)
            try:
                processar(item)
            except ItemIgnorado as exc:
                motivo = str(exc) or "ignorado"
                a.concluir_item("ignorado", motivo)
                resultado.ignorados[item.chave] = motivo
            except ErroFatal as exc:
                a.log(f"{item.nome}: {exc}", nivel="critico")
                a.concluir_item("erro", str(exc) or exc.__class__.__name__)
                resultado.erros[item.chave] = str(exc)
                resultado.fatal = str(exc) or exc.__class__.__name__
                fatal = exc
                break
            except (ParadaSolicitada, KeyboardInterrupt):
                a.concluir_item("cancelado")
                raise
            except Exception as exc:  # noqa: BLE001 - erro do item: o lote segue
                a.log(_texto_do_erro(item, exc), nivel="erro")
                a.concluir_item("erro", str(exc) or exc.__class__.__name__)
                resultado.erros[item.chave] = str(exc) or exc.__class__.__name__
                if grupo_depende_do_primeiro and item.grupo is not None and item.chave == item.grupo:
                    grupo_com_erro[item.grupo] = item.nome
            else:
                (resultado.atencao if a.item_com_atencao else resultado.ok).append(item.chave)
                a.concluir_item("ok")
        else:
            if resultado.total:
                a.progresso(resultado.total, resultado.total)
    except ParadaSolicitada:
        if a.cancelamento_pedido():
            raise
        resultado.parado = True  # "parar depois do item": o item atual terminou e o próximo não começou
    if finalizar is not None and not a.cancelamento_pedido():
        finalizar(resultado)
    a.resumo_da_execucao(resultado.resumo())
    if fatal is not None:
        raise fatal
    if resultado.parado:
        raise ParadaSolicitada(a.motivo_da_parada or "parada pedida no Portal")
    if resultado.erros and not resultado.ok and not resultado.atencao:
        raise ErroDoLote(f"nenhum item deu certo ({resultado.resumo()})")
    if resultado.erros:
        a.marcar_atencao()
    return resultado


def _texto_do_erro(item: Item, exc: BaseException) -> str:
    texto = f"{item.nome}: {exc}" if str(exc) else f"{item.nome}: {exc.__class__.__name__}"
    if isinstance(exc, (ErroDeNegocio, ErroTemporario)):
        return texto
    # Erro inesperado: o lugar no código ajuda a achar a causa sem abrir a máquina.
    quadros = traceback.extract_tb(exc.__traceback__)[-3:]
    onde = " <- ".join(f"{q.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{q.lineno} {q.name}" for q in reversed(quadros))
    return f"{texto} ({exc.__class__.__name__} em {onde})" if onde else texto
