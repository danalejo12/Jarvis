"""Produce real local samples and verify their contents; no external services.

Run with .venv/Scripts/python scripts/smoke_hands.py from the repository.
Artifacts stay under data/hands-smoke/<unique-run>/ for inspection.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw
from docx import Document
from openpyxl import load_workbook

from app.database.db import init_db
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.interfaces.llm_provider import LLMProvider, LLMResponse
from app.knowledge.services import build_knowledge_services
from app.memory.brain import ObsidianBrain
from app.memory.vault import ObsidianVault
from app.core.config import load_settings
from dataclasses import replace
from app.security.file_policy import FileAccessPolicy
from app.tools.document_edit import EditDocumentTool
from app.tools.documents import GenerarDocumentoTool
from app.tools.image_edit import EditarImagenTool
from app.tools.files import WriteFileTool, ReadFileTool, DeleteFileTool
from app.tools.router import ToolRouter


class EvidenceReader(LLMProvider):
    """Local double that proves what reaches the model; does not evaluate AI quality."""
    def __init__(self) -> None:
        self.received = []

    async def generate(self, messages, tools=None):
        self.received = messages
        return LLMResponse(content="Memoria recibida por el proveedor de prueba.")


async def run() -> None:
    workspace = Path(__file__).resolve().parents[1]
    output = workspace / "data" / "hands-smoke" / uuid.uuid4().hex[:12]
    output.mkdir(parents=True)
    policy = FileAccessPolicy((output,))
    router = ToolRouter()
    for tool in (GenerarDocumentoTool(policy, output), EditDocumentTool(policy), EditarImagenTool(policy, output),
                 WriteFileTool(policy), ReadFileTool(policy), DeleteFileTool(policy)):
        router.register(tool)
    checks = []

    async def execute(name, **parameters):
        result = await router.execute(name, parameters)
        if not result.success:
            raise AssertionError(f"{name}: {result.error}")
        return result.output

    text = output / "crud.txt"
    await execute("escribir_archivo", ruta=str(text), contenido="Primera versión")
    await execute("escribir_archivo", ruta=str(text), contenido="Segunda versión")
    assert "Segunda versión" in await execute("leer_archivo", ruta=str(text))
    await execute("borrar_archivo", ruta=str(text), confirmar=True)
    assert not text.exists()
    checks.append("CRUD de archivo real")

    docx = output / "informe.docx"
    await execute("generar_documento", tipo="docx", ruta=str(docx), contenido="# Informe\nEstado: pendiente")
    edited = await execute("editar_documento", ruta=str(docx), reemplazos=[{"buscar": "pendiente", "reemplazar": "verificado"}])
    assert "verificado" in "\n".join(p.text for p in Document(edited["ruta"]).paragraphs)
    assert "pendiente" in "\n".join(p.text for p in Document(docx).paragraphs)
    checks.append("Word creado y editado conservando el original")

    xlsx = output / "presupuesto.xlsx"
    await execute("generar_documento", tipo="xlsx", ruta=str(xlsx), filas=[["Concepto", "Valor"], ["Diseño", 100]])
    edited = await execute("editar_documento", ruta=str(xlsx), celdas={"B2": 250})
    assert load_workbook(edited["ruta"]).active["B2"].value == 250
    checks.append("Excel creado y editado con valor numérico real")

    pdf = output / "informe.pdf"
    await execute("generar_documento", tipo="pdf", ruta=str(pdf), titulo="Informe de verificación", contenido="Documento local generado por JARVIS.")
    assert pdf.read_bytes().startswith(b"%PDF")
    checks.append("PDF real")

    source = output / "original.png"
    image = Image.new("RGB", (900, 600), (80, 130, 170))
    draw = ImageDraw.Draw(image)
    draw.rectangle((80, 80, 430, 420), fill=(220, 170, 90))
    draw.ellipse((490, 160, 810, 480), fill=(70, 100, 80))
    image.save(source)
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    await execute("editar_imagen", ruta=str(source), operacion="ajustar", exposicion=0.3,
                  saturacion=0.7, nitidez=1.2, temperatura=25)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash
    assert len(list((output / "imagenes").glob("*.png"))) == 1
    checks.append("Edición local PNG y receta; original conservado")

    vault = ObsidianVault(output / "vault")
    vault.save_note("Usuario", "Perfil de prueba", "El color favorito del usuario de prueba es azul.")
    settings = replace(load_settings(), workspace_path=output, obsidian_vault_path=vault._vault_path,
                       database_path=output / "smoke.db", memory_semantic_enabled=False)
    knowledge = build_knowledge_services(settings, vault)
    provider = EvidenceReader()
    core = JarvisCore(provider, ConversationContext(settings.database_path), retriever=knowledge.retriever,
                      citations=knowledge.citations, brain=ObsidianBrain(vault))
    await core.think("¿Cuál es mi color favorito?")
    assert "azul" in provider.received[0].content
    core.new_chat()
    vault.save_note("Usuario", "Perfil de prueba", "El color favorito del usuario de prueba es verde.")
    await core.think("¿Cuál es mi color favorito?")
    assert "verde" in provider.received[0].content and "azul" not in provider.received[0].content
    assert (vault._vault_path / "Sistema" / "Cerebro" / "Inicio.md").exists()
    checks.append("Memoria actualizada desde el vault, inyectada al proveedor de prueba y registrada")

    report = {"output": str(output), "checks": checks, "external_calls": 0,
              "llm": "doble local; no evalúa calidad de respuestas", "artifacts": [str(p) for p in output.rglob("*") if p.is_file()]}
    (output / "resultado.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(output), "checks": checks, "external_calls": 0}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(run())
