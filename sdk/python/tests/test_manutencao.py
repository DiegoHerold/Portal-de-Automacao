"""Rotinas de manutenção dos dados (``portal-automacoes manutencao``, 0.13.0): bancos SQLite de verdade em pasta
temporária (nunca a pasta real de dados), com as rotinas prontas de ``portal_automacoes.dados.padrao``."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import threading
import uuid
import zipfile
from pathlib import Path

import pytest

from portal_automacoes.configuracao import PASTA_DE_DADOS
from portal_automacoes.dados import ErroDosDados
from portal_automacoes.dados import sqlite as dados_sqlite
from portal_automacoes.manutencao import FORMATO, Manutencao, rodar

RAIZ_SDK = Path(__file__).resolve().parents[1]
OFICIAL = "11111111-1111-4111-8111-111111111111"
OUTRA = "22222222-2222-4222-8222-222222222222"
COPIA = "33333333-3333-4333-8333-333333333333"
PADRAO = "portal_automacoes.dados.padrao"

ROTINAS_PRONTAS = f"""\
manutencao:
  validar: {PADRAO}:validar
  inicializar: {PADRAO}:inicializar
  backup: {PADRAO}:backup
  restaurar: {PADRAO}:restaurar
  migrar: {{pacote}}.dados:migrar
"""

MIGRACOES = """\
def _estrutura_2(conexao):
    conexao.execute("ALTER TABLE empresas ADD COLUMN ativa INTEGER NOT NULL DEFAULT 1")


def _estrutura_3(conexao):
    conexao.execute("CREATE TABLE historico (id INTEGER PRIMARY KEY, texto TEXT)")
    if FALHAR_NA_3:
        raise RuntimeError("passo 3 quebrou")


FALHAR_NA_3 = False


def migrar(m):
    m.aplicar_migracoes({2: _estrutura_2, 3: _estrutura_3})
"""


def projeto(raiz: Path, *, estrutura: int = 1, arquivos: str = "[base/empresas.db]", rotinas: str = ROTINAS_PRONTAS,
            tecnologia: str = "sqlite", tipo: str = "banco_local", dados_py: str = MIGRACOES, extra: str = "") -> Path:
    """Um projeto 1.3 com um pacote de nome único (os módulos ficam no sys.modules entre um teste e outro)."""
    pacote = f"auto_{uuid.uuid4().hex[:10]}"
    raiz.mkdir(parents=True, exist_ok=True)
    (raiz / "automation.yaml").write_text(textwrap.dedent(f"""\
        schema_version: '1.3'
        automation: {{id: teste.dados, name: Dados, version: 1.0.0}}
        runtime: {{id: python, version: '3.12'}}
        entrypoint: {{type: python-module, module: {pacote}.principal}}
        execution: {{mode: segundo_plano, timeout_seconds: 60}}
        ambiente:
        - nome: SENHA_DO_BANCO
          sensivel: true
        persistencia: {{tipo: {tipo}, tecnologia: {tecnologia}, estrutura: {estrutura}, arquivos: {arquivos}}}
        """) + rotinas.replace("{pacote}", pacote) + extra, encoding="utf-8")
    (raiz / pacote).mkdir()
    (raiz / pacote / "__init__.py").write_text("", encoding="utf-8")
    (raiz / pacote / "principal.py").write_text("def main():\n    pass\n", encoding="utf-8")
    (raiz / pacote / "dados.py").write_text(dados_py, encoding="utf-8")
    return raiz


def chamar(pasta: Path, dados: Path, acao: str, **opcoes) -> dict:
    resultado = rodar(acao, pasta, ambiente={PASTA_DE_DADOS: str(dados)}, **opcoes)
    assert resultado["formato"] == FORMATO and resultado["acao"] == acao
    assert set(resultado) <= {"formato", "acao", "ok", "codigo", "mensagem", "identidade", "estrutura",
                              "dados_presentes", "arquivo", "verificacoes"}
    assert ("codigo" in resultado) == (not resultado["ok"]), resultado
    return resultado


def banco_com_empresas(caminho: Path, quantas: int = 3, user_version: int = 0) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(caminho)
    conexao.execute("CREATE TABLE IF NOT EXISTS empresas (id INTEGER PRIMARY KEY, nome TEXT)")
    conexao.executemany("INSERT INTO empresas (nome) VALUES (?)", [(f"empresa {i}",) for i in range(quantas)])
    if user_version:
        conexao.execute(f"PRAGMA user_version = {user_version}")
    conexao.commit()
    conexao.close()


def contar(caminho: Path, tabela: str = "empresas") -> int:
    conexao = sqlite3.connect(caminho)
    try:
        return conexao.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
    finally:
        conexao.close()


def sha(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def foto(pasta: Path) -> dict[str, str]:
    return {p.relative_to(pasta).as_posix(): sha(p) for p in sorted(pasta.rglob("*")) if p.is_file()}


@pytest.fixture
def inicializado(tmp_path: Path) -> tuple[Path, Path]:
    pasta, dados = projeto(tmp_path / "projeto"), tmp_path / "dados"
    assert chamar(pasta, dados, "inicializar", identidade=OFICIAL)["ok"]
    conexao = sqlite3.connect(dados / "base" / "empresas.db")
    conexao.execute("CREATE TABLE empresas (id INTEGER PRIMARY KEY, nome TEXT)")
    conexao.executemany("INSERT INTO empresas (nome) VALUES (?)", [("a",), ("b",)])
    conexao.commit()
    conexao.close()
    return pasta, dados


# -- validar e inicializar ------------------------------------------------------------------------------------------

def test_sem_dados_validar_diz_sem_dados_e_inicializar_cria_com_a_identidade(tmp_path: Path) -> None:
    pasta, dados = projeto(tmp_path / "projeto"), tmp_path / "dados"
    vazio = chamar(pasta, dados, "validar")
    assert (vazio["ok"], vazio["codigo"], vazio["dados_presentes"]) == (False, "DADOS_SEM_DADOS", False)

    feito = chamar(pasta, dados, "inicializar", identidade=OFICIAL)
    assert feito["ok"] and (feito["identidade"], feito["estrutura"], feito["dados_presentes"]) == (OFICIAL, 1, True)
    banco = dados / "base" / "empresas.db"
    assert dados_sqlite.ler_marca(banco) == (OFICIAL, 1)
    assert sqlite3.connect(banco).execute("PRAGMA user_version").fetchone()[0] == 1

    lido = chamar(pasta, dados, "validar", identidade=OFICIAL)
    assert lido["ok"] and lido["identidade"] == OFICIAL
    assert any(v["nome"].endswith("integridade") and v["ok"] for v in lido["verificacoes"])


def test_identidade_diferente(inicializado: tuple[Path, Path]) -> None:
    pasta, dados = inicializado
    assert chamar(pasta, dados, "validar", identidade=OUTRA)["codigo"] == "DADOS_IDENTIDADE_DIFERENTE"
    outra = chamar(pasta, dados, "inicializar", identidade=OUTRA)
    assert outra["codigo"] == "DADOS_IDENTIDADE_DIFERENTE"
    assert dados_sqlite.ler_marca(dados / "base" / "empresas.db")[0] == OFICIAL
    assert contar(dados / "base" / "empresas.db") == 2
    # A mesma identidade: nada muda (o Portal pode pedir de novo).
    antes = foto(dados)
    mesma = chamar(pasta, dados, "inicializar", identidade=OFICIAL)
    assert mesma["ok"] and foto(dados) == antes
    # Sem dizer a identidade, com dados já inicializados: recusa.
    assert chamar(pasta, dados, "inicializar")["codigo"] == "DADOS_JA_EXISTEM"


def test_estrutura_maior_ou_menor_que_a_da_versao(tmp_path: Path) -> None:
    dados = tmp_path / "dados"
    assert chamar(projeto(tmp_path / "v2", estrutura=2), dados, "inicializar", identidade=OFICIAL)["ok"]
    antiga = chamar(projeto(tmp_path / "v1", estrutura=1), dados, "validar", identidade=OFICIAL)
    assert antiga["codigo"] == "DADOS_ESTRUTURA_INCOMPATIVEL" and antiga["estrutura"] == 2
    nova = chamar(projeto(tmp_path / "v3", estrutura=3), dados, "validar", identidade=OFICIAL)
    assert nova["codigo"] == "DADOS_MIGRACAO_PENDENTE"


def test_inicializar_adota_dados_sem_identidade_sem_mexer_no_resto(tmp_path: Path) -> None:
    pasta, dados = projeto(tmp_path / "projeto", estrutura=4), tmp_path / "dados"
    banco = dados / "base" / "empresas.db"
    banco_com_empresas(banco, quantas=5)
    linhas = sqlite3.connect(banco).execute("SELECT id, nome FROM empresas ORDER BY id").fetchall()
    sem_identidade = chamar(pasta, dados, "validar", identidade=OFICIAL)
    assert sem_identidade["codigo"] == "DADOS_IDENTIDADE_DIFERENTE" and "adot" in sem_identidade["mensagem"]

    adotado = chamar(pasta, dados, "inicializar", identidade=OFICIAL)
    assert adotado["ok"], adotado
    assert any("adot" in (v["detalhe"] or "") for v in adotado["verificacoes"])
    assert (adotado["identidade"], adotado["estrutura"]) == (OFICIAL, 4)  # user_version 0: a do manifesto
    assert sqlite3.connect(banco).execute("SELECT id, nome FROM empresas ORDER BY id").fetchall() == linhas
    assert chamar(pasta, dados, "validar", identidade=OFICIAL)["ok"]


def test_adocao_mantem_o_user_version_que_o_banco_ja_tem(tmp_path: Path) -> None:
    pasta, dados = projeto(tmp_path / "projeto", estrutura=4), tmp_path / "dados"
    banco_com_empresas(dados / "base" / "empresas.db", user_version=3)
    adotado = chamar(pasta, dados, "inicializar", identidade=OFICIAL)
    assert adotado["ok"] and adotado["estrutura"] == 3
    assert chamar(pasta, dados, "validar", identidade=OFICIAL)["codigo"] == "DADOS_MIGRACAO_PENDENTE"


# -- backup ---------------------------------------------------------------------------------------------------------

def test_backup_consistente_com_outra_conexao_gravando(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    pasta, dados = inicializado
    banco = dados / "base" / "empresas.db"
    parar = threading.Event()

    def gravar() -> None:  # cada transação grava duas linhas: uma cópia pela metade teria um número ímpar
        conexao = sqlite3.connect(banco, timeout=30)
        while not parar.is_set():
            with conexao:
                conexao.execute("INSERT INTO empresas (nome) VALUES ('par 1')")
                conexao.execute("INSERT INTO empresas (nome) VALUES ('par 2')")
        conexao.close()

    gravador = threading.Thread(target=gravar)
    gravador.start()
    try:
        resultados = [chamar(pasta, dados, "backup", arquivo=tmp_path / f"b{i}.zip") for i in range(4)]
    finally:
        parar.set()
        gravador.join()
    for i, resultado in enumerate(resultados):
        assert resultado["ok"], resultado
        arquivo = tmp_path / f"b{i}.zip"
        assert resultado["arquivo"] == {"caminho": str(arquivo), "tamanho": arquivo.stat().st_size, "sha256": sha(arquivo)}
        with zipfile.ZipFile(arquivo) as zipado:
            indice = json.loads(zipado.read("conjunto.json"))
            copia = tmp_path / f"copia{i}.db"
            copia.write_bytes(zipado.read("dados/base/empresas.db"))
        assert indice["formato"] == "biason-backup/1" and indice["identidade"] == OFICIAL and indice["estrutura"] == 1
        assert indice["arquivos"][0]["sha256"] == sha(copia)
        assert dados_sqlite.integridade(copia)[0]
        assert contar(copia) % 2 == 0


def test_backup_nunca_grava_por_cima(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    pasta, dados = inicializado
    (tmp_path / "existe.zip").write_bytes(b"x")
    assert chamar(pasta, dados, "backup", arquivo=tmp_path / "existe.zip")["codigo"] == "DADOS_PEDIDO_INVALIDO"
    assert (tmp_path / "existe.zip").read_bytes() == b"x"


# -- restaurar ------------------------------------------------------------------------------------------------------

def test_restaurar_recusa_dados_existentes_sem_substituir(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    pasta, dados = inicializado
    assert chamar(pasta, dados, "backup", arquivo=tmp_path / "b.zip")["ok"]
    antes = foto(dados)
    recusa = chamar(pasta, dados, "restaurar", arquivo=tmp_path / "b.zip")
    assert recusa["codigo"] == "DADOS_JA_EXISTEM" and foto(dados) == antes
    # Com --substituir (o Portal fez a proteção antes): troca e confere.
    conexao = sqlite3.connect(dados / "base" / "empresas.db")
    conexao.execute("INSERT INTO empresas (nome) VALUES ('depois do backup')")
    conexao.commit()
    conexao.close()
    feito = chamar(pasta, dados, "restaurar", arquivo=tmp_path / "b.zip", identidade=OFICIAL, substituir=True)
    assert feito["ok"] and feito["identidade"] == OFICIAL
    assert contar(dados / "base" / "empresas.db") == 2
    assert not [p.name for p in dados.iterdir() if p.name.startswith((".restaurando-", ".antigo-"))]


def test_nova_identidade_na_copia_independente(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    pasta, dados = inicializado
    assert chamar(pasta, dados, "backup", arquivo=tmp_path / "b.zip")["ok"]
    outra_maquina = tmp_path / "dados-da-copia"
    copia = chamar(pasta, outra_maquina, "restaurar", arquivo=tmp_path / "b.zip", identidade=OFICIAL, nova_identidade=COPIA)
    assert copia["ok"] and copia["identidade"] == COPIA
    assert dados_sqlite.ler_marca(outra_maquina / "base" / "empresas.db") == (COPIA, 1)
    assert contar(outra_maquina / "base" / "empresas.db") == 2
    assert chamar(pasta, outra_maquina, "validar", identidade=OFICIAL)["codigo"] == "DADOS_IDENTIDADE_DIFERENTE"
    # A oficial continua com a sua.
    assert dados_sqlite.ler_marca(dados / "base" / "empresas.db")[0] == OFICIAL
    # A cópia nunca recebe a identidade oficial como "nova".
    igual = chamar(pasta, tmp_path / "x", "restaurar", arquivo=tmp_path / "b.zip", identidade=OFICIAL,
                   nova_identidade=OFICIAL)
    assert igual["codigo"] == "DADOS_PEDIDO_INVALIDO"
    # Backup de outro conjunto não entra como se fosse o oficial.
    errado = chamar(pasta, tmp_path / "y", "restaurar", arquivo=tmp_path / "b.zip", identidade=OUTRA)
    assert errado["codigo"] == "DADOS_IDENTIDADE_DIFERENTE" and not (tmp_path / "y" / "base").exists()


def test_backup_alterado_e_recusado_sem_tocar_nos_dados(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    pasta, dados = inicializado
    assert chamar(pasta, dados, "backup", arquivo=tmp_path / "b.zip")["ok"]
    alterado = tmp_path / "alterado.zip"
    with zipfile.ZipFile(tmp_path / "b.zip") as origem, zipfile.ZipFile(alterado, "w") as destino:
        for nome in origem.namelist():
            conteudo = origem.read(nome)
            if nome == "dados/base/empresas.db":
                conteudo = conteudo[:-1] + bytes([conteudo[-1] ^ 0xFF])  # um byte trocado, mesmo tamanho
            destino.writestr(nome, conteudo)
    antes = foto(dados)
    recusa = chamar(pasta, dados, "restaurar", arquivo=alterado, substituir=True)
    assert recusa["codigo"] == "DADOS_INTEGRIDADE" and "SHA-256" in recusa["mensagem"]
    assert foto(dados) == antes
    assert chamar(pasta, dados, "testar_backup", arquivo=alterado)["codigo"] == "DADOS_INTEGRIDADE"


def test_testar_backup_nao_toca_nos_dados_reais(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    pasta, dados = inicializado
    assert chamar(pasta, dados, "backup", arquivo=tmp_path / "b.zip")["ok"]
    antes = foto(dados)
    teste = chamar(pasta, dados, "testar_backup", arquivo=tmp_path / "b.zip", identidade=OFICIAL)
    assert teste["ok"], teste
    assert (teste["identidade"], teste["estrutura"], teste["dados_presentes"]) == (OFICIAL, 1, True)
    assert teste["arquivo"]["sha256"] == sha(tmp_path / "b.zip")
    assert any(v["nome"].startswith("validar: ") for v in teste["verificacoes"])
    assert foto(dados) == antes and os.environ.get(PASTA_DE_DADOS) != str(dados)
    assert chamar(pasta, dados, "testar_backup", arquivo=tmp_path / "b.zip", identidade=OUTRA)["codigo"] == \
        "DADOS_IDENTIDADE_DIFERENTE"


# -- importar um banco de fora --------------------------------------------------------------------------------------

def test_importar_um_banco_solto_sem_mudar_a_origem(tmp_path: Path) -> None:
    pasta, dados = projeto(tmp_path / "projeto", estrutura=2), tmp_path / "dados"
    origem = tmp_path / "trazido" / "empresas_antigas.sqlite"
    banco_com_empresas(origem, quantas=7)
    sha_antes = sha(origem)
    feito = chamar(pasta, dados, "restaurar", arquivo=origem, identidade=OFICIAL)
    assert feito["ok"], feito
    assert (feito["identidade"], feito["estrutura"]) == (OFICIAL, 2)
    assert contar(dados / "base" / "empresas.db") == 7
    assert sha(origem) == sha_antes and not origem.with_name(origem.name + "-journal").exists()
    copia = chamar(pasta, tmp_path / "copia", "restaurar", arquivo=origem, identidade=OFICIAL, nova_identidade=COPIA)
    assert copia["ok"] and copia["identidade"] == COPIA and sha(origem) == sha_antes


def test_importar_uma_pasta_com_varios_bancos(tmp_path: Path) -> None:
    pasta = projeto(tmp_path / "projeto", arquivos="[base/empresas.db, base/notas.db, anexos/]")
    dados, origem = tmp_path / "dados", tmp_path / "pasta-antiga"
    banco_com_empresas(origem / "base" / "empresas.db", quantas=2)
    banco_com_empresas(origem / "base" / "notas.db", quantas=4)
    (origem / "anexos").mkdir()
    (origem / "anexos" / "nota.pdf").write_bytes(b"%PDF-1.4 teste")
    antes = foto(origem)
    feito = chamar(pasta, dados, "restaurar", arquivo=origem, identidade=OFICIAL)
    assert feito["ok"], feito
    assert dados_sqlite.ler_marca(dados / "base" / "notas.db") == (OFICIAL, 1)
    assert json.loads((dados / "portal-conjunto.json").read_text(encoding="utf-8"))["identidade"] == OFICIAL
    assert (dados / "anexos" / "nota.pdf").read_bytes() == b"%PDF-1.4 teste"
    assert foto(origem) == antes
    # O backup do conjunto inteiro é um zip só, e volta igual noutra pasta.
    assert chamar(pasta, dados, "backup", arquivo=tmp_path / "b.zip")["ok"]
    with zipfile.ZipFile(tmp_path / "b.zip") as zipado:
        caminhos = sorted(a["caminho"] for a in json.loads(zipado.read("conjunto.json"))["arquivos"])
    assert caminhos == ["anexos/nota.pdf", "base/empresas.db", "base/notas.db", "portal-conjunto.json"]
    teste = chamar(pasta, dados, "testar_backup", arquivo=tmp_path / "b.zip", identidade=OFICIAL)
    assert teste["ok"], teste


def test_importar_banco_corrompido_nao_troca_nada(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    pasta, dados = inicializado
    origem = tmp_path / "quebrado.db"
    banco_com_empresas(origem, quantas=2000)
    bruto = bytearray(origem.read_bytes())
    for i in range(4096, 4096 + 300):  # estraga o cabeçalho e os ponteiros da segunda página
        bruto[i] = 0xAB
    origem.write_bytes(bytes(bruto))
    antes = foto(dados)
    recusa = chamar(pasta, dados, "restaurar", arquivo=origem, identidade=OFICIAL, substituir=True)
    assert recusa["codigo"] == "DADOS_INTEGRIDADE", recusa
    assert foto(dados) == antes


# -- migrar ---------------------------------------------------------------------------------------------------------

def test_migracao_em_passos_com_backup_de_protecao(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    _, dados = inicializado
    pasta = projeto(tmp_path / "versao-3", estrutura=3)
    pendente = chamar(pasta, dados, "validar", identidade=OFICIAL)
    assert pendente["codigo"] == "DADOS_MIGRACAO_PENDENTE"

    migrado = chamar(pasta, dados, "migrar", identidade=OFICIAL)
    assert migrado["ok"], migrado
    assert (migrado["identidade"], migrado["estrutura"]) == (OFICIAL, 3)
    banco = dados / "base" / "empresas.db"
    assert dados_sqlite.ler_marca(banco) == (OFICIAL, 3)
    assert sqlite3.connect(banco).execute("PRAGMA user_version").fetchone()[0] == 3
    assert "ativa" in [c[1] for c in sqlite3.connect(banco).execute("PRAGMA table_info(empresas)")]
    protecao = Path(migrado["arquivo"]["caminho"])
    assert protecao.parent == dados / ".protecao" and protecao.is_file()
    assert migrado["arquivo"]["sha256"] == sha(protecao)
    with zipfile.ZipFile(protecao) as zipado:
        assert json.loads(zipado.read("conjunto.json"))["estrutura"] == 1  # o estado de antes
    assert chamar(pasta, dados, "validar", identidade=OFICIAL)["ok"]
    # De novo: já está na estrutura, nada a fazer.
    assert chamar(pasta, dados, "migrar")["ok"]
    # A versão antiga não roda sobre os dados novos.
    assert chamar(projeto(tmp_path / "versao-1"), dados, "validar")["codigo"] == "DADOS_ESTRUTURA_INCOMPATIVEL"


def test_passo_que_falha_volta_inteiro(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    _, dados = inicializado
    pasta = projeto(tmp_path / "versao-3", estrutura=3, dados_py=MIGRACOES.replace("FALHAR_NA_3 = False",
                                                                                   "FALHAR_NA_3 = True"))
    falhou = chamar(pasta, dados, "migrar")
    assert falhou["codigo"] == "DADOS_ROTINA_FALHOU" and "passo 3 quebrou" in falhou["mensagem"]
    assert Path(falhou["arquivo"]["caminho"]).is_file()  # a proteção fica
    banco = dados / "base" / "empresas.db"
    assert dados_sqlite.ler_marca(banco)[1] == 2  # o passo 2 ficou; o 3 voltou inteiro
    assert "historico" not in [r[0] for r in sqlite3.connect(banco).execute("SELECT name FROM sqlite_master")]


def test_migrar_sem_protecao_e_recusado(inicializado: tuple[Path, Path], tmp_path: Path) -> None:
    _, dados = inicializado
    pasta = projeto(tmp_path / "versao-2", estrutura=2)
    m = Manutencao("migrar", pasta, {"persistencia": {"tipo": "banco_local", "tecnologia": "sqlite", "estrutura": 2,
                                                      "arquivos": ["base/empresas.db"]}}, dados)
    with pytest.raises(ErroDosDados) as erro:
        m.aplicar_migracoes({2: lambda conexao: None})
    assert "proteção" in erro.value.mensagem
    assert dados_sqlite.ler_marca(dados / "base" / "empresas.db")[1] == 1
    sem_backup = projeto(tmp_path / "sem-backup", estrutura=2, rotinas=ROTINAS_PRONTAS.replace(
        f"  backup: {PADRAO}:backup\n", ""))
    assert chamar(sem_backup, dados, "migrar")["codigo"] == "DADOS_ROTINA_AUSENTE"


# -- regras que valem para qualquer rotina ---------------------------------------------------------------------------

def test_rotina_ausente_excecao_sem_valor_sensivel_e_sem_pasta_de_dados(tmp_path: Path) -> None:
    sem_rotinas = projeto(tmp_path / "a", rotinas="")
    assert chamar(sem_rotinas, tmp_path / "dados", "backup", arquivo=tmp_path / "b.zip")["codigo"] == "DADOS_ROTINA_AUSENTE"
    assert chamar(sem_rotinas, tmp_path / "dados", "testar_backup", arquivo=tmp_path / "b.zip")["codigo"] == \
        "DADOS_ROTINA_AUSENTE"

    quebra = projeto(tmp_path / "b", rotinas="manutencao:\n  diagnosticar: {pacote}.dados:diagnosticar\n",
                     dados_py="import os\n\n\ndef diagnosticar(m):\n    print('isto não vai para o resultado')\n"
                              "    raise ValueError('falhou com ' + os.environ['SENHA_DO_BANCO'])\n")
    valor = "valor-que-nao-pode-aparecer"
    os.environ["SENHA_DO_BANCO"] = valor  # a rotina lê do ambiente do processo, como na máquina
    try:
        resultado = rodar("diagnosticar", quebra, ambiente={**os.environ, PASTA_DE_DADOS: str(tmp_path / "dados")})
    finally:
        del os.environ["SENHA_DO_BANCO"]
    assert resultado["ok"] is False and resultado["codigo"] == "DADOS_ROTINA_FALHOU"
    assert "ValueError: falhou com ***" in resultado["mensagem"] and valor not in json.dumps(resultado)

    sem_pasta = rodar("validar", projeto(tmp_path / "c"), ambiente={})
    assert sem_pasta["codigo"] == "DADOS_PEDIDO_INVALIDO" and PASTA_DE_DADOS in sem_pasta["mensagem"]
    assert rodar("validar", projeto(tmp_path / "d"), identidade="nao-e-uuid",
                 ambiente={PASTA_DE_DADOS: str(tmp_path)})["codigo"] == "DADOS_PEDIDO_INVALIDO"


def test_so_arquivos_com_a_marca_na_raiz(tmp_path: Path) -> None:
    pasta = projeto(tmp_path / "projeto", tipo="arquivos", tecnologia="arquivos", arquivos="[planilhas/, estado.json]")
    dados = tmp_path / "dados"
    assert chamar(pasta, dados, "inicializar", identidade=OFICIAL)["ok"]
    assert json.loads((dados / "portal-conjunto.json").read_text(encoding="utf-8"))["identidade"] == OFICIAL
    (dados / "planilhas" / "a.xlsx").write_bytes(b"planilha")
    (dados / "estado.json").write_text("{}", encoding="utf-8")
    assert chamar(pasta, dados, "backup", arquivo=tmp_path / "b.zip")["ok"]
    (dados / "planilhas" / "a.xlsx").write_bytes(b"mudou")
    (dados / "planilhas" / "nova.xlsx").write_bytes(b"nova")
    assert chamar(pasta, dados, "restaurar", arquivo=tmp_path / "b.zip", identidade=OFICIAL, substituir=True)["ok"]
    assert sorted(p.name for p in (dados / "planilhas").iterdir()) == ["a.xlsx"]
    assert (dados / "planilhas" / "a.xlsx").read_bytes() == b"planilha"
    assert chamar(pasta, dados, "validar", identidade=OFICIAL)["ok"]


# -- a linha de comando, como o Agent chama -------------------------------------------------------------------------

def test_linha_de_comando_ponta_a_ponta(tmp_path: Path) -> None:
    pasta = projeto(tmp_path / "projeto", rotinas=ROTINAS_PRONTAS + "  diagnosticar: {pacote}.dados:diagnosticar\n",
                    dados_py=MIGRACOES + "\n\ndef diagnosticar(m):\n    print('barulho na saída padrão')\n"
                                         "    m.conferir('tudo certo', True, 'ok')\n")
    dados = tmp_path / "dados"
    ambiente = {**os.environ, PASTA_DE_DADOS: str(dados), "PYTHONPATH": str(RAIZ_SDK)}

    def cli(*argumentos: str) -> tuple[int, dict]:
        rodada = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "portal_automacoes", "manutencao",
                                 *argumentos, "--json"], capture_output=True, env=ambiente, cwd=str(tmp_path),
                                timeout=120, check=False)
        return rodada.returncode, json.loads(rodada.stdout.decode("utf-8"))

    codigo, vazio = cli("validar", str(pasta), "--identidade", OFICIAL)
    assert (codigo, vazio["codigo"]) == (1, "DADOS_SEM_DADOS")
    codigo, feito = cli("inicializar", str(pasta), "--identidade", OFICIAL)
    assert codigo == 0 and feito["ok"] and feito["identidade"] == OFICIAL
    codigo, lido = cli("validar", str(pasta), "--identidade", OFICIAL)
    assert codigo == 0 and lido["estrutura"] == 1
    codigo, backup = cli("backup", str(pasta), "--arquivo", str(tmp_path / "b.zip"))
    assert codigo == 0 and backup["arquivo"]["sha256"] == sha(tmp_path / "b.zip")
    codigo, recusa = cli("restaurar", str(pasta), "--arquivo", str(tmp_path / "b.zip"))
    assert (codigo, recusa["codigo"]) == (1, "DADOS_JA_EXISTEM")
    codigo, copia = cli("restaurar", str(pasta), "--arquivo", str(tmp_path / "b.zip"), "--substituir",
                        "--identidade", OFICIAL, "--nova-identidade", COPIA)
    assert codigo == 0 and copia["identidade"] == COPIA
    codigo, diagnostico = cli("diagnosticar", str(pasta))  # o print da rotina não estraga o JSON
    assert codigo == 0 and diagnostico["verificacoes"] == [{"nome": "tudo certo", "ok": True, "detalhe": "ok"}]
    banco_com_empresas(dados / "base" / "empresas.db")  # a automação rodou e criou a tabela que o passo 2 muda
    codigo, migrar = cli("migrar", str(pasta), "--estrutura-alvo", "2")
    assert codigo == 0 and migrar["estrutura"] == 2 and Path(migrar["arquivo"]["caminho"]).is_file()


def test_importar_um_zip_comum_com_os_bancos_pelo_nome_ou_pelo_caminho(tmp_path: Path) -> None:
    """0.13.1: a tela do Portal empacota os bancos escolhidos ou arrastados num .zip comum (sem o índice do backup). Vale
    pelo caminho declarado ou só pelo nome; o banco que não veio fica como está; zip sem nenhum declarado é recusado."""
    pasta = projeto(tmp_path / "projeto", arquivos="[base/empresas.db, base/notas.db]")
    dados = tmp_path / "dados"
    banco_com_empresas(tmp_path / "soltos" / "empresas.db", quantas=3)
    banco_com_empresas(tmp_path / "soltos" / "notas.db", quantas=5)
    so_um = tmp_path / "so-um.zip"
    with zipfile.ZipFile(so_um, "w") as zipado:
        zipado.write(tmp_path / "soltos" / "empresas.db", "empresas.db")  # só o nome
    feito = chamar(pasta, dados, "restaurar", arquivo=so_um, identidade=OFICIAL)
    assert feito["ok"], json.dumps(feito, ensure_ascii=False)
    assert contar(dados / "base" / "empresas.db") == 3
    assert dados_sqlite.ler_marca(dados / "base" / "notas.db")[0] == OFICIAL  # não veio: nasceu vazio, com a identidade

    os_dois = tmp_path / "envio.dump"  # o nome com que o Agent grava o que veio do Portal
    with zipfile.ZipFile(os_dois, "w") as zipado:
        zipado.write(tmp_path / "soltos" / "empresas.db", "base/empresas.db")
        zipado.write(tmp_path / "soltos" / "notas.db", "base/notas.db")
    outra = chamar(pasta, tmp_path / "dados2", "restaurar", arquivo=os_dois, identidade=OFICIAL)
    assert outra["ok"], outra
    assert contar(tmp_path / "dados2" / "base" / "notas.db") == 5

    nada = tmp_path / "nada.zip"
    with zipfile.ZipFile(nada, "w") as zipado:
        zipado.writestr("leia-me.txt", "nada aqui")
    recusa = chamar(pasta, tmp_path / "dados3", "restaurar", arquivo=nada, identidade=OFICIAL)
    assert recusa["codigo"] == "DADOS_PEDIDO_INVALIDO" and "base/empresas.db" in recusa["mensagem"]
