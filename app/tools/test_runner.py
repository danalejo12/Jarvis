from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from app.application.events import Event, EventBus
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.file_policy import FileAccessPolicy
from app.tools.process_utils import run_subprocess

DEFAULT_TIMEOUT_SECONDS = 120
MAX_TIMEOUT_SECONDS = 600
MAX_OUTPUT_CHARS = 20_000
MAX_ARGS = 12
MAX_ARG_LENGTH = 200

_SUPPORTED_FRAMEWORKS = ("pytest", "unittest", "npm", "jest", "vitest", "playwright")


class TestRunnerTool(Tool):
    """Descubre y ejecuta suites de tests REALES (Fase F) — pytest,
    unittest, npm test, Jest, Vitest, Playwright. Nunca inventa resultados:
    `discover` solo inspecciona archivos de configuración (no ejecuta
    nada); `run` ejecuta el proceso real (misma infraestructura de
    timeout/cancelación que `RunCommandTool`/`GitTool`, vía
    `process_utils.run_subprocess`) y parsea su salida real.

    Deliberadamente NO es "ejecutar comando arbitrario": `framework` es un
    enum cerrado y el comando real siempre lo arma esta clase, nunca el
    string libre que mandaría el LLM — eso sigue siendo trabajo exclusivo
    de `RunCommandTool` (con su propio riesgo BLOCKED).
    """

    __test__ = False  # el nombre empieza con "Test" por dominio, no es un test de pytest

    name = "ejecutar_tests"
    description = (
        "Descubre (discover) o ejecuta (run) tests reales del workspace. "
        "Frameworks soportados: " + ", ".join(_SUPPORTED_FRAMEWORKS) + "."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "operacion": {"type": "string", "enum": ["discover", "run"]},
            "framework": {"type": "string", "enum": list(_SUPPORTED_FRAMEWORKS)},
            "directorio": {"type": "string", "description": "Directorio del proyecto (opcional — por defecto el workspace)."},
            "target": {"type": "string", "description": "Test/archivo/módulo específico a correr (opcional)."},
            "timeout": {"type": "number", "description": f"Timeout en segundos (máx {MAX_TIMEOUT_SECONDS})."},
            "argumentos": {"type": "array", "items": {"type": "string"}, "description": "Argumentos extra para el framework."},
        },
        "required": ["operacion"],
    }

    def __init__(
        self,
        policy: FileAccessPolicy,
        default_dir: Path,
        *,
        event_bus: EventBus | None = None,
        default_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_timeout_seconds: float = MAX_TIMEOUT_SECONDS,
    ) -> None:
        self._policy = policy
        self._default_dir = default_dir
        self._events = event_bus
        self._default_timeout = default_timeout_seconds
        self._max_timeout = max_timeout_seconds

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        # discover es de solo lectura (nunca ejecuta nada); run corre un
        # proceso real que podría tener efectos secundarios reales, mismo
        # nivel base que cualquier ejecución de código.
        return RiskLevel.MEDIUM if parameters.get("operacion") == "run" else RiskLevel.SAFE

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Operación: {parameters.get('operacion', '?')}\n"
            f"Framework: {parameters.get('framework', '?')}\n"
            f"Directorio: {parameters.get('directorio') or self._default_dir}\n"
            f"Target: {parameters.get('target') or '(todos)'}"
        )

    # --- punto de entrada ---------------------------------------------------

    async def execute(self, **kwargs: Any) -> ToolResult:
        operacion = kwargs.get("operacion")
        try:
            directorio = self._policy.resolve(kwargs.get("directorio") or str(self._default_dir))
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))

        if operacion == "discover":
            return await self._op_discover(directorio)
        if operacion == "run":
            return await self._op_run(directorio, kwargs)
        return ToolResult(success=False, error=f"Operación desconocida: {operacion!r}.")

    @staticmethod
    def _json(data: dict[str, Any]) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2, default=str)

    # --- discover: solo lectura, nunca ejecuta tests --------------------------

    async def _op_discover(self, directorio: Path) -> ToolResult:
        frameworks = [
            self._detect_pytest(directorio),
            self._detect_unittest(directorio),
            self._detect_npm(directorio),
            self._detect_jest(directorio),
            self._detect_vitest(directorio),
            self._detect_playwright(directorio),
        ]
        return ToolResult(success=True, output=self._json({"success": True, "frameworks": frameworks}))

    @staticmethod
    def _file_contains(path: Path, needle: str) -> bool:
        try:
            return needle in path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return False

    @staticmethod
    def _has_matching_files(root: Path, pattern: str) -> bool:
        try:
            next(root.rglob(pattern))
            return True
        except (OSError, StopIteration):
            return False

    @staticmethod
    def _package_json(root: Path) -> dict[str, Any] | None:
        pkg = root / "package.json"
        if not pkg.exists():
            return None
        try:
            return json.loads(pkg.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def _detect_pytest(self, root: Path) -> dict[str, Any]:
        indicios = []
        if (root / "pytest.ini").exists():
            indicios.append("pytest.ini")
        if self._file_contains(root / "tox.ini", "[pytest]"):
            indicios.append("tox.ini [pytest]")
        if self._file_contains(root / "setup.cfg", "[tool:pytest]"):
            indicios.append("setup.cfg [tool:pytest]")
        if self._file_contains(root / "pyproject.toml", "[tool.pytest.ini_options]"):
            indicios.append("pyproject.toml [tool.pytest.ini_options]")
        if self._has_matching_files(root, "test_*.py") or self._has_matching_files(root, "*_test.py"):
            indicios.append("archivos test_*.py")
        return {"name": "pytest", "detected": bool(indicios), "reason": ", ".join(indicios) or None}

    def _detect_unittest(self, root: Path) -> dict[str, Any]:
        detectado = self._has_matching_files(root, "test_*.py") or self._has_matching_files(root, "*_test.py")
        return {"name": "unittest", "detected": detectado, "reason": "archivos test_*.py" if detectado else None}

    def _detect_npm(self, root: Path) -> dict[str, Any]:
        pkg = self._package_json(root)
        tiene_script = bool(pkg and pkg.get("scripts", {}).get("test"))
        return {"name": "npm", "detected": tiene_script, "reason": "package.json scripts.test" if tiene_script else None}

    def _detect_jest(self, root: Path) -> dict[str, Any]:
        indicios = []
        if list(root.glob("jest.config.*")):
            indicios.append("jest.config.*")
        pkg = self._package_json(root)
        if pkg:
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if "jest" in deps:
                indicios.append("package.json dependencies")
        return {"name": "jest", "detected": bool(indicios), "reason": ", ".join(indicios) or None}

    def _detect_vitest(self, root: Path) -> dict[str, Any]:
        indicios = []
        if list(root.glob("vitest.config.*")):
            indicios.append("vitest.config.*")
        pkg = self._package_json(root)
        if pkg:
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if "vitest" in deps:
                indicios.append("package.json dependencies")
        return {"name": "vitest", "detected": bool(indicios), "reason": ", ".join(indicios) or None}

    def _detect_playwright(self, root: Path) -> dict[str, Any]:
        indicios = []
        if list(root.glob("playwright.config.*")):
            indicios.append("playwright.config.*")
        pkg = self._package_json(root)
        if pkg:
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if "@playwright/test" in deps:
                indicios.append("package.json dependencies")
        return {"name": "playwright", "detected": bool(indicios), "reason": ", ".join(indicios) or None}

    # --- run: ejecución real ---------------------------------------------------

    def _validate_arguments(self, argumentos: list[Any]) -> None:
        # `run_subprocess` usa exec (nunca shell) — no hay inyección de shell
        # posible pase lo que pase acá. Esto es higiene/anti-abuso (evitar
        # entradas absurdas), no una defensa contra inyección.
        if len(argumentos) > MAX_ARGS:
            raise ValueError(f"Demasiados argumentos ({len(argumentos)} > {MAX_ARGS}).")
        for arg in argumentos:
            if not isinstance(arg, str) or "\x00" in arg or len(arg) > MAX_ARG_LENGTH:
                raise ValueError(f"Argumento inválido: {arg!r}")

    @staticmethod
    def _resolve_executable(nombre: str) -> str:
        # En Windows, npm/npx son scripts .CMD — `asyncio.create_subprocess_exec`
        # (nunca una shell) necesita el nombre exacto CON extensión para
        # encontrarlos; "npm" a secas falla con FileNotFoundError aunque
        # "npm --version" funcione perfecto en una terminal real (que sí
        # hace la resolución de PATHEXT). `shutil.which` ya resuelve esto
        # correctamente en cualquier plataforma — si no lo encuentra, se
        # deja el nombre tal cual para que el FileNotFoundError real de
        # más abajo dispare FRAMEWORK_UNAVAILABLE de forma honesta.
        return shutil.which(nombre) or nombre

    def _build_command(self, framework: str, target: str | None, argumentos: list[str]) -> list[str] | None:
        python = sys.executable
        if framework == "pytest":
            cmd = [python, "-m", "pytest"]
            if target:
                cmd.append(target)
            return cmd + argumentos
        if framework == "unittest":
            cmd = [python, "-m", "unittest"]
            cmd.append(target if target else "discover")
            return cmd + argumentos
        if framework == "npm":
            cmd = [self._resolve_executable("npm"), "test"]
            if target or argumentos:
                cmd.append("--")
                if target:
                    cmd.append(target)
                cmd += argumentos
            return cmd
        if framework == "jest":
            cmd = [self._resolve_executable("npx"), "jest"]
            if target:
                cmd.append(target)
            return cmd + argumentos
        if framework == "vitest":
            # "run" (no watch): sin esto vitest arranca en modo watch y el
            # proceso nunca termina solo — el timeout real lo cortaría de
            # todas formas, pero no sería un resultado honesto de la suite.
            cmd = [self._resolve_executable("npx"), "vitest", "run"]
            if target:
                cmd.append(target)
            return cmd + argumentos
        if framework == "playwright":
            cmd = [self._resolve_executable("npx"), "playwright", "test"]
            if target:
                cmd.append(target)
            return cmd + argumentos
        return None

    @staticmethod
    def _subprocess_env(framework: str) -> dict[str, str] | None:
        """Fuerza `PYTHONDONTWRITEBYTECODE=1` para frameworks de Python
        (pytest/unittest) — verificado en vivo: si el agente arregla un
        test y lo re-corre enseguida, el `.pyc` cacheado por la corrida
        anterior puede quedar "válido" para el resolver de import de Python
        (colisión de mtime cuando el archivo nuevo tiene el mismo tamaño
        que el viejo) y pytest termina mostrando el mensaje de assert VIEJO
        con la línea de código NUEVA — un resultado stale real, exactamente
        lo que esta fase prohíbe. Sin escribir bytecode nunca, no hay nada
        que pueda quedar desactualizado. `env=None` (heredar tal cual) para
        npm/jest/vitest/playwright, que no tienen este problema."""
        if framework not in ("pytest", "unittest"):
            return None
        return {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

    async def _op_run(self, directorio: Path, params: dict[str, Any]) -> ToolResult:
        framework = params.get("framework")
        if framework not in _SUPPORTED_FRAMEWORKS:
            return ToolResult(
                success=False,
                error=self._json({"success": False, "error": "UNSUPPORTED_FRAMEWORK", "framework": framework}),
            )

        argumentos = params.get("argumentos") or []
        try:
            self._validate_arguments(argumentos)
        except ValueError as exc:
            return ToolResult(success=False, error=self._json({"success": False, "error": "INVALID_ARGUMENTS", "detail": str(exc)}))

        comando = self._build_command(framework, params.get("target"), argumentos)
        if comando is None:
            return ToolResult(success=False, error=self._json({"success": False, "error": "FRAMEWORK_UNAVAILABLE", "framework": framework}))

        timeout_solicitado = params.get("timeout") or self._default_timeout
        try:
            timeout = max(1.0, min(float(timeout_solicitado), self._max_timeout))
        except (TypeError, ValueError):
            timeout = self._default_timeout

        env = self._subprocess_env(framework)

        inicio = time.monotonic()
        try:
            resultado = await run_subprocess(*comando, cwd=directorio, timeout_seconds=timeout, env=env)
        except FileNotFoundError:
            return ToolResult(
                success=False,
                error=self._json(
                    {"success": False, "error": "FRAMEWORK_UNAVAILABLE", "framework": framework, "command": comando}
                ),
            )
        duracion = round(time.monotonic() - inicio, 2)

        if resultado.timed_out:
            data = {
                "success": False,
                "framework": framework,
                "command": " ".join(comando),
                "working_directory": str(directorio),
                "duration": duracion,
                "exit_code": None,
                "timed_out": True,
                "passed": None,
                "failed": None,
                "skipped": None,
            }
            self._publish_finished(data)
            return ToolResult(success=False, error=self._json(data))

        parsed = self._parse_output(framework, resultado.stdout, resultado.stderr)
        exito = resultado.returncode == 0
        data = {
            "success": exito,
            "framework": framework,
            "command": " ".join(comando),
            "working_directory": str(directorio),
            "duration": duracion,
            "exit_code": resultado.returncode,
            "timed_out": False,
            **parsed,
            "output": self._safe_output(resultado.stdout, resultado.stderr),
        }
        self._publish_finished(data)
        # El TOOL corrió correctamente y devolvió un resultado real,
        # independientemente de si los tests pasaron — "algunos tests
        # fallaron" no es un malfuncionamiento de la herramienta (mismo
        # criterio que usa ToolResult en el resto del proyecto: `success`
        # del ToolResult es sobre la operación, no sobre el veredicto de
        # negocio, que vive adentro de `output`).
        return ToolResult(success=True, output=self._json(data))

    def _publish_finished(self, data: dict[str, Any]) -> None:
        if self._events is None:
            return
        self._events.publish(
            Event(
                "test.finished",
                {
                    "framework": data.get("framework"),
                    "passed": data.get("passed"),
                    "failed": data.get("failed"),
                    "skipped": data.get("skipped"),
                    "duration": data.get("duration"),
                    "success": data.get("success"),
                },
            )
        )

    @staticmethod
    def _safe_output(stdout: str, stderr: str) -> str:
        combinado = stdout if not stderr.strip() else f"{stdout}\n--- stderr ---\n{stderr}"
        if len(combinado) > MAX_OUTPUT_CHARS:
            return combinado[:MAX_OUTPUT_CHARS] + "\n... (salida truncada)"
        return combinado

    # --- parseo de resultados por framework -----------------------------------

    def _parse_output(self, framework: str, stdout: str, stderr: str) -> dict[str, Any]:
        # Normaliza \r\n -> \n antes de parsear: en Windows la salida real
        # de pytest/npm trae \r\n, y sin esto el "$" de MULTILINE en las
        # regexes de abajo capturaba un \r colgado al final de cada campo.
        texto = (stdout + "\n" + stderr).replace("\r\n", "\n")
        if framework in ("pytest",):
            return self._parse_pytest(texto)
        if framework in ("jest", "vitest"):
            return self._parse_jest_like(texto)
        return {"passed": None, "failed": None, "skipped": None, "failures": [], "parse_status": "partial"}

    @staticmethod
    def _parse_pytest(texto: str) -> dict[str, Any]:
        counts: dict[str, int | None] = {"passed": None, "failed": None, "skipped": None, "errors": None}
        for key, patron in (
            ("passed", r"(\d+) passed"),
            ("failed", r"(\d+) failed"),
            ("skipped", r"(\d+) skipped"),
            ("errors", r"(\d+) error"),
        ):
            m = re.search(patron, texto)
            if m:
                counts[key] = int(m.group(1))

        # El resumen corto ("FAILED archivo::test - mensaje") trunca
        # mensajes largos con "..." — la sección FAILURES (bloque por test,
        # delimitado por guiones bajos) SIEMPRE tiene el mensaje completo en
        # su última línea "E   <mensaje>". Se prefiere ese cuando existe.
        detalle_por_test: dict[str, str] = {}
        for m in re.finditer(
            r"^_{3,} (\S.*?\S|\S) _{3,}\s*\n(.*?)(?=\n_{3,} \S|\n=+ |\Z)", texto, re.MULTILINE | re.DOTALL
        ):
            nombre_test, bloque = m.groups()
            lineas_e = re.findall(r"^E\s+(\S.*)$", bloque, re.MULTILINE)
            if lineas_e:
                detalle_por_test[nombre_test] = lineas_e[-1]

        failures: list[dict[str, Any]] = []
        for m in re.finditer(r"^FAILED (\S+?)(?:::(\S+))? - (.+)$", texto, re.MULTILINE):
            ruta, nombre, mensaje = m.groups()
            if nombre and nombre in detalle_por_test:
                mensaje = detalle_por_test[nombre]
            failures.append({"test": nombre or ruta, "file": ruta, "message": mensaje})
        if not failures:
            for m in re.finditer(r"^FAILED (\S+)$", texto, re.MULTILINE):
                ref = m.group(1)
                ruta = ref.split("::")[0]
                failures.append({"test": ref, "file": ruta, "message": None})

        # Errores de COLECCIÓN (import/sintaxis a nivel de módulo, antes de
        # correr ningún test): pytest los reporta bajo "ERROR collecting
        # <archivo>" con su propio bloque y una línea final "E   <mensaje>"
        # — un formato real y distinto de "FAILED test::nombre - mensaje",
        # que sin este bloque quedaba completamente sin detectar (incluido
        # el caso insignia de esta fase: ModuleNotFoundError a nivel de
        # módulo). Se tratan como fallas reales — hay que corregirlas igual.
        # pytest lo imprime con relleno de guiones bajos, ej.
        # "________________________ ERROR collecting archivo.py ________________________"
        # — nunca al principio exacto de la línea, así que no se ancla con "^".
        errores_coleccion = 0
        # El bloque termina en la siguiente cabecera "____ ERROR collecting"
        # (o cualquier "____ título ____") además de en la línea "=== ... ===":
        # con varios errores seguidos, el primero se tragaba a los demás.
        for m in re.finditer(r"ERROR collecting (\S+?) ?_*\s*\n(.*?)(?=\n_{3,} |\n=+ |\Z)", texto, re.DOTALL):
            archivo, bloque = m.groups()
            excepcion = re.search(r"^E\s+(\S.*)$", bloque, re.MULTILINE)
            mensaje = excepcion.group(1) if excepcion else "Error de colección (import/sintaxis)."
            failures.append({"test": None, "file": archivo, "message": mensaje})
            errores_coleccion += 1
        if errores_coleccion:
            counts["failed"] = (counts["failed"] or 0) + errores_coleccion

        detectó_algo = any(v is not None for v in counts.values())
        return {
            "passed": counts["passed"],
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "failures": failures,
            "parse_status": "ok" if detectó_algo else "partial",
        }

    @staticmethod
    def _parse_jest_like(texto: str) -> dict[str, Any]:
        # Formato de resumen por defecto de Jest/Vitest: líneas del estilo
        # "Tests:       2 failed, 3 passed, 5 total".
        m = re.search(r"Tests:\s*(?P<detalle>[^\n]+)", texto)
        if not m:
            return {"passed": None, "failed": None, "skipped": None, "failures": [], "parse_status": "partial"}
        detalle = m.group("detalle")
        counts: dict[str, int | None] = {"passed": None, "failed": None, "skipped": None}
        for key in ("passed", "failed", "skipped"):
            cm = re.search(rf"(\d+) {key}", detalle)
            if cm:
                counts[key] = int(cm.group(1))
        detectó_algo = any(v is not None for v in counts.values())
        return {
            "passed": counts["passed"],
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "failures": [],
            "parse_status": "ok" if detectó_algo else "partial",
        }
