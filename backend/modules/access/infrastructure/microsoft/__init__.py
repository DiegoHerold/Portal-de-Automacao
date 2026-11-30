"""Login com conta Microsoft (Entra ID): o provedor real (MSAL). Os testes trocam ``montar_provedor``
(login) e ``montar_provedor_de_publicacao`` (publicação assinada) por dublês; nenhum teste fala com a
Microsoft."""

from __future__ import annotations

from typing import Any

from modules.access.application.login_microsoft import ProvedorOidc
from modules.access.infrastructure.microsoft.provedor_msal import ESCOPOS_DA_PUBLICACAO, ProvedorMsal


def montar_provedor(settings: Any) -> ProvedorOidc:
    return ProvedorMsal(settings.microsoft_tenant_id.strip(), settings.microsoft_login_client_id.strip(),
                        settings.microsoft_login_client_secret.get_secret_value().strip())


def montar_provedor_de_publicacao(settings: Any) -> ProvedorOidc:
    """Registro de aplicativo "Publicação": escopo do Key Vault e o login pedido de novo a cada vez."""
    return ProvedorMsal(settings.microsoft_tenant_id.strip(), settings.microsoft_publicacao_client_id.strip(),
                        settings.microsoft_publicacao_client_secret.get_secret_value().strip(),
                        escopos=ESCOPOS_DA_PUBLICACAO, pedir_login_sempre=True)


__all__ = ["ProvedorMsal", "montar_provedor", "montar_provedor_de_publicacao"]
