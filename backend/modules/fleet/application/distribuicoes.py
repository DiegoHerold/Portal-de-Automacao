"""Distribuição de uma versão assinada para várias máquinas (Fase 3, 09/12/2026).

``previa``: cada máquina autorizada com a classe (compatível, com instalação, requer intervenção, incompatível,
offline, não verificada) e os motivos, pelo último inventário dela e o catálogo de componentes.

``criar``: incompatível fica ``bloqueada``; a máquina que já tem a versão pronta fica ``pronta``; as outras entram na
fila. A fila anda em ``admitir``: até ``distribuicao.simultaneas`` máquinas preparando ao mesmo tempo (no Portal
todo), só máquina com o Agent conectado. Admitir grava o vínculo (``preparos_de_automacao``) e manda uma revisão nova
do estado desejado; o andamento que a máquina conta (``agent.desired_state.status``) move a linha até ``pronta``,
``falhou`` ou ``nao_atende`` e libera a vaga.

Quem chama faz o commit. ``admitir`` vai numa transação própria, depois do commit do resto (trava a fila); depois do
commit dela, ``agents_avisar`` diz a quem o gateway entrega os comandos novos.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from modules.fleet.domain import distribuicao as dominio
from modules.fleet.domain import historico_da_implantacao as linha_do_tempo
from modules.fleet.domain.compatibilidade import (
    CLASSES,
    Avaliacao,
    MaquinaAvaliada,
    avaliar,
    desatualizado,
    inventario_do_perfil,
)
from modules.fleet.domain.deteccao import detectar, numeros_da_versao
from modules.fleet.domain.requisitos import exigencias_da_versao, modo_do_manifesto
from modules.governance.domain.audit import AuditEvent

RELATORIO_DO_FIM = timedelta(minutes=2)
ASSINE = "Assine a versão na janela do Portal Biason antes de distribuir."


class DistribuicaoRecusada(Exception):
    def __init__(self, mensagem: str, status: int = 409, codigo: str = "DISTRIBUICAO_RECUSADA",
                 detalhes: dict[str, Any] | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status
        self.codigo = codigo
        self.detalhes = detalhes or {}


def _iso(momento: datetime | None) -> str | None:
    return dominio.iso(momento) if momento is not None else None


def _nova_linha_id() -> str:
    return f"dml_{uuid4().hex[:24]}"


class ServicoDeDistribuicao:
    def __init__(self, repo: Any, publicacao: Callable[[], Any], estado_desejado: Callable[[], Any], *,
                 auditoria: Any = None, agora: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.repo = repo
        self._fabrica_da_publicacao = publicacao
        self._publicacao: Any = None
        self._estado_desejado = estado_desejado
        self.auditoria = auditoria
        self._agora = agora
        self.agents_avisar: set[str] = set()

    @property
    def publicacao(self) -> Any:
        if self._publicacao is None:
            self._publicacao = self._fabrica_da_publicacao()
        return self._publicacao

    # -- a versão ---------------------------------------------------------------------------------
    def versao_distribuivel(self, version_id: int) -> Any:
        """A versão publicada, assinada e em uso, com a assinatura passando na cadeia; senão, recusa."""
        versao = self.repo.versao(version_id)
        if versao is None:
            raise DistribuicaoRecusada("Versão não encontrada.", 404, "NOT_FOUND")
        if not versao.assinada:
            raise DistribuicaoRecusada(ASSINE, 409, "VERSAO_NAO_ASSINADA")
        if not versao.publicada:
            raise DistribuicaoRecusada("Só uma versão publicada pode ser distribuída.", 409, "VERSAO_NAO_PUBLICADA")
        if not versao.ativa:
            raise DistribuicaoRecusada("A automação desta versão está inativa ou arquivada.", 409, "VERSAO_INDISPONIVEL")
        codigo = self.publicacao.recusa_da_cadeia(version_id)
        if codigo:
            raise DistribuicaoRecusada(f"A assinatura da versão foi recusada ({codigo}). Assine de novo na janela do "
                                       "Portal Biason.", 409, "ASSINATURA_RECUSADA", {"recusa": codigo})
        return versao

    def _avaliacoes(self, versao: Any, maquinas: list[Any], inventarios: Mapping[str, Any], componentes: Mapping[str, Any],
                    python: str | None) -> dict[str, Avaliacao]:
        publicado = bool(python) and self.publicacao.python_publicado(python)
        exigencias = exigencias_da_versao(versao.manifesto, componentes, python=python, python_publicado=publicado)
        agora = self._agora()
        saida = {}
        for maquina in maquinas:
            inventario = inventarios.get(maquina.id)
            saida[maquina.id] = avaliar(exigencias, MaquinaAvaliada(
                maquina.online, inventario.perfil if inventario else None, inventario.observado_em if inventario else None),
                agora)
        return saida

    def _prontas(self, versao: Any, ids: list[str], inventarios: Mapping[str, Any]) -> set[str]:
        """A versão já está pronta na máquina: pelo inventário (``automacoes[].pronta``) ou pelo último andamento."""
        prontas = set(self.repo.prontas_pelo_andamento(ids, versao.chave, versao.versao))
        for machine_id in ids:
            inventario = inventarios.get(machine_id)
            bloco = inventario_do_perfil(inventario.perfil if inventario else None) or {}
            for automacao in bloco.get("automacoes") or []:
                if (isinstance(automacao, Mapping) and automacao.get("chave") == versao.chave
                        and automacao.get("versao") == versao.versao and automacao.get("pronta") is True):
                    prontas.add(machine_id)
        return prontas

    # -- prévia -----------------------------------------------------------------------------------
    def previa(self, version_id: int) -> dict[str, Any]:
        versao = self.versao_distribuivel(version_id)
        python = self.publicacao.python_declarado(version_id)
        maquinas = self.repo.maquinas()
        ids = [m.id for m in maquinas]
        inventarios = self.repo.inventarios(ids)
        componentes = self.repo.componentes()
        avaliacoes = self._avaliacoes(versao, maquinas, inventarios, componentes, python)
        prontas = self._prontas(versao, ids, inventarios)
        em_distribuicao = self.repo.em_distribuicao(version_id, ids)
        procurados = [c for c in componentes.values() if c.ativo and c.regras]
        lista = []
        for maquina in maquinas:
            inventario = inventarios.get(maquina.id)
            bloco = inventario_do_perfil(inventario.perfil if inventario else None) or {}
            instaladas = [{"chave": a.get("chave"), "versao": a.get("versao")} for a in bloco.get("automacoes") or []
                          if isinstance(a, Mapping) and isinstance(a.get("chave"), str)]
            desta = [a["versao"] for a in instaladas if a["chave"] == versao.chave and isinstance(a["versao"], str)]
            achados = [c.chave for c in procurados
                       if bloco and detectar({"chave": c.chave, "regras": list(c.regras)}, bloco).encontrado]
            avaliacao = avaliacoes[maquina.id]
            lista.append({
                "id": maquina.id, "nome": maquina.nome, "grupo": maquina.grupo, "ambiente": maquina.ambiente,
                "tipo": maquina.tipo, "online": maquina.online, "classe": avaliacao.classe,
                "motivos": list(avaliacao.motivos), "inventario_em": _iso(inventario.observado_em) if inventario else None,
                "inventario_desatualizado": desatualizado(inventario.observado_em if inventario else None, self._agora()),
                "versao_instalada": max(desta, key=_chave_de_versao) if desta else None,
                "pronta_nesta_versao": maquina.id in prontas, "automacoes_instaladas": instaladas,
                "componentes_achados": achados, "em_distribuicao": em_distribuicao.get(maquina.id),
            })
        por_classe = {classe: 0 for classe in CLASSES}
        for item in lista:
            por_classe[item["classe"]] += 1
        return {"versao": {"id": versao.id, "automation_id": versao.automation_id, "automacao": versao.automacao,
                           "chave": versao.chave, "versao": versao.versao, "assinada": True,
                           "modo": modo_do_manifesto(versao.manifesto), "python": python},
                "limite_simultaneas": self.repo.limite_simultaneas(), "maquinas": lista,
                "resumo": {"total": len(lista), "por_classe": por_classe}}

    # -- criar ------------------------------------------------------------------------------------
    def criar(self, version_id: int, corpo: Mapping[str, Any], user_id: int | None) -> str:
        if corpo.get("confirmado") is not True:
            raise DistribuicaoRecusada("Confirme a distribuição depois de ver a prévia.", 422, "CONFIRMACAO_NECESSARIA")
        try:
            ids = dominio.conferir_maquinas(corpo.get("maquinas"))
        except dominio.DistribuicaoInvalida as exc:
            raise DistribuicaoRecusada(str(exc), 422, "VALIDATION_ERROR") from exc
        versao = self.versao_distribuivel(version_id)
        python, erro, codigo = self.publicacao.conferir_para_enviar(version_id)
        if erro:
            raise DistribuicaoRecusada(erro, 409, codigo or "PACOTE_RECUSADO")
        maquinas = {m.id: m for m in self.repo.maquinas(ids)}
        faltando = [i for i in ids if i not in maquinas]
        if faltando:
            raise DistribuicaoRecusada("Uma das máquinas escolhidas está indisponível ou não tem Agent aprovado.", 422,
                                       "MAQUINA_INDISPONIVEL", {"maquinas": faltando})
        abertas = self.repo.em_distribuicao(version_id, ids)
        if abertas:
            nomes = ", ".join(maquinas[i].nome for i in ids if i in abertas)
            raise DistribuicaoRecusada(f"Já em distribuição desta versão: {nomes}. Acompanhe a distribuição aberta ou "
                                       "tire a máquina da escolha.", 409, "MAQUINA_EM_DISTRIBUICAO",
                                       {"maquinas": sorted(abertas),
                                        "distribuicoes": {m: a["distribuicao_id"] for m, a in sorted(abertas.items())}})
        lista = [maquinas[i] for i in ids]
        inventarios = self.repo.inventarios(ids)
        avaliacoes = self._avaliacoes(versao, lista, inventarios, self.repo.componentes(), python)
        prontas = self._prontas(versao, ids, inventarios)
        agora = self._agora()
        dist_id = f"dst_{uuid4().hex[:24]}"
        linhas = []
        preparos_novos = set()
        for ordem, machine_id in enumerate(ids):
            avaliacao = avaliacoes[machine_id]
            linha = _Linha(machine_id, avaliacao.classe)
            if machine_id in prontas:
                linha.estado, linha.terminado_em, detalhe = dominio.PRONTA, agora, "Já estava pronta na máquina."
                # A versão continua no estado desejado da máquina (sem ocupar vaga).
                if self.repo.cabe_mais_um_preparo(machine_id, version_id) and self.repo.gravar_preparo(
                        machine_id, version_id, python):
                    preparos_novos.add(machine_id)
            elif avaliacao.incompativel:
                impeditivos = avaliacao.impeditivos()
                linha.estado, linha.terminado_em, linha.motivos = dominio.BLOQUEADA, agora, impeditivos
                detalhe = "Incompatível: " + "; ".join(m["detalhe"] for m in impeditivos)
                linha.erro = detalhe[:300]
            else:
                # A ordem escolhida vale na fila (um microssegundo entre elas).
                linha.estado, linha.na_fila_desde, detalhe = dominio.NA_FILA, agora + timedelta(microseconds=ordem), None
            linha.historico = dominio.com_historico([], linha.estado, agora, detalhe)
            linha.atualizado_em = agora
            linhas.append(linha)
        self.repo.criar(_Dist(dist_id, versao, python, user_id, agora), [x.para_o_repo(dist_id) for x in linhas])
        if preparos_novos:
            estado = self._estado_desejado()
            alvos = estado.versoes.alvos()
            for machine_id in sorted(preparos_novos):
                estado.atualizar(machine_id, alvos)
            self.agents_avisar |= estado.agents_avisar
        contagem = dominio.contagem(x.estado for x in linhas)
        self._auditar("distribuicao.criada", user_id, dist_id, after={
            "versao_id": version_id, "chave": versao.chave, "versao": versao.versao, "maquinas": ids,
            "contagem": contagem})
        return dist_id

    # -- consultar --------------------------------------------------------------------------------
    def listar(self, *, version_id: int | None = None, automation_id: int | None = None,
               pode_ver: Callable[[int], bool] = lambda _: True) -> list[dict[str, Any]]:
        saida = []
        for dist, estados in self.repo.listar(version_id=version_id, automation_id=automation_id):
            if not pode_ver(dist.automation_id):
                continue
            saida.append({"id": dist.id, "versao": {"id": dist.version_id, "automation_id": dist.automation_id,
                                                    "chave": dist.chave, "versao": dist.versao},
                          "criada_por": self.repo.nome_da_pessoa(dist.criada_por), "criada_em": _iso(dist.criada_em),
                          "situacao": dominio.situacao(estados, cancelada=dist.cancelada_em is not None),
                          "contagem": dominio.contagem(estados)})
        return saida

    def distribuicao(self, dist_id: str) -> Any:
        dist = self.repo.distribuicao(dist_id)
        if dist is None:
            raise DistribuicaoRecusada("Distribuição não encontrada.", 404, "NOT_FOUND")
        return dist

    def detalhe(self, dist_id: str) -> dict[str, Any]:
        dist = self.distribuicao(dist_id)
        linhas = self.repo.linhas(dist_id)
        maquinas = {m.id: m for m in self.repo.maquinas([x.machine_id for x in linhas], so_autorizadas=False)}
        versao = self.repo.versao(dist.version_id)
        estados = [x.estado for x in linhas]
        return {
            "id": dist.id,
            "versao": {"id": dist.version_id, "automation_id": dist.automation_id,
                       "automacao": versao.automacao if versao else None, "chave": dist.chave, "versao": dist.versao},
            "criada_por": self.repo.nome_da_pessoa(dist.criada_por), "criada_em": _iso(dist.criada_em),
            "cancelada_em": _iso(dist.cancelada_em),
            "situacao": dominio.situacao(estados, cancelada=dist.cancelada_em is not None),
            "contagem": dominio.contagem(estados), "limite_simultaneas": self.repo.limite_simultaneas(),
            "maquinas": [{
                "id": x.id, "maquina_id": x.machine_id,
                "nome": maquinas[x.machine_id].nome if x.machine_id in maquinas else x.machine_id,
                "online": maquinas[x.machine_id].online if x.machine_id in maquinas else False,
                "classe_na_previa": x.classe_na_previa, "estado": x.estado, "progresso": x.progresso,
                "etapa": x.etapa,
                "motivos": [{"requisito": m.get("requisito"), "detalhe": m.get("detalhe")} for m in x.motivos],
                "erro_codigo": x.erro_codigo, "erro": x.erro, "historico": x.historico,
                "atualizado_em": _iso(x.atualizado_em), "iniciado_em": _iso(x.iniciado_em),
                "terminado_em": _iso(x.terminado_em),
            } for x in linhas],
        }

    def versao_na_maquina(self, dist_id: str, machine_id: str) -> tuple[str, str]:
        """A chave e a versão da distribuição, se a máquina está nela (para o relatório da implantação)."""
        dist = self.distribuicao(dist_id)
        if self.repo.linha(dist_id, machine_id) is None:
            raise DistribuicaoRecusada("Esta máquina não está nesta distribuição.", 404, "NOT_FOUND")
        return dist.chave, dist.versao

    # -- tentar de novo e cancelar ----------------------------------------------------------------
    def tentar_de_novo(self, dist_id: str, machine_id: str, user_id: int | None) -> None:
        dist = self.repo.distribuicao(dist_id, travar=True)
        if dist is None:
            raise DistribuicaoRecusada("Distribuição não encontrada.", 404, "NOT_FOUND")
        if dist.cancelada_em is not None:
            raise DistribuicaoRecusada("Esta distribuição foi cancelada. Crie outra para esta máquina.", 409,
                                       "DISTRIBUICAO_CANCELADA")
        linha = self.repo.linha(dist_id, machine_id, travar=True)
        if linha is None:
            raise DistribuicaoRecusada("Esta máquina não está nesta distribuição.", 404, "NOT_FOUND")
        if linha.estado not in dominio.PODEM_TENTAR_DE_NOVO:
            raise DistribuicaoRecusada("Só dá para tentar de novo numa máquina que falhou, não atende ou foi bloqueada.",
                                       409, "ESTADO_NAO_PERMITE")
        versao = self.versao_distribuivel(dist.version_id)
        maquinas = self.repo.maquinas([machine_id])
        if not maquinas:
            raise DistribuicaoRecusada("A máquina está indisponível ou não tem Agent aprovado.", 409, "MAQUINA_INDISPONIVEL")
        if self.repo.em_distribuicao(dist.version_id, [machine_id]):
            raise DistribuicaoRecusada("A máquina já está noutra distribuição desta versão em andamento.", 409,
                                       "MAQUINA_EM_DISTRIBUICAO")
        if linha.estado == dominio.BLOQUEADA:
            avaliacao = self._avaliacoes(versao, maquinas, self.repo.inventarios([machine_id]), self.repo.componentes(),
                                         dist.python)[machine_id]
            if avaliacao.incompativel:
                impeditivos = avaliacao.impeditivos()
                raise DistribuicaoRecusada("Continua incompatível: " + "; ".join(m["detalhe"] for m in impeditivos), 409,
                                           "MAQUINA_INCOMPATIVEL", {"motivos": impeditivos})
            linha.classe_na_previa = avaliacao.classe
        agora = self._agora()
        quem = self.repo.nome_da_pessoa(user_id)
        linha.estado, linha.na_fila_desde = dominio.NA_FILA, agora
        linha.progresso = linha.erro_codigo = linha.erro = linha.revisao_enviada = linha.etapa = None
        linha.iniciado_em = linha.terminado_em = None
        linha.motivos = []
        linha.historico = dominio.com_historico(linha.historico, dominio.NA_FILA, agora,
                                                f"Tentar de novo{f' ({quem})' if quem else ''}.")
        linha.atualizado_em = agora
        self.repo.gravar(linha)

    def cancelar(self, dist_id: str, user_id: int | None) -> dict[str, Any]:
        dist = self.repo.distribuicao(dist_id, travar=True)
        if dist is None:
            raise DistribuicaoRecusada("Distribuição não encontrada.", 404, "NOT_FOUND")
        if dist.cancelada_em is not None:
            raise DistribuicaoRecusada("Esta distribuição já foi cancelada.", 409, "DISTRIBUICAO_CANCELADA")
        linhas = self.repo.linhas(dist_id, travar=True)
        if not any(x.estado in dominio.ABERTOS for x in linhas):
            raise DistribuicaoRecusada("Esta distribuição já terminou: não há o que cancelar.", 409, "DISTRIBUICAO_TERMINADA")
        agora = self._agora()
        quem = self.repo.nome_da_pessoa(user_id)
        canceladas = 0
        for linha in linhas:
            if linha.estado != dominio.NA_FILA:
                continue
            linha.estado, linha.terminado_em, linha.atualizado_em = dominio.CANCELADA, agora, agora
            linha.historico = dominio.com_historico(linha.historico, dominio.CANCELADA, agora,
                                                    f"Cancelada{f' por {quem}' if quem else ''}.")
            self.repo.gravar(linha)
            canceladas += 1
        seguem = sum(1 for x in linhas if x.estado in dominio.NA_MAQUINA)
        self.repo.cancelar(dist_id, agora, user_id)
        self._auditar("distribuicao.cancelada", user_id, dist_id, after={
            "versao_id": dist.version_id, "chave": dist.chave, "versao": dist.versao, "canceladas": canceladas,
            "seguem": seguem})
        mensagem = f"{canceladas} máquina(s) saíram da fila."
        if seguem:
            mensagem += (f" {seguem} já estavam preparando e seguem até o fim (a versão fica nelas; para tirar, use os "
                         "destinos da versão).")
        return {"canceladas": canceladas, "seguem": seguem, "mensagem": mensagem}

    # -- a fila anda ----------------------------------------------------------------------------
    def admitir(self) -> int:
        """Admite da fila até o limite: grava o vínculo e manda uma revisão nova do estado desejado (mesmo que o
        documento não mude, para a máquina aplicar de novo). Devolve quantas linhas foram enviadas.

        Antes, a linha preparando cuja versão saiu do estado desejado da máquina (tirada nos destinos da versão, ou a
        versão saiu de uso) termina como ``falhou``: o Agent não conta mais nada dela, e ela seguraria a vaga."""
        self.repo.travar_admissao()
        agora = self._agora()
        for linha, com_vinculo in self.repo.preparando_parada():
            if com_vinculo:
                self._terminar(linha, dominio.FALHOU, agora, "VERSAO_INDISPONIVEL",
                               "A versão saiu de uso (automação inativa ou versão retirada) antes de ficar pronta.")
            else:
                self._terminar(linha, dominio.FALHOU, agora, "RETIRADA_DOS_DESTINOS",
                               "A versão foi tirada desta máquina nos destinos da versão antes de ficar pronta.")
        if not self.repo.ha_fila():
            return 0
        limite = self.repo.limite_simultaneas()
        vagas = limite - self.repo.contar_ocupadas()
        if vagas <= 0:
            return 0
        por_maquina: dict[str, list[Any]] = {}
        for linha in self.repo.fila(vagas):
            if not self.repo.versao_ainda_ativa(linha.version_id):
                self._terminar(linha, dominio.FALHOU, agora, "VERSAO_INDISPONIVEL",
                               "A versão saiu de uso (automação inativa ou versão retirada) antes de chegar à máquina.")
                continue
            if not self.repo.cabe_mais_um_preparo(linha.machine_id, linha.version_id):
                self._terminar(linha, dominio.FALHOU, agora, "LIMITE_DE_VERSOES",
                               "A máquina atingiu o limite de versões vinculadas. Tire versões antigas dos destinos.")
                continue
            self.repo.gravar_preparo(linha.machine_id, linha.version_id, linha.python)
            linha.estado, linha.iniciado_em, linha.atualizado_em = dominio.ENVIADA, agora, agora
            linha.progresso = linha.etapa = None
            linha.historico = dominio.com_historico(linha.historico, dominio.ENVIADA, agora)
            por_maquina.setdefault(linha.machine_id, []).append(linha)
        if not por_maquina:
            return 0
        estado = self._estado_desejado()
        alvos = estado.versoes.alvos()
        enviadas = 0
        for machine_id, linhas in por_maquina.items():
            estado.atualizar(machine_id, alvos, forcar=True)
            revisao = self.repo.revisao_atual(machine_id)
            for linha in linhas:
                if revisao is None:
                    self._terminar(linha, dominio.FALHOU, agora, "ESTADO_DESEJADO_INDISPONIVEL",
                                   "O Portal não montou o estado desejado desta máquina (o Portal Biason dela ainda não "
                                   "contou a versão). Tente de novo depois que ela conectar.")
                    continue
                linha.revisao_enviada = revisao
                self.repo.gravar(linha)
                enviadas += 1
        self.agents_avisar |= estado.agents_avisar
        return enviadas

    def receber_andamento(self, agent_id: str, payload: Mapping[str, Any]) -> int:
        """``agent.desired_state.status``: move as linhas abertas da máquina e guarda a etapa da implantação (Fase 4;
        um estado que não muda a linha, como ``aplicando``, ainda muda a etapa). Devolve quantas mudaram."""
        machine_id = self.repo.maquina_do_agent(agent_id)
        if machine_id is None:
            return 0
        alvo = payload.get("revision_target")
        alvo = alvo if isinstance(alvo, int) and not isinstance(alvo, bool) else 0
        itens = {(i.get("key"), i.get("version")): i for i in payload.get("items") or []
                 if isinstance(i, Mapping) and i.get("kind") == "automation"}
        if not itens:
            return 0
        agora = self._agora()
        mudaram = 0
        for linha in self.repo.linhas_abertas_da_maquina(machine_id):
            item = itens.get((linha.chave, linha.versao))
            if item is None:
                continue
            mudanca = dominio.mudanca_pelo_andamento(item)
            etapa = dominio.etapa_do_andamento(item) or linha.etapa
            if linha.estado == dominio.NA_FILA:
                if mudanca is None or mudanca["estado"] != dominio.PRONTA:
                    continue  # na fila, só conta a versão que já ficou pronta por outro caminho
                detalhe = "Já estava pronta na máquina."
            elif linha.revisao_enviada is not None and alvo < linha.revisao_enviada:
                continue  # andamento de uma revisão de antes do envio
            elif mudanca is None:
                if etapa != linha.etapa:  # o estado não muda a linha, só a etapa
                    linha.etapa, linha.atualizado_em = etapa, agora
                    self.repo.gravar(linha)
                    mudaram += 1
                continue
            else:
                detalhe = _detalhe_da_mudanca(mudanca)
            if ((mudanca["estado"], mudanca["progresso"], mudanca["motivos"], etapa)
                    == (linha.estado, linha.progresso, linha.motivos, linha.etapa)):
                continue
            etapa_contada = dominio.etapa_do_andamento(item)
            if etapa_contada and mudanca["estado"] in dominio.OCUPAM_VAGA:
                linha.historico = linha_do_tempo.com_etapa(linha.historico, etapa_contada, agora)
            elif mudanca["estado"] != linha.estado or mudanca["motivos"] != linha.motivos:
                linha.historico = linha_do_tempo.com_estado(linha.historico, mudanca["estado"], agora, detalhe)
            linha.estado, linha.progresso, linha.atualizado_em = mudanca["estado"], mudanca["progresso"], agora
            linha.etapa = etapa
            linha.motivos = mudanca["motivos"]
            linha.erro_codigo, linha.erro = mudanca["erro_codigo"], mudanca["erro"]
            if linha.estado in dominio.TERMINAIS:
                linha.terminado_em = agora
            self.repo.gravar(linha)
            mudaram += 1
        return mudaram

    def receber_relatorio(self, agent_id: str, payload: Mapping[str, Any]) -> int:
        """``agent.implantacao.relatorio``: completa o histórico das linhas desta versão com o que a máquina contou de
        cada etapa. O relatório do fim chega logo depois do andamento que encerrou a linha: vale por
        ``RELATORIO_DO_FIM``; depois disso a linha encerrada não muda mais."""
        machine_id = self.repo.maquina_do_agent(agent_id)
        if machine_id is None:
            return 0
        agora = self._agora()
        mudaram = 0
        for linha in self.repo.linhas_do_relatorio(machine_id, str(payload["key"]), str(payload["version"]),
                                                   int(payload["revision"]), agora - RELATORIO_DO_FIM):
            encerrada = linha.estado in dominio.TERMINAIS
            historico = linha_do_tempo.com_relatorio(linha.historico, payload, agora, encerrada=encerrada)
            if historico == linha.historico:
                continue
            linha.historico = historico
            if not encerrada:
                linha.atualizado_em = agora
            self.repo.gravar(linha)
            mudaram += 1
        return mudaram

    # -- apoio ------------------------------------------------------------------------------------
    def _terminar(self, linha: Any, estado: str, agora: datetime, codigo: str, erro: str) -> None:
        linha.estado, linha.erro_codigo, linha.erro = estado, codigo, erro
        linha.terminado_em = linha.atualizado_em = agora
        linha.progresso = None
        linha.historico = dominio.com_historico(linha.historico, estado, agora, erro)
        self.repo.gravar(linha)

    def _auditar(self, acao: str, user_id: int | None, dist_id: str, *, after: dict[str, Any]) -> None:
        if self.auditoria is None:
            return
        self.auditoria.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type="user",
                                         actor_id=str(user_id) if user_id is not None else None, action=acao,
                                         resource_type="distribuicao", resource_id=dist_id, after=after,
                                         occurred_at=self._agora()))


def _detalhe_da_mudanca(mudanca: Mapping[str, Any]) -> str | None:
    if mudanca["estado"] == dominio.NAO_ATENDE and mudanca["motivos"]:
        return "Não atende: " + "; ".join(m["requisito"] for m in mudanca["motivos"] if m["requisito"])
    if mudanca["estado"] == dominio.AGUARDANDO_CONFIGURACAO:
        requisitos = [m["requisito"] for m in mudanca["motivos"] if m["requisito"]]
        # 16/12/2026: "dados:..." é a máquina esperando os dados da automação (o Portal restaura e valida sozinho).
        if requisitos and all(r.startswith("dados:") for r in requisitos):
            if requisitos[0] in ("dados:bloqueado", "dados:principal_indisponivel"):
                return f"Esperando os dados: {mudanca['motivos'][0]['detalhe']}."
            return "Esperando os dados: o Portal restaura e valida nesta máquina."
        campos = [r.removeprefix("configuracao:") for r in requisitos if not r.startswith("dados:")]
        return "Aguardando a configuração" + (f": {', '.join(campos)}." if campos else ".")
    if mudanca["estado"] == dominio.FALHOU:
        return mudanca["erro"]
    return None


def _chave_de_versao(texto: str) -> tuple[int, ...]:
    return numeros_da_versao(texto) or ()


class _Linha:
    """Uma linha nova antes de ir ao repositório."""

    def __init__(self, machine_id: str, classe: str) -> None:
        self.machine_id = machine_id
        self.classe_na_previa = classe
        self.estado = dominio.NA_FILA
        self.motivos: list[dict[str, Any]] = []
        self.erro: str | None = None
        self.historico: list[dict[str, Any]] = []
        self.na_fila_desde: datetime | None = None
        self.terminado_em: datetime | None = None
        self.atualizado_em: datetime | None = None

    def para_o_repo(self, dist_id: str) -> Any:
        from types import SimpleNamespace

        return SimpleNamespace(id=_nova_linha_id(), distribuicao_id=dist_id, machine_id=self.machine_id,
                               estado=self.estado, classe_na_previa=self.classe_na_previa, progresso=None,
                               etapa=None, motivos=self.motivos, erro_codigo=None, erro=self.erro, historico=self.historico,
                               revisao_enviada=None, na_fila_desde=self.na_fila_desde, atualizado_em=self.atualizado_em,
                               iniciado_em=None, terminado_em=self.terminado_em)


class _Dist:
    """A distribuição nova antes de ir ao repositório (mesmos campos de ``Distribuicao``)."""

    def __init__(self, dist_id: str, versao: Any, python: str | None, user_id: int | None, agora: datetime) -> None:
        self.id = dist_id
        self.version_id = versao.id
        self.automation_id = versao.automation_id
        self.chave = versao.chave
        self.versao = versao.versao
        self.python = python
        self.criada_por = user_id
        self.criada_em = agora
