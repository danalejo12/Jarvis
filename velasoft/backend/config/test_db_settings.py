import os
from importlib import reload
from unittest.mock import patch

from django.test import SimpleTestCase


class DatabaseSettingsTests(SimpleTestCase):
    def test_default_database_engine_is_postgresql(self):
        with patch.dict(os.environ, {}, clear=True):
            import config.settings as settings
            reload(settings)
            self.assertEqual(settings.DATABASES["default"]["ENGINE"], "django.db.backends.postgresql")
            self.assertEqual(settings.DATABASES["default"]["NAME"], "velasoft")
            self.assertEqual(settings.DATABASES["default"]["USER"], "velasoft")
            self.assertEqual(settings.DATABASES["default"]["PASSWORD"], "")
            self.assertEqual(settings.DATABASES["default"]["HOST"], "db")
            self.assertEqual(settings.DATABASES["default"]["PORT"], "5432")

    def test_db_engine_env_override_is_honored(self):
        with patch.dict(os.environ, {"DB_ENGINE": "django.db.backends.sqlite3"}, clear=True):
            import config.settings as settings
            reload(settings)
            self.assertEqual(settings.DATABASES["default"]["ENGINE"], "django.db.backends.sqlite3")
