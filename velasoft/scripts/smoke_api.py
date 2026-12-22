"""Reproducible live HTTP smoke test with an isolated disposable SQLite DB.

No paid API calls; credentials are generated in memory for this test only.
Verifies real sockets, sessions, CSRF, persistence across restart and honest
provider-unavailable behavior. Run with the VelaSoft Python environment.
"""
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parent.parent


def require(response, code):
    if response.status_code != code:
        raise AssertionError(f"{response.request.method} {response.request.url.path}: expected {code}, got {response.status_code}: {response.text[:300]}")
    return response.json()


def stop_server(running):
    if running.poll() is not None:
        return
    if os.name == "nt":
        killer = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32/taskkill.exe"
        subprocess.run([str(killer), "/PID", str(running.pid), "/T", "/F"], capture_output=True, timeout=10, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        running.terminate()
    running.wait(timeout=10)


def main():
    with tempfile.TemporaryDirectory(prefix="velasoft-smoke-") as directory:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        password = secrets.token_urlsafe(24)
        environment = {**os.environ, "VELASOFT_DATA_DIR": directory,
                       "VELASOFT_ADMIN_USER": "smoke-ceo",
                       "VELASOFT_ADMIN_PASSWORD": password,
                       "DJANGO_DEBUG": "true", "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
                       "DJANGO_SECURE_COOKIES": "false", "DATABASE_ENGINE": "sqlite",
                       "LLM_API_KEY": "", "LLM_MODEL": "", "LLM_ENGINE": "api",
                       "LLM_ALLOW_API": "false", "CLI_ENABLED": "false"}
        for command in (["migrate", "--noinput"], ["bootstrap"]):
            subprocess.run([sys.executable, "manage.py", *command], cwd=ROOT / "backend",
                           env=environment, check=True, capture_output=True, text=True)
        process = None
        logfile = open(Path(directory) / "server.log", "w", encoding="utf-8")

        def start():
            running = subprocess.Popen([sys.executable, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
                                       cwd=ROOT / "backend", env=environment, stdout=logfile, stderr=logfile)
            for _ in range(80):
                try:
                    if httpx.get(f"http://127.0.0.1:{port}/api/auth/csrf/", trust_env=False, timeout=1).status_code == 200:
                        return running
                except httpx.TransportError:
                    pass
                if running.poll() is not None:
                    raise RuntimeError("El servidor de pruebas terminó antes de estar listo.")
                time.sleep(0.1)
            stop_server(running)
            raise RuntimeError("La API no inició en el tiempo esperado.")

        def login(client):
            token = require(client.get("auth/csrf/"), 200)["csrfToken"]
            require(client.post("auth/login/", json={"username": "smoke-ceo", "password": password}, headers={"X-CSRFToken": token}), 200)
            client.headers["X-CSRFToken"] = require(client.get("auth/csrf/"), 200)["csrfToken"]

        try:
            process = start()
            with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/", trust_env=False) as client:
                require(client.get("dashboard/"), 403)
                require(client.post("auth/login/", json={"username": "smoke-ceo", "password": password}), 403)
                login(client)
                agents = require(client.get("agents/"), 200)
                assert len(agents) == 8
                project = require(client.post("projects/", json={"name": "Verificación HTTP temporal", "description": "Datos exclusivos de esta prueba; se eliminan al terminar.", "budget_tokens": 10000}), 201)
                task = require(client.post("tasks/", json={"project": project["id"], "agent": agents[0]["id"], "title": "Validar persistencia", "acceptance_criteria": "La API conserva los registros tras reiniciar.", "budget_tokens": 1000, "priority": 2}), 201)
                for status in ("READY", "RUNNING", "REVIEW"):
                    require(client.patch(f"tasks/{task['id']}/", json={"status": status}), 200)
                require(client.patch(f"tasks/{task['id']}/", json={"status": "COMPLETED"}), 400)
                require(client.patch(f"tasks/{task['id']}/", json={"status": "COMPLETED", "evidence": "Prueba HTTP del contrato; evidencia de esta prueba, no de un producto generado."}), 200)
                conversation = require(client.post("conversations/", json={"agent": agents[0]["id"], "project": project["id"]}), 201)
                require(client.post(f"conversations/{conversation['id']}/messages/", json={"content": "No debe inventarse respuesta sin proveedor"}), 503)
                assert require(client.get(f"conversations/{conversation['id']}/messages/"), 200) == []
                assert require(client.get("activity/"), 200)
                require(client.post("auth/logout/"), 200)
                require(client.get("projects/"), 403)
            stop_server(process)
            process = start()
            with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/", trust_env=False) as client:
                login(client)
                assert require(client.get("projects/"), 200)[0]["id"] == project["id"]
                assert require(client.get("tasks/"), 200)[0]["status"] == "COMPLETED"
                assert require(client.get("dashboard/"), 200)["tasks_completed"] == 1
        finally:
            if process and process.poll() is None:
                stop_server(process)
            logfile.close()
    print("PASS: HTTP real, CSRF, sesiones, ocho agentes, proyectos, tareas, evidencia, proveedor ausente, logout y persistencia tras reinicio. Base temporal eliminada.")


if __name__ == "__main__":
    main()
