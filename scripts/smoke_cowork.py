"""Comprobación real y voluntaria de web, voz y previews, sin enviar mensajes.

Ejecutar desde la raíz con .venv/Scripts/python.exe -m scripts.smoke_cowork.
La voz requiere internet. Los previews se cierran al finalizar.
"""
from __future__ import annotations

import asyncio
import json
import sys

from app.core.config import load_settings
from app.interfaces.telegram import synthesize_voice
from app.tools.code_runner import build_code_tools
from app.web.research import research


async def main() -> None:
    settings = load_settings()
    if "--telegram-only" in sys.argv:
        from telegram import Bot
        async with Bot(settings.telegram_bot_token) as bot:
            identity = await bot.get_me()
            print(json.dumps({"telegram_username": identity.username}, ensure_ascii=False))
        return
    results = {}
    try:
        web = await asyncio.wait_for(asyncio.to_thread(research, "Nikola Tesla biography", max_fetches=2), 90)
        results["web"] = {"available": web.available, "sources": len(web.sources), "read_pages": sum(bool(s.fetched_text) for s in web.sources), "urls": [s.url for s in web.sources], "error": web.error}
    except Exception as exc:
        results["web"] = {"error": type(exc).__name__}
    try:
        audio = await asyncio.wait_for(synthesize_voice("Hola, soy Jarvis. La prueba de voz funciona.", settings.tts_voice), 45)
        results["voice"] = {"bytes": len(audio or b"")}
    except Exception as exc:
        results["voice"] = {"error": type(exc).__name__}
    run, _, stop = build_code_tools(settings.workspace_path)
    try:
        plot = await run.execute(lenguaje="python", proyecto="verificacion-cowork", codigo="import matplotlib.pyplot as plt\nplt.bar(['Enero', 'Febrero', 'Marzo'], [10, 14, 20])\nplt.title('Prueba real de JARVIS')\nplt.savefig('ventas.png')\nprint('Grafico creado')\n")
        results["python"] = {"success": plot.success, "output": plot.output, "error": plot.error}
        page = await run.execute(lenguaje="html", proyecto="verificacion-cowork", codigo="<!doctype html><html lang='es'><meta charset='utf-8'><title>JARVIS cowork</title><style>body{font:24px system-ui;background:#101827;color:#eee;padding:60px}h1{color:#59dfbe}</style><h1>JARVIS: cowork operativo</h1><p>Codigo ejecutado, servidor local y visualizacion real.</p><img src='ventas.png' width='650'></html>")
        results["preview"] = {"success": page.success, "output": page.output, "error": page.error, "screenshot_exists": (settings.workspace_path / "jarvis_code/verificacion-cowork/_captura.png").exists()}
    finally:
        await stop.execute()
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
