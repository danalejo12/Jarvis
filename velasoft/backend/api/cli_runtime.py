"""Private host-only adapters for native subscription sessions.

Credentials remain with the official CLI. No token files are read or copied.
Only consultation runs are enabled; no repository is mounted into the session.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from django.conf import settings

MAX_OUTPUT_BYTES = 1024 * 1024
NAMES = {"codex": "Codex · ChatGPT", "claude": "Claude Code · suscripción", "opencode": "OpenCode · suscripción"}
LOGIN = {"codex": "codex login", "claude": "claude auth login", "opencode": "opencode auth login"}
_CACHE = {}
_CACHE_LOCK = threading.Lock()
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class CliError(Exception):
    """Only safe application-authored messages may be surfaced to the CEO."""


def _child_environment():
    # Allow OS runtime and native credential-store locations, not inherited API
    # secrets, provider routes, injected node hooks or shell startup commands.
    allowed = {
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "USERPROFILE",
        "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
        "PROGRAMFILES(X86)", "TEMP", "TMP", "HOME", "HOMEDRIVE", "HOMEPATH",
        "USERNAME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "CODEX_HOME",
        "CLAUDE_CONFIG_DIR", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    env.update({"NO_COLOR": "1", "TERM": "dumb", "CI": "1",
                "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "OPENCODE_DISABLE_AUTOUPDATE": "true", "OPENCODE_DISABLE_LSP_DOWNLOAD": "true"})
    return env


def detect_executable(engine):
    if engine not in NAMES:
        return None
    configured = getattr(settings, {"codex": "CODEX_CLI_PATH", "claude": "CLAUDE_CLI_PATH", "opencode": "OPENCODE_CLI_PATH"}[engine], "")
    if configured:
        candidate = Path(configured).expanduser()
        # Explicit paths are files, never shell fragments or batch wrappers.
        return str(candidate.resolve()) if candidate.is_absolute() and candidate.is_file() and candidate.suffix.lower() not in {".cmd", ".bat", ".ps1"} else None
    found = shutil.which(engine + ".exe" if os.name == "nt" else engine)
    if found and Path(found).suffix.lower() not in {".cmd", ".bat", ".ps1"}:
        return found
    home = Path.home()
    candidates = [home / ".local" / "bin" / (engine + (".exe" if os.name == "nt" else ""))]
    if engine == "codex":
        app = Path(os.environ.get("LOCALAPPDATA", str(home / "AppData/Local"))) / "OpenAI/Codex/bin"
        candidates.extend(sorted(app.glob("*/codex.exe"), key=lambda path: path.stat().st_mtime, reverse=True))
    elif engine == "claude":
        extensions = home / ".vscode/extensions"
        candidates.extend(sorted(extensions.glob("anthropic.claude-code-*/resources/native-binary/claude.exe"), key=lambda path: path.stat().st_mtime, reverse=True))
    elif engine == "opencode":
        candidates.append(home / ".opencode/bin" / ("opencode.exe" if os.name == "nt" else "opencode"))
    return next((str(path.resolve()) for path in candidates if path.is_file()), None)


def _stop_process(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32/taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"], shell=False, capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _invoke(arguments, prompt, directory, env, timeout, cancelled=None):
    """Bounded subprocess with file-backed pipes: no shell and no pipe deadlock."""
    directory = Path(directory)
    source = directory / "stdin.txt"
    source.write_text(prompt, encoding="utf-8")
    process = None
    with source.open("rb") as stdin, (directory / "stdout.jsonl").open("w+b") as stdout, (directory / "stderr.txt").open("w+b") as stderr:
        try:
            options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
            process = subprocess.Popen(arguments, stdin=stdin, stdout=stdout, stderr=stderr, cwd=directory, env=env, shell=False, **options)
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                if cancelled and cancelled():
                    raise CliError("Consulta cancelada. El proveedor puede haber consumido cuota antes de detenerse.")
                if time.monotonic() >= deadline:
                    raise CliError("El CLI superó el tiempo máximo. No se reintenta; el consumo del plan puede ser desconocido.")
                if os.fstat(stdout.fileno()).st_size + os.fstat(stderr.fileno()).st_size > MAX_OUTPUT_BYTES:
                    raise CliError("El CLI superó el límite de salida permitido.")
                time.sleep(0.05)
            if os.fstat(stdout.fileno()).st_size + os.fstat(stderr.fileno()).st_size > MAX_OUTPUT_BYTES:
                raise CliError("El CLI superó el límite de salida permitido.")
            stdout.seek(0)
            stderr.seek(0)
            return process.returncode, stdout.read(MAX_OUTPUT_BYTES).decode("utf-8", errors="replace"), stderr.read(MAX_OUTPUT_BYTES).decode("utf-8", errors="replace")
        except CliError:
            raise
        except (OSError, subprocess.SubprocessError):
            raise CliError("No se pudo iniciar el CLI local. Revisa instalación y permisos del proceso.") from None
        finally:
            if process is not None:
                _stop_process(process)


def _session_directory():
    # An empty folder *inside* a repository still inherits ancestor config.
    # Use the OS temporary root, outside JARVIS and project workspaces.
    return tempfile.TemporaryDirectory(prefix="velasoft-cli-")


def _auth_result(engine, code, stdout, stderr):
    if code != 0:
        return False, "none"
    text = _ANSI.sub("", stdout + "\n" + stderr)
    if engine == "codex":
        valid = bool(re.search(r"logged in using\s+chatgpt", text, re.I))
        return valid, "subscription" if valid else "unknown"
    if engine == "claude":
        try:
            body = json.loads(stdout)
            valid = body.get("loggedIn") is True and body.get("authMethod") == "claude.ai"
            return valid, "subscription" if valid else "unknown"
        except (ValueError, AttributeError):
            return False, "unknown"
    # OpenCode officially supports OpenAI ChatGPT and Copilot subscriptions.
    # Claude Pro/Max must be used through Claude Code, never token plugins.
    valid = bool(_oauth_providers(stdout, stderr))
    return valid, "subscription" if valid else "unknown"


def _oauth_providers(stdout, stderr):
    text = _ANSI.sub("", stdout + "\n" + stderr)
    names = {"openai": "openai", "github copilot": "github-copilot"}
    return sorted({names[match.group(1).lower()] for line in text.splitlines()
                   if (match := re.search(r"\b(openai|github copilot)\b.*\boauth\b", line, re.I))})


def engine_status(engine, refresh=False):
    if engine not in NAMES:
        raise CliError("Motor CLI no admitido.")
    result = {"id": engine, "name": NAMES[engine], "installed": False,
              "authenticated": None, "available": False, "auth_mode": "none",
              "detail": "CLI deshabilitado en este servidor.", "login_command": LOGIN[engine], "subscription_providers": []}
    if not getattr(settings, "CLI_ENABLED", True):
        return result
    executable = detect_executable(engine)
    if not executable:
        result["detail"] = "No instalado o no se encontró un ejecutable nativo. Configura la ruta del CLI en el servidor."
        return result
    key = (engine, executable, getattr(settings, "OPENCODE_MODEL", ""))
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and not refresh and time.monotonic() - cached[0] < 60:
            return dict(cached[1])
    result["installed"] = True
    if os.name == "nt" and not shutil.which(engine):
        command = "login" if engine == "codex" else "auth login"
        result["login_command"] = "& '" + executable.replace("'", "''") + "' " + command
    try:
        with _session_directory() as directory:
            path = Path(directory)
            env = _child_environment()
            if engine == "opencode":
                _opencode_environment(env, path)
            args = [executable, "login", "status"] if engine == "codex" else [executable, "auth", "status"] if engine == "claude" else [executable, "auth", "list", "--pure"]
            code, stdout, stderr = _invoke(args, "", path, env, 5)
            authenticated, method = _auth_result(engine, code, stdout, stderr)
            result.update(authenticated=authenticated, auth_mode=method, available=authenticated)
            if engine == "opencode" and code == 0:
                result["subscription_providers"] = _oauth_providers(stdout, stderr)
            result["detail"] = "Sesión de suscripción detectada. La cuota y el acceso al modelo se verifican al ejecutar." if authenticated else "No se detectó una sesión de suscripción compatible. Inicia sesión desde tu terminal; no se utiliza una API como alternativa."
    except CliError:
        result["detail"] = "No se pudo comprobar la sesión del CLI. Revisa su instalación e inicia sesión en tu terminal."
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic(), dict(result))
    return result


def list_engines(refresh=False):
    return [engine_status(engine, refresh=refresh) for engine in NAMES]


def _opencode_environment(env, directory, provider=None):
    config = {"permission": "deny", "mcp": {}, "plugin": [], "autoupdate": False, "share": "disabled",
              "agent": {"velasoft": {"description": "Consulta sin herramientas", "mode": "primary", "steps": 1, "permission": "deny"}}}
    if provider:
        config["enabled_providers"] = [provider]
    location = str(directory / "config")
    env.update(XDG_CONFIG_HOME=location, OPENCODE_CONFIG_DIR=location,
               OPENCODE_CONFIG_CONTENT=json.dumps(config), OPENCODE_PERMISSION='"deny"')


def _command(engine, executable, model, directory):
    if model and (len(model) > 100 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", model)):
        raise CliError("Identificador de modelo no válido.")
    env = _child_environment()
    if engine == "codex":
        args = [executable, "exec", "--json", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never"]
        overrides = {"forced_login_method": '"chatgpt"', "approval_policy": '"never"', "web_search": '"disabled"', "mcp_servers": "{}", "apps._default.enabled": "false"}
        for feature in ("shell_tool", "view_image", "code_mode", "multi_agent", "hooks", "image_generation", "in_app_browser", "js_repl"):
            overrides["features." + feature] = "false"
        for key, value in overrides.items():
            args.extend(["-c", key + "=" + value])
        if model:
            args.extend(["--model", model])
        args.append("-")
    elif engine == "claude":
        empty = directory / "mcp.json"
        empty.write_text('{"mcpServers":{}}', encoding="utf-8")
        args = [executable, "--print", "--output-format", "json", "--restricted", "--tools", "", "--disallowedTools", "mcp__*", "--strict-mcp-config", "--mcp-config", str(empty), "--no-session-persistence", "--no-chrome", "--max-turns", "1", "--settings", '{"disableAllHooks":true}']
        if model:
            args.extend(["--model", model])
    elif engine == "opencode":
        provider = model.split("/", 1)[0]
        if provider not in {"openai", "github-copilot"} or "/" not in model:
            raise CliError("OpenCode requiere un modelo openai/... o github-copilot/... y su sesión de suscripción. Claude Pro utiliza Claude Code.")
        _opencode_environment(env, directory, provider)
        args = [executable, "run", "--pure", "--format", "json", "--agent", "velasoft", "--model", model]
    else:
        raise CliError("Motor CLI no admitido.")
    return args, env


def _error_from_output(text):
    text = text.lower()
    if any(word in text for word in ("quota", "rate limit", "rate_limit", "usage limit", "limit reached", "429")):
        return CliError("Cuota o límite de la suscripción alcanzado. Consulta los límites en el CLI; no se cambia a una API.")
    if any(word in text for word in ("unauthorized", "authentication", "not logged", "login", "401", "oauth")):
        return CliError("La sesión del CLI necesita autenticación. Inicia sesión en tu terminal; no se modifican credenciales desde VelaSoft.")
    if "model" in text and any(word in text for word in ("not found", "not available", "not supported", "invalid", "does not")):
        return CliError("El modelo no está disponible para esta sesión. Selecciona uno admitido por tu plan.")
    return CliError("El CLI no completó una respuesta verificable. Consulta su estado; no se reintenta ni se cambia de motor automáticamente.")


def _count(value):
    return value if type(value) is int and 0 <= value <= 1000000000 else None


def _parse_result(engine, code, stdout, stderr):
    if code != 0:
        raise _error_from_output(stdout + stderr)
    events = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    if any(event.get("type") in {"error", "turn.failed"} or event.get("is_error") is True for event in events):
        raise _error_from_output(stdout + stderr)
    content = ""
    inputs, outputs = None, None
    complete = False
    if engine == "codex":
        for event in events:
            item = event.get("item") or {}
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                content = item.get("text", "")
            if event.get("type") == "turn.completed":
                complete = True
                usage = event.get("usage") or {}
                inputs, outputs = _count(usage.get("input_tokens")), _count(usage.get("output_tokens"))
    elif engine == "claude":
        for event in events:
            if event.get("type") == "result":
                if event.get("subtype") != "success":
                    raise _error_from_output(stdout + stderr)
                content = event.get("result", "")
                complete = True
                usage = event.get("usage") or {}
                inputs = _count(usage.get("input_tokens"))
                if inputs is not None:
                    inputs += sum(_count(usage.get(key)) or 0 for key in ("cache_creation_input_tokens", "cache_read_input_tokens"))
                outputs = _count(usage.get("output_tokens"))
    elif engine == "opencode":
        texts = []
        for event in events:
            part = event.get("part") or {}
            if event.get("type") == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
            if event.get("type") == "step_finish" and part.get("reason") in {"stop", "end_turn"}:
                complete = True
                usage = part.get("tokens") or {}
                inputs, outputs = _count(usage.get("input")), _count(usage.get("output"))
                if inputs is not None:
                    cache = usage.get("cache") or {}
                    inputs += (_count(cache.get("read")) or 0) + (_count(cache.get("write")) or 0)
        content = "\n".join(texts)
    if not complete or not isinstance(content, str) or not content.strip() or len(content) > 40000:
        raise _error_from_output(stdout + stderr)
    return content, inputs, outputs


def run_cli(engine, prompt, model="", cancelled=None):
    status = engine_status(engine, refresh=True)
    if not status["available"]:
        raise CliError(status["detail"])
    executable = detect_executable(engine)
    if not executable:
        raise CliError("El ejecutable del CLI ya no está disponible.")
    model = model or (getattr(settings, "OPENCODE_MODEL", "") if engine == "opencode" else "")
    if engine == "opencode" and model.split("/", 1)[0] not in status.get("subscription_providers", []):
        raise CliError("El proveedor del modelo de OpenCode no tiene una sesión OAuth de suscripción verificada. No se usa su clave API guardada.")
    serialized = "Consulta de VelaSoft. Responde en español al último mensaje. No uses herramientas ni leas archivos. No afirmes haber realizado acciones.\nHistorial y contexto de la consulta:\n" + json.dumps(prompt, ensure_ascii=False)
    if len(serialized.encode("utf-8")) > 256000:
        raise CliError("El contexto supera el límite permitido para una consulta CLI.")
    timeout = max(5, min(getattr(settings, "CLI_TIMEOUT_SECONDS", 120), 300))
    with _session_directory() as directory:
        args, env = _command(engine, executable, model, Path(directory))
        code, stdout, stderr = _invoke(args, serialized, Path(directory), env, timeout, cancelled)
        return _parse_result(engine, code, stdout, stderr)
