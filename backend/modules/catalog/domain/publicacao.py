"""Publicação assinada (Fase 2 do Agent novo, 27/11/2026): estados e motivos, sem framework.

Uma versão com pacote só vai ao Agent com o manifesto assinado por uma chave do Key Vault que a raiz
declarou (``contracts/release/v1``). Estado da assinatura de uma versão:

- ``aguardando``: versão nova com pacote, ainda sem assinatura (o botão "Assinar e publicar");
- ``assinada``: publicada com o envelope assinado (vai ao Agent);
- ``sem_assinatura``: versão de antes da publicação assinada (também pode ser assinada);
- ``nao_se_aplica``: automação externa (modo direto) ou versão sem pacote: nada a assinar.
"""

from __future__ import annotations

from datetime import timedelta

AGUARDANDO = "aguardando"
ASSINADA = "assinada"
SEM_ASSINATURA = "sem_assinatura"
NAO_SE_APLICA = "nao_se_aplica"

PEDIDO_VALE = timedelta(minutes=10)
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

TEXTOS = {
    PEDIDO_INVALIDO: "O pedido de assinatura venceu ou já foi usado. Prepare de novo.",
    VERSAO_MUDOU: "A versão ou o pacote mudou depois do pedido. Prepare de novo.",
    RAIZ_NAO_CRIADA: "A raiz de confiança ainda não foi criada (contracts/release/v1/raiz/raiz.pem).",
    DECLARACAO_INVALIDA: "A declaração de chaves não vale (falta, venceu ou é de outra raiz). Veja Configurações > Publicação.",
    CHAVE_NAO_DECLARADA: "A chave de conteúdo do Key Vault não está na declaração de chaves vigente.",
    COFRE_INDISPONIVEL: "O Key Vault recusou ou não respondeu. Confira a permissão da conta na chave e tente de novo.",
    ASSINATURA_INVALIDA: "O Key Vault devolveu uma assinatura que não confere com a chave declarada. Nada foi gravado.",
    NAO_PUBLICAVEL: "A versão não pode ser publicada agora (pacote ou runtime).",
}


def estado_da_assinatura(*, externa: bool, tem_pacote: bool, assinada: bool, exigida: bool) -> str:
    if assinada:
        return ASSINADA
    if externa or not tem_pacote:
        return NAO_SE_APLICA
    return AGUARDANDO if exigida else SEM_ASSINATURA


def pode_assinar(estado: str, status_da_versao: str) -> bool:
    """Assina-se o que tem pacote e ainda não foi assinado, fora as versões bloqueadas ou depreciadas."""
    return estado in (AGUARDANDO, SEM_ASSINATURA) and status_da_versao not in ("blocked", "deprecated")
