"""A janela da máquina (ADR-033, Fase 5 etapa 5): a página compacta do Portal que o Portal Biason abre na máquina.

Só aquela máquina: as automações que ela roda (versão publicada assinada, pelo Agent; ou instância direta aprovada nela)
e que a pessoa vê; o que roda nela e a fila dela. Executar daqui prende cada job à máquina.
"""

from __future__ import annotations

from sqlalchemy import text

from tests.db.semente import automacao, publicar
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from modules.shared.infrastructure.contracts import validate_document
from tests.db.test_agent_execucao import _agent_com_sessao, _automacao_com_pacote, _oferecer


def test_janela_mostra_so_o_que_esta_maquina_roda_e_prende_o_executar_a_ela(cliente, sessao) -> None:
    assinada, versao_assinada, _, _, _ = _automacao_com_pacote(sessao)  # publicada e assinada: o Agent roda
    sem_assinatura, versao_sem = automacao(sessao)
    publicar(sessao, versao_sem)
    sessao.execute(text("DELETE FROM catalogo_publicacoes WHERE automation_version_id = :v"), {"v": versao_sem})
    sessao.commit()  # publicada, mas sem a publicação assinada: o Agent não roda
    ag, _ = _agent_com_sessao(cliente, sessao)
    outra, _ = _agent_com_sessao(cliente, sessao)

    janela = cliente.get(f"/api/v1/janela/{ag.agent_id}")
    assert janela.status_code == 200, janela.text
    dados = janela.json()
    assert dados["maquina"]["id"] == ag.machine_id and dados["maquina"]["executa"] is True
    ids = {a["id"] for a in dados["automacoes"]}
    assert assinada in ids and sem_assinatura not in ids, ids
    assert next(a for a in dados["automacoes"] if a["id"] == assinada)["pode_executar"] is True
    assert cliente.get("/api/v1/janela/agt_que_nao_existe").status_code == 404

    destinos = cliente.get(f"/api/v1/automations/{assinada}/itens/destinos")
    assert destinos.status_code == 200, destinos.text
    assert {ag.machine_id, outra.machine_id} <= {m["id"] for m in destinos.json()}
    sem_destinos = cliente.get(f"/api/v1/automations/{sem_assinatura}/itens/destinos")
    assert sem_destinos.status_code == 200 and sem_destinos.json() == [], sem_destinos.text

    # Executar pela janela: o mesmo pedido do Executar, preso a esta máquina.
    chave = f"J{assinada}01"
    criado = cliente.post(f"/api/v1/automations/{assinada}/itens", json={"chave": chave, "rotulo": "Empresa da janela"})
    assert criado.status_code in (201, 409), criado.text
    pedido = cliente.post(f"/api/v1/automations/{assinada}/itens/pedir-execucao",
                          json={"chaves": [chave], "parametros": {}, "maquina_id": ag.machine_id})
    assert pedido.status_code == 201, pedido.text
    jobs = [j["job_id"] for j in pedido.json()["jobs"]]
    presas = sessao.execute(text("SELECT DISTINCT required_machine_id FROM task_executions WHERE id = ANY(:j)"), {"j": jobs}).scalars().all()
    assert presas == [ag.machine_id], presas

    segundo = cliente.post(f"/api/v1/automations/{assinada}/itens/pedir-execucao",
                           json={"chaves": [chave], "parametros": {}, "maquina_id": outra.machine_id})
    assert segundo.status_code == 201, segundo.text
    assert all(not j["existente"] for j in segundo.json()["jobs"])

    # A outra máquina não vê a fila desta; a sem assinatura não roda aqui; máquina inexistente é recusada.
    assert all(j["maquina_id"] == outra.machine_id for j in cliente.get(f"/api/v1/janela/{outra.agent_id}").json()["fila"])
    assert cliente.post(f"/api/v1/automations/{sem_assinatura}/itens", json={"chave": chave, "rotulo": "x"}).status_code in (201, 409)
    for maquina, automacao_id in ((ag.machine_id, sem_assinatura), ("mch_inexistente", assinada)):
        recusa = cliente.post(f"/api/v1/automations/{automacao_id}/itens/pedir-execucao",
                              json={"chaves": [chave], "parametros": {}, "maquina_id": maquina})
        assert recusa.status_code == 422 and "não roda esta automação" in recusa.text, recusa.text
    print(f"\njanela: {len(ids)} automação(ões) que esta máquina roda; executar preso a ela ({len(jobs)} job(s))")


def test_pasta_local_registrada_so_roda_pela_janela(cliente, sessao) -> None:
    """Fase 5b: a pasta apontada na janela vira automação local desta máquina; a Fila e o Executar do Portal recusam."""
    from pathlib import Path

    ag, _ = _agent_com_sessao(cliente, sessao)
    yaml_do_eco = (Path(__file__).resolve().parents[3] / "agent" / "eco" / "automation.yaml").read_text(encoding="utf-8")
    url = f"/api/v1/janela/{ag.agent_id}/pastas"

    assert cliente.post(url, json={"pasta": "eco", "manifesto": "isto: [nao fecha"}).status_code == 422
    # YAML válido, mas de outro formato (ex.: o automation.yaml do projeto Self-healing): 422 com o motivo, nunca 500.
    outro = cliente.post(url, json={"pasta": "fap", "manifesto": "schema_version: '1.0'\nautomation:\n  name: fap\n  version: '0.1.0'\n"})
    assert outro.status_code == 422 and "não passou na conferência" in outro.text, outro.text
    criada = cliente.post(url, json={"pasta": "eco-dev", "manifesto": yaml_do_eco})
    assert criada.status_code == 201, criada.text
    local = criada.json()
    assert local["nova"] is True and local["chave"].startswith("biason.eco-local-") and "(local · " in local["nome"]
    de_novo = cliente.post(url, json={"pasta": "eco-dev", "manifesto": yaml_do_eco}).json()
    assert de_novo["automation_id"] == local["automation_id"] and de_novo["nova"] is False and de_novo["versao"] == "1.0.0-local.1"

    janela = cliente.get(f"/api/v1/janela/{ag.agent_id}").json()
    assert janela["pode_gerenciar"] is True
    assert [l["id"] for l in janela["locais"]] == [local["automation_id"]] and janela["locais"][0]["pasta"] == "eco-dev"
    assert local["automation_id"] not in {a["id"] for a in janela["automacoes"]}  # não é "do Portal"

    # O Portal não manda rodar a pasta local (S1): nem pela Fila, nem pelo Executar.
    versao = sessao.execute(text("SELECT id FROM automation_versions WHERE automation_id = :a AND status = 'published'"
                                 " ORDER BY id DESC LIMIT 1"), {"a": local["automation_id"]}).scalar_one()
    fila = cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": versao, "itens": [], "parametros": {}})
    assert fila.status_code in (409, 422) and "pasta local" in fila.text, fila.text
    executar = cliente.post(f"/api/v1/automations/{local['automation_id']}/itens/pedir-execucao", json={"chaves": [], "parametros": {}})
    assert executar.status_code == 422 and "pasta local" in executar.text, executar.text

    # Rodar pela janela (etapa 3): só com "local" e a máquina dela; vai ao Agent dela, marcada local e sem pacote.
    rodar = f"/api/v1/automations/{local['automation_id']}/itens/pedir-execucao"
    assert cliente.post(rodar, json={"chaves": [], "parametros": {}, "local": True}).status_code == 422
    outra, _ = _agent_com_sessao(cliente, sessao)
    longe = cliente.post(rodar, json={"chaves": [], "parametros": {}, "local": True, "maquina_id": outra.machine_id})
    assert longe.status_code == 422 and "não é desta máquina" in longe.text, longe.text
    pedido = cliente.post(rodar, json={"chaves": [], "parametros": {}, "local": True, "maquina_id": ag.machine_id})
    assert pedido.status_code == 201, pedido.text
    jobs = [j["job_id"] for j in pedido.json()["jobs"]]
    origem = sessao.execute(text("SELECT origin FROM orchestration_executions WHERE id = :e"), {"e": pedido.json()["execution_id"]}).scalar_one()
    assert origem == "local"
    oferta = _oferecer(sessao, *jobs)
    assert oferta["automation"]["local"] is True and "package" not in oferta, oferta
    assert validate_document("messages/portal-to-agent/execution-offer.schema.json", oferta) is None
    # Oferta comum sem pacote continua fora do contrato.
    sem_pacote = {**oferta, "automation": {k: v for k, v in oferta["automation"].items() if k != "local"}}
    assert validate_document("messages/portal-to-agent/execution-offer.schema.json", sem_pacote) is not None
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE id = ANY(:j)"), {"j": jobs})
    sessao.commit()

    assert cliente.delete(f"{url}/{local['automation_id']}").status_code == 204
    assert cliente.get(f"/api/v1/janela/{ag.agent_id}").json()["locais"] == []
    assert cliente.delete(f"{url}/{local['automation_id']}").status_code == 404

    # Tirada e apontada de novo: a mesma automação volta do arquivo (antes dava 422, a chave já existia).
    volta = cliente.post(url, json={"pasta": "eco-dev", "manifesto": yaml_do_eco})
    assert volta.status_code == 201, volta.text
    assert volta.json()["automation_id"] == local["automation_id"] and volta.json()["nova"] is True
    assert [l["id"] for l in cliente.get(f"/api/v1/janela/{ag.agent_id}").json()["locais"]] == [local["automation_id"]]
    situacao = sessao.execute(text("SELECT status, is_active FROM automations WHERE id = :a"), {"a": local["automation_id"]}).one()
    assert tuple(situacao) == ("active", True)


def test_sessao_da_janela_so_enxerga_esta_maquina(cliente, sessao) -> None:
    """Fase 5c: o login feito na janela sai com a máquina na sessão; o Portal nega, por padrão, tudo o que não é da
    janela desta máquina (outras telas, outras máquinas, outras automações), e a sessão do Portal não muda."""
    from pathlib import Path

    from modules.access.api.dependencies import get_current_user
    from modules.access.infrastructure.authentication.tokens import JwtTokenIssuer

    assinada, _, _, _, _ = _automacao_com_pacote(sessao)  # roda nesta máquina (versão assinada, Agent habilitado)
    nao_roda, _ = automacao(sessao)  # nem publicada: não roda aqui
    ag, _ = _agent_com_sessao(cliente, sessao)
    outra, _ = _agent_com_sessao(cliente, sessao)
    eco = (Path(__file__).resolve().parents[3] / "agent" / "eco" / "automation.yaml").read_text(encoding="utf-8")
    local = cliente.post(f"/api/v1/janela/{ag.agent_id}/pastas", json={"pasta": "eco", "manifesto": eco}).json()["automation_id"]
    admin = sessao.execute(text("SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id WHERE r.slug = 'admin' AND u.is_active"
                                " ORDER BY u.id LIMIT 1")).scalar_one()

    # Login de verdade (sem o admin fixo dos testes): a sessão da janela e a do Portal, da mesma pessoa.
    cliente.app.dependency_overrides.pop(get_current_user)
    janela = {"Authorization": f"Bearer {JwtTokenIssuer().create_access_token(str(admin), janela=ag.agent_id)}"}
    portal = {"Authorization": f"Bearer {JwtTokenIssuer().create_access_token(str(admin))}"}

    def status(metodo: str, caminho: str, cabecalho: dict[str, str], **kw) -> int:
        return cliente.request(metodo, f"/api/v1{caminho}", headers=cabecalho, **kw).status_code

    assert status("GET", "/auth/me", janela) == 200
    assert status("GET", f"/janela/{ag.agent_id}", janela) == 200
    assert status("GET", f"/janela/{ag.agent_id}/execucoes", janela) == 200
    assert status("GET", f"/automations/{assinada}/formulario", janela) == 200
    assert status("GET", f"/automations/{local}/formulario", janela) == 200
    negadas = [("GET", f"/janela/{outra.agent_id}"), ("GET", "/automations"), ("GET", "/painel"), ("GET", "/historico"),
               ("GET", "/users"), ("GET", f"/automations/{nao_roda}/formulario"), ("GET", "/fila"),
               ("POST", f"/janela/{outra.agent_id}/pastas"), ("GET", "/execucoes/exe_de_outra_maquina/acompanhar")]
    for metodo, caminho in negadas:
        resposta = cliente.request(metodo, f"/api/v1{caminho}", headers=janela)
        assert resposta.status_code == 403 and resposta.json()["code"] == "SESSAO_DA_JANELA", (caminho, resposta.text)
    # Executar pela janela: só para esta máquina.
    longe = cliente.post(f"/api/v1/automations/{assinada}/itens/pedir-execucao", headers=janela,
                         json={"chaves": [], "parametros": {}, "maquina_id": outra.machine_id})
    assert longe.status_code == 403 and "nesta máquina" in longe.text, longe.text
    aqui = cliente.post(f"/api/v1/automations/{local}/itens/pedir-execucao", headers=janela,
                        json={"chaves": [], "parametros": {}, "local": True, "maquina_id": ag.machine_id})
    assert aqui.status_code == 201, aqui.text
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE execution_id = :e"), {"e": aqui.json()["execution_id"]})
    sessao.commit()
    # A sessão do Portal da mesma pessoa continua inteira; login pedindo janela de máquina inexistente: 422.
    assert status("GET", "/automations", portal) == 200
    assert status("POST", "/auth/login", {}, json={"email": "x@teste.invalid", "password": "y", "janela": "agt_nao_existe"}) == 422


def test_pasta_assinada_na_janela_o_portal_pode_acionar_so_nela(cliente, sessao) -> None:
    """Fase 5c, "Assinar esta pasta": a janela lê a pasta, o Portal monta o manifesto (tipo pasta: cada arquivo e a
    entrada), a janela assina com a chave de conteúdo; conferida a cadeia, a versão é publicada e o Portal passa a poder
    pedir a pasta, só na máquina dela. A oferta vai marcada e o Agent busca o envelope pela tentativa."""
    import hashlib
    from pathlib import Path

    from modules.shared.infrastructure import confianca
    from tests.db.confianca_de_teste import AGENT, CONTEUDO, garantir_declaracao, key_id
    from tests.db.test_agent_execucao import _cabecalho

    garantir_declaracao(sessao)
    sessao.commit()
    ag, token = _agent_com_sessao(cliente, sessao)
    outra, _ = _agent_com_sessao(cliente, sessao)
    yaml_do_eco = (Path(__file__).resolve().parents[3] / "agent" / "eco" / "automation.yaml").read_text(encoding="utf-8")
    local = cliente.post(f"/api/v1/janela/{ag.agent_id}/pastas", json={"pasta": "eco", "manifesto": yaml_do_eco}).json()["automation_id"]
    versao_local = sessao.execute(text("SELECT id FROM automation_versions WHERE automation_id = :a AND status = 'published'"
                                       " ORDER BY id DESC LIMIT 1"), {"a": local}).scalar_one()
    # Sem assinatura, o Portal não pede a pasta.
    assert cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": versao_local, "itens": [], "parametros": {}}).status_code in (409, 422)

    def arquivo(caminho: str, conteudo: bytes) -> dict:
        return {"caminho": caminho, "sha256": hashlib.sha256(conteudo).hexdigest(), "tamanho": len(conteudo)}

    arquivos = [arquivo("eco/__main__.py", b"print('eco')\n"), arquivo("automation.yaml", yaml_do_eco.encode("utf-8"))]
    base = f"/api/v1/janela/{ag.agent_id}/pastas/{local}/assinatura"
    assert cliente.post(f"{base}/pedido", json={"manifesto": yaml_do_eco, "arquivos": [{"caminho": "../x", "sha256": "0" * 64, "tamanho": 1}]}).status_code == 422
    pedido = cliente.post(f"{base}/pedido", json={"manifesto": yaml_do_eco, "arquivos": arquivos})
    assert pedido.status_code == 201, pedido.text
    p = pedido.json()
    manifesto = p["manifesto"]
    assert manifesto["tipo"] == "pasta" and "pacote" not in manifesto and p["versao"].startswith("1.0.0-pasta.")
    assert manifesto["entrada"] == {"modo": "segundo_plano", "tipo": "python-module", "modulo": "eco"}
    assert [a["caminho"] for a in manifesto["arquivos"]] == ["automation.yaml", "eco/__main__.py"]
    assert p["hash_do_manifesto"] == confianca.digest(manifesto).hex() and key_id(CONTEUDO) in p["chaves_declaradas"]

    def envelope(m: dict, chave=CONTEUDO) -> dict:
        return confianca.montar_envelope(m, [{"key_id": key_id(chave), "assinatura": confianca.assinar(chave, m)}])

    # Outro conteúdo (um arquivo trocado), ou a chave de outro papel: recusado.
    trocado = {**manifesto, "arquivos": [arquivo("automation.yaml", b"outro"), manifesto["arquivos"][1]]}
    for errado in (envelope(trocado), envelope(manifesto, AGENT)):
        r = cliente.post(base, json={"versao_id": p["versao_id"], "envelope": errado})
        assert r.status_code == 422, r.text
    ok = cliente.post(base, json={"versao_id": p["versao_id"], "envelope": envelope(manifesto)})
    assert ok.status_code == 201 and ok.json()["situacao"] == "assinada", ok.text
    janela = cliente.get(f"/api/v1/janela/{ag.agent_id}").json()
    assert janela["locais"][0]["assinada"] == p["versao"] and janela["locais"][0]["pode_assinar"] is True

    # Agora o Portal pede a pasta (Executar do Portal, sem máquina): o job fica preso à máquina da pasta.
    longe = cliente.post(f"/api/v1/automations/{local}/itens/pedir-execucao", json={"chaves": [], "parametros": {}, "maquina_id": outra.machine_id})
    assert longe.status_code == 422, longe.text
    pedir = cliente.post(f"/api/v1/automations/{local}/itens/pedir-execucao", json={"chaves": [], "parametros": {}})
    assert pedir.status_code == 201, pedir.text
    jobs = [j["job_id"] for j in pedir.json()["jobs"]]
    presas = sessao.execute(text("SELECT DISTINCT required_machine_id FROM task_executions WHERE id = ANY(:j)"), {"j": jobs}).scalars().all()
    assert presas == [ag.machine_id]
    oferta = _oferecer(sessao, *jobs)
    assert oferta["automation"]["local"] is True and oferta["automation"]["pasta_assinada"] is True and "package" not in oferta
    assert validate_document("messages/portal-to-agent/execution-offer.schema.json", oferta) is None
    # O Agent busca o envelope pela tentativa (com a sessão dele).
    r = cliente.get(f"/api/v1/agent-gateway/attempts/{oferta['execution_attempt_id']}/pasta/manifesto", headers=_cabecalho(token))
    assert r.status_code == 200, r.text
    assert r.json()["manifesto"] == manifesto
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE id = ANY(:j)"), {"j": jobs})
    sessao.commit()


def test_assinatura_configurada_pela_janela_com_uma_senha(cliente, sessao, tmp_path, monkeypatch) -> None:
    """ADR-043: sem raiz no Portal, a janela cria a raiz e as chaves com uma senha só e manda a raiz com a declaração
    assinada por ela; o Portal confere uma com a outra antes de gravar a raiz (confiança no primeiro uso). Depois, a
    raiz não muda: outra raiz é recusada e a mesma declaração de novo não muda nada."""
    from cryptography.hazmat.primitives.asymmetric import ec

    from modules.shared.infrastructure import confianca
    from tests.db.confianca_de_teste import RAIZ, declaracao, garantir_declaracao, key_id, maior_sequencia

    ag, _ = _agent_com_sessao(cliente, sessao)
    arquivo = tmp_path / "raiz" / "raiz.pem"
    monkeypatch.setattr(confianca, "CAMINHO_RAIZ", arquivo)
    base = f"/api/v1/janela/{ag.agent_id}/assinatura"
    situacao = cliente.get(base).json()
    assert situacao["raiz"] is None and situacao["pode_configurar"] is True
    assert situacao["proxima_sequencia"] == maior_sequencia(sessao) + 1

    raiz, conteudo = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    pem = confianca.pem_da_chave(raiz.public_key())
    certa = declaracao(situacao["proxima_sequencia"], chaves=((conteudo, "conteudo"),), raiz=raiz)
    # A declaração não é da raiz enviada (ou a raiz é ilegível): nada é gravado.
    errada = declaracao(situacao["proxima_sequencia"], chaves=((conteudo, "conteudo"),), raiz=RAIZ)
    assert cliente.post(base, json={"raiz_pem": pem, "declaracao": errada}).status_code == 422
    assert cliente.post(base, json={"raiz_pem": "lixo", "declaracao": certa}).status_code == 422
    assert not arquivo.exists()

    r = cliente.post(base, json={"raiz_pem": pem, "declaracao": certa})
    assert r.status_code == 201 and r.json()["situacao"] == "recebida", r.text
    assert confianca.key_id(arquivo.read_text(encoding="ascii")) == key_id(raiz)
    situacao = cliente.get(base).json()
    assert situacao["raiz"]["key_id"] == key_id(raiz) and situacao["declaracao"]["valida"] is True
    assert [(c["key_id"], c["papel"]) for c in situacao["declaracao"]["chaves"]] == [(key_id(conteudo), "conteudo")]
    assert situacao["declaracao"]["chaves"][0]["chave_publica"] == confianca.pem_da_chave(conteudo.public_key())
    assert cliente.post(base, json={"raiz_pem": pem, "declaracao": certa}).status_code == 200  # já valia

    # Outra raiz não troca a que vale.
    outra = ec.generate_private_key(ec.SECP256R1())
    r = cliente.post(base, json={"raiz_pem": confianca.pem_da_chave(outra.public_key()),
                                 "declaracao": declaracao(situacao["proxima_sequencia"], chaves=((conteudo, "conteudo"),), raiz=outra)})
    assert r.status_code == 409 and confianca.key_id(arquivo.read_text(encoding="ascii")) == key_id(raiz)
    assert sessao.execute(text("SELECT count(*) FROM audit_events WHERE action = 'publicacao.raiz_criada'")).scalar() >= 1

    monkeypatch.undo()
    garantir_declaracao(sessao)  # a cadeia de teste volta a valer para os outros testes


def test_janela_fica_conectada_com_o_lembrete_que_guardou(cliente, sessao) -> None:
    """ADR-044: o login da janela devolve um lembrete (a janela guarda cifrado pela conta do Windows); com ele, a janela
    entra sozinha de novo, só nesta máquina. Cada lembrete vale uma vez (sai outro), e "Sair" o esquece."""
    from modules.access.api.acesso import acesso
    from modules.access.infrastructure.authentication.tokens import JwtTokenIssuer

    ag, _ = _agent_com_sessao(cliente, sessao)
    outra, _ = _agent_com_sessao(cliente, sessao)
    admin = sessao.execute(text("SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id WHERE r.slug = 'admin' AND u.is_active"
                                " ORDER BY u.id LIMIT 1")).scalar_one()
    from modules.access.infrastructure.orm.models import AccessUserRecord

    primeira = acesso(sessao).abrir_sessao(sessao.get(AccessUserRecord, admin), None, None, {"via": "teste"}, janela=ag.agent_id)
    sessao.commit()
    assert primeira["lembrete"] and primeira["janela"] == ag.agent_id
    # Login do Portal (sem janela) não deixa lembrete.
    assert "lembrete" not in acesso(sessao).abrir_sessao(sessao.get(AccessUserRecord, admin), None, None, {"via": "teste"})
    sessao.commit()

    renovar = "/api/v1/auth/janela/renovar"
    assert cliente.post(renovar, json={"lembrete": primeira["lembrete"], "janela": outra.agent_id}).status_code == 401
    segunda = primeira
    r = cliente.post(renovar, json={"lembrete": segunda["lembrete"], "janela": ag.agent_id})
    assert r.status_code == 200, r.text
    nova = r.json()
    assert nova["janela"] == ag.agent_id and nova["lembrete"] != segunda["lembrete"]
    assert JwtTokenIssuer().decode_access_token(nova["access_token"])["janela"] == ag.agent_id
    assert cliente.post(renovar, json={"lembrete": segunda["lembrete"], "janela": ag.agent_id}).status_code == 401  # vale uma vez

    assert cliente.post("/api/v1/auth/janela/esquecer", json={"lembrete": nova["lembrete"]}).status_code == 204
    assert cliente.post(renovar, json={"lembrete": nova["lembrete"], "janela": ag.agent_id}).status_code == 401
    assert cliente.post(renovar, json={"lembrete": "x", "janela": "agt_nao_existe"}).status_code == 422
