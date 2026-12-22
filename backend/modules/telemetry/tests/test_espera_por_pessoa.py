"""Espera por uma pessoa na máquina (ADR-094): o aviso, quem recebe e o print no e-mail."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

from modules.telemetry.application.use_cases.notificacoes import EnviarAvisos
from modules.telemetry.domain.notificacoes import INTERVENCAO, NENHUMA, Destino, Escolha, pessoa_agora
from modules.telemetry.tests.test_detectar_notificacoes import AGORA, Avisos, Leitor, _detectar, _fila, pessoa


def _espera(**extra):
    return {"id": "att_1:7", "execucao_id": "exe_1", "automation_id": 3, "automacao": "DET", "maquina": "MAQ10",
            "motivo": "CAPTCHA no gov.br", "orientacao": "Resolva o desafio no Chrome.", "prazo_s": 600, "item": "123",
            "item_rotulo": None, "desde": AGORA - timedelta(seconds=5), "solicitante_id": 9, **extra}


def test_texto_diz_o_que_fazer_e_o_prazo_sem_nome_de_maquina() -> None:
    o = pessoa_agora("att_1:7", "exe_1", 3, "DET", "CAPTCHA no gov.br", "Resolva o desafio no Chrome.", 600,
                     "123", AGORA, 9)
    assert o.chave == "pessoa:att_1:7" and o.evento == INTERVENCAO and o.link == "/pendencias"
    assert o.titulo == "DET" and o.solicitante == 9
    assert o.texto == ("A execução está aguardando uma pessoa: CAPTCHA no gov.br. Item: 123. "
                       "Resolva o desafio no Chrome. Se ninguém resolver em 10 min, a execução é encerrada.")
    assert "MAQ10" not in o.texto


def test_quem_pediu_recebe_pelo_padrao_e_os_outros_nao() -> None:
    avisos = Avisos([pessoa(1), pessoa(9)])
    ver, _ = _fila()
    assert _detectar(Leitor(esperas=[_espera()]), avisos, ver).execute() == {"ocorrencias": 1, "avisos": 1}
    assert avisos.gravadas == [("pessoa:att_1:7", [Destino(9, True, None)])]


def test_quem_pediu_e_desligou_a_intervencao_nao_recebe() -> None:
    avisos = Avisos([pessoa(9, intervencao=Escolha(NENHUMA))])
    _detectar(Leitor(esperas=[_espera()]), avisos, _fila()[0]).execute()
    assert avisos.gravadas == [("pessoa:att_1:7", [])]


def test_quem_pediu_sem_ver_a_automacao_nao_recebe() -> None:
    avisos = Avisos([pessoa(9)])
    _detectar(Leitor(esperas=[_espera()]), avisos, _fila()[0], pode=lambda u, acao, a: False).execute()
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
    avisos = Avisos([pessoa(9)])
    ver, _f = _fila()
    leitor = Leitor(esperas=[_espera()])
    _detectar(leitor, avisos, ver).execute()
    _detectar(leitor, avisos, ver).execute()
    assert len(avisos.gravadas) == 1
