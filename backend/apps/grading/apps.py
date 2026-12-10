from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _install_builtin_presets(sender, using="default", **kwargs):
    from .builtin import ensure_builtin_presets

    ensure_builtin_presets(using=using)


class GradingConfig(AppConfig):
    name = "apps.grading"
    label = "grading"

    def ready(self) -> None:
        # Runs after every `migrate` (and after test-database flushes), so the
        # built-in presets always exist. `sender=self` fires it once per migrate.
        post_migrate.connect(_install_builtin_presets, sender=self, dispatch_uid="grading_builtin_presets")
