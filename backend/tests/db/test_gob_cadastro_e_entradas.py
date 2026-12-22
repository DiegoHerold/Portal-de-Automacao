"""O banco declarado cria/atualiza itens e a versão sem data não exige competência antiga."""
import io
import json
import sqlite3
import zipfile

from sqlalchemy import text

from modules.catalog.domain.formulario import Campo
from modules.catalog.infrastructure.repositories.sqlalchemy_itens import SqlAlchemyItemRegistry
from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
from tests.db.semente import automacao
from tests.db.test_dados_da_automacao import _versao, _persistencia, _maquina, _inventario, API


def test_dados_do_gob_cadastram_e_atualizam_itens_sem_segunda_importacao(cliente, sessao, tmp_path):
    versao = _versao(sessao)
    _persistencia(sessao, versao)
    sessao.execute(text("UPDATE automation_versions SET manifest = manifest || CAST(:m AS jsonb) WHERE id=:v"),
        {"v": versao.version_id, "m": json.dumps({"items": {"key": "chave", "label": "Parcelamento",
            "label_attribute": "empresa", "attributes_schema": {"type": "object", "required": ["empresa"],
                "properties": {"empresa": {"type": "string"}, "copiar_express": {"type": "boolean"}}}}})})
    sessao.execute(text("UPDATE automation_versions SET manifest = jsonb_set(manifest, '{persistencia,arquivos}', "
        "CAST(:a AS jsonb)) WHERE id=:v"), {"v": versao.version_id, "a": json.dumps(["cadastro_parcelamentos.db"])})
    sessao.commit()
    ag, _ = _maquina(cliente, sessao)
    _inventario(sessao, ag)
    base = f"{API}/automations/{versao.automation_id}/dados"
    itens = f"{API}/automations/{versao.automation_id}/itens"
    arquivo = tmp_path / "cadastro_parcelamentos.db"
    with sqlite3.connect(arquivo) as con:
        con.execute("CREATE TABLE parcelamentos (chave TEXT, empresa TEXT, copiar_express INTEGER)")
        con.execute("INSERT INTO parcelamentos VALUES ('001.SIEFPAR.123', 'Empresa Exemplo', 1)")

    def importar():
        pacote = io.BytesIO()
        with zipfile.ZipFile(pacote, "w") as z:
            z.writestr("cadastro_parcelamentos.db", arquivo.read_bytes())
        conteudo = pacote.getvalue()
        envio = cliente.post(f"{base}/envios", json={"nome": "dados.zip", "tamanho": len(conteudo)}).json()["id"]
        assert cliente.put(f"{base}/envios/{envio}?inicio=0", content=conteudo,
            headers={"Content-Type": "application/octet-stream"}).status_code == 200
        assert cliente.post(f"{base}/envios/{envio}/concluir").status_code == 200
        resposta = cliente.put(f"{base}/preparacao", json={"maquina_id": ag.machine_id, "tipo": "importar", "envio_id": envio})
        assert resposta.status_code == 200, resposta.text
        return resposta.json()["preparacao"]["cadastro"]

    assert importar() == {"criados": 1, "alterados": 0, "iguais": 0}
    lista = cliente.get(itens).json()["itens"]
    assert len(lista) == 1 and lista[0]["rotulo"] == "Empresa Exemplo"
    assert lista[0]["atributos"]["copiar_express"] is True
    with sqlite3.connect(arquivo) as con:
        con.execute("UPDATE parcelamentos SET empresa='Nome Atualizado', copiar_express=0")
        con.execute("INSERT INTO parcelamentos VALUES ('002.PGFN.456', 'Outra Empresa', 1)")
    assert importar() == {"criados": 1, "alterados": 1, "iguais": 0}
    assert importar() == {"criados": 0, "alterados": 0, "iguais": 2}
    lista = {i["chave"]: i for i in cliente.get(itens).json()["itens"]}
    assert len(lista) == 2 and lista["001.SIEFPAR.123"]["rotulo"] == "Nome Atualizado"
    assert lista["001.SIEFPAR.123"]["atributos"]["copiar_express"] is False


def test_nova_versao_retira_data_antiga_mas_preserva_campos_manuais_e_dinamicos(sessao):
    automation_id, version_id = automacao(sessao)
    sessao.execute(text("UPDATE automation_versions SET manifest=manifest || CAST(:m AS jsonb) WHERE id=:v"),
        {"v": version_id, "m": json.dumps({"parametros": [{"chave": "competencia", "rotulo": "Competência",
            "tipo": "mes_ano", "obrigatorio": True}]})})
    registro = SqlAlchemyItemRegistry(sessao)
    registro.gravar_formulario(automation_id, [Campo("competencia", "Competência", "mes_ano", True, origem="automacao"),
        Campo("observacao", "Observação"), Campo("dinamico", "Dinâmico", origem="automacao")], [], "teste")
    anterior = sessao.get(CatalogAutomationVersionRecord, version_id)
    campos = {c.name: getattr(anterior, c.name) for c in CatalogAutomationVersionRecord.__table__.columns
              if c.name not in {"id", "created_at", "updated_at"}}
    campos.update(version="0.4.0", manifest={**anterior.manifest, "parametros": []})
    sessao.add(CatalogAutomationVersionRecord(**campos))
    sessao.flush()
    entrada = registro.formulario(automation_id).entrada
    assert [(c.chave, c.fora_de_uso) for c in entrada] == [
        ("competencia", True), ("observacao", False), ("dinamico", False)]


def test_executar_sem_selecao_busca_todos_os_ativos_e_recusa_recorte(cliente, sessao, tmp_path):
    from tests.db.test_fase5_painel_itens import _empresas_db
    from tests.db.semente import publicar

    from tests.db.semente import MANIFESTO
    from modules.catalog.domain.manifest import parse_automation_manifest

    automation_id, version_id = automacao(sessao)
    fonte = {**MANIFESTO, "itens": {**MANIFESTO["itens"], "nome": "Parcelamento", "juntos": True,
                                  "selecionar": False}, "parametros": []}
    manifesto, resultado = parse_automation_manifest(json.dumps(fonte))
    assert resultado.is_valid, resultado.errors
    sessao.execute(text("UPDATE automation_versions SET manifest = CAST(:m AS jsonb) WHERE id=:v"),
        {"v": version_id, "m": json.dumps(manifesto.normalized)})
    sessao.execute(text("UPDATE automation_manifests SET normalized_content=CAST(:m AS jsonb), raw_content=:r, "
        "content_hash=:h WHERE automation_version_id=:v"), {"v": version_id, "m": json.dumps(manifesto.normalized),
        "r": json.dumps(fonte), "h": manifesto.content_hash})
    sessao.commit()
    publicar(sessao, version_id)
    base = f"/api/v1/automations/{automation_id}"
    assert cliente.get(f"{base}/formulario").json()["item"]["selecionar"] is False
    vazio = cliente.post(f"{base}/itens/pedir-execucao", json={})
    assert vazio.status_code == 422 and "Nenhum item ativo" in vazio.text
    novos = cliente.post(f"{base}/itens/importar/previa", files={"arquivo": ("empresas.db", _empresas_db(tmp_path))}).json()["novos"]
    assert cliente.post(f"{base}/itens/importar", json={"itens": novos}).status_code == 200
    assert cliente.post(f"{base}/itens/pedir-execucao", json={"chaves": ["5081"]}).status_code == 422
    pedido = cliente.post(f"{base}/itens/pedir-execucao", json={})
    assert pedido.status_code == 201, pedido.text
    assert sorted(pedido.json()["itens"]) == ["5066", "5076", "5081"]
    assert len(pedido.json()["jobs"]) == 1
