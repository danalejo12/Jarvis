import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from api.staff import seed_staff


class Command(BaseCommand):
    help = "Create the local owner and eight staff; never reset an existing password."

    @transaction.atomic
    def handle(self, *args, **options):
        username = os.getenv("VELASOFT_ADMIN_USER", "").strip()
        password = os.getenv("VELASOFT_ADMIN_PASSWORD", "")
        if not username or len(username) > 150 or len(password) < 12:
            raise CommandError("Configura VELASOFT_ADMIN_USER y VELASOFT_ADMIN_PASSWORD (mínimo 12 caracteres).")
        user, created = get_user_model().objects.get_or_create(username=username)
        if created:
            user.set_password(password)
            user.is_staff = True
            user.save()
        seed_staff(user)
        self.stdout.write(self.style.SUCCESS("Propietario y ocho agentes preparados. La contraseña existente se conserva."))
