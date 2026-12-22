from unittest.mock import patch
import json
import httpx
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import time

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Agent, AuditEvent, Conversation, Execution, Message, Project, Task
from .services import call_provider, enqueue, recover_stale, run_one


@override_settings(LLM_ENGINE="api", LLM_ALLOW_API=True, LLM_API_KEY="test-key", LLM_MODEL="test-model", LLM_MAX_OUTPUT_TOKENS=32, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ContractTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("owner", password="a-valid-password")
        self.other = get_user_model().objects.create_user("other", password="another-password")
        self.client = APIClient()
        self.client.force_login(self.user)
        self.agent = Agent.objects.create(owner=self.user, name="Atlas", role="CEO", department="Dirección")
        self.project = Project.objects.create(owner=self.user, name="Product", budget_tokens=10000)

    def task(self, **kwargs):
        values = dict(owner=self.user, project=self.project, agent=self.agent, title="Ship", acceptance_criteria="Review output")
        values.update(kwargs)
        return Task.objects.create(**values)

    def conversation(self):
        return Conversation.objects.create(owner=self.user, agent=self.agent, project=self.project)

    def enqueue(self, conversation=None):
        conversation = conversation or self.conversation()
        response = self.client.post(f"/api/conversations/{conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 202, response.data)
        return Execution.objects.get(pk=response.data["execution"]["id"])

    def test_authentication_and_csrf_login(self):
        client = APIClient(enforce_csrf_checks=True)
        self.assertEqual(client.get("/api/dashboard/").status_code, 403)
        rejected = client.post("/api/auth/login/", {"username": "owner", "password": "a-valid-password"})
        self.assertEqual(rejected.status_code, 403)
        self.assertIn("detail", rejected.json())
        csrf = client.get("/api/auth/csrf/").json()["csrfToken"]
        response = client.post("/api/auth/login/", {"username": "owner", "password": "a-valid-password"}, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/api/auth/me/").data["username"], "owner")
        self.assertEqual(client.post("/api/projects/", {"name": "No csrf"}).status_code, 403)
        csrf = client.get("/api/auth/csrf/").json()["csrfToken"]
        self.assertEqual(client.post("/api/auth/logout/", HTTP_X_CSRFTOKEN=csrf).status_code, 200)

    def test_ownership_isolation(self):
        task = self.task()
        conversation = self.conversation()
        execution = self.enqueue(conversation)
        self.client.force_login(self.other)
        for path in (f"projects/{self.project.id}/", f"tasks/{task.id}/", f"agents/{self.agent.id}/", f"conversations/{conversation.id}/messages/", f"executions/{execution.id}/cancel/"):
            method = self.client.get if "messages" in path or "projects" in path else self.client.post if "cancel" in path else self.client.patch
            self.assertEqual(method("/api/" + path, {}).status_code, 404, path)
        for resource in ("projects", "tasks", "conversations", "executions", "activity"):
            self.assertEqual(self.client.get(f"/api/{resource}/").data, [])
        response = self.client.post("/api/tasks/", {"project": str(self.project.id), "agent": str(self.agent.id), "title": "steal", "acceptance_criteria": "x"})
        self.assertEqual(response.status_code, 400)

    def test_project_task_validation_dependencies_and_evidence(self):
        response = self.client.post("/api/projects/", {"name": "New", "budget_tokens": 1000})
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Project.objects.filter(pk=response.data["id"]).exists())
        dependency = self.task()
        task = self.task()
        task.dependencies.add(dependency)
        url = f"/api/tasks/{task.id}/"
        self.assertEqual(self.client.patch(url, {"status": "READY"}).status_code, 400)
        dependency.status = "COMPLETED"
        dependency.evidence = "Reviewed report"
        dependency.save()
        for status in ("READY", "RUNNING", "REVIEW"):
            self.assertEqual(self.client.patch(url, {"status": status}).status_code, 200)
        self.assertEqual(self.client.patch(url, {"status": "COMPLETED"}).status_code, 400)
        self.assertEqual(self.client.patch(url, {"status": "COMPLETED", "evidence": "  "}).status_code, 400)
        self.assertEqual(self.client.patch(url, {"status": "COMPLETED", "evidence": "Verified acceptance criteria"}).status_code, 200)
        self.assertEqual(self.client.patch(url, {"status": "RUNNING"}).status_code, 400)
        self.assertTrue(AuditEvent.objects.filter(owner=self.user).exists())

    def test_create_task_invalid_dependency_and_priority(self):
        foreign = Project.objects.create(owner=self.other, name="Other")
        foreign_task = self.task(project=foreign, owner=self.other)
        payload = {"project": str(self.project.id), "agent": str(self.agent.id), "title": "Plan", "acceptance_criteria": "result", "dependencies": [str(foreign_task.id)]}
        self.assertEqual(self.client.post("/api/tasks/", payload, format="json").status_code, 400)
        payload["dependencies"] = []
        payload["priority"] = 9
        self.assertEqual(self.client.post("/api/tasks/", payload, format="json").status_code, 400)
        payload["priority"] = 1
        self.assertEqual(self.client.post("/api/tasks/", payload, format="json").status_code, 201)

    @override_settings(LLM_API_KEY="")
    def test_missing_provider_is_honest(self):
        conversation = self.conversation()
        response = self.client.post(f"/api/conversations/{conversation.id}/messages/", {"content": "Hola"})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(Message.objects.exists())
        self.assertFalse(Execution.objects.exists())
        self.assertFalse(self.client.get("/api/integrations/").data[0]["connected"])

    @patch("api.services.call_provider", return_value=("Respuesta real", 12, 8))
    def test_worker_persists_provider_reply_usage(self, provider):
        execution = self.enqueue()
        self.assertEqual(self.client.get("/api/agents/").data[0]["status"], "QUEUED")
        self.assertTrue(run_one())
        execution.refresh_from_db()
        self.assertEqual(execution.status, "COMPLETED")
        self.assertEqual((execution.input_tokens, execution.output_tokens), (12, 8))
        self.assertEqual(Message.objects.get(role="assistant").content, "Respuesta real")
        self.assertEqual(self.client.get("/api/dashboard/").data["tokens_used"], 20)
        self.project.refresh_from_db()
        self.assertEqual(self.project.reserved_tokens, 0)
        self.assertEqual(self.project.charged_tokens, 20)
        provider.assert_called_once()
        self.assertFalse(run_one())

    @patch("api.services.call_provider", side_effect=RuntimeError("network failed"))
    def test_provider_failure_no_fake_reply_or_retry(self, provider):
        execution = self.enqueue()
        run_one()
        execution.refresh_from_db()
        self.assertEqual(execution.status, "FAILED")
        self.assertIn("proveedor", execution.error)
        self.assertFalse(Message.objects.filter(role="assistant").exists())
        self.assertIsNone(execution.input_tokens)
        self.assertFalse(run_one())
        provider.assert_called_once()

    @patch("api.services.call_provider")
    def test_queued_cancel_prevents_provider(self, provider):
        execution = self.enqueue()
        response = self.client.post(f"/api/executions/{execution.id}/cancel/")
        self.assertEqual(response.data["status"], "CANCELLED")
        self.assertFalse(run_one())
        provider.assert_not_called()
        self.project.refresh_from_db()
        self.assertEqual(self.project.reserved_tokens, 0)

    def test_running_cancel_suppresses_reply(self):
        execution = self.enqueue()
        def reply(_execution):
            self.client.post(f"/api/executions/{execution.id}/cancel/")
            return "Must not appear", 3, 4
        with patch("api.services.call_provider", side_effect=reply):
            run_one()
        execution.refresh_from_db()
        self.assertEqual(execution.status, "CANCELLED")
        self.assertFalse(Message.objects.filter(role="assistant").exists())
        self.assertEqual((execution.input_tokens, execution.output_tokens), (3, 4))
        self.project.refresh_from_db()
        self.assertEqual(self.project.charged_tokens, 7)
        self.assertEqual(self.project.reserved_tokens, 0)

    def test_budget_and_concurrent_conversation_guard(self):
        conversation = self.conversation()
        self.project.budget_tokens = 10
        self.project.save()
        response = self.client.post(f"/api/conversations/{conversation.id}/messages/", {"content": "hello"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Message.objects.exists())
        self.project.budget_tokens = 10000
        self.project.save()
        self.enqueue(conversation)
        self.assertEqual(self.client.post(f"/api/conversations/{conversation.id}/messages/", {"content": "second"}).status_code, 409)

    @override_settings(LLM_LEASE_SECONDS=60)
    def test_crash_recovery_never_repeats_ambiguous_request(self):
        execution = self.enqueue()
        execution.status = "RUNNING"
        execution.started_at = timezone.now() - timezone.timedelta(seconds=120)
        execution.save()
        self.assertEqual(recover_stale(), 1)
        execution.refresh_from_db()
        self.assertEqual(execution.status, "FAILED")
        self.assertIn("desconocido", execution.error)
        self.assertFalse(run_one())
        self.project.refresh_from_db()
        self.assertEqual(self.project.reserved_tokens, 0)
        self.assertGreater(self.project.charged_tokens, 0)

    def test_agents_integrations_dashboard_and_bootstrap(self):
        with patch.dict("os.environ", {"VELASOFT_ADMIN_USER": "newadmin", "VELASOFT_ADMIN_PASSWORD": "long-secure-password"}):
            call_command("bootstrap", verbosity=0)
            call_command("bootstrap", verbosity=0)
        admin = get_user_model().objects.get(username="newadmin")
        self.assertEqual(Agent.objects.filter(owner=admin).count(), 8)
        self.assertTrue(admin.check_password("long-secure-password"))
        self.assertEqual(self.client.patch(f"/api/agents/{self.agent.id}/", {"autonomy": 3}).status_code, 400)
        self.assertEqual(self.client.patch(f"/api/agents/{self.agent.id}/", {"autonomy": 1, "model": "gpt-4.1-mini"}).status_code, 200)
        self.assertIsNone(self.client.get("/api/dashboard/").data["cost_usd"])
        self.assertTrue(all(not i["connected"] for i in self.client.get("/api/integrations/").data if i["id"] in {"github", "email", "calendar"}))

    def test_provider_http_adapter_real_contract_with_mock_transport(self):
        execution = self.enqueue()
        original_client = httpx.Client
        requests = []
        def respond(request):
            requests.append(request)
            body = json.loads(request.content)
            self.assertEqual(body["model"], "test-model")
            self.assertEqual(body["max_completion_tokens"], 32)
            self.assertNotIn("tools", body)
            return httpx.Response(200, json={"choices": [{"message": {"content": "Analisis del proveedor"}}], "usage": {"prompt_tokens": 15, "completion_tokens": 7}})
        with patch("api.services.httpx.Client", side_effect=lambda **kwargs: original_client(transport=httpx.MockTransport(respond), **kwargs)):
            self.assertEqual(call_provider(execution), ("Analisis del proveedor", 15, 7))
        self.assertEqual(len(requests), 1)
        self.assertEqual(str(requests[0].url), "https://api.openai.com/v1/chat/completions")
        self.assertEqual(requests[0].headers["Authorization"], "Bearer test-key")

    def test_provider_unmeasured_usage_and_rejected_payloads(self):
        execution = self.enqueue()
        original_client = httpx.Client
        for payload, fails in [({"choices": [{"message": {"content": "Real result"}}]}, False), ({"choices": [{"message": {"content": ""}}]}, True), ({"error": {"message": "private secret"}}, True)]:
            transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
            with patch("api.services.httpx.Client", side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)):
                if fails:
                    with self.assertRaises((ValueError, KeyError)):
                        call_provider(execution)
                else:
                    self.assertEqual(call_provider(execution)[1:], (None, None))
        with override_settings(LLM_BASE_URL="http://untrusted.example/v1"):
            with self.assertRaises(ValueError):
                call_provider(execution)
        with override_settings(LLM_BASE_URL="https://host.example/v1?token=private"):
            with self.assertRaises(ValueError):
                call_provider(execution)

    def test_resource_filters_archives_budget_changes_and_history(self):
        conversation_response = self.client.post("/api/conversations/", {"agent": str(self.agent.id), "project": str(self.project.id)})
        self.assertEqual(conversation_response.status_code, 201)
        conversation = Conversation.objects.get(pk=conversation_response.data["id"])
        execution = self.enqueue(conversation)
        self.assertEqual(len(self.client.get(f"/api/conversations/?agent={self.agent.id}&project={self.project.id}").data), 1)
        self.assertEqual(self.client.get("/api/conversations/?agent=invalid").status_code, 400)
        self.assertEqual(self.client.get("/api/tasks/?project=invalid").status_code, 400)
        self.assertEqual(self.client.get(f"/api/conversations/{conversation.id}/messages/").data[0]["content"], "Hola")
        self.assertEqual(self.client.patch(f"/api/projects/{self.project.id}/", {"budget_tokens": 1}).status_code, 400)
        self.assertEqual(self.client.patch(f"/api/projects/{self.project.id}/", {"status": "ARCHIVED"}).status_code, 200)
        self.client.post(f"/api/executions/{execution.id}/cancel/")
        self.assertEqual(self.client.post(f"/api/conversations/{conversation.id}/messages/", {"content": "Archive"}).status_code, 400)
        self.assertEqual(self.client.post("/api/conversations/", {"agent": str(self.agent.id), "project": str(self.project.id)}).status_code, 400)
        self.assertEqual(self.client.post("/api/tasks/", {"project": str(self.project.id), "agent": str(self.agent.id), "title": "Archive", "acceptance_criteria": "x"}).status_code, 400)

    def test_invalid_login_empty_content_illegal_task_mutation_and_bootstrap(self):
        self.client.logout()
        self.assertEqual(self.client.post("/api/auth/login/", {"username": "owner", "password": "wrong"}).status_code, 403)
        self.assertEqual(self.client.post("/api/auth/login/", {"username": [], "password": "wrong"}, format="json").status_code, 400)
        self.client.force_login(self.user)
        conversation = self.conversation()
        self.assertEqual(self.client.post(f"/api/conversations/{conversation.id}/messages/", {"content": " "}).status_code, 400)
        task = self.task()
        self.assertEqual(self.client.patch(f"/api/tasks/{task.id}/", {"title": "illegal"}).status_code, 400)
        with patch.dict("os.environ", {"VELASOFT_ADMIN_USER": "", "VELASOFT_ADMIN_PASSWORD": ""}):
            with self.assertRaises(CommandError):
                call_command("bootstrap")
        call_command("worker", once=True)

    @patch("api.services.call_provider", return_value=("Real reply without usage metadata", None, None))
    def test_no_usage_is_null_not_estimated(self, provider):
        execution = self.enqueue()
        call_command("worker", once=True)
        execution.refresh_from_db()
        self.assertEqual(execution.status, "COMPLETED")
        self.assertIsNone(execution.input_tokens)
        self.assertIsNone(execution.output_tokens)
        self.assertEqual(self.client.get("/api/dashboard/").data["tokens_used"], 0)
        self.assertIsNotNone(self.client.get("/api/agents/").data[0]["last_result"])

    def test_worker_bounds_database_retries(self):
        with patch("api.management.commands.worker.run_one", side_effect=[OperationalError("locked"), False]), patch("api.management.commands.worker.time.sleep"):
            call_command("worker", once=True, stderr=StringIO())
        with patch("api.management.commands.worker.run_one", side_effect=OperationalError("locked")), patch("api.management.commands.worker.time.sleep"):
            with self.assertRaises(CommandError):
                call_command("worker", once=True, stderr=StringIO())

    def test_agent_state_project_and_task_are_derived_from_manual_work(self):
        task = self.task(status="BLOCKED")
        for status in ("BLOCKED", "WAITING_APPROVAL", "REVIEW", "RUNNING"):
            task.status = status
            task.save()
            data = self.client.get("/api/agents/").data[0]
            self.assertEqual(data["status"], status)
            self.assertEqual(data["current_task"], str(task.id))
            self.assertEqual(data["project"], str(self.project.id))
            self.assertIsNone(data["execution_started_at"])
        self.assertEqual(self.client.get("/api/dashboard/").data["agents_running"], 1)
        self.enqueue()
        self.assertEqual(self.client.get("/api/agents/").data[0]["status"], "QUEUED")


@override_settings(LLM_ENGINE="api", LLM_ALLOW_API=True, LLM_API_KEY="test-key", LLM_MODEL="test-model", LLM_MAX_OUTPUT_TOKENS=32, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class QueueConcurrencyTests(TransactionTestCase):
    def test_two_workers_claim_one_job_once(self):
        user = get_user_model().objects.create_user("concurrency", password="test-password")
        agent = Agent.objects.create(owner=user, name="Sofía", role="PM", department="Product")
        conversation = Conversation.objects.create(owner=user, agent=agent)
        _, execution = enqueue(conversation, "Analiza esta idea")
        def process():
            close_old_connections()
            try:
                call_command("worker", once=True, poll_seconds=0.1, stderr=StringIO())
            finally:
                connections.close_all()
        def reply(_execution):
            time.sleep(0.05)
            return "Single actual provider response", 8, 6
        with patch("api.services.call_provider", side_effect=reply) as provider:
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda _: process(), range(2)))
            provider.assert_called_once()
        execution.refresh_from_db()
        self.assertEqual(execution.status, "COMPLETED")
        self.assertEqual(Message.objects.filter(role="assistant").count(), 1)
