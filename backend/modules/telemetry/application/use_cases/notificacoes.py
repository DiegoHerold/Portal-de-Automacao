"""Casos de uso das notificações (ADR-095): detectar ocorrências e enviar os e-mails.

Detectar é idempotente: a chave da ocorrência é única e o aviso é um por endereço. Toda
ocorrência é gravada, mesmo sem destinatário: assim quem liga um aviso depois não recebe
uma enxurrada do que já passou. O e-mail só sai para quem escolheu o canal e só se o envio
do Portal estiver ligado.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from modules.telemetry.domain.notificacoes import (
    DISTRIBUICAO,
    FILA_SEM_PROCESSAMENTO,
    JANELA_DE_DETECCAO,
    MAQUINA_INDISPONIVEL,
    Destino,
    Ocorrencia,
    Pessoa,
    cancelamento_sem_resposta,
    destinatarios,
    fila_sem_processamento,
    fim_de_execucao,
    intervencao_por_motivo,
    maquina_indisponivel,
    pessoa_agora,
    resultado_da_distribuicao,
)

# E-mail que não saiu em 6 h não sai mais: aviso velho confunde mais do que ajuda.
VALIDADE_DO_ENVIO = timedelta(hours=6)
TENTATIVAS_DE_ENVIO = 5

# Motivos da fila que não são "só esperar a vez": a execução não tem como começar sem alguém agir.
MOTIVOS_ANORMAIS = frozenset({"maquina_sem_sinal", "sessao_bloqueada", "sem_maquina_compativel", "job_perdido_na_maquina",
                              "nenhuma_maquina_habilitada", "versao_nao_pronta", "entrega_nao_passou", "prazo_na_fila",
                              "versao_sem_assinatura"})
MOTIVOS_DE_VEZ = frozenset({"maquina_ocupada", "aguardando_job_sem_previsao"})


class ErroDeEnvio(RuntimeError):
    """Falha ao enviar. ``temporario``: rede, 429 ou 5xx (vale tentar de novo)."""

    def __init__(self, mensagem: str = "", temporario: bool = False) -> None:
        super().__init__(mensagem)
        self.temporario = temporario


def _agora() -> datetime:
    return datetime.now(UTC)


def parados_na_fila(visao: dict[str, Any]) -> list[datetime]:
    """Quando entrou na fila cada execução esperando por motivo anormal. A que espera a vez (máquina ocupada, outro
    job na frente) não conta: fila cheia não é fila parada."""
    saida = []
    for job in visao.get("jobs") or []:
        codigos = {str((m or {}).get("codigo") or "") for m in job.get("motivos") or [] if isinstance(m, dict)}
        codigos |= {str(m) for m in job.get("motivos") or [] if isinstance(m, str)}
        if codigos & MOTIVOS_ANORMAIS and not codigos & MOTIVOS_DE_VEZ and job.get("enfileirado_em"):
            saida.append(datetime.fromisoformat(job["enfileirado_em"]))
    return saida


class DetectarOcorrencias:
    """Detecta o que aconteceu e grava um aviso por pessoa que escolheu receber. Idempotente: a chave da ocorrência
    é única. Toda ocorrência é gravada, mesmo sem destinatário: quem liga um aviso depois não recebe o que já passou.

    ``pode(usuario, acao, automation_id)``: a permissão de agora (``ver`` a automação ou ``distribuir`` versões)."""

    def __init__(self, leitor: Any, avisos: Any, ver_fila: Callable[[datetime], dict[str, Any]],
                 pode: Callable[[Any, str, int], bool], transaction: Any, agora: Callable[[], datetime] = _agora,
                 ao_registrar: Callable[[list[int]], None] | None = None) -> None:
        self.leitor = leitor
        self.avisos = avisos
        self.ver_fila = ver_fila
        self.pode = pode
        self.transaction = transaction
        self.agora = agora
        self.ao_registrar = ao_registrar  # avisa o sininho de quem recebeu (tempo real)

    def ocorrencias(self, agora: datetime, pessoas: list[Pessoa]) -> list[Ocorrencia]:
        desde = agora - JANELA_DE_DETECCAO
        saida: list[Ocorrencia] = []
        for t in self.leitor.terminadas(desde):
            o = fim_de_execucao(t["execution_id"], t["situacao"], t["automation_id"], t["automacao"], t["quando"],
                                t["falha"], t.get("solicitante"), t.get("itens"))
            if o is not None:
                saida.append(o)
        atencoes = self.leitor.atencoes(desde)
        responsaveis = self.leitor.responsaveis(list({a["execution_id"] for a in atencoes})) if atencoes else {}
        grupos: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for a in atencoes:
            grupos.setdefault((a["execution_id"], (a["motivo"] or "").strip().lower()), []).append(a)
        for (execucao, _), lista in grupos.items():
            primeira = lista[0]
            itens = list(dict.fromkeys(str(a["item"]) for a in lista if a["item"]))
            saida.append(intervencao_por_motivo(execucao, primeira["motivo"], itens, primeira["automation_id"],
                                                primeira["automacao"], primeira["quando"], primeira.get("solicitante"),
                                                responsaveis.get(execucao, frozenset())))
        for e in self.leitor.esperas_por_pessoa():
            saida.append(pessoa_agora(e["id"], e["execucao_id"], e["automation_id"], e["automacao"], e["motivo"],
                                      e["orientacao"], e["prazo_s"], e.get("item_rotulo") or e["item"], e["desde"],
                                      e.get("solicitante_id")))
        for c in self.leitor.comunicacao(agora):
            if c["tipo"] == "cancelamento_sem_resposta":
                saida.append(cancelamento_sem_resposta(c["execution_id"], c["attempt_id"], c["automation_id"],
                                                       c["automacao"], c["recebido"], c["desde"], c.get("solicitante")))
        if any(p.distribui and p.escolhas.get(DISTRIBUICAO, None) and p.escolhas[DISTRIBUICAO].recebe for p in pessoas):
            for d in self.leitor.distribuicoes_terminadas(desde):
                o = resultado_da_distribuicao(d["id"], d["situacao"], d["automation_id"], d["automacao"], d["versao"],
                                              d["prontas"], d["falhas"], d["quando"], d["criada_por"])
                if o is not None:
                    saida.append(o)
        gestores = [p for p in pessoas if p.gestor]
        querem = lambda evento: any(p.escolhas.get(evento) is not None and p.escolhas[evento].recebe  # noqa: E731
                                    for p in gestores)
        if querem(MAQUINA_INDISPONIVEL):
            sinais = self.leitor.ultimos_sinais()
            for m in self.leitor.maquinas_monitoradas():
                o = maquina_indisponivel(m["id"], m["nome"] or m["id"], sinais.get(m["id"]), m["online"], agora)
                if o is not None:
                    saida.append(o)
        if querem(FILA_SEM_PROCESSAMENTO):
            o = fila_sem_processamento(parados_na_fila(self.ver_fila(agora)), agora)
            if o is not None:
                saida.append(o)
        unicas: dict[str, Ocorrencia] = {}
        for o in saida:
            unicas.setdefault(o.chave, o)
        return list(unicas.values())

    def execute(self) -> dict[str, int]:
        agora = self.agora()
        com_usuario = self.avisos.pessoas()
        pessoas = [p for p, _ in com_usuario]
        usuarios = {p.user_id: u for p, u in com_usuario}
        ocorrencias = self.ocorrencias(agora, pessoas)
        ja = self.avisos.registradas([o.chave for o in ocorrencias])
        cache: dict[tuple[int, str, int], bool] = {}

        def pode(pessoa: Pessoa, acao: str, automation_id: int) -> bool:
            chave = (pessoa.user_id, acao, automation_id)
            if chave not in cache:
                cache[chave] = self.pode(usuarios[pessoa.user_id], acao, automation_id)
            return cache[chave]

        novas = avisos = 0
        tocados: set[int] = set()
        for o in ocorrencias:
            if o.chave in ja:
                continue
            para: list[Destino] = destinatarios(o, pessoas, pode)
            if self.avisos.registrar(o, para):
                novas += 1
                avisos += len(para)
                tocados |= {d.user_id for d in para if d.portal}
        self.transaction.commit()
        if tocados and self.ao_registrar is not None:
            self.ao_registrar(sorted(tocados))
        return {"ocorrencias": novas, "avisos": avisos}


def corpo_do_email(titulo: str, texto: str, link: str | None, portal_url: str) -> str:
    linhas = [titulo, "", texto]
    if link:
        linhas += ["", f"Abrir no portal: {portal_url.rstrip('/')}{link}"]
    linhas += ["", "--", "Portal de Automações Biason. Para mudar o que recebe: Configurações > Notificações."]
    return "\n".join(linhas)


class EnviarAvisos:
    def __init__(self, avisos: Any, carteiro: Any | None, transaction: Any, portal_url: str,
                 agora: Callable[[], datetime] = _agora, anexos: Callable[[Any], list[tuple[str, str, bytes]]] | None = None
                 ) -> None:
        self.anexos = anexos  # (ocorrência) -> [(nome, tipo, conteúdo)]: o print da espera por uma pessoa (ADR-094)
        self.avisos = avisos
        self.carteiro = carteiro
        self.transaction = transaction
        self.portal_url = portal_url
        self.agora = agora

    def execute(self, limite: int = 50) -> dict[str, int]:
        if self.carteiro is None:
            return {"ligado": 0}
        agora = self.agora()
        contagem = {"ligado": 1, "enviados": 0, "expirados": 0, "falhas": 0}
        anexos_por_ocorrencia: dict[str, list[tuple[str, str, bytes]]] = {}
        for aviso, ocorrencia in self.avisos.pendentes(limite):
            if not aviso.email:
                aviso.email_status = "desligado"
                continue
            if agora - aviso.created_at > VALIDADE_DO_ENVIO:
                aviso.email_status = "expirado"
                contagem["expirados"] += 1
                continue
            qual = str(getattr(ocorrencia, "id", "") or getattr(ocorrencia, "chave", ""))
            if qual not in anexos_por_ocorrencia:
                anexos_por_ocorrencia[qual] = self.anexos(ocorrencia) if self.anexos is not None else []
            extra = {"anexos": anexos_por_ocorrencia[qual]} if anexos_por_ocorrencia[qual] else {}
            try:
                self.carteiro.enviar(aviso.email, ocorrencia.titulo,
                                     corpo_do_email(ocorrencia.titulo, ocorrencia.texto, ocorrencia.link, self.portal_url),
                                     **extra)
            except ErroDeEnvio as exc:
                aviso.tentativas += 1
                aviso.ultimo_erro = str(exc)[:500]
                if aviso.tentativas >= TENTATIVAS_DE_ENVIO:
                    aviso.email_status = "falhou"
                contagem["falhas"] += 1
                continue
            aviso.email_status = "enviado"
            aviso.enviado_em = agora
            contagem["enviados"] += 1
        self.transaction.commit()
        return contagem
