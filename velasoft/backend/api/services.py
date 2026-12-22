"""Persistent consultation queue. No tool execution or automatic network retries."""
from urllib.parse import urlsplit
import time

import httpx
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .models import AuditEvent, Conversation, Execution, Message, Project
from . import cli_runtime


class ProviderUnavailable(APIException):
    status_code = 503
    default_detail = "Motor de IA no disponible. Revisa las sesiones locales en Integraciones."


class Conflict(APIException):
    status_code = 409
    default_detail = "Esta conversación ya tiene una ejecución pendiente."


def audit(owner, action, detail):
    AuditEvent.objects.create(owner=owner, action=action, detail=detail[:1000])


def system_prompt(agent):
    return (
        f"Eres {agent.name}, {agent.role}, del departamento {agent.department}. "
        f"Tu personalidad profesional: {agent.personality}. "
        "Trabajas para VelaSoft y respondes en español al propietario. "
        "En esta fase solo puedes consultar y proponer contenido en esta conversación. "
        "No tienes herramientas, acceso a archivos, navegador, correo ni integraciones. "
        "Nunca afirmes haber ejecutado código, verificado archivos, desplegado, enviado mensajes, "
        "realizado ventas o cobrado ingresos. Distingue propuestas, hipótesis y datos verificados. "
        "No inventes evidencia; explica cómo el propietario puede verificar tus propuestas."
    )


@transaction.atomic
def enqueue(conversation, content):
    conversation = Conversation.objects.select_for_update(of=("self",)).select_related("agent", "owner").get(pk=conversation.pk)
    if conversation.executions.filter(status__in=["PENDING", "RUNNING"]).exists():
        raise Conflict()
    engine = settings.LLM_ENGINE if conversation.agent.engine == "default" else conversation.agent.engine
    model = conversation.agent.model
    if engine == "api":
        model = model or settings.LLM_MODEL
        require_api(model)
    elif engine in {"codex", "claude", "opencode"}:
        if not settings.CLI_ENABLED:
            raise ProviderUnavailable("La ejecución de CLI está desactivada en el servidor.")
        if engine == "opencode":
            model = model or settings.OPENCODE_MODEL
            provider, separator, model_name = model.partition("/")
            if provider not in {"openai", "github-copilot"} or not separator or not model_name:
                raise ProviderUnavailable("OpenCode requiere un modelo explícito openai/... o github-copilot/... y su sesión OAuth correspondiente.")
        status = cli_runtime.engine_status(engine)
        if not status["available"]:
            raise ProviderUnavailable(status.get("detail") or "Inicia sesión en el CLI seleccionado.")
        if engine == "opencode" and provider not in status.get("subscription_providers", []):
            raise ProviderUnavailable("OpenCode requiere una sesión OAuth de suscripción para el proveedor del modelo seleccionado.")
    else:
        raise ProviderUnavailable("Motor de IA desconocido. Selecciona Codex, Claude Code, OpenCode o API.")
    project = None
    if conversation.project_id:
        project = Project.objects.select_for_update().get(pk=conversation.project_id)
        if project.status != "ACTIVE":
            raise ValidationError("El proyecto está archivado.")
    history = list(conversation.messages.order_by("-created_at")[:40])
    history.reverse()
    prompt = [{"role": "system", "content": system_prompt(conversation.agent)}]
    if project:
        prompt.append({"role": "system", "content": f"Proyecto: {project.name}. Contexto aportado por el propietario: {project.description}"})
    prompt.extend({"role": m.role, "content": m.content} for m in history)
    prompt.append({"role": "user", "content": content})
    # UTF-8 bytes plus message overhead is a conservative input reservation,
    # deliberately not represented as measured provider token usage.
    input_reserve = sum(len(m["content"].encode("utf-8")) + 64 for m in prompt) + 128
    available = settings.LLM_CONVERSATION_BUDGET - conversation.charged_tokens - conversation.reserved_tokens
    if project:
        available = min(available, project.budget_tokens - project.charged_tokens - project.reserved_tokens)
    max_output = min(settings.LLM_MAX_OUTPUT_TOKENS, available - input_reserve) if engine == "api" else 0
    # Native CLIs do not expose a reliable hard output-token limit. Reserve
    # conservatively for accounting; provider quotas and overages still apply.
    reserve = input_reserve + (max_output if engine == "api" else settings.CLI_RESERVE_TOKENS)
    if reserve > available or (engine == "api" and max_output < 1):
        raise ValidationError("Presupuesto de tokens insuficiente para esta conversación y su contexto.")
    execution = Execution.objects.create(owner=conversation.owner, conversation=conversation, agent=conversation.agent, engine=engine, reserved_tokens=reserve, max_output_tokens=max_output, model=model, prompt=prompt)
    message = Message.objects.create(conversation=conversation, role="user", content=content, execution=execution)
    conversation.reserved_tokens += reserve
    conversation.save(update_fields=["reserved_tokens"])
    if project:
        project.reserved_tokens += reserve
        project.save(update_fields=["reserved_tokens"])
    reservation = "reserva contable conservadora" if engine != "api" else "reserva de presupuesto"
    audit(conversation.owner, "execution.queued", f"Consulta encolada para {conversation.agent.name} con {engine}; {reservation} de {reserve} tokens.")
    return message, execution


def require_api(model):
    if not settings.LLM_ALLOW_API:
        raise ProviderUnavailable("El modo API está desactivado. Requiere LLM_ALLOW_API=true; puede generar facturación independiente.")
    if not settings.LLM_API_KEY or not model:
        raise ProviderUnavailable("Proveedor API no configurado. Añade LLM_API_KEY y LLM_MODEL en el servidor.")


def call_provider(execution):
    if execution.engine in {"codex", "claude", "opencode"}:
        def cancelled():
            return not Execution.objects.filter(pk=execution.pk, status="RUNNING").exists()
        return cli_runtime.run_cli(execution.engine, execution.prompt, execution.model, cancelled=cancelled)
    if execution.engine != "api":
        raise ProviderUnavailable("Motor de ejecución desconocido; no se realiza una llamada alternativa.")
    require_api(execution.model)
    base = settings.LLM_BASE_URL
    url = urlsplit(base)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("El proveedor requiere HTTPS o un servidor local.")
    if url.username or url.password or url.query or url.fragment:
        raise ValueError("URL de proveedor no válida.")
    payload = {"model": execution.model, "messages": execution.prompt, "max_completion_tokens": execution.max_output_tokens}
    # No retries: a timeout or interrupted connection may already have billed tokens.
    deadline = time.monotonic() + settings.LLM_TIMEOUT_SECONDS
    with httpx.Client(timeout=httpx.Timeout(settings.LLM_TIMEOUT_SECONDS), follow_redirects=False, trust_env=False) as client:
        with client.stream("POST", base + "/chat/completions", headers={"Authorization": f"Bearer {settings.LLM_API_KEY}", "Content-Type": "application/json"}, json=payload) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                if time.monotonic() > deadline:
                    raise TimeoutError("Se superó el tiempo máximo de respuesta.")
                data.extend(chunk)
                if len(data) > 1024 * 1024:
                    raise ValueError("Respuesta de proveedor demasiado grande.")
    import json
    body = json.loads(data)
    content = body["choices"][0]["message"]["content"]
    if not isinstance(content, str) or not content.strip() or len(content) > 40000:
        raise ValueError("Respuesta de proveedor vacía o no válida.")
    usage = body.get("usage") or {}
    def token_count(key):
        value = usage.get(key)
        return value if type(value) is int and 0 <= value <= 1000000000 else None
    return content, token_count("prompt_tokens"), token_count("completion_tokens")


def settle(execution, charge, *, reconcile=False):
    """Called with the execution locked; each reservation is accounted once."""
    if execution.accounted and not reconcile:
        return
    release = 0 if execution.accounted else execution.reserved_tokens
    charge = charge - execution.reserved_tokens if execution.accounted else charge
    conversation = Conversation.objects.select_for_update().get(pk=execution.conversation_id)
    conversation.reserved_tokens = max(0, conversation.reserved_tokens - release)
    conversation.charged_tokens += charge
    conversation.save(update_fields=["reserved_tokens", "charged_tokens"])
    if conversation.project_id:
        project = Project.objects.select_for_update().get(pk=conversation.project_id)
        project.reserved_tokens = max(0, project.reserved_tokens - release)
        project.charged_tokens += charge
        project.save(update_fields=["reserved_tokens", "charged_tokens"])
    execution.accounted = True


@transaction.atomic
def cancel_execution(execution):
    execution = Execution.objects.select_for_update().get(pk=execution.pk)
    if execution.status in {"PENDING", "RUNNING"}:
        was_running = execution.status == "RUNNING"
        execution.status = "CANCELLED"
        execution.finished_at = timezone.now()
        execution.error = "Cancelada por el propietario. Una petición ya enviada puede generar consumo." if was_running else ""
        settle(execution, execution.reserved_tokens if was_running else 0)
        execution.save()
        audit(execution.owner, "execution.cancelled", "Consulta cancelada por el propietario.")
    return execution


@transaction.atomic
def recover_stale():
    cutoff = timezone.now() - timezone.timedelta(seconds=settings.LLM_LEASE_SECONDS)
    stale = Execution.objects.select_for_update().filter(status="RUNNING", started_at__lt=cutoff)
    count = 0
    for execution in stale:
        execution.status = "FAILED"
        execution.error = "Worker interrumpido: resultado del proveedor desconocido. No se reintenta para evitar cobros duplicados."
        execution.finished_at = timezone.now()
        settle(execution, execution.reserved_tokens)
        execution.save()
        audit(execution.owner, "execution.recovered", execution.error)
        count += 1
    return count


def run_one():
    recover_stale()
    with transaction.atomic():
        jobs = Execution.objects.filter(status="PENDING").order_by("created_at")
        if connection.features.has_select_for_update_skip_locked:
            jobs = jobs.select_for_update(skip_locked=True)
        else:
            jobs = jobs.select_for_update()
        execution = jobs.first()
        if execution is None:
            return False
        changed = Execution.objects.filter(pk=execution.pk, status="PENDING").update(status="RUNNING", started_at=timezone.now())
        if not changed:
            return False
        execution.refresh_from_db()
        audit(execution.owner, "execution.started", f"Consulta iniciada con {execution.agent.name}.")
    try:
        content, input_tokens, output_tokens = call_provider(execution)
        error = None
    except (cli_runtime.CliError, ProviderUnavailable) as exc:
        content, input_tokens, output_tokens = None, None, None
        # CliError is deliberately sanitized by the runtime, never raw stderr.
        error = str(exc)[:1000]
    except Exception:
        # Provider error bodies can contain credentials, private prompts or PII.
        content, input_tokens, output_tokens = None, None, None
        error = "Error del proveedor: no se obtuvo una respuesta verificable. El resultado y el consumo pueden ser desconocidos; no se reintenta automáticamente."
    with transaction.atomic():
        execution = Execution.objects.select_for_update().get(pk=execution.pk)
        if execution.status != "RUNNING":
            # Cancellation/recovery wins; never write a late assistant response.
            # Keep real metering if the in-flight provider request nevertheless
            # returns known usage, replacing its conservative unknown charge.
            if input_tokens is not None and output_tokens is not None and execution.input_tokens is None and execution.output_tokens is None:
                settle(execution, input_tokens + output_tokens, reconcile=True)
                execution.input_tokens = input_tokens
                execution.output_tokens = output_tokens
                execution.save(update_fields=["input_tokens", "output_tokens", "accounted"])
            return True
        execution.input_tokens = input_tokens
        execution.output_tokens = output_tokens
        execution.finished_at = timezone.now()
        if error:
            execution.status = "FAILED"
            execution.error = error
        else:
            execution.status = "COMPLETED"
            Message.objects.create(conversation=execution.conversation, role="assistant", content=content, execution=execution)
        known = input_tokens is not None and output_tokens is not None
        settle(execution, input_tokens + output_tokens if known else execution.reserved_tokens)
        execution.save()
        audit(execution.owner, "execution." + execution.status.lower(), "Consulta completada con respuesta del proveedor." if not error else error)
    return True
