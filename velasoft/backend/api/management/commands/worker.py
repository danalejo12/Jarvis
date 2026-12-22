import time

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections

from api.services import run_one


class Command(BaseCommand):
    help = "Consume persisted consultation jobs without tools or automatic retries."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Recover stale jobs and process at most one pending job.")
        parser.add_argument("--poll-seconds", type=float, default=2)

    def handle(self, *args, **options):
        failures = 0
        delay = max(0.1, min(options["poll_seconds"], 30))
        try:
            while True:
                close_old_connections()
                try:
                    processed = run_one()
                    failures = 0
                except OperationalError:
                    failures += 1
                    self.stderr.write(f"Base de datos ocupada o no disponible; intento {failures}/3. Las consultas reclamadas no se repiten.")
                    if failures >= 3:
                        raise CommandError("Worker detenido tras tres errores consecutivos de base de datos.") from None
                    time.sleep(delay)
                    continue
                if options["once"]:
                    return
                if not processed:
                    time.sleep(delay)
        except KeyboardInterrupt:
            self.stdout.write("Worker detenido. Las consultas interrumpidas se recuperan sin reintento.")
