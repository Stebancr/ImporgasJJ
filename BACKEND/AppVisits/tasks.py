# Celery discovers this module automatically.
from .whatsapp_notifications import send_notification, recover_pending  # noqa: F401
from .maintenance import send_automation, recover_automations  # noqa: F401
