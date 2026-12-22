"""Subscription integration contracts. Every native inference is mocked."""
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import Agent, Conversation, Execution, Message, Project
from .services import call_provider, enqueue, run_one


@override_settings(LLM_ENGINE="codex", LLM_ALLOW_API=False, CLI_ENABLED=True,
                   CLI_RESERVE_TOKENS=8192, LLM_API_KEY="", LLM_MODEL="",
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SubscriptionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user("subscriber", password="test-password")
        self.agent = Agent.objects.create(owner=self.user, name="Atlas", role="CEO", department="Dirección")
        self.conversation = Conversation.objects.create(owner=self.user, agent=self.agent)
        self.client = APIClient()
        self.client.force_login(self.user)

    def test_agent_allows_engine_and_native_default_model(self):
        response = self.client.patch(f"/api/agents/{self.agent.id}/", {"engine": "claude", "model": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["engine"], "claude")
        self.assertEqual(response.data["model"], "")
        self.assertEqual(self.client.patch(f"/api/agents/{self.agent.id}/", {"engine": "unknown"}).status_code, 400)

    def test_legacy_execution_engine_default(self):
        execution = Execution.objects.create(owner=self.user, agent=self.agent, conversation=self.conversation, model="old-model")
        self.assertEqual(execution.engine, "api")

    @override_settings(CLI_ENABLED=False)
    @patch("api.cli_runtime.engine_status")
    def test_cli_disabled_is_rejected_without_auth_probe(self, status):
        response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 503)
        status.assert_not_called()

    @override_settings(LLM_ENGINE="unknown")
    def test_unknown_default_engine_never_falls_back(self):
        with patch("api.services.httpx.Client") as http, patch("api.cli_runtime.run_cli") as run:
            response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 503)
        http.assert_not_called()
        run.assert_not_called()

    @patch("api.cli_runtime.engine_status", return_value={"available": True})
    def test_explicit_engine_and_model_override_default(self, status):
        self.agent.engine, self.agent.model = "claude", "sonnet"
        self.agent.save()
        _, execution = enqueue(self.conversation, "Hola")
        self.assertEqual((execution.engine, execution.model), ("claude", "sonnet"))
        status.assert_called_with("claude")

    @patch("api.cli_runtime.engine_status", return_value={"available": True, "subscription_providers": ["openai"]})
    def test_opencode_requires_supported_provider_and_pins_default_model(self, status):
        self.agent.engine = "opencode"
        self.agent.save()
        for model in ("", "anthropic/claude-sonnet", "openai/"):
            with override_settings(OPENCODE_MODEL=model):
                response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
            self.assertEqual(response.status_code, 503)
        with override_settings(OPENCODE_MODEL="openai/gpt-subscription"):
            _, execution = enqueue(self.conversation, "Hola")
        self.assertEqual((execution.engine, execution.model), ("opencode", "openai/gpt-subscription"))

    @patch("api.cli_runtime.engine_status", return_value={"available": True, "subscription_providers": ["github-copilot"]})
    def test_opencode_copilot_oauth_does_not_authorize_openai_api_model(self, status):
        self.agent.engine, self.agent.model = "opencode", "openai/gpt-subscription"
        self.agent.save()
        with patch("api.cli_runtime.run_cli") as run, patch("api.services.httpx.Client") as http:
            response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("OAuth", str(response.data))
        self.assertFalse(Execution.objects.exists())
        self.assertFalse(Message.objects.exists())
        run.assert_not_called()
        http.assert_not_called()

    @patch("api.cli_runtime.engine_status", return_value={"available": True, "subscription_providers": ["github-copilot"]})
    def test_opencode_copilot_model_requires_its_matching_oauth(self, status):
        self.agent.engine, self.agent.model = "opencode", "github-copilot/gpt-subscription"
        self.agent.save()
        _, execution = enqueue(self.conversation, "Hola")
        self.assertEqual((execution.engine, execution.model), ("opencode", "github-copilot/gpt-subscription"))

    @patch("api.cli_runtime.engine_status", return_value={"available": True})
    def test_opencode_missing_subscription_provider_metadata_fails_closed(self, status):
        self.agent.engine, self.agent.model = "opencode", "openai/gpt-subscription"
        self.agent.save()
        response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(Execution.objects.exists())

    @patch("api.cli_runtime.engine_status", return_value={"available": True})
    def test_unknown_usage_stays_null_and_reserve_remains_conservative(self, status):
        _, execution = enqueue(self.conversation, "Hola")
        with patch("api.cli_runtime.run_cli", return_value=("Respuesta sin medición", None, None)):
            run_one()
        execution.refresh_from_db()
        self.conversation.refresh_from_db()
        self.assertEqual(execution.status, "COMPLETED")
        self.assertIsNone(execution.input_tokens)
        self.assertIsNone(execution.output_tokens)
        self.assertEqual(self.conversation.charged_tokens, execution.reserved_tokens)
        self.assertEqual(self.conversation.reserved_tokens, 0)

    @patch("api.cli_runtime.engine_status", return_value={"available": True})
    def test_subscription_enqueues_without_api_key_or_model_and_pins_selection(self, status):
        _, execution = enqueue(self.conversation, "Analiza la idea")
        self.assertEqual((execution.engine, execution.model), ("codex", ""))
        self.assertEqual(execution.max_output_tokens, 0)
        self.assertGreaterEqual(execution.reserved_tokens, 8192)
        self.agent.engine, self.agent.model = "claude", "another-model"
        self.agent.save()
        with override_settings(LLM_ENGINE="claude"), patch("api.cli_runtime.run_cli", return_value=("Respuesta", 10, 20)) as run, patch("api.services.httpx.Client") as http:
            run_one()
        self.assertEqual(run.call_args.args[:3], ("codex", execution.prompt, ""))
        http.assert_not_called()
        execution.refresh_from_db()
        self.assertEqual((execution.status, execution.engine), ("COMPLETED", "codex"))
        self.assertEqual(self.client.get("/api/executions/").data[0]["engine"], "codex")
        self.assertEqual(self.client.get("/api/executions/").data[0]["model"], "")

    @patch("api.cli_runtime.engine_status", return_value={"available": False, "detail": "Inicia sesión con codex login."})
    def test_unavailable_auth_does_not_enqueue_or_fall_back(self, status):
        with patch("api.services.httpx.Client") as http:
            response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("codex login", str(response.data))
        self.assertFalse(Message.objects.exists())
        self.assertFalse(Execution.objects.exists())
        http.assert_not_called()

    @patch("api.cli_runtime.engine_status", return_value={"available": True})
    def test_cancel_callback_reads_persisted_state(self, status):
        _, execution = enqueue(self.conversation, "Hola")
        def invoke(engine, prompt, model, cancelled):
            self.assertFalse(cancelled())
            self.client.post(f"/api/executions/{execution.id}/cancel/")
            self.assertTrue(cancelled())
            return "Respuesta tardía", 5, 7
        with patch("api.cli_runtime.run_cli", side_effect=invoke):
            run_one()
        execution.refresh_from_db()
        self.assertEqual(execution.status, "CANCELLED")
        self.assertFalse(Message.objects.filter(role="assistant").exists())
        self.assertEqual((execution.input_tokens, execution.output_tokens), (5, 7))

    @patch("api.cli_runtime.engine_status", return_value={"available": True})
    def test_cli_error_is_safe_specific_and_never_retried(self, status):
        from .cli_runtime import CliError
        _, execution = enqueue(self.conversation, "Hola")
        with patch("api.cli_runtime.run_cli", side_effect=CliError("Codex: sesión vencida; ejecuta codex login.")) as run:
            self.assertTrue(run_one())
            self.assertFalse(run_one())
        execution.refresh_from_db()
        self.assertEqual(execution.status, "FAILED")
        self.assertIn("sesión vencida", execution.error)
        self.assertFalse(Message.objects.filter(role="assistant").exists())
        run.assert_called_once()

    @override_settings(LLM_API_KEY="configured-key", LLM_MODEL="configured-model")
    def test_api_requires_explicit_opt_in_even_when_key_exists(self):
        self.agent.engine = "api"
        self.agent.save()
        with patch("api.services.httpx.Client") as http:
            response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
            legacy = Execution.objects.create(owner=self.user, agent=self.agent, conversation=self.conversation, model="old-model")
            from .services import ProviderUnavailable
            with self.assertRaises(ProviderUnavailable):
                call_provider(legacy)
        self.assertEqual(response.status_code, 503)
        self.assertFalse(Message.objects.exists())
        http.assert_not_called()

    @patch("api.cli_runtime.engine_status", return_value={"available": True})
    def test_cli_budget_reservation_is_not_a_fake_enforced_output_limit(self, status):
        project = Project.objects.create(owner=self.user, name="Small", budget_tokens=8192)
        self.conversation.project = project
        self.conversation.save()
        response = self.client.post(f"/api/conversations/{self.conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Execution.objects.exists())
        project.budget_tokens = 20000
        project.save()
        _, execution = enqueue(self.conversation, "Hola")
        with patch("api.cli_runtime.run_cli", return_value=("Uso medido", 100, 12000)):
            run_one()
        project.refresh_from_db()
        self.assertEqual(project.charged_tokens, 12100)
        self.assertEqual(project.reserved_tokens, 0)

    @patch("api.cli_runtime.list_engines", return_value=[{"id": "codex", "name": "Codex", "available": True, "authenticated": True, "installed": True, "detail": "Sesión detectada", "auth_mode": "subscription", "login_command": "codex login"}])
    def test_engines_endpoint_refresh_and_integrations(self, engines):
        response = self.client.get("/api/engines/?refresh=1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["default_engine"], "codex")
        self.assertFalse(response.data["api_allowed"])
        engines.assert_called_with(refresh=True)
        integrations = self.client.get("/api/integrations/").data
        self.assertTrue(next(i for i in integrations if i["id"] == "codex")["connected"])
        self.assertFalse(next(i for i in integrations if i["id"] == "llm")["connected"])
        self.client.logout()
        self.assertEqual(self.client.get("/api/engines/").status_code, 403)

    def test_settings_default_subscription_and_lease(self):
        import config.settings as defaults
        self.assertEqual(defaults.LLM_ENGINE, "codex")
        self.assertFalse(defaults.LLM_ALLOW_API)
        self.assertGreaterEqual(settings.LLM_LEASE_SECONDS, settings.CLI_TIMEOUT_SECONDS + 30)
