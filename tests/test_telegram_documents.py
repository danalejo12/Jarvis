from __future__ import annotations

from types import SimpleNamespace

from app.interfaces.telegram import TelegramInterface
from app.security.file_policy import FileAccessPolicy
from tests.test_cov_telegram import fake_ext, _handlers, _update, _Controller


async def test_document_is_saved_without_trusting_filename(fake_ext, tmp_path):
    controller = _Controller(reply="recibido")
    interface = TelegramInterface("T", controller, allowed_users={1}, attachment_dir=tmp_path / "inbox", artifact_policy=FileAccessPolicy((tmp_path,)))
    handlers = _handlers(interface)
    update = _update()
    update.message.document = SimpleNamespace(file_id="file", file_name="../../private.txt", file_size=5)
    update.message.caption = "Resume este archivo"
    async def download(): return bytearray(b"hello")
    async def get_file(file_id): return SimpleNamespace(download_as_bytearray=download)
    await handlers["DOCUMENT"](update, SimpleNamespace(bot=SimpleNamespace(get_file=get_file)))
    files = list((tmp_path / "inbox").glob("*.txt"))
    assert len(files) == 1 and files[0].read_text() == "hello"
    assert str(files[0]) in controller.sent[0]
    assert not (tmp_path / "private.txt").exists()


async def test_document_size_and_type_rejected_before_download(fake_ext, tmp_path):
    interface = TelegramInterface("T", _Controller(), allowed_users={1}, attachment_dir=tmp_path)
    handlers = _handlers(interface)
    update = _update()
    update.message.document = SimpleNamespace(file_id="file", file_name="program.exe", file_size=5)
    await handlers["DOCUMENT"](update, None)
    assert "tipo de archivo" in update.message.replies[-1][0]
    update.message.document = SimpleNamespace(file_id="file", file_name="huge.pdf", file_size=30 * 1024 * 1024)
    await handlers["DOCUMENT"](update, None)
    assert "20 MB" in update.message.replies[-1][0]
