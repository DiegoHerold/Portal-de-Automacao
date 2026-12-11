"""O HTTPS do Portal (``scripts/https-do-portal.cjs``, ADR-067) de verdade: Node, certificado de uma CA criada aqui e
uma API de mentira que devolve o que recebeu. Repasse HTTP com X-Forwarded-*, WebSocket, API fora do ar, conferência
do certificado e troca do certificado sem reiniciar."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import socket
import socketserver
import ssl
import subprocess
import threading
import time
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "https-do-portal.cjs"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js não encontrado")


def _nome(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _ca(pasta: Path) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate, Path]:
    chave = ec.generate_private_key(ec.SECP256R1())
    agora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(_nome("CA de teste")).issuer_name(_nome("CA de teste"))
            .public_key(chave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(agora - dt.timedelta(days=1)).not_valid_after(agora + dt.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(chave, hashes.SHA256()))
    caminho = pasta / "ca.pem"
    caminho.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return chave, cert, caminho


def _folha(pasta: Path, ca: tuple, nome: str = "cert", *, dias: int = 20, san: bool = True,
           outra_chave: bool = False) -> tuple[Path, Path, x509.Certificate]:
    chave_ca, cert_ca, _ = ca
    chave = ec.generate_private_key(ec.SECP256R1())
    agora = dt.datetime.now(dt.timezone.utc)
    construtor = (x509.CertificateBuilder().subject_name(_nome("localhost")).issuer_name(cert_ca.subject)
                  .public_key(chave.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(agora - dt.timedelta(days=2)).not_valid_after(agora + dt.timedelta(days=dias)))
    if san:
        construtor = construtor.add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
    cert = construtor.sign(chave_ca, hashes.SHA256())
    caminho_cert, caminho_chave = pasta / f"{nome}.pem", pasta / f"{nome}-chave.pem"
    caminho_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + cert_ca.public_bytes(serialization.Encoding.PEM))
    gravar = ec.generate_private_key(ec.SECP256R1()) if outra_chave else chave
    caminho_chave.write_bytes(gravar.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption()))
    return caminho_cert, caminho_chave, cert


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _ApiDeMentira(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class _Eco(socketserver.StreamRequestHandler):
    """HTTP devolve os cabeçalhos em JSON; Upgrade responde 101 e devolve os bytes que chegarem."""

    def handle(self) -> None:
        linha = self.rfile.readline().decode("latin-1").strip()
        cabecalhos: dict[str, str] = {}
        while (atual := self.rfile.readline().decode("latin-1").strip()):
            nome, _, valor = atual.partition(":")
            cabecalhos[nome.strip().lower()] = valor.strip()
        if cabecalhos.get("upgrade", "").lower() == "websocket":
            self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
            self.wfile.write(json.dumps({"linha": linha, **cabecalhos}).encode() + b"\n")
            self.wfile.flush()
            while (dado := self.request.recv(4096)):
                self.request.sendall(dado)
            return
        corpo = json.dumps({"linha": linha, **cabecalhos}).encode()
        self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                         + f"Content-Length: {len(corpo)}\r\n\r\n".encode() + corpo)


@pytest.fixture
def api():
    servidor = _ApiDeMentira(("127.0.0.1", 0), _Eco)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield servidor.server_address[1]
    servidor.shutdown()
    servidor.server_close()


def _subir(cert: Path, chave: Path, destino: int, *, reler_ms: int = 300) -> tuple[subprocess.Popen, int]:
    porta = _porta_livre()
    processo = subprocess.Popen([NODE, str(SCRIPT), "--cert", str(cert), "--chave", str(chave), "--porta", str(porta),
                                 "--destino", f"127.0.0.1:{destino}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env={**__import__("os").environ, "PORTAL_HTTPS_RELER_MS": str(reler_ms)})
    linha = json.loads(processo.stdout.readline())
    assert linha["evento"] == "https.no_ar", linha
    assert linha["dados"]["nomes"] == ["DNS:localhost"] and linha["dados"]["porta"] == porta
    return processo, porta


def _contexto(ca: Path) -> ssl.SSLContext:
    contexto = ssl.create_default_context(cafile=str(ca))
    contexto.minimum_version = ssl.TLSVersion.TLSv1_2
    return contexto


def _pedir(porta: int, ca: Path, bruto: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", porta), timeout=10) as tcp, \
            _contexto(ca).wrap_socket(tcp, server_hostname="localhost") as tls:
        tls.sendall(bruto)
        partes = b""
        while (dado := tls.recv(65536)):
            partes += dado
        return partes


def _corpo(resposta: bytes) -> dict:
    return json.loads(resposta.split(b"\r\n\r\n", 1)[1])


def _parar(processo: subprocess.Popen) -> str:
    processo.terminate()
    try:
        saida, _ = processo.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        processo.kill()
        saida, _ = processo.communicate()
    return saida.decode("utf-8", "replace")


def test_repassa_http_e_websocket_com_os_cabecalhos_do_repasse(tmp_path: Path, api: int) -> None:
    ca = _ca(tmp_path)
    cert, chave, _ = _folha(tmp_path, ca)
    processo, porta = _subir(cert, chave, api)
    try:
        resposta = _pedir(porta, ca[2], b"GET /health?x=1 HTTP/1.1\r\nHost: localhost:8443\r\n"
                                       b"X-Forwarded-For: 10.9.9.9\r\nX-Forwarded-Proto: http\r\nConnection: close\r\n\r\n")
        assert resposta.startswith(b"HTTP/1.1 200"), resposta
        eco = _corpo(resposta)
        assert eco["linha"] == "GET /health?x=1 HTTP/1.1"
        # quem chega não escolhe o IP que a API vê: o repasse sobrescreve
        assert eco["x-forwarded-for"] == "127.0.0.1" and eco["x-forwarded-proto"] == "https"
        assert eco["x-forwarded-host"] == "localhost:8443" and eco["host"] == "localhost:8443"

        with socket.create_connection(("127.0.0.1", porta), timeout=10) as tcp, \
                _contexto(ca[2]).wrap_socket(tcp, server_hostname="localhost") as tls:
            tls.sendall(b"GET /api/v1/agent-gateway/ws HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                        b"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGVzdGU=\r\n\r\n")
            recebido = b""
            while b"\n" not in recebido.split(b"\r\n\r\n", 1)[-1] or b"\r\n\r\n" not in recebido:
                recebido += tls.recv(4096)
            cabeca, _, resto = recebido.partition(b"\r\n\r\n")
            assert cabeca.startswith(b"HTTP/1.1 101"), cabeca
            assert json.loads(resto.split(b"\n", 1)[0])["x-forwarded-for"] == "127.0.0.1"
            tls.sendall(b"quadro do agent")
            eco_ws = b""
            while len(eco_ws) < len(b"quadro do agent"):
                eco_ws += tls.recv(4096)
            assert eco_ws == b"quadro do agent"
    finally:
        _parar(processo)


def test_api_fora_do_ar_responde_502_com_o_codigo_e_registra_agrupado(tmp_path: Path) -> None:
    ca = _ca(tmp_path)
    cert, chave, _ = _folha(tmp_path, ca)
    processo, porta = _subir(cert, chave, _porta_livre())
    try:
        for _ in range(3):
            resposta = _pedir(porta, ca[2], b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            assert resposta.startswith(b"HTTP/1.1 502"), resposta
            assert _corpo(resposta)["codigo"] == "PORTAL_COMMUNICATION_FAILED"
    finally:
        saida = _parar(processo)
    linhas = [json.loads(linha) for linha in saida.splitlines() if linha.startswith("{")]
    fora = [linha for linha in linhas if linha["evento"] == "https.api_indisponivel"]
    assert len(fora) == 1 and fora[0]["nivel"] == "aviso" and fora[0]["dados"]["codigo"] == "ECONNREFUSED", linhas


@pytest.mark.parametrize(("ajuste", "causa"), [
    ({"outra_chave": True}, "a chave não é a deste certificado"),
    ({"dias": -1}, "o certificado venceu em"),
    ({"san": False}, "nomes alternativos (SAN)"),
])
def test_conferir_recusa_o_certificado_que_os_agents_recusariam(tmp_path: Path, ajuste: dict, causa: str) -> None:
    cert, chave, _ = _folha(tmp_path, _ca(tmp_path), **ajuste)
    resultado = subprocess.run([NODE, str(SCRIPT), "--conferir", "--cert", str(cert), "--chave", str(chave)],
                               capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert resultado.returncode == 1 and causa in resultado.stderr, resultado.stderr


def test_conferir_mostra_o_certificado_e_a_falta_de_arquivo(tmp_path: Path) -> None:
    cert, chave, folha = _folha(tmp_path, _ca(tmp_path))
    resultado = subprocess.run([NODE, str(SCRIPT), "--conferir", "--cert", str(cert), "--chave", str(chave)],
                               capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert resultado.returncode == 0, resultado.stderr
    resumo = json.loads(resultado.stdout)
    assert resumo["nomes"] == ["DNS:localhost"] and resumo["certificados_na_cadeia"] == 2
    assert resumo["sha256"].replace(":", "").lower() == folha.fingerprint(hashes.SHA256()).hex()
    faltando = subprocess.run([NODE, str(SCRIPT), "--conferir", "--cert", str(tmp_path / "nao.pem"), "--chave", str(chave)],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert faltando.returncode == 1 and "certificado não encontrado ou sem leitura" in faltando.stderr


def test_troca_o_certificado_sem_reiniciar_e_recusa_um_par_errado(tmp_path: Path, api: int) -> None:
    ca = _ca(tmp_path)
    cert, chave, primeiro = _folha(tmp_path, ca)
    processo, porta = _subir(cert, chave, api)

    def em_uso() -> bytes:
        with socket.create_connection(("127.0.0.1", porta), timeout=10) as tcp, \
                _contexto(ca[2]).wrap_socket(tcp, server_hostname="localhost") as tls:
            return tls.getpeercert(binary_form=True)

    try:
        assert em_uso() == primeiro.public_bytes(serialization.Encoding.DER)
        # par errado: continua o anterior
        _, chave_errada, _ = _folha(tmp_path, ca, "errado", outra_chave=True)
        novo_cert, novo_chave, segundo = _folha(tmp_path, ca, "novo")
        shutil.copyfile(novo_cert, cert)
        shutil.copyfile(chave_errada, chave)
        time.sleep(1.5)
        assert em_uso() == primeiro.public_bytes(serialization.Encoding.DER)
        shutil.copyfile(novo_chave, chave)
        limite = time.monotonic() + 10
        while em_uso() != segundo.public_bytes(serialization.Encoding.DER):
            assert time.monotonic() < limite, "o certificado novo não entrou em uso"
            time.sleep(0.3)
    finally:
        saida = _parar(processo)
    eventos = [json.loads(linha)["evento"] for linha in saida.splitlines() if linha.startswith("{")]
    assert "https.certificado_novo_recusado" in eventos and "https.certificado_trocado" in eventos, eventos
