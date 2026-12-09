"""O Portal Biason se atualiza sozinho (Fase 4 do plano do Agent): versões do projeto, anéis e estado desejado.

``VersoesDoAgent``
    Lê ``agent/versoes/<versao>/`` (``manifesto-assinado.json`` + ``nucleo.zip``), confere cada versão pela cadeia
    inteira (raiz do repositório, declaração de chaves vigente, manifesto do tipo ``agent`` e chave ``portal-biason``,
    pacote e cada arquivo do ZIP) e guarda o andamento de cada uma nos anéis: entra no piloto quando aparece válida,
    é promovida 24 h depois (ou pelo botão) e é pausada no primeiro retorno à versão anterior (ou pelo botão).

``EstadoDesejadoDasMaquinas``
    Monta o estado desejado de cada máquina (``contracts/desired-state/v1``) com a versão do anel dela e o piso; quando
    muda, grava uma revisão nova e manda ``agent.desired_state`` ao Agent da máquina. Na conexão, reenvia se o Agent
    ainda não aplicou a revisão vigente. Guarda o andamento que a máquina conta e, se ela voltou para a versão
    anterior, pausa a versão (e o anel volta para a anterior em todas as máquinas).

Quem chama faz o commit e, depois dele, avisa o gateway dos Agents que ganharam comando (``agents_avisar``).
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from modules.fleet.domain import versoes_do_agent as dominio
from modules.fleet.domain.maquina import simultaneas_de
from modules.fleet.domain.versoes_do_agent import AndamentoDaVersao, VersaoNoProjeto
from modules.governance.domain.audit import AuditEvent
from modules.shared.infrastructure import confianca

NOME_DO_PACOTE = "nucleo.zip"
NOME_DO_ENVELOPE = "manifesto-assinado.json"
# A conferência de uma pasta vale por 10 min (ou até um dos arquivos, a declaração ou a raiz mudarem).
VALIDADE_DA_CONFERENCIA = timedelta(minutes=10)
COMANDO = "agent.desired_state"

_conferidas: dict[tuple[Any, ...], tuple[VersaoNoProjeto, datetime]] = {}
_trava = threading.Lock()


class VersaoNaoEncontrada(LookupError):
    pass


def _iso(momento: datetime | None) -> str | None:
    return momento.astimezone(UTC).isoformat().replace("+00:00", "Z") if momento else None


def _assinatura_do_arquivo(caminho: Path) -> tuple[int, int] | None:
    try:
        estado = caminho.stat()
    except OSError:
        return None
    return estado.st_mtime_ns, estado.st_size


class VersoesDoAgent:
    def __init__(self, pasta: Path, repo: Any, *, declaracao: Callable[[], tuple[str | None, int]],
                 raiz: Callable[[], str | None] = confianca.carregar_raiz, auditoria: Any = None,
                 agora: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.pasta = pasta
        self.repo = repo
        self._declaracao = declaracao
        self._raiz = raiz
        self.auditoria = auditoria
        self._agora = agora

    # -- o que está no projeto -----------------------------------------------------------------
    def no_projeto(self) -> list[VersaoNoProjeto]:
        """Cada pasta com nome de versão, conferida (a maior primeiro). Pasta com outro nome não conta."""
        if not self.pasta.is_dir():
            return []
        nomes = [p.name for p in self.pasta.iterdir() if p.is_dir() and confianca.eh_versao(p.name) and "+" not in p.name]
        texto, sequencia = self._declaracao()
        raiz = self._raiz()
        return [self._conferir(nome, texto, sequencia, raiz) for nome in dominio.ordenar(nomes)]

    def _conferir(self, versao: str, declaracao: str | None, sequencia: int, raiz: str | None) -> VersaoNoProjeto:
        envelope, pacote = self.pasta / versao / NOME_DO_ENVELOPE, self.pasta / versao / NOME_DO_PACOTE
        chave = (str(self.pasta), versao, _assinatura_do_arquivo(envelope), _assinatura_do_arquivo(pacote),
                 hash(declaracao), sequencia, hash(raiz))
        agora = self._agora()
        with _trava:
            guardada = _conferidas.get(chave)
        if guardada is not None and agora - guardada[1] < VALIDADE_DA_CONFERENCIA:
            return guardada[0]
        resultado = self._conferir_agora(versao, envelope, pacote, declaracao, sequencia, raiz, agora)
        with _trava:
            _conferidas[chave] = (resultado, agora)
        return resultado

    @staticmethod
    def _conferir_agora(versao: str, envelope: Path, pacote: Path, declaracao: str | None, sequencia: int,
                        raiz: str | None, agora: datetime) -> VersaoNoProjeto:
        if not envelope.is_file() or not pacote.is_file():
            return VersaoNoProjeto(versao, dominio.PASTA_INCOMPLETA, f"falta {NOME_DO_ENVELOPE} ou {NOME_DO_PACOTE}")
        if raiz is None:
            return VersaoNoProjeto(versao, confianca.Recusa.RAIZ_INVALIDA.value, "a raiz ainda não foi criada")
        if declaracao is None:
            return VersaoNoProjeto(versao, dominio.SEM_DECLARACAO, "nenhuma declaração de chaves recebida")
        try:
            documento = confianca.ler_json(envelope.read_bytes())
            verificado = confianca.verificar_publicacao(documento, pacote, declaracao=declaracao, raiz=raiz, agora=agora,
                                                        sequencia_vista=sequencia)
        except confianca.PublicacaoRecusada as exc:
            return VersaoNoProjeto(versao, exc.codigo.value, exc.detalhe)
        except OSError as exc:
            return VersaoNoProjeto(versao, dominio.PASTA_INCOMPLETA, str(exc))
        if (verificado.tipo, verificado.chave, verificado.versao) != ("agent", dominio.CHAVE, versao):
            return VersaoNoProjeto(versao, dominio.OUTRA_VERSAO,
                                   f"o manifesto é de {verificado.tipo} {verificado.chave} {verificado.versao}")
        manifesto = verificado.manifesto
        return VersaoNoProjeto(versao, versao_minima=verificado.versao_minima, publicado_em=manifesto.get("publicado_em"),
                               commit=manifesto.get("commit"), tamanho=verificado.pacote_tamanho,
                               assinado_por=verificado.assinado_por)

    def abrir(self, versao: str) -> tuple[bytes, Path]:
        """O envelope e o pacote de uma versão válida do projeto (o Agent confere tudo de novo)."""
        encontrada = next((v for v in self.no_projeto() if v.versao == versao), None)
        if encontrada is None or not encontrada.valida:
            raise VersaoNaoEncontrada(versao)
        return (self.pasta / versao / NOME_DO_ENVELOPE).read_bytes(), self.pasta / versao / NOME_DO_PACOTE

    # -- anéis -----------------------------------------------------------------------------------
    def sincronizar(self) -> tuple[list[VersaoNoProjeto], dict[str, AndamentoDaVersao]]:
        """Confere o projeto e põe no piloto cada versão válida que o Portal ainda não tinha visto."""
        versoes = self.no_projeto()
        andamentos = self.repo.andamentos()
        for versao in versoes:
            if versao.valida and versao.versao not in andamentos:
                andamentos[versao.versao] = self.repo.registrar(versao.versao, self._agora())
                self._auditar("agent.versao.no_piloto", "system", None, versao.versao,
                              {"commit": versao.commit, "assinado_por": versao.assinado_por})
        return versoes, andamentos

    def alvos(self) -> dict[str, str | None]:
        """``{piloto, estavel, piso}``: a versão de cada anel e o piso do estado desejado."""
        versoes, andamentos = self.sincronizar()
        alvos: dict[str, str | None] = dominio.alvos([v.versao for v in versoes if v.valida], andamentos)
        alvos["piso"] = dominio.piso(versoes)
        return alvos

    def promover_vencidas(self) -> list[str]:
        """Promove sozinho o que passou 24 h no piloto, sem pausa, com pelo menos uma máquina nele (D16)."""
        versoes, andamentos = self.sincronizar()
        validas = {v.versao for v in versoes if v.valida}
        nelas = self.repo.maquinas_por_versao()
        promovidas = []
        for versao, andamento in andamentos.items():
            if versao in validas and dominio.pronta_para_promover(andamento, self._agora(), nelas.get(versao, 0)):
                if self.repo.promover(versao, self._agora(), None):
                    self._auditar("agent.versao.promovida", "system", None, versao, {"automatica": True})
                    promovidas.append(versao)
        return promovidas

    def promover(self, versao: str, por: str) -> None:
        """Promover à mão também tira da pausa: é decidir que a versão está boa."""
        self._exigir_valida(versao)
        if self.repo.promover(versao, self._agora(), por):
            self._auditar("agent.versao.promovida", "user", por, versao, {"automatica": False})

    def pausar(self, versao: str, por: str | None, motivo: str, *, ator: str = "user") -> bool:
        """``False`` se a versão já estava pausada (o primeiro motivo fica) ou o Portal não a conhece."""
        if not self.repo.pausar(versao, self._agora(), por, motivo[:1000]):
            return False
        self._auditar("agent.versao.pausada", ator, por, versao, {"motivo": motivo[:300]})
        return True

    def retomar(self, versao: str, por: str) -> None:
        """Volta ao piloto; as 24 h recomeçam."""
        self._exigir_valida(versao)
        if self.repo.retomar(versao, self._agora()):
            self._auditar("agent.versao.retomada", "user", por, versao, {})

    def _exigir_valida(self, versao: str) -> None:
        versoes, andamentos = self.sincronizar()
        if not any(v.versao == versao and v.valida for v in versoes) or versao not in andamentos:
            raise VersaoNaoEncontrada(versao)

    def _auditar(self, acao: str, ator: str, por: str | None, versao: str, dados: dict[str, Any]) -> None:
        if self.auditoria is None:
            return
        self.auditoria.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type=ator, actor_id=por, action=acao,
                                         resource_type="agent_versao", resource_id=versao,
                                         metadata={k: v for k, v in dados.items() if v is not None},
                                         occurred_at=self._agora()))

    # -- a tela ----------------------------------------------------------------------------------
    def visao(self, estados: dict[str, Any], maquinas: list[Any]) -> dict[str, Any]:
        """Versões, alvos dos anéis e cada máquina (atual, desejada e andamento)."""
        versoes, andamentos = self.sincronizar()
        alvos = dominio.alvos([v.versao for v in versoes if v.valida], andamentos)
        nelas = self.repo.maquinas_por_versao()
        lista = []
        for versao in versoes:
            andamento = andamentos.get(versao.versao)
            situacao = dominio.RECUSADA if not versao.valida else (andamento.situacao if andamento else dominio.NO_PILOTO)
            promocao = None
            if andamento and versao.valida and andamento.situacao == dominio.NO_PILOTO:
                promocao = _iso(andamento.piloto_desde + dominio.PROMOVER_DEPOIS)
            lista.append({
                "versao": versao.versao, "situacao": situacao, "recusa": versao.recusa, "detalhe": versao.detalhe,
                "publicado_em": versao.publicado_em, "commit": versao.commit, "tamanho": versao.tamanho,
                "versao_minima": versao.versao_minima, "maquinas": nelas.get(versao.versao, 0),
                "piloto_desde": _iso(andamento.piloto_desde) if andamento else None,
                "promovida_em": _iso(andamento.promovida_em) if andamento else None,
                "promovida_por": andamento.promovida_por if andamento else None,
                "promocao_automatica_em": promocao,
                "pausada_em": _iso(andamento.pausada_em) if andamento else None,
                "motivo_da_pausa": andamento.motivo_da_pausa if andamento else None,
            })
        por_maquina = []
        for maquina in maquinas:
            estado = estados.get(maquina.id)
            item = dominio.item_do_agent(estado.andamento if estado else None)
            por_maquina.append({
                "maquina_id": maquina.id, "nome": maquina.nome, "anel": maquina.anel, "tem_agent": maquina.agent_id is not None,
                "atual": maquina.versao_atual, "desejada": (estado.documento.get("agent") or {}).get("version") if estado else None,
                "revisao": estado.revisao if estado else None, "revisao_aplicada": estado.revisao_aplicada if estado else None,
                "andamento": item, "andamento_em": _iso(estado.andamento_em) if estado else None,
            })
        return {"versoes": lista, "aneis": alvos, "piso": dominio.piso(versoes), "maquinas": por_maquina,
                "promover_depois_horas": int(dominio.PROMOVER_DEPOIS.total_seconds() // 3600)}


class EstadoDesejadoDasMaquinas:
    def __init__(self, repo: Any, versoes: VersoesDoAgent, comandos: Any,
                 agora: Callable[[], datetime] = lambda: datetime.now(UTC),
                 auto_teste: Callable[[str, str], Any] | None = None,
                 conteudo: Callable[[str], tuple[list[dict[str, Any]], list[dict[str, str]]]] = lambda _: ([], [])) -> None:
        self.repo = repo
        self.versoes = versoes
        self.comandos = comandos
        self._agora = agora
        # O eco (a automação de certificação) na máquina que entrou em observação com uma versão nova (plano, 9.2).
        self.auto_teste = auto_teste
        self.conteudo = conteudo
        self.agents_avisar: set[str] = set()

    def atualizar(self, machine_id: str | None = None, alvos: dict[str, str | None] | None = None, *,
                  forcar: bool = False) -> int:
        """Recalcula o estado desejado de uma máquina (ou de todas). Devolve quantas revisões novas saíram.
        ``forcar`` (a distribuição admitiu uma versão na máquina): revisão nova mesmo com o documento igual, para a
        máquina aplicar de novo (tentar de novo depois de falhou ou não atende)."""
        alvos = alvos if alvos is not None else self.versoes.alvos()
        novas = 0
        for maquina in self.repo.maquinas(machine_id):
            atual = self.repo.estado(maquina.id, travar=True)
            alvo = alvos.get(maquina.anel)
            automacoes, runtimes = self.conteudo(maquina.id) if maquina.agent_id is not None else ([], [])
            if alvo is None and atual is None and not automacoes:
                continue  # nenhuma versão no anel e nada pedido antes: o Portal não manda estado desejado
            anterior = (atual.documento.get("agent") or {}).get("version") if atual else None
            desejada = dominio.versao_desejada(alvo, maquina.versao_atual or anterior)
            if desejada is None:
                continue
            documento = dominio.documento_do_estado_desejado(
                machine_id=maquina.id, tipo=maquina.tipo, anel=maquina.anel, versao=desejada,
                minimo=alvos.get("piso") or dominio.PISO_INICIAL, horario=maquina.horario_da_pessoa,
                simultaneas=simultaneas_de(maquina.capacidade), automacoes=automacoes, runtimes=runtimes)
            if atual is not None and atual.documento == documento and not forcar:
                continue
            revisao = (atual.revisao if atual else 0) + 1
            self.repo.gravar_estado(maquina.id, revisao, documento, self._agora())
            novas += 1
            if maquina.agent_id is not None:
                self._enviar(maquina.agent_id, revisao, documento, self._agora())
        return novas

    def _enviar(self, agent_id: str, revisao: int, documento: dict[str, Any], emitido_em: datetime) -> None:
        payload = {**documento, "revision": revisao, "issued_at": _iso(emitido_em.replace(microsecond=0))}
        self.comandos.create(agent_id, COMANDO, payload, supersede_pending=True)
        self.agents_avisar.add(agent_id)

    def na_conexao(self, agent_id: str, revisao_aplicada: Any) -> str | None:
        """O Agent conectou: estado desejado em dia e reenviado se ele ainda não aplicou. Devolve a versão desejada."""
        machine_id = self.repo.maquina_do_agent(agent_id)
        if machine_id is None:
            return None
        self.atualizar(machine_id)
        estado = self.repo.estado(machine_id)
        if estado is None:
            return None
        aplicada = revisao_aplicada if isinstance(revisao_aplicada, int) and not isinstance(revisao_aplicada, bool) else 0
        if aplicada < estado.revisao and agent_id not in self.agents_avisar:
            self._enviar(agent_id, estado.revisao, estado.documento, estado.emitido_em)
        return (estado.documento.get("agent") or {}).get("version")

    def receber_andamento(self, agent_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """``agent.desired_state.status``: guarda; se a máquina voltou para a anterior, pausa aquela versão. Se acabou
        de entrar em observação com uma versão nova, pede o eco nela (o auto-teste: falhou, o vigia volta)."""
        machine_id = self.repo.maquina_do_agent(agent_id)
        if machine_id is None:
            return {"guardado": False}
        gravado = self.repo.estados().get(machine_id)
        antes = dominio.item_do_agent(gravado.andamento if gravado is not None else None)
        self.repo.gravar_andamento(machine_id, payload, int(payload.get("revision_applied") or 0), self._agora())
        item = dominio.item_do_agent(payload)
        auto_teste = None
        # Só a máquina que recebeu estado desejado do Portal (é aí que há versão nova em observação e andamento guardado).
        if (self.auto_teste is not None and gravado is not None and item and item.get("state") == dominio.EM_OBSERVACAO
                and isinstance(item.get("version"), str)
                and not (antes and antes.get("state") == dominio.EM_OBSERVACAO and antes.get("version") == item["version"])):
            auto_teste = self.auto_teste(machine_id, item["version"])
        pausou = False
        if item and item.get("state") == dominio.VOLTOU_PARA_ANTERIOR and isinstance(item.get("version"), str):
            nome = next((m.nome for m in self.repo.maquinas(machine_id)), machine_id)
            motivo = f"{nome} voltou para a versão anterior ({item.get('error_code') or 'sem código'})"
            pausou = self.versoes.pausar(item["version"], f"agent:{agent_id}", motivo, ator="agent")
            if pausou:
                self.atualizar()
        return {"guardado": True, "pausou": pausou, **({"auto_teste": auto_teste} if auto_teste is not None else {})}
