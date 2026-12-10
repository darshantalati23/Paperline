"""Administrator routes of the attempts module (mounted under /api/admin/).

Monitoring, close, force-submit and the event timeline live in the integrity
module; they are included here because the project URL map mounts only the
attempts and results URL modules."""

from apps.integrity import urls_admin as integrity_urls

urlpatterns = [*integrity_urls.urlpatterns]
