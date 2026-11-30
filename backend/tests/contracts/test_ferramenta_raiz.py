"""Ferramenta da raiz (``tools/raiz/raiz.py``), sem banco e sem interação: senha, confirmação e relógio
injetados. Confere também que o que ela assina passa na biblioteca do Portal e que ela segue os mesmos
vetores do contrato (``contracts/release/v1/test-vectors.json``)."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from modules.shared.infrastructure.confianca import (
    PublicacaoRecusada,
    key_id,
    montar_pedido_de_declaracao,
    pem_da_chave,
    verificar_declaracao,
)
from modules.shared.infrastructure.contracts import CONTRACTS_ROOT

CAMINHO = CONTRACTS_ROOT.parent / "tools" / "raiz" / "raiz.py"
_spec = importlib.util.spec_from_file_location("ferramenta_raiz", CAMINHO)
raiz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(raiz)

VETORES = json.loads((CONTRACTS_ROOT / "release" / "v1" / "test-vectors.json").read_text(encoding="utf-8"))
SENHA = "cavalo-correto-bateria-grampo"
AGORA = datetime(2026, 11, 27, 12, 0, 0, tzinfo=timezone.utc)


class Sessao:
    """Uma execução da ferramenta com respostas prontas; guarda o que foi perguntado e o que saiu."""

    def __init__(self, senhas=(SENHA, SENHA), resposta="SIM", agora=AGORA) -> None:
        self.senhas = list(senhas)
        self.resposta = resposta
        self.agora = agora
        self.perguntas: list[str] = []
        self.saida = io.StringIO()

    def _senha(self, prompt: str) -> str:
        self.perguntas.append(("senha", prompt))
        return self.senhas.pop(0)

    def _perguntar(self, prompt: str) -> str:
        self.perguntas.append(("confirmacao", prompt))
        return self.resposta

    def rodar(self, *argv: str) -> int:
        return raiz.main([str(a) for a in argv], ler_senha=self._senha, perguntar=self._perguntar, agora=lambda: self.agora, saida=self.saida)

    @property
    def texto(self) -> str:
        return self.saida.getvalue()


def _chave_publica_pem() -> str:
    return pem_da_chave(ec.generate_private_key(ec.SECP256R1()).public_key())


def _pedido(pasta: Path, *, validade_dias: int = 365, sequencia: int = 3) -> tuple[Path, dict]:
    pedido = montar_pedido_de_declaracao(
        chaves=[
            {"papel": "agent", "chave_publica": _chave_publica_pem(), "descricao": "Key Vault kv-teste, chave agent"},
            {"papel": "conteudo", "chave_publica": _chave_publica_pem(), "descricao": "Key Vault kv-teste, chave conteudo"},
        ],
        sequencia=sequencia,
        gerado_em=AGORA,
        validade_dias=validade_dias,
    )
    caminho = pasta / "pedido-de-declaracao.json"
    caminho.write_text(json.dumps(pedido, ensure_ascii=False, indent=2), encoding="utf-8")
    return caminho, pedido


@pytest.fixture
def pendrive(tmp_path: Path) -> Path:
    pasta = tmp_path / "pendrive"
    pasta.mkdir()
    assert Sessao().rodar("criar", "--pasta", pasta) == 0
    return pasta


# --------------------------------------------------------------------------------- criar


def test_criar_grava_a_privada_cifrada_e_a_publica(tmp_path: Path) -> None:
    pasta = tmp_path / "pendrive"
    pasta.mkdir()
    sessao = Sessao()

    assert sessao.rodar("criar", "--pasta", pasta) == 0

    privada_pem = (pasta / "raiz-privada.pem").read_bytes()
    publica_pem = (pasta / "raiz.pem").read_text(encoding="ascii")
    privada = serialization.load_pem_private_key(privada_pem, password=SENHA.encode())
    escalar = privada.private_numbers().private_value.to_bytes(32, "big")
    em_claro = privada.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    der = base64.b64decode("".join(linha for linha in privada_pem.decode().splitlines() if not linha.startswith("-----")))

    assert privada_pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----\n")
    assert escalar not in privada_pem and escalar not in der and em_claro not in der
    assert bytes.fromhex("02030927c0") in der, "PBKDF2 com 600 000 iterações"
    assert key_id(publica_pem) == key_id(privada.public_key())
    assert f"key_id: {key_id(publica_pem)}" in sessao.texto
    assert "PRIVATE KEY" not in sessao.texto and escalar.hex() not in sessao.texto
    assert [tipo for tipo, _ in sessao.perguntas] == ["senha", "senha"]
    with pytest.raises(ValueError):
        serialization.load_pem_private_key(privada_pem, password=b"outra-senha-qualquer-longa")


def test_senha_curta_e_recusada_e_nada_e_criado(tmp_path: Path) -> None:
    sessao = Sessao(senhas=["quinze-caracter"])

    assert len("quinze-caracter") == 15
    assert sessao.rodar("criar", "--pasta", tmp_path) == 1
    assert "senha curta" in sessao.texto
    assert list(tmp_path.iterdir()) == []


def test_senhas_diferentes_sao_recusadas(tmp_path: Path) -> None:
    sessao = Sessao(senhas=[SENHA, SENHA + "x"])

    assert sessao.rodar("criar", "--pasta", tmp_path) == 1
    assert list(tmp_path.iterdir()) == []


def test_criar_nunca_sobrescreve_uma_raiz(pendrive: Path) -> None:
    antes = (pendrive / "raiz-privada.pem").read_bytes()
    sessao = Sessao()

    assert sessao.rodar("criar", "--pasta", pendrive) == 1
    assert "nunca sobrescreve" in sessao.texto
    assert (pendrive / "raiz-privada.pem").read_bytes() == antes
    assert sessao.perguntas == []


# ------------------------------------------------------------------------------- assinar


def test_criar_assinar_e_conferir(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, pedido = _pedido(tmp_path)
    sessao = Sessao(senhas=[SENHA])

    assert sessao.rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem",
                        "--raiz-publica", pendrive / "raiz.pem") == 0

    # Mostrou cada chave (papel e key_id) e pediu confirmação antes da senha.
    for chave in pedido["chaves"]:
        assert f"papel {chave['papel']:<8}  key_id {chave['key_id']}" in sessao.texto
    assert [tipo for tipo, _ in sessao.perguntas] == ["confirmacao", "senha"]
    assert "PRIVATE KEY" not in sessao.texto

    # A declaração passa na biblioteca do Portal contra a raiz pública.
    bruto = (tmp_path / "declaracao.json").read_bytes()
    raiz_pem = (pendrive / "raiz.pem").read_text(encoding="ascii")
    verificada = verificar_declaracao(bruto, raiz=raiz_pem, agora=AGORA, sequencia_vista=3)
    assert verificada.sequencia == 3
    assert verificada.emitida_em == AGORA
    assert verificada.valida_ate - verificada.emitida_em == timedelta(days=365)
    assert {k: c.papel for k, c in verificada.chaves.items()} == {c["key_id"]: c["papel"] for c in pedido["chaves"]}
    assert "descricao" not in bruto.decode("utf-8")

    conferir = Sessao(senhas=[SENHA])
    assert conferir.rodar("conferir", "--raiz-publica", pendrive / "raiz.pem", "--declaracao", tmp_path / "declaracao.json",
                          "--raiz", pendrive / "raiz-privada.pem") == 0
    assert "Declaração válida: sequência 3" in conferir.texto
    assert "A privada abre com a senha e é desta raiz." in conferir.texto


def test_validade_acima_de_um_ano_e_recusada_antes_da_senha(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, pedido = _pedido(tmp_path)
    pedido["validade_dias"] = 367
    longo = tmp_path / "pedido-longo.json"
    longo.write_text(json.dumps(pedido), encoding="utf-8")

    pelo_pedido, pelo_parametro = Sessao(), Sessao()
    assert pelo_pedido.rodar("assinar", "--pedido", longo, "--raiz", pendrive / "raiz-privada.pem") == 1
    assert pelo_parametro.rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem", "--dias", "400") == 1

    for sessao in (pelo_pedido, pelo_parametro):
        assert "validade acima de 1 ano" in sessao.texto
        assert sessao.perguntas == []
    assert not (tmp_path / "declaracao.json").exists()


def test_366_dias_e_o_maximo(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, _ = _pedido(tmp_path, validade_dias=366)

    assert Sessao(senhas=[SENHA]).rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem") == 0
    documento = json.loads((tmp_path / "declaracao.json").read_text(encoding="utf-8"))
    assert documento["declaracao"]["valida_ate"] == "2027-11-28T12:00:00Z"


def test_sem_confirmacao_nada_e_assinado(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, _ = _pedido(tmp_path)
    sessao = Sessao(resposta="sim, claro")

    assert sessao.rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem") == 1
    assert "nada foi assinado" in sessao.texto
    assert [tipo for tipo, _ in sessao.perguntas] == ["confirmacao"]
    assert not (tmp_path / "declaracao.json").exists()


def test_senha_errada_nao_assina(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, _ = _pedido(tmp_path)
    sessao = Sessao(senhas=["uma-senha-errada-mas-longa"])

    assert sessao.rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem") == 1
    assert "senha errada" in sessao.texto
    assert not (tmp_path / "declaracao.json").exists()


def test_privada_de_outra_raiz_e_recusada(pendrive: Path, tmp_path: Path) -> None:
    outra = tmp_path / "outro-pendrive"
    outra.mkdir()
    assert Sessao().rodar("criar", "--pasta", outra) == 0
    pedido_caminho, _ = _pedido(tmp_path)
    sessao = Sessao(senhas=[SENHA])

    assert sessao.rodar("assinar", "--pedido", pedido_caminho, "--raiz", outra / "raiz-privada.pem", "--raiz-publica", pendrive / "raiz.pem") == 1
    assert "não da" in sessao.texto
    assert not (tmp_path / "declaracao.json").exists()


def test_pedido_com_key_id_que_nao_bate_e_recusado(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, pedido = _pedido(tmp_path)
    pedido["chaves"][1]["key_id"] = pedido["chaves"][0]["key_id"]
    pedido_caminho.write_text(json.dumps(pedido), encoding="utf-8")
    sessao = Sessao()

    assert sessao.rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem") == 1
    assert "RECUSADA (MANIFESTO_INVALIDO)" in sessao.texto
    assert sessao.perguntas == []


def test_descricao_com_escape_de_terminal_e_recusada(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, pedido = _pedido(tmp_path)
    pedido["chaves"][0]["descricao"] = "agent \x1b[8mescondido\x1b[0m"
    pedido_caminho.write_text(json.dumps(pedido), encoding="utf-8")
    sessao = Sessao()

    assert sessao.rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem") == 1
    assert "\x1b" not in sessao.texto
    assert sessao.perguntas == []


def test_nao_sobrescreve_a_declaracao_sem_pedir(pendrive: Path, tmp_path: Path) -> None:
    pedido_caminho, _ = _pedido(tmp_path)
    (tmp_path / "declaracao.json").write_text("anterior", encoding="utf-8")

    assert Sessao(senhas=[SENHA]).rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem") == 1
    assert (tmp_path / "declaracao.json").read_text(encoding="utf-8") == "anterior"
    assert Sessao(senhas=[SENHA]).rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem", "--sobrescrever") == 0


# ------------------------------------------------------------------------------ conferir


def _declaracao_assinada(pendrive: Path, tmp_path: Path) -> Path:
    pedido_caminho, _ = _pedido(tmp_path)
    assert Sessao(senhas=[SENHA]).rodar("assinar", "--pedido", pedido_caminho, "--raiz", pendrive / "raiz-privada.pem") == 0
    return tmp_path / "declaracao.json"


def test_conferir_recusa_declaracao_alterada(pendrive: Path, tmp_path: Path) -> None:
    caminho = _declaracao_assinada(pendrive, tmp_path)
    documento = json.loads(caminho.read_text(encoding="utf-8"))
    documento["declaracao"]["chaves"][0]["papel"] = "conteudo"
    caminho.write_text(json.dumps(documento), encoding="utf-8")
    sessao = Sessao()

    assert sessao.rodar("conferir", "--raiz-publica", pendrive / "raiz.pem", "--declaracao", caminho) == 1
    assert "RECUSADA (RAIZ_INVALIDA)" in sessao.texto


def test_conferir_avisa_declaracao_vencida(pendrive: Path, tmp_path: Path) -> None:
    caminho = _declaracao_assinada(pendrive, tmp_path)
    sessao = Sessao(agora=AGORA + timedelta(days=366))

    assert sessao.rodar("conferir", "--raiz-publica", pendrive / "raiz.pem", "--declaracao", caminho) == 1
    assert "RECUSADA (DECLARACAO_VENCIDA)" in sessao.texto


def test_conferir_com_senha_errada(pendrive: Path) -> None:
    sessao = Sessao(senhas=["uma-senha-errada-mas-longa"])

    assert sessao.rodar("conferir", "--raiz-publica", pendrive / "raiz.pem", "--raiz", pendrive / "raiz-privada.pem") == 1
    assert "senha errada" in sessao.texto


# ------------------------------------------------------- mesmos vetores do Portal e do Agent


@pytest.mark.parametrize("vetor", VETORES["jcs"]["vetores"], ids=lambda v: v["descricao"][:40])
def test_jcs_da_ferramenta_segue_os_vetores(vetor: dict) -> None:
    assert raiz.canonicalizar(raiz.ler_json(vetor["entrada"])) == vetor["canonico"].encode("utf-8")


@pytest.mark.parametrize("vetor", VETORES["jcs"]["recusados"], ids=lambda v: v["descricao"])
def test_jcs_da_ferramenta_recusa_como_o_portal(vetor: dict) -> None:
    with pytest.raises(raiz.Recusada) as recusa:
        raiz.canonicalizar(raiz.ler_json(vetor["entrada"]))
    assert recusa.value.codigo == vetor["codigo"]


@pytest.mark.parametrize("caso", VETORES["declaracao"]["casos"], ids=lambda c: c["nome"])
def test_conferencia_da_ferramenta_segue_os_vetores(caso: dict) -> None:
    agora = datetime.strptime(caso["agora"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

    def conferir():
        try:
            chave_raiz = raiz.chave_publica(caso["raiz"]) if caso["raiz"] else None
        except ValueError:
            chave_raiz = None
        if chave_raiz is None:
            raise raiz.Recusada("RAIZ_INVALIDA", "raiz ausente ou não P-256")
        return raiz.conferir_declaracao(_copia(caso["declaracao"]), chave_raiz, agora, caso["sequencia_vista"])

    if caso["resultado"] == "recusa":
        with pytest.raises(raiz.Recusada) as recusa:
            conferir()
        assert recusa.value.codigo == caso["codigo"]
    else:
        assert conferir()["sequencia"] == caso["declaracao"]["declaracao"]["sequencia"]


def _copia(valor):
    return json.loads(json.dumps(valor))


def test_assinatura_da_ferramenta_vale_na_biblioteca_e_vice_versa() -> None:
    from modules.shared.infrastructure.confianca import assinar, assinatura_confere

    chave = ec.generate_private_key(ec.SECP256R1())
    documento = {"formato": "biason-chaves/1", "texto": "Integração", "n": 7}

    assert assinatura_confere(chave.public_key(), documento, raiz.assinar(chave, documento))
    assert raiz.assinatura_confere(chave.public_key(), documento, assinar(chave, documento))


def test_ferramenta_roda_sozinha_so_com_cryptography() -> None:
    codigo = CAMINHO.read_text(encoding="utf-8")
    resultado = subprocess.run([sys.executable, "-I", str(CAMINHO), "--help"], capture_output=True, text=True, timeout=60)

    assert resultado.returncode == 0, resultado.stderr
    assert "criar" in resultado.stdout and "assinar" in resultado.stdout and "conferir" in resultado.stdout
    assert "from modules" not in codigo and "import modules" not in codigo and "jsonschema" not in codigo


def test_pedido_do_portal_e_aceito_pela_ferramenta(tmp_path: Path) -> None:
    caminho, pedido = _pedido(tmp_path)

    lido = raiz.ler_pedido(caminho.read_bytes())

    assert [(c["key_id"], c["papel"]) for c in lido["chaves"]] == [(c["key_id"], c["papel"]) for c in pedido["chaves"]]
    with pytest.raises(PublicacaoRecusada):
        montar_pedido_de_declaracao(chaves=[{"papel": "agent", "chave_publica": _chave_publica_pem()}], sequencia=1,
                                    gerado_em=AGORA, validade_dias=367)
