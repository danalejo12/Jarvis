from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.interfaces.tool import RiskLevel, ToolResult
from app.memory.semantic import SemanticIndex, SearchResult
from app.tools.files import DeleteFileTool
from app.tools.automation import EditAutomationTool
from app.tools.plugin_loader import load_plugins
from app.ai.cost_tracker import CostTracker
from app.ai.routing.router import MAX_RETRIES_PER_PROVIDER


class TestDeleteFileTool:
    @pytest.fixture
    def tool(self, tmp_path: Path) -> DeleteFileTool:
        from app.security.file_policy import FileAccessPolicy
        return DeleteFileTool(FileAccessPolicy((tmp_path,)))

    async def test_delete_requires_confirmar(self, tool: DeleteFileTool, tmp_path: Path):
        test_file = tmp_path / "test.txt"
        test_file.write_text("hello", encoding="utf-8")
        result = await tool.execute(ruta=str(test_file), confirmar=False)
        assert result.success is False
        assert "confirmar=true" in result.error

    async def test_delete_removes_file(self, tool: DeleteFileTool, tmp_path: Path):
        test_file = tmp_path / "test.txt"
        test_file.write_text("hello", encoding="utf-8")
        result = await tool.execute(ruta=str(test_file), confirmar=True)
        assert result.success is True
        assert not test_file.exists()

    async def test_delete_nonexistent_file(self, tool: DeleteFileTool, tmp_path: Path):
        result = await tool.execute(ruta=str(tmp_path / "no_existe.txt"), confirmar=True)
        assert result.success is False
        assert "No existe" in result.error

    async def test_delete_directory_rejected(self, tool: DeleteFileTool, tmp_path: Path):
        test_dir = tmp_path / "subdir"
        test_dir.mkdir()
        result = await tool.execute(ruta=str(test_dir), confirmar=True)
        assert result.success is False
        assert "carpeta" in result.error

    def test_risk_level_is_high(self, tool: DeleteFileTool):
        assert tool.risk_level == RiskLevel.HIGH

    def test_confirmation_details(self, tool: DeleteFileTool, tmp_path: Path):
        test_file = tmp_path / "test.txt"
        test_file.write_text("hello", encoding="utf-8")
        details = tool.confirmation_details({"ruta": str(test_file)})
        assert "ELIMINAR" in details


class TestEditAutomationTool:
    @pytest.fixture
    def tool_and_vault(self, tmp_path: Path):
        from app.memory.vault import ObsidianVault
        vault = ObsidianVault(tmp_path)
        tool = EditAutomationTool(vault)
        return tool, vault

    async def test_edit_trigger(self, tool_and_vault):
        tool, vault = tool_and_vault
        from app.automation.models import Automation
        from app.automation.storage import save_automation
        save_automation(vault, Automation(name="test", trigger="daily@09:00", prompt="test prompt"))

        result = await tool.execute(nombre="test", trigger="every:30m")
        assert result.success is True
        assert "trigger" in result.output

    async def test_edit_prompt(self, tool_and_vault):
        tool, vault = tool_and_vault
        from app.automation.models import Automation
        from app.automation.storage import save_automation
        save_automation(vault, Automation(name="test", trigger="daily@09:00", prompt="old prompt"))

        result = await tool.execute(nombre="test", prompt="new prompt")
        assert result.success is True
        assert "prompt" in result.output

    async def test_edit_unknown_automation(self, tool_and_vault):
        tool, _ = tool_and_vault
        result = await tool.execute(nombre="nonexistent")
        assert result.success is False
        assert "No existe" in result.error


class TestCostTracker:
    def test_record_request(self):
        tracker = CostTracker()
        tracker.record_request("google", input_tokens=100, output_tokens=50, latency_s=0.5)
        usage = tracker.get_usage("google")
        assert "google" in usage
        assert usage["google"].input_tokens == 100
        assert usage["google"].output_tokens == 50
        assert usage["google"].requests == 1

    def test_multiple_providers(self):
        tracker = CostTracker()
        tracker.record_request("google", input_tokens=100, output_tokens=50, latency_s=0.5)
        tracker.record_request("groq", input_tokens=200, output_tokens=100, latency_s=0.3)
        usage = tracker.get_usage()
        assert len(usage) == 2

    def test_error_tracking(self):
        tracker = CostTracker()
        tracker.record_request("google", input_tokens=100, output_tokens=50, latency_s=0.5, is_error=True)
        usage = tracker.get_usage("google")
        assert usage["google"].errors == 1

    def test_summary(self):
        tracker = CostTracker()
        tracker.record_request("google", input_tokens=100, output_tokens=50, latency_s=0.5)
        summary = tracker.summary()
        assert "google" in summary
        assert "100" in summary

    def test_cost_estimation(self):
        tracker = CostTracker()
        tracker.record_request("anthropic", input_tokens=1_000_000, output_tokens=1_000_000, latency_s=1.0)
        usage = tracker.get_usage("anthropic")
        assert usage["anthropic"].estimated_cost_usd > 0


class TestSemanticIndex:
    def test_fallback_search(self):
        from app.memory.vault import Note
        notes = [
            Note(category="Test", title="Python Tips", content="Use list comprehensions"),
            Note(category="Test", title="Java Tips", content="Use streams"),
        ]
        index = object.__new__(SemanticIndex)
        index._model = None
        index._index = None
        index._notes = notes
        index._embeddings = None
        index._available = False

        results = index.search("Python")
        assert len(results) == 1
        assert results[0].note.title == "Python Tips"

    def test_empty_index(self):
        index = object.__new__(SemanticIndex)
        index._model = None
        index._index = None
        index._notes = []
        index._embeddings = None
        index._available = False
        results = index.search("anything")
        assert len(results) == 0

    def test_fallback_multiple_results(self):
        from app.memory.vault import Note
        notes = [
            Note(category="Test", title="Python", content="python is great"),
            Note(category="Test", title="Java", content="java is also great"),
            Note(category="Test", title="Python Advanced", content="advanced python tips"),
        ]
        index = object.__new__(SemanticIndex)
        index._model = None
        index._index = None
        index._notes = notes
        index._embeddings = None
        index._available = False

        results = index.search("python")
        assert len(results) == 2


class TestSmartRetry:
    def test_max_retries_increased(self):
        assert MAX_RETRIES_PER_PROVIDER == 2

    async def test_backoff_with_jitter(self):
        from app.ai.routing.router import _BASE_BACKOFF_S, _MAX_BACKOFF_S
        assert _BASE_BACKOFF_S == 0.5
        assert _MAX_BACKOFF_S == 16.0
