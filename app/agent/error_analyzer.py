from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Pattern


@dataclass
class ErrorAnalysis:
    """Diagnóstico estructurado (`## 8`) — nunca inventado: `evidence`
    siempre contiene el/los mensaje(s) reales que originaron la
    clasificación, y `confidence` baja a "low" en vez de fabricar una causa
    raíz cuando el patrón no se reconoce."""

    error_type: str
    message: str
    root_cause: str | None
    confidence: str  # "low" | "medium" | "high"
    affected_files: list[str] = field(default_factory=list)
    affected_symbols: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    suggested_fix: str | None = None
    recoverable: bool = True
    # Separado de `affected_symbols` a propósito: "symbols" son cosas del
    # código real (módulo, clase, atributo) que las reglas de clasificación
    # ya completan; "affected_tests" son los tests reales que observaron
    # esta falla — se acumula solo al agrupar (`analyze_test_result`),
    # nunca se mezclan en la misma lista.
    affected_tests: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_type": self.error_type,
            "message": self.message,
            "root_cause": self.root_cause,
            "confidence": self.confidence,
            "affected_files": list(self.affected_files),
            "affected_symbols": list(self.affected_symbols),
            "affected_tests": list(self.affected_tests),
            "evidence": list(self.evidence),
            "suggested_fix": self.suggested_fix,
            "recoverable": self.recoverable,
        }


def _rule_module_not_found(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    modulo = m.group(1)
    return ErrorAnalysis(
        error_type="import_error",
        message=mensaje,
        root_cause=f"Dependencia faltante: el módulo '{modulo}' no está instalado o no existe.",
        confidence="high",
        affected_files=[archivo] if archivo else [],
        affected_symbols=[modulo],
        evidence=[mensaje],
        suggested_fix=f"Instalar el paquete que provee '{modulo}', o corregir el nombre del import.",
    )


def _rule_attribute_error(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    clase, atributo = m.group(1), m.group(2)
    return ErrorAnalysis(
        error_type="attribute_error",
        message=mensaje,
        root_cause=(
            f"'{clase}' no tiene el atributo/método '{atributo}' — posible desajuste entre "
            "la definición real y quien la usa (ej. modelo vs. serializer/vista)."
        ),
        confidence="medium",
        affected_files=[archivo] if archivo else [],
        affected_symbols=[clase, atributo],
        evidence=[mensaje],
        suggested_fix=f"Revisar la definición de '{clase}' y agregar/corregir '{atributo}'.",
    )


def _rule_name_error(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    nombre = m.group(1)
    return ErrorAnalysis(
        error_type="name_error",
        message=mensaje,
        root_cause=f"'{nombre}' no está definido — probablemente falta un import o una definición previa.",
        confidence="high",
        affected_files=[archivo] if archivo else [],
        affected_symbols=[nombre],
        evidence=[mensaje],
        suggested_fix=f"Definir o importar '{nombre}' antes de usarlo.",
    )


def _rule_key_error(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    clave = m.group(1)
    return ErrorAnalysis(
        error_type="key_error",
        message=mensaje,
        root_cause=f"Falta la clave '{clave}' en un diccionario/config esperado.",
        confidence="medium",
        affected_files=[archivo] if archivo else [],
        affected_symbols=[clave],
        evidence=[mensaje],
        suggested_fix=f"Agregar '{clave}' donde se construye la estructura, o usar un valor por defecto.",
    )


def _rule_file_not_found(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    return ErrorAnalysis(
        error_type="file_not_found",
        message=mensaje,
        root_cause="Un archivo esperado por el código no existe en la ruta indicada.",
        confidence="medium",
        affected_files=[archivo] if archivo else [],
        affected_symbols=[],
        evidence=[mensaje],
        suggested_fix="Verificar la ruta esperada o crear/generar el archivo faltante.",
    )


def _rule_syntax_error(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    return ErrorAnalysis(
        error_type="syntax_error",
        message=mensaje,
        root_cause="Error de sintaxis real en el archivo — el código no es válido.",
        confidence="high",
        affected_files=[archivo] if archivo else [],
        affected_symbols=[],
        evidence=[mensaje],
        suggested_fix="Corregir la sintaxis en la línea indicada.",
    )


def _rule_type_error(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    return ErrorAnalysis(
        error_type="type_error",
        message=mensaje,
        root_cause="Se pasó un tipo de dato incorrecto a una función/método.",
        confidence="low",
        affected_files=[archivo] if archivo else [],
        affected_symbols=[],
        evidence=[mensaje],
        suggested_fix=None,
    )


def _rule_assertion_error(m: re.Match, mensaje: str, archivo: str | None, test: str | None) -> ErrorAnalysis:
    return ErrorAnalysis(
        error_type="assertion_failure",
        message=mensaje,
        root_cause="El resultado real no coincide con lo esperado por el test — la lógica del código difiere de la del test.",
        confidence="low",
        affected_files=[archivo] if archivo else [],
        evidence=[mensaje],
        suggested_fix=None,
    )


# Orden importa: patrones más específicos primero (ej. "assert" es muy
# genérico y matchearía dentro de mensajes de otros tipos si fuera primero).
_RULES: list[tuple[Pattern[str], Any]] = [
    (re.compile(r"(?:ModuleNotFoundError|ImportError): No module named '([\w.]+)'"), _rule_module_not_found),
    (re.compile(r"AttributeError: '(\w+)' object has no attribute '(\w+)'"), _rule_attribute_error),
    (re.compile(r"NameError: name '(\w+)' is not defined"), _rule_name_error),
    (re.compile(r"KeyError: '?([\w.]+)'?"), _rule_key_error),
    (re.compile(r"FileNotFoundError"), _rule_file_not_found),
    (re.compile(r"SyntaxError"), _rule_syntax_error),
    (re.compile(r"TypeError"), _rule_type_error),
    (re.compile(r"AssertionError|assert "), _rule_assertion_error),
]


class ErrorAnalyzer:
    """Analiza resultados REALES (`TestRunnerTool`, `Task.errors`, salida de
    procesos) y produce diagnósticos estructurados (`## 8`/`## 9`/`## 10`).

    Nunca inventa una causa raíz: si ningún patrón conocido matchea, la
    causa raíz queda `None` con `confidence="low"` — es responsabilidad de
    `RecoveryEngine` decidir investigar en vez de corregir a ciegas
    (`## 12`) cuando la confianza es baja.
    """

    def classify_message(
        self, mensaje: str, *, archivo: str | None = None, simbolo: str | None = None, test: str | None = None
    ) -> ErrorAnalysis:
        # `simbolo` (compat: alias de `test`) y `test` identifican el TEST
        # que observó la falla — nunca se mezcla con `affected_symbols`
        # (símbolos de código real: módulo/clase/atributo), que arma cada
        # regla a partir de lo que realmente capturó del mensaje.
        nombre_test = test or simbolo
        for patron, builder in _RULES:
            m = patron.search(mensaje)
            if m:
                analysis = builder(m, mensaje, archivo, nombre_test)
                analysis.affected_tests = [nombre_test] if nombre_test else []
                return analysis
        return ErrorAnalysis(
            error_type="unknown",
            message=mensaje,
            root_cause=None,
            confidence="low",
            affected_files=[archivo] if archivo else [],
            affected_symbols=[],
            affected_tests=[nombre_test] if nombre_test else [],
            evidence=[mensaje],
            suggested_fix=None,
            recoverable=True,
        )

    def analyze_test_result(self, test_result: dict[str, Any]) -> list[ErrorAnalysis]:
        """Agrupa fallas de test relacionadas (`## 9`: "20 tests failed" no
        implica necesariamente 20 causas raíz distintas) — fallas con el
        mismo tipo de error + misma causa raíz se combinan en UN solo
        `ErrorAnalysis`, acumulando evidencia real de cada una."""
        if test_result.get("success"):
            return []

        fallas = test_result.get("failures") or []
        if not fallas:
            return [self._analysis_for_result_without_failure_detail(test_result)]

        grupos: dict[str, ErrorAnalysis] = {}
        orden: list[str] = []
        for falla in fallas:
            mensaje = falla.get("message") or ""
            analysis = self.classify_message(
                mensaje, archivo=falla.get("file"), test=falla.get("test")
            )
            clave = f"{analysis.error_type}:{analysis.root_cause}"
            if clave in grupos:
                existente = grupos[clave]
                if falla.get("file") and falla["file"] not in existente.affected_files:
                    existente.affected_files.append(falla["file"])
                if falla.get("test") and falla["test"] not in existente.affected_tests:
                    existente.affected_tests.append(falla["test"])
                if mensaje and mensaje not in existente.evidence:
                    existente.evidence.append(mensaje)
            else:
                grupos[clave] = analysis
                orden.append(clave)
        return [grupos[k] for k in orden]

    def _analysis_for_result_without_failure_detail(self, test_result: dict[str, Any]) -> ErrorAnalysis:
        if test_result.get("timed_out"):
            return ErrorAnalysis(
                error_type="timeout",
                message="La corrida de tests superó el tiempo límite.",
                root_cause="Los tests no terminaron a tiempo — posible bucle infinito o proceso colgado.",
                confidence="medium",
                evidence=["timed_out=true"],
                suggested_fix="Revisar si algún test quedó esperando I/O o un recurso que nunca llega.",
                recoverable=False,
            )
        salida = str(test_result.get("output") or "")[-2000:]
        return ErrorAnalysis(
            error_type="test_run_failed" if test_result.get("exit_code") is not None else "unknown",
            message=f"La corrida de tests falló (exit_code={test_result.get('exit_code')}).",
            root_cause=None,
            confidence="low",
            evidence=[salida] if salida else [],
            suggested_fix=None,
            recoverable=True,
        )

    def analyze_task_errors(self, errores: list[str]) -> list[ErrorAnalysis]:
        """Mismo clasificador, para errores genéricos de la tarea (fallos
        de proceso/terminal/git/proveedor) que no vinieron de un test."""
        return [self.classify_message(e) for e in errores]

    def analyze_tool_call_result(self, tool: str, result_json: str) -> list[ErrorAnalysis]:
        """Punto de entrada para el resultado real (JSON) de una tool —
        hoy usado para `ejecutar_tests`; si el JSON no es parseable o la
        tool no tiene un formato conocido, cae a clasificar el texto crudo."""
        try:
            data = json.loads(result_json)
        except (json.JSONDecodeError, TypeError):
            return [self.classify_message(str(result_json))]
        if tool == "ejecutar_tests":
            return self.analyze_test_result(data)
        if isinstance(data, dict) and data.get("success") is False:
            mensaje = data.get("detail") or data.get("error") or str(data)
            return [self.classify_message(str(mensaje))]
        return []
