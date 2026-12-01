"""Publicação assinada (Fase 2 do Agent novo, 27/11/2026): estados e motivos, sem framework.

Uma versão com pacote só vai ao Agent com o manifesto assinado por uma chave de conteúdo que a raiz
declarou (``contracts/release/v1``). A chave fica no Azure Key Vault ou, sem ele, num arquivo cifrado
com senha no PC de quem publica (Fase 5, ``tools/publicacao``). Estado da assinatura de uma versão:

- ``aguardando``: versão nova com pacote, ainda sem assinatura (o botão "Assinar e publicar");
- ``assinada``: publicada com o envelope assinado (vai ao Agent);
- ``sem_assinatura``: versão de antes da publicação assinada (também pode ser assinada);
- ``nao_se_aplica``: automação externa (modo direto) ou versão sem pacote: nada a assinar.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Mapping

AGUARDANDO = "aguardando"
ASSINADA = "assinada"
SEM_ASSINATURA = "sem_assinatura"
NAO_SE_APLICA = "nao_se_aplica"

PEDIDO_VALE = timedelta(minutes=10)
# Assinar no PC: baixar o pedido, rodar a ferramenta (senha da chave) e enviar o envelope pode levar mais que
# os 10 minutos do login Microsoft. O que se assina continua fixo: o manifesto e o hash do pedido.
PEDIDO_NO_PC_VALE = timedelta(hours=24)
FORMATO_DO_PEDIDO_NO_PC = "biason-pedido-de-assinatura/1"
LIMITE_DO_ENVELOPE_NO_PC = 65_536
TIPO_DA_AUTOMACAO = "automacao"
PISO_INICIAL = "0.0.0"

# Códigos do Portal, além dos 10 do contrato (``Recusa``): a versão não tem envelope, ou não há
# declaração de chaves recebida.
SEM_ENVELOPE = "SEM_ASSINATURA"
SEM_DECLARACAO = "SEM_DECLARACAO"

# Motivos fixos da recusa de uma assinatura (vão no fragmento da volta, na auditoria e no histórico).
PEDIDO_INVALIDO = "pedido_invalido"          # vencido, já usado, de outra pessoa ou de outra versão
VERSAO_MUDOU = "versao_mudou"                # a versão ou o pacote mudou depois do pedido
RAIZ_NAO_CRIADA = "raiz_nao_criada"
DECLARACAO_INVALIDA = "declaracao_invalida"  # sem declaração, vencida ou de outra raiz (o código diz qual)
CHAVE_NAO_DECLARADA = "chave_nao_declarada"  # a chave do cofre não está declarada com o papel certo
COFRE_INDISPONIVEL = "cofre_indisponivel"    # o Key Vault recusou (sem permissão, chave errada) ou não respondeu
ASSINATURA_INVALIDA = "assinatura_invalida"  # o Key Vault devolveu uma assinatura que não confere
NAO_PUBLICAVEL = "nao_publicavel"            # o pacote ou o runtime deixou de valer para publicar
ENVELOPE_INVALIDO = "envelope_invalido"      # assinado no PC: o arquivo enviado não passa na cadeia (o código diz onde)

TEXTOS = {
    PEDIDO_INVALIDO: "O pedido de assinatura venceu ou já foi usado. Prepare de novo.",
    VERSAO_MUDOU: "A versão ou o pacote mudou depois do pedido. Prepare de novo.",
    RAIZ_NAO_CRIADA: "A raiz de confiança ainda não foi criada (contracts/release/v1/raiz/raiz.pem).",
    DECLARACAO_INVALIDA: "A declaração de chaves não vale (falta, venceu ou é de outra raiz). Veja Configurações > Publicação.",
    CHAVE_NAO_DECLARADA: "A chave de conteúdo do Key Vault não está na declaração de chaves vigente.",
    COFRE_INDISPONIVEL: "O Key Vault recusou ou não respondeu. Confira a permissão da conta na chave e tente de novo.",
    ASSINATURA_INVALIDA: "O Key Vault devolveu uma assinatura que não confere com a chave declarada. Nada foi gravado.",
    NAO_PUBLICAVEL: "A versão não pode ser publicada agora (pacote ou runtime).",
    ENVELOPE_INVALIDO: "O manifesto assinado enviado não confere. Nada foi gravado.",
}


class EntradaInvalida(ValueError):
    """O ``automation.yaml`` da versão não diz como o Agent roda o pacote de um jeito que ele saiba rodar."""


# A entrada do manifesto assinado (``contracts/release/v1``, regra S3): o Agent só aprende a rodar a automação
# por ela. Vem do automation.yaml da versão (``entrypoint`` e ``execution.mode``), já lido e guardado.
TIPOS_DE_ENTRADA = ("powershell-script", "executable", "python-module", "python-function")
MODO_DA_ENTRADA = {"interactive": "tela", "browser": "navegador", "background": "segundo_plano",
                   "tela": "tela", "navegador": "navegador", "segundo_plano": "segundo_plano"}


def chave_da_automacao(key: str | None, manifesto: Mapping[str, Any] | None, slug: str | None) -> str:
    """A chave que vai no manifesto assinado: a mesma que a Fila põe na oferta ao Agent (a ``key`` da automação, senão
    o ``automation.id`` do automation.yaml) e, sem nenhuma das duas, o slug. O Agent recusa manifesto de outra chave."""
    if key:
        return key
    automacao = manifesto.get("automation") if isinstance(manifesto, Mapping) else None
    declarada = automacao.get("id") if isinstance(automacao, Mapping) else None
    return str(declarada) if declarada else str(slug or "")


def entrada_da_versao(manifesto: Mapping[str, Any] | None) -> dict[str, Any]:
    """``{modo, tipo, caminho?, modulo?, funcao?, argumentos?}`` a partir do manifesto normalizado da versão.
    Levanta ``EntradaInvalida`` com a mensagem para a tela. A forma final (caminho entre os arquivos do
    pacote, módulo, argumentos) é conferida pelo contrato ao montar o manifesto."""
    manifesto = manifesto if isinstance(manifesto, Mapping) else {}
    entrypoint = manifesto.get("entrypoint") if isinstance(manifesto.get("entrypoint"), Mapping) else {}
    execucao = manifesto.get("execution") if isinstance(manifesto.get("execution"), Mapping) else {}
    tipo = entrypoint.get("type")
    if tipo == "browser-playwright":
        raise EntradaInvalida("Automação do tipo browser-playwright ainda não roda pelo Portal Biason. "
                              "Use python-module ou python-function com o navegador dentro da automação.")
    if tipo not in TIPOS_DE_ENTRADA:
        raise EntradaInvalida(f"O automation.yaml desta versão não diz como rodar (entrypoint.type: {tipo or 'vazio'}).")
    modo = MODO_DA_ENTRADA.get(str(execucao.get("mode") or ""))
    if modo is None:
        raise EntradaInvalida("O automation.yaml desta versão não diz o modo (execution.mode: tela, navegador ou segundo_plano).")
    entrada: dict[str, Any] = {"modo": modo, "tipo": tipo}
    if tipo in ("powershell-script", "executable"):
        entrada["caminho"] = _texto(entrypoint.get("path"), "entrypoint.path")
    else:
        entrada["modulo"] = _texto(entrypoint.get("module"), "entrypoint.module")
        if tipo == "python-function":
            entrada["funcao"] = _texto(entrypoint.get("function") or entrypoint.get("callable"), "entrypoint.function")
    argumentos = entrypoint.get("argumentos", entrypoint.get("args"))
    if argumentos is not None:
        if not isinstance(argumentos, list) or not all(isinstance(a, str) for a in argumentos):
            raise EntradaInvalida("entrypoint.argumentos precisa ser uma lista de textos.")
        entrada["argumentos"] = list(argumentos)
    return entrada


def _texto(valor: Any, campo: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise EntradaInvalida(f"O automation.yaml desta versão não traz {campo}.")
    return valor


def estado_da_assinatura(*, externa: bool, tem_pacote: bool, assinada: bool, exigida: bool) -> str:
    if assinada:
        return ASSINADA
    if externa or not tem_pacote:
        return NAO_SE_APLICA
    return AGUARDANDO if exigida else SEM_ASSINATURA


def pode_assinar(estado: str, status_da_versao: str) -> bool:
    """Assina-se o que tem pacote e ainda não foi assinado, fora as versões bloqueadas ou depreciadas."""
    return estado in (AGUARDANDO, SEM_ASSINATURA) and status_da_versao not in ("blocked", "deprecated")
