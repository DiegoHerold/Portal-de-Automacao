"""Um achado do validador: o quê, onde, quão grave e como resolver."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

ERRO = "erro"  # impede publicar: a automação não roda ou não fala direito com o Portal
AVISO = "aviso"  # roda, mas fora do padrão (o Portal mostra menos, ou a manutenção fica difícil)


@dataclass
class Achado:
    codigo: str
    gravidade: str
    mensagem: str
    arquivo: str | None = None
    linha: int | None = None
    sugestao: str | None = None
    corrigivel: bool = False  # ``validar --corrigir`` resolve sozinho, sem risco

    @property
    def impacto(self) -> str:
        """O que o achado muda para quem publica (o relatório antes de publicar mostra)."""
        if self.gravidade == ERRO:
            return "impede publicar esta versão"
        return "não impede publicar; a automação fica fora do padrão"

    @property
    def onde(self) -> str:
        if not self.arquivo:
            return ""
        return f"{self.arquivo}:{self.linha}" if self.linha else self.arquivo

    def como_dict(self) -> dict[str, Any]:
        dados = asdict(self)
        dados["impacto"] = self.impacto
        return dados
