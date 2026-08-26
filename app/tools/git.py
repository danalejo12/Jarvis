from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.application.events import Event, EventBus
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.file_policy import FileAccessPolicy
from app.security.secrets import SecretScanner
from app.tools.process_utils import ProcessResult, run_subprocess

DEFAULT_TIMEOUT_SECONDS = 20
DEFAULT_LOG_LIMIT = 20
MAX_LOG_LIMIT = 100
MAX_DIFF_CHARS = 20_000  # límite razonable de patch — evita volcar diffs gigantes al LLM

_OPERATIONS = (
    "repository_status",
    "current_branch",
    "list_branches",
    "diff",
    "staged_diff",
    "log",
    "add",
    "add_all",
    "commit",
    "checkout",
    "switch",
)

# Operaciones que mutan el repositorio real — todo lo que no está acá es
# de solo lectura (SAFE). A propósito, NO incluye reset --hard / clean -fd /
# push --force / branch -D / reescritura de historia: esas ni siquiera
# están implementadas esta fase (ver docstring de la clase).
_WRITE_OPERATIONS = frozenset({"add", "add_all", "commit", "checkout", "switch"})


class GitTool(Tool):
    """Control de versiones Git real (Fase F) — sin Git simulado, sin
    repositorios falsos, sin diffs/commits inventados. Cada operación
    ejecuta el binario `git` real (`process_utils.run_subprocess`, la misma
    infraestructura de timeout/cancelación que `RunCommandTool`) y devuelve
    resultados estructurados (JSON) en vez de forzar al LLM a parsear texto
    orientado a humanos.

    Deliberadamente NO expone: `reset --hard`, `clean -fd`, `push --force`,
    `branch -D`, ni ninguna reescritura de historia — el pedido de esta
    fase es explícito en no exponer operaciones destructivas automáticas
    todavía; `input_schema.operacion` es un enum cerrado, así que el LLM no
    puede pedir una operación fuera de esta lista aunque quisiera.

    Todo directorio de trabajo pasa por el MISMO `FileAccessPolicy` que ya
    usan `ReadFileTool`/`WriteFileTool`/`ListDirectoryTool` — nunca opera
    silenciosamente fuera de los directorios permitidos.
    """

    name = "git"
    description = (
        "Consulta y modifica el repositorio Git real del workspace: estado, diffs, "
        "historial de commits, y operaciones de staging/commit/cambio de rama. "
        "Operaciones: " + ", ".join(_OPERATIONS) + "."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "operacion": {"type": "string", "enum": list(_OPERATIONS)},
            "directorio": {
                "type": "string",
                "description": "Directorio del repositorio (opcional — por defecto el workspace configurado).",
            },
            "archivos": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Rutas a stagear (operación 'add').",
            },
            "mensaje": {"type": "string", "description": "Mensaje de commit (operación 'commit')."},
            "rama": {"type": "string", "description": "Nombre de rama (operación 'checkout'/'switch')."},
            "limite": {"type": "integer", "description": f"Cantidad de commits a devolver en 'log' (máx {MAX_LOG_LIMIT})."},
        },
        "required": ["operacion"],
    }

    def __init__(
        self,
        policy: FileAccessPolicy,
        default_dir: Path,
        *,
        event_bus: EventBus | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        scanner: SecretScanner | None = None,
    ) -> None:
        self._policy = policy
        self._default_dir = default_dir
        self._events = event_bus
        self._timeout_seconds = timeout_seconds
        self._scanner = scanner or SecretScanner()

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        return RiskLevel.MEDIUM if parameters.get("operacion") in _WRITE_OPERATIONS else RiskLevel.SAFE

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        operacion = parameters.get("operacion", "?")
        detalles = [f"Operación: {operacion}", f"Directorio: {parameters.get('directorio') or self._default_dir}"]
        if operacion == "commit":
            detalles.append(f"Mensaje: {parameters.get('mensaje', '')}")
        elif operacion == "add":
            detalles.append(f"Archivos: {', '.join(parameters.get('archivos') or [])}")
        elif operacion in ("checkout", "switch"):
            detalles.append(f"Rama: {parameters.get('rama', '')}")
        return "\n".join(detalles)

    # --- punto de entrada ---------------------------------------------------

    async def execute(self, **kwargs: Any) -> ToolResult:
        operacion = kwargs.get("operacion")
        try:
            directorio = self._resolve_dir(kwargs.get("directorio"))
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))

        try:
            return await self._dispatch(operacion, directorio, kwargs)
        except FileNotFoundError:
            return ToolResult(success=False, error=self._json({"success": False, "error": "GIT_NOT_INSTALLED"}))

    def _resolve_dir(self, directorio: str | None) -> Path:
        objetivo = directorio or str(self._default_dir)
        return self._policy.resolve(objetivo)

    async def _dispatch(self, operacion: str | None, directorio: Path, params: dict[str, Any]) -> ToolResult:
        if operacion == "repository_status":
            return await self._op_status(directorio)
        if operacion == "current_branch":
            return await self._op_current_branch(directorio)
        if operacion == "list_branches":
            return await self._op_list_branches(directorio)
        if operacion == "diff":
            return await self._op_diff(directorio, staged=False)
        if operacion == "staged_diff":
            return await self._op_diff(directorio, staged=True)
        if operacion == "log":
            return await self._op_log(directorio, params)
        if operacion == "add":
            return await self._op_add(directorio, params)
        if operacion == "add_all":
            return await self._op_add_all(directorio)
        if operacion == "commit":
            return await self._op_commit(directorio, params)
        if operacion in ("checkout", "switch"):
            return await self._op_switch(directorio, params)
        return ToolResult(success=False, error=f"Operación de git desconocida: {operacion!r}.")

    # --- helpers de git real -------------------------------------------------

    async def _git(self, directorio: Path, *args: str) -> ProcessResult:
        return await run_subprocess("git", *args, cwd=directorio, timeout_seconds=self._timeout_seconds)

    async def _repo_root(self, directorio: Path) -> str | None:
        resultado = await self._git(directorio, "rev-parse", "--show-toplevel")
        if resultado.returncode != 0:
            return None
        return resultado.stdout.strip()

    async def _current_branch_name(self, directorio: Path) -> str | None:
        resultado = await self._git(directorio, "branch", "--show-current")
        if resultado.returncode != 0:
            return None
        rama = resultado.stdout.strip()
        return rama or None  # vacío = HEAD desprendido (detached)

    def _not_a_repo_result(self) -> ToolResult:
        return ToolResult(
            success=False,
            error=self._json({"success": False, "repository": False, "error": "NOT_A_GIT_REPOSITORY"}),
        )

    def _sanitize(self, texto: str) -> str:
        texto = texto.strip()
        if self._scanner.contains_secret(texto):
            return "(detalle omitido: el mensaje de git parece contener información sensible)"
        return texto

    @staticmethod
    def _json(data: dict[str, Any]) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2, default=str)

    # --- operaciones de solo lectura ------------------------------------------

    async def _op_status(self, directorio: Path) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        branch = await self._current_branch_name(directorio)
        resultado = await self._git(directorio, "status", "--porcelain=v1")
        if resultado.returncode != 0:
            return ToolResult(
                success=False,
                error=self._json({"success": False, "error": "GIT_STATUS_FAILED", "detail": self._sanitize(resultado.stderr)}),
            )

        modified: list[str] = []
        staged: list[str] = []
        untracked: list[str] = []
        deleted: list[str] = []
        renamed: list[str] = []
        for line in resultado.stdout.splitlines():
            if not line:
                continue
            codigo, resto = line[:2], line[3:]
            if codigo == "??":
                untracked.append(resto)
                continue
            if codigo.startswith("R"):
                renamed.append(resto)
                staged.append(resto.split(" -> ")[-1])
                continue
            index_status, tree_status = codigo[0], codigo[1]
            if index_status not in (" ", "?"):
                staged.append(resto)
            if tree_status == "M":
                modified.append(resto)
            elif tree_status == "D":
                deleted.append(resto)

        data = {
            "success": True,
            "repository": True,
            "repository_root": root,
            "branch": branch,
            "clean": not (modified or staged or untracked or deleted or renamed),
            "modified_files": modified,
            "staged_files": staged,
            "untracked_files": untracked,
            "deleted_files": deleted,
            "renamed_files": renamed,
        }
        return ToolResult(success=True, output=self._json(data))

    async def _op_current_branch(self, directorio: Path) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        branch = await self._current_branch_name(directorio)
        if branch is not None:
            return ToolResult(
                success=True,
                output=self._json({"success": True, "repository": True, "branch": branch, "detached": False}),
            )
        detached = await self._git(directorio, "rev-parse", "--short", "HEAD")
        if detached.returncode != 0:
            return ToolResult(success=False, error=self._json({"success": False, "error": "NO_COMMITS_YET"}))
        data = {"success": True, "repository": True, "branch": None, "detached": True, "commit": detached.stdout.strip()}
        return ToolResult(success=True, output=self._json(data))

    async def _op_list_branches(self, directorio: Path) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        resultado = await self._git(directorio, "branch", "--format=%(refname:short)\x1f%(HEAD)")
        if resultado.returncode != 0:
            return ToolResult(
                success=False,
                error=self._json({"success": False, "error": "GIT_BRANCH_LIST_FAILED", "detail": self._sanitize(resultado.stderr)}),
            )
        branches = []
        for line in resultado.stdout.splitlines():
            if not line.strip():
                continue
            nombre, marca = line.split("\x1f")
            branches.append({"name": nombre, "current": marca.strip() == "*"})
        data = {"success": True, "repository": True, "branches": branches}
        return ToolResult(success=True, output=self._json(data))

    async def _op_diff(self, directorio: Path, *, staged: bool) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()

        args_stat = ["diff", "--numstat"] if not staged else ["diff", "--cached", "--numstat"]
        args_patch = ["diff"] if not staged else ["diff", "--cached"]
        stat_result = await self._git(directorio, *args_stat)
        patch_result = await self._git(directorio, *args_patch)
        if stat_result.returncode != 0 or patch_result.returncode != 0:
            return ToolResult(success=False, error=self._json({"success": False, "error": "GIT_DIFF_FAILED"}))

        files_changed = []
        for line in stat_result.stdout.splitlines():
            if not line.strip():
                continue
            partes = line.split("\t")
            if len(partes) != 3:
                continue
            add_s, del_s, ruta = partes
            files_changed.append(
                {
                    "path": ruta,
                    "additions": None if add_s == "-" else int(add_s),
                    "deletions": None if del_s == "-" else int(del_s),
                }
            )

        patch = patch_result.stdout
        truncated = False
        if len(patch) > MAX_DIFF_CHARS:
            patch = patch[:MAX_DIFF_CHARS]
            truncated = True

        if self._scanner.contains_secret(patch):
            return ToolResult(
                success=False,
                error=self._json(
                    {
                        "success": False,
                        "error": "DIFF_CONTAINS_POSSIBLE_SECRET",
                        "detail": "El diff parece contener información sensible y no se muestra.",
                    }
                ),
            )

        data = {
            "success": True,
            "repository": True,
            "files_changed": files_changed,
            "patch": patch,
            "truncated": truncated,
        }
        return ToolResult(success=True, output=self._json(data))

    async def _op_log(self, directorio: Path, params: dict[str, Any]) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        limite = params.get("limite") or DEFAULT_LOG_LIMIT
        try:
            limite = max(1, min(int(limite), MAX_LOG_LIMIT))
        except (TypeError, ValueError):
            limite = DEFAULT_LOG_LIMIT

        formato = "%H\x1f%an\x1f%aI\x1f%s"
        resultado = await self._git(directorio, "log", f"-n{limite}", f"--pretty=format:{formato}")
        if resultado.returncode != 0:
            return ToolResult(success=False, error=self._json({"success": False, "error": "NO_COMMITS_YET"}))

        commits = []
        for line in resultado.stdout.splitlines():
            if not line:
                continue
            partes = line.split("\x1f")
            if len(partes) != 4:
                continue
            hash_, autor, fecha, subject = partes
            commits.append({"hash": hash_, "author": autor, "date": fecha, "subject": subject})

        total_result = await self._git(directorio, "rev-list", "--count", "HEAD")
        total = int(total_result.stdout.strip()) if total_result.returncode == 0 and total_result.stdout.strip().isdigit() else None

        data = {
            "success": True,
            "repository": True,
            "commits": commits,
            "limit": limite,
            "truncated": bool(total is not None and total > limite),
        }
        return ToolResult(success=True, output=self._json(data))

    # --- operaciones que mutan el repositorio (MEDIUM — ver risk_for) --------

    async def _op_add(self, directorio: Path, params: dict[str, Any]) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        archivos = params.get("archivos") or []
        if not archivos:
            return ToolResult(success=False, error=self._json({"success": False, "error": "NO_FILES_SPECIFIED"}))
        resultado = await self._git(directorio, "add", "--", *archivos)
        if resultado.returncode != 0:
            return ToolResult(
                success=False,
                error=self._json({"success": False, "error": "GIT_ADD_FAILED", "detail": self._sanitize(resultado.stderr)}),
            )
        return ToolResult(success=True, output=self._json({"success": True, "staged": archivos}))

    async def _op_add_all(self, directorio: Path) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        resultado = await self._git(directorio, "add", "-A")
        if resultado.returncode != 0:
            return ToolResult(
                success=False,
                error=self._json({"success": False, "error": "GIT_ADD_FAILED", "detail": self._sanitize(resultado.stderr)}),
            )
        return ToolResult(success=True, output=self._json({"success": True, "staged": "all"}))

    async def _op_commit(self, directorio: Path, params: dict[str, Any]) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        mensaje = (params.get("mensaje") or "").strip()
        if not mensaje:
            return ToolResult(success=False, error=self._json({"success": False, "error": "EMPTY_COMMIT_MESSAGE"}))

        # `diff --cached --quiet`: exit 0 = nada staged, 1 = hay diferencias
        # reales — la única forma honesta de confirmar que hay algo para
        # comitear sin asumirlo.
        staged_check = await self._git(directorio, "diff", "--cached", "--quiet")
        if staged_check.returncode == 0:
            return ToolResult(success=False, error=self._json({"success": False, "error": "NOTHING_TO_COMMIT"}))

        resultado = await self._git(directorio, "commit", "-m", mensaje)
        if resultado.returncode != 0:
            return ToolResult(
                success=False,
                error=self._json({"success": False, "error": "GIT_COMMIT_FAILED", "detail": self._sanitize(resultado.stderr)}),
            )

        hash_result = await self._git(directorio, "rev-parse", "HEAD")
        commit_hash = hash_result.stdout.strip() if hash_result.returncode == 0 else None
        branch = await self._current_branch_name(directorio)

        if self._events is not None and commit_hash is not None:
            self._events.publish(
                Event("git.commit_created", {"commit_hash": commit_hash, "branch": branch, "message": mensaje})
            )

        data = {"success": True, "commit_hash": commit_hash, "branch": branch, "message": mensaje}
        return ToolResult(success=True, output=self._json(data))

    async def _op_switch(self, directorio: Path, params: dict[str, Any]) -> ToolResult:
        root = await self._repo_root(directorio)
        if root is None:
            return self._not_a_repo_result()
        rama = (params.get("rama") or "").strip()
        if not rama:
            return ToolResult(success=False, error=self._json({"success": False, "error": "NO_BRANCH_SPECIFIED"}))
        # `git switch` (no `checkout`) para ambas operaciones expuestas: es
        # el comando moderno pensado específicamente para cambiar de rama —
        # a diferencia de `checkout`, no puede confundirse con
        # "descartar cambios de un archivo" (`git checkout -- archivo`),
        # que esta fase no expone.
        resultado = await self._git(directorio, "switch", rama)
        if resultado.returncode != 0:
            return ToolResult(
                success=False,
                error=self._json({"success": False, "error": "GIT_SWITCH_FAILED", "detail": self._sanitize(resultado.stderr)}),
            )
        return ToolResult(success=True, output=self._json({"success": True, "branch": rama}))
