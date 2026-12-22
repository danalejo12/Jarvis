"""Configuraci\u00f3n validada de servidores MCP locales (stdio)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

_NAME = re.compile(r"^[a-zA-Z0-9_-]+$")
_ENV_REFERENCE = re.compile(r"^\$\{([A-Z][A-Z0-9_]*)\}$")


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    command: str
    args: tuple[str, ...] = ()
    env: dict[str, str] | None = None
    cwd: Path | None = None
    timeout_seconds: float = 30.0
    retries: int = 1


class MCPConfigurationError(ValueError):
    pass


def load_mcp_servers(path: Path) -> list[MCPServerConfig]:
    """Carga un JSON local; valores ${ENV_VAR} se resuelven al arrancar."""
    if not path.exists():
        return []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MCPConfigurationError(f"No se pudo leer la configuraci\u00f3n MCP: {exc}") from exc
    servers = document.get("servers") if isinstance(document, dict) else None
    if not isinstance(servers, list):
        raise MCPConfigurationError("La configuraci\u00f3n MCP debe tener una lista 'servers'.")
    return [_parse_server(item, path.parent) for item in servers]


def _parse_server(item: object, parent: Path) -> MCPServerConfig:
    if not isinstance(item, dict):
        raise MCPConfigurationError("Cada servidor MCP debe ser un objeto.")
    name = item.get("name")
    command = item.get("command")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise MCPConfigurationError("El nombre MCP debe contener solo letras, n\u00fameros, '_' o '-'.")
    if not isinstance(command, str) or not command.strip():
        raise MCPConfigurationError(f"El servidor '{name}' necesita un comando.")
    args = item.get("args", [])
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise MCPConfigurationError(f"Los argumentos de '{name}' deben ser una lista de texto.")
    env_data = item.get("env", {})
    if not isinstance(env_data, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in env_data.items()):
        raise MCPConfigurationError(f"El entorno de '{name}' debe ser un objeto string:string.")
    timeout = float(item.get("timeout_seconds", 30.0))
    retries = int(item.get("retries", 1))
    if timeout <= 0 or retries < 0:
        raise MCPConfigurationError(f"timeout_seconds y retries de '{name}' no son v\u00e1lidos.")
    raw_cwd = item.get("cwd")
    cwd = None if raw_cwd is None else Path(raw_cwd)
    if cwd is not None and not cwd.is_absolute():
        cwd = parent / cwd
    return MCPServerConfig(name, command, tuple(args), _resolve_environment(env_data), cwd, timeout, retries)


def _resolve_environment(values: dict[str, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in values.items():
        match = _ENV_REFERENCE.fullmatch(value)
        if match:
            variable = match.group(1)
            if variable not in os.environ:
                raise MCPConfigurationError(f"Falta la variable de entorno requerida: {variable}.")
            result[key] = os.environ[variable]
        else:
            result[key] = value
    return result
