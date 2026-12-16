"""O que dizer quando o GitHub recusa (16/12/2026): uma frase que explica e orienta, o status HTTP da resposta do
Portal e o ``tipo`` (``error.code = GITHUB_<TIPO>``), que a tela usa para mostrar o estado certo (token recusado, sem acesso, limite atingido...).

Nunca devolve 401 à tela: 401 é "a sua sessão no Portal venceu" e tiraria a pessoa do Portal. Token do GitHub
recusado vira 422 com ``tipo = token_recusado``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException

from api.errors import http_error
from infrastructure.github.client import GithubApiError

SEM_RESPOSTA = "Sem resposta do GitHub: confira a internet do servidor do Portal e tente de novo."


@dataclass(frozen=True)
class Recusa:
    mensagem: str
    status: int
    tipo: str

    @property
    def codigo(self) -> str:
        """``error.code`` da resposta: ``GITHUB_LIMITE``, ``GITHUB_TOKEN_RECUSADO``..."""
        return f"GITHUB_{self.tipo.upper()}"

    def http(self) -> HTTPException:
        return http_error(self.status, self.codigo, self.mensagem)


def recusa_do_github(exc: GithubApiError, *, o_que: str = "este repositório ou esta referência") -> Recusa:
    if exc.limite_atingido:
        return Recusa(f"O GitHub pediu uma pausa: o limite de consultas desta conexão acabou. Volta {_quando(exc)}.",
                      429, "limite")
    if exc.status_code == 401:
        return Recusa("O GitHub recusou o token desta conexão (vencido, revogado ou errado). Troque o token em "
                      "Configurações › Integrações.", 422, "token_recusado")
    if exc.status_code in (403, 404):
        return Recusa(f"O token desta conexão não vê {o_que}. No GitHub, confira se o token dá acesso de leitura ao "
                      "repositório (Contents: Read-only).", 422, "sem_acesso")
    if exc.status_code == 409:
        return Recusa("O repositório está vazio: ainda não tem nenhum commit.", 422, "vazio")
    if exc.status_code == 413:
        mensagem = str(exc).split(": ", 1)[-1]
        return Recusa(mensagem, 413, "grande_demais")
    if exc.status_code >= 500:
        return Recusa(f"O GitHub está com problema agora (respondeu {exc.status_code}). Tente de novo em instantes.",
                      502, "indisponivel")
    return Recusa(f"O GitHub respondeu {exc.status_code}.", 422, "outro")


def sem_resposta() -> Recusa:
    return Recusa(SEM_RESPOSTA, 502, "indisponivel")


def _quando(exc: GithubApiError) -> str:
    volta = exc.limite_volta_em
    if volta is None:
        return "em alguns minutos"
    minutos = max(1, round((volta - datetime.now(UTC)).total_seconds() / 60))
    return "em 1 minuto" if minutos == 1 else f"em {minutos} minutos"
