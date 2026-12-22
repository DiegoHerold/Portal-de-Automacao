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

Várias janelas (0.16.0): ``janelas=3`` trata três itens ao mesmo tempo, para site ou programa que aceita mais de uma
janela na máquina. ``abrir_janela(numero)`` abre a janela (um ``@contextmanager``) e o que ela entrega chega no segundo
argumento:

    @contextmanager
    def abrir(numero):
        with sync_playwright() as p:          # um Playwright por janela: ele só funciona na thread que o abriu
            navegador = p.chromium.launch(headless=False)
            try:
                yield navegador.new_page()
            finally:
                navegador.close()

    def processar(item, pagina):
        with a.etapa("consulta"):
            a.passo("Lista aberta", imagem=pagina.screenshot())   # o print DESTA janela, com o item dela

    a.rodar_lote(processar, janelas=3, abrir_janela=abrir, primeira_sozinha=True)

Cada janela é uma thread com o seu próprio item: etapas, logs, prints e pendências saem separados e o Portal mostra
uma tela ao vivo por janela. É uma execução só (um progresso, um resultado, um "Parar"). As janelas abrem uma de cada
vez e pegam o próximo item da mesma fila; um grupo fica inteiro na mesma janela. Se uma janela se perder
(``JanelaPerdida``), o item dela volta para a fila e outra janela faz (uma vez só; na segunda, fica com erro), e as
outras seguem. Sem outra janela aberta, fica com erro. O que as janelas dividem (um arquivo, um dicionário)
precisa de ``threading.Lock`` na automação. O print tem de ser da janela (a página), não da tela inteira.

Execução continuada: o Portal manda só os itens que faltaram, cada um com ``retomada``; ``item.ja_feita("etapa")``
diz se a etapa terminou na execução anterior.
"""

from __future__ import annotations

import threading
import time
import traceback
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, ContextManager, Iterable

from .erros import ErroDeNegocio, ErroDoLote, ErroFatal, ErroTemporario, ItemIgnorado, JanelaPerdida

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


MAXIMO_JANELAS = 10
ESPERA_DAS_JANELAS_S = 5.0  # interrompida: quanto as janelas têm para terminar o que estão fazendo


def rodar_lote(a: "Automacao", processar: Callable[..., Any], itens: Iterable[Any] | None = None, *,
               preparar: Callable[[], Any] | None = None, finalizar: Callable[[ResultadoDoLote], Any] | None = None,
               por_grupo: bool = True, grupo_depende_do_primeiro: bool = False, janelas: int = 1,
               abrir_janela: Callable[[int], ContextManager[Any]] | None = None,
               primeira_sozinha: bool = False) -> ResultadoDoLote:
    """Roda ``processar(item)`` para cada item (ver o módulo). ``itens``: padrão, os do job.
    ``grupo_depende_do_primeiro``: se o primeiro item do grupo (a matriz) der erro, os outros do grupo são ignorados.

    ``janelas``: quantos itens ao mesmo tempo, cada um na sua janela (ver "Várias janelas" no módulo).
    ``abrir_janela(numero)``: gerenciador de contexto que abre e fecha a janela; o que ele entregar chega em
    ``processar(item, janela)``. ``primeira_sozinha``: as outras só abrem depois que a primeira terminou um item bem
    (ex.: o login vale para todas)."""
    if not 1 <= janelas <= MAXIMO_JANELAS:
        raise ValueError(f"janelas: de 1 a {MAXIMO_JANELAS}")
    lista = [Item.de(i) for i in (a.itens if itens is None else itens)]
    if por_grupo:
        lista = ordenar(lista)
    lote = _Lote(a, processar, lista, por_grupo, grupo_depende_do_primeiro, abrir_janela)
    if preparar is not None:
        preparar()
    if min(janelas, len(lote.fila)) > 1:
        lote.em_paralelo(min(janelas, len(lote.fila)), primeira_sozinha)
    else:
        lote.em_sequencia()
    resultado = lote.resultado
    from .automacao import ParadaSolicitada

    if lote.parada is not None:
        if a.cancelamento_pedido():
            raise lote.parada
        resultado.parado = True  # "parar depois do item": o item atual terminou e o próximo não começou
    if finalizar is not None and not a.cancelamento_pedido():
        finalizar(resultado)
    a.resumo_da_execucao(resultado.resumo())
    if lote.fatal is not None:
        raise lote.fatal
    if resultado.parado:
        raise ParadaSolicitada(a.motivo_da_parada or "parada pedida no Portal")
    if resultado.erros and not resultado.ok and not resultado.atencao:
        raise ErroDoLote(f"nenhum item deu certo ({resultado.resumo()})")
    if resultado.erros:
        a.marcar_atencao()
    return resultado


class _Lote:
    """O trabalho do lote: uma fila de unidades (o grupo inteiro fica sempre na mesma janela) e quem a esvazia."""

    def __init__(self, a: "Automacao", processar: Callable[..., Any], lista: list[Item], por_grupo: bool,
                 depende_do_primeiro: bool, abrir: Callable[[int], ContextManager[Any]] | None) -> None:
        self.a, self.processar, self.abrir = a, processar, abrir
        self.depende_do_primeiro = depende_do_primeiro
        self.resultado = ResultadoDoLote(total=len(lista))
        self.fila: deque[list[Item]] = deque()
        for item in lista:
            if por_grupo and item.grupo is not None and self.fila and self.fila[-1][0].grupo == item.grupo:
                self.fila[-1].append(item)
            else:
                self.fila.append([item])
        self.quantas = 1
        self.terminados = 0
        self.grupo_com_erro: dict[str, str] = {}
        self.fatal: ErroFatal | None = None
        self.parada: Exception | None = None
        self.perdida: JanelaPerdida | None = None  # a última janela que saiu: o motivo, se nenhuma sobrar
        self.falha: BaseException | None = None  # não abriu a primeira janela, ou erro de programação
        self.encerrar = threading.Event()  # nenhuma janela começa outro item
        self.liberadas = threading.Event()  # as outras janelas já podem abrir
        self.abandonadas = False  # a execução acabou sem esperar a janela presa
        self.abrindo = threading.Lock()  # uma janela abre de cada vez
        self.contando = threading.Lock()  # o progresso nunca anda para trás
        self.vivas = 0  # janelas que ainda podem pegar um item (abertas ou esperando para abrir)
        self.devolvidos: set[str] = set()  # itens que já voltaram para a fila uma vez
        self.ocupadas = 0  # janelas no meio de um item (o item delas ainda pode voltar para a fila)
        self.local = threading.local()  # por janela: quantos itens ela já terminou

    # -- uma janela: na própria thread, como sempre ------------------------------------
    def em_sequencia(self) -> None:
        from .automacao import ParadaSolicitada

        if not self.fila:
            return
        with ExitStack() as pilha:
            recurso = (pilha.enter_context(self.abrir(1)),) if self.abrir is not None else ()
            try:
                while self.fila:
                    for item in self.fila.popleft():
                        self.a.progresso(self.terminados, self.resultado.total, item.nome[:200])
                        self.fazer(item, recurso)
                        self.terminados += 1
                        if self.fatal is not None:
                            return
            except JanelaPerdida as exc:
                self.fatal = _sem_janelas(exc)
                return
            except ParadaSolicitada as exc:
                self.parada = exc
                if self.a.cancelamento_pedido():
                    raise
                return
        self.a.progresso(self.resultado.total, self.resultado.total)

    # -- várias janelas: uma thread por janela, cada uma com o seu item ------------------
    def em_paralelo(self, quantas: int, primeira_sozinha: bool) -> None:
        self.quantas = quantas
        self.vivas = quantas
        if not primeira_sozinha:
            self.liberadas.set()
        self.a.progresso(0, self.resultado.total, f"em {quantas} janelas")
        threads = [threading.Thread(target=self.janela, args=(n,), name=f"janela-{n}", daemon=True)
                   for n in range(1, quantas + 1)]
        for t in threads:
            t.start()
        try:
            while any(t.is_alive() for t in threads):
                for t in threads:
                    t.join(0.1)  # com limite: no Windows, uma espera sem fim não recebe a interrupção
                self.a._atender_comandos()
        except BaseException:  # cancelada (o SDK interrompe a thread principal) ou Ctrl+C
            self.encerrar.set()
            limite = time.monotonic() + ESPERA_DAS_JANELAS_S
            for t in threads:
                t.join(max(limite - time.monotonic(), 0.0))
            self.abandonadas = True
            self.a._cancelar_itens_abertos()
            raise
        if self.falha is not None:
            raise self.falha
        if self.fila and self.fatal is None and self.parada is None:
            self.fatal = _sem_janelas(self.perdida)

    def janela(self, numero: int) -> None:
        from .automacao import ParadaSolicitada

        abriu = False
        self.local.feitos, self.local.numero, self.local.saiu = 0, numero, False
        with self.a.janela():
            try:
                while numero > 1 and not self.liberadas.wait(0.2):
                    if self.encerrar.is_set():
                        return
                with ExitStack() as pilha:
                    with self.abrindo:
                        if self.encerrar.is_set() or not self.fila:
                            return
                        recurso = (pilha.enter_context(self.abrir(numero)),) if self.abrir is not None else ()
                        abriu = True
                    self.esvaziar(recurso)
            except ParadaSolicitada as exc:
                self.parada = self.parada or exc
                self.encerrar.set()
            except JanelaPerdida as exc:
                self.perdida = exc
                self.a.log(f"A janela {numero} saiu: {exc or 'foi fechada'}. As outras seguem com os itens que faltam.",
                           nivel="aviso")
            except BaseException as exc:  # noqa: BLE001 - nada some calado: a thread principal levanta ou fica no log
                if self.abandonadas:
                    return
                if numero == 1 and not abriu:
                    self.falha = exc
                    self.encerrar.set()
                elif isinstance(exc, ErroFatal):
                    self.fatal = self.fatal or exc
                    self.encerrar.set()
                else:
                    self.a.log(f"A janela {numero} {'terminou com erro' if abriu else 'não abriu'}: "
                               f"{exc or exc.__class__.__name__}. As outras seguem.", nivel="aviso")
            finally:
                with self.contando:
                    if not self.local.saiu:
                        self.vivas -= 1
                if numero == 1 and not self.liberadas.is_set():
                    self.encerrar.set()  # a primeira saiu sem nenhum item bem feito: as outras não abrem às cegas

    def esvaziar(self, recurso: tuple[Any, ...]) -> None:
        while not self.encerrar.is_set():
            with self.contando:
                unidade = self.fila.popleft() if self.fila else None
                if unidade is None and self.ocupadas == 0:
                    return  # fila vazia e nenhum item no meio: nada mais pode voltar
                if unidade is not None:
                    self.ocupadas += 1
            if unidade is None:
                # Outra janela ainda está num item e pode se perder: o item dela voltaria para a fila sem ninguém.
                time.sleep(0.2)
                continue
            try:
                self.fazer_unidade(unidade, recurso)
            finally:
                with self.contando:
                    self.ocupadas -= 1

    def fazer_unidade(self, unidade: list[Item], recurso: tuple[Any, ...]) -> None:
        for feitos, item in enumerate(unidade):
            if self.encerrar.is_set():
                self.fila.appendleft(unidade[feitos:])
                return
            try:
                self.fazer(item, recurso)
            except JanelaPerdida as exc:
                # Devolvido: o próprio item volta, na frente, para a próxima janela que ficar livre.
                resto = unidade[feitos if getattr(exc, "devolvido", False) else feitos + 1:]
                if resto:
                    self.fila.appendleft(resto)
                raise
            self.local.feitos = getattr(self.local, "feitos", 0) + 1
            if self.fatal is not None:
                self.encerrar.set()
                return
            with self.contando:
                self.terminados += 1
                self.a.progresso(self.terminados, self.resultado.total, f"em {self.quantas} janelas")
            if item.chave not in self.resultado.erros:
                self.liberadas.set()

    # -- um item --------------------------------------------------------------------------
    def fazer(self, item: Item, recurso: tuple[Any, ...]) -> None:
        """Abre o item, processa e fecha com a situação certa. ``ErroFatal`` fica em ``self.fatal``."""
        from .automacao import ParadaSolicitada

        a, resultado = self.a, self.resultado
        if item.grupo in self.grupo_com_erro and item.chave != item.grupo:
            motivo = f"o primeiro do grupo ({self.grupo_com_erro[item.grupo]}) deu erro"
            a.item_ignorado(item.chave, motivo)
            resultado.ignorados[item.chave] = motivo
            return
        a.iniciar_item(item.chave, rotulo=item.rotulo, grupo=item.grupo, configuracao=item.configuracao or None)
        try:
            self.processar(item, *recurso)
        except ItemIgnorado as exc:
            motivo = str(exc) or "ignorado"
            a.concluir_item("ignorado", motivo)
            resultado.ignorados[item.chave] = motivo
        except ErroFatal as exc:
            a.log(f"{item.nome}: {exc}", nivel="critico")
            a.concluir_item("erro", str(exc) or exc.__class__.__name__)
            resultado.erros[item.chave] = str(exc)
            if self.fatal is None:
                self.fatal, resultado.fatal = exc, str(exc) or exc.__class__.__name__
        except (ParadaSolicitada, KeyboardInterrupt):
            a.concluir_item("cancelado")
            raise
        except Exception as exc:  # noqa: BLE001 - erro do item: o lote segue
            if self.quantas > 1 and a.cancelamento_pedido():
                # A janela foi fechada pelo cancelamento: o item foi cancelado, não deu errado.
                a.concluir_item("cancelado")
                raise ParadaSolicitada(str(exc)) from exc
            if isinstance(exc, JanelaPerdida) and self.devolver(item):
                a.log(f"{item.nome}: a janela saiu ({exc or 'foi fechada'}). O item volta para a fila e outra janela faz.",
                      nivel="aviso")
                a.concluir_item("cancelado", "voltou para a fila: outra janela faz")
                exc.devolvido = True  # type: ignore[attr-defined]
                raise
            a.log(_texto_do_erro(item, exc), nivel="erro")
            a.concluir_item("erro", str(exc) or exc.__class__.__name__)
            resultado.erros[item.chave] = str(exc) or exc.__class__.__name__
            if self.depende_do_primeiro and item.grupo is not None and item.chave == item.grupo:
                self.grupo_com_erro[item.grupo] = item.nome
            if isinstance(exc, JanelaPerdida):
                raise
        else:
            (resultado.atencao if a.item_com_atencao else resultado.ok).append(item.chave)
            a.concluir_item("ok")


    def devolver(self, item: Item) -> bool:
        """Outra janela ainda pode fazer o item: volta para a fila em vez de ficar com erro.

        Uma janela que sai no primeiro item dela (não entrou, foi fechada logo) tem o problema nela, não no item:
        isso não conta. Fora disso o item volta uma vez só, para um item que derruba janelas não levar todas.
        """
        with self.contando:
            # Esta janela sai de qualquer jeito: deixa de contar já, para duas que caem juntas não contarem uma com a outra.
            if self.quantas > 1 and not getattr(self.local, "saiu", True):
                self.vivas -= 1
                self.local.saiu = True
            if self.quantas < 2 or self.vivas < 1 or self.encerrar.is_set():
                return False
            if getattr(self.local, "numero", 1) == 1 and not self.liberadas.is_set():
                return False  # a primeira saiu antes de algum item dar certo: as outras nem abrem
            if getattr(self.local, "feitos", 1) == 0:
                return True
            if item.chave in self.devolvidos:
                return False
            self.devolvidos.add(item.chave)
            return True


def _sem_janelas(exc: BaseException | None) -> ErroFatal:
    return ErroFatal(str(exc) if exc is not None and str(exc) else "nenhuma janela ficou aberta para os itens que faltam")


def _texto_do_erro(item: Item, exc: BaseException) -> str:
    texto = f"{item.nome}: {exc}" if str(exc) else f"{item.nome}: {exc.__class__.__name__}"
    if isinstance(exc, (ErroDeNegocio, ErroTemporario, JanelaPerdida)):
        return texto
    # Erro inesperado: o lugar no código ajuda a achar a causa sem abrir a máquina.
    quadros = traceback.extract_tb(exc.__traceback__)[-3:]
    onde = " <- ".join(f"{q.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{q.lineno} {q.name}" for q in reversed(quadros))
    return f"{texto} ({exc.__class__.__name__} em {onde})" if onde else texto
