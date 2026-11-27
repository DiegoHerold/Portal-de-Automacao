"""Validador dos contratos Portal-Agent, lido direto de ``contracts/`` (sem cópia de schema).

Carrega todo JSON Schema de ``contracts/`` num registro pelo ``$id``, então os ``$ref``
relativos resolvem sozinhos. Lê o catálogo de mensagens (``messages/message-types.json``)
e os limites (``protocol/v1/limits.json``). Serve ao gateway (o que entra e o que sai), ao
simulador de Agent e aos testes de contrato.

Ordem da conferência de uma mensagem do WebSocket:
1. envelope (``protocol/v1/envelope.schema.json``) -> ``ENVELOPE_INVALID``;
2. tipo conhecido naquele sentido -> ``MESSAGE_TYPE_NOT_SUPPORTED``;
3. tamanho do tipo (``limits.json``) -> ``MESSAGE_TOO_LARGE``;
4. ``command`` presente só nos tipos de classe ``comando`` -> ``ENVELOPE_INVALID``;
5. payload pelo schema do tipo -> ``PAYLOAD_INVALID``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator, FormatChecker, validators
from jsonschema.exceptions import ValidationError, best_match
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

CONTRACTS_ROOT = Path(__file__).resolve().parents[4] / "contracts"
ID_BASE = "https://portal-automacoes.local/contracts/"
ENVELOPE_SCHEMA = "protocol/v1/envelope.schema.json"
MESSAGE_TYPES_FILE = "messages/message-types.json"
LIMITS_FILE = "protocol/v1/limits.json"

AGENT_TO_PORTAL = "agent_to_portal"
PORTAL_TO_AGENT = "portal_to_agent"
DIRECTIONS = (AGENT_TO_PORTAL, PORTAL_TO_AGENT)
KINDS = ("controle", "comando", "evento")

ENVELOPE_INVALID = "ENVELOPE_INVALID"
PAYLOAD_INVALID = "PAYLOAD_INVALID"
MESSAGE_TYPE_NOT_SUPPORTED = "MESSAGE_TYPE_NOT_SUPPORTED"
MESSAGE_TOO_LARGE = "MESSAGE_TOO_LARGE"
DOCUMENT_INVALID = "DOCUMENT_INVALID"


@dataclass(frozen=True)
class ContractError:
    """Por que a mensagem (ou o documento) não segue o contrato.

    ``path`` é o JSON Pointer do problema principal (``/payload/package/sha256``);
    ``paths`` traz todos os caminhos com problema."""

    code: str
    message: str
    path: str = ""
    paths: tuple[str, ...] = ()
    message_type: str | None = None


class ContractViolation(ValueError):
    def __init__(self, error: ContractError) -> None:
        super().__init__(f"{error.code} em {error.path or '(raiz)'}: {error.message}")
        self.error = error


@dataclass(frozen=True)
class MessageType:
    name: str
    direction: str
    kind: str
    schema: str
    default_validity_seconds: int | None


def _data_hora(valor: object) -> bool:
    """date-time RFC 3339 com fuso (``Z`` ou ``±HH:MM``). Sem isto o jsonschema não confere o
    formato (depende de pacote opcional). Mesma regra de telemetry/.../automation_events.py,
    com a forma exigida por extenso."""
    if not isinstance(valor, str):
        return True
    if not _RFC3339.fullmatch(valor):
        return False
    try:
        datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


_RFC3339 = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})")


@lru_cache(maxsize=None)
def _regex(pattern: str) -> re.Pattern[str]:
    # No ECMA-262 (a regra do JSON Schema) '$' só casa no fim; no Python casa também antes de
    # um '\n' final. Sem isto "agt_x\n" passaria como id.
    if pattern.endswith("$") and not pattern.endswith("\\$"):
        pattern = pattern[:-1] + r"\Z"
    return re.compile(pattern)


def _pattern(validator, pattern: str, instance: Any, schema: Mapping[str, Any]):
    if validator.is_type(instance, "string") and _regex(pattern).search(instance) is None:
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


_Validator = validators.extend(Draft202012Validator, {"pattern": _pattern})


def _formatos() -> FormatChecker:
    formatos = FormatChecker(formats=())
    formatos.checks("date-time")(_data_hora)
    return formatos


class ContractCatalog:
    """Schemas, catálogo de mensagens e limites de uma pasta ``contracts/``."""

    def __init__(self, root: Path = CONTRACTS_ROOT) -> None:
        self.root = root
        self.schemas: dict[str, dict[str, Any]] = {}
        self.ids_by_path: dict[str, str] = {}
        for path in sorted(root.rglob("*.json")):
            contents = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(contents, dict) or "$schema" not in contents:
                continue
            schema_id = contents.get("$id")
            if not isinstance(schema_id, str) or not schema_id:
                raise ValueError(f"{path}: schema sem $id")
            if schema_id in self.schemas:
                raise ValueError(f"{path}: $id repetido ({schema_id})")
            self.schemas[schema_id] = contents
            self.ids_by_path[path.relative_to(root).as_posix()] = schema_id
        self.registry: Registry = Registry().with_resources(
            (schema_id, Resource.from_contents(schema, default_specification=DRAFT202012))
            for schema_id, schema in self.schemas.items()
        )
        self.message_types = self._load_message_types()
        self.limits: dict[str, Any] = json.loads((root / LIMITS_FILE).read_text(encoding="utf-8"))
        self._validators: dict[str, Any] = {}
        self._format_checker = _formatos()

    def _load_message_types(self) -> dict[str, MessageType]:
        raw = json.loads((self.root / MESSAGE_TYPES_FILE).read_text(encoding="utf-8"))
        tipos: dict[str, MessageType] = {}
        for name, entry in raw.items():
            if entry.get("direcao") not in DIRECTIONS or entry.get("classe") not in KINDS:
                raise ValueError(f"message-types.json: {name} com direcao ou classe inválida")
            if entry["schema"] not in self.ids_by_path:
                raise ValueError(f"message-types.json: {name} aponta para schema inexistente ({entry['schema']})")
            tipos[name] = MessageType(
                name=name,
                direction=entry["direcao"],
                kind=entry["classe"],
                schema=entry["schema"],
                default_validity_seconds=entry.get("validade_padrao_s"),
            )
        return tipos

    def schema_id(self, schema: str) -> str:
        """Aceita o ``$id`` ou o caminho relativo a ``contracts/``."""
        if schema in self.schemas:
            return schema
        if schema in self.ids_by_path:
            return self.ids_by_path[schema]
        raise KeyError(f"schema desconhecido: {schema}")

    def validator(self, schema: str):
        schema_id = self.schema_id(schema)
        if schema_id not in self._validators:
            self._validators[schema_id] = _Validator(
                self.schemas[schema_id], registry=self.registry, format_checker=self._format_checker
            )
        return self._validators[schema_id]

    def message_byte_limit(self, message_type: str) -> int:
        websocket = self.limits["websocket"]
        return int(websocket["max_message_bytes_by_type"].get(message_type, websocket["max_message_bytes"]))

    def validate_message(self, envelope: Any, direction: str, *, size_bytes: int | None = None) -> ContractError | None:
        """Confere uma mensagem do WebSocket. ``size_bytes``: tamanho do quadro recebido; sem
        ele, mede o JSON compacto em UTF-8."""
        if direction not in DIRECTIONS:
            raise ValueError(f"sentido desconhecido: {direction}")
        if not isinstance(envelope, dict):
            return ContractError(ENVELOPE_INVALID, "a mensagem precisa ser um objeto JSON")
        message_type = envelope.get("message_type") if isinstance(envelope.get("message_type"), str) else None

        erro = self._check(ENVELOPE_SCHEMA, envelope, ENVELOPE_INVALID, message_type=message_type)
        if erro is not None:
            return erro

        tipo = self.message_types.get(message_type)
        if tipo is None or tipo.direction != direction:
            return ContractError(
                MESSAGE_TYPE_NOT_SUPPORTED,
                f"tipo {message_type!r} não existe no sentido {direction}",
                path="/message_type",
                paths=("/message_type",),
                message_type=message_type,
            )

        tamanho = size_bytes if size_bytes is not None else _json_size(envelope)
        limite = self.message_byte_limit(message_type)
        if tamanho > limite:
            return ContractError(
                MESSAGE_TOO_LARGE, f"{tamanho} bytes, acima do limite de {limite} do tipo", message_type=message_type
            )

        tem_comando = "command" in envelope
        if tipo.kind == "comando" and not tem_comando:
            return ContractError(
                ENVELOPE_INVALID, "comando sem o campo command", path="/command", paths=("/command",), message_type=message_type
            )
        if tipo.kind != "comando" and tem_comando:
            return ContractError(
                ENVELOPE_INVALID,
                f"command só vai em comandos; {message_type} é {tipo.kind}",
                path="/command",
                paths=("/command",),
                message_type=message_type,
            )

        return self._check(tipo.schema, envelope["payload"], PAYLOAD_INVALID, prefix="/payload", message_type=message_type)

    def validate_document(self, schema: str, document: Any) -> ContractError | None:
        """Confere um documento das rotas HTTPS do Agent (cadastro, sessão, entrada) ou de outro
        contrato (estado desejado, ações). ``schema``: ``$id`` ou caminho relativo a ``contracts/``."""
        return self._check(schema, document, DOCUMENT_INVALID)

    def _check(self, schema: str, instance: Any, code: str, *, prefix: str = "", message_type: str | None = None) -> ContractError | None:
        erros = list(self.validator(schema).iter_errors(instance))
        if not erros:
            return None
        principal = best_match(erros)
        caminhos = sorted({prefix + caminho for caminho in _caminhos(erros)})
        return ContractError(
            code,
            principal.message[:500],
            path=prefix + _ponteiro(principal),
            paths=tuple(caminhos),
            message_type=message_type,
        )


def _json_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


_PROPRIEDADE_FALTANDO = re.compile(r"^'(.+)' is a required property$")


def _ponteiro(erro: ValidationError) -> str:
    partes = [str(parte) for parte in erro.absolute_path]
    if erro.validator == "required":
        faltando = _PROPRIEDADE_FALTANDO.match(erro.message)
        if faltando:
            partes.append(faltando.group(1))
    return "".join("/" + parte.replace("~", "~0").replace("/", "~1") for parte in partes)


def _caminhos(erros: Iterable[ValidationError]) -> Iterable[str]:
    for erro in erros:
        yield _ponteiro(erro)
        if erro.context:
            yield from _caminhos(erro.context)


@lru_cache(maxsize=1)
def catalog() -> ContractCatalog:
    return ContractCatalog()


def validate_message(envelope: Any, direction: str, *, size_bytes: int | None = None) -> ContractError | None:
    return catalog().validate_message(envelope, direction, size_bytes=size_bytes)


def validate_document(schema: str, document: Any) -> ContractError | None:
    return catalog().validate_document(schema, document)


def ensure_valid_message(envelope: Any, direction: str, *, size_bytes: int | None = None) -> None:
    """Como ``validate_message``, mas levanta ``ContractViolation`` (para quem produz a mensagem)."""
    erro = validate_message(envelope, direction, size_bytes=size_bytes)
    if erro is not None:
        raise ContractViolation(erro)


def message_types() -> dict[str, MessageType]:
    return catalog().message_types


def limits() -> dict[str, Any]:
    return catalog().limits
