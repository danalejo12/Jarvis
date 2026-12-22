"""CLI fixtures are simulated; process lifecycle tests run Python, not a model."""
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from . import cli_runtime as runtime


@override_settings(CLI_ENABLED=True, CLI_TIMEOUT_SECONDS=10, OPENCODE_MODEL="openai/test-model")
class CliRuntimeTests(SimpleTestCase):
    def test_environment_does_not_pass_api_credentials_or_provider_overrides(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "never-forward", "ANTHROPIC_API_KEY": "never-forward", "ANTHROPIC_AUTH_TOKEN": "never-forward", "CODEX_API_KEY": "never-forward", "CODEX_ACCESS_TOKEN": "never-forward", "CLAUDE_CODE_OAUTH_TOKEN": "never-forward", "OPENAI_BASE_URL": "https://example.invalid", "CLAUDE_CODE_USE_BEDROCK": "1"}):
            env = runtime._child_environment()
        self.assertNotIn("never-forward", env.values())
        self.assertNotIn("OPENAI_BASE_URL", env)
        self.assertNotIn("CLAUDE_CODE_USE_BEDROCK", env)

    def test_native_subscription_auth_only(self):
        self.assertTrue(runtime._auth_result("codex", 0, "Logged in using ChatGPT", "")[0])
        self.assertFalse(runtime._auth_result("codex", 0, "Logged in using an API key", "")[0])
        self.assertTrue(runtime._auth_result("claude", 0, json.dumps({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro"}), "")[0])
        self.assertFalse(runtime._auth_result("claude", 0, json.dumps({"loggedIn": True, "authMethod": "api_key"}), "")[0])
        self.assertFalse(runtime._auth_result("opencode", 0, "Anthropic oauth", "")[0])
        self.assertTrue(runtime._auth_result("opencode", 0, "OpenAI oauth", "")[0])

    def test_codex_requires_completion_and_reports_actual_usage(self):
        text = '\n'.join(json.dumps(v) for v in [
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Respuesta verificada"}},
            {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 4}},
        ])
        self.assertEqual(runtime._parse_result("codex", 0, text, ""), ("Respuesta verificada", 10, 4))
        with self.assertRaises(runtime.CliError):
            runtime._parse_result("codex", 0, json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "incompleta"}}), "")

    def test_claude_subscription_cost_is_not_interpreted_as_actual_charge(self):
        result = {"type": "result", "subtype": "success", "is_error": False, "result": "Propuesta", "total_cost_usd": 0.5, "usage": {"input_tokens": 5, "cache_read_input_tokens": 10, "output_tokens": 2}}
        self.assertEqual(runtime._parse_result("claude", 0, json.dumps(result), ""), ("Propuesta", 15, 2))

    def test_opencode_finished_step_and_unknown_usage(self):
        result = '\n'.join(json.dumps(v) for v in [
            {"type": "text", "part": {"text": "Plan"}},
            {"type": "step_finish", "part": {"reason": "stop"}},
        ])
        self.assertEqual(runtime._parse_result("opencode", 0, result, ""), ("Plan", None, None))

    def test_errors_are_sanitized_and_never_success_on_nonzero_exit(self):
        for name in ("codex", "claude", "opencode"):
            with self.assertRaises(runtime.CliError) as caught:
                runtime._parse_result(name, 1, "quota exceeded; secret-never-display", "private-email@example.com")
            self.assertNotIn("secret-never-display", str(caught.exception))
            self.assertNotIn("private-email", str(caught.exception))

    def test_cli_command_is_fixed_and_prompt_is_not_an_argument(self):
        with tempfile.TemporaryDirectory() as directory:
            for engine in ("codex", "claude", "opencode"):
                args, env = runtime._command(engine, sys.executable, "openai/test-model" if engine == "opencode" else "", Path(directory))
                self.assertIsInstance(args, list)
                self.assertNotIn("danger-full-access", args)
                self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", args)
                self.assertNotIn("--dangerously-skip-permissions", args)
                self.assertNotIn("--auto", args)
                if engine == "codex":
                    self.assertIn("--ignore-user-config", args)
                    self.assertIn("read-only", args)
                if engine == "claude":
                    self.assertIn("--restricted", args)
                    self.assertNotIn("--bare", args)
                if engine == "opencode":
                    self.assertEqual(json.loads(env["OPENCODE_CONFIG_CONTENT"])["permission"], "deny")

    def test_model_cannot_inject_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(runtime.CliError):
                runtime._command("codex", sys.executable, "--dangerously-bypass-approvals-and-sandbox", Path(directory))

    def test_consultation_directory_does_not_inherit_repository_configuration(self):
        repository = Path(__file__).resolve().parents[3]
        with runtime._session_directory() as directory:
            self.assertFalse(Path(directory).resolve().is_relative_to(repository))

    def test_real_child_process_stdin_and_output(self):
        with tempfile.TemporaryDirectory() as directory:
            code, out, err = runtime._invoke([sys.executable, "-c", "import sys; print(sys.stdin.read())"], "Prueba local", Path(directory), runtime._child_environment(), 5)
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), "Prueba local")

    def test_opencode_auth_is_bound_to_selected_provider(self):
        auth = "OpenAI api\nGitHub Copilot oauth"
        self.assertEqual(runtime._oauth_providers(auth, ""), ["github-copilot"])
        with patch.object(runtime, "engine_status", return_value={"available": True, "subscription_providers": ["github-copilot"]}), patch.object(runtime, "detect_executable", return_value=sys.executable), patch.object(runtime, "_invoke") as invoke:
            with self.assertRaises(runtime.CliError):
                runtime.run_cli("opencode", [{"role": "user", "content": "hola"}], "openai/test-model")
            invoke.assert_not_called()

    def test_real_child_cancel_timeout_and_output_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            command = [sys.executable, "-c", "import time; time.sleep(5)"]
            with self.assertRaises(runtime.CliError):
                runtime._invoke(command, "", Path(directory), runtime._child_environment(), 5, lambda: True)
            with self.assertRaises(runtime.CliError):
                runtime._invoke(command, "", Path(directory), runtime._child_environment(), 0.05)
            with patch.object(runtime, "MAX_OUTPUT_BYTES", 1024):
                with self.assertRaises(runtime.CliError):
                    runtime._invoke([sys.executable, "-c", "print('x'*3000)"], "", Path(directory), runtime._child_environment(), 5)

    @override_settings(CLI_ENABLED=False)
    def test_disabled_cli_never_starts_process(self):
        with patch.object(runtime, "_invoke") as invoke:
            self.assertFalse(runtime.engine_status("codex", refresh=True)["available"])
            with self.assertRaises(runtime.CliError):
                runtime.run_cli("codex", [{"role": "user", "content": "hola"}])
            invoke.assert_not_called()
