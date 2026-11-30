"""O instalador do Agent que o Portal oferece para baixar (30/11/2026).

O ``PortalBiasonSetup.exe`` (o Agent se chama Portal Biason) vem no projeto, em ``agent/instalador/``,
montado por ``agent/build/montar.ps1 -ParaOProjeto``, com o ``instalador.json`` ao lado: versão, SHA-256, tamanho e o endereço do Portal que
o instalador usa. O Portal só oferece para baixar, e confere o SHA-256 antes. O instalador não leva
credencial nem identidade: a máquina entra pelo cadastro com código de conferência.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

NOME_DO_ARQUIVO = "PortalBiasonSetup.exe"
NOME_DA_DESCRICAO = "instalador.json"
_VERSAO = re.compile(r"(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class InstaladorInvalido(ValueError):
    """O ``instalador.json`` não está no formato, ou o arquivo não confere com ele."""


@dataclass(frozen=True)
class DescricaoDoInstalador:
    versao: str
    sha256: str
    tamanho_bytes: int
    portal_url: str
    montado_em: str | None

    def resumo(self) -> dict[str, Any]:
        return {"versao": self.versao, "arquivo": f"PortalBiasonSetup-{self.versao}.exe", "tamanho_bytes": self.tamanho_bytes,
                "sha256": self.sha256, "portal_url": self.portal_url, "montado_em": self.montado_em}


def ler_descricao(dados: Any) -> DescricaoDoInstalador:
    """Confere o ``instalador.json`` que o ``montar.ps1`` grava."""
    if not isinstance(dados, dict):
        raise InstaladorInvalido("instalador.json não é um objeto")
    versao, sha256, tamanho, portal = dados.get("versao"), dados.get("sha256"), dados.get("tamanho_bytes"), dados.get("portal_url")
    if not isinstance(versao, str) or not _VERSAO.fullmatch(versao):
        raise InstaladorInvalido("versão fora do formato 0.1.2")
    if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
        raise InstaladorInvalido("SHA-256 fora do formato")
    if not isinstance(tamanho, int) or isinstance(tamanho, bool) or tamanho <= 0:
        raise InstaladorInvalido("tamanho inválido")
    if not isinstance(portal, str) or not portal.startswith("https://"):
        raise InstaladorInvalido("o instalador precisa apontar para um Portal em https://")
    montado = dados.get("montado_em")
    return DescricaoDoInstalador(versao=versao, sha256=sha256, tamanho_bytes=tamanho, portal_url=portal,
                                 montado_em=montado if isinstance(montado, str) else None)
