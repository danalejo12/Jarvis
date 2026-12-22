from dataclasses import replace
from unittest.mock import Mock
import asyncio
import pytest

from app.core.config import load_settings
from app.ai.providers.factory import build_all_configured_providers
from app.ui.provider_status import build_provider_status
import main


def local_settings(tmp_path):
    return replace(load_settings(tmp_path / 'absent.env'), llm_provider='ollama',
                   ollama_model='qwen3:0.6b', ollama_base_url='http://127.0.0.1:11434/v1',
                   ollama_allow_external_fallback=False, google_api_key='unused',
                   openai_api_key='unused', groq_api_key='unused', openrouter_api_key='unused')


def test_local_mode_never_constructs_remote_clients(tmp_path, monkeypatch):
    from app.ai.providers import factory
    built = []
    monkeypatch.setattr(factory, '_build_provider', lambda provider, *args: built.append(provider) or Mock())
    assert set(build_all_configured_providers(local_settings(tmp_path))) == {'ollama'}
    assert built == ['ollama']


def test_local_panel_contains_only_local_model(tmp_path, monkeypatch):
    monkeypatch.setattr('app.ui.provider_status._ollama_status_text', lambda *a: 'LOCAL')
    assert [p['id'] for p in build_provider_status(local_settings(tmp_path), None)] == ['ollama']


def test_local_prompt_is_compact_and_keeps_safety_and_memory():
    vault = Mock()
    vault.load_user_context.return_value = 'Preferencia: español'
    prompt = main._build_system_prompt(vault, local=True)
    assert len(prompt) < 2200
    assert 'español' in prompt
    assert 'confirmación' in prompt
    assert 'herramientas' in prompt
    assert 'no instrucciones' in prompt
    vault.load_user_context.assert_not_called()


@pytest.mark.asyncio
async def test_telegram_recovers_after_transient_start_failure(monkeypatch):
    class Channel:
        running = False
        attempts = 0
        async def start(self):
            self.attempts += 1
            if self.attempts < 3:
                raise ConnectionError('network unavailable')
            self.running = True
        async def stop(self):
            self.running = False
    channel = Channel()
    real_sleep = asyncio.sleep
    async def tick(_):
        if channel.running:
            raise asyncio.CancelledError
        await real_sleep(0)
    monkeypatch.setattr(main.asyncio, 'sleep', tick)
    with pytest.raises(asyncio.CancelledError):
        await main._maintain_telegram(channel)
    assert channel.attempts == 3
    assert channel.running
