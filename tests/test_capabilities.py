from __future__ import annotations

from app.ai.routing.capabilities import CAPABILITY_REGISTRY, get_capability


def test_get_capability_returns_registered_provider():
    capability = get_capability("google")
    assert capability is not None
    assert capability.provider == "google"


def test_get_capability_returns_none_for_unknown_provider():
    assert get_capability("no-existe") is None


def test_registry_has_no_fabricated_context_windows():
    # No se inventan límites: si no se confirmó, queda en None, no en un
    # número adivinado.
    for capability in CAPABILITY_REGISTRY.values():
        if capability.context_window is not None:
            assert capability.notes, f"{capability.provider} tiene context_window pero sin nota de dónde salió"


def test_anthropic_is_marked_as_paid():
    assert CAPABILITY_REGISTRY["anthropic"].cost_status == "paid"


def test_openai_is_marked_as_paid():
    assert CAPABILITY_REGISTRY["openai"].cost_status == "paid"


def test_nvidia_cost_status_is_unknown_not_free():
    # Acceso gratis sin tarjeta confirmado, pero límites exactos no
    # publicados oficialmente — se trata como "unknown", no como "free".
    assert CAPABILITY_REGISTRY["nvidia"].cost_status == "unknown"


def test_google_groq_openrouter_are_marked_free():
    assert CAPABILITY_REGISTRY["google"].cost_status == "free"
    assert CAPABILITY_REGISTRY["groq"].cost_status == "free"
    assert CAPABILITY_REGISTRY["openrouter"].cost_status == "free"


def test_every_registered_capability_has_supporting_notes():
    for capability in CAPABILITY_REGISTRY.values():
        assert capability.notes.strip(), f"{capability.provider} no documenta de dónde sale su capacidad"
