from __future__ import annotations

import asyncio
from typing import Any

from app.business.models import Evidence, Opportunity, OpportunityStatus, utc_now
from app.business.scoring import score_opportunity
from app.business.store import OpportunityStore
from app.business.planner import BusinessPlanStore, build_business_plan
from app.business.crm import CRMStore, Lead, LeadStage
from app.business.finance import EntryType, FinanceStore, FinancialEntry
from app.business.experiments import BusinessExperiment, ExperimentStatus, ExperimentStore
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.web.research import research
from app.web.fetch import fetch_url
from app.web.ranker import rank_source


def _research_query(query: str) -> str:
    """Prioriza evidencia institucional al investigar MiPymes colombianas.

    Es una restricción de búsqueda, no una afirmación de que las fuentes
    demostrarán demanda. Conserva la consulta original cuando no aplica.
    """
    normalized = query.casefold()
    mentions_colombia = "colombia" in normalized
    mentions_small_business = any(term in normalized for term in ("pyme", "mipyme", "pequeña empresa", "pequena empresa", "micronegocio"))
    if mentions_colombia and mentions_small_business:
        return f"{query} (site:gov.co OR site:edu.co OR site:confecamaras.org.co)"
    return query


_COLOMBIA_MIPYME_SOURCES = (
    (
        "DANE — Encuesta de Micronegocios",
        "https://www.dane.gov.co/index.php/estadisticas-por-tema/mercado-laboral/micronegocios",
        "DANE describe EMICRON como una encuesta sobre estructura y evolución de micronegocios, incluyendo uso de TIC, costos, gastos, ventas o ingresos.",
    ),
    (
        "MinTIC — MiPyme Vive Digital",
        "https://mintic.gov.co/portal/vivedigital/612/w3-propertyvalue-7235.html",
        "MinTIC presenta MiPyme Vive Digital como una iniciativa para aumentar el uso y apropiación de TIC en procesos de negocio de MiPymes y su productividad.",
    ),
    (
        "MinCIT — Tu Negocio Más Digital",
        "https://www.mincit.gov.co/prensa/noticias/industria/micronegocios-se-benefician-transformacion-digital",
        "MinCIT informa un programa para micronegocios que incluye formación, diagnóstico de madurez e implementación de soluciones tecnológicas mediante proveedores colombianos.",
    ),
)


def _is_colombia_mipyme_query(query: str) -> bool:
    normalized = query.casefold()
    return "colombia" in normalized and any(term in normalized for term in ("pyme", "mipyme", "pequeña empresa", "pequena empresa", "micronegocio"))


def _institutional_fallback(query: str, *, limit: int) -> list[dict[str, Any]]:
    """Consulta URLs institucionales conocidas si la búsqueda general falla.

    No sintetiza ni infiere demanda: conserva texto/error de cada URL para que
    el modelo y la siguiente validación puedan decidir si la evidencia sirve.
    """
    if not _is_colombia_mipyme_query(query):
        return []
    rows: list[dict[str, Any]] = []
    for title, url, official_context in _COLOMBIA_MIPYME_SOURCES[:limit]:
        fetched = fetch_url(url, max_chars=1_500)
        rows.append({
            "title": title, "url": url,
            "snippet": fetched.text[:1_000] if fetched.text.strip() else official_context,
            "trust_score": rank_source(url), "error": fetched.error,
        })
    return rows


class RegisterOpportunityTool(Tool):
    name = "registrar_oportunidad"
    description = "Registra una oportunidad como hipótesis con evidencia trazable; no afirma demanda, clientes ni ingresos."
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {"titulo": {"type": "string"}, "problema": {"type": "string"}, "cliente_objetivo": {"type": "string"}, "evidencia": {"type": "array"}, "estimaciones": {"type": "object"}}, "required": ["titulo", "problema", "cliente_objetivo", "evidencia"]}

    def __init__(self, store: OpportunityStore) -> None: self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            raw = kwargs["evidencia"]
            if not isinstance(raw, list) or not raw: raise ValueError("Se requiere al menos una evidencia trazable.")
            evidence = tuple(Evidence.from_dict(item) for item in raw if isinstance(item, dict))
            if len(evidence) != len(raw): raise ValueError("Cada evidencia debe contener source y summary.")
            if not any(item.url.startswith(("https://", "http://")) for item in evidence):
                raise ValueError("Se requiere al menos una URL pública verificable en la evidencia.")
            opportunity = Opportunity(title=str(kwargs["titulo"]), problem=str(kwargs["problema"]), target_customer=str(kwargs["cliente_objetivo"]), evidence=evidence, estimates=dict(kwargs.get("estimaciones") or {}))
            outcome = score_opportunity(opportunity)
            opportunity = Opportunity(**{**opportunity.__dict__, "score": outcome.score, "confidence": outcome.confidence})
            await asyncio.to_thread(self._store.save, opportunity)
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(success=False, error=f"Oportunidad inválida: {exc}")
        return ToolResult(success=True, output=f"Oportunidad registrada [{opportunity.opportunity_id}]: {opportunity.title}. Score {opportunity.score}/100, confianza {opportunity.confidence}/100. {outcome.rationale}")


class ListOpportunitiesTool(Tool):
    name = "listar_oportunidades"
    description = "Lista oportunidades registradas, su evidencia, puntuación y estado."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"estado": {"type": "string"}, "limite": {"type": "integer"}}}
    def __init__(self, store: OpportunityStore) -> None: self._store = store
    async def execute(self, **kwargs: Any) -> ToolResult:
        rows = await asyncio.to_thread(self._store.list, status=kwargs.get("estado"), limit=max(1, min(int(kwargs.get("limite") or 10), 50)))
        if not rows: return ToolResult(success=True, output="No hay oportunidades registradas.")
        return ToolResult(success=True, output="\n".join(f"- [{row.opportunity_id}] {row.title} — {row.status.value}; score={row.score}, confianza={row.confidence}; evidencia={len(row.evidence)}" for row in rows))


class ScoreOpportunityTool(Tool):
    name = "evaluar_oportunidad"
    description = "Recalcula una oportunidad desde métricas y evidencia; no convierte estimaciones en hechos verificados."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    def __init__(self, store: OpportunityStore) -> None: self._store = store
    async def execute(self, **kwargs: Any) -> ToolResult:
        opportunity = await asyncio.to_thread(self._store.get, kwargs["id"])
        if opportunity is None: return ToolResult(success=False, error="No existe esa oportunidad.")
        outcome = score_opportunity(opportunity)
        updated = await asyncio.to_thread(self._store.update_score, opportunity, score=outcome.score, confidence=outcome.confidence)
        return ToolResult(success=True, output=f"{updated.title}: score {updated.score}/100, confianza {updated.confidence}/100. {outcome.rationale}")


class BusinessResearchTool(Tool):
    name = "investigar_oportunidad"
    description = "Investiga un mercado o problema con fuentes web públicas, guarda las fuentes y devuelve un reporte. No contacta ni perfila personas."
    risk_level = RiskLevel.LOW
    input_schema = {"type": "object", "properties": {"consulta": {"type": "string"}, "max_fuentes": {"type": "integer"}}, "required": ["consulta"]}
    def __init__(self, store: OpportunityStore) -> None: self._store = store
    async def execute(self, **kwargs: Any) -> ToolResult:
        query = str(kwargs["consulta"]).strip()
        if not query: return ToolResult(success=False, error="Se requiere una consulta.")
        effective_query = _research_query(query)
        result = await asyncio.to_thread(research, effective_query, max_fetches=min(max(int(kwargs.get("max_fuentes") or 4), 1), 8))
        if not result.available: return ToolResult(success=False, error=result.error)
        sources = [{"title": source.title, "url": source.url, "snippet": source.snippet, "trust_score": source.trust_score, "error": source.error} for source in result.sources]
        has_accessible_institutional_source = any(
            source["trust_score"] >= 0.9 and not source["error"] for source in sources
        )
        if not has_accessible_institutional_source:
            fallback = await asyncio.to_thread(_institutional_fallback, query, limit=min(3, max(1, int(kwargs.get("max_fuentes") or 4))))
            known_urls = {source["url"] for source in sources}
            sources.extend(source for source in fallback if source["url"] not in known_urls)
        report_lines = [result.summary]
        if sources:
            report_lines.append("\n## Fuentes disponibles para evaluación\n")
            for source in sources:
                status = "no accesible" if source["error"] else "accesible"
                report_lines.append(f"- [{status}] {source['title']}: {source['url']}\n  {source['snippet'][:500]}")
        summary = "\n".join(report_lines)
        report_id = await asyncio.to_thread(self._store.save_research_report, query, summary, sources)
        return ToolResult(success=True, output=f"Reporte de investigación [{report_id}] guardado con {len(sources)} fuente(s).\n\n{summary}")


class ValidateOpportunityTool(Tool):
    name = "validar_oportunidad"
    description = "Comprueba que las fuentes web de una oportunidad sigan accesibles y actualiza su confianza. No verifica ventas ni garantiza demanda."
    risk_level = RiskLevel.LOW
    input_schema = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    def __init__(self, store: OpportunityStore) -> None: self._store = store
    async def execute(self, **kwargs: Any) -> ToolResult:
        opportunity = await asyncio.to_thread(self._store.get, kwargs["id"])
        if opportunity is None: return ToolResult(success=False, error="No existe esa oportunidad.")
        urls = [e.url for e in opportunity.evidence if e.url.startswith(("https://", "http://"))]
        if not urls: return ToolResult(success=False, error="La oportunidad no tiene URLs que se puedan comprobar.")
        results = await asyncio.gather(*(asyncio.to_thread(fetch_url, url, max_chars=500) for url in urls))
        available = sum(1 for result in results if result.available)
        confidence = round(min(100.0, opportunity.confidence + available * 10.0), 1)
        status = OpportunityStatus.VALIDATED if available >= 2 else OpportunityStatus.RESEARCHING
        updated = await asyncio.to_thread(self._store.update_validation, opportunity, confidence=confidence, status=status)
        return ToolResult(success=True, output=(
            f"{updated.title}: {available}/{len(urls)} fuente(s) accesibles; estado={updated.status.value}; "
            f"confianza={updated.confidence}/100. Esto valida accesibilidad de fuentes, no demanda ni ingresos."
        ))


class PlanOpportunityTool(Tool):
    name = "planificar_oportunidad"
    description = "Convierte una oportunidad validada en tareas, dependencias y gates de aprobación; no ejecuta contactos, publicaciones ni gastos."
    risk_level = RiskLevel.LOW
    input_schema = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    def __init__(self, opportunities: OpportunityStore, plans: BusinessPlanStore) -> None:
        self._opportunities, self._plans = opportunities, plans
    async def execute(self, **kwargs: Any) -> ToolResult:
        opportunity = await asyncio.to_thread(self._opportunities.get, kwargs["id"])
        if opportunity is None: return ToolResult(success=False, error="No existe esa oportunidad.")
        try: plan = build_business_plan(opportunity)
        except ValueError as exc: return ToolResult(success=False, error=str(exc))
        await asyncio.to_thread(self._plans.save, plan)
        gates = ", ".join(gate.kind.value for gate in plan.approval_gates)
        return ToolResult(success=True, output=f"Plan [{plan.plan_id}] creado: {len(plan.tasks)} tareas, {plan.estimated_hours}h y US${plan.estimated_cost_usd} estimados. Gates: {gates}.")


class RegisterLeadTool(Tool):
    """Registra un lead aportado por la persona usuaria, sin contactarlo."""

    name = "registrar_lead"
    description = "Registra un lead proporcionado por el usuario y su próxima acción; nunca lo contacta ni descubre datos personales."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "organizacion": {"type": "string"}, "nombre_contacto": {"type": "string"},
            "origen": {"type": "string"}, "id_oportunidad": {"type": "string"},
            "valor_estimado": {"type": "number"}, "proxima_accion": {"type": "string"},
            "fecha_proxima_accion": {"type": "string"},
        },
        "required": ["organizacion"],
    }

    def __init__(self, store: CRMStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            lead = Lead(
                organization=str(kwargs["organizacion"]),
                contact_name=str(kwargs.get("nombre_contacto") or ""),
                source=str(kwargs.get("origen") or ""),
                opportunity_id=kwargs.get("id_oportunidad") or None,
                estimated_value=float(kwargs["valor_estimado"]) if kwargs.get("valor_estimado") is not None else None,
                next_action=str(kwargs.get("proxima_accion") or ""),
                next_action_at=kwargs.get("fecha_proxima_accion") or None,
            )
            await asyncio.to_thread(self._store.save, lead)
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(success=False, error=f"Lead inválido: {exc}")
        return ToolResult(success=True, output=f"Lead [{lead.lead_id}] registrado en etapa {lead.stage.value}. No se envió ningún mensaje.")


class ListLeadsTool(Tool):
    name = "listar_leads"
    description = "Lista el pipeline CRM local y sus próximas acciones; no realiza contacto externo."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"etapa": {"type": "string"}, "id_oportunidad": {"type": "string"}, "limite": {"type": "integer"}}}

    def __init__(self, store: CRMStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            rows = await asyncio.to_thread(
                self._store.list, stage=kwargs.get("etapa"), opportunity_id=kwargs.get("id_oportunidad"),
                limit=max(1, min(int(kwargs.get("limite") or 20), 100)),
            )
        except ValueError as exc:
            return ToolResult(success=False, error=f"Etapa inválida: {exc}")
        if not rows:
            return ToolResult(success=True, output="No hay leads registrados.")
        return ToolResult(success=True, output="\n".join(
            f"- [{lead.lead_id}] {lead.organization} — {lead.stage.value}; próxima acción: {lead.next_action or 'sin definir'}"
            for lead in rows
        ))


class MoveLeadTool(Tool):
    name = "actualizar_lead"
    description = "Actualiza etapa, nota o próxima acción de un lead local; no envía comunicaciones."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {"id": {"type": "string"}, "etapa": {"type": "string"}, "nota": {"type": "string"}, "proxima_accion": {"type": "string"}, "fecha_proxima_accion": {"type": "string"}},
        "required": ["id"],
    }

    def __init__(self, store: CRMStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            lead_id = str(kwargs["id"])
            if not any(kwargs.get(key) is not None for key in ("etapa", "nota", "proxima_accion")):
                raise ValueError("Indica al menos etapa, nota o próxima acción.")
            lead = None
            if kwargs.get("etapa") is not None:
                lead = await asyncio.to_thread(self._store.move_stage, lead_id, LeadStage(str(kwargs["etapa"])))
            if kwargs.get("proxima_accion") is not None:
                lead = await asyncio.to_thread(self._store.set_next_action, lead_id, str(kwargs["proxima_accion"]), due_at=kwargs.get("fecha_proxima_accion") or None)
            if kwargs.get("nota"):
                await asyncio.to_thread(self._store.add_note, lead_id, str(kwargs["nota"]))
            lead = lead or await asyncio.to_thread(self._store.get, lead_id)
            if lead is None:
                raise KeyError(f"No existe el lead {lead_id}.")
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(success=False, error=f"No se pudo actualizar el lead: {exc}")
        return ToolResult(success=True, output=f"Lead [{lead.lead_id}] actualizado: etapa={lead.stage.value}; próxima acción={lead.next_action or 'sin definir'}. No se envió ningún mensaje.")


class RecordFinanceTool(Tool):
    name = "registrar_movimiento_financiero"
    description = "Registra un ingreso o gasto declarado manualmente; no confirma pagos, cobros ni saldos bancarios."
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {"tipo": {"type": "string"}, "monto": {"type": "number"}, "descripcion": {"type": "string"}, "categoria": {"type": "string"}, "moneda": {"type": "string"}, "id_oportunidad": {"type": "string"}, "fecha": {"type": "string"}}, "required": ["tipo", "monto", "descripcion"]}

    def __init__(self, store: FinanceStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            entry = FinancialEntry(
                entry_type=EntryType(str(kwargs["tipo"])), amount=float(kwargs["monto"]), description=str(kwargs["descripcion"]),
                category=str(kwargs.get("categoria") or "operating"), currency=str(kwargs.get("moneda") or "COP"),
                opportunity_id=kwargs.get("id_oportunidad") or None, occurred_at=str(kwargs.get("fecha") or utc_now()),
            )
            await asyncio.to_thread(self._store.record, entry)
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(success=False, error=f"Registro financiero inválido: {exc}")
        return ToolResult(success=True, output=f"Movimiento manual [{entry.entry_id}] registrado: {entry.entry_type.value} {entry.amount:.2f} {entry.currency.upper()}. No se verificó ninguna transacción externa.")


class FinancialSummaryTool(Tool):
    name = "resumen_financiero"
    description = "Calcula ingresos, gastos y ROI solo a partir de movimientos manuales registrados."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"moneda": {"type": "string"}, "id_oportunidad": {"type": "string"}}}

    def __init__(self, store: FinanceStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        summary = await asyncio.to_thread(self._store.summary, currency=str(kwargs.get("moneda") or "COP"), opportunity_id=kwargs.get("id_oportunidad") or None)
        roi = f"{summary.roi_percent:.2f}%" if summary.roi_percent is not None else "no calculable (sin gastos)"
        return ToolResult(success=True, output=(
            f"{summary.currency}: ingresos={summary.revenue:.2f}; gastos={summary.expenses:.2f}; "
            f"costos directos={summary.direct_costs:.2f}; utilidad bruta={summary.gross_profit:.2f}; "
            f"utilidad neta={summary.net_profit:.2f}; ROI={roi}; registros={summary.entry_count}. {summary.disclaimer}"
        ))


class RegisterExperimentTool(Tool):
    name = "registrar_experimento"
    description = "Registra una hipótesis y experimento de negocio; no publica, contacta ni gasta recursos."
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {"hipotesis": {"type": "string"}, "resultado_esperado": {"type": "string"}, "acciones": {"type": "array"}, "id_oportunidad": {"type": "string"}, "inversion_estimada": {"type": "number"}, "moneda": {"type": "string"}}, "required": ["hipotesis", "resultado_esperado", "acciones"]}

    def __init__(self, store: ExperimentStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            raw_actions = kwargs["acciones"]
            if not isinstance(raw_actions, list):
                raise ValueError("acciones debe ser una lista.")
            actions = tuple(
                str(action.get("accion") or action.get("action") or "") if isinstance(action, dict) else str(action)
                for action in raw_actions
            )
            external_markers = ("contact", "prospect", "cliente", "piloto", "public", "capacita", "taller")
            if any(marker in action.casefold() for action in actions for marker in external_markers):
                raise ValueError(
                    "El experimento solo puede registrar acciones internas. Contacto, piloto, publicación o capacitación "
                    "externa deben quedar en el plan y requerir aprobación humana."
                )
            experiment = BusinessExperiment(
                hypothesis=str(kwargs["hipotesis"]), expected_result=str(kwargs["resultado_esperado"]),
                actions=actions, opportunity_id=kwargs.get("id_oportunidad") or None,
                investment_estimate=float(kwargs.get("inversion_estimada") or 0), currency=str(kwargs.get("moneda") or "COP"),
            )
            await asyncio.to_thread(self._store.save, experiment)
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(success=False, error=f"Experimento inválido: {exc}")
        return ToolResult(success=True, output=f"Experimento [{experiment.experiment_id}] registrado como hypothesis/estimate. No se ejecutó ninguna acción externa.")


class EvaluateExperimentTool(Tool):
    name = "evaluar_experimento"
    description = "Guarda resultados observados y métricas declaradas de un experimento; no valida transacciones externas."
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {"id": {"type": "string"}, "resultado_observado": {"type": "string"}, "ingreso_declarado": {"type": "number"}, "costo_declarado": {"type": "number"}, "lecciones": {"type": "string"}, "estado": {"type": "string"}}, "required": ["id", "resultado_observado", "ingreso_declarado", "costo_declarado", "lecciones"]}

    def __init__(self, store: ExperimentStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            experiment = await asyncio.to_thread(
                self._store.evaluate, str(kwargs["id"]), actual_result=str(kwargs["resultado_observado"]),
                declared_revenue=float(kwargs["ingreso_declarado"]), declared_cost=float(kwargs["costo_declarado"]),
                lessons=str(kwargs["lecciones"]), status=ExperimentStatus(str(kwargs.get("estado") or "completed")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(success=False, error=f"No se pudo evaluar el experimento: {exc}")
        roi = f"{experiment.roi_percent:.2f}%" if experiment.roi_percent is not None else "no calculable"
        return ToolResult(success=True, output=f"Experimento [{experiment.experiment_id}] evaluado: profit declarado={experiment.declared_profit:.2f} {experiment.currency}; ROI={roi}. Los resultados financieros siguen siendo declarados, no verificados por JARVIS.")


class ListExperimentsTool(Tool):
    name = "listar_experimentos"
    description = "Lista experimentos de negocio, hipótesis y resultados declarados."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"estado": {"type": "string"}, "limite": {"type": "integer"}}}

    def __init__(self, store: ExperimentStore) -> None:
        self._store = store

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            rows = await asyncio.to_thread(self._store.list, status=kwargs.get("estado"), limit=max(1, min(int(kwargs.get("limite") or 20), 100)))
        except ValueError as exc:
            return ToolResult(success=False, error=f"Estado inválido: {exc}")
        if not rows:
            return ToolResult(success=True, output="No hay experimentos registrados.")
        return ToolResult(success=True, output="\n".join(
            f"- [{item.experiment_id}] {item.status.value}: {item.hypothesis} — profit declarado={item.declared_profit:.2f} {item.currency.upper()}"
            for item in rows
        ))


class BusinessStatusTool(Tool):
    """Consulta el estado persistido de una oportunidad y sus artefactos."""

    name = "consultar_oportunidad_negocio"
    description = "Consulta una oportunidad registrada, sus planes y experimentos desde la base de negocio; no usa memoria del vault ni inventa datos."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"id": {"type": "string"}, "titulo": {"type": "string"}}, "required": []}

    def __init__(self, opportunities: OpportunityStore, plans: BusinessPlanStore, experiments: ExperimentStore) -> None:
        self._opportunities, self._plans, self._experiments = opportunities, plans, experiments

    async def execute(self, **kwargs: Any) -> ToolResult:
        opportunity = None
        if kwargs.get("id"):
            opportunity = await asyncio.to_thread(self._opportunities.get, str(kwargs["id"]))
        elif kwargs.get("titulo"):
            title = str(kwargs["titulo"]).casefold().strip()
            rows = await asyncio.to_thread(self._opportunities.list, limit=200)
            opportunity = next((row for row in rows if row.title.casefold() == title), None)
            if opportunity is None:
                opportunity = next((row for row in rows if title in row.title.casefold()), None)
        else:
            return ToolResult(success=False, error="Indica id o titulo de la oportunidad.")
        if opportunity is None:
            return ToolResult(success=False, error="No existe esa oportunidad en la base de negocio.")
        plans = await asyncio.to_thread(self._plans.list_for_opportunity, opportunity.opportunity_id)
        experiments = await asyncio.to_thread(self._experiments.list, opportunity_id=opportunity.opportunity_id)
        lines = [
            f"Oportunidad [{opportunity.opportunity_id}]: {opportunity.title}",
            f"Estado={opportunity.status.value}; score={opportunity.score}; confianza={opportunity.confidence}; evidencia={len(opportunity.evidence)}.",
        ]
        for plan in plans:
            lines.append(f"\nPlan [{plan.plan_id}] {plan.status.value}: {plan.estimated_hours}h, US${plan.estimated_cost_usd} estimados.")
            lines.extend(f"- {task.task_id}: {task.title} [{task.status.value}] depende de {', '.join(task.depends_on) or 'nada'}" for task in plan.tasks)
            lines.extend(f"Gate {gate.kind.value}: {'aprobado' if gate.approved else 'pendiente'} — {gate.reason}" for gate in plan.approval_gates)
        if not plans:
            lines.append("No hay planes guardados para esta oportunidad.")
        for experiment in experiments:
            lines.append(f"\nExperimento [{experiment.experiment_id}] {experiment.status.value}: hipótesis={experiment.hypothesis}; resultado esperado={experiment.expected_result}; acciones={'; '.join(experiment.actions)}; resultado real={experiment.actual_result or 'sin registrar'}; lecciones={experiment.lessons or 'sin registrar'}.")
        if not experiments:
            lines.append("No hay experimentos guardados vinculados a esta oportunidad.")
        return ToolResult(success=True, output="\n".join(lines))


def build_business_tools(database_path) -> tuple[Tool, ...]:
    from app.tools.freelance import FreelanceResearchTool, RecallFreelanceResearchTool
    store = OpportunityStore(database_path)
    plans = BusinessPlanStore(database_path)
    crm = CRMStore(database_path)
    finance = FinanceStore(database_path)
    experiments = ExperimentStore(database_path)
    return (
        RegisterOpportunityTool(store), ListOpportunitiesTool(store), ScoreOpportunityTool(store),
        BusinessResearchTool(store), ValidateOpportunityTool(store), PlanOpportunityTool(store, plans),
        RegisterLeadTool(crm), ListLeadsTool(crm), MoveLeadTool(crm),
        RecordFinanceTool(finance), FinancialSummaryTool(finance),
        RegisterExperimentTool(experiments), EvaluateExperimentTool(experiments), ListExperimentsTool(experiments),
        BusinessStatusTool(store, plans, experiments),
        FreelanceResearchTool(store), RecallFreelanceResearchTool(store),
    )
