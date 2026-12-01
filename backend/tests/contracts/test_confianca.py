"""Biblioteca de confiança das publicações (``modules/shared/infrastructure/confianca.py``), sem banco.

Os vetores do contrato estão em ``test_release.py``. Aqui ficam a montagem (o caminho que a publicação
pelo Portal usa: montar o manifesto, assinar o digest como o Key Vault, montar o envelope) e o que os
vetores não cobrem: pacote em arquivo e em fluxo, limites de leitura e a raiz do repositório.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from modules.shared.infrastructure.confianca import (
    LIMITE_ENVELOPE,
    PublicacaoRecusada,
    Recusa,
    arquivos_do_zip,
    assinar,
    assinar_digest,
    assinatura_confere,
    carregar_raiz,
    decodificar_b64url,
    digest,
    digest_base64url,
    key_id,
    ler_json,
    montar_envelope,
    montar_manifesto,
    pem_da_chave,
    raiz_criada,
    verificar_declaracao,
    verificar_manifesto,
    verificar_pacote,
    verificar_publicacao,
)

AGORA = datetime(2026, 11, 27, 12, 0, 0, tzinfo=timezone.utc)
RAIZ = ec.generate_private_key(ec.SECP256R1())
AGENT = ec.generate_private_key(ec.SECP256R1())
CONTEUDO = ec.generate_private_key(ec.SECP256R1())


def _declaracao(*chaves: tuple[ec.EllipticCurvePrivateKey, str], sequencia: int = 1) -> dict:
    corpo = {
        "formato": "biason-chaves/1",
        "emitida_em": "2026-11-20T00:00:00Z",
        "valida_ate": "2027-11-20T00:00:00Z",
        "sequencia": sequencia,
        "chaves": [{"key_id": key_id(c.public_key()), "papel": p, "chave_publica": pem_da_chave(c.public_key())} for c, p in chaves],
    }
    return {"declaracao": corpo, "assinatura": {"key_id": key_id(RAIZ.public_key()), "alg": "ES256", "assinatura": assinar(RAIZ, corpo)}}


DECLARACAO = _declaracao((AGENT, "agent"), (CONTEUDO, "conteudo"))
RAIZ_PEM = pem_da_chave(RAIZ.public_key())


def _zip(arquivos: dict[str, bytes]) -> bytes:
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("automacao/", b"")
        for nome, conteudo in arquivos.items():
            z.writestr(nome, conteudo)
    return saida.getvalue()


PACOTE = _zip({"main.py": b"print('ola')\n", "automacao/etapas.py": "# Integração\n".encode(), "automacao/__init__.py": b""})
ENTRADA = {"modo": "segundo_plano", "tipo": "python-function", "modulo": "automacao.etapas", "funcao": "rodar"}


def _publicar(pacote_caminho: Path, **extra) -> tuple[dict, dict]:
    """O caminho do Pacote C2: monta o manifesto, assina o digest (como o Key Vault) e monta o envelope."""
    manifesto = montar_manifesto(tipo="automacao", chave="integracao-contabil", versao="1.2.0", versao_minima="1.0.0",
                                 publicado_em=AGORA, pacote=pacote_caminho, commit="a" * 40, listar_arquivos=True,
                                 **{"entrada": ENTRADA, **extra})
    assinatura = assinar_digest(CONTEUDO, digest(manifesto))
    assert assinatura_confere(CONTEUDO.public_key(), manifesto, assinatura)
    return manifesto, montar_envelope(manifesto, [{"key_id": key_id(CONTEUDO.public_key()), "assinatura": assinatura}])


# ------------------------------------------------------------------------------ montagem


def test_montar_assinar_como_o_key_vault_e_verificar_do_arquivo(tmp_path: Path) -> None:
    caminho = tmp_path / "pacote.zip"
    caminho.write_bytes(PACOTE)
    dependencias = {"lock_sha256": "b" * 64, "wheels": [{"nome": "openpyxl-3.1.5-py2.py3-none-any.whl", "sha256": "c" * 64}]}

    manifesto, envelope = _publicar(caminho, dependencias=dependencias)
    verificado = verificar_publicacao(json.dumps(envelope).encode("utf-8"), caminho, declaracao=DECLARACAO, raiz=RAIZ_PEM, agora=AGORA)

    assert manifesto["publicado_em"] == "2026-11-27T12:00:00Z"
    assert manifesto["pacote"]["tamanho"] == len(PACOTE)
    assert [a["caminho"] for a in manifesto["arquivos"]] == ["automacao/__init__.py", "automacao/etapas.py", "main.py"]
    assert manifesto["dependencias"] == dependencias
    assert verificado.assinado_por == key_id(CONTEUDO.public_key())
    assert verificado.digest_hex == digest(manifesto).hex()
    assert decodificar_b64url(digest_base64url(manifesto)) == digest(manifesto)
    assert envelope["assinaturas"][0]["alg"] == "ES256"


def test_pacote_em_fluxo_e_em_bytes(tmp_path: Path) -> None:
    caminho = tmp_path / "pacote.zip"
    caminho.write_bytes(PACOTE)
    _, envelope = _publicar(caminho)
    verificada = verificar_declaracao(DECLARACAO, raiz=RAIZ_PEM, agora=AGORA)
    manifesto = verificar_manifesto(envelope, verificada)

    verificar_pacote(manifesto, PACOTE)
    with caminho.open("rb") as fluxo:
        verificar_pacote(manifesto, fluxo)


def test_pacote_grande_demais_nao_e_lido_inteiro() -> None:
    manifesto = {"pacote": {"sha256": "0" * 64, "tamanho": 10}}
    fluxo = io.BytesIO(b"x" * 5_000_000)

    with pytest.raises(PublicacaoRecusada) as recusa:
        verificar_pacote(manifesto, fluxo)

    assert recusa.value.codigo == Recusa.TAMANHO_DIFERENTE
    assert fluxo.tell() <= 11


def test_zip_com_arquivo_a_mais_ou_com_outro_tamanho(tmp_path: Path) -> None:
    caminho = tmp_path / "pacote.zip"
    caminho.write_bytes(PACOTE)
    manifesto, _ = _publicar(caminho)

    a_mais = _zip({"main.py": b"print('ola')\n", "automacao/etapas.py": "# Integração\n".encode(), "automacao/__init__.py": b"",
                   "extra.py": b"x"})
    outro_tamanho = _zip({"main.py": b"print('ola!')\n", "automacao/etapas.py": "# Integração\n".encode(), "automacao/__init__.py": b""})
    for pacote, codigo in ((a_mais, Recusa.HASH_DIFERENTE), (outro_tamanho, Recusa.TAMANHO_DIFERENTE)):
        # O manifesto bate com o pacote; só a lista de arquivos não bate.
        com_lista_antiga = montar_manifesto(tipo="automacao", chave="integracao-contabil", versao="1.2.0", versao_minima="1.0.0",
                                            publicado_em=AGORA, pacote=pacote, entrada=ENTRADA)
        com_lista_antiga["arquivos"] = manifesto["arquivos"]
        with pytest.raises(PublicacaoRecusada) as recusa:
            verificar_pacote(com_lista_antiga, pacote)
        assert recusa.value.codigo == codigo


def test_montar_manifesto_recusa_o_que_sai_do_contrato(tmp_path: Path) -> None:
    def montar(**mudancas):
        argumentos = dict(tipo="automacao", chave="integracao-contabil", versao="1.2.0", versao_minima="1.0.0",
                          publicado_em=AGORA, pacote=PACOTE, listar_arquivos=True, entrada=ENTRADA)
        argumentos.update(mudancas)
        return montar_manifesto(**argumentos)

    for mudancas in (
        {"versao": "1.0.0", "versao_minima": "1.1.0"},
        {"tipo": "driver"},
        {"versao": "1.2"},
        {"chave": "Integração"},
        {"commit": "xyz"},
        {"pacote": b"nao e zip", "listar_arquivos": True},
        {"pacote": b""},
        # A entrada: obrigatória na automação, proibida nos outros tipos, cada tipo só com os campos dele.
        {"entrada": None},
        {"tipo": "runtime"},
        {"entrada": {**ENTRADA, "modo": "interativo"}},
        {"entrada": {**ENTRADA, "tipo": "browser-playwright"}},
        {"entrada": {**ENTRADA, "caminho": "main.py"}},
        {"entrada": {"modo": "tela", "tipo": "python-module", "modulo": "main", "funcao": "rodar"}},
        {"entrada": {"modo": "tela", "tipo": "python-function", "modulo": "automacao..etapas", "funcao": "rodar"}},
        {"entrada": {"modo": "tela", "tipo": "powershell-script"}},
        {"entrada": {"modo": "tela", "tipo": "powershell-script", "caminho": "rodar.ps1"}},  # não é arquivo do pacote
        {"entrada": {"modo": "tela", "tipo": "executable", "caminho": "main.py"}, "listar_arquivos": False},
        {"entrada": {"modo": "tela", "tipo": "executable", "caminho": "../main.py"}},
        {"entrada": {"modo": "tela", "tipo": "executable", "caminho": "main.py", "modulo": "main"}},
        {"entrada": {**ENTRADA, "argumentos": ["-a", "linha\nnova"]}},
        {"entrada": {**ENTRADA, "argumentos": ["del\x7f"]}},
        {"entrada": {**ENTRADA, "argumentos": ["x"] * 33}},
        {"entrada": {**ENTRADA, "argumentos": ["x" * 513]}},
        {"entrada": {**ENTRADA, "comando": "cmd /c del"}},
    ):
        with pytest.raises(PublicacaoRecusada) as recusa:
            montar(**mudancas)
        assert recusa.value.codigo == Recusa.MANIFESTO_INVALIDO, mudancas
    with pytest.raises(ValueError):
        montar(publicado_em=datetime(2026, 11, 27))


def test_entrada_de_cada_tipo_vai_no_manifesto_e_no_verificado() -> None:
    for entrada in (ENTRADA,
                    {"modo": "tela", "tipo": "python-module", "modulo": "main"},
                    {"modo": "navegador", "tipo": "executable", "caminho": "main.py", "argumentos": ["--competencia", "2026-11", ""]},
                    {"modo": "tela", "tipo": "powershell-script", "caminho": "automacao/etapas.py"}):
        manifesto = montar_manifesto(tipo="automacao", chave="integracao-contabil", versao="1.2.0", versao_minima="1.0.0",
                                     publicado_em=AGORA, pacote=PACOTE, listar_arquivos=True, entrada=entrada)
        envelope = montar_envelope(manifesto, [{"key_id": key_id(CONTEUDO.public_key()), "assinatura": assinar(CONTEUDO, manifesto)}])
        verificado = verificar_manifesto(envelope, verificar_declaracao(DECLARACAO, raiz=RAIZ_PEM, agora=AGORA))
        assert verificado.entrada == entrada == manifesto["entrada"]


def test_montar_envelope_recusa_key_id_repetido() -> None:
    manifesto = montar_manifesto(tipo="agent", chave="biason-agent", versao="0.2.0", versao_minima="0.1.0", publicado_em=AGORA, pacote=b"agent")
    assinatura = {"key_id": key_id(AGENT.public_key()), "assinatura": assinar(AGENT, manifesto)}

    with pytest.raises(PublicacaoRecusada):
        montar_envelope(manifesto, [assinatura, assinatura])
    with pytest.raises(PublicacaoRecusada):
        montar_envelope(manifesto, [])


def test_arquivos_do_zip_ignora_pastas() -> None:
    arquivos = arquivos_do_zip(PACOTE)

    assert {a["caminho"] for a in arquivos} == {"main.py", "automacao/etapas.py", "automacao/__init__.py"}
    assert next(a for a in arquivos if a["caminho"] == "automacao/__init__.py")["tamanho"] == 0


def test_nome_do_zip_e_lido_cru_como_o_agent_le() -> None:
    """No Windows o ``zipfile`` troca ``\\`` por ``/`` no ``filename``; o Agent (C#) lê o nome cru. O Portal
    tem de ver o mesmo nome que o Agent, senão publicaria um pacote que o Agent recusa."""
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as z:
        info = zipfile.ZipInfo("x")
        info.filename = "automacao\\etapas.py"
        z.writestr(info, b"print('ola')\n")
    (arquivo,) = arquivos_do_zip(saida.getvalue())
    assert arquivo["caminho"] == "automacao\\etapas.py"


def test_chave_com_ponto_comprimido_e_recusada_como_no_agent() -> None:
    import base64

    from cryptography.hazmat.primitives import serialization

    from modules.shared.infrastructure.confianca import carregar_chave_publica

    ponto = CONTEUDO.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.CompressedPoint)
    der = bytes.fromhex("3039301306072a8648ce3d020106082a8648ce3d030107032200") + ponto
    corpo = base64.b64encode(der).decode()
    pem = f"-----BEGIN PUBLIC KEY-----\n{corpo}\n-----END PUBLIC KEY-----\n"
    with pytest.raises(ValueError, match="não comprimido"):
        carregar_chave_publica(pem)
    assert carregar_chave_publica(pem_da_chave(CONTEUDO.public_key()))  # a forma normal continua valendo


# ----------------------------------------------------------------------- leitura e raiz


def test_ler_json_recusa_bom_texto_que_nao_e_utf8_e_acima_do_limite() -> None:
    for bruto in (b"\xef\xbb\xbf{}", b'{"a":"\xff"}', b" " * (LIMITE_ENVELOPE + 1)):
        with pytest.raises(PublicacaoRecusada) as recusa:
            ler_json(bruto)
        assert recusa.value.codigo == Recusa.MANIFESTO_INVALIDO
    assert ler_json(b'{"a":[1,true,null]}') == {"a": [1, True, None]}


def test_raiz_ausente_e_presente(tmp_path: Path) -> None:
    arquivo = tmp_path / "raiz.pem"

    assert carregar_raiz(arquivo) is None and not raiz_criada(arquivo)
    with pytest.raises(PublicacaoRecusada) as recusa:
        verificar_declaracao(DECLARACAO, raiz=carregar_raiz(arquivo), agora=AGORA)
    assert recusa.value.codigo == Recusa.RAIZ_INVALIDA

    arquivo.write_text(RAIZ_PEM, encoding="ascii")
    assert raiz_criada(arquivo)
    assert verificar_declaracao(DECLARACAO, raiz=carregar_raiz(arquivo), agora=AGORA).raiz_key_id == key_id(RAIZ.public_key())


def test_declaracao_aceita_agora_sem_fuso_nao() -> None:
    with pytest.raises(ValueError):
        verificar_declaracao(DECLARACAO, raiz=RAIZ_PEM, agora=datetime(2026, 11, 27))
    assert verificar_declaracao(DECLARACAO, raiz=RAIZ_PEM, agora=AGORA + timedelta(days=300)).sequencia == 1


def test_assinatura_de_um_papel_nao_vale_no_outro(tmp_path: Path) -> None:
    caminho = tmp_path / "pacote.zip"
    caminho.write_bytes(PACOTE)
    manifesto, _ = _publicar(caminho)
    envelope = montar_envelope(manifesto, [{"key_id": key_id(AGENT.public_key()), "assinatura": assinar(AGENT, manifesto)}])

    with pytest.raises(PublicacaoRecusada) as recusa:
        verificar_publicacao(envelope, caminho, declaracao=DECLARACAO, raiz=RAIZ_PEM, agora=AGORA)
    assert recusa.value.codigo == Recusa.PAPEL_ERRADO
