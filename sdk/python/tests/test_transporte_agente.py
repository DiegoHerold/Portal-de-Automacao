"""Modo agente contra um ExecutionHost de mentira que responde errado ou fica mudo."""

from __future__ import annotations

import _winapi
import json
import threading
import uuid

import pytest

from portal_automacoes import transporte_agente
from portal_automacoes.transporte import FalhaDeTransporte, Recusado
from portal_automacoes.transporte_agente import TransporteAgente


class HostDeMentira:
    def __init__(self, respostas: dict[str, dict | None]) -> None:
        self.nome = f"teste-sdk-{uuid.uuid4().hex}"
        self._respostas = respostas
        self._handle = _winapi.CreateNamedPipe(f"\\\\.\\pipe\\{self.nome}", 0x3, 0, 1, 65536, 65536, 0, _winapi.NULL)
        threading.Thread(target=self._rodar, daemon=True).start()

    def _rodar(self) -> None:
        try:
            _winapi.ConnectNamedPipe(self._handle, False)
        except OSError:
            pass
        buffer = b""
        while True:
            try:
                dados, _ = _winapi.ReadFile(self._handle, 65536, False)
            except OSError:
                return
            buffer += dados
            while b"\n" in buffer:
                linha, buffer = buffer.split(b"\n", 1)
                resposta = self._respostas.get(json.loads(linha)["tipo"])
                if resposta is not None:
                    _winapi.WriteFile(self._handle, json.dumps(resposta).encode() + b"\n", False)


def test_token_recusado_pelo_agent(tmp_path) -> None:
    host = HostDeMentira({"ola": {"tipo": "erro", "motivo": "token_invalido"}})
    with pytest.raises(Recusado, match="token_invalido"):
        TransporteAgente(host.nome, "token-errado", tmp_path).conectar()


def test_erro_em_vez_de_pong_nao_trava(tmp_path) -> None:
    host = HostDeMentira({"ola": {"tipo": "ok", "ultima_sequencia": 0}, "ping": {"tipo": "erro", "motivo": "mensagem_desconhecida"}})
    transporte = TransporteAgente(host.nome, "t", tmp_path)
    transporte.conectar()
    with pytest.raises(Recusado, match="mensagem_desconhecida"):
        transporte.comandos()


def test_agent_mudo_nao_trava_a_automacao(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(transporte_agente, "ESPERA_RESPOSTA_S", 0.5)
    host = HostDeMentira({"ola": {"tipo": "ok", "ultima_sequencia": 0}, "ping": None})
    transporte = TransporteAgente(host.nome, "t", tmp_path)
    transporte.conectar()
    with pytest.raises(FalhaDeTransporte, match="não respondeu"):
        transporte.comandos()


def test_comando_recebido_fica_guardado_mesmo_se_o_pong_nao_vier(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(transporte_agente, "ESPERA_RESPOSTA_S", 0.5)
    comando = {"protocol_version": "automation-events/1", "command_id": "cmd_1", "type": "parar_apos_item",
               "issued_at": "2026-11-09T14:00:00Z"}
    host = HostDeMentira({"ola": {"tipo": "ok", "ultima_sequencia": 0}, "ping": {"tipo": "comando", "comando": comando}})
    transporte = TransporteAgente(host.nome, "t", tmp_path)
    transporte.conectar()

    with pytest.raises(FalhaDeTransporte):
        transporte.comandos()
    assert transporte._comandos == [comando]


class HostQueAtende(HostDeMentira):
    """Responde aos pedidos (0.7.0) com o status e o corpo dados por pedido, e guarda o que recebeu."""

    def __init__(self, por_pedido: dict[str, tuple[int, dict]]) -> None:
        self.recebidos: list[dict] = []
        self._por_pedido = por_pedido
        super().__init__({"ola": {"tipo": "ok", "ultima_sequencia": 0}})

    def _rodar(self) -> None:
        try:
            _winapi.ConnectNamedPipe(self._handle, False)
        except OSError:
            pass
        buffer = b""
        while True:
            try:
                dados, _ = _winapi.ReadFile(self._handle, 1 << 20, False)
            except OSError:
                return
            buffer += dados
            while b"\n" in buffer:
                linha, buffer = buffer.split(b"\n", 1)
                mensagem = json.loads(linha)
                self.recebidos.append(mensagem)
                if mensagem["tipo"] == "ola":
                    resposta = {"tipo": "ok", "ultima_sequencia": 0}
                elif mensagem["tipo"] == "pedido" and mensagem["pedido"] in self._por_pedido:
                    status, corpo = self._por_pedido[mensagem["pedido"]]
                    resposta = {"tipo": "resposta", "id": mensagem["id"], "status": status, "corpo": corpo}
                else:
                    resposta = {"tipo": "erro", "motivo": "tipo_desconhecido"}
                _winapi.WriteFile(self._handle, json.dumps(resposta).encode() + b"\n", False)


def test_segredos_e_email_vao_pelo_agent_como_no_modo_direto(tmp_path) -> None:
    segredos = {"segredos": {"dominio": {"campos": {"usuario": "robo", "senha": "s3nh4-forte"}, "ocultos": ["senha"]}},
                "negados": {"outro": "não está ligado a esta automação"}}
    host = HostQueAtende({"segredos": (200, segredos), "email": (422, {"erro": "domínio não permitido"}),
                          "email_registro": (201, {"email_id": "eml_1", "situacao": "registrado"})})
    transporte = TransporteAgente(host.nome, "t", tmp_path)
    transporte.conectar()

    assert transporte.segredos(["dominio", "outro"]) == segredos
    with pytest.raises(Recusado) as recusa:
        transporte.email({"para": ["x@fora.com"], "assunto": "oi"})
    assert recusa.value.codigo == 422
    assert transporte.registrar_email({"para": ["a@b.com"], "assunto": "oi", "meio": "outlook"})["email_id"] == "eml_1"
    assert [m.get("pedido") for m in host.recebidos if m["tipo"] == "pedido"] == ["segredos", "email", "email_registro"]


def test_imagem_vai_pelo_pipe_e_nao_fica_no_disco(tmp_path) -> None:
    host = HostQueAtende({"imagem": (201, {"imagem_id": "img_1"})})
    transporte = TransporteAgente(host.nome, "t", tmp_path / "passos")
    transporte.conectar()
    transporte.enviar_imagem("img_1", b"\xff\xd8 jpeg")
    pedido = next(m for m in host.recebidos if m["tipo"] == "pedido")
    assert pedido["pedido"] == "imagem" and pedido["dados"]["imagem_id"] == "img_1"
    assert not (tmp_path / "passos").exists()


def test_agent_sem_pedidos_imagem_vira_arquivo_e_segredo_avisa(tmp_path) -> None:
    host = HostQueAtende({})
    transporte = TransporteAgente(host.nome, "t", tmp_path / "passos")
    transporte.conectar()
    transporte.enviar_imagem("img_2", b"\xff\xd8 jpeg")
    assert (tmp_path / "passos" / "img_2.jpg").read_bytes() == b"\xff\xd8 jpeg"
    with pytest.raises(FalhaDeTransporte, match="ainda não atende pedidos"):
        transporte.segredos(["dominio"])


def test_segredo_logo_no_comeco_em_segundo_plano_abre_a_conexao(tmp_path) -> None:
    """0.11.2: em segundo plano quem conecta é a thread de envio; o pedido de segredo logo no começo chegava antes dela e
    falhava com "sem conexão com o Agent local" (a Integração Contábil caía no .env e o Portal nem via o pedido)."""
    from portal_automacoes import Automacao
    from portal_automacoes.fila import FilaLocal

    segredos = {"segredos": {"dominio": {"campos": {"usuario": "robo", "senha": "s3nh4-forte"}, "ocultos": ["senha"]}},
                "negados": {}}
    host = HostQueAtende({"segredos": (200, segredos)})
    a = Automacao(TransporteAgente(host.nome, "t", tmp_path / "passos"), FilaLocal(tmp_path / "fila.db"),
                  segundo_plano=True)
    try:
        assert a.segredo("dominio", "usuario") == "robo"  # antes da thread de envio acordar
    finally:
        a.fechar(tempo_limite_s=2)
    tipos = [m["tipo"] for m in host.recebidos]
    assert tipos.index("ola") < tipos.index("pedido")


def test_nome_do_arquivo_fica_no_formato_do_contrato(tmp_path) -> None:
    import re

    padrao = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*$")  # artifact-created
    casos = {
        "lote 20261210-163031 resultado.csv": "lote_20261210-163031_resultado.csv",
        "Conferência março (2).xlsx": "Conferencia_marco_2.xlsx",
        ".oculto": "oculto",
        "???": "arquivo",
    }
    for nome, esperado in casos.items():
        assert transporte_agente.nome_de_artefato(nome) == esperado
        assert padrao.fullmatch(esperado)

    transporte = TransporteAgente("sem-host", "t", tmp_path / "artefatos" / "passos")
    origem = tmp_path / "resultado.csv"
    origem.write_text("a;b\n", encoding="utf-8")
    transporte.enviar_arquivo(origem, "lote 1 resultado.csv", None, "text/csv")
    transporte.enviar_arquivo(origem, "lote 1 resultado.csv", None, "text/csv")
    nomes = sorted(p.name for p in (tmp_path / "artefatos").iterdir() if p.is_file())
    assert nomes == ["lote_1_resultado-2.csv", "lote_1_resultado.csv"]
