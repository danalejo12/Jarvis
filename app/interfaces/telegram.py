from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger

log = get_logger("telegram")


class TelegramInterface:
    """Interfaz de Telegram para JARVIS: recibe mensajes del bot y los
    procesa a través de ApplicationController, devolviendo la respuesta
    al chat de Telegram.

    Soporta:
    - Mensajes de texto
    - Mensajes de voz (se transcriben con el STT configurado)
    - Fotos (se analizan con el vision provider si hay imagen adjunta)

    Requiere:
    - `python-telegram-bot` instalado (pip install python-telegram-bot)
    - Variable de entorno TELEGRAM_BOT_TOKEN
    - Opcional: TELEGRAM_ALLOWED_USERS (coma-separado de user IDs)
    """

    def __init__(
        self,
        token: str,
        controller: Any,
        stt: Any | None = None,
        allowed_users: list[int] | None = None,
    ) -> None:
        self._token = token
        self._controller = controller
        self._stt = stt
        self._allowed_users = set(allowed_users) if allowed_users else None

    def run(self) -> None:
        """Bloquea y corre el bot de Telegram (patrón run_polling)."""
        try:
            from telegram.ext import ApplicationBuilder
        except ImportError:
            log.error(
                "[Telegram] python-telegram-bot no instalado. "
                "Instala con: pip install python-telegram-bot"
            )
            return

        app = ApplicationBuilder().token(self._token).build()
        self._register_handlers(app)

        log.info("[Telegram] Bot iniciado, escuchando mensajes...")
        app.run_polling(drop_pending_updates=True)

    def _register_handlers(self, app: Any) -> None:
        from telegram.ext import CommandHandler, MessageHandler, ContextTypes, filters

        async def cmd_start(update: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
            if not self._is_allowed(update):
                return
            await update.message.reply_text(
                "Hola, soy JARVIS. Enviame un mensaje de texto, "
                "una foto, o un mensaje de voz y te respondo."
            )

        async def cmd_new(update: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
            if not self._is_allowed(update):
                return
            self._controller.new_chat()
            await update.message.reply_text("Nueva conversación iniciada.")

        async def handle_text(update: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
            if not self._is_allowed(update):
                return
            text = update.message.text
            if not text:
                return

            log.info("[Telegram] Mensaje de %s: %s", update.effective_user.first_name, text[:100])
            await update.message.chat.send_action("typing")

            try:
                reply = await self._controller.send_message(text)
            except Exception as exc:
                log.exception("[Telegram] Error procesando mensaje")
                await update.message.reply_text(f"Error: {exc}")
                return

            await self._reply_long(update, reply)

        async def handle_voice(update: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
            if not self._is_allowed(update):
                return
            if self._stt is None:
                await update.message.reply_text(
                    "No hay servicio de reconocimiento de voz configurado."
                )
                return

            log.info("[Telegram] Mensaje de voz de %s", update.effective_user.first_name)
            await update.message.chat.send_action("record_voice")

            try:
                voice = update.message.voice
                file = await context.bot.get_file(voice.file_id)
                with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
                    await file.download_to_drive(tmp.name)
                    text = await self._stt.transcribe_file(tmp.name)
                Path(tmp.name).unlink(missing_ok=True)
            except Exception as exc:
                log.exception("[Telegram] Error transcribiendo voz")
                await update.message.reply_text(f"Error transcribiendo: {exc}")
                return

            if not text.strip():
                await update.message.reply_text("No pude entender el audio. Intentá de nuevo.")
                return

            await update.message.reply_text(f"*Transcripción:* {text}", parse_mode="Markdown")
            await update.message.chat.send_action("typing")

            try:
                reply = await self._controller.send_message(text)
            except Exception as exc:
                log.exception("[Telegram] Error procesando mensaje transcrito")
                await update.message.reply_text(f"Error: {exc}")
                return

            await self._reply_long(update, reply)

        async def handle_photo(update: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
            if not self._is_allowed(update):
                return

            caption = update.message.caption or "Analizá esta imagen"
            log.info("[Telegram] Foto de %s: %s", update.effective_user.first_name, caption)
            await update.message.chat.send_action("upload_photo")

            try:
                photo = update.message.photo[-1]
                file = await context.bot.get_file(photo.file_id)
                with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                    await file.download_to_drive(tmp.name)
                    image_bytes = Path(tmp.name).read_bytes()
                Path(tmp.name).unlink(missing_ok=True)
            except Exception as exc:
                log.exception("[Telegram] Error descargando foto")
                await update.message.reply_text(f"Error descargando foto: {exc}")
                return

            try:
                core = self._controller.core
                from app.interfaces.llm_provider import Message
                msg = Message(role="user", content=caption, images=[image_bytes])
                response = await core.provider.generate([msg])
                reply = response.content
            except Exception as exc:
                log.exception("[Telegram] Error analizando imagen")
                await update.message.reply_text(f"Error analizando imagen: {exc}")
                return

            await self._reply_long(update, reply)

        app.add_handler(CommandHandler("start", cmd_start))
        app.add_handler(CommandHandler("new", cmd_new))
        app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))
        app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    def _is_allowed(self, update: Any) -> bool:
        if self._allowed_users is None:
            return True
        user_id = update.effective_user.id if update.effective_user else None
        if user_id is None:
            return False
        if user_id not in self._allowed_users:
            log.warning("[Telegram] Usuario no autorizado: %s", user_id)
            return False
        return True

    async def _reply_long(self, update: Any, text: str) -> None:
        """Envía respuesta, partiendo en chunks si supera el límite de Telegram (4096 chars)."""
        max_len = 4096
        if len(text) <= max_len:
            await update.message.reply_text(text)
            return

        chunks = []
        while text:
            if len(text) <= max_len:
                chunks.append(text)
                break
            cut = text.rfind("\n", 0, max_len)
            if cut == -1:
                cut = max_len
            chunks.append(text[:cut])
            text = text[cut:].lstrip("\n")

        for chunk in chunks:
            await update.message.reply_text(chunk)
