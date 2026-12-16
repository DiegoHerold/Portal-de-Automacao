"""Dados das automações: as regras (Agent 0.5.0, 11/12/2026; ADR-071, ``contracts/dados/v1``).

O Portal guarda só o registro administrativo de cada **conjunto de dados**: a identidade (um UUID gravado dentro dos
próprios dados), a máquina principal, o papel de cada máquina, a estrutura, os backups (local, tamanho e hash) e o
histórico das operações. O conteúdo nunca passa por aqui.

Uma operação é uma lista de **passos**. Os passos ``agent`` viram ``agent.dados.pedido`` para uma máquina; os passos
``portal`` o próprio Portal faz (esperar a prontidão do destino, trocar a principal). O Portal só manda o passo seguinte
quando o anterior contou ``concluido``. Falhou: os passos de **recuperação** da operação rodam (desbloquear a origem,
descartar os temporários) e ela termina ``recuperada``; nada é apagado da origem.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field, replace
from typing import Any

TIPOS = ("arquivos", "banco_local", "banco_compartilhado", "banco_externo")
POR_REDE = ("banco_compartilhado", "banco_externo")
TECNOLOGIAS = ("sqlite", "postgresql", "mysql", "mariadb", "sqlserver", "arquivos", "outro")
PAPEIS = ("principal", "usa_principal", "copia", "antiga_principal")
BLOQUEIOS = ("transferencia", "migracao", "transferido", "manutencao")
ROTINAS = ("inicializar", "backup", "restaurar", "migrar", "validar", "verificar_estrutura", "diagnosticar", "replicar")
ACOES_DO_AGENT = ("validar", "inicializar", "backup", "testar_backup", "restaurar", "migrar", "exportar", "receber",
                  "bloquear", "desbloquear", "diagnosticar", "descartar")

# Operações que a pessoa pede (o tipo da operação) e o que cada uma precisa que a versão declare em manutencao.
OPERACOES = {
    "validar": ("validar",),
    "inicializar": ("inicializar", "validar"),
    "backup": ("backup",),
    "testar_backup": ("restaurar", "validar"),
    "restaurar": ("backup", "restaurar", "validar"),
    "importar": ("restaurar", "validar"),
    "copiar": ("backup", "restaurar", "validar"),
    "transferir_principal": ("backup", "restaurar", "validar"),
    "migrar": ("migrar", "validar"),
    "diagnosticar": ("diagnosticar",),
}
# Só uma operação que mexe nos dados por conjunto; validar e diagnosticar podem rodar ao lado.
EXCLUSIVAS = frozenset({"inicializar", "restaurar", "importar", "copiar", "transferir_principal", "migrar"})

ESTADOS_DA_OPERACAO = ("em_andamento", "concluida", "falhou", "recuperando", "recuperada", "cancelada")
ABERTAS = ("em_andamento", "recuperando")
ESTADOS_DO_PASSO = ("pendente", "enviado", "em_andamento", "concluido", "falhou", "recusado", "pulado")

VALIDADE_DA_TRANSFERENCIA_S = 2 * 3600
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_CAMINHO = re.compile(r"^(?:[A-Za-z]:\\|\\\\[^\\/:*?\"<>|]+\\[^\\/:*?\"<>|]+)[^*?\"<>|]*$")


class DadosRecusados(ValueError):
    def __init__(self, mensagem: str, status: int = 422, codigo: str = "VALIDATION_ERROR") -> None:
        super().__init__(mensagem)
        self.mensagem, self.status, self.codigo = mensagem, status, codigo


def nova_identidade() -> str:
    return str(uuid.uuid4())


def identidade_valida(valor: Any) -> bool:
    return isinstance(valor, str) and bool(_UUID.match(valor))


# -- o que a versão declara ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Declaracao:
    """O bloco ``persistencia`` (e as rotinas de ``manutencao``) de uma versão."""

    tipo: str
    conjunto: str
    tecnologia: str | None
    estrutura: int | None
    arquivos: tuple[str, ...]
    capacidades: dict[str, bool]
    rotinas: frozenset[str]
    conexao: dict[str, Any] = field(default_factory=dict)

    @property
    def por_rede(self) -> bool:
        return self.tipo in POR_REDE

    def suporta(self, operacao: str) -> bool:
        return all(r in self.rotinas for r in OPERACOES.get(operacao, ()))

    def como_dict(self) -> dict[str, Any]:
        return {"tipo": self.tipo, "conjunto": self.conjunto, "tecnologia": self.tecnologia, "estrutura": self.estrutura,
                "arquivos": list(self.arquivos), "capacidades": dict(self.capacidades), "rotinas": sorted(self.rotinas),
                "conexao": dict(self.conexao)}


def ler_declaracao(manifest: Any, chave_da_automacao: str) -> Declaracao | None:
    """``None``: a versão não declara persistência, ou declara ``nenhuma``. O manifesto já passou pelo contrato."""
    if not isinstance(manifest, dict) or not isinstance(manifest.get("persistencia"), dict):
        return None
    bloco = manifest["persistencia"]
    tipo = bloco.get("tipo")
    if tipo not in TIPOS:
        return None
    manutencao = manifest.get("manutencao") if isinstance(manifest.get("manutencao"), dict) else {}
    estrutura = bloco.get("estrutura")
    capacidades = bloco.get("capacidades") if isinstance(bloco.get("capacidades"), dict) else {}
    return Declaracao(
        tipo=tipo,
        conjunto=str(bloco.get("conjunto") or chave_da_automacao),
        tecnologia=bloco.get("tecnologia") if bloco.get("tecnologia") in TECNOLOGIAS else (
            "arquivos" if tipo == "arquivos" else None),
        estrutura=estrutura if isinstance(estrutura, int) and not isinstance(estrutura, bool) else None,
        arquivos=tuple(str(a) for a in bloco.get("arquivos") or [] if isinstance(a, str)),
        capacidades={k: bool(v) for k, v in capacidades.items() if isinstance(v, bool)},
        rotinas=frozenset(k for k in ROTINAS if isinstance(manutencao.get(k), str)),
        conexao=dict(bloco.get("conexao") or {}),
    )


def compatibilidade(estrutura_dos_dados: int | None, estrutura_da_versao: int | None) -> str:
    """``ok``, ``migrar`` (a versão espera uma estrutura mais nova), ``incompativel`` (os dados já estão numa estrutura
    mais nova que a da versão: voltar a versão não volta a estrutura) ou ``desconhecida`` (falta um dos dois)."""
    if estrutura_dos_dados is None or estrutura_da_versao is None:
        return "desconhecida"
    if estrutura_da_versao == estrutura_dos_dados:
        return "ok"
    return "migrar" if estrutura_da_versao > estrutura_dos_dados else "incompativel"


def papeis_para_nova_maquina(declaracao: Declaracao, tem_principal: bool) -> list[dict[str, str]]:
    """O que a pessoa pode escolher para uma máquina que passa a ter a automação."""
    if declaracao.tipo == "banco_externo":
        return [{"papel": "usa_principal", "descricao": "Usar o banco externo declarado (as mesmas variáveis de conexão)."}]
    if not tem_principal:
        return [{"papel": "principal", "descricao": "Esta máquina fica com os dados oficiais."}]
    opcoes: list[dict[str, str]] = []
    if declaracao.por_rede:
        opcoes.append({"papel": "usa_principal",
                       "descricao": "Usar o banco da máquina principal pela rede, sem copiar nada."})
    if declaracao.suporta("copiar"):
        opcoes.append({"papel": "copia",
                       "descricao": "Receber uma cópia independente dos dados da principal (outra identidade)."})
    if declaracao.suporta("transferir_principal"):
        opcoes.append({"papel": "transferir_principal",
                       "descricao": "Passar a ser a máquina principal (os dados vêm da principal atual, que fica protegida)."})
    return opcoes


# -- passos das operações -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Passo:
    """Um passo: ``agent`` (pedido para a máquina ``onde``: ``origem`` ou ``destino``) ou ``portal``."""

    chave: str
    acao: str
    onde: str  # origem | destino | portal
    argumentos: dict[str, Any] = field(default_factory=dict)
    recuperacao: bool = False
    estado: str = "pendente"
    detalhe: str | None = None
    codigo: str | None = None
    resultado: dict[str, Any] | None = None

    def como_dict(self) -> dict[str, Any]:
        return {"chave": self.chave, "acao": self.acao, "onde": self.onde, "argumentos": self.argumentos,
                "recuperacao": self.recuperacao, "estado": self.estado, "detalhe": self.detalhe, "codigo": self.codigo,
                "resultado": self.resultado}

    @classmethod
    def de_dict(cls, bruto: dict[str, Any]) -> Passo:
        return cls(chave=bruto["chave"], acao=bruto["acao"], onde=bruto["onde"],
                   argumentos=dict(bruto.get("argumentos") or {}), recuperacao=bool(bruto.get("recuperacao")),
                   estado=bruto.get("estado") or "pendente", detalhe=bruto.get("detalhe"), codigo=bruto.get("codigo"),
                   resultado=bruto.get("resultado"))


def _p(chave: str, acao: str, onde: str, recuperacao: bool = False, **argumentos: Any) -> Passo:
    return Passo(chave=chave, acao=acao, onde=onde, recuperacao=recuperacao,
                 argumentos={k: v for k, v in argumentos.items() if v is not None})


def planejar(tipo: str, *, ha_dados_no_destino: bool = False, substituir: bool = False, caminho: str | None = None,
             backup_id: str | None = None, estrutura_alvo: int | None = None, nova_identidade_da_copia: str | None = None,
             local: str | None = None, testar: bool = False, envio: dict[str, Any] | None = None) -> list[Passo]:
    """Os passos de uma operação. ``origem``: a máquina principal (ou a única envolvida); ``destino``: a outra."""
    if tipo == "validar":
        return [_p("validar", "validar", "origem")]
    if tipo == "diagnosticar":
        return [_p("diagnosticar", "diagnosticar", "origem")]
    if tipo == "inicializar":
        return [_p("inicializar", "inicializar", "origem"), _p("validar", "validar", "origem")]
    if tipo == "backup":
        passos = [_p("backup", "backup", "origem", local=local)]
        if testar:
            passos.append(_p("testar_backup", "testar_backup", "origem", origem_do_passo="backup"))
        return passos
    if tipo == "testar_backup":
        return [_p("testar_backup", "testar_backup", "origem", origem={"tipo": "backup", "id": backup_id})]
    if tipo in ("restaurar", "importar"):
        # importar: o dump na máquina (caminho) ou o que a pessoa enviou pela tela (envio, ADR-075).
        origem = (envio if envio else {"tipo": "caminho", "caminho": caminho}) if tipo == "importar" \
            else {"tipo": "backup", "id": backup_id}
        passos = []
        if ha_dados_no_destino:
            if not substituir:
                raise DadosRecusados("Esta máquina já tem dados deste conjunto. Para pôr outros no lugar, marque "
                                     "\"substituir\": antes, o Portal pede um backup de proteção dos dados atuais.")
            passos.append(_p("protecao", "backup", "origem", motivo="proteção antes de substituir"))
        elif substituir:
            # O Portal não sabe de dados na máquina, mas a pessoa pediu para pôr estes no lugar (a importação da etapa
            # Dados): se a máquina tiver algum, ele vai para o backup de proteção antes; sem nenhum, o passo é pulado.
            passos.append(_p("protecao", "backup", "origem", motivo="proteção antes de substituir", se_houver_dados=True))
        passos += [_p("restaurar", "restaurar", "origem", origem=origem, substituir=(ha_dados_no_destino or substituir) or None),
                   _p("validar", "validar", "origem")]
        return passos
    if tipo == "copiar":
        passos = [_p("exportar", "exportar", "origem")]
        if ha_dados_no_destino:
            if not substituir:
                raise DadosRecusados("A máquina de destino já tem dados deste conjunto. Marque \"substituir\" para pôr "
                                     "a cópia no lugar (com backup de proteção antes).")
            passos.append(_p("protecao", "backup", "destino", motivo="proteção antes de receber a cópia"))
        passos += [
            _p("receber", "receber", "destino", origem_do_passo="exportar"),
            _p("restaurar", "restaurar", "destino", origem={"tipo": "transferencia"}, nova_identidade=nova_identidade_da_copia,
               substituir=ha_dados_no_destino or None),
            _p("validar", "validar", "destino"),
            _p("descartar_origem", "descartar", "origem"),
            _p("descartar_destino", "descartar", "destino"),
            _p("rec_descartar_origem", "descartar", "origem", recuperacao=True),
            _p("rec_descartar_destino", "descartar", "destino", recuperacao=True),
        ]
        return passos
    if tipo == "transferir_principal":
        passos = [_p("bloquear", "bloquear", "origem", motivo="transferencia", aguardar_execucoes_s=1800),
                  _p("exportar", "exportar", "origem")]
        if ha_dados_no_destino:
            passos.append(_p("protecao", "backup", "destino", motivo="proteção antes de receber o conjunto oficial"))
        passos += [
            _p("receber", "receber", "destino", origem_do_passo="exportar"),
            _p("restaurar", "restaurar", "destino", origem={"tipo": "transferencia"}, substituir=ha_dados_no_destino or None),
            _p("validar", "validar", "destino"),
            _p("prontidao", "aguardar_prontidao", "portal"),
            _p("trocar", "trocar_principal", "portal"),
            _p("proteger_origem", "bloquear", "origem", motivo="transferido"),
            _p("descartar_origem", "descartar", "origem"),
            _p("descartar_destino", "descartar", "destino"),
            _p("rec_desbloquear_origem", "desbloquear", "origem", recuperacao=True),
            _p("rec_descartar_destino", "descartar", "destino", recuperacao=True),
            _p("rec_descartar_origem", "descartar", "origem", recuperacao=True),
        ]
        return passos
    if tipo == "migrar":
        if estrutura_alvo is None:
            raise DadosRecusados("Diga até qual estrutura migrar.")
        return [
            _p("bloquear", "bloquear", "origem", motivo="migracao", aguardar_execucoes_s=1800),
            _p("migrar", "migrar", "origem", estrutura_alvo=estrutura_alvo),
            _p("validar", "validar", "origem"),
            _p("desbloquear", "desbloquear", "origem"),
            _p("rec_desbloquear", "desbloquear", "origem", recuperacao=True),
        ]
    raise DadosRecusados(f"Operação desconhecida: {tipo}.")


def proximo(passos: list[Passo], recuperando: bool) -> int | None:
    """O índice do próximo passo a mandar (ou ``None`` se não há). Recuperando, só os de recuperação."""
    for indice, passo in enumerate(passos):
        if passo.recuperacao != recuperando:
            continue
        if passo.estado == "pendente" or (passo.onde == "portal" and passo.estado == "em_andamento"):
            return indice  # o passo do Portal que espera (prontidão) é conferido de novo
        if passo.estado in ("enviado", "em_andamento"):
            return None  # esperando o Agent
    return None


def marcar(passos: list[Passo], indice: int, **mudancas: Any) -> list[Passo]:
    novos = list(passos)
    novos[indice] = replace(novos[indice], **mudancas)
    return novos


def resumo_do_passo(passo: Passo) -> str:
    textos = {
        "validar": "validar os dados", "inicializar": "inicializar ou adotar os dados", "backup": "gerar backup",
        "testar_backup": "testar a restauração do backup", "restaurar": "restaurar", "migrar": "migrar a estrutura",
        "exportar": "exportar e abrir a transferência", "receber": "receber da outra máquina",
        "bloquear": "suspender gravações", "desbloquear": "liberar gravações", "diagnosticar": "diagnosticar a conexão",
        "descartar": "apagar os temporários", "aguardar_prontidao": "esperar os testes de prontidão",
        "trocar_principal": "trocar a máquina principal",
    }
    return textos.get(passo.acao, passo.acao)


def validar_caminho_de_dump(caminho: Any) -> str:
    """Um caminho da máquina (``C:\\...``) ou de rede (``\\\\servidor\\pasta\\...``). O arquivo nunca vem ao Portal."""
    texto = str(caminho or "").strip()
    if not _CAMINHO.match(texto) or ".." in texto.replace("\\", "/").split("/") or len(texto) > 400:
        raise DadosRecusados("Informe o caminho do dump na máquina principal (ex.: D:\\backups\\empresas.db) ou numa "
                             "pasta de rede (\\\\servidor\\pasta\\arquivo). O arquivo não é enviado ao Portal.")
    return texto
