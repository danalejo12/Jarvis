"""Worker autónomo de JARVIS — punto de entrada para trabajo independiente.

Este script permite que JARVIS ejecute tareas de ingeniería de software
de forma autónoma usando opencode, sin intervención del usuario.

Uso:
    python autonomous_worker.py --proyecto "C:\\path\\to\\project" --tarea "Implementar feature X"
    python autonomous_worker.py --proyecto "C:\\path\\to\\project" --tarea-file task.txt
    python autonomous_worker.py --listar
    python autonomous_worker.py --status <session_id>
    python autonomous_worker.py --cancelar <session_id>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Añadir el directorio raíz al path para imports de JARVIS
_root = Path(__file__).resolve().parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from app.opencode.manager import OpenCodeManager


def main() -> None:
    parser = argparse.ArgumentParser(
        description="JARVIS Autonomous Worker — trabaja en proyectos usando opencode",
    )
    sub = parser.add_subparsers(dest="comando", help="Comando a ejecutar")

    # start
    start_p = sub.add_parser("start", help="Iniciar una tarea autónoma")
    start_p.add_argument("--proyecto", "-p", required=True, help="Ruta al proyecto")
    start_p.add_argument("--tarea", "-t", default="", help="Descripción de la tarea")
    start_p.add_argument("--tarea-file", "-f", help="Archivo con la tarea")
    start_p.add_argument("--tag", action="append", default=[], help="Tags para la sesión")

    # status
    status_p = sub.add_parser("status", help="Ver estado de sesiones")
    status_p.add_argument("session_id", nargs="?", help="ID de sesión específica")

    # log
    log_p = sub.add_parser("log", help="Ver log de una sesión")
    log_p.add_argument("session_id", help="ID de la sesión")
    log_p.add_argument("--lineas", "-n", type=int, default=50, help="Líneas a mostrar")

    # cancel
    cancel_p = sub.add_parser("cancel", help="Cancelar una sesión")
    cancel_p.add_argument("session_id", help="ID de la sesión")

    # list
    sub.add_parser("list", help="Listar todas las sesiones")

    # cleanup
    cleanup_p = sub.add_parser("cleanup", help="Limpiar sesiones viejas")
    cleanup_p.add_argument("--dias", type=int, default=30, help="Días de antigüedad")

    args = parser.parse_args()
    manager = OpenCodeManager()

    if args.comando == "start":
        tarea = args.tarea
        if args.tarea_file:
            tarea = Path(args.tarea_file).read_text(encoding="utf-8").strip()
        if not tarea:
            print("Error: se requiere --tarea o --tarea-file", file=sys.stderr)
            sys.exit(1)

        print(f"Iniciando opencode en: {args.proyecto}")
        print(f"Tarea: {tarea[:100]}...")
        print("Trabajando... (esto puede tomar un tiempo)")
        print()

        session = manager.run_task(args.proyecto, tarea, args.tag)
        print(f"\n{'='*60}")
        print(f"Estado: {session.status.value}")
        print(f"Sesión: {session.session_id}")
        if session.error:
            print(f"Error: {session.error}")
        if session.result_summary:
            print(f"\nResumen:\n{session.result_summary}")

    elif args.comando == "status":
        if args.session_id:
            session = manager.get_session(args.session_id)
            if session is None:
                print(f"Sesión no encontrada: {args.session_id}")
                sys.exit(1)
            print(f"Sesión: {session.session_id}")
            print(f"Estado: {session.status.value}")
            print(f"Proyecto: {session.project_path}")
            print(f"Tarea: {session.task}")
            if session.error:
                print(f"Error: {session.error}")
        else:
            sessions = manager.list_sessions()
            if not sessions:
                print("No hay sesiones registradas.")
            else:
                for s in sessions[:20]:
                    print(f"[{s.status.value}] {s.session_id} — {s.task[:60]}...")

    elif args.comando == "log":
        log_content = manager.get_session_log(args.session_id, tail=args.lineas)
        if log_content:
            print(log_content)
        else:
            print("(Log vacío)")

    elif args.comando == "cancel":
        if manager.cancel_session(args.session_id):
            print(f"Sesión {args.session_id} cancelada.")
        else:
            print(f"No se pudo cancelar la sesión {args.session_id}")

    elif args.comando == "list":
        sessions = manager.list_sessions()
        if not sessions:
            print("No hay sesiones registradas.")
        else:
            for s in sessions:
                print(f"[{s.status.value}] {s.session_id} — {s.project_path} — {s.task[:50]}...")

    elif args.comando == "cleanup":
        removed = manager.cleanup_completed(args.dias)
        print(f"Sesiones eliminadas: {removed}")

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
