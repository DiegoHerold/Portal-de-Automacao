"""O cadastro declarado alimenta os itens sem uma segunda importação manual."""
import sqlite3
from types import SimpleNamespace

import pytest

from modules.catalog.domain.manifest import ItemSpec
from modules.catalog.infrastructure.cadastro_sqlite import ler_cadastro_db
from modules.storage.dados.aplicacao import ServicoDeDados


SPEC = ItemSpec(label="Parcelamento", key="chave", label_attribute="empresa", attributes_schema={
    "type": "object", "required": ["empresa"], "properties": {
        "empresa": {"type": "string"}, "copiar_express": {"type": "boolean"}}})


def banco(tmp_path, tabela="parcelamentos"):
    arquivo = tmp_path / "cadastro.db"
    with sqlite3.connect(arquivo) as con:
        con.execute(f"CREATE TABLE {tabela} (chave TEXT, empresa TEXT, copiar_express INTEGER)")
        con.execute(f"INSERT INTO {tabela} VALUES ('001.SIEFPAR.123', 'Empresa Exemplo', 1)")
    return arquivo


@pytest.mark.parametrize("tabela", ["parcelamentos", "empresas"])
def test_cadastro_preserva_chave_nome_e_decisao_sem_mudar_original(tmp_path, tabela):
    arquivo = banco(tmp_path, tabela)
    antes = arquivo.read_bytes()
    assert ler_cadastro_db(antes, SPEC) == [{
        "chave": "001.SIEFPAR.123", "rotulo": "Empresa Exemplo", "grupo": None, "ativo": True,
        "atributos": {"empresa": "Empresa Exemplo", "copiar_express": True}}]
    assert arquivo.read_bytes() == antes


def test_nao_escolhe_tabela_ambigua(tmp_path):
    arquivo = banco(tmp_path)
    with sqlite3.connect(arquivo) as con:
        con.execute("CREATE TABLE outro AS SELECT * FROM parcelamentos")
    with pytest.raises(ValueError, match="única tabela"):
        ler_cadastro_db(arquivo.read_bytes(), SPEC)


@pytest.mark.parametrize("conteudo", [b"nao sqlite", b"SQLite format 3\x00" + b"x" * 200])
def test_banco_invalido_devolve_motivo(conteudo):
    with pytest.raises(ValueError, match="SQLite"):
        ler_cadastro_db(conteudo, SPEC)


def servico(conteudo):
    chamadas = []
    extraidos = []
    def extrair(envio_id, nome, limite):
        extraidos.append(nome)
        return conteudo if nome == "cadastro_parcelamentos.db" else None
    def cadastrar(automation_id, bruto, ator_id):
        chamadas.append((automation_id, ler_cadastro_db(bruto, SPEC), ator_id))
        return {"criados": 1, "alterados": 0, "iguais": 0}
    repo = SimpleNamespace(conjunto_por_id=lambda *_: SimpleNamespace(automation_id=49))
    s = ServicoDeDados(repo, envios=SimpleNamespace(extrair=extrair), cadastro=cadastrar)
    s.declaracao = lambda _: (SimpleNamespace(arquivos=("cadastro_parcelamentos.db", "resultados/")), None)
    return s, chamadas, extraidos


def test_importacao_dados_usa_banco_declarado_e_chama_catalog(tmp_path):
    s, chamadas, extraidos = servico(banco(tmp_path).read_bytes())
    assert s._cadastro_do_envio(49, "envio", 7) == {"criados": 1, "alterados": 0, "iguais": 0}
    assert extraidos == ["cadastro_parcelamentos.db"]
    assert chamadas[0][0] == 49 and chamadas[0][2] == 7
    assert chamadas[0][1][0]["rotulo"] == "Empresa Exemplo"


@pytest.mark.parametrize("anterior, esperado", [(None, 1), ({"erro": "antigo"}, 1),
    ({"criados": 1, "alterados": 0, "iguais": 0}, 0)])
def test_conclusao_repete_cadastro_com_erro_e_preserva_sucesso(tmp_path, anterior, esperado):
    s, chamadas, _ = servico(banco(tmp_path).read_bytes())
    operacao = SimpleNamespace(argumentos={"cadastro": anterior}, conjunto_id="dados", pedido_por=7)
    s._atualizar_cadastro(operacao, "envio")
    assert len(chamadas) == esperado
    assert operacao.argumentos["cadastro"] == {"criados": 1, "alterados": 0, "iguais": 0}
