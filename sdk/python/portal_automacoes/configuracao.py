"""Configuração da máquina (0.11.0): o que muda de uma máquina para outra, declarado em ``configuracao`` do
``automation.yaml`` (ex.: a pasta da Domínio). A automação lê com ``a.config("chave")``; os testes de prontidão, com
``t.config("chave")``. As duas leituras são esta.

De onde vem o valor, nesta ordem:

1. o arquivo JSON indicado em ``PORTAL_CONFIGURACAO_ARQUIVO`` (``{"chave": valor}``): é por ele que a configuração
   definida no Portal para a máquina chega à automação;
2. a variável ``PORTAL_CONFIG_<CHAVE>`` (desenvolvimento; a chave em maiúsculas);
3. o ``padrao`` do campo no ``automation.yaml``.

Chave que não está declarada em ``configuracao`` levanta ``KeyError``: configuração solta, sem declaração, é o que o
padrão quer evitar. Campo obrigatório sem valor levanta ``ConfiguracaoAusente``, que diz qual campo e de onde ele
deveria vir. Configuração nunca guarda senha: senha é segredo (``a.segredo``).
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .manifesto import ler_manifesto

ARQUIVO_DA_CONFIGURACAO = "PORTAL_CONFIGURACAO_ARQUIVO"
PASTA_DA_AUTOMACAO = "PORTAL_PASTA_DA_AUTOMACAO"
PASTA_DE_DADOS = "PORTAL_PASTA_DE_DADOS"
_FALTA = object()


class ConfiguracaoAusente(LookupError):
    """Um campo obrigatório da configuração está sem valor nesta máquina."""


def pasta_da_automacao(ambiente: Mapping[str, str] | None = None) -> Path:
    env = os.environ if ambiente is None else ambiente
    return Path(env.get(PASTA_DA_AUTOMACAO) or Path.cwd())


def pasta_de_dados(ambiente: Mapping[str, str] | None = None, criar: bool = True) -> Path:
    """A pasta de dados persistente da automação (0.12.0; Agent 0.5.0): o que ela guarda entre execuções e entre
    versões (bancos sqlite, progresso, cadastros, resultados que precisa reler). Fica fora do pacote assinado, que a
    máquina confere arquivo a arquivo e não pode mudar.

    Na máquina, o Agent entrega em ``PORTAL_PASTA_DE_DADOS``. Fora dele (desenvolvimento e testes), a pasta ``dados``
    ao lado do projeto (``PORTAL_PASTA_DA_AUTOMACAO`` ou a pasta atual)."""
    env = os.environ if ambiente is None else ambiente
    pasta = Path(env.get(PASTA_DE_DADOS) or (pasta_da_automacao(env) / "dados"))
    if criar:
        pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def campos_da_configuracao(manifesto: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    campos = (manifesto or {}).get("configuracao")
    if not isinstance(campos, list):
        return {}
    return {str(c["chave"]): c for c in campos if isinstance(c, dict) and c.get("chave")}


class Configuracao:
    """A configuração desta máquina, já com as três origens juntas. Lida uma vez; o arquivo não muda no meio."""

    def __init__(self, manifesto: Mapping[str, Any] | None, ambiente: Mapping[str, str] | None = None,
                 arquivo: Path | str | None = None) -> None:
        env = os.environ if ambiente is None else ambiente
        self._campos = campos_da_configuracao(manifesto)
        self._ambiente = env
        caminho = arquivo or env.get(ARQUIVO_DA_CONFIGURACAO)
        self._arquivo = Path(caminho) if caminho else None
        self._valores = _ler_json(self._arquivo) if self._arquivo else {}

    @classmethod
    def da_pasta(cls, pasta: Path | str | None = None, ambiente: Mapping[str, str] | None = None,
                 arquivo: Path | str | None = None) -> "Configuracao":
        return cls(ler_manifesto(pasta if pasta is not None else pasta_da_automacao(ambiente)), ambiente, arquivo)

    @property
    def chaves(self) -> list[str]:
        return list(self._campos)

    def origem(self, chave: str) -> str | None:
        """De onde veio o valor (``arquivo``, ``variavel`` ou ``padrao``); ``None`` quando não há valor."""
        if chave in self._valores and self._valores[chave] not in (None, ""):
            return "arquivo"
        if self._ambiente.get(_variavel(chave)) not in (None, ""):
            return "variavel"
        if self._campos.get(chave, {}).get("padrao") not in (None, ""):
            return "padrao"
        return None

    def valor(self, chave: str, padrao: Any = _FALTA) -> Any:
        if chave not in self._campos:
            declaradas = ", ".join(self._campos) or "nenhuma"
            raise KeyError(f"{chave!r} não está em configuracao do automation.yaml (declaradas: {declaradas})")
        origem = self.origem(chave)
        if origem == "arquivo":
            return self._valores[chave]
        if origem == "variavel":
            return _converter(self._ambiente[_variavel(chave)], self._campos[chave].get("tipo"))
        if origem == "padrao":
            return self._campos[chave]["padrao"]
        if padrao is not _FALTA:
            return padrao
        if self._campos[chave].get("obrigatorio"):
            raise ConfiguracaoAusente(
                f"a configuração {chave!r} ({self._campos[chave].get('rotulo') or chave}) está sem valor nesta máquina: "
                f"defina no Portal ou, para testar, em {_variavel(chave)}")
        return None

    def faltando(self) -> list[str]:
        """Campos obrigatórios sem valor nesta máquina."""
        return [c for c, campo in self._campos.items() if campo.get("obrigatorio") and self.origem(c) is None]


def _variavel(chave: str) -> str:
    return "PORTAL_CONFIG_" + "".join(ch if ch.isalnum() else "_" for ch in chave.upper())


def _converter(texto: str, tipo: Any) -> Any:
    if tipo == "inteiro":
        try:
            return int(texto)
        except ValueError:
            return texto
    if tipo == "numero":
        try:
            return float(texto.replace(",", "."))
        except ValueError:
            return texto
    if tipo == "sim_nao":
        return texto.strip().lower() in ("1", "sim", "s", "true", "yes", "on")
    if tipo == "json":
        try:
            return json.loads(texto)
        except ValueError:
            return texto
    return texto


def _ler_json(arquivo: Path) -> dict[str, Any]:
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ConfiguracaoAusente(f"não deu para ler a configuração da máquina ({arquivo}): {exc}") from exc
    return dados if isinstance(dados, dict) else {}
