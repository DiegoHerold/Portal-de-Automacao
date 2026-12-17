"""Pendências com "Continuar processo" (13/11/2026).

Um item que termina em **atenção** (ex.: rubricas a parametrizar na Integração Contábil) vira
uma pendência ``aguardando``. Quem resolve o que faltava aperta **Continuar processo**:
- no e-mail (o botão abre o aviso no Portal, que pede login), ou
- no Portal (página Pendências).
Continuar põe na Fila uma execução nova só com esses itens, com os mesmos campos de entrada do
pedido original. A pendência fica ``continuada`` e nenhum outro caminho continua de novo: o botão
do e-mail, clicado outra vez, diz quando e quem já continuou. Se o item rodar de novo por outro
caminho (Executar, webhook), a pendência fica ``substituida``.

Quem recebe o e-mail: quem a automação disser (``a.email(..., continuar=[itens])`` põe o botão no
e-mail dela); se a execução terminar com pendências sem nenhum aviso, o Portal manda um e-mail
para quem pediu a execução. Continuar exige poder **executar** a automação.

A tabela que a automação mandou na atenção (ex.: as rubricas a parametrizar) aparece no item.
As ações dela (``adicionar_a_lista``, ex.: "Ignorar") gravam a linha na lista do item no cadastro
(caso de uso do Catalog) e exigem poder **editar itens**; o valor vem sempre da tabela guardada,
nunca do navegador. Depois, Continuar usa o cadastro atualizado.

ADR-080 (17/12/2026): a automação pode declarar um **formulário** (``formulario`` da atenção): o que a pessoa
preenche em cada linha, com as regras e as opções dela, e onde as respostas ficam: na lista do item no cadastro
(vale para as próximas execuções) ou só na continuação (nos atributos do item da execução nova,
``_respostas_da_pendencia``). A tela é montada a partir da declaração; aqui se confere, guarda o rascunho, grava no
destino e continua. Cancelar encerra a pendência sem devolver os itens à fila.

ADR-081 (17/12/2026): quem resolve. Responder, continuar e cancelar: **executar** ou **resolver pendências**. Gravar no
cadastro pela pendência (as ações e o formulário com destino na lista do item): **editar itens** ou **resolver
pendências**. Resolver pendências vale só para o que a automação declarou na pendência, conferido aqui; não abre o
cadastro inteiro nem pede execuções novas.
"""

from __future__ import annotations

import html
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from modules.orchestration.pendencias import formulario as formularios

ESPERA_PELO_AVISO_DA_AUTOMACAO = timedelta(seconds=60)
JANELA_DE_SINCRONIA = timedelta(days=7)
MARCADOR_DO_BOTAO = "{{continuar}}"


class SemPendencia(LookupError):
    pass


class SemPermissao(PermissionError):
    pass


class AcaoInvalida(ValueError):
    pass


class RespostasInvalidas(ValueError):
    """O formulário não está completo ou certo: ``erros`` por linha e campo, para a tela marcar cada um."""

    def __init__(self, erros: dict[str, dict[str, dict[str, str]]]) -> None:
        super().__init__("Há respostas para corrigir nesta pendência.")
        self.erros = erros


class JaResolvida(Exception):
    """Nada aguardando: alguém já continuou (ou o item rodou de novo). ``resolucao`` diz quando e quem."""

    def __init__(self, resolucao: dict[str, Any]) -> None:
        super().__init__("Este processo já foi continuado.")
        self.resolucao = resolucao


def botao(link: str, itens: int) -> str:
    """O bloco do botão, no padrão dos e-mails da Biason (só HTML com estilo inline). Abre a pendência no Portal, onde a
    pessoa resolve e continua (ou cancela)."""
    texto = "Resolver pendência"
    return (
        "<table role='presentation' cellpadding='0' cellspacing='0' style='margin:24px 0'><tr><td>"
        "<p style='font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#1d2330;margin:0 0 12px'>"
        f"Abra a pendência{' destes itens' if itens > 1 else ''} no Portal para resolver e continuar o processo:</p>"
        f"<a href='{html.escape(link, quote=True)}' style='display:inline-block;background:#102947;color:#ffffff;"
        "font-family:Segoe UI,Arial,sans-serif;font-size:15px;font-weight:600;text-decoration:none;padding:12px 22px;"
        f"border-radius:8px'>{texto}</a>"
        "<p style='font-family:Segoe UI,Arial,sans-serif;font-size:12px;color:#5d6677;margin:12px 0 0'>"
        "O botão vale uma vez e só enquanto o processo estiver aguardando. Pede login no Portal.</p>"
        "</td></tr></table>")


def injetar_botao(corpo: str | None, link: str, itens: int) -> str:
    bloco = botao(link, itens)
    if not corpo:
        return bloco
    if MARCADOR_DO_BOTAO in corpo:
        return corpo.replace(MARCADOR_DO_BOTAO, bloco)
    fim = corpo.lower().rfind("</body>")
    return corpo[:fim] + bloco + corpo[fim:] if fim >= 0 else corpo + bloco


class Pendencias:
    def __init__(self, repo: Any, pode: Callable[[Any, int, str], bool], enfileirar: Callable[..., dict[str, Any]],
                 pedir_email: Callable[..., Any] | None, link_base: str, auditoria: Any = None,
                 agora: Callable[[], datetime] | None = None, listas: Any = None) -> None:
        self.repo = repo
        self.pode = pode
        self.enfileirar = enfileirar  # (automation_id, execucao_original, itens: list[str], solicitante) -> {"execution_id", "itens"}
        self.pedir_email = pedir_email  # (para, assunto, html, contexto) -> registro
        self.link_base = link_base.rstrip("/")
        self.auditoria = auditoria
        self._agora = agora or (lambda: datetime.now(UTC))
        self.listas = listas  # catalog.application.listas.ListaDoItem: as ações da atenção

    def _resolve(self, ator: Any, automation_id: int) -> bool:
        """Responder, continuar e cancelar (ADR-081)."""
        return self.pode(ator, automation_id, "executar") or self.pode(ator, automation_id, "resolver_pendencias")

    def _grava(self, ator: Any, automation_id: int) -> bool:
        """Gravar no cadastro o que a pendência declarou (ADR-081): sem o cadastro, não há onde."""
        return self.listas is not None and (self.pode(ator, automation_id, "editar_itens")
                                            or self.pode(ator, automation_id, "resolver_pendencias"))

    def link(self, aviso_id: str) -> str:
        return f"{self.link_base}/pendencias/{aviso_id}"

    # -- leitura ------------------------------------------------------------------------------------
    def sincronizar(self) -> int:
        return self.repo.sincronizar(self._agora() - JANELA_DE_SINCRONIA)

    def listar(self, ator: Any) -> list[dict[str, Any]]:
        self.sincronizar()
        grupos: dict[str, dict[str, Any]] = {}
        nomes: dict[int, str | None] = {}
        por_execucao: dict[str, list[Any]] = {}
        for p in self.repo.aguardando():
            if not self.pode(ator, p.automation_id, "ver_execucoes"):
                continue
            if p.automation_id not in nomes:
                nomes[p.automation_id] = self.repo.nome_da_automacao(p.automation_id)
            grupo = grupos.setdefault(p.execution_id, {
                "execucao_id": p.execution_id, "automacao": {"id": p.automation_id, "nome": nomes[p.automation_id]},
                "pode_continuar": self._resolve(ator, p.automation_id), "desde": p.criada_em, "itens": [],
                "pode_cancelar": self._resolve(ator, p.automation_id)})
            grupo["desde"] = min(grupo["desde"], p.criada_em)
            por_execucao.setdefault(p.execution_id, []).append(p)
        for execution_id, pendencias in por_execucao.items():
            grupos[execution_id]["itens"] = self._itens(ator, execution_id, pendencias)
            grupos[execution_id]["pode_cancelar"] = (grupos[execution_id]["pode_cancelar"]
                                                     and not self._impede_cancelar(execution_id, pendencias))
        return sorted(grupos.values(), key=lambda g: g["desde"], reverse=True)

    def contar(self, ator: Any) -> int:
        """Quantos itens aguardam esta pessoa: só das automações em que ela pode responder e continuar
        (o número do menu Pendências, ADR-082)."""
        self.sincronizar()
        pode: dict[int, bool] = {}
        total = 0
        for p in self.repo.aguardando():
            if p.automation_id not in pode:
                pode[p.automation_id] = self.pode(ator, p.automation_id, "ver_execucoes") and self._resolve(ator, p.automation_id)
            total += pode[p.automation_id]
        return total

    def aviso(self, ator: Any, aviso_id: str) -> dict[str, Any]:
        self.sincronizar()
        aviso = self.repo.aviso(aviso_id)
        if aviso is None or not self.pode(ator, aviso.automation_id, "ver_execucoes"):
            raise SemPendencia("Pendência não encontrada (ou você não tem acesso a esta automação).")
        return self._situacao(ator, aviso.execution_id, aviso.automation_id, list(aviso.item_keys), aviso.criado_em)

    def da_execucao(self, ator: Any, execution_id: str) -> dict[str, Any]:
        self.sincronizar()
        execucao = self.repo.execucao(execution_id)
        if execucao is None or execucao["automation_id"] is None or not self.pode(ator, execucao["automation_id"], "ver_execucoes"):
            raise SemPendencia("Execução não encontrada.")
        chaves = [p.item_key for p in self.repo.da_execucao(execution_id)]
        return self._situacao(ator, execution_id, execucao["automation_id"], chaves, None)

    def _situacao(self, ator: Any, execution_id: str, automation_id: int, chaves: list[str], avisado_em: Any) -> dict[str, Any]:
        pendencias = self.repo.da_execucao(execution_id, chaves)
        aguardando = [p for p in pendencias if p.situacao == "aguardando"]
        return {"execucao_id": execution_id, "automacao": {"id": automation_id, "nome": self.repo.nome_da_automacao(automation_id)},
                "avisado_em": avisado_em, "itens": self._itens(ator, execution_id, pendencias),
                "aguardando": len(aguardando), "pode_continuar": bool(aguardando) and self._resolve(ator, automation_id),
                "pode_cancelar": (bool(aguardando) and self._resolve(ator, automation_id)
                                  and not self._impede_cancelar(execution_id, aguardando)),
                "resolucao": None if aguardando else self._resolucao(pendencias)}

    def _itens(self, ator: Any, execution_id: str, pendencias: list[Any]) -> list[dict[str, Any]]:
        """Cada pendência com a tabela da atenção e, para quem edita itens, as ações e as linhas
        que já estão na lista (``feitas``, posições na tabela)."""
        atencoes = self.repo.atencoes(execution_id, [p.item_key for p in pendencias])
        saida = []
        for p in pendencias:
            item = self._item(p)
            atencao = atencoes.get(p.item_key) or {}
            formulario = formularios.ler(atencao)
            if formulario is not None:
                item["formulario"] = formulario
                item["respostas"] = p.respostas or {}
                item["respostas_por"] = self._nome(p.respostas_por)
                item["respostas_em"] = p.respostas_em
            tabela = atencao.get("tabela")
            if isinstance(tabela, dict) and isinstance(tabela.get("linhas"), list):
                item["tabela"] = {"colunas": tabela.get("colunas") or [], "linhas": tabela["linhas"]}
                acoes = self._acoes(ator, p, atencao.get("acoes"), tabela["linhas"])
                if acoes:
                    item["acoes"] = acoes
                else:
                    motivo = self._por_que_sem_acoes(ator, p, atencao.get("acoes"))
                    if motivo:
                        item["acoes_indisponiveis"] = motivo
            saida.append(item)
        return saida

    def _por_que_sem_acoes(self, ator: Any, p: Any, brutas: Any) -> str | None:
        """17/12/2026: a automação ofereceu ações (ex.: Ignorar), mas a pessoa não as vê. Antes a tela só as escondia;
        agora diz por quê, em palavras simples, e o que fazer."""
        declaradas = [a for a in brutas if isinstance(a, dict) and a.get("tipo") == "adicionar_a_lista"] \
            if isinstance(brutas, list) else []
        if not declaradas or p.situacao != "aguardando":
            return None
        rotulos = ", ".join(dict.fromkeys(str(a.get("rotulo") or a.get("id") or "a ação") for a in declaradas))
        if not self._grava(ator, p.automation_id):
            return (f"{rotulos}: para usar, você precisa poder resolver as pendências (ou editar os itens) desta "
                    "automação. Peça esse acesso a quem administra o Portal, ou peça a quem tem para resolver.")
        alvo = next((a for a in declaradas), None)
        if alvo is not None and self.listas.presentes(p.automation_id, p.item_key, str(alvo.get("lista") or ""),
                                                      str(alvo.get("coluna") or ""), bool(alvo.get("no_grupo"))) is None:
            return (f"{rotulos}: {p.rotulo or p.item_key} ({p.item_key}) não está no cadastro desta automação, então não "
                    "há onde gravar. Importe as empresas (aba Itens, ou o dump na etapa Dados) e volte aqui.")
        return None

    def _acoes(self, ator: Any, p: Any, brutas: Any, linhas: list[Any]) -> list[dict[str, Any]]:
        if not isinstance(brutas, list) or not self._grava(ator, p.automation_id):
            return []
        saida = []
        for a in brutas:
            if not isinstance(a, dict) or a.get("tipo") != "adicionar_a_lista":
                continue
            coluna = str(a.get("coluna") or "")
            presentes = self.listas.presentes(p.automation_id, p.item_key, str(a.get("lista") or ""), coluna,
                                              bool(a.get("no_grupo")))
            if presentes is None:
                continue  # o item não está no cadastro do Portal: não há onde gravar
            feitas = [i for i, linha in enumerate(linhas)
                      if isinstance(linha, dict) and str(linha.get(coluna, "")).strip() in presentes]
            saida.append({"id": a.get("id"), "rotulo": a.get("rotulo"), "lista": a.get("lista"),
                          "no_grupo": bool(a.get("no_grupo")), "feitas": feitas})
        return saida

    def executar_acao(self, ator: Any, execution_id: str, item_key: str, acao_id: str,
                      linhas: list[int] | None = None) -> dict[str, Any]:
        """Uma ação da atenção nas linhas escolhidas (todas, sem ``linhas``)."""
        self.sincronizar()
        pendencia = next(iter(self.repo.da_execucao(execution_id, [item_key])), None)
        if pendencia is None or not self.pode(ator, pendencia.automation_id, "ver_execucoes"):
            raise SemPendencia("Pendência não encontrada.")
        if pendencia.situacao != "aguardando":
            raise JaResolvida(self._resolucao([pendencia]) or {"situacao": pendencia.situacao})
        if not self._grava(ator, pendencia.automation_id):
            raise SemPermissao("Para isso, você precisa poder resolver as pendências (ou editar os itens) desta automação.")
        atencao = self.repo.atencoes(execution_id, [item_key]).get(item_key) or {}
        acao = next((a for a in atencao.get("acoes") or []
                     if isinstance(a, dict) and a.get("id") == acao_id and a.get("tipo") == "adicionar_a_lista"), None)
        tabela = (atencao.get("tabela") or {}).get("linhas") or []
        if acao is None:
            raise SemPendencia("Ação não encontrada nesta pendência.")
        escolhidas = list(range(len(tabela))) if linhas is None else linhas
        if not escolhidas or any(not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(tabela) for i in escolhidas):
            raise AcaoInvalida("Escolha linhas da tabela da pendência.")
        quem = str(getattr(ator, "id", "") or "") or "desconhecido"
        try:
            return self.listas.acrescentar(pendencia.automation_id, item_key, str(acao.get("lista")), str(acao.get("coluna")),
                                           [tabela[i] for i in dict.fromkeys(escolhidas) if isinstance(tabela[i], dict)],
                                           no_grupo=bool(acao.get("no_grupo")), por=quem, via=f"pendencia:{execution_id}")
        except LookupError as exc:
            raise SemPendencia(str(exc)) from exc
        except ValueError as exc:
            raise AcaoInvalida(str(exc)) from exc

    def _item(self, p: Any) -> dict[str, Any]:
        quem = self.repo.usuario(p.resolvida_por)
        return {"id": p.id, "item": p.item_key, "rotulo": p.rotulo, "motivo": p.motivo, "situacao": p.situacao,
                "desde": p.criada_em, "resolvida_em": p.resolvida_em, "resolvida_via": p.resolvida_via,
                "resolvida_por": quem["name"] if quem else None, "continuacao_execucao_id": p.continuacao_execution_id,
                "motivo_do_cancelamento": p.motivo_do_cancelamento}

    def _resolucao(self, pendencias: list[Any]) -> dict[str, Any] | None:
        resolvidas = [p for p in pendencias if p.resolvida_em is not None]
        if not resolvidas:
            return None
        ultima = max(resolvidas, key=lambda p: p.resolvida_em)
        return {k: v for k, v in self._item(ultima).items() if k in ("situacao", "resolvida_em", "resolvida_via", "resolvida_por",
                                                                      "continuacao_execucao_id")}

    # -- continuar ------------------------------------------------------------------------------------
    def _nome(self, user_id: str | None) -> str | None:
        quem = self.repo.usuario(user_id)
        return quem["name"] if quem else None

    def _impede_cancelar(self, execution_id: str, pendencias: list[Any]) -> bool:
        """A automação disse (``cancelavel: false``) que a pessoa não pode cancelar algum destes itens."""
        atencoes = self.repo.atencoes(execution_id, [p.item_key for p in pendencias])
        return any((f := formularios.ler(atencoes.get(p.item_key))) is not None and not f["cancelavel"] for p in pendencias)

    def _dispensadas(self, ator: Any, p: Any, atencao: dict[str, Any], linhas: list[Any]) -> frozenset[int]:
        """Linhas já resolvidas por uma ação no cadastro (ex.: a rubrica ignorada): não precisam do formulário."""
        feitas: set[int] = set()
        for a in atencao.get("acoes") or []:
            if not isinstance(a, dict) or a.get("tipo") != "adicionar_a_lista" or self.listas is None:
                continue
            coluna = str(a.get("coluna") or "")
            presentes = self.listas.presentes(p.automation_id, p.item_key, str(a.get("lista") or ""), coluna,
                                              bool(a.get("no_grupo"))) or set()
            feitas |= {i for i, linha in enumerate(linhas)
                       if isinstance(linha, dict) and str(linha.get(coluna, "")).strip() in presentes}
        return frozenset(feitas)

    def _linhas(self, atencao: dict[str, Any]) -> list[Any]:
        linhas = (atencao.get("tabela") or {}).get("linhas")
        return linhas if isinstance(linhas, list) else []

    def salvar_respostas(self, ator: Any, execution_id: str, item_key: str, respostas: Any) -> dict[str, Any]:
        """O rascunho do formulário de um item: só confere o que foi preenchido, e não grava no cadastro."""
        self.sincronizar()
        pendencia = next(iter(self.repo.da_execucao(execution_id, [item_key], travar=True)), None)
        if pendencia is None or not self.pode(ator, pendencia.automation_id, "ver_execucoes"):
            raise SemPendencia("Pendência não encontrada.")
        if not self._resolve(ator, pendencia.automation_id):
            raise SemPermissao("Para responder, você precisa poder resolver as pendências (ou executar) desta automação.")
        if pendencia.situacao != "aguardando":
            raise JaResolvida(self._resolucao([pendencia]) or {"situacao": pendencia.situacao})
        atencao = self.repo.atencoes(execution_id, [item_key]).get(item_key) or {}
        formulario = formularios.ler(atencao)
        if formulario is None:
            raise AcaoInvalida("Esta pendência não tem formulário.")
        limpas, erros = formularios.conferir(formulario, len(self._linhas(atencao)), respostas, completo=False)
        if erros:
            raise RespostasInvalidas({item_key: erros})
        pendencia.respostas = limpas or None
        pendencia.respostas_por = str(getattr(ator, "id", "") or "") or None
        pendencia.respostas_em = self._agora()
        return {"item": item_key, "respostas": limpas, "salvo_em": pendencia.respostas_em}

    def _gravar_respostas(self, ator: Any, execution_id: str, automation_id: int, aguardando: list[Any],
                          do_pedido: dict[str, Any], quem: str | None) -> dict[str, list[dict[str, Any]]]:
        """Antes de continuar: confere o formulário de cada item (o pedido vale sobre o rascunho), grava no cadastro o
        que é para as próximas execuções e devolve o que vale só na continuação, por item. Um erro em qualquer linha
        recusa tudo (``RespostasInvalidas``): nada fica pela metade."""
        atencoes = self.repo.atencoes(execution_id, [p.item_key for p in aguardando])
        prontos: list[tuple[Any, dict[str, Any], dict[str, Any], list[Any], dict[str, dict[str, Any]]]] = []
        erros: dict[str, dict[str, dict[str, str]]] = {}
        for p in aguardando:
            atencao = atencoes.get(p.item_key) or {}
            formulario = formularios.ler(atencao)
            if formulario is None or not formulario["campos"]:
                continue
            linhas = self._linhas(atencao)
            respostas = do_pedido.get(p.item_key) if isinstance(do_pedido, dict) and p.item_key in do_pedido else p.respostas
            limpas, dele = formularios.conferir(formulario, len(linhas), respostas, completo=True,
                                                dispensadas=self._dispensadas(ator, p, atencao, linhas))
            if dele:
                erros[p.item_key] = dele
            prontos.append((p, formulario, atencao, linhas, limpas))
        if erros:
            raise RespostasInvalidas(erros)
        temporarias: dict[str, list[dict[str, Any]]] = {}
        for p, formulario, atencao, linhas, limpas in prontos:
            destino = formulario["destino"]
            respondidas = [(int(i), linhas[int(i)], valores) for i, valores in sorted(limpas.items(), key=lambda x: int(x[0]))
                           if isinstance(linhas[int(i)], dict)]
            if not respondidas:
                continue
            if destino.get("tipo") == "lista_do_item":
                if not self._grava(ator, automation_id):
                    raise SemPermissao("Estas respostas ficam no cadastro para as próximas execuções: para continuar, você "
                                       "precisa poder resolver as pendências (ou editar os itens) desta automação.")
                coluna = str(destino.get("chave") or "")
                try:
                    self.listas.gravar(automation_id, p.item_key, str(destino.get("lista") or ""), coluna,
                                       [{**linha, **valores} for _, linha, valores in respondidas],
                                       no_grupo=bool(destino.get("no_grupo")), por=quem or "desconhecido",
                                       via=f"pendencia:{execution_id}")
                except LookupError as exc:
                    raise AcaoInvalida(f"{exc} Importe as empresas (aba Itens ou a etapa Dados) e continue.") from exc
                except ValueError as exc:
                    raise AcaoInvalida(f"As respostas de {p.rotulo or p.item_key} não servem para o cadastro: {exc}") from exc
            else:
                temporarias[p.item_key] = [{"linha": i, "dados": linha, "respostas": valores}
                                           for i, linha, valores in respondidas]
            p.respostas = limpas or None
        return temporarias

    def cancelar(self, ator: Any, execution_id: str, motivo: str) -> dict[str, Any]:
        """Encerra as pendências da execução sem devolver os itens à fila. O que já foi gravado no cadastro fica."""
        self.sincronizar()
        motivo = str(motivo or "").strip()[:1000]
        if not motivo:
            raise AcaoInvalida("Diga o motivo do cancelamento.")
        travadas = self.repo.da_execucao(execution_id, None, travar=True)
        if not travadas or not self.pode(ator, travadas[0].automation_id, "ver_execucoes"):
            raise SemPendencia("Pendência não encontrada.")
        automation_id = travadas[0].automation_id
        if not self._resolve(ator, automation_id):
            raise SemPermissao("Para cancelar, você precisa poder resolver as pendências (ou executar) desta automação.")
        aguardando = [p for p in travadas if p.situacao == "aguardando"]
        if not aguardando:
            raise JaResolvida(self._resolucao(travadas) or {})
        if self._impede_cancelar(execution_id, aguardando):
            raise AcaoInvalida("A automação não permite cancelar esta pendência: resolva e continue.")
        agora = self._agora()
        quem = str(getattr(ator, "id", "") or "") or None
        self.repo.resolver(aguardando, situacao="cancelada", por=quem, via="portal", agora=agora)
        for p in aguardando:
            p.motivo_do_cancelamento = motivo
        self._auditar("pendencia.cancelada", quem, execution_id, {"itens": [p.item_key for p in aguardando], "motivo": motivo})
        return {"execucao_id": execution_id, "itens": [p.item_key for p in aguardando], "situacao": "cancelada"}

    def _auditar(self, acao: str, quem: str | None, execution_id: str, depois: dict[str, Any]) -> None:
        if self.auditoria is None:
            return
        from uuid import uuid4

        from modules.governance.domain.audit import AuditEvent

        self.auditoria.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type="user", actor_id=quem, action=acao,
                                         resource_type="execution", resource_id=execution_id, after=depois,
                                         occurred_at=self._agora()))

    def continuar(self, ator: Any, *, aviso_id: str | None = None, execution_id: str | None = None,
                  itens: list[str] | None = None, via: str = "portal", respostas: dict[str, Any] | None = None) -> dict[str, Any]:
        self.sincronizar()
        if aviso_id is not None:
            aviso = self.repo.aviso(aviso_id)
            if aviso is None:
                raise SemPendencia("Pendência não encontrada.")
            execution_id, automation_id, chaves = aviso.execution_id, aviso.automation_id, list(aviso.item_keys)
        else:
            execucao = self.repo.execucao(execution_id or "")
            if execucao is None or execucao["automation_id"] is None:
                raise SemPendencia("Execução não encontrada.")
            automation_id, chaves = execucao["automation_id"], itens
        if not self._resolve(ator, automation_id):
            raise SemPermissao("Para continuar, você precisa poder resolver as pendências (ou executar) desta automação.")
        travadas = self.repo.da_execucao(execution_id, chaves, travar=True)  # duas pessoas ao mesmo tempo: só uma continua
        aguardando = [p for p in travadas if p.situacao == "aguardando"]
        if not aguardando:
            raise JaResolvida(self._resolucao(travadas) or {})
        agora = self._agora()
        quem = str(getattr(ator, "id", "") or "") or None
        temporarias = self._gravar_respostas(ator, execution_id, automation_id, aguardando, respostas or {}, quem)
        self.repo.resolver(aguardando, situacao="continuada", por=quem, via="email" if via == "email" else "portal", agora=agora)
        resultado = self.enfileirar(automation_id, execution_id, [p.item_key for p in aguardando], quem or "desconhecido",
                                    respostas=temporarias)
        self.repo.ligar_continuacao(aguardando, resultado["execution_id"])
        if self.auditoria is not None:
            from uuid import uuid4

            from modules.governance.domain.audit import AuditEvent

            self.auditoria.append(AuditEvent(
                id=f"aud_{uuid4().hex}", actor_type="user", actor_id=quem, action="pendencia.continuada",
                resource_type="execution", resource_id=execution_id,
                after={"itens": [p.item_key for p in aguardando], "via": via, "nova_execucao": resultado["execution_id"]},
                occurred_at=agora))
        return {"execucao_id": resultado["execution_id"], "itens": [p.item_key for p in aguardando]}

    # -- avisos -------------------------------------------------------------------------------------
    def preparar_aviso_da_automacao(self, execution_id: str, automation_id: int, itens: list[str],
                                    destinatarios: list[str]) -> Any:
        """A automação vai mandar o e-mail dela com o botão: as pendências existem já (mesmo que o
        evento de atenção ainda esteja a caminho) e o aviso guarda para quem foi."""
        chaves = [str(i)[:120] for i in itens if str(i).strip()][:500]
        if not chaves:
            return None
        self.repo.garantir(execution_id, automation_id, chaves, self._agora())
        return self.repo.criar_aviso(execution_id=execution_id, automation_id=automation_id, item_keys=chaves,
                                     destinatarios=destinatarios, origem="automacao", agora=self._agora())

    def avisar_por_padrao(self) -> dict[str, int]:
        """Execuções que terminaram com pendências e sem aviso da automação: e-mail para quem pediu."""
        self.sincronizar()
        contagem = {"avisados": 0, "sem_destinatario": 0}
        if self.pedir_email is None:
            return contagem
        limite = self._agora() - ESPERA_PELO_AVISO_DA_AUTOMACAO
        for execution_id in self.repo.execucoes_para_avisar(self._agora() - JANELA_DE_SINCRONIA):
            pendencias = [p for p in self.repo.da_execucao(execution_id) if p.situacao == "aguardando"]
            if not pendencias or max(p.criada_em for p in pendencias) > limite:
                continue  # a automação ainda pode mandar o e-mail dela
            execucao = self.repo.execucao(execution_id) or {}
            pessoa = self.repo.usuario(execucao.get("requested_by"))
            automation_id = pendencias[0].automation_id
            destino = [pessoa["email"]] if pessoa and pessoa.get("is_active") and "@" in str(pessoa.get("email") or "") else []
            aviso = self.repo.criar_aviso(execution_id=execution_id, automation_id=automation_id,
                                          item_keys=[p.item_key for p in pendencias], destinatarios=destino, origem="portal",
                                          agora=self._agora())
            if not destino:
                contagem["sem_destinatario"] += 1  # fica na página Pendências do Portal
                continue
            nome = self.repo.nome_da_automacao(automation_id) or "Automação"
            atencoes = self.repo.atencoes(execution_id, [p.item_key for p in pendencias])
            registro = self.pedir_email(destino, f"{nome}: {len(pendencias)} item(ns) aguardando você",
                                        self._html_padrao(nome, pendencias, self.link(aviso.id), atencoes), execution_id,
                                        automation_id)
            if registro is not None:
                self.repo.ligar_email(aviso, registro.id)
            contagem["avisados"] += 1
        return contagem

    @staticmethod
    def _html_padrao(nome: str, pendencias: list[Any], link: str, atencoes: dict[str, dict[str, Any]] | None = None) -> str:
        def detalhe(p: Any) -> str:
            atencao = (atencoes or {}).get(p.item_key) or {}
            formulario = formularios.ler(atencao) or {}
            partes = [html.escape(str(formulario.get("titulo") or p.motivo or "precisa de uma pessoa"))]
            contexto = " · ".join(f"{html.escape(str(k))}: {html.escape(str(v))}" for k, v in (formulario.get("contexto") or {}).items())
            if contexto:
                partes.append(contexto)
            linhas = (atencao.get("tabela") or {}).get("linhas")
            if isinstance(linhas, list) and linhas:
                partes.append(f"{len(linhas)} {'registro' if len(linhas) == 1 else 'registros'} para resolver")
            return "<br>".join(partes)

        orientacao = next((str(f["orientacao"]) for p in pendencias
                           if (f := formularios.ler((atencoes or {}).get(p.item_key))) and f.get("orientacao")), "")
        linhas = "".join(
            f"<tr><td style='padding:8px 10px;border-top:1px solid #e3e7ef;font:13px Segoe UI,Arial,sans-serif;color:#1d2330;vertical-align:top'>"
            f"<b>{html.escape(p.rotulo or p.item_key)}</b></td>"
            f"<td style='padding:8px 10px;border-top:1px solid #e3e7ef;font:13px Segoe UI,Arial,sans-serif;color:#5d6677'>"
            f"{detalhe(p)}</td></tr>" for p in pendencias)
        return (
            "<div style='max-width:640px;font-family:Segoe UI,Arial,sans-serif;color:#1d2330'>"
            "<p style='font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#5d6677;margin:0 0 6px'>Portal de Automações · Biason</p>"
            f"<h2 style='font-size:20px;margin:0 0 12px'>{html.escape(nome)} precisa de você</h2>"
            f"<p style='font-size:14px;margin:0 0 12px'>{html.escape(orientacao) or 'Estes itens pararam esperando uma pessoa:'}</p>"
            f"<table role='presentation' cellpadding='0' cellspacing='0' style='border-collapse:collapse;width:100%'>{linhas}</table>"
            f"{botao(link, len(pendencias))}"
            "<p style='font-size:12px;color:#5d6677'>Se não foi você que pediu esta execução, ignore este e-mail.</p></div>")

    def substituir(self, automation_id: int, itens: list[str], nova_execucao: str, por: str | None) -> int:
        return self.repo.substituir(automation_id, itens, nova_execucao, por, self._agora())
