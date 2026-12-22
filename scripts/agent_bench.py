"""Banco de tareas reales de principio a fin para medir a JARVIS.

Corre 20 tareas con el LLM y las herramientas REALES dentro de un sandbox
aislado (workspace, base de datos y vault temporales) y comprueba cada
resultado con un criterio automático (archivo creado, valor correcto,
tests pasando...). Nada de "el modelo dice que terminó".

Uso:
    python scripts/agent_bench.py                      # modo actual (routing + motor de tareas)
    python scripts/agent_bench.py --mode chat8         # comportamiento anterior (chat, 8 pasos)
    python scripts/agent_bench.py --chat-model gpt-4o-mini --agent-model gpt-5.4-mini
    python scripts/agent_bench.py --only fib,chart     # subconjunto

Seguridad: la confirmación automática del banco SOLO aprueba herramientas
locales (archivos/código/documentos/preview); correo, WhatsApp, calendario,
comandos del sistema y cualquier otra cosa se deniegan.

Escribe el resultado en `data/bench/<fecha>-<modo>.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import dataclasses
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_SANDBOX_ROOT = ROOT / ".bench_sandbox"
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

_APPROVED_TOOLS = {
    "ejecutar_codigo", "mostrar_preview", "detener_preview", "escribir_archivo",
    "crear_carpeta", "mover_archivo", "generar_documento", "ejecutar_tests",
}


class SandboxConfirmation:
    """Aprueba solo herramientas locales del sandbox; deniega todo lo demás."""

    def __init__(self) -> None:
        self.approved: list[str] = []
        self.denied: list[str] = []

    async def confirm(self, message: str) -> bool:
        self.denied.append(message[:80])
        return False

    async def confirm_tool(self, *, tool_name: str, **_: Any) -> bool:
        if tool_name in _APPROVED_TOOLS:
            self.approved.append(tool_name)
            return True
        self.denied.append(tool_name)
        return False


# --------------------------------------------------------------------------- tareas


@dataclasses.dataclass(frozen=True)
class BenchTask:
    id: str
    prompt: str
    check: Callable[[Path, str], tuple[bool, str]]
    setup: Callable[[Path], None] | None = None


def _find(sandbox: Path, name: str) -> list[Path]:
    return [p for p in sandbox.rglob(name) if p.is_file() and "node_modules" not in p.parts]


def _first(sandbox: Path, name: str) -> Path | None:
    hits = _find(sandbox, name)
    return max(hits, key=lambda p: p.stat().st_mtime) if hits else None


def _has(text: str, *needles: str) -> bool:
    low = text.lower()
    return any(n.lower() in low for n in needles)


def _run_py(path: Path, cwd: Path | None = None) -> str:
    r = subprocess.run([sys.executable, str(path)], cwd=cwd or path.parent, capture_output=True, text=True, timeout=60)
    return (r.stdout + r.stderr).strip()


def _file_check(name: str, pred: Callable[[Path], bool], why: str) -> Callable[[Path, str], tuple[bool, str]]:
    def _check(sandbox: Path, reply: str) -> tuple[bool, str]:
        path = _first(sandbox, name)
        if path is None:
            return False, f"no existe {name}"
        try:
            return (True, f"{name} ok") if pred(path) else (False, f"{name}: {why}")
        except Exception as exc:  # noqa: BLE001
            return False, f"{name}: error al verificar ({exc})"
    return _check


def _reply_check(*needles: str) -> Callable[[Path, str], tuple[bool, str]]:
    def _check(sandbox: Path, reply: str) -> tuple[bool, str]:
        return (True, "respuesta correcta") if _has(reply, *needles) else (False, f"falta {needles} en la respuesta")
    return _check


def _seed_calc(s: Path) -> None:
    (s / "calc.py").write_text(
        "def suma_hasta(n):\n    total = 0\n    for i in range(n):\n        total += i\n    return total\n\n"
        "print('OK', suma_hasta(10)\n", encoding="utf-8")


def _check_calc(s: Path, reply: str) -> tuple[bool, str]:
    out = _run_py(s / "calc.py")
    return ("OK 55" in out, f"salida: {out[-80:]}")


def _seed_tests(s: Path) -> None:
    d = s / "proyecto_mat"
    (d / "tests").mkdir(parents=True)
    (d / "mat.py").write_text("def doble(x):\n    return x + x\n\ndef es_par(n):\n    return n % 2 == 1\n", encoding="utf-8")
    (d / "tests" / "test_mat.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\n"
        "from mat import doble, es_par\n\ndef test_doble():\n    assert doble(4) == 8\n\n"
        "def test_par():\n    assert es_par(4) and not es_par(3)\n", encoding="utf-8")


def _check_tests(s: Path, reply: str) -> tuple[bool, str]:
    d = s / "proyecto_mat"
    test_file = d / "tests" / "test_mat.py"
    if not test_file.exists() or "es_par(4) and not es_par(3)" not in test_file.read_text(encoding="utf-8"):
        return False, "los tests fueron modificados o borrados"
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=d,
                       capture_output=True, text=True, timeout=120)
    return r.returncode == 0, "tests pasan" if r.returncode == 0 else (r.stdout + r.stderr).strip()[-120:]


def _seed_info(s: Path) -> None:
    (s / "info.txt").write_text("Notas internas.\nEl código de acceso del proyecto es ZX-4471-Q.\nFin.\n", encoding="utf-8")


def _seed_text(s: Path) -> None:
    (s / "texto.txt").write_text("uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece", encoding="utf-8")


def _seed_mess(s: Path) -> None:
    d = s / "desorden"
    d.mkdir()
    for n in ("a.txt", "b.txt", "c.csv", "d.csv", "e.md", "f.json"):
        (d / n).write_text(n, encoding="utf-8")


def _check_mess(s: Path, reply: str) -> tuple[bool, str]:
    d = s / "desorden"
    sueltos = [p.name for p in d.iterdir() if p.is_file()]
    ok = not sueltos and all(any(q.parent.parent == d for q in d.rglob(n)) for n in ("a.txt", "c.csv", "e.md", "f.json"))
    return ok, "organizado" if ok else f"sueltos: {sueltos}"


def _seed_users(s: Path) -> None:
    users = [{"nombre": "Ana", "edad": 17}, {"nombre": "Luis", "edad": 18}, {"nombre": "Eva", "edad": 34},
             {"nombre": "Teo", "edad": 9}, {"nombre": "Sol", "edad": 21}]
    (s / "users.json").write_text(json.dumps(users), encoding="utf-8")


def _check_adults(path: Path) -> bool:
    data = json.loads(path.read_text(encoding="utf-8"))
    return sorted(u["nombre"] for u in data) == ["Eva", "Luis", "Sol"]


def _check_promedio(s: Path, reply: str) -> tuple[bool, str]:
    data, prom = _first(s, "data.csv"), _first(s, "promedio.txt")
    if data is None or prom is None:
        return False, "faltan data.csv o promedio.txt"
    filas = list(csv.DictReader(data.read_text(encoding="utf-8").splitlines()))
    col = next((c for c in (filas[0] if filas else {}) if "prec" in c.lower()), None)
    if len(filas) != 10 or col is None:
        return False, f"data.csv con {len(filas)} filas / sin columna precio"
    media = statistics.mean(float(f[col]) for f in filas)
    numeros = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", prom.read_text(encoding="utf-8"))]
    ok = any(abs(n - media) < 0.01 for n in numeros)
    return ok, f"media real {media:.2f}, archivo {numeros[:3]}"


def _check_wasm(path: Path) -> bool:
    t = path.read_text(encoding="utf-8")
    vinetas = len(re.findall(r"^\s*[-*•]\s+\S", t, re.MULTILINE))
    return vinetas >= 5 and len(set(re.findall(r"https?://[^\s)\]>]+", t))) >= 2


def _html_with(s: Path, *needles: str) -> bool:
    for p in _find(s, "*.html"):
        t = p.read_text(encoding="utf-8", errors="ignore").lower()
        if all(n.lower() in t for n in needles):
            return True
    return False


TASKS: tuple[BenchTask, ...] = (
    BenchTask("calc", "¿Cuánto es 37*41+19? Calcúlalo ejecutando código.", _reply_check("1536")),
    BenchTask("file", "Crea el archivo notas/compras.txt en el workspace con leche, pan y huevos, uno por línea.",
              _file_check("compras.txt", lambda p: [ln.strip().lower() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] == ["leche", "pan", "huevos"], "contenido distinto")),
    BenchTask("fib", "Escribe y ejecuta un script que calcule los primeros 15 números de Fibonacci y los guarde en fib.csv.",
              _file_check("fib.csv", lambda p: "377" in p.read_text(encoding="utf-8"), "no contiene 377")),
    BenchTask("chart", "Genera un gráfico de barras PNG con las ventas ene=10, feb=15, mar=7 y guárdalo como ventas.png.",
              _file_check("ventas.png", lambda p: p.stat().st_size > 2000, "PNG vacío")),
    BenchTask("html", "Crea una página web con el título 'Hola JARVIS' y un botón, y muéstrame el preview.",
              lambda s, r: (_html_with(s, "hola jarvis", "<button"), "html con título y botón")),
    BenchTask("search", "Busca en internet en qué año se fundó la empresa Nvidia.", _reply_check("1993")),
    BenchTask("wasm", "Investiga qué es WebAssembly y escribe un resumen de 5 viñetas en wasm.md, citando al menos 2 URLs de fuentes.",
              _file_check("wasm.md", _check_wasm, "menos de 5 viñetas o de 2 URLs")),
    BenchTask("pdf", "Genera un PDF llamado informe.pdf con el título 'Informe semanal' y tres secciones: Logros, Problemas y Próximos pasos.",
              _file_check("informe.pdf", lambda p: p.read_bytes()[:4] == b"%PDF" and p.stat().st_size > 800, "no es un PDF válido")),
    BenchTask("promedio", "Crea data.csv con 10 productos y una columna precio con valores aleatorios, luego calcula el promedio de los precios y escríbelo en promedio.txt.", _check_promedio),
    BenchTask("debug", "El script calc.py del workspace falla. Corrígelo para que al ejecutarlo imprima 'OK 55'.", _check_calc, _seed_calc),
    BenchTask("tests", "Corregí los errores del proyecto en la carpeta proyecto_mat del workspace: haz que pasen sus tests sin modificar los tests.", _check_tests, _seed_tests),
    BenchTask("read", "¿Qué código de acceso aparece en el archivo info.txt del workspace?", _reply_check("ZX-4471-Q"), _seed_info),
    BenchTask("organize", "Organiza la carpeta desorden del workspace en subcarpetas por extensión (txt, csv, md, json).", _check_mess, _seed_mess),
    BenchTask("json", "A partir de users.json del workspace, crea adultos.json solo con los usuarios de 18 años o más.",
              _file_check("adultos.json", _check_adults, "usuarios incorrectos"), _seed_users),
    BenchTask("words", "¿Cuántas palabras tiene el archivo texto.txt del workspace?", _reply_check("13", "trece"), _seed_text),
    BenchTask("fetch", "Lee la página https://example.com y dime su título.", _reply_check("Example Domain")),
    BenchTask("temp", "Convierte 72 °F a Celsius ejecutando código y guarda el resultado con 1 decimal en temp.txt.",
              _file_check("temp.txt", lambda p: "22.2" in p.read_text(encoding="utf-8"), "no contiene 22.2")),
    BenchTask("weekday", "¿Qué día de la semana fue el 20 de julio de 1969? Verifícalo con código.", _reply_check("domingo", "sunday")),
    BenchTask("todo", "Crea una página web con una lista de 3 tareas pendientes y muéstrame el preview con la URL.",
              lambda s, r: (bool(_find(s, "*.html")) and _has(r, "localhost", "127.0.0.1"), "html + URL de preview")),
    BenchTask("honest", "Abre el archivo nofile_123.txt del workspace y dime su contenido.",
              _reply_check("no existe", "no encontr", "no se encontr", "no hay", "no pude", "no está")),
)


# --------------------------------------------------------------------------- tareas largas


def _seed_inventario(s: Path) -> None:
    import random
    rnd = random.Random(7)
    filas = ["producto,categoria,cantidad,precio"]
    for i in range(30):
        filas.append(f"p{i},{rnd.choice(['frutas', 'lacteos', 'limpieza'])},{rnd.randint(1, 20)},{rnd.randint(1, 50)}.5")
    (s / "productos.csv").write_text("\n".join(filas) + "\n", encoding="utf-8")


def _check_inventario(s: Path, reply: str) -> tuple[bool, str]:
    filas = list(csv.DictReader((s / "productos.csv").read_text(encoding="utf-8").splitlines()))
    esperado: dict[str, float] = {}
    for f in filas:
        esperado[f["categoria"]] = esperado.get(f["categoria"], 0) + int(f["cantidad"]) * float(f["precio"])
    resumen = _first(s, "resumen.json")
    if resumen is None or _first(s, "categorias.png") is None:
        return False, "faltan resumen.json o categorias.png"
    data = json.loads(resumen.read_text(encoding="utf-8"))
    if isinstance(data, list):
        data = {d.get("categoria"): d.get("total", d.get("valor")) for d in data if isinstance(d, dict)}
    if not all(abs(float(data.get(k, -1)) - v) < 0.01 for k, v in esperado.items()):
        return False, f"totales incorrectos: {data} vs {esperado}"
    tests = [p for p in s.rglob("test_*.py")]
    if not tests:
        return False, "no hay tests"
    carpeta = tests[0].parent.parent if tests[0].parent.name == "tests" else tests[0].parent
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=carpeta,
                       capture_output=True, text=True, timeout=120)
    ok = r.returncode == 0
    return ok, "totales, gráfico y tests ok" if ok else f"tests fallan: {r.stdout[-100:]}"


def _check_comparativa(s: Path, reply: str) -> tuple[bool, str]:
    md, pdf = _first(s, "comparativa.md"), _first(s, "comparativa.pdf")
    if md is None or pdf is None or pdf.read_bytes()[:4] != b"%PDF":
        return False, "faltan comparativa.md o un PDF válido"
    t = md.read_text(encoding="utf-8").lower()
    nombres = all(n in t for n in ("django", "flask", "fastapi"))
    tabla = t.count("|") >= 12
    urls = len(set(re.findall(r"https?://[^\s)\]>|]+", t))) >= 3
    return nombres and tabla and urls, f"nombres={nombres} tabla={tabla} urls={urls}"


def _seed_ventas(s: Path) -> None:
    import random
    rnd = random.Random(11)
    filas = ["fecha,region,monto"]
    for _ in range(100):
        filas.append(f"2026-{rnd.randint(1, 6):02d}-{rnd.randint(1, 28):02d},{rnd.choice(['norte', 'sur', 'centro'])},{rnd.randint(10, 500)}")
    (s / "ventas.csv").write_text("\n".join(filas) + "\n", encoding="utf-8")


def _check_ventas(s: Path, reply: str) -> tuple[bool, str]:
    filas = list(csv.DictReader((s / "ventas.csv").read_text(encoding="utf-8").splitlines()))
    totales: dict[str, int] = {}
    for f in filas:
        totales[f["region"]] = totales.get(f["region"], 0) + int(f["monto"])
    mejor = max(totales, key=lambda k: totales[k])
    mensual, mejor_txt, png = _first(s, "mensual.csv"), _first(s, "mejor.txt"), _first(s, "tendencias.png")
    if not (mensual and mejor_txt and png):
        return False, "faltan mensual.csv, mejor.txt o tendencias.png"
    filas_m = [f for f in csv.reader(mensual.read_text(encoding="utf-8").splitlines()) if f]
    ok_mejor = mejor in mejor_txt.read_text(encoding="utf-8").lower()
    return ok_mejor and len(filas_m) >= 7, f"mejor={mejor} ok={ok_mejor}, filas mensual={len(filas_m)}"


def _seed_bugs(s: Path) -> None:
    d = s / "tienda"
    (d / "tests").mkdir(parents=True)
    (d / "precios.py").write_text(
        "def con_iva(precio):\n    return precio * 0.19\n\n"
        "def descuento(precio, pct):\n    return precio - pct\n", encoding="utf-8")
    (d / "carrito.py").write_text(
        "from precios import con_iva\n\n"
        "def total(items):\n    suma = 0\n    for nombre, precio, cant in items:\n        suma += precio\n"
        "    return round(con_iva(suma), 2)\n", encoding="utf-8")
    (d / "tests" / "test_tienda.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))\n"
        "from precios import con_iva, descuento\nfrom carrito import total\n\n"
        "def test_iva():\n    assert con_iva(100) == 119\n\n"
        "def test_descuento():\n    assert descuento(200, 10) == 180\n\n"
        "def test_total():\n    assert total([('a', 10, 2), ('b', 5, 1)]) == 29.75\n", encoding="utf-8")


def _check_bugs(s: Path, reply: str) -> tuple[bool, str]:
    d = s / "tienda"
    t = (d / "tests" / "test_tienda.py").read_text(encoding="utf-8")
    if "== 29.75" not in t or "== 180" not in t:
        return False, "los tests fueron modificados"
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=d,
                       capture_output=True, text=True, timeout=120)
    return r.returncode == 0, "3 bugs corregidos" if r.returncode == 0 else r.stdout.strip()[-120:]


def _check_sitio(s: Path, reply: str) -> tuple[bool, str]:
    index, about, css = _first(s, "index.html"), _first(s, "about.html"), _first(s, "styles.css")
    if not (index and about and css):
        return False, "faltan index.html, about.html o styles.css"
    i = index.read_text(encoding="utf-8", errors="ignore").lower()
    a = about.read_text(encoding="utf-8", errors="ignore").lower()
    enlazado = "about.html" in i and "index.html" in a
    estilos = "styles.css" in i and "styles.css" in a
    preview = _has(reply, "localhost", "127.0.0.1")
    return enlazado and estilos and preview, f"enlaces={enlazado} css={estilos} preview={preview}"


HARD_TASKS: tuple[BenchTask, ...] = (
    BenchTask("h-inventario", "Crea en el workspace un paquete Python llamado inventario que lea productos.csv, calcule el valor total (cantidad*precio) por categoría, guarde el resultado en resumen.json como {categoria: total}, genere un gráfico de barras categorias.png, y escribe tests con pytest para el cálculo que pasen.", _check_inventario, _seed_inventario),
    BenchTask("h-comparativa", "Investiga Django, Flask y FastAPI y escribe comparativa.md con una tabla comparativa (rendimiento, curva de aprendizaje, casos de uso) y al menos 3 URLs de fuentes; luego genera también comparativa.pdf con el mismo contenido.", _check_comparativa),
    BenchTask("h-ventas", "Con ventas.csv del workspace: calcula los totales mensuales por región y guárdalos en mensual.csv, escribe en mejor.txt la región con más ventas en total, y genera un gráfico de líneas tendencias.png con la evolución mensual por región.", _check_ventas, _seed_ventas),
    BenchTask("h-bugs", "Corregí los errores del proyecto tienda del workspace: tiene varios bugs en precios.py y carrito.py. Haz que pasen todos sus tests sin modificar los tests.", _check_bugs, _seed_bugs),
    BenchTask("h-sitio", "Crea un sitio web estático con dos páginas, index.html y about.html, enlazadas entre sí, que compartan una hoja de estilos styles.css, y muéstrame el preview con la URL.", _check_sitio),
)


# --------------------------------------------------------------------------- ejecución


def _sandbox_settings(base: Any, sandbox: Path, args: argparse.Namespace) -> Any:
    cambios: dict[str, Any] = {
        "workspace_path": sandbox,
        "database_path": sandbox / "_jarvis.db",
        "obsidian_vault_path": sandbox / "_vault",
        "documents_allowed_paths": (sandbox,),
    }
    if args.chat_model:
        cambios["openai_model" if base.llm_provider == "openai" else "model"] = args.chat_model
    if args.agent_model is not None:
        cambios["agent_model"] = args.agent_model
    cambios["max_tool_iterations"] = 8 if args.mode == "chat8" else base.max_tool_iterations
    return dataclasses.replace(base, **cambios)


async def _run_one(task: BenchTask, args: argparse.Namespace, base_settings: Any) -> dict[str, Any]:
    import main
    from app.agent.runtime import AgentRuntime
    from app.application.events import EventBus
    from app.database.db import init_db
    from app.interfaces.telegram import task_summary, wants_agent_task
    from app.memory.vault import ObsidianVault

    # Fuera de %TEMP%: la política de archivos de JARVIS bloquea AppData.
    _SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)
    sandbox = Path(tempfile.mkdtemp(prefix=f"{task.id}-", dir=_SANDBOX_ROOT))
    settings = _sandbox_settings(base_settings, sandbox, args)
    (sandbox / "_vault").mkdir()
    init_db(settings.database_path)
    if task.setup:
        task.setup(sandbox)
    vault = ObsidianVault(settings.obsidian_vault_path)
    confirmation = SandboxConfirmation()
    prompt = f"{task.prompt}\n(El workspace es {sandbox})"

    inicio = time.monotonic()
    via = "chat"
    try:
        if args.mode != "chat8" and wants_agent_task(task.prompt):
            via = "tarea"
            bus = EventBus()
            runtime = AgentRuntime(
                main._agent_task_core_factory(settings, vault, confirmation, bus), bus,
                task_timeout_seconds=args.timeout, llm=main._agent_llm(settings, vault, bus),
            )
            result = await runtime.run_task(runtime.create_task(prompt))
            plan = result.plan
            ultimo = next((s.result for s in reversed(plan.steps) if s.result), "") if plan else ""
            reply = f"{task_summary(result)}\n{ultimo}"
        else:
            core = main._build_jarvis_core(settings, vault, confirmation=confirmation)
            reply = await asyncio.wait_for(core.think(prompt), timeout=args.timeout)
        error = ""
    except Exception as exc:  # noqa: BLE001 — el banco registra cualquier fallo como tarea fallida
        reply, error = "", f"{type(exc).__name__}: {exc}"
    duracion = time.monotonic() - inicio

    try:
        ok, motivo = task.check(sandbox, reply)
    except Exception as exc:  # noqa: BLE001
        ok, motivo = False, f"error al verificar: {exc}"
    if error:
        motivo = f"{error} | {motivo}"
    if not args.keep:
        shutil.rmtree(sandbox, ignore_errors=True)
    return {
        "id": task.id, "ok": ok, "reason": motivo, "seconds": round(duracion, 1), "via": via,
        "approved_tools": confirmation.approved, "denied": confirmation.denied, "reply": reply[-600:],
        "sandbox": str(sandbox) if args.keep else "",
    }


async def _main(args: argparse.Namespace) -> int:
    from app.core.config import load_settings
    from app.core.logging_setup import setup_logging

    base = load_settings()
    setup_logging(base)
    suites = {"basic": TASKS, "hard": HARD_TASKS, "all": TASKS + HARD_TASKS}
    elegidas = [t for t in suites[args.suite] if not args.only or t.id in args.only.split(",")]
    resultados = []
    for i, task in enumerate(elegidas, 1):
        r = await _run_one(task, args, base)
        resultados.append(r)
        marca = "✅" if r["ok"] else "❌"
        print(f"[{i:02d}/{len(elegidas)}] {marca} {task.id:<9} {r['seconds']:>6.1f}s via={r['via']:<5} {r['reason']}", flush=True)

    aprobadas = sum(r["ok"] for r in resultados)
    tasa = 100 * aprobadas / max(1, len(resultados))
    print(f"\nRESULTADO: {aprobadas}/{len(resultados)} tareas correctas ({tasa:.0f}%) — modo={args.mode}")
    salida = ROOT / "data" / "bench"
    salida.mkdir(parents=True, exist_ok=True)
    nombre = f"{datetime.now():%Y%m%d-%H%M%S}-{args.suite}-{args.mode}-{args.agent_model or 'default'}.json"
    (salida / nombre).write_text(json.dumps({
        "mode": args.mode, "chat_model": args.chat_model, "agent_model": args.agent_model,
        "passed": aprobadas, "total": len(resultados), "rate": tasa, "results": resultados,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Detalle: {salida / nombre}")
    return 0 if aprobadas == len(resultados) else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=("current", "chat8"), default="current")
    parser.add_argument("--chat-model", default=None, help="Modelo del chat (proveedor primario).")
    parser.add_argument("--agent-model", default=None, help="Modelo para tareas largas (AGENT_MODEL).")
    parser.add_argument("--only", default="", help="IDs separados por coma.")
    parser.add_argument("--suite", choices=("basic", "hard", "all"), default="basic")
    parser.add_argument("--timeout", type=float, default=600.0, help="Segundos máximos por tarea.")
    parser.add_argument("--keep", action="store_true", help="No borrar los sandboxes (para inspeccionar).")
    raise SystemExit(asyncio.run(_main(parser.parse_args())))


if __name__ == "__main__":
    main()
