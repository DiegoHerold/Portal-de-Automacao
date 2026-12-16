"""GitHub REST client used by Catalog and integration adapters.

Two ways to reach a repository (04/12/2026):
- GitHub App installation (``installation_id``): short-lived installation tokens, needs the App key.
- OAuth user token (``GithubCredencial(token=...)``): the account linked by the code at
  github.com/login/device; no App key needed.
Every method takes ``cred``: an ``installation_id`` (int) or a ``GithubCredencial``.

Nothing here logs: the token goes only in the ``Authorization`` header. The redirect to codeload carries
``?token=...`` in the URL, so the ``httpx``/``httpcore`` loggers stay at WARNING (``infrastructure.logging``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ssl
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from infrastructure.config import get_settings


class GithubAppNotConfiguredError(Exception):
    pass


class GithubApiError(Exception):
    def __init__(self, status_code: int, message: str, *, limite_volta_em: datetime | None = None) -> None:
        super().__init__(f"GitHub API error ({status_code}): {message}")
        self.status_code = status_code
        # Limite de requisições atingido (16/12/2026): quando o GitHub volta a responder (``x-ratelimit-reset``).
        self.limite_volta_em = limite_volta_em

    @property
    def limite_atingido(self) -> bool:
        return self.limite_volta_em is not None


@dataclass(frozen=True)
class GithubRepository:
    id: int
    owner: str
    name: str
    full_name: str
    default_branch: str
    private: bool


@dataclass(frozen=True)
class GithubTreeEntry:
    path: str
    type: str
    sha: str
    size: int | None = None  # blobs only


@dataclass(frozen=True)
class GithubCredencial:
    """How to reach GitHub for one integration: an App installation or a user token (OAuth)."""

    installation_id: int | None = None
    token: str | None = field(default=None, repr=False)


Cred = int | GithubCredencial

_installation_token_cache: dict[int, tuple[str, float]] = {}

# O contexto TLS (os certificados de raiz do certifi), criado uma vez por processo (16/12/2026): montar um a cada
# cliente custava ~0,5 s por pedido no Windows. A verificação é a mesma de antes (o padrão do httpx).
_contexto_tls: ssl.SSLContext | None = None
_contexto_tls_lock = threading.Lock()


def contexto_tls() -> ssl.SSLContext:
    global _contexto_tls
    with _contexto_tls_lock:
        if _contexto_tls is None:
            _contexto_tls = httpx.create_ssl_context()
        return _contexto_tls

# Tests swap this for ``httpx.MockTransport``: no test talks to the real GitHub.
TRANSPORTE: httpx.BaseTransport | None = None


class GithubAppClient:
    def __init__(self, exigir_app: bool = True) -> None:
        """``exigir_app=False``: only user tokens (OAuth) will be used; the App key is not needed."""
        self.settings = get_settings()
        if exigir_app and not self.settings.github_app_configured:
            raise GithubAppNotConfiguredError(
                "Integracao com GitHub nao configurada. Defina GITHUB_APP_ID e GITHUB_APP_PRIVATE_KEY."
            )
        self._http = httpx.Client(base_url=self.settings.github_api_base_url, timeout=30.0, trust_env=False,
                                  transport=TRANSPORTE, verify=contexto_tls())

    def _app_jwt(self) -> str:
        if not self.settings.github_app_configured:
            raise GithubAppNotConfiguredError(
                "Integracao com GitHub App nao configurada. Defina GITHUB_APP_ID e GITHUB_APP_PRIVATE_KEY."
            )
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 9 * 60, "iss": self.settings.github_app_id}
        private_key = self.settings.github_app_private_key.replace("\\n", "\n")
        return jwt.encode(payload, private_key, algorithm="RS256")

    def _installation_token(self, installation_id: int) -> str:
        cached = _installation_token_cache.get(installation_id)
        if cached and cached[1] > time.time() + 30:
            return cached[0]
        response = self._http.post(
            f"/app/installations/{installation_id}/access_tokens",
            headers={"Authorization": f"Bearer {self._app_jwt()}", "Accept": "application/vnd.github+json"},
        )
        self._raise_for_status(response)
        data = response.json()
        token = data["token"]
        _installation_token_cache[installation_id] = (token, time.time() + 55 * 60)
        return token

    def _headers(self, cred: Cred) -> dict[str, str]:
        if isinstance(cred, GithubCredencial):
            if cred.token:
                return {"Authorization": f"Bearer {cred.token}", "Accept": "application/vnd.github+json"}
            if cred.installation_id is None:
                raise GithubAppNotConfiguredError("Integracao GitHub sem credencial.")
            cred = cred.installation_id
        return {"Authorization": f"Bearer {self._installation_token(cred)}", "Accept": "application/vnd.github+json"}

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.status_code >= 400:
            try:
                message = response.json().get("message", response.text)
            except Exception:
                message = response.text
            raise GithubApiError(response.status_code, message, limite_volta_em=_limite_volta_em(response))

    def install_url(self) -> str:
        if not self.settings.github_app_slug:
            raise GithubAppNotConfiguredError("GITHUB_APP_SLUG nao configurado.")
        return f"https://github.com/apps/{self.settings.github_app_slug}/installations/new"

    def get_installation(self, installation_id: int) -> dict[str, Any]:
        response = self._http.get(
            f"/app/installations/{installation_id}",
            headers={"Authorization": f"Bearer {self._app_jwt()}", "Accept": "application/vnd.github+json"},
        )
        self._raise_for_status(response)
        return response.json()

    def list_repositories(self, cred: Cred) -> list[GithubRepository]:
        repos: list[GithubRepository] = []
        page = 1
        de_pessoa = isinstance(cred, GithubCredencial) and bool(cred.token)
        while True:
            if de_pessoa:
                # A conta ligada pelo código: o que ela pode ler (dela, como colaboradora e das organizações).
                response = self._http.get(
                    "/user/repos",
                    params={"per_page": 100, "page": page, "sort": "full_name",
                            "affiliation": "owner,collaborator,organization_member"},
                    headers=self._headers(cred),
                )
            else:
                response = self._http.get(
                    "/installation/repositories",
                    params={"per_page": 100, "page": page},
                    headers=self._headers(cred),
                )
            self._raise_for_status(response)
            data = response.json()
            pagina = data if de_pessoa else data.get("repositories", [])
            for repo in pagina:
                repos.append(
                    GithubRepository(
                        id=repo["id"],
                        owner=repo["owner"]["login"],
                        name=repo["name"],
                        full_name=repo["full_name"],
                        default_branch=repo.get("default_branch", "main"),
                        private=repo.get("private", True),
                    )
                )
            if len(pagina) < 100:
                break
            page += 1
        return repos

    def list_branches(self, cred: Cred, owner: str, repo: str) -> list[str]:
        return [branch["name"] for branch in self._paginas(cred, f"/repos/{owner}/{repo}/branches")]

    def list_tags(self, cred: Cred, owner: str, repo: str) -> list[dict[str, str]]:
        """As tags do repositório (09/12/2026): ``{nome, commit}``, da mais nova para a mais antiga (ordem do GitHub)."""
        return [{"nome": tag["name"], "commit": tag["commit"]["sha"]}
                for tag in self._paginas(cred, f"/repos/{owner}/{repo}/tags")]

    def _paginas(self, cred: Cred, caminho: str, maximo: int = 10) -> list[dict[str, Any]]:
        itens: list[dict[str, Any]] = []
        for pagina in range(1, maximo + 1):
            response = self._http.get(caminho, params={"per_page": 100, "page": pagina}, headers=self._headers(cred))
            self._raise_for_status(response)
            lote = response.json()
            itens.extend(lote)
            if len(lote) < 100:
                break
        return itens

    def conferir_token(self, token: str) -> dict[str, Any]:
        """Quem é o dono do token e até quando ele vale (09/12/2026). O GitHub manda a validade de um token
        fine-grained no cabeçalho ``github-authentication-token-expiration``; token sem validade não tem o
        cabeçalho. O token nunca vai para o log nem para a resposta."""
        response = self._http.get("/user", headers={"Authorization": f"Bearer {token}",
                                                    "Accept": "application/vnd.github+json"})
        self._raise_for_status(response)
        dados = response.json()
        return {"login": str(dados.get("login") or ""), "type": str(dados.get("type") or "User"),
                "expira_em": _validade(response.headers.get("github-authentication-token-expiration")),
                "escopos": response.headers.get("x-oauth-scopes")}

    def download_tarball(self, cred: Cred, owner: str, repo: str, sha: str, destino: Path, limite: int) -> int:
        """Baixa o repositório no commit exato (tar.gz) para ``destino``, sem passar de ``limite`` bytes. O GitHub
        redireciona para o codeload, e o httpx não leva o token para outro endereço."""
        tamanho = 0
        with self._http.stream("GET", f"/repos/{owner}/{repo}/tarball/{sha}", headers=self._headers(cred),
                               follow_redirects=True, timeout=120.0) as response:
            if response.status_code >= 400:
                response.read()
                self._raise_for_status(response)
            with destino.open("wb") as saida:
                for bloco in response.iter_bytes(1024 * 1024):
                    tamanho += len(bloco)
                    if tamanho > limite:
                        raise GithubApiError(413, f"O repositório passa de {limite // (1024 * 1024)} MB.")
                    saida.write(bloco)
        return tamanho

    def get_file_content(self, cred: Cred, owner: str, repo: str, path: str, ref: str) -> str:
        response = self._http.get(
            f"/repos/{owner}/{repo}/contents/{quote(path, safe='/')}",
            params={"ref": ref},
            headers=self._headers(cred),
        )
        self._raise_for_status(response)
        data = response.json()
        if data.get("encoding") != "base64":
            raise GithubApiError(500, f"Encoding inesperado para {path}: {data.get('encoding')}")
        return base64.b64decode(data["content"]).decode("utf-8")

    def get_latest_commit_sha(self, cred: Cred, owner: str, repo: str, ref: str) -> str:
        response = self._http.get(f"/repos/{owner}/{repo}/commits/{ref}", headers=self._headers(cred))
        self._raise_for_status(response)
        return response.json()["sha"]

    def get_latest_commit_for_path(self, cred: Cred, owner: str, repo: str, branch: str, path: str) -> str | None:
        response = self._http.get(
            f"/repos/{owner}/{repo}/commits",
            params={"sha": branch, "path": path, "per_page": 1},
            headers=self._headers(cred),
        )
        self._raise_for_status(response)
        commits = response.json()
        return commits[0]["sha"] if commits else None

    def list_repository_tree(self, cred: Cred, owner: str, repo: str, ref: str) -> list[GithubTreeEntry]:
        commit_sha = self.get_latest_commit_sha(cred, owner, repo, ref)
        entradas, truncada = self.arvore_do_commit(cred, owner, repo, commit_sha)
        if truncada:
            raise GithubApiError(500, "A arvore do repositorio e grande demais para listar em uma unica chamada.")
        return entradas

    def arvore_do_commit(self, cred: Cred, owner: str, repo: str, commit_sha: str) -> tuple[list[GithubTreeEntry], bool]:
        """A árvore inteira (recursiva) de um commit exato e se o GitHub cortou a lista (``truncated``: repositório
        grande demais para uma chamada só)."""
        response = self._http.get(
            f"/repos/{owner}/{repo}/git/trees/{commit_sha}",
            params={"recursive": "1"},
            headers=self._headers(cred),
        )
        self._raise_for_status(response)
        data = response.json()
        entradas = [
            GithubTreeEntry(path=item["path"], type=item["type"], sha=item["sha"],
                            size=item.get("size") if isinstance(item.get("size"), int) else None)
            for item in data.get("tree", [])
            if item["type"] in ("blob", "tree")
        ]
        return entradas, bool(data.get("truncated"))

    def get_blob(self, cred: Cred, owner: str, repo: str, sha: str) -> bytes:
        response = self._http.get(f"/repos/{owner}/{repo}/git/blobs/{sha}", headers=self._headers(cred))
        self._raise_for_status(response)
        data = response.json()
        if data.get("encoding") != "base64":
            raise GithubApiError(500, f"Encoding inesperado para blob {sha}: {data.get('encoding')}")
        return base64.b64decode(data["content"])

    def download_directory(self, cred: Cred, owner: str, repo: str, ref: str, dir_path: str, destination: Path) -> None:
        tree = self.list_repository_tree(cred, owner, repo, ref)
        prefix = dir_path.rstrip("/") + "/"
        matched = [item for item in tree if item.type == "blob" and (item.path == dir_path or item.path.startswith(prefix))]
        if not matched:
            raise GithubApiError(404, f"Nenhum arquivo encontrado em {dir_path}.")
        for entry in matched:
            relative = entry.path[len(prefix) :] if entry.path.startswith(prefix) else entry.path
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.get_blob(cred, owner, repo, entry.sha))

    def close(self) -> None:
        self._http.close()


def _limite_volta_em(response: httpx.Response) -> datetime | None:
    """403/429 por limite de requisições: o GitHub manda ``x-ratelimit-remaining: 0`` e o ``x-ratelimit-reset``
    (segundos desde 1970). Outro 403 (sem permissão) não tem isso."""
    if response.status_code not in (403, 429) or response.headers.get("x-ratelimit-remaining") != "0":
        return None
    try:
        return datetime.fromtimestamp(int(response.headers.get("x-ratelimit-reset", "")), UTC)
    except ValueError:
        return datetime.now(UTC)


def _validade(texto: str | None) -> datetime | None:
    if not texto:
        return None
    for formato in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S %z"):
        try:
            valor = datetime.strptime(texto.strip(), formato)
        except ValueError:
            continue
        return valor if valor.tzinfo else valor.replace(tzinfo=UTC)
    return None


def verify_webhook_signature(payload_body: bytes, signature_header: str | None, secret: str) -> bool:
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), payload_body, hashlib.sha256).hexdigest()
    provided = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, provided)
