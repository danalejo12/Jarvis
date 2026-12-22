"""Keep the local Ollama/Telegram services alive, without a remote provider."""
from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Callable
import urllib.error
import urllib.request

import psutil

from app.core import local_model_health as health
from app.core.config import DEFAULT_OLLAMA_MODEL, PROJECT_ROOT, load_settings
from app.core.single_instance import SingleInstanceGuard

log = logging.getLogger('jarvis.local_services')

OLLAMA_URL = 'http://127.0.0.1:11434'
RETRY_BASE_S, RETRY_MAX_S = 15, 300
PROBE_INTERVAL_S = 1800
PROBE_RETRY_BASE_S, PROBE_RETRY_MAX_S = 60, 900
PROBE_TIMEOUT_S = 120
PUBLISH_EVERY_S = 60
MAX_LOG_BYTES = 5_000_000
SLOW_CHECKS_TOLERATED = 6  # ~30-40 s: a busy PC can miss the 2 s deadline


def local_environment(source: dict[str, str]) -> dict[str, str]:
    env = dict(source)
    # The desktop host may hide CUDA for its own workers. Ollama needs to
    # discover this PC's GPU independently; never persist this in user env.
    env.pop('CUDA_VISIBLE_DEVICES', None)
    for key in ('OPENAI_API_KEY', 'GOOGLE_API_KEY', 'GROQ_API_KEY', 'OPENROUTER_API_KEY',
                'ANTHROPIC_API_KEY', 'NVIDIA_API_KEY'):
        env[key] = ''
    model = source.get('OLLAMA_MODEL') or DEFAULT_OLLAMA_MODEL
    env.update(LLM_PROVIDER='ollama', MODEL=model, AGENT_MODEL=model,
               OLLAMA_MODEL=model, OLLAMA_ENABLED='true',
               OLLAMA_BASE_URL='http://127.0.0.1:11434/v1',
               OLLAMA_ALLOW_EXTERNAL_FALLBACK='false', OLLAMA_HOST='127.0.0.1:11434',
               OLLAMA_NO_CLOUD='1', HEADROOM_ENABLED='false', TTS_PROVIDER='local',
               OLLAMA_NUM_PARALLEL='1', OLLAMA_MAX_LOADED_MODELS='1',
               TELEGRAM_INTEGRATED='true', TELEGRAM_VOICE_REPLIES='true',
               SERVER_AUTOSTART='false', AI_COST_MODE='free_only', PYTHONUTF8='1')
    return env


def _open_local(url: str, payload: dict | None = None, timeout: float = 2):
    # Ignore proxy variables even for these loopback checks.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    body = None if payload is None else json.dumps(payload).encode()
    return opener.open(urllib.request.Request(url, data=body), timeout=timeout)


def reachable(url: str) -> bool:
    try:
        with _open_local(url) as response:
            data = json.load(response)
        return data.get('ok') is True or isinstance(data.get('models'), list)
    except (OSError, ValueError):
        return False


def probe_generation(model: str, *, timeout: float = PROBE_TIMEOUT_S) -> str | None:
    """Generate one real token. Returns None on success or a health reason."""
    payload = {'model': model, 'prompt': 'hola', 'stream': False, 'keep_alive': '30s',
               # Same context as OllamaProvider, so a chat does not reload it.
               'options': {'num_predict': 1, 'num_ctx': 8192}}
    try:
        with _open_local(f'{OLLAMA_URL}/api/generate', payload, timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return health.MODEL_MISSING
        detail = exc.read(4096).decode('utf-8', errors='replace')
        return health.MISSING_BINARY if 'llama-server binary not found' in detail else health.GENERATION_FAILED
    except TimeoutError:
        return health.TIMEOUT
    except urllib.error.URLError as exc:
        return health.TIMEOUT if isinstance(exc.reason, TimeoutError) else health.SERVER_DOWN
    except OSError:
        return health.SERVER_DOWN
    except ValueError:
        return health.GENERATION_FAILED
    return None if data.get('done') is True and data.get('eval_count', 0) > 0 else health.GENERATION_FAILED


def is_model_loaded(model: str) -> bool:
    """A loaded model was used recently: probing it would only delay a chat."""
    try:
        with _open_local(f'{OLLAMA_URL}/api/ps') as response:
            return any(m.get('name') == model for m in json.load(response).get('models', []))
    except (OSError, ValueError):
        return False


def installer_running() -> bool:
    """Ollama's updater replaces files in use; launching now breaks the install."""
    return any((process.info['name'] or '').casefold().startswith('ollamasetup')
               for process in psutil.process_iter(['name']))


def _in_background(job: Callable[[], None]) -> None:
    threading.Thread(target=job, name='ollama-probe', daemon=True).start()


def rotate_log(path: Path) -> None:
    """The child owns the file while running, so it can only rotate at launch."""
    try:
        if path.stat().st_size > MAX_LOG_BYTES:
            os.replace(path, path.with_name(path.name + '.1'))
    except OSError:
        pass  # missing, or still held by a process that is closing


class ManagedService:
    def __init__(self, name: str, command: list[str], url: str, log_dir: Path, *,
                 probe=reachable, spawn=subprocess.Popen, env: dict[str, str] | None = None):
        self.name, self.command, self.url = name, command, url
        self.log_dir, self.probe, self.spawn, self.env = log_dir, probe, spawn, env
        self.child = None
        self.next_start = 0.0

    def check(self, now: float) -> None:
        if self.probe(self.url):
            return
        if self.child is not None and self.child.poll() is None:
            return  # booting; never launch a second bot or kill an active task
        if now < self.next_start:
            return
        self.next_start = now + RETRY_BASE_S
        self._launch()

    def _launch(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        for stream in ('stdout', 'stderr'):
            rotate_log(self.log_dir / f'{self.name}.{stream}.log')
        try:
            with (self.log_dir / f'{self.name}.stdout.log').open('ab') as out, \
                 (self.log_dir / f'{self.name}.stderr.log').open('ab') as err:
                self.child = self.spawn(
                    self.command, cwd=str(PROJECT_ROOT), env=self.env,
                    stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            log.info('Started %s (pid=%s)', self.name, self.child.pid)
        except OSError as exc:
            log.warning('Unable to start %s (%s); retrying', self.name, type(exc).__name__)


class OllamaService(ManagedService):
    """Ollama can answer /api/tags without being able to run any model."""

    def __init__(self, command: list[str], url: str, log_dir: Path, *, model: str,
                 binary_present: Callable[[], bool], health_path: Path | None = None,
                 updating: Callable[[], bool] = installer_running,
                 generation_probe: Callable[[], str | None] | None = None,
                 model_loaded: Callable[[], bool] | None = None,
                 run_async: Callable[[Callable[[], None]], None] = _in_background, **kwargs):
        super().__init__('ollama-local', command, url, log_dir, **kwargs)
        self.model, self.health_path = model, health_path
        self.binary_present, self.updating = binary_present, updating
        self.generation_probe = generation_probe or (lambda: probe_generation(model))
        self.model_loaded = model_loaded or (lambda: is_model_loaded(model))
        self.run_async = run_async
        self._state: tuple[str, str | None] = ('starting', None)
        self._checked_at: float | None = None
        self._published_at: float | None = None
        self._launch_delay = RETRY_BASE_S
        self._probe_delay = PROBE_RETRY_BASE_S
        self._next_probe = 0.0
        self._probing = False
        self._outcome: tuple[str | None] | None = None  # written by the probe thread
        self._binary_lost = False
        self._missed_checks = 0

    def check(self, now: float) -> None:
        missing = not self.binary_present()
        if self.probe(self.url):
            self._check_reachable(now, missing)
        else:
            self._check_unreachable(now, missing)
        self._publish(now)

    def _check_unreachable(self, now: float, missing: bool) -> None:
        if self.child is not None and self.child.poll() is None:
            self._missed_checks += 1
            if self._missed_checks <= SLOW_CHECKS_TOLERATED and self._state[0] != 'starting':
                return  # slow, not down: another probe could evict a model in use
            self._next_probe = now
            self._set('starting')
            return
        self._next_probe = now  # probe as soon as the server is back
        if now < self.next_start:
            return
        if self.updating():
            self.next_start = now + RETRY_BASE_S
            self._set('degraded', health.UPDATING)
            return
        self.next_start = now + self._launch_delay
        self._launch_delay = min(self._launch_delay * 2, RETRY_MAX_S)
        if missing:
            log.error('Ollama not started: llama-server.exe is missing, reinstall Ollama. Next check in %ds',
                      self.next_start - now)
            self._set('degraded', health.MISSING_BINARY)
            return
        self._binary_lost = False
        self._launch()
        started = self.child is not None and self.child.poll() is None
        self._set(*(('starting', None) if started else ('degraded', health.SERVER_DOWN)))

    def _check_reachable(self, now: float, missing: bool) -> None:
        self._launch_delay = RETRY_BASE_S
        self._missed_checks = 0
        if missing:
            self._binary_lost = True
            self._set('degraded', health.MISSING_BINARY)
            return
        if self._binary_lost:
            if self.updating():
                self._set('degraded', health.UPDATING)
                return
            self._binary_lost = False
            self._next_probe = now
            if self.child is not None and self.child.poll() is None:
                # GPU discovery only happens at startup and failed without the
                # binary. Nothing can be generating, so restarting is safe.
                log.info('llama-server.exe is back; restarting our Ollama to detect the GPU')
                self.child.terminate()
                self.next_start = now
                self._set('starting')
                return
        self._check_generation(now)

    def _check_generation(self, now: float) -> None:
        if not self._probing and now >= self._next_probe:
            if self._state[0] == 'ok' and self.model_loaded():
                self._next_probe = now + PROBE_INTERVAL_S
                return
            self._probing = True
            self.run_async(self._run_probe)
        if self._outcome is None:
            return
        (reason,), self._outcome, self._probing = self._outcome, None, False
        self._checked_at = time.time()
        if reason is None:
            self._probe_delay = PROBE_RETRY_BASE_S
            self._next_probe = now + PROBE_INTERVAL_S
            self._set('ok')
            return
        self._next_probe = now + self._probe_delay
        self._probe_delay = min(self._probe_delay * 2, PROBE_RETRY_MAX_S)
        self._set('degraded', reason)

    def _run_probe(self) -> None:
        try:
            self._outcome = (self.generation_probe(),)
        except Exception:  # a dead probe thread must not freeze the state
            log.exception('Unexpected failure probing the local model')
            self._outcome = (health.GENERATION_FAILED,)

    def _set(self, state: str, reason: str | None = None) -> None:
        if (state, reason) == self._state:
            return
        self._state = (state, reason)
        self._published_at = None
        log.log(logging.WARNING if state == 'degraded' else logging.INFO,
                'Local model %s: %s%s', self.model, state, f' ({reason})' if reason else '')

    def _publish(self, now: float) -> None:
        if self._published_at is not None and now - self._published_at < PUBLISH_EVERY_S:
            return
        try:
            health.write_health(*self._state, self.model, path=self.health_path, checked_at=self._checked_at)
        except OSError as exc:  # a reader may hold the file; retried next tick
            log.warning('Unable to publish local model health (%s)', type(exc).__name__)
            return
        self._published_at = now


def main() -> None:
    load_settings()  # Telegram credentials remain in the local .env only.
    env = local_environment(dict(os.environ))
    log_dir = PROJECT_ROOT / 'logs'
    log_dir.mkdir(exist_ok=True)
    handler = RotatingFileHandler(log_dir / 'local-services.log', maxBytes=500_000,
                                 backupCount=2, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    # Separate from JARVIS's own IPC socket; prevents duplicate supervisors.
    guard = SingleInstanceGuard(48766)
    if not guard.acquire():
        return
    install = Path(os.environ['LOCALAPPDATA']) / 'Programs/Ollama'
    ollama = install / 'ollama.exe'
    runners = (install / 'lib/ollama/llama-server.exe', install / 'llama-server.exe')
    services = (
        OllamaService([str(ollama), 'serve'], f'{OLLAMA_URL}/api/tags', log_dir, env=env,
                      model=env['OLLAMA_MODEL'],
                      binary_present=lambda: any(path.is_file() for path in runners)),
        ManagedService('telegram-local', [sys.executable, '-u', str(PROJECT_ROOT / 'run_telegram.py')],
                       'http://127.0.0.1:8642/api/health', log_dir, env=env),
    )
    log.info('Local-only services supervisor started')
    try:
        while True:
            for service in services:
                service.check(time.monotonic())
            time.sleep(5)
    finally:
        guard.release()


if __name__ == '__main__':
    main()
