"""Detectar ocorrências (ADR-095): quem recebe pela escolha de cada um, nada repetido, fila só ocupada não avisa."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from modules.telemetry.application.use_cases.notificacoes import DetectarOcorrencias, parados_na_fila
from modules.telemetry.domain.notificacoes import (
    MINHAS,
    NENHUMA,
    RECEBER,
    SELECIONADAS,
    TODAS,
    Destino,
    Escolha,
    Pessoa,
    escolhas_de,
)

AGORA = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)


def pessoa(uid: int, email: str | None = None, gestor: bool = False, distribui: bool = False, **escolhas: Escolha) -> Pessoa:
    """Pessoa com o padrão do perfil e as escolhas dadas por cima."""
    base = escolhas_de(None, gestor, distribui)
    base.update(escolhas)
    return Pessoa(uid, email or f"p{uid}@x.invalid", gestor, distribui, base)


class Leitor:
    def __init__(self, terminadas=(), atencoes=(), sinais=None, maquinas=(), esperas=(), distribuicoes=(),
                 responsaveis=None) -> None:
        self._t, self._a, self._s = list(terminadas), list(atencoes), sinais or {}
        self._m, self._e, self._d, self._r = list(maquinas), list(esperas), list(distribuicoes), responsaveis or {}
        self.desde: list[datetime] = []
        self.sinais_lidos = 0

    def terminadas(self, desde):
        self.desde.append(desde)
        return self._t

    def atencoes(self, desde):
        self.desde.append(desde)
        return self._a

    def responsaveis(self, ids):
        return {k: v for k, v in self._r.items() if k in ids}

    def esperas_por_pessoa(self):
        return self._e

    def comunicacao(self, agora):
        return []

    def distribuicoes_terminadas(self, desde):
        return self._d

    def ultimos_sinais(self):
        self.sinais_lidos += 1
        return self._s

    def maquinas_monitoradas(self):
        return self._m


class Avisos:
    def __init__(self, pessoas, ja=()) -> None:
        self._p = pessoas
        self.ja = set(ja)
        self.gravadas: list[tuple[str, list]] = []

    def pessoas(self):
        return [(p, f"usuario-{p.user_id}") for p in self._p]

    def registradas(self, chaves):
        return {c for c in chaves if c in self.ja}

    def registrar(self, o, para):
        if o.chave in self.ja:
            return False
        self.ja.add(o.chave)
        self.gravadas.append((o.chave, para))
        return True


class Tx:
    vezes = 0

    def commit(self):
        self.vezes += 1


def _fila(jobs=()):
    chamadas: list[datetime] = []

    def ver(agora):
        chamadas.append(agora)
        return {"maquinas": [], "jobs": list(jobs)}

    return ver, chamadas


def _detectar(leitor, avisos, ver_fila, pode=lambda u, acao, a: True, ao_registrar=None):
    return DetectarOcorrencias(leitor, avisos, ver_fila, pode, Tx(), agora=lambda: AGORA, ao_registrar=ao_registrar)


def _fim(eid: str, situacao: str = "succeeded", solicitante: int | None = 1, automation_id: int = 7, **extra):
    return {"execution_id": eid, "situacao": situacao, "automation_id": automation_id, "automacao": "Folha",
            "quando": AGORA, "falha": None, "solicitante": solicitante, "itens": {}, **extra}


def test_padrao_recebe_so_as_proprias_execucoes_e_so_no_portal() -> None:
    avisos = Avisos([pessoa(1), pessoa(2)])
    r = _detectar(Leitor(terminadas=[_fim("e1", solicitante=1)]), avisos, _fila()[0]).execute()
    assert r == {"ocorrencias": 1, "avisos": 1}
    assert avisos.gravadas == [("fim:e1", [Destino(1, True, None)])]


def test_tudo_desligado_nao_recebe_nada() -> None:
    desligado = Escolha(NENHUMA)
    avisos = Avisos([pessoa(1, intervencao=desligado, concluida=desligado, falha=desligado)])
    leitor = Leitor(terminadas=[_fim("e1"), _fim("e2", "failed")],
                    atencoes=[{"execution_id": "e3", "item": "5081", "motivo": "x", "automation_id": 7,
                               "automacao": "Folha", "quando": AGORA, "solicitante": 1}])
    assert _detectar(leitor, avisos, _fila()[0]).execute() == {"ocorrencias": 3, "avisos": 0}


def test_administrador_nao_recebe_de_terceiros_so_por_ser_administrador() -> None:
    admin = pessoa(5, gestor=True)
    avisos = Avisos([admin])
    _detectar(Leitor(terminadas=[_fim("e1", "failed", solicitante=1)]), avisos, _fila()[0]).execute()
    assert avisos.gravadas == [("fim:e1", [])]


def test_dois_administradores_com_escolhas_diferentes() -> None:
    ti = pessoa(5, gestor=True, falha=Escolha(NENHUMA), maquina_indisponivel=Escolha(RECEBER))
    gerente = pessoa(6, gestor=True, falha=Escolha(TODAS, portal=True, email=True))
    sinal = AGORA - timedelta(minutes=2)
    leitor = Leitor(terminadas=[_fim("e1", "failed", solicitante=1)], sinais={"m1": sinal},
                    maquinas=[{"id": "m1", "nome": "MAQ10", "online": False}])
    avisos = Avisos([ti, gerente])
    _detectar(leitor, avisos, _fila()[0]).execute()
    assert avisos.gravadas == [("fim:e1", [Destino(6, True, "p6@x.invalid")]),
                               (f"offline:m1:{sinal.isoformat()}", [Destino(5, True, None)])]


def test_gestor_recebe_so_das_automacoes_selecionadas() -> None:
    gestor = pessoa(6, gestor=True, falha=Escolha(SELECIONADAS, automacoes=frozenset({7})))
    avisos = Avisos([gestor])
    _detectar(Leitor(terminadas=[_fim("e1", "failed", automation_id=7), _fim("e2", "failed", automation_id=8)]),
              avisos, _fila()[0]).execute()
    assert avisos.gravadas == [("fim:e1", [Destino(6, True, None)]), ("fim:e2", [])]


def test_sem_permissao_nao_recebe_mesmo_pedindo_todas() -> None:
    avisos = Avisos([pessoa(1, concluida=Escolha(TODAS))])
    _detectar(Leitor(terminadas=[_fim("e1", solicitante=2)]), avisos, _fila()[0],
              pode=lambda u, acao, a: False).execute()
    assert avisos.gravadas == [("fim:e1", [])]


def test_canal_do_portal_desligado_vai_so_por_email_e_os_dois_desligados_nada() -> None:
    so_email = pessoa(1, concluida=Escolha(MINHAS, portal=False, email=True))
    nenhum = pessoa(2, concluida=Escolha(MINHAS, portal=False, email=False))
    avisos = Avisos([so_email, nenhum])
    _detectar(Leitor(terminadas=[_fim("e1", solicitante=1), _fim("e2", solicitante=2)]), avisos, _fila()[0]).execute()
    assert avisos.gravadas == [("fim:e1", [Destino(1, False, "p1@x.invalid")]), ("fim:e2", [])]


def test_falha_nao_gera_tambem_conclusao_e_cancelada_por_pessoa_nao_avisa() -> None:
    avisos = Avisos([pessoa(1)])
    _detectar(Leitor(terminadas=[_fim("e1", "partially_succeeded", itens={"erro": 15, "ok": 285, "total": 300}),
                                 _fim("e2", "cancelled", falha="Cancelada por Ana")]), avisos, _fila()[0]).execute()
    assert [c for c, _ in avisos.gravadas] == ["fim:e1"]


def test_atencoes_pelo_mesmo_motivo_viram_um_aviso_e_motivos_diferentes_ficam_separados() -> None:
    base = {"execution_id": "e2", "automation_id": 7, "automacao": "Folha", "quando": AGORA, "solicitante": 1}
    leitor = Leitor(atencoes=[{**base, "item": "a", "motivo": "Documento não encontrado"},
                              {**base, "item": "b", "motivo": "documento não encontrado"},
                              {**base, "item": "c", "motivo": "Senha expirada"}])
    avisos = Avisos([pessoa(1)])
    assert _detectar(leitor, avisos, _fila()[0]).execute() == {"ocorrencias": 2, "avisos": 2}


def test_pendencia_atribuida_chega_a_quem_foi_apontado() -> None:
    leitor = Leitor(atencoes=[{"execution_id": "e2", "item": "a", "motivo": "x", "automation_id": 7,
                               "automacao": "Folha", "quando": AGORA, "solicitante": None}],
                    responsaveis={"e2": frozenset({3})})
    avisos = Avisos([pessoa(1), pessoa(3)])
    _detectar(leitor, avisos, _fila()[0]).execute()
    assert avisos.gravadas[0][1] == [Destino(3, True, None)]


def test_ja_registrada_nao_volta() -> None:
    avisos = Avisos([pessoa(1)], ja={"fim:e1"})
    assert _detectar(Leitor(terminadas=[_fim("e1")]), avisos, _fila()[0]).execute() == {"ocorrencias": 0, "avisos": 0}


def test_permissao_consultada_uma_vez_por_pessoa_acao_e_automacao() -> None:
    consultas: list[tuple[str, str, int]] = []

    def pode(usuario, acao, automacao):
        consultas.append((usuario, acao, automacao))
        return False

    avisos = Avisos([pessoa(1, concluida=Escolha(TODAS))])
    _detectar(Leitor(terminadas=[_fim(f"e{i}", solicitante=2) for i in range(3)]), avisos, _fila()[0], pode).execute()
    assert consultas == [("usuario-1", "ver", 7)]


def test_maquina_so_le_os_sinais_se_algum_gestor_quer() -> None:
    sinal = AGORA - timedelta(minutes=2)
    leitor = Leitor(sinais={"m1": sinal}, maquinas=[{"id": "m1", "nome": "FOLHA-01", "online": False}])
    assert _detectar(leitor, Avisos([pessoa(1)]), _fila()[0]).execute() == {"ocorrencias": 0, "avisos": 0}
    assert leitor.sinais_lidos == 0


def test_fila_so_ocupada_nao_avisa_e_parada_avisa_uma_vez() -> None:
    hora = (AGORA - timedelta(hours=1)).isoformat()
    ocupada = {"enfileirado_em": hora, "motivos": [{"codigo": "maquina_ocupada"}]}
    sem_sinal = {"enfileirado_em": hora, "motivos": [{"codigo": "maquina_sem_sinal"}]}
    gestor = pessoa(6, gestor=True, fila_sem_processamento=Escolha(RECEBER))
    avisos = Avisos([gestor])
    assert _detectar(Leitor(), avisos, _fila([ocupada])[0]).execute() == {"ocorrencias": 0, "avisos": 0}
    assert _detectar(Leitor(), avisos, _fila([ocupada, sem_sinal])[0]).execute() == {"ocorrencias": 1, "avisos": 1}
    assert _detectar(Leitor(), avisos, _fila([sem_sinal])[0]).execute() == {"ocorrencias": 0, "avisos": 0}


def test_parados_na_fila_respeita_a_tolerancia_pelo_dominio() -> None:
    recente = {"enfileirado_em": (AGORA - timedelta(minutes=3)).isoformat(), "motivos": [{"codigo": "maquina_sem_sinal"}]}
    gestor = pessoa(6, gestor=True, fila_sem_processamento=Escolha(RECEBER))
    assert parados_na_fila({"jobs": [recente]}) != []
    assert _detectar(Leitor(), Avisos([gestor]), _fila([recente])[0]).execute() == {"ocorrencias": 0, "avisos": 0}


def test_distribuicao_consolidada_para_quem_distribuiu() -> None:
    dist = {"id": "dst_1", "situacao": "com_problemas", "automation_id": 7, "automacao": "GOB", "versao": "0.4.3",
            "prontas": 4, "falhas": 1, "quando": AGORA, "criada_por": 5}
    avisos = Avisos([pessoa(5, distribui=True), pessoa(6, distribui=True), pessoa(7)])
    _detectar(Leitor(distribuicoes=[dist]), avisos, _fila()[0]).execute()
    assert avisos.gravadas == [("distribuicao:dst_1:com_problemas:1", [Destino(5, True, None)])]


def test_quem_recebeu_no_portal_tem_o_sininho_avisado() -> None:
    tocados: list[list[int]] = []
    _detectar(Leitor(terminadas=[_fim("e1", solicitante=1)]), Avisos([pessoa(1)]), _fila()[0],
              ao_registrar=tocados.append).execute()
    assert tocados == [[1]]


def test_commit_uma_vez() -> None:
    tx = Tx()
    DetectarOcorrencias(Leitor(), Avisos([]), _fila()[0], lambda u, acao, a: True, tx, agora=lambda: AGORA).execute()
    assert tx.vezes == 1
