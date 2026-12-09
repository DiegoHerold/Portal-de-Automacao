"""Interface comum dos transportes. Trocar de modo não muda o código da automação."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol


class FalhaDeTransporte(RuntimeError):
    """Agent ou Portal indisponível. O evento fica na fila local e é reenviado depois."""


class Recusado(RuntimeError):
    """O receptor recusou definitivamente (credencial inválida, evento fora do contrato).
    ``codigo``: o status HTTP no modo direto (401/409: o Portal não aceita mais este job)."""

    def __init__(self, mensagem: str = "", codigo: int | None = None) -> None:
        super().__init__(mensagem)
        self.codigo = codigo


class Transporte(Protocol):
    nome: str

    def conectar(self) -> int:
        """Abre a conexão de saída. Devolve a última sequência que o receptor já tem."""

    def enviar(self, eventos: list[dict[str, Any]]) -> int:
        """Envia em ordem. Devolve a maior sequência confirmada."""

    def comandos(self) -> list[dict[str, Any]]:
        """Comandos pendentes (parar depois do item, cancelar)."""

    def enviar_imagem(self, imagem_id: str, jpeg: bytes) -> None:
        """Entrega a imagem fora do canal de eventos (arquivo local ou HTTPS)."""

    def enviar_arquivo(self, caminho: Path, nome: str, item: str | None, tipo: str) -> None:
        """Arquivo entregue pela automação (planilha, TXT...), fora do canal de eventos."""

    def fechar(self) -> None: ...

    def segredos(self, chaves: list[str]) -> dict[str, Any]:
        """``{"segredos": {chave: valor}, "negados": {chave: motivo}}`` (0.5.0)."""


class TransporteDesligado:
    """Sem Portal nem Agent (desenvolvimento): os eventos são validados e descartados. Com ``registro`` (o
    ``PORTAL_REGISTRO_ARQUIVO``), cada evento vai, uma linha JSON por evento, para esse arquivo: é o que o
    ``portal-automacoes testar`` confere."""

    nome = "desligado"

    def __init__(self, registro: str | Path | None = None) -> None:
        self._registro = Path(registro) if registro else None

    def conectar(self) -> int:
        return 0

    def enviar(self, eventos: list[dict[str, Any]]) -> int:
        if self._registro is not None and eventos:
            with self._registro.open("a", encoding="utf-8") as arquivo:
                for evento in eventos:
                    arquivo.write(json.dumps(evento, ensure_ascii=False) + "\n")
        return max((e["sequence"] for e in eventos), default=0)

    def comandos(self) -> list[dict[str, Any]]:
        return []

    def enviar_imagem(self, imagem_id: str, jpeg: bytes) -> None:
        return None

    def enviar_arquivo(self, caminho: Path, nome: str, item: str | None, tipo: str) -> None:
        return None

    def fechar(self) -> None:
        return None

    def email(self, dados: dict[str, Any]) -> dict[str, Any]:
        return {"email_id": None, "situacao": "simulado"}  # desenvolvimento: não manda nada

    def registrar_email(self, dados: dict[str, Any]) -> dict[str, Any]:
        return {"email_id": None, "situacao": "simulado"}

    def segredos(self, chaves: list[str]) -> dict[str, Any]:
        from .segredos import do_ambiente

        return do_ambiente(chaves)
