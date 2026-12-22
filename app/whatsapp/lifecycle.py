"""Opt-in lifetime for the shared authenticated WhatsApp bridge."""
from __future__ import annotations

import asyncio
import io
import json
import tempfile
from pathlib import Path

from app.core.logging_setup import get_logger
from app.whatsapp.service import WhatsAppBridgeService

log = get_logger("whatsapp.lifecycle")
_STAGES = {"idle", "starting", "waiting_for_scan", "connected", "reconnecting", "logged_out", "failed"}


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            output.write(data)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _save_qr(path: Path, value: str) -> None:
    import qrcode

    buffer = io.BytesIO()
    qrcode.make(value).save(buffer, format="PNG")
    _atomic_write(path, buffer.getvalue())


async def _file_job(function, *args) -> None:
    job = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        await asyncio.shield(job)
    except asyncio.CancelledError:
        # Finish the atomic write before final cleanup; a cancelled worker
        # must not recreate an expired pairing PNG after this task exits.
        await asyncio.gather(job, return_exceptions=True)
        raise


async def maintain_whatsapp(service: WhatsAppBridgeService, status_path: Path, qr_path: Path) -> None:
    """Reconnect locally and expose only safe status plus a local pairing PNG.

    The caller supplies get_whatsapp_service(), so tools and this task share
    one Node process, authentication token and saved WhatsApp session.
    """
    previous_qr = None
    try:
        while True:
            state = {"stage": "starting", "connected": False, "qr_available": False, "phone_masked": None}
            delay = 2.5
            try:
                started = await service.ensure_running()
                qr = None
                if started.success:
                    info = await service.status()
                    stage = info.get("stage")
                    connected = info.get("connected") is True or stage == "connected"
                    state.update(stage="connected" if connected else stage if stage in _STAGES else "starting", connected=connected)
                    if connected:
                        phone = "".join(c for c in str(info.get("phone") or "") if c.isdigit())
                        state["phone_masked"] = "****" + phone[-4:] if phone else None
                        delay = 10
                    elif stage == "waiting_for_scan":
                        qr = (await service.qr()).get("qr")
                if isinstance(qr, str) and 0 < len(qr) <= 4096:
                    if qr != previous_qr or not qr_path.is_file():
                        await _file_job(_save_qr, qr_path, qr)
                    previous_qr = qr
                    state["qr_available"] = True
                else:
                    qr_path.unlink(missing_ok=True)
                    previous_qr = None
                await _file_job(_atomic_write, status_path, json.dumps(state).encode("utf-8"))
            except Exception as exc:
                # Exception text may contain a bridge token, phone or QR.
                log.warning("WhatsApp se recuperará del fallo transitorio (%s).", type(exc).__name__)
                previous_qr = None
                state.update(stage="failed", connected=False, qr_available=False, phone_masked=None)
                try:
                    qr_path.unlink(missing_ok=True)
                    await _file_job(_atomic_write, status_path, json.dumps(state).encode("utf-8"))
                except OSError:
                    log.warning("No se pudo actualizar el estado local de WhatsApp.")
                delay = 2.5
            await asyncio.sleep(delay)
    finally:
        try:
            qr_path.unlink(missing_ok=True)
            state = {"stage": "stopped", "connected": False, "qr_available": False, "phone_masked": None}
            await _file_job(_atomic_write, status_path, json.dumps(state).encode("utf-8"))
        except OSError:
            log.warning("No se pudo limpiar el estado local de WhatsApp.")
        finally:
            await service.stop()
