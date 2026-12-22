"""Espera por uma pessoa na máquina (ADR-094): o aviso, quem recebe e o print no e-mail."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from modules.telemetry.application.use_cases.notificacoes import EnviarAvisos
from modules.telemetry.domain.notificacoes import ATENCAO, Pessoa, pessoa_agora
from modules.telemetry.tests.test_detectar_notificacoes import AGORA, Avisos, Leitor, _detectar, _fila


def _espera(**extra):
    return {"id": "att_1:7", "execucao_id": "exe_1", "automation_id": 3, "automacao": "DET", "maquina": "MAQ10",
            "motivo": "CAPTCHA no gov.br", "orientacao": "Resolva o desafio no Chrome.", "prazo_s": 600, "item": "123",
            "item_rotulo": None, "desde": AGORA - timedelta(seconds=5), "solicitante_id": 9, **extra}


class LeitorComEspera(Leitor):
    def __init__(self, esperas) -> None:
        super().__init__()
        self._e = esperas

    def esperas_por_pessoa(self):
        return self._e


class AvisosComSolicitante(Avisos):
    def __init__(self, pessoas, solicitante=None) -> None:
        super().__init__(pessoas)
        self._sol = solicitante

    def pessoa(self, user_id):
        return (self._sol, f"usuario-{user_id}") if self._sol and self._sol.user_id == user_id else None


def test_texto_diz_onde_o_que_fazer_e_o_prazo() -> None:
    o = pessoa_agora("att_1:7", "exe_1", 3, "DET", "MAQ10", "CAPTCHA no gov.br", "Resolva o desafio no Chrome.", 600,
                     "123", AGORA, 9)
    assert o.chave == "pessoa:att_1:7" and o.tipos == frozenset({ATENCAO}) and o.link == "/pendencias"
    assert o.titulo == "DET: precisa de você agora" and o.sempre_para == 9
    assert o.texto == ("CAPTCHA no gov.br na máquina MAQ10 (item 123). Resolva o desafio no Chrome. "
                       "Se ninguém resolver em 10 min, a execução é encerrada.")


def test_quem_ligou_atencao_e_quem_pediu_recebem_uma_vez_cada() -> None:
    ligou = Pessoa(1, "ana@x.invalid", False, frozenset({ATENCAO}))
    pediu = Pessoa(9, "bia@x.invalid", False, frozenset())
    avisos = AvisosComSolicitante([ligou], pediu)
    ver, _ = _fila()
    assert _detectar(LeitorComEspera([_espera()]), avisos, ver).execute() == {"ocorrencias": 1, "avisos": 2}
    assert avisos.gravadas == [("pessoa:att_1:7", [(1, "ana@x.invalid"), (9, "bia@x.invalid")])]


def test_quem_pediu_e_ja_recebe_pelo_tipo_nao_repete() -> None:
    pediu = Pessoa(9, "bia@x.invalid", False, frozenset({ATENCAO}))
    avisos = AvisosComSolicitante([pediu], pediu)
    ver, _ = _fila()
    _detectar(LeitorComEspera([_espera()]), avisos, ver).execute()
    assert avisos.gravadas == [("pessoa:att_1:7", [(9, "bia@x.invalid")])]


def test_quem_pediu_sem_ver_a_automacao_nao_recebe() -> None:
    avisos = AvisosComSolicitante([], Pessoa(9, "bia@x.invalid", False, frozenset()))
    ver, _ = _fila()
    _detectar(LeitorComEspera([_espera()]), avisos, ver, pode=lambda u, a: False).execute()
    assert avisos.gravadas == [("pessoa:att_1:7", [])]


class _Carteiro:
    def __init__(self) -> None:
        self.enviados: list[tuple[str, list]] = []

    def enviar(self, para, assunto, texto, anexos=()):
        self.enviados.append((para, list(anexos)))


class _Lista:
    def __init__(self, linhas) -> None:
        self.linhas = linhas

    def pendentes(self, limite):
        return self.linhas


class _Tx:
    def commit(self):
        pass


def _linha(email: str, chave: str):
    return (SimpleNamespace(email=email, created_at=AGORA, email_status="pendente", tentativas=0, ultimo_erro=None,
                            enviado_em=None),
            SimpleNamespace(id=f"ntf_{chave}", chave=chave, titulo="t", texto="x", link="/pendencias"))


def test_print_vai_no_email_da_espera_e_e_lido_uma_vez_por_ocorrencia() -> None:
    lidos: list[str] = []

    def anexos(o):
        lidos.append(o.chave)
        return [("tela.png", "image/png", b"png")] if o.chave.startswith("pessoa:") else []

    carteiro = _Carteiro()
    linhas = [_linha("a@x.invalid", "pessoa:att_1:7"), _linha("b@x.invalid", "pessoa:att_1:7"), _linha("c@x.invalid", "fim:e")]
    EnviarAvisos(_Lista(linhas), carteiro, _Tx(), "https://p", agora=lambda: AGORA, anexos=anexos).execute()
    assert carteiro.enviados == [("a@x.invalid", [("tela.png", "image/png", b"png")]),
                                 ("b@x.invalid", [("tela.png", "image/png", b"png")]), ("c@x.invalid", [])]
    assert lidos == ["pessoa:att_1:7", "fim:e"]


def test_espera_avisa_uma_vez_so() -> None:
    avisos = AvisosComSolicitante([Pessoa(1, "ana@x.invalid", False, frozenset({ATENCAO}))])
    ver, _f = _fila()
    leitor = LeitorComEspera([_espera()])
    _detectar(leitor, avisos, ver).execute()
    _detectar(leitor, avisos, ver).execute()
    assert len(avisos.gravadas) == 1
