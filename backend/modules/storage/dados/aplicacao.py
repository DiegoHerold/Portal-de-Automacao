"""Dados das automações: o que o Portal coordena (Agent 0.5.0, 11/12/2026; ADR-071 e ADR-072).

- ``sincronizar``: cria ou atualiza o conjunto de dados a partir da versão publicada mais nova (``persistencia``) e põe
  cada máquina que recebeu a automação no conjunto (a primeira vira a principal; as outras ficam ``copia`` esperando
  os dados, até a pessoa escolher).
- ``iniciar``: uma operação (validar, inicializar, backup, restaurar, importar, copiar, transferir a principal, migrar);
  manda o primeiro passo.
- ``receber_andamento``: o ``agent.dados.andamento`` de um passo; guarda o resultado, aplica o efeito (papel, bloqueio,
  backup, estrutura) e manda o passo seguinte. Falhou: roda a recuperação (nada é apagado da origem).
- ``para_o_estado_desejado`` e ``bloqueio_para_executar``: o que a máquina recebe e o que impede uma execução.

O conteúdo dos dados nunca passa por aqui. Quem chama faz o commit e, depois, manda o estado desejado novo às máquinas
devolvidas (``Efeito.maquinas``).
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass, field
from types import SimpleNamespace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from modules.storage.dados.dominio import (
    ABERTAS,
    EXCLUSIVAS,
    OPERACOES,
    VALIDADE_DA_TRANSFERENCIA_S,
    Declaracao,
    DadosRecusados,
    Passo,
    compatibilidade,
    identidade_valida,
    ler_declaracao,
    marcar,
    nova_identidade,
    papeis_para_nova_maquina,
    planejar,
    proximo,
    resumo_do_passo,
    validar_caminho_de_dump,
)


log = logging.getLogger("portal.dados")


@dataclass
class Efeito:
    """O que mudou: as máquinas que precisam de estado desejado novo."""

    maquinas: set[str] = field(default_factory=set)


class RepositorioDeDados(Protocol):
    def automacao(self, automation_id: int) -> tuple[str, str] | None: ...
    def versao_mais_nova(self, automation_id: int) -> tuple[int, str, dict[str, Any]] | None: ...
    def versao(self, version_id: int) -> tuple[int, str, dict[str, Any]] | None: ...
    def versao_na_maquina(self, automation_id: int, machine_id: str) -> str | None: ...
    def maquinas_da_automacao(self, automation_id: int) -> dict[str, str]: ...
    def conectada(self, machine_id: str) -> bool: ...
    def agent_da_maquina(self, machine_id: str) -> str | None: ...
    def maquina_do_agent(self, agent_id: str) -> str | None: ...
    def nomes(self, ids: set[str]) -> dict[str, str]: ...
    def conjunto(self, automation_id: int, *, travar: bool = False) -> Any | None: ...
    def conjunto_por_id(self, conjunto_id: str, *, travar: bool = False) -> Any | None: ...
    def criar_conjunto(self, **campos: Any) -> Any: ...
    def membros(self, conjunto_id: str) -> list[Any]: ...
    def membro(self, conjunto_id: str, machine_id: str) -> Any | None: ...
    def criar_membro(self, **campos: Any) -> Any: ...
    def remover_membro(self, conjunto_id: str, machine_id: str) -> None: ...
    def operacao(self, operacao_id: str, *, travar: bool = False) -> Any | None: ...
    def operacoes(self, conjunto_id: str, limite: int = 30) -> list[Any]: ...
    def abertas(self, conjunto_id: str) -> list[Any]: ...
    def criar_operacao(self, **campos: Any) -> Any: ...
    def backups(self, conjunto_id: str, limite: int = 50) -> list[Any]: ...
    def backup(self, backup_id: str) -> Any | None: ...
    def backup_por_arquivo(self, conjunto_id: str, arquivo_id: str) -> Any | None: ...
    def criar_backup(self, **campos: Any) -> Any: ...
    def pedir(self, agent_id: str, payload: dict[str, Any], validade: datetime) -> str: ...
    def andamento_da_maquina(self, machine_id: str) -> dict[str, Any]: ...
    def conjuntos_com_backup_vencido(self, agora: datetime) -> list[Any]: ...
    def maquinas_com_agent(self) -> dict[str, str]: ...
    def conjuntos_com_preparacao(self, machine_id: str) -> list[Any]: ...
    def conjuntos_com_preparacao_pendente(self) -> list[Any]: ...
    def ponto_de_retorno(self) -> Any: ...
    def operacoes_esperando_prontidao(self, machine_id: str) -> list[Any]: ...
    def auditar(self, ator: Any, acao: str, recurso: str, depois: dict[str, Any] | None = None) -> None: ...
    def novo_id(self, prefixo: str) -> str: ...
    def flush(self) -> None: ...


def _agora() -> datetime:
    return datetime.now(UTC)


def _texto(valor: Any, limite: int = 500) -> str | None:
    texto = str(valor or "").strip()
    return texto[:limite] or None


LIMITE_DO_CADASTRO = 50 * 1024 * 1024  # limite de leitura dos bancos de cadastro importados


class ServicoDeDados:
    def __init__(self, repo: RepositorioDeDados, agora: Any = None, envios: Any = None, cadastro: Any = None) -> None:
        self.repo = repo
        self._agora = agora or _agora
        self.envios = envios  # os dumps enviados pela tela (ADR-075; ``envios.EnviosDeDados``)
        # ADR-076: ``cadastro(automation_id, conteudo_do_empresas_db, ator_id) -> {criados, alterados, iguais} | {erro}``,
        # do Catalog (dono dos itens). Restaurado o dump enviado, as empresas dele entram no cadastro do Portal.
        self.cadastro = cadastro

    def _envio(self, automation_id: int, envio_id: Any) -> Any:
        if self.envios is None:
            raise DadosRecusados("Este Portal não recebe dumps pela tela.", 409, "SEM_ENVIO")
        return self.envios.para_restaurar(automation_id, envio_id)

    # -- conjunto e máquinas ------------------------------------------------------------------------------------------
    def _automacao(self, automation_id: int) -> tuple[str, str]:
        automacao = self.repo.automacao(automation_id)
        if automacao is None:
            raise DadosRecusados("Automação não encontrada.", 404, "NOT_FOUND")
        return automacao

    def declaracao(self, automation_id: int) -> tuple[Declaracao | None, tuple[int, str, dict[str, Any]] | None]:
        chave, _ = self._automacao(automation_id)
        versao = self.repo.versao_mais_nova(automation_id)
        return (ler_declaracao(versao[2], chave) if versao else None), versao

    def sincronizar(self, automation_id: int) -> Efeito:
        """Cria o conjunto (identidade nova) quando a versão mais nova declara persistência, acompanha a declaração e
        põe no conjunto as máquinas que receberam a automação. Idempotente."""
        efeito = Efeito()
        declaracao, _ = self.declaracao(automation_id)
        conjunto = self.repo.conjunto(automation_id, travar=True)
        if declaracao is None:
            return efeito
        agora = self._agora()
        if conjunto is None:
            conjunto = self.repo.criar_conjunto(
                id=self.repo.novo_id("dts"), automation_id=automation_id, chave=declaracao.conjunto,
                identidade=nova_identidade(), tipo=declaracao.tipo, tecnologia=declaracao.tecnologia,
                declaracao=declaracao.como_dict(), conexao=dict(declaracao.conexao), politica_de_backup={},
                criado_em=agora, atualizado_em=agora)
        elif conjunto.declaracao != declaracao.como_dict():
            conjunto.declaracao = declaracao.como_dict()
            conjunto.tecnologia = declaracao.tecnologia
            conjunto.conexao = dict(declaracao.conexao)
            conjunto.atualizado_em = agora
        membros = {m.machine_id: m for m in self.repo.membros(conjunto.id)}
        tem_principal = any(m.papel == "principal" for m in membros.values())
        escolhida = (conjunto.preparacao or {}).get("maquina_id")
        # A máquina escolhida na preparação inicial (ADR-073) vira a principal, mesmo chegando junto com outras.
        for machine_id in sorted(self.repo.maquinas_da_automacao(automation_id), key=lambda m: (m != escolhida, m)):
            if machine_id in membros:
                continue
            if declaracao.tipo == "banco_externo":
                papel, identidade = "usa_principal", conjunto.identidade
            elif not tem_principal:
                papel, identidade, tem_principal = "principal", conjunto.identidade, True
            else:
                papel, identidade = "copia", nova_identidade()  # espera os dados: a pessoa escolhe na aba Dados
            self.repo.criar_membro(conjunto_id=conjunto.id, machine_id=machine_id, papel=papel, identidade=identidade,
                                   atualizado_em=agora)
            efeito.maquinas.add(machine_id)
        return efeito

    def _conjunto(self, automation_id: int, *, travar: bool = False) -> tuple[Any, Declaracao, tuple[int, str, dict]]:
        declaracao, versao = self.declaracao(automation_id)
        if declaracao is None or versao is None:
            raise DadosRecusados("Esta automação não declara persistência (persistencia no automation.yaml): não há "
                                 "dados para administrar.", 409, "SEM_PERSISTENCIA")
        self.sincronizar(automation_id)
        conjunto = self.repo.conjunto(automation_id, travar=travar)
        return conjunto, declaracao, versao

    def _principal(self, conjunto_id: str) -> Any | None:
        return next((m for m in self.repo.membros(conjunto_id) if m.papel == "principal"), None)

    def _disponivel(self, membro: Any | None) -> bool:
        return membro is not None and self.repo.conectada(membro.machine_id) and membro.validacao == "ok"

    def definir_papel(self, automation_id: int, machine_id: str, papel: str, ator: Any) -> Efeito:
        """A pessoa escolhe o papel de uma máquina que tem a automação. ``principal`` só quando não há principal (com
        principal, use transferir); ``usa_principal`` só em banco por rede; ``copia`` dá uma identidade nova (os dados
        vêm por copiar, importar ou inicializar)."""
        conjunto, declaracao, _ = self._conjunto(automation_id, travar=True)
        maquinas = self.repo.maquinas_da_automacao(automation_id)
        if machine_id not in maquinas:
            raise DadosRecusados("Esta máquina não recebeu a automação: envie a automação a ela primeiro.")
        if self.repo.abertas(conjunto.id):
            raise DadosRecusados("Há uma operação em andamento nos dados desta automação: espere terminar.", 409,
                                 "OPERACAO_EM_ANDAMENTO")
        membro = self.repo.membro(conjunto.id, machine_id)
        principal = self._principal(conjunto.id)
        efeito = Efeito({machine_id})
        if papel == "principal":
            if principal is not None and principal.machine_id != machine_id:
                raise DadosRecusados("Já existe uma máquina principal. Para trocar, use Transferir a principal: os dados "
                                     "vão junto e a principal atual fica protegida.", 409, "JA_TEM_PRINCIPAL")
            if declaracao.tipo == "banco_externo":
                raise DadosRecusados("Banco externo não tem máquina principal: toda máquina usa o banco declarado.")
            membro.papel, membro.identidade, membro.bloqueio = "principal", conjunto.identidade, None
        elif papel == "usa_principal":
            if not declaracao.por_rede:
                raise DadosRecusados("Esta automação guarda os dados na própria máquina (banco local ou arquivos): outra "
                                     "máquina não usa o banco da principal pela rede. Escolha cópia ou transferir.")
            if membro.papel == "principal":
                raise DadosRecusados("A principal não pode virar usuária dela mesma: transfira a principal antes.")
            membro.papel, membro.identidade = "usa_principal", conjunto.identidade
        elif papel == "copia":
            if membro.papel == "principal":
                raise DadosRecusados("A principal tem os dados oficiais: para outra máquina ficar com eles, use Transferir.")
            membro.papel, membro.identidade = "copia", nova_identidade()
            membro.identidade_lida = membro.validacao = membro.validacao_codigo = None
        else:
            raise DadosRecusados("Papel desconhecido: use principal, usa_principal ou copia.")
        membro.atualizado_em = self._agora()
        self.repo.auditar(ator, "dados.papel_definido", conjunto.id,
                          {"maquina": machine_id, "papel": membro.papel})
        return efeito

    # -- operações -------------------------------------------------------------------------------------------------
    def iniciar(self, automation_id: int, corpo: Any, ator: Any, *, automatica: bool = False) -> tuple[dict[str, Any], Efeito]:
        """``{tipo, maquina_id?, destino_id?, caminho?, backup_id?, substituir?, estrutura_alvo?, local?, testar?}``."""
        if not isinstance(corpo, dict) or corpo.get("tipo") not in OPERACOES:
            raise DadosRecusados(f"tipo: use uma destas operações: {', '.join(OPERACOES)}.")
        tipo = corpo["tipo"]
        conjunto, declaracao, versao_mais_nova = self._conjunto(automation_id, travar=True)
        if not declaracao.suporta(tipo):
            faltam = [r for r in OPERACOES[tipo] if r not in declaracao.rotinas]
            raise DadosRecusados(f"A versão {versao_mais_nova[1]} não declara as rotinas de manutenção para isto "
                                 f"(manutencao: {', '.join(faltam)} no automation.yaml).", 409, "SEM_ROTINA")
        chave, _ = self._automacao(automation_id)
        principal = self._principal(conjunto.id)
        origem_id = corpo.get("maquina_id") or (principal.machine_id if principal else None)
        if tipo in ("inicializar", "backup", "testar_backup", "restaurar", "importar", "migrar", "copiar",
                    "transferir_principal") and declaracao.tipo != "banco_externo":
            if principal is None:
                raise DadosRecusados("Defina a máquina principal primeiro.", 409, "SEM_PRINCIPAL")
            if tipo != "inicializar" or corpo.get("maquina_id") in (None, principal.machine_id):
                origem_id = principal.machine_id
        if tipo == "inicializar" and corpo.get("maquina_id") and corpo["maquina_id"] != (principal and principal.machine_id):
            membro_alvo = self.repo.membro(conjunto.id, corpo["maquina_id"])
            if membro_alvo is None or membro_alvo.papel != "copia":
                raise DadosRecusados("Inicialize na principal, ou numa máquina com cópia independente.")
            origem_id = corpo["maquina_id"]
        if not origem_id or self.repo.membro(conjunto.id, origem_id) is None:
            raise DadosRecusados("Escolha uma máquina que recebeu a automação.")
        destino_id = corpo.get("destino_id")
        if tipo in ("copiar", "transferir_principal"):
            if not destino_id or destino_id == origem_id or self.repo.membro(conjunto.id, destino_id) is None:
                raise DadosRecusados("Escolha a máquina de destino (outra máquina que recebeu a automação).")
        else:
            destino_id = None
        if tipo in EXCLUSIVAS and any(o.exclusiva for o in self.repo.abertas(conjunto.id)):
            raise DadosRecusados("Já há uma operação nos dados desta automação em andamento: espere terminar.", 409,
                                 "OPERACAO_EM_ANDAMENTO")
        for machine_id in filter(None, (origem_id, destino_id)):
            if self.repo.agent_da_maquina(machine_id) is None:
                raise DadosRecusados(f"A máquina {self._nome(machine_id)} não tem Agent aprovado.", 409, "SEM_AGENT")
            if not self.repo.conectada(machine_id):
                raise DadosRecusados(f"A máquina {self._nome(machine_id)} está desconectada: a operação precisa dela "
                                     "conectada.", 409, "MAQUINA_DESCONECTADA")
        origem = self.repo.membro(conjunto.id, origem_id)
        destino = self.repo.membro(conjunto.id, destino_id) if destino_id else None
        versao_origem = self.repo.versao_na_maquina(automation_id, origem_id)
        if versao_origem is None:
            raise DadosRecusados(f"A máquina {self._nome(origem_id)} ainda não tem uma versão da automação instalada.")
        if destino_id and self.repo.versao_na_maquina(automation_id, destino_id) is None:
            raise DadosRecusados(f"A máquina {self._nome(destino_id)} ainda não tem uma versão da automação instalada.")
        estrutura_alvo = None
        if tipo == "migrar":
            estrutura_alvo = corpo.get("estrutura_alvo", declaracao.estrutura)
            if not isinstance(estrutura_alvo, int) or isinstance(estrutura_alvo, bool):
                raise DadosRecusados("A versão não declara persistencia.estrutura: diga a estrutura_alvo.")
            if conjunto.estrutura is not None and estrutura_alvo <= conjunto.estrutura:
                raise DadosRecusados(f"Os dados já estão na estrutura {conjunto.estrutura}.")
        envio = self._envio(automation_id, corpo["envio_id"]) if tipo == "importar" and corpo.get("envio_id") else None
        caminho = validar_caminho_de_dump(corpo.get("caminho")) if tipo == "importar" and envio is None else None
        backup_id = None
        if tipo in ("restaurar", "testar_backup"):
            backup = self.repo.backup(str(corpo.get("backup_id") or ""))
            if backup is None or backup.conjunto_id != conjunto.id:
                raise DadosRecusados("Escolha um backup deste conjunto.")
            if backup.machine_id != origem_id and not backup.local:
                raise DadosRecusados("Este backup está noutra máquina: restaure na máquina dele, ou copie os dados.")
            backup_id = backup.arquivo_id
        local = _texto(corpo.get("local"), 400)
        if local:
            local = validar_caminho_de_dump(local)
        ha_dados = False
        if tipo in ("restaurar", "importar"):
            ha_dados = bool(origem.dados_presentes)
        elif tipo in ("copiar", "transferir_principal"):
            ha_dados = bool(destino.dados_presentes)
        nova = None
        if tipo == "copiar":
            if destino.papel == "principal":
                raise DadosRecusados("O destino é a principal: copie para outra máquina.")
            nova = destino.identidade if destino.papel == "copia" and identidade_valida(destino.identidade) else nova_identidade()
        passos = planejar(tipo, ha_dados_no_destino=ha_dados, substituir=corpo.get("substituir") is True,
                          caminho=caminho, backup_id=backup_id, estrutura_alvo=estrutura_alvo,
                          nova_identidade_da_copia=nova, local=local, testar=corpo.get("testar") is True,
                          envio=self.envios.origem(envio) if envio is not None else None)
        agora = self._agora()
        token = secrets.token_urlsafe(32) if any(p.acao == "exportar" for p in passos) else None
        operacao = self.repo.criar_operacao(
            id=self.repo.novo_id("opd"), conjunto_id=conjunto.id, tipo=tipo, exclusiva=tipo in EXCLUSIVAS,
            estado="em_andamento", origem_machine_id=origem_id, destino_machine_id=destino_id,
            versao=versao_origem, argumentos={k: v for k, v in {
                "substituir": corpo.get("substituir") is True or None, "caminho": caminho, "backup_id": backup_id,
                "estrutura_alvo": estrutura_alvo, "local": local, "nova_identidade": nova,
                "envio_id": envio.id if envio is not None else None}.items() if v is not None},
            passos=[p.como_dict() for p in passos], token=token,
            token_valido_ate=agora + timedelta(seconds=VALIDADE_DA_TRANSFERENCIA_S) if token else None,
            pedido_por=int(ator.id) if getattr(ator, "id", None) is not None else None, automatica=automatica,
            criada_em=agora, atualizada_em=agora)
        if tipo == "copiar" and destino.identidade != nova:
            destino.papel, destino.identidade = "copia", nova
        if envio is not None:
            self.envios.ligar_a_operacao(envio, operacao.id)
        self.repo.auditar(ator, f"dados.{tipo}", conjunto.id, {"operacao": operacao.id, "origem": origem_id,
                                                               "destino": destino_id, "versao": versao_origem})
        efeito = Efeito()
        self._avancar(operacao, conjunto, efeito)
        return self._operacao_para_tela(operacao), efeito

    def _nome(self, machine_id: str | None) -> str:
        if not machine_id:
            return "-"
        return self.repo.nomes({machine_id}).get(machine_id, machine_id)

    def _passo_id(self, operacao: Any, passo: Passo) -> str:
        return f"{operacao.id}.{passo.chave}"

    def _avancar(self, operacao: Any, conjunto: Any, efeito: Efeito) -> None:
        """Manda o próximo passo (ou faz o do Portal); sem próximo, termina a operação."""
        while operacao.estado in ABERTAS:
            passos = [Passo.de_dict(p) for p in operacao.passos]
            recuperando = operacao.estado == "recuperando"
            indice = proximo(passos, recuperando)
            if indice is None:
                if not any(p.estado in ("enviado", "em_andamento") for p in passos if p.recuperacao == recuperando):
                    if recuperando and any(p.recuperacao and p.estado in ("falhou", "recusado") for p in passos):
                        operacao.erro = f"{operacao.erro or ''} (a recuperação não terminou: veja os passos)".strip()
                        self._terminar(operacao, "falhou")
                    else:
                        self._terminar(operacao, "recuperada" if recuperando else "concluida")
                return
            passo = passos[indice]
            if passo.onde == "portal":
                feito = self._passo_do_portal(operacao, conjunto, passos, indice, efeito)
                if not feito:
                    return  # esperando (prontidão)
                continue
            payload = self._pedido(operacao, conjunto, passos, passo)
            if isinstance(payload, str):  # não dá para montar: o passo falha
                operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="falhou", detalhe=payload,
                                                                 codigo="DADOS_PEDIDO_INVALIDO")]
                self._falhar(operacao, conjunto, "DADOS_PEDIDO_INVALIDO", payload, efeito)
                continue
            machine_id = operacao.origem_machine_id if passo.onde == "origem" else operacao.destino_machine_id
            agent_id = self.repo.agent_da_maquina(machine_id) if machine_id else None
            if agent_id is None:
                detalhe = f"a máquina {self._nome(machine_id)} não tem Agent aprovado"
                operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="falhou", detalhe=detalhe,
                                                                 codigo="DADOS_SEM_AGENT")]
                self._falhar(operacao, conjunto, "DADOS_SEM_AGENT", detalhe, efeito)
                continue
            validade = self._agora() + timedelta(hours=1)
            self.repo.pedir(agent_id, payload, validade)
            operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="enviado",
                                                             detalhe=f"pedido a {self._nome(machine_id)}")]
            operacao.atualizada_em = self._agora()
            return

    def _pedido(self, operacao: Any, conjunto: Any, passos: list[Passo], passo: Passo) -> dict[str, Any] | str:
        machine_id = operacao.origem_machine_id if passo.onde == "origem" else operacao.destino_machine_id
        membro = self.repo.membro(conjunto.id, machine_id)
        if membro is None:
            return "a máquina saiu do conjunto de dados"
        identidade = membro.identidade
        argumentos = {k: v for k, v in passo.argumentos.items() if k not in ("origem_do_passo", "se_houver_dados")}
        if passo.acao == "exportar":
            argumentos["transferencia"] = {"token": operacao.token, "validade": _iso(operacao.token_valido_ate)}
        if passo.acao == "receber":
            exportar = next((p for p in passos if p.chave == "exportar"), None)
            resultado = (exportar.resultado or {}) if exportar else {}
            ouvindo, arquivo = resultado.get("ouvindo") or {}, resultado.get("arquivo") or {}
            if not ouvindo or not arquivo:
                return "a exportação não contou onde buscar o arquivo"
            argumentos["transferencia"] = {
                "token": operacao.token, "validade": _iso(operacao.token_valido_ate),
                "enderecos": list(ouvindo.get("enderecos") or [])[:8], "porta": ouvindo.get("porta"),
                "impressao": ouvindo.get("impressao"), "tamanho": arquivo.get("tamanho"), "sha256": arquivo.get("sha256")}
        if passo.acao == "restaurar" and (argumentos.get("origem") or {}).get("tipo") == "transferencia":
            receber = next((p for p in passos if p.chave == "receber"), None)
            arquivo = ((receber.resultado or {}) if receber else {}).get("arquivo") or {}
            argumentos["origem"] = {k: v for k, v in {"tipo": "transferencia", "id": arquivo.get("id"),
                                                      "sha256": arquivo.get("sha256")}.items() if v}
            if operacao.tipo == "transferir_principal":
                identidade = conjunto.identidade  # o destino recebe o conjunto oficial
        if passo.acao == "restaurar" and (argumentos.get("origem") or {}).get("tipo") == "backup":
            registro = self.repo.backup_por_arquivo(conjunto.id, argumentos["origem"].get("id") or "")
            if registro is not None:
                argumentos["origem"]["sha256"] = registro.sha256
        if passo.acao == "testar_backup" and passo.argumentos.get("origem_do_passo"):
            anterior = next((p for p in passos if p.chave == passo.argumentos["origem_do_passo"]), None)
            arquivo = ((anterior.resultado or {}) if anterior else {}).get("arquivo") or {}
            if not arquivo.get("id"):
                return "o backup não contou o arquivo gerado"
            argumentos["origem"] = {"tipo": "backup", "id": arquivo["id"], "sha256": arquivo.get("sha256")}
        if passo.acao == "validar" and operacao.tipo == "transferir_principal" and passo.onde == "destino":
            identidade = conjunto.identidade
        if passo.acao == "restaurar" and argumentos.get("nova_identidade"):
            identidade = argumentos["nova_identidade"]
        if passo.acao == "validar" and operacao.tipo == "copiar" and passo.onde == "destino":
            identidade = operacao.argumentos.get("nova_identidade") or identidade
        return {
            "operacao_id": operacao.id, "passo": self._passo_id(operacao, passo), "acao": passo.acao,
            "chave": self._chave(conjunto),
            "versao": self.repo.versao_na_maquina(conjunto.automation_id, machine_id) or operacao.versao,
            "conjunto": {k: v for k, v in {"id": conjunto.id, "identidade": identidade, "tipo": conjunto.tipo,
                                           "tecnologia": conjunto.tecnologia, "estrutura": conjunto.estrutura}.items()
                         if v is not None or k == "estrutura"},
            "argumentos": argumentos,
        }

    def _chave(self, conjunto: Any) -> str:
        chave, _ = self._automacao(conjunto.automation_id)
        return chave

    def _passo_do_portal(self, operacao: Any, conjunto: Any, passos: list[Passo], indice: int, efeito: Efeito) -> bool:
        passo = passos[indice]
        destino = self.repo.membro(conjunto.id, operacao.destino_machine_id) if operacao.destino_machine_id else None
        if passo.acao == "aguardar_prontidao":
            if destino is None:
                operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="falhou",
                                                                 detalhe="o destino saiu do conjunto")]
                self._falhar(operacao, conjunto, "DADOS_PEDIDO_INVALIDO", "o destino saiu do conjunto", efeito)
                return True
            # O destino passa a ter o conjunto oficial, ainda bloqueado: o Agent valida e roda os testes de prontidão.
            # Acabou de mudar: a revisão nova do estado desejado só sai depois desta transação, e o andamento que existe
            # agora é o da revisão anterior (de quando o destino era cópia). Espera o andamento da revisão nova.
            mudou = destino.identidade != conjunto.identidade or destino.bloqueio != "transferencia"
            if mudou:
                destino.identidade, destino.bloqueio = conjunto.identidade, "transferencia"
                efeito.maquinas.add(destino.machine_id)
            situacao = "esperando" if mudou else self._prontidao(conjunto, destino.machine_id)
            if situacao == "ok":
                operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="concluido",
                                                                 detalhe="testes de prontidão aprovados no destino")]
                return True
            if situacao == "falhou":
                operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="falhou",
                                                                 detalhe="o destino não passou nos testes de prontidão")]
                self._falhar(operacao, conjunto, "READINESS_FAILED", "o destino não passou nos testes de prontidão",
                             efeito)
                return True
            if passo.estado != "em_andamento":
                operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="em_andamento",
                                                                 detalhe="esperando os testes de prontidão do destino")]
            return False
        if passo.acao == "trocar_principal":
            origem = self.repo.membro(conjunto.id, operacao.origem_machine_id)
            agora = self._agora()
            if origem is not None:
                origem.papel, origem.bloqueio, origem.atualizado_em = "antiga_principal", "transferido", agora
                efeito.maquinas.add(origem.machine_id)
            # A troca precisa liberar o índice "uma principal" antes de marcar a nova.
            self.repo.flush()
            destino.papel, destino.identidade, destino.bloqueio, destino.atualizado_em = (
                "principal", conjunto.identidade, None, agora)
            efeito.maquinas.add(destino.machine_id)
            # As que usam a principal pela rede recebem o estado desejado novo (a principal mudou).
            efeito.maquinas |= {m.machine_id for m in self.repo.membros(conjunto.id) if m.papel == "usa_principal"}
            operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="concluido",
                                                             detalhe=f"principal: {self._nome(destino.machine_id)}")]
            return True
        operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="pulado")]
        return True

    def _prontidao(self, conjunto: Any, machine_id: str) -> str:
        """``ok``, ``falhou`` ou ``esperando``: o andamento do estado desejado da máquina para a versão da automação."""
        versao = self.repo.versao_na_maquina(conjunto.automation_id, machine_id)
        andamento = self.repo.andamento_da_maquina(machine_id)
        chave = self._chave(conjunto)
        for item in andamento.get("items") or []:
            if isinstance(item, dict) and item.get("kind") == "automation" and item.get("key") == chave \
                    and item.get("version") == versao:
                if item.get("state") == "ok":  # andamento da revisão atual (a que já leva o conjunto oficial)
                    return "ok"
                if item.get("state") in ("falhou", "nao_atende"):
                    return "falhou"
        return "esperando"

    def _terminar(self, operacao: Any, estado: str) -> None:
        agora = self._agora()
        operacao.estado, operacao.terminada_em, operacao.atualizada_em = estado, agora, agora
        operacao.token, operacao.token_valido_ate = None, None
        # ADR-075: restaurado o dump enviado pela tela, o Portal apaga o arquivo. Falhou: fica até vencer, para tentar
        # de novo sem enviar outra vez.
        envio_id = (operacao.argumentos or {}).get("envio_id")
        if estado == "concluida" and envio_id and self.envios is not None:
            self._atualizar_cadastro(operacao, envio_id)
            self.envios.apagar_por_id(envio_id, "restaurado")

    def _atualizar_cadastro(self, operacao: Any, envio_id: str) -> None:
        """ADR-076: os dados que a máquina restaurou viram também o cadastro de itens do Portal (as empresas do
        ``empresas.db`` do dump), para executar em seguida. O resultado fica na operação, para a tela mostrar; um erro
        aqui não desfaz a restauração. Desde o ADR-078 o cadastro entra já na escolha do dump; aqui só quando não entrou."""
        cadastro_anterior = (operacao.argumentos or {}).get("cadastro")
        if isinstance(cadastro_anterior, dict) and "erro" not in cadastro_anterior:
            return
        conjunto = self.repo.conjunto_por_id(operacao.conjunto_id)
        if conjunto is None:
            return
        resultado = self._cadastro_do_envio(conjunto.automation_id, envio_id, operacao.pedido_por)
        if resultado is not None:
            operacao.argumentos = {**(operacao.argumentos or {}), "cadastro": resultado}

    def _cadastro_do_envio(self, automation_id: int, envio_id: str, ator_id: int | None) -> dict[str, Any] | None:
        """Os bancos declarados no dump alimentam o Catalog: contagens, erro ou None quando não há cadastro."""
        if self.cadastro is None or self.envios is None:
            return None
        try:
            declaracao, _ = self.declaracao(automation_id)
            nomes = []
            for caminho in (declaracao.arquivos if declaracao else ()):
                nome = caminho.replace("\\", "/").rsplit("/", 1)[-1]
                if nome.lower().endswith((".db", ".sqlite", ".sqlite3", ".db3")) and nome.lower() not in {n.lower() for n in nomes}:
                    nomes.append(nome)
            if "empresas.db" not in {n.lower() for n in nomes}:
                nomes.append("empresas.db")
            erros = []
            for nome in nomes:
                conteudo = self.envios.extrair(envio_id, nome, LIMITE_DO_CADASTRO)
                if conteudo is None:
                    continue
                resultado = self.cadastro(automation_id, conteudo, ator_id)
                if resultado is not None and "erro" not in resultado:
                    return resultado
                if resultado and resultado.get("erro"):
                    erros.append(resultado)
            return erros[0] if erros else None
        except Exception as exc:  # noqa: BLE001 - o dump continua valendo para a máquina; só o cadastro não entrou
            return {"erro": f"não deu para ler o cadastro SQLite do dump ({type(exc).__name__})."}

    def _falhar(self, operacao: Any, conjunto: Any, codigo: str | None, detalhe: str | None, efeito: Efeito) -> None:
        if operacao.estado == "recuperando":
            return  # falha num passo de recuperação: segue para o próximo (melhor esforço)
        operacao.codigo, operacao.erro = codigo, detalhe
        if any(Passo.de_dict(p).recuperacao for p in operacao.passos):
            operacao.estado = "recuperando"
            # O destino que recebia o conjunto oficial volta a ser cópia, sem bloqueio.
            if operacao.tipo == "transferir_principal" and operacao.destino_machine_id:
                destino = self.repo.membro(conjunto.id, operacao.destino_machine_id)
                if destino is not None and destino.papel != "principal" and destino.bloqueio == "transferencia":
                    destino.bloqueio, destino.identidade, destino.papel = None, nova_identidade(), "copia"
                    efeito.maquinas.add(destino.machine_id)
        else:
            self._terminar(operacao, "falhou")

    def receber_andamento(self, agent_id: str, payload: dict[str, Any]) -> Efeito:
        """O ``agent.dados.andamento`` (já conferido pelo contrato). Só vale o passo da máquina deste Agent. Terminada
        a operação, a preparação escolhida que esperava por ela começa."""
        efeito = self._receber_andamento(agent_id, payload)
        operacao = self.repo.operacao(str(payload.get("operacao_id")))
        if operacao is not None and operacao.estado not in ABERTAS:
            self._preparacao_que_esperava(operacao.conjunto_id, efeito)
        return efeito

    def _preparacao_que_esperava(self, conjunto_id: str, efeito: Efeito) -> None:
        conjunto = self.repo.conjunto_por_id(conjunto_id, travar=True)
        if conjunto is not None and conjunto.preparacao and not conjunto.preparacao.get("erro"):
            self._iniciar_preparacao(conjunto, efeito)

    def _receber_andamento(self, agent_id: str, payload: dict[str, Any]) -> Efeito:
        efeito = Efeito()
        operacao = self.repo.operacao(str(payload.get("operacao_id")), travar=True)
        if operacao is None:
            return efeito
        conjunto = self.repo.conjunto_por_id(operacao.conjunto_id, travar=True)
        passos = [Passo.de_dict(p) for p in operacao.passos]
        indice = next((i for i, p in enumerate(passos) if self._passo_id(operacao, p) == payload.get("passo")), None)
        if indice is None or conjunto is None:
            return efeito
        passo = passos[indice]
        machine_id = operacao.origem_machine_id if passo.onde == "origem" else operacao.destino_machine_id
        if self.repo.maquina_do_agent(agent_id) != machine_id:
            return efeito  # andamento de outra máquina para este passo: ignora
        if passo.estado in ("concluido", "falhou", "recusado"):
            return efeito  # repetido
        estado = payload.get("estado")
        detalhe = _texto(payload.get("detalhe"))
        if estado == "em_andamento":
            texto = detalhe or payload.get("etapa")
            if payload.get("total"):
                texto = f"{texto or ''} ({payload.get('bytes') or 0} de {payload['total']} bytes)".strip()
            operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="em_andamento", detalhe=texto)]
            operacao.atualizada_em = self._agora()
            return efeito
        resultado = payload.get("resultado") if isinstance(payload.get("resultado"), dict) else {}
        membro = self.repo.membro(conjunto.id, machine_id)
        if passo.acao == "validar" and membro is not None:
            self._guardar_validacao(conjunto, membro, estado == "concluido", resultado, payload.get("codigo"), detalhe)
            efeito.maquinas.add(machine_id)
        if estado == "concluido":
            self._efeito_do_passo(operacao, conjunto, passo, membro, resultado, efeito)
            operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="concluido", resultado=resultado,
                                                             detalhe=detalhe or resumo_do_passo(passo))]
            operacao.atualizada_em = self._agora()
            self._avancar(operacao, conjunto, efeito)
            return efeito
        codigo = str(payload.get("codigo") or "DADOS_ROTINA_FALHOU")
        if codigo == "DADOS_SEM_DADOS" and passo.argumentos.get("se_houver_dados"):
            # Proteção pedida "se houver dados" e a máquina não tinha nenhum: nada a proteger, segue para o restaurar.
            operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="pulado",
                                                             detalhe="a máquina não tinha dados: nada a proteger")]
            operacao.atualizada_em = self._agora()
            self._avancar(operacao, conjunto, efeito)
            return efeito
        operacao.passos = [p.como_dict() for p in marcar(passos, indice, estado="recusado" if estado == "recusado" else "falhou",
                                                         codigo=codigo, resultado=resultado or None,
                                                         detalhe=detalhe or resumo_do_passo(passo))]
        operacao.atualizada_em = self._agora()
        self._falhar(operacao, conjunto, codigo, f"{resumo_do_passo(passo)}: {detalhe or codigo}", efeito)
        self._avancar(operacao, conjunto, efeito)
        return efeito

    def _guardar_validacao(self, conjunto: Any, membro: Any, ok: bool, resultado: dict[str, Any], codigo: Any,
                           detalhe: str | None) -> None:
        membro.validacao = "ok" if ok else "falhou"
        membro.validacao_codigo = None if ok else _texto(codigo, 64)
        membro.validacao_detalhe = None if ok else detalhe
        membro.validado_em = membro.atualizado_em = self._agora()
        if "identidade" in resultado:
            membro.identidade_lida = resultado.get("identidade")
        if "estrutura" in resultado:
            membro.estrutura = resultado.get("estrutura")
        if "dados_presentes" in resultado:
            membro.dados_presentes = resultado.get("dados_presentes")
        if ok and membro.papel == "principal" and isinstance(resultado.get("estrutura"), int):
            conjunto.estrutura = resultado["estrutura"]
            conjunto.atualizado_em = self._agora()

    def _efeito_do_passo(self, operacao: Any, conjunto: Any, passo: Passo, membro: Any, resultado: dict[str, Any],
                         efeito: Efeito) -> None:
        agora = self._agora()
        if passo.acao in ("backup",) and isinstance(resultado.get("arquivo"), dict):
            self._guardar_backup(operacao, conjunto, membro, resultado["arquivo"],
                                 "protecao" if passo.chave == "protecao" else "backup", passo.argumentos.get("local"))
        for chave in ("protecao",):
            if isinstance(resultado.get(chave), dict):  # proteção feita pela própria rotina (migrar)
                self._guardar_backup(operacao, conjunto, membro, resultado[chave], "protecao", None)
        if passo.acao == "testar_backup":
            origem = (passo.argumentos.get("origem") or {}).get("id")
            if not origem and passo.argumentos.get("origem_do_passo"):
                anterior = next((Passo.de_dict(p) for p in operacao.passos
                                 if p["chave"] == passo.argumentos["origem_do_passo"]), None)
                origem = (((anterior.resultado or {}) if anterior else {}).get("arquivo") or {}).get("id")
            registro = self.repo.backup_por_arquivo(conjunto.id, origem or "")
            if registro is not None:
                registro.validacao, registro.validado_em = "ok", agora
        if membro is None:
            return
        if passo.acao == "bloquear":
            membro.bloqueio = passo.argumentos.get("motivo") or "manutencao"
            efeito.maquinas.add(membro.machine_id)
        elif passo.acao == "desbloquear":
            membro.bloqueio = None
            efeito.maquinas.add(membro.machine_id)
        elif passo.acao in ("inicializar", "restaurar"):
            membro.dados_presentes = True
            if "estrutura" in resultado:
                membro.estrutura = resultado.get("estrutura")
            if "identidade" in resultado:
                membro.identidade_lida = resultado.get("identidade")
            efeito.maquinas.add(membro.machine_id)
        elif passo.acao == "migrar" and isinstance(resultado.get("estrutura"), int):
            membro.estrutura = resultado["estrutura"]
            if membro.papel == "principal":
                conjunto.estrutura = resultado["estrutura"]
        membro.atualizado_em = agora

    def _guardar_backup(self, operacao: Any, conjunto: Any, membro: Any, arquivo: dict[str, Any], tipo: str,
                        local: str | None) -> None:
        if not arquivo.get("id") or not arquivo.get("sha256"):
            return
        if self.repo.backup_por_arquivo(conjunto.id, str(arquivo["id"])) is not None:
            return
        politica = conjunto.politica_de_backup or {}
        self.repo.criar_backup(
            id=self.repo.novo_id("bkp"), conjunto_id=conjunto.id, machine_id=membro.machine_id if membro else None,
            arquivo_id=str(arquivo["id"]), tipo=tipo, local=_texto(arquivo.get("local") or local, 400),
            tamanho=int(arquivo.get("tamanho") or 0), sha256=str(arquivo["sha256"]), tecnologia=conjunto.tecnologia,
            estrutura=arquivo.get("estrutura") if isinstance(arquivo.get("estrutura"), int) else conjunto.estrutura,
            identidade=arquivo.get("identidade") or (membro.identidade if membro else None), operacao_id=operacao.id,
            retencao_dias=politica.get("retencao_dias") if isinstance(politica.get("retencao_dias"), int) else None,
            criado_em=self._agora())

    def andamento_da_implantacao(self, machine_id: str) -> Efeito:
        """Depois de um ``agent.desired_state.status``: anda as transferências que esperam a prontidão desta máquina."""
        efeito = Efeito()
        for operacao in self.repo.operacoes_esperando_prontidao(machine_id):
            conjunto = self.repo.conjunto_por_id(operacao.conjunto_id, travar=True)
            if conjunto is not None:
                self._avancar(operacao, conjunto, efeito)
        for conjunto in self.repo.conjuntos_com_preparacao(machine_id):
            self._iniciar_preparacao(conjunto, efeito)
        return efeito

    # -- preparação inicial (ADR-073) -----------------------------------------------------------------------------
    def definir_preparacao(self, automation_id: int, corpo: Any, ator: Any) -> Efeito:
        """``{maquina_id, tipo: inicializar|importar|restaurar, caminho?, backup_id?}``: a máquina que fica com os dados
        e como prepará-los, escolhidos antes de a versão chegar lá. Quando a versão fica instalada nessa máquina, o
        Portal inicia a operação de sempre (``iniciar``) e limpa a escolha. Só para dados ainda não preparados: com a
        principal já validada (uma atualização), nada é restaurado sozinho."""
        if not isinstance(corpo, dict) or corpo.get("tipo") not in ("inicializar", "importar", "restaurar"):
            raise DadosRecusados("tipo: inicializar (banco vazio ou adotar o que já está na máquina), importar (um dump "
                                 "que está na máquina) ou restaurar (um backup).")
        machine_id = corpo.get("maquina_id")
        candidatas = self.repo.maquinas_com_agent()
        if not isinstance(machine_id, str) or machine_id not in candidatas:
            raise DadosRecusados("Escolha uma máquina ativa com o Portal Biason aprovado.")
        self.sincronizar(automation_id)
        conjunto, declaracao, versao = self._conjunto(automation_id, travar=True)
        if declaracao.tipo == "banco_externo":
            raise DadosRecusados("Banco externo: os dados ficam no servidor do banco; não há preparação na máquina.")
        tipo = corpo["tipo"]
        if not declaracao.suporta(tipo):
            raise DadosRecusados(f"A versão {versao[1]} não declara as rotinas de manutenção para {tipo}.", 409,
                                 "SEM_ROTINA")
        principal = self._principal(conjunto.id)
        if principal is not None and (principal.dados_presentes or principal.validacao == "ok"):
            raise DadosRecusados(f"Os dados já estão preparados na principal ({self._nome(principal.machine_id)}): nada "
                                 "é restaurado sozinho. Para pôr outros, use a aba Dados (com backup de proteção antes).",
                                 409, "DADOS_JA_PREPARADOS")
        if principal is not None and principal.machine_id != machine_id:
            raise DadosRecusados(f"A principal dos dados já é {self._nome(principal.machine_id)}: escolha ela, ou troque "
                                 "a principal na aba Dados.")
        preparacao: dict[str, Any] = {"maquina_id": machine_id, "tipo": tipo,
                                      "escolhida_por": int(ator.id) if getattr(ator, "id", None) is not None else None,
                                      "escolhida_em": self._agora().isoformat()}
        if tipo == "importar" and corpo.get("envio_id"):
            envio = self._envio(automation_id, corpo["envio_id"])  # ADR-075: o dump que subiu pela tela
            preparacao["envio_id"], preparacao["envio_nome"], preparacao["envio_tamanho"] = envio.id, envio.nome, envio.tamanho
            # ADR-078: as empresas entram no cadastro do Portal já agora, sem esperar a máquina restaurar.
            cadastro = self._cadastro_do_envio(automation_id, envio.id,
                                               int(ator.id) if getattr(ator, "id", None) is not None else None)
            if cadastro is not None:
                preparacao["cadastro"] = cadastro
        elif tipo == "importar":
            preparacao["caminho"] = validar_caminho_de_dump(corpo.get("caminho"))
        if tipo == "restaurar":
            backup = self.repo.backup(str(corpo.get("backup_id") or ""))
            if backup is None or backup.conjunto_id != conjunto.id:
                raise DadosRecusados("Escolha um backup deste conjunto.")
            preparacao["backup_id"] = backup.id
        conjunto.preparacao = preparacao
        conjunto.atualizado_em = self._agora()
        self.repo.auditar(ator, "dados.preparacao", conjunto.id, {k: v for k, v in preparacao.items() if k != "escolhida_por"})
        efeito = Efeito()
        self._iniciar_preparacao(conjunto, efeito)  # automação que já está na máquina: começa agora
        return efeito

    def remover_preparacao(self, automation_id: int, ator: Any) -> None:
        conjunto = self.repo.conjunto(automation_id, travar=True)
        if conjunto is not None and conjunto.preparacao:
            conjunto.preparacao = None
            conjunto.atualizado_em = self._agora()
            self.repo.auditar(ator, "dados.preparacao_removida", conjunto.id)

    def _instalada(self, conjunto: Any, machine_id: str) -> bool:
        """A versão da automação passou da instalação nesta máquina (a etapa de configuração já roda: é onde ela
        espera os dados)."""
        versao = self.repo.versao_na_maquina(conjunto.automation_id, machine_id)
        item = self._item_na_maquina(conjunto, machine_id, versao) if versao else None
        return item is not None and (item.get("state") in ("ok", "aguardando_configuracao", "testando")
                                     or item.get("etapa") in ("configuracao", "testes"))

    def espera_da_preparacao(self, conjunto: Any) -> str | None:
        """Por que a preparação escolhida ainda não começou, em palavras da tela (None: começa no próximo aviso)."""
        espera = self.motivo_da_espera(conjunto)
        return espera[1] if espera else None

    def motivo_da_espera(self, conjunto: Any) -> tuple[str, str] | None:
        """``(codigo, texto)`` do que segura a preparação escolhida (16/12/2026: o código deixa a tela mostrar o estado
        certo): ``nao_enviada``, ``nao_principal``, ``desconectada``, ``outra_operacao``, ``sem_versao`` ou
        ``instalando``. None: começa no próximo aviso da máquina."""
        preparacao = dict(conjunto.preparacao or {})
        machine_id = preparacao.get("maquina_id")
        if not machine_id or preparacao.get("erro"):
            return None
        nome = self._nome(machine_id)
        membro = self.repo.membro(conjunto.id, machine_id)
        if membro is None:
            return "nao_enviada", f"A automação ainda não foi enviada para {nome}."
        if membro.papel != "principal":
            return ("nao_principal",
                    f"{nome} não é a principal dos dados: troque a principal na aba Dados ou escolha a principal aqui.")
        if not self.repo.conectada(machine_id):
            return "desconectada", f"{nome} está desconectada: começa quando ela voltar."
        abertas = [o for o in self.repo.abertas(conjunto.id) if o.exclusiva]
        if abertas:
            outra = abertas[0]
            return ("outra_operacao",
                    f"Outra operação nos dados está {'se recuperando' if outra.estado == 'recuperando' else 'em andamento'} "
                    f"({outra.tipo}): começa quando ela terminar. Se estiver travada, cancele na aba Dados.")
        if not self._instalada(conjunto, machine_id):
            versao = self.repo.versao_na_maquina(conjunto.automation_id, machine_id)
            if versao is None:
                return "sem_versao", f"{nome} ainda não tem uma versão da automação instalada."
            item = self._item_na_maquina(conjunto, machine_id, versao)
            if item is None:
                return "instalando", f"Esperando {nome} informar a instalação da versão {versao}."
            return ("instalando", f"A versão {versao} ainda está em {item.get('etapa') or item.get('state') or 'instalação'} "
                                  f"em {nome}: começa quando chegar à configuração.")
        aguardando = preparacao.get("aguardando")
        if isinstance(aguardando, dict) and aguardando.get("codigo") in ("desconectada", "outra_operacao", "falha"):
            # Nada a segura agora, mas a última tentativa foi recusada: o Portal tenta de novo em até 30 s.
            return (str(aguardando["codigo"]),
                    f"{aguardando.get('mensagem') or 'A última tentativa não começou.'} O Portal tenta de novo em até 30 s.")
        return None

    def _situacao_da_candidata(self, automation_id: int, conjunto: Any | None, machine_id: str) -> dict[str, Any]:
        """Para escolher a máquina dos dados (16/12/2026): a versão vinculada a ela e se a preparação já pode começar lá
        (a versão passou da instalação)."""
        versao = self.repo.versao_na_maquina(automation_id, machine_id)
        pronta = False
        if versao and conjunto is not None:
            item = self._item_na_maquina(conjunto, machine_id, versao)
            pronta = item is not None and (item.get("state") in ("ok", "aguardando_configuracao", "testando")
                                           or item.get("etapa") in ("configuracao", "testes"))
        return {"versao": versao, "pronta_para_dados": pronta}

    def _item_na_maquina(self, conjunto: Any, machine_id: str, versao: str) -> dict[str, Any] | None:
        chave = self._chave(conjunto)
        for item in self.repo.andamento_da_maquina(machine_id).get("items") or []:
            if isinstance(item, dict) and item.get("kind") == "automation" and item.get("key") == chave \
                    and item.get("version") == versao:
                return item
        return None

    def tentar_preparacao(self, automation_id: int, ator: Any) -> Efeito:
        """"Tentar agora": confere de novo e começa a preparação escolhida se nada mais a segura. Uma recusa guardada
        (``erro``) é apagada para tentar outra vez."""
        conjunto = self.repo.conjunto(automation_id, travar=True)
        if conjunto is None or not conjunto.preparacao:
            raise DadosRecusados("Não há preparação escolhida.", 404, "SEM_PREPARACAO")
        conjunto.preparacao = {k: v for k, v in conjunto.preparacao.items() if k not in ("erro", "aguardando")}
        self.repo.auditar(ator, "dados.preparacao_tentada", conjunto.id)
        efeito = Efeito()
        self._iniciar_preparacao(conjunto, efeito)
        return efeito

    def _iniciar_preparacao(self, conjunto: Any, efeito: Efeito) -> None:
        """Começa a preparação escolhida quando a máquina dela é a principal e já tem a versão instalada. Esperando
        (máquina desconectada, operação em andamento): tenta no próximo andamento. Recusada por outro motivo: guarda o
        motivo na escolha, para a tela mostrar, sem repetir."""
        preparacao = dict(conjunto.preparacao or {})
        machine_id = preparacao.get("maquina_id")
        membro = self.repo.membro(conjunto.id, machine_id) if machine_id else None
        if membro is None or membro.papel != "principal" or preparacao.get("erro") or not self._instalada(conjunto, machine_id):
            return
        corpo = {k: preparacao[k] for k in ("tipo", "maquina_id", "caminho", "envio_id") if preparacao.get(k)}
        if preparacao.get("tipo") == "importar":
            corpo["substituir"] = True  # importar pela etapa Dados é pôr estes dados no lugar (com proteção antes)
        if preparacao.get("backup_id"):
            backup = self.repo.backup(preparacao["backup_id"])
            corpo["backup_id"] = backup.id if backup is not None else ""
        ator = SimpleNamespace(id=preparacao.get("escolhida_por"))
        try:  # iniciar só recusa antes de criar a operação; um erro fora do previsto desfaz só esta tentativa
            with self.repo.ponto_de_retorno():
                vista, efeito_da_operacao = self.iniciar(conjunto.automation_id, corpo, ator, automatica=True)
        except DadosRecusados as exc:
            if exc.codigo in ("MAQUINA_DESCONECTADA", "OPERACAO_EM_ANDAMENTO"):
                # Espera, e guarda o porquê (16/12/2026): a tela mostra em vez de "Começando", e a retomada periódica
                # (``retomar_preparacoes``) tenta de novo sem depender de outro aviso da máquina.
                aguardando = {"codigo": "desconectada" if exc.codigo == "MAQUINA_DESCONECTADA" else "outra_operacao",
                              "mensagem": exc.mensagem}
                if preparacao.get("aguardando") != aguardando:
                    conjunto.preparacao = {**preparacao, "aguardando": aguardando}
                return
            conjunto.preparacao = {**preparacao, "erro": exc.mensagem}
            return
        except Exception as exc:  # noqa: BLE001 - 17/12/2026: antes, isto desfazia tudo e a tela ficava em "Começando"
            log.exception("dados: a preparação escolhida do conjunto %s não começou", conjunto.id)
            aguardando = {"codigo": "falha", "mensagem": f"O Portal não conseguiu começar ({type(exc).__name__}): "
                                                         "tenta de novo sozinho."}
            if preparacao.get("aguardando") != aguardando:
                conjunto.preparacao = {**preparacao, "aguardando": aguardando}
            return
        efeito.maquinas |= efeito_da_operacao.maquinas
        if preparacao.get("cadastro") is not None:
            # O cadastro já entrou na escolha (ADR-078): a operação mostra o mesmo resultado e não importa de novo.
            operacao = self.repo.operacao(vista["id"])
            if operacao is not None:
                operacao.argumentos = {**(operacao.argumentos or {}), "cadastro": preparacao["cadastro"]}
        conjunto.preparacao = None

    def retomar_preparacoes(self) -> tuple[Efeito, int]:
        """A cada 30 s (16/12/2026): tenta começar cada preparação escolhida que ainda espera. Antes, ela só andava
        com um aviso novo da máquina; uma recusa passageira (a máquina caiu por um instante) a deixava parada.
        Devolve o efeito e quantas começaram."""
        efeito = Efeito()
        iniciadas = 0
        for conjunto in self.repo.conjuntos_com_preparacao_pendente():
            self._iniciar_preparacao(conjunto, efeito)
            iniciadas += conjunto.preparacao is None
        return efeito, iniciadas

    def cancelar(self, automation_id: int, operacao_id: str, ator: Any) -> Efeito:
        """Para uma operação travada: roda a recuperação (desbloquear a origem, descartar os temporários)."""
        conjunto = self.repo.conjunto(automation_id, travar=True)
        operacao = self.repo.operacao(operacao_id, travar=True)
        if conjunto is None or operacao is None or operacao.conjunto_id != conjunto.id:
            raise DadosRecusados("Operação não encontrada.", 404, "NOT_FOUND")
        if operacao.estado not in ABERTAS:
            raise DadosRecusados("Esta operação já terminou.", 409, "JA_TERMINOU")
        efeito = Efeito()
        passos = [Passo.de_dict(p) for p in operacao.passos]
        if any(p.acao == "trocar_principal" and p.estado == "concluido" for p in passos):
            raise DadosRecusados("A principal já foi trocada: a operação só termina de limpar os temporários.", 409,
                                 "JA_TROCOU")
        abertos = [i for i, p in enumerate(passos) if p.estado in ("enviado", "em_andamento", "pendente")
                   and not p.recuperacao]
        for i in abertos:
            passos = marcar(passos, i, estado="pulado", detalhe="cancelado pela pessoa")
        operacao.passos = [p.como_dict() for p in passos]
        self._falhar(operacao, conjunto, "CANCELADA", "cancelada pela pessoa", efeito)
        if operacao.estado == "falhou":
            operacao.estado = "cancelada"
        self.repo.auditar(ator, "dados.operacao_cancelada", conjunto.id, {"operacao": operacao.id})
        self._avancar(operacao, conjunto, efeito)
        if operacao.estado not in ABERTAS:
            self._preparacao_que_esperava(conjunto.id, efeito)
        return efeito

    def politica_de_backup(self, automation_id: int, corpo: Any, ator: Any) -> None:
        """``{ativo, intervalo_horas (1..720), retencao_dias (1..3650), testar, local?}``."""
        conjunto, declaracao, _ = self._conjunto(automation_id, travar=True)
        if not isinstance(corpo, dict) or not isinstance(corpo.get("ativo"), bool):
            raise DadosRecusados("Envie {ativo, intervalo_horas, retencao_dias, testar, local?}.")
        if corpo["ativo"] and not declaracao.suporta("backup"):
            raise DadosRecusados("A versão não declara manutencao.backup.", 409, "SEM_ROTINA")
        intervalo, retencao = corpo.get("intervalo_horas", 24), corpo.get("retencao_dias", 30)
        if not isinstance(intervalo, int) or not 1 <= intervalo <= 720:
            raise DadosRecusados("intervalo_horas: de 1 a 720.")
        if not isinstance(retencao, int) or not 1 <= retencao <= 3650:
            raise DadosRecusados("retencao_dias: de 1 a 3650.")
        local = validar_caminho_de_dump(corpo["local"]) if _texto(corpo.get("local")) else None
        conjunto.politica_de_backup = {"ativo": corpo["ativo"], "intervalo_horas": intervalo, "retencao_dias": retencao,
                                       "testar": corpo.get("testar") is True, "local": local}
        conjunto.proximo_backup_em = self._agora() + timedelta(hours=intervalo) if corpo["ativo"] else None
        conjunto.atualizado_em = self._agora()
        self.repo.auditar(ator, "dados.politica_de_backup", conjunto.id, dict(conjunto.politica_de_backup))

    def backups_automaticos(self) -> list[str]:
        """Os backups da política que venceram: um por conjunto, com a principal conectada e sem operação exclusiva."""
        iniciadas: list[str] = []
        agora = self._agora()
        for conjunto in self.repo.conjuntos_com_backup_vencido(agora):
            politica = conjunto.politica_de_backup or {}
            conjunto.proximo_backup_em = agora + timedelta(hours=int(politica.get("intervalo_horas") or 24))
            try:
                operacao, _ = self.iniciar(conjunto.automation_id, {"tipo": "backup", "testar": politica.get("testar"),
                                                                    "local": politica.get("local")},
                                           None, automatica=True)
                iniciadas.append(operacao["id"])
            except DadosRecusados:
                continue  # principal desconectada, operação em andamento: tenta no próximo intervalo
        return iniciadas

    # -- o que a máquina recebe e o que impede executar ------------------------------------------------------------
    def para_o_estado_desejado(self, machine_id: str, automation_id: int) -> dict[str, Any] | None:
        conjunto = self.repo.conjunto(automation_id)
        if conjunto is None:
            return None
        membro = self.repo.membro(conjunto.id, machine_id)
        if membro is None:
            return None
        principal = self._principal(conjunto.id)
        if conjunto.tipo == "banco_externo":
            disponivel = True
        elif membro.papel == "usa_principal":
            disponivel = self._disponivel(principal)
        else:
            disponivel = principal is not None
        item: dict[str, Any] = {"conjunto": conjunto.id, "identidade": membro.identidade, "papel": membro.papel,
                                "estrutura": conjunto.estrutura, "tipo": conjunto.tipo, "bloqueio": membro.bloqueio,
                                "principal_disponivel": disponivel}
        if conjunto.tecnologia:
            item["tecnologia"] = conjunto.tecnologia
        return item

    def bloqueio_para_executar(self, version_id: int, machine_id: str | None = None) -> str | None:
        """``None`` se os dados permitem executar a versão (na máquina escolhida, ou em alguma); senão, a frase do
        motivo. Automação com dados executa só na principal ou em quem usa o banco dela (decisão de 11/12/2026): a
        cópia independente e a antiga principal guardam dados, mas não recebem execuções."""
        versao = self.repo.versao(version_id)
        if versao is None:
            return None
        automation_id, numero, manifest = versao
        chave, _ = self._automacao(automation_id)
        declaracao = ler_declaracao(manifest, chave)
        conjunto = self.repo.conjunto(automation_id)
        if declaracao is None or conjunto is None:
            return None
        if declaracao.tipo != conjunto.tipo:
            return (f"A versão {numero} declara persistência {declaracao.tipo}, e os dados da automação são "
                    f"{conjunto.tipo}: publique uma versão compatível.")
        situacao = compatibilidade(conjunto.estrutura, declaracao.estrutura)
        if situacao == "incompativel":
            return (f"A versão {numero} espera a estrutura {declaracao.estrutura} dos dados, mas eles já estão na "
                    f"{conjunto.estrutura}: voltar a versão não volta a estrutura. Execute uma versão compatível.")
        if situacao == "migrar":
            return (f"A versão {numero} espera a estrutura {declaracao.estrutura} dos dados, e eles estão na "
                    f"{conjunto.estrutura}: rode a migração na aba Dados da automação antes de executar.")
        abertas = [o for o in self.repo.abertas(conjunto.id) if o.exclusiva]
        if abertas:
            return (f"Os dados estão em {abertas[0].tipo.replace('_', ' ')} (operação {abertas[0].id}): as execuções "
                    "voltam quando ela terminar.")
        preparacao = conjunto.preparacao or {}
        if preparacao.get("maquina_id"):
            # 16/12/2026: a preparação escolhida (o dump a importar) ainda não aconteceu; executar antes rodaria sem os
            # dados que a pessoa mandou.
            tipo = {"importar": "a importação dos dados", "restaurar": "a restauração do backup",
                    "inicializar": "a preparação do banco"}.get(str(preparacao.get("tipo")), "a preparação dos dados")
            return (f"Os dados ainda não chegaram: {tipo} em {self._nome(preparacao['maquina_id'])} não terminou. As "
                    "execuções liberam quando ela terminar (acompanhe na etapa Dados ou na aba Dados).")
        membros = self.repo.membros(conjunto.id)
        principal = next((m for m in membros if m.papel == "principal"), None)
        if conjunto.tipo != "banco_externo" and principal is None:
            return "A automação ainda não tem máquina principal dos dados: defina na aba Dados da automação."
        prontas = []
        for membro in membros:
            if membro.bloqueio or membro.validacao != "ok" or membro.papel in ("antiga_principal", "copia"):
                continue
            if membro.papel == "usa_principal" and conjunto.tipo != "banco_externo" and not self._disponivel(principal):
                continue
            if self.repo.conectada(membro.machine_id):
                prontas.append(membro)
        if machine_id is not None and prontas:
            if any(m.machine_id == machine_id for m in prontas):
                return None
            escolhida = next((m for m in membros if m.machine_id == machine_id), None)
            papel = {"copia": "tem uma cópia independente dos dados", "antiga_principal": "foi a principal (os dados de lá "
                     "ficaram protegidos)"}.get(escolhida.papel if escolhida else "", "não está com os dados prontos")
            alvo = principal.machine_id if principal is not None else prontas[0].machine_id
            return (f"{self._nome(machine_id)} {papel}: esta automação executa só na máquina principal dos dados "
                    f"({self._nome(alvo)}).")
        if prontas:
            return None
        if principal is not None and not self.repo.conectada(principal.machine_id):
            return (f"A máquina principal dos dados ({self._nome(principal.machine_id)}) está desconectada e nenhuma "
                    "outra tem os dados prontos: as execuções ficam bloqueadas até ela voltar.")
        pendente = next((m for m in membros if m.validacao == "falhou"), None)
        if pendente is not None:
            return (f"Os dados em {self._nome(pendente.machine_id)} não passaram na validação "
                    f"({pendente.validacao_codigo or 'falhou'}): veja a aba Dados da automação.")
        return "Nenhuma máquina tem os dados desta automação validados ainda: veja a aba Dados da automação."

    # -- tela ------------------------------------------------------------------------------------------------------
    def _operacao_para_tela(self, operacao: Any) -> dict[str, Any]:
        passos = [Passo.de_dict(p) for p in operacao.passos]
        return {
            "id": operacao.id, "tipo": operacao.tipo, "estado": operacao.estado, "automatica": operacao.automatica,
            "origem": operacao.origem_machine_id, "destino": operacao.destino_machine_id, "versao": operacao.versao,
            "codigo": operacao.codigo, "erro": operacao.erro, "criada_em": operacao.criada_em,
            "atualizada_em": operacao.atualizada_em, "terminada_em": operacao.terminada_em,
            "envio": bool((operacao.argumentos or {}).get("envio_id")),
            "cadastro": (operacao.argumentos or {}).get("cadastro"),
            "passos": [{"chave": p.chave, "acao": p.acao, "titulo": resumo_do_passo(p), "onde": p.onde,
                        "recuperacao": p.recuperacao, "estado": p.estado, "detalhe": p.detalhe, "codigo": p.codigo}
                       for p in passos if not (p.recuperacao and p.estado == "pendente")],
        }

    def ver(self, automation_id: int) -> dict[str, Any]:
        _, nome = self._automacao(automation_id)
        declaracao, versao = self.declaracao(automation_id)
        resposta: dict[str, Any] = {"automacao": {"id": automation_id, "nome": nome},
                                    "versao": {"id": versao[0], "versao": versao[1]} if versao else None,
                                    "declaracao": declaracao.como_dict() if declaracao else None}
        conjunto = self.repo.conjunto(automation_id)
        if declaracao is not None:
            # Quem pode ficar com os dados (para escolher antes de a versão chegar) e a preparação escolhida.
            candidatas = self.repo.maquinas_com_agent()
            resposta["candidatas"] = [{"id": i, "nome": n, "conectada": self.repo.conectada(i),
                                       **self._situacao_da_candidata(automation_id, conjunto, i)}
                                      for i, n in sorted(candidatas.items(), key=lambda x: x[1].lower())]
            preparacao = dict((conjunto.preparacao if conjunto is not None else None) or {})
            espera = self.motivo_da_espera(conjunto) if preparacao else None
            resposta["preparacao"] = ({**{k: v for k, v in preparacao.items() if k not in ("escolhida_por", "aguardando")},
                                       "maquina_nome": candidatas.get(preparacao.get("maquina_id"), self._nome(preparacao.get("maquina_id"))),
                                       "espera": espera[1] if espera else None,
                                       "espera_codigo": espera[0] if espera else None}
                                      if preparacao else None)
        if declaracao is None or conjunto is None:
            resposta.update({"conjunto": None, "maquinas": [], "operacoes": [], "backups": [], "pendencias": []})
            return resposta
        membros = self.repo.membros(conjunto.id)
        principal = next((m for m in membros if m.papel == "principal"), None)
        maquinas_da_automacao = self.repo.maquinas_da_automacao(automation_id)
        nomes = self.repo.nomes({m.machine_id for m in membros} | set(maquinas_da_automacao))
        maquinas = []
        for membro in sorted(membros, key=lambda m: (m.papel != "principal", nomes.get(m.machine_id, "").lower())):
            conectada = self.repo.conectada(membro.machine_id)
            maquinas.append({
                "id": membro.machine_id, "nome": nomes.get(membro.machine_id, membro.machine_id), "papel": membro.papel,
                "conectada": conectada, "bloqueio": membro.bloqueio, "identidade": membro.identidade,
                "identidade_lida": membro.identidade_lida, "estrutura": membro.estrutura,
                "dados_presentes": membro.dados_presentes, "validacao": membro.validacao,
                "validacao_codigo": membro.validacao_codigo, "validacao_detalhe": membro.validacao_detalhe,
                "validado_em": membro.validado_em,
                "versao_instalada": self.repo.versao_na_maquina(automation_id, membro.machine_id),
                "opcoes": [o["papel"] for o in papeis_para_nova_maquina(declaracao, principal is not None)]
                if membro.papel == "copia" else [],
            })
        pendencias = self._pendencias(conjunto, declaracao, versao, membros, principal)
        resposta.update({
            "conjunto": {"id": conjunto.id, "chave": conjunto.chave, "identidade": conjunto.identidade,
                         "tipo": conjunto.tipo, "tecnologia": conjunto.tecnologia, "estrutura": conjunto.estrutura,
                         "estrutura_da_versao": declaracao.estrutura,
                         "compatibilidade": compatibilidade(conjunto.estrutura, declaracao.estrutura),
                         "principal": principal.machine_id if principal else None,
                         "principal_disponivel": self._disponivel(principal) if principal else conjunto.tipo == "banco_externo",
                         "conexao": conjunto.conexao, "politica_de_backup": conjunto.politica_de_backup,
                         "proximo_backup_em": conjunto.proximo_backup_em,
                         "replicacao": bool(declaracao.capacidades.get("replicacao")),
                         "operacoes_possiveis": [t for t in OPERACOES if declaracao.suporta(t)]},
            "maquinas": maquinas,
            "operacoes": [self._operacao_para_tela(o) for o in self.repo.operacoes(conjunto.id)],
            "backups": [{"id": b.id, "tipo": b.tipo, "maquina": b.machine_id,
                         "maquina_nome": nomes.get(b.machine_id or "", b.machine_id), "local": b.local,
                         "tamanho": b.tamanho, "sha256": b.sha256, "estrutura": b.estrutura, "identidade": b.identidade,
                         "validacao": b.validacao, "validado_em": b.validado_em, "criado_em": b.criado_em,
                         "retencao_dias": b.retencao_dias, "tecnologia": b.tecnologia}
                        for b in self.repo.backups(conjunto.id)],
            "pendencias": pendencias,
        })
        return resposta

    def _pendencias(self, conjunto: Any, declaracao: Declaracao, versao: Any, membros: list[Any],
                    principal: Any | None) -> list[str]:
        pendencias: list[str] = []
        if conjunto.preparacao:
            preparacao = conjunto.preparacao
            if preparacao.get("erro"):
                pendencias.append(f"A preparação escolhida não começou: {preparacao['erro']} Troque a escolha ou use as "
                                  "ações da máquina.")
            else:
                pendencias.append(f"Preparação escolhida ({preparacao.get('tipo')} em {self._nome(preparacao.get('maquina_id'))}): "
                                  + (self.espera_da_preparacao(conjunto) or "começa no próximo aviso da máquina."))
            return pendencias
        if declaracao.tipo != "banco_externo" and principal is None:
            pendencias.append("Defina a máquina principal: ela fica com os dados oficiais.")
        if principal is not None:
            if not self.repo.conectada(principal.machine_id):
                pendencias.append(f"A principal ({self._nome(principal.machine_id)}) está desconectada: as execuções que "
                                  "dependem dela ficam bloqueadas.")
            if principal.validacao is None:
                pendencias.append("A principal ainda não validou os dados: inicialize (banco vazio ou adotar o que já "
                                  "existe), importe um dump ou valide.")
            elif principal.validacao == "falhou":
                pendencias.append(f"A validação na principal falhou ({principal.validacao_codigo}): "
                                  f"{principal.validacao_detalhe or ''}".strip())
        situacao = compatibilidade(conjunto.estrutura, declaracao.estrutura)
        if situacao == "migrar":
            pendencias.append(f"A versão {versao[1]} espera a estrutura {declaracao.estrutura}; os dados estão na "
                              f"{conjunto.estrutura}: rode a migração.")
        elif situacao == "incompativel":
            pendencias.append(f"Os dados estão na estrutura {conjunto.estrutura}, mais nova que a da versão {versao[1]} "
                              f"({declaracao.estrutura}): essa versão não roda.")
        for membro in membros:
            if membro.papel == "copia" and not membro.dados_presentes:
                pendencias.append(f"{self._nome(membro.machine_id)} espera os dados: copie da principal, inicialize "
                                  "uma cópia vazia ou transfira a principal para ela.")
        if not declaracao.suporta("backup"):
            pendencias.append("A versão não declara manutencao.backup: o Portal não consegue pedir backup.")
        return pendencias


def _iso(valor: datetime | None) -> str | None:
    if valor is None:
        return None
    return valor.astimezone(UTC).isoformat().replace("+00:00", "Z")
