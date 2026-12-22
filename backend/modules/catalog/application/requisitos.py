"""Requisitos da automação (Agent 0.5.0, 10/12/2026): ver, preencher os valores e entregar ao Agent.

O Catalog é o dono do plano (a análise da versão com as decisões da pessoa); os valores são da Governança (Segredos),
que o Catalog usa por ``preencher``, ``situacao`` e ``entregar_ao_agent``. Valor por máquina: o segredo
``<chave>.maquina.<id>`` vale por cima do geral, campo a campo.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

from modules.catalog.domain.requisitos import (
    CAMPO,
    Plano,
    RequisitosInvalidos,
    descrever_faltando,
    faltando,
    ler_env,
    marca,
    montar_plano,
    novidades,
    parece_sensivel,
    segredo_da_maquina,
    segredo_proprio,
    validar_decisoes,
    validar_valor,
)


class RequisitosRecusados(ValueError):
    def __init__(self, mensagem: str, status: int = 422, codigo: str = "VALIDATION_ERROR") -> None:
        super().__init__(mensagem)
        self.mensagem, self.status, self.codigo = mensagem, status, codigo


class RepositorioDeRequisitos(Protocol):
    def automacao(self, automation_id: int) -> tuple[str, str] | None: ...  # (chave, nome)
    def versao_mais_nova(self, automation_id: int) -> tuple[int, str, dict[str, Any] | None] | None: ...
    def versao(self, version_id: int) -> tuple[int, str, dict[str, Any] | None] | None: ...  # (automation_id, versao, requisitos)
    def versao_anterior(self, automation_id: int) -> tuple[int, str, dict[str, Any] | None] | None: ...
    def decisoes(self, automation_id: int) -> dict[str, Any]: ...
    def gravar_decisoes(self, automation_id: int, decisoes: dict[str, Any], user_id: int | None, agora: datetime) -> None: ...
    def maquinas(self, automation_id: int) -> dict[str, str]: ...


class CofreDeSegredos(Protocol):
    def preencher(self, ator: Any, chave: str, nome: str, campos: list[dict[str, Any]], valores: dict[str, str],
                  automation_id: int, descricao: str | None = None) -> dict[str, Any]: ...
    def situacao(self, automation_id: int, pedidos: dict[str, list[str]]) -> dict[str, dict[str, Any]]: ...
    def entregar_ao_agent(self, quem: Any, automation_id: int, chave: str, motivo: str) -> dict[str, str]: ...
    def revelar(self, ator: Any, automation_id: int, chave: str, campo: str) -> str: ...


def juntar(geral: dict[str, Any] | None, da_maquina: dict[str, Any] | None) -> dict[str, Any]:
    """A situação de um segredo numa máquina: o da máquina por cima do geral. Só conta valor de fonte que entrega
    (existe, ligada, ativa, dentro da validade)."""
    fontes = [s for s in (geral, da_maquina) if s and s.get("existe")]
    if not fontes:
        return geral or {"existe": False, "com_valor": [], "visiveis": {}}
    boas = [s for s in fontes if s.get("ligado") and s.get("ativo") and not s.get("vencido")]
    return {"existe": True, "ligado": any(s.get("ligado") for s in fontes), "ativo": any(s.get("ativo") for s in fontes),
            "vencido": not boas and any(s.get("vencido") for s in fontes),
            "com_valor": sorted({c for s in boas for c in s.get("com_valor") or []}),
            "visiveis": {k: v for s in boas for k, v in (s.get("visiveis") or {}).items()}}


class ServicoDeRequisitos:
    def __init__(self, repo: RepositorioDeRequisitos, cofre: CofreDeSegredos, agora: Any = None) -> None:
        self.repo = repo
        self.cofre = cofre
        self._agora = agora or (lambda: datetime.now(UTC))

    # -- plano ---------------------------------------------------------------------------------------------------
    def _automacao(self, automation_id: int) -> tuple[str, str]:
        automacao = self.repo.automacao(automation_id)
        if automacao is None:
            raise RequisitosRecusados("Automação não encontrada.", 404, "NOT_FOUND")
        return automacao

    def plano(self, automation_id: int, requisitos: dict[str, Any] | None) -> Plano:
        chave, _ = self._automacao(automation_id)
        try:
            return montar_plano(requisitos, self.repo.decisoes(automation_id), chave)
        except RequisitosInvalidos as exc:
            raise RequisitosRecusados(str(exc)) from exc

    def _situacoes(self, automation_id: int, plano: Plano,
                   maquinas: list[str]) -> tuple[dict, dict[str, dict], dict[str, dict]]:
        """(geral, {máquina: situações juntadas}, {máquina: só o segredo da máquina}) de cada segredo em uso."""
        pedidos = plano.campos_por_segredo()
        todos = dict(pedidos)
        for machine_id in maquinas:
            todos.update({segredo_da_maquina(c, machine_id): campos for c, campos in pedidos.items()})
        situacoes = self.cofre.situacao(automation_id, todos) if todos else {}
        geral = {c: situacoes.get(c) or {} for c in pedidos}
        por_maquina = {m: {c: juntar(geral[c], situacoes.get(segredo_da_maquina(c, m))) for c in pedidos} for m in maquinas}
        so_da_maquina = {m: {c: situacoes.get(segredo_da_maquina(c, m)) or {} for c in pedidos} for m in maquinas}
        return geral, por_maquina, so_da_maquina

    def ver(self, automation_id: int) -> dict[str, Any]:
        _, nome = self._automacao(automation_id)
        versao = self.repo.versao_mais_nova(automation_id)
        requisitos = versao[2] if versao else None
        plano = self.plano(automation_id, requisitos)
        maquinas = self.repo.maquinas(automation_id)
        geral, por_maquina, so_da_maquina = self._situacoes(automation_id, plano, sorted(maquinas))
        falta_geral = faltando(plano, geral)
        falta_nas_maquinas = {m: faltando(plano, por_maquina[m], so_da_maquina[m]) for m in maquinas}
        anterior = self.repo.versao_anterior(automation_id) if versao else None
        plano_anterior = None
        if anterior is not None and isinstance(anterior[2], dict) and "erro" not in anterior[2]:
            try:
                plano_anterior = self.plano(automation_id, anterior[2])
            except RequisitosRecusados:
                plano_anterior = None
        return {
            "automacao": {"id": automation_id, "nome": nome},
            "versao": {"id": versao[0], "versao": versao[1]} if versao else None,
            "analisada": isinstance(requisitos, dict) and "erro" not in requisitos,
            "erro_da_analise": requisitos.get("erro") if isinstance(requisitos, dict) else None,
            "python": (requisitos or {}).get("python"), "execucao": (requisitos or {}).get("execucao"),
            "programas": (requisitos or {}).get("programas") or [], "acessos": (requisitos or {}).get("acessos") or [],
            "plano": plano.como_dict(),
            "segredos": {c: _sem_ids(s) for c, s in geral.items()},
            "faltando": falta_geral,
            "pronto": not falta_geral and not any(falta_nas_maquinas.values()),
            "maquinas": [{"id": m, "nome": maquinas[m], "faltando": falta_nas_maquinas[m],
                          "proprios": {c: _sem_ids(s) for c, s in self.cofre.situacao(
                              automation_id, {segredo_da_maquina(c, m): [] for c in plano.campos_por_segredo()}).items()
                              if s.get("existe")}}
                         for m in sorted(maquinas, key=lambda i: maquinas[i].lower())],
            "decisoes": self.repo.decisoes(automation_id),
            # Atualização: só o que a versão nova pede de diferente; o resto continua configurado.
            "versao_anterior": {"id": anterior[0], "versao": anterior[1]} if anterior else None,
            "novidades": novidades(plano, plano_anterior),
        }

    # -- importar um .env --------------------------------------------------------------------------------------------
    def importar_env(self, automation_id: int, corpo: Any, ator: Any) -> tuple[dict[str, Any], set[str]]:
        """``{texto, aplicar?, substituir?, ignorar?: [NOME]}``. Sem ``aplicar``: a prévia de cada variável do .env (o
        que acontece com ela), sem gravar. Com ``aplicar``: as novas viram variáveis da automação, as desligadas voltam
        a ser usadas e os valores vão para o cofre pelo mesmo caminho do preencher (validados, ligados à automação). A
        variável que já tem valor só muda com ``substituir``; a que vem de um segredo preenche o campo dele, sem pedir
        de novo. Nunca devolve valores."""
        if not isinstance(corpo, dict):
            raise RequisitosRecusados("Envie um objeto.")
        try:
            pares, problemas = ler_env(corpo.get("texto"))
        except RequisitosInvalidos as exc:
            raise RequisitosRecusados(str(exc)) from exc
        ignorar = {str(n) for n in corpo.get("ignorar") or [] if isinstance(n, str)}
        substituir = corpo.get("substituir") is True
        versao = self.repo.versao_mais_nova(automation_id)
        if versao is None:
            raise RequisitosRecusados("Publique uma versão antes: os requisitos vêm do pacote.", 409, "SEM_VERSAO")
        plano = self.plano(automation_id, versao[2])
        geral, _, _ = self._situacoes(automation_id, plano, [])
        por_nome = {v.nome: v for v in plano.variaveis}
        em_uso = {s.chave for s in plano.segredos if s.usar}
        itens: list[dict[str, Any]] = []
        for nome, valor in pares:
            v = por_nome.get(nome)
            item: dict[str, Any] = {"nome": nome, "com_valor": valor != ""}
            if nome in ignorar:
                item |= {"situacao": "ignorada", "sensivel": v.sensivel if v else parece_sensivel(nome)}
            elif v is None:
                item |= {"situacao": "nova", "sensivel": parece_sensivel(nome), "destino": "cofre da automação"}
            elif v.fonte == "padrao":
                item |= {"situacao": "usa_o_padrao", "sensivel": v.sensivel,
                         "motivo": "a fonte escolhida é o padrão do automation.yaml"}
            elif v.escopo == "maquina":
                item |= {"situacao": "por_maquina", "sensivel": v.sensivel,
                         "motivo": "tem um valor para cada máquina: preencha em Por máquina"}
            else:
                ja_tem = v.campo in ((geral.get(v.segredo) or {}).get("com_valor") or [])
                destino = "cofre da automação" if v.segredo == next(
                    (s.chave for s in plano.segredos if s.proprio), None) else f"segredo {v.segredo}"
                motivo = validar_valor(v, valor) if valor != "" else None
                if motivo:
                    item |= {"situacao": "invalida", "sensivel": v.sensivel, "motivo": motivo}
                elif valor == "":
                    item |= {"situacao": "sem_valor", "sensivel": v.sensivel, "motivo": "vazia no .env"}
                elif ja_tem and not substituir:
                    item |= {"situacao": "ja_tem_valor", "sensivel": v.sensivel, "destino": destino}
                else:
                    item |= {"situacao": "substitui" if ja_tem else ("religa" if not v.usar or v.segredo not in em_uso
                                                                     else "preenche"),
                             "sensivel": v.sensivel, "destino": destino}
            itens.append(item)
        aplicaveis = {"nova", "preenche", "substitui", "religa"}
        resumo = {s: sum(1 for i in itens if i["situacao"] == s) for s in dict.fromkeys(i["situacao"] for i in itens)}
        saida: dict[str, Any] = {"itens": itens, "problemas": problemas, "resumo": resumo,
                                 "aplicaveis": sum(1 for i in itens if i["situacao"] in aplicaveis)}
        if corpo.get("aplicar") is not True:
            return saida, set()
        valores_por_nome = dict(pares)
        decisoes = validar_decisoes(self.repo.decisoes(automation_id))
        mudou = False
        for item in itens:
            if item["situacao"] == "nova" and item["com_valor"]:
                decisoes["extras"].append({"nome": item["nome"], "sensivel": item["sensivel"], "obrigatorio": True,
                                           "descricao": "importada do .env"})
                mudou = True
            elif item["situacao"] == "religa":
                v = por_nome[item["nome"]]
                decisoes["variaveis"][v.nome] = {**decisoes["variaveis"].get(v.nome, {}), "usar": True}
                if v.segredo not in em_uso:
                    decisoes["segredos"][v.segredo] = {"usar": True}
                mudou = True
        maquinas: set[str] = set()
        if mudou:
            maquinas |= self.gravar(automation_id, {"decisoes": decisoes}, ator)
        plano = self.plano(automation_id, versao[2])
        destino = {v.nome: v for v in plano.em_uso()}
        valores: dict[str, dict[str, str]] = {}
        for item in itens:
            v = destino.get(item["nome"])
            if item["situacao"] in aplicaveis and v is not None and valores_por_nome[item["nome"]] != "":
                valores.setdefault(v.segredo, {})[v.campo] = valores_por_nome[item["nome"]]
        if valores:
            maquinas |= self.gravar(automation_id, {"valores": valores}, ator)
        saida["aplicadas"] = sum(len(c) for c in valores.values())
        return saida, maquinas

    # -- gravar --------------------------------------------------------------------------------------------------
    def gravar(self, automation_id: int, corpo: Any, ator: Any) -> set[str]:
        """``{"decisoes"?: {...}, "valores"?: {segredo: {campo: valor}}, "maquina_id"?: str}``. Valor vazio mantém o
        atual. Devolve as máquinas cujo estado desejado muda."""
        if not isinstance(corpo, dict):
            raise RequisitosRecusados("Envie um objeto.")
        chave_da_automacao, nome = self._automacao(automation_id)
        user_id = int(ator.id) if getattr(ator, "id", None) is not None else None
        if "decisoes" in corpo:
            try:
                decisoes = validar_decisoes(corpo["decisoes"])
                versao = self.repo.versao_mais_nova(automation_id)
                montar_plano(versao[2] if versao else None, decisoes, chave_da_automacao)
            except RequisitosInvalidos as exc:
                raise RequisitosRecusados(str(exc)) from exc
            self.repo.gravar_decisoes(automation_id, decisoes, user_id, self._agora())
        versao = self.repo.versao_mais_nova(automation_id)
        plano = self.plano(automation_id, versao[2] if versao else None)
        maquinas = self.repo.maquinas(automation_id)
        machine_id = corpo.get("maquina_id")
        if machine_id is not None and (not isinstance(machine_id, str) or machine_id not in maquinas):
            raise RequisitosRecusados("Esta máquina não recebeu a automação: envie a automação a ela primeiro.")
        valores = corpo.get("valores") or {}
        if not isinstance(valores, dict):
            raise RequisitosRecusados("valores: envie {segredo: {campo: valor}}.")
        por_chave = {s.chave: s for s in plano.segredos if s.usar}
        for chave, campos in valores.items():
            segredo = por_chave.get(chave)
            if segredo is None:
                raise RequisitosRecusados(f"O segredo {chave} não faz parte dos requisitos desta automação.")
            if not isinstance(campos, dict) or not all(isinstance(v, str) for v in campos.values()):
                raise RequisitosRecusados(f"{chave}: envie {{campo: valor}} em texto.")
            conhecidos = {c for c, _ in segredo.campos}
            for campo, valor in campos.items():
                if campo not in conhecidos or not CAMPO.match(campo):
                    raise RequisitosRecusados(f"{chave}: o campo {campo} não faz parte dos requisitos.")
                if valor == "":
                    continue
                for variavel in plano.em_uso():
                    if variavel.segredo != chave or variavel.campo != campo:
                        continue
                    if variavel.escopo == "maquina" and not machine_id:
                        raise RequisitosRecusados(f"{variavel.nome} tem um valor para cada máquina: escolha a máquina.")
                    motivo = validar_valor(variavel, valor)
                    if motivo:
                        raise RequisitosRecusados(motivo)
        # Todo segredo em uso fica ligado à automação (mesmo sem valor novo), para o Agent poder receber.
        for segredo in plano.segredos:
            if not segredo.usar:
                continue
            informados = {k: v for k, v in (valores.get(segredo.chave) or {}).items() if v != ""}
            alvo = segredo_da_maquina(segredo.chave, machine_id) if machine_id else segredo.chave
            if machine_id and not informados:
                continue
            nome_do_segredo = f"{segredo.nome} ({maquinas[machine_id]})" if machine_id else segredo.nome
            try:
                self.cofre.preencher(ator, alvo, nome_do_segredo, [{"nome": c, "oculto": o} for c, o in segredo.campos],
                                     informados, automation_id,
                                     descricao=f"Requisitos de {nome}" if segredo.proprio else None)
            except ValueError as exc:  # SegredoInvalido
                raise RequisitosRecusados(str(exc)) from exc
        return {machine_id} if machine_id else set(maquinas)

    def revelar(self, automation_id: int, nome: str, ator: Any) -> str:
        """O valor digitado de uma variável (22/12/2026, ADR-093), para a pessoa conferir o que salvou. Só o do cofre
        desta automação: o valor de um segredo de reuso continua só na tela Segredos. Auditado pela Governança."""
        chave, _ = self._automacao(automation_id)
        versao = self.repo.versao_mais_nova(automation_id)
        variavel = next((v for v in self.plano(automation_id, versao[2] if versao else None).em_uso() if v.nome == nome), None)
        if variavel is None:
            raise RequisitosRecusados("Esta variável não faz parte do ambiente da automação.", 404, "NOT_FOUND")
        if variavel.segredo != segredo_proprio(chave) or variavel.fonte == "padrao":
            raise RequisitosRecusados("Aqui só aparece o valor digitado nesta automação; o de um segredo fica na tela "
                                      "Segredos.", 403, "FORBIDDEN")
        return self.cofre.revelar(ator, automation_id, variavel.segredo, variavel.campo)

    # -- execução e Agent ---------------------------------------------------------------------------------------
    def substituicoes(self, automation_id: int) -> dict[str, dict[str, tuple[str, str]]]:
        """Os campos de segredo que a automação pede e a pessoa trocou por outra fonte (ADR-093): o pedido de segredo
        na execução responde com a fonte escolhida. Sem plano (automação sem versão), nada muda."""
        try:
            versao = self.repo.versao_mais_nova(automation_id)
            return self.plano(automation_id, versao[2] if versao else None).substituicoes()
        except RequisitosRecusados:
            return {}

    def faltando_para_executar(self, version_id: int, machine_id: str | None) -> list[dict[str, Any]]:
        """O que falta para a versão rodar (na máquina, se dita; senão, em alguma das máquinas dela ou no geral)."""
        versao = self.repo.versao(version_id)
        if versao is None:
            return []
        automation_id, _, requisitos = versao
        plano = self.plano(automation_id, requisitos)
        if not plano.campos_por_segredo():
            return []
        maquinas = [machine_id] if machine_id else sorted(self.repo.maquinas(automation_id))
        geral, por_maquina, so_da_maquina = self._situacoes(automation_id, plano, maquinas)
        if machine_id:
            return faltando(plano, por_maquina[machine_id], so_da_maquina[machine_id])
        listas = [faltando(plano, por_maquina[m], so_da_maquina[m]) for m in maquinas]
        if not plano.da_maquina():
            listas.insert(0, faltando(plano, geral))
        return min(listas, key=len) if listas else faltando(plano, geral)

    def descrever(self, itens: list[dict[str, Any]]) -> str:
        return descrever_faltando(itens)

    def para_o_estado_desejado(self, automation_id: int, requisitos: dict[str, Any] | None,
                               machine_id: str) -> dict[str, Any] | None:
        """O item ``ambiente`` da versão no estado desejado da máquina, com a marca (que muda com a versão de cada
        segredo, geral ou da máquina)."""
        plano = self.plano(automation_id, requisitos)
        pedidos = plano.campos_por_segredo()
        if not plano.em_uso():
            return None
        chaves = list(pedidos) + [segredo_da_maquina(c, machine_id) for c in pedidos]
        situacoes = self.cofre.situacao(automation_id, {c: [] for c in chaves}) if chaves else {}
        versoes = {c: (situacoes.get(c) or {}).get("versao") for c in chaves}
        item = plano.para_o_agent(versoes)
        if item is not None:
            item["faltando"] = list(dict.fromkeys(f["segredo"] for f in faltando(
                plano, {c: juntar(situacoes.get(c), situacoes.get(segredo_da_maquina(c, machine_id))) for c in pedidos},
                {c: situacoes.get(segredo_da_maquina(c, machine_id)) or {} for c in pedidos})))
        return item

    def entregar(self, quem: Any, version_id: int, machine_id: str, motivo: str) -> dict[str, Any]:
        """As variáveis com os valores, para o Agent pôr no processo. ``faltando``: variável obrigatória sem valor
        (o Agent não roda). Os valores não passam por log nem auditoria."""
        versao = self.repo.versao(version_id)
        if versao is None:
            raise RequisitosRecusados("Versão não encontrada.", 404, "NOT_FOUND")
        automation_id, _, requisitos = versao
        plano = self.plano(automation_id, requisitos)
        situacoes = self.cofre.situacao(automation_id, {c: [] for c in plano.campos_por_segredo()} |
                                        {segredo_da_maquina(c, machine_id): [] for c in plano.campos_por_segredo()})
        versoes: dict[str, int | None] = {}
        abertos: dict[str, dict[str, str]] = {}
        abertos_da_maquina: dict[str, dict[str, str]] = {}
        for chave in plano.campos_por_segredo():
            valores: dict[str, str] = {}
            for fonte in (chave, segredo_da_maquina(chave, machine_id)):
                situacao = situacoes.get(fonte) or {}
                versoes[fonte] = situacao.get("versao")
                if situacao.get("existe"):
                    aberto = {k: v for k, v in self.cofre.entregar_ao_agent(quem, automation_id, fonte, motivo).items()
                              if v != ""}
                    if fonte != chave:
                        abertos_da_maquina[fonte] = aberto
                    valores.update(aberto)
            abertos[chave] = valores
        em_uso = plano.em_uso()
        variaveis: dict[str, str] = {}
        for v in em_uso:
            if v.fonte == "padrao" and v.padrao is not None:
                variaveis[v.nome] = v.padrao
            elif v.escopo == "maquina":
                # Valor por máquina: só o da máquina serve (o geral de outra máquina, não).
                valor = self._da_maquina(quem, automation_id, v, machine_id, situacoes, motivo, abertos_da_maquina)
                if valor is not None:
                    variaveis[v.nome] = valor
                elif v.padrao is not None:
                    variaveis[v.nome] = v.padrao
            elif v.campo in abertos.get(v.segredo, {}):
                variaveis[v.nome] = abertos[v.segredo][v.campo]
            elif v.padrao is not None:
                variaveis[v.nome] = v.padrao
        sem_valor = sorted(v.nome for v in em_uso if v.obrigatorio and v.nome not in variaveis)
        return {"marca": marca(plano.para_a_marca(), versoes), "variaveis": variaveis, "faltando": sem_valor,
                "sensiveis": sorted(v.nome for v in em_uso if v.sensivel)}

    def _da_maquina(self, quem: Any, automation_id: int, variavel: Any, machine_id: str,
                    situacoes: dict[str, dict[str, Any]], motivo: str, cache: dict[str, dict[str, str]]) -> str | None:
        fonte = segredo_da_maquina(variavel.segredo, machine_id)
        if fonte not in cache:
            cache[fonte] = (self.cofre.entregar_ao_agent(quem, automation_id, fonte, motivo)
                            if (situacoes.get(fonte) or {}).get("existe") else {})
        valor = cache[fonte].get(variavel.campo)
        return valor if valor else None


def _sem_ids(situacao: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in situacao.items() if k != "id"}
