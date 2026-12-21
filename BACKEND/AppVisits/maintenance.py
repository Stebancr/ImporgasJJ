"""Durable visit confirmations and equipment maintenance reminders."""
import calendar
import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crmChat.models import ChatMessage, ChannelIntegration, QuickReply
from crmChat.apps.whatsapp_web.services import gateway_request
from crmChat.apps.meta.services import dispatch_outbound_message
from crmChat.realtime import publish_crm_event
from .models import InstalledEquipment, VisitAutomation, VisitaTecnica
from .whatsapp_notifications import matching_session

logger = logging.getLogger(__name__)
BOGOTA = ZoneInfo('America/Bogota')
INSTALLATIONS = {'instalacion_calentador', 'instalacion_secadora'}
MAINTENANCE = {'mantenimiento_calentador', 'mantenimiento_estufa', 'mantenimiento_acumulacion', 'mantenimiento_turco', 'revision_periodica'}
UNSENT = ('pending', 'waiting', 'failed')


def anniversary(day, years=1):
    year = day.year + years
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def due_datetime(day):
    return datetime.combine(day, time(9), tzinfo=BOGOTA)


def enabled():
    return getattr(settings, 'VISIT_WHATSAPP_AUTOMATION_ENABLED', False)


def enqueue(pk):
    if enabled():
        try:
            send_automation.delay(pk)
        except Exception:
            logger.warning('Visit automation queue unavailable id=%s', pk)


def snapshot(visit):
    return {'date': visit.fecha.isoformat(), 'time': visit.hora.isoformat(),
            'technician': visit.tecnico_id, 'service': visit.tipo_tarea, 'address': visit.cliente.direccion}


@transaction.atomic
def record_schedule(visit_id):
    visit = VisitaTecnica.objects.select_for_update().get(pk=visit_id)
    events = visit.automations.filter(kind__in=['scheduled', 'updated'])
    if visit.estado in ('cancelada', 'finalizada'):
        events.filter(status__in=UNSENT).update(status='cancelled', error='Visita cerrada.')
        return None
    current = snapshot(visit)
    previous = events.first()
    if previous and previous.snapshot == current and previous.status != 'cancelled':
        return previous
    events.filter(status__in=UNSENT).update(status='cancelled', error='Agendamiento reemplazado.')
    event = VisitAutomation.objects.create(visit=visit, kind='updated' if previous else 'scheduled',
        event_key=f'visit:{visit.pk}:schedule:{events.count() + 1}', snapshot=current, due_at=timezone.now())
    transaction.on_commit(lambda: enqueue(event.pk), robust=True)
    return event


def ensure_reminder(equipment):
    event, _ = VisitAutomation.objects.get_or_create(event_key=f'equipment:{equipment.pk}:cycle:{equipment.cycle}', defaults={
        'visit': equipment.installation_visit, 'equipment': equipment, 'kind': 'maintenance',
        'due_at': due_datetime(equipment.next_maintenance_on),
        'snapshot': {'cycle': equipment.cycle},
    })
    return event


@transaction.atomic
def record_completion(visit_id):
    visit = VisitaTecnica.objects.select_for_update().select_related('cliente').get(pk=visit_id)
    if visit.estado != 'finalizada' or visit.pdf_estado != 'generado' or not visit.pdf_final:
        return
    visit.automations.filter(kind__in=['scheduled', 'updated'], status__in=UNSENT).update(status='cancelled', error='Visita finalizada.')
    if visit.tipo_tarea in INSTALLATIONS or visit.tipo_tarea.startswith('instalacion_'):
        report = visit.reporte
        equipment, _ = InstalledEquipment.objects.get_or_create(installation_visit=visit, defaults={
            'cliente': visit.cliente, 'equipment_type': (report.equipo_otro or report.get_equipo_display()) if report.equipo == 'otro' else report.get_equipo_display(),
            'address': visit.cliente.direccion, 'installed_on': visit.fecha,
            'next_maintenance_on': anniversary(visit.fecha),
        })
        ensure_reminder(equipment)
    elif visit.equipo_mantenimiento_id and (visit.tipo_tarea in MAINTENANCE or visit.tipo_tarea.startswith('mantenimiento_')):
        equipment = InstalledEquipment.objects.select_for_update().get(pk=visit.equipo_mantenimiento_id)
        if not equipment.active or equipment.cliente_id != visit.cliente_id:
            return
        if visit.fecha < equipment.installed_on or (equipment.last_maintenance_on and visit.fecha <= equipment.last_maintenance_on):
            return
        equipment.reminders.filter(status__in=UNSENT).update(status='cancelled', error='Mantenimiento realizado.')
        equipment.last_maintenance_on = visit.fecha
        equipment.next_maintenance_on = anniversary(visit.fecha, equipment.maintenance_interval_years)
        equipment.cycle += 1
        equipment.save(update_fields=['last_maintenance_on', 'next_maintenance_on', 'cycle'])
        ensure_reminder(equipment)


def technician_name(visit):
    if not visit.tecnico:
        return 'Pendiente de asignación'
    return visit.tecnico.usuario_rel.nombre_completo if visit.tecnico.usuario_rel else visit.tecnico.usuario


def render_text(event):
    visit = event.visit
    if event.kind in ('maintenance', 'maintenance_resend'):
        equipment = event.equipment
        name = 'Recordatorio de mantenimiento anual'
        default = (
            '¡Hola, {{nombre_cliente}}! 😊\n\n'
            '🛠️ *¡Es momento de cuidar tu {{equipo}}!*\n\n'
            'Tu última atención fue el {{fecha_ultima_atencion}}. Recuerda realizar el mantenimiento preventivo '
            'para ayudar a conservar el buen funcionamiento de tu equipo.\n\n'
            '📲 Responde a este mensaje y con gusto te ayudaremos a agendar tu mantenimiento anual.\n\n'
            '¡Gracias por confiar en ImporGas JJ! 💙'
        )
        values = {'nombre_cliente': equipment.cliente.nombre, 'equipo': equipment.equipment_type,
                  'fecha_ultima_atencion': (equipment.last_maintenance_on or equipment.installed_on).strftime('%d/%m/%Y')}
    else:
        name = 'Visita técnica agendada' if event.kind == 'scheduled' else 'Visita técnica actualizada'
        verb = 'agendada' if event.kind == 'scheduled' else 'actualizada'
        default = (
            '¡Hola, {{nombre_cliente}}! 😊\n\n'
            f'✅ *¡Tu visita técnica ya está {verb}!*\n\n'
            'Te compartimos los detalles:\n'
            '📋 Visita: {{numero_visita}}\n'
            '🔧 Servicio: {{tipo_servicio}}\n'
            '📅 Fecha: {{fecha_visita}}\n'
            '🕒 Hora: {{hora_visita}}\n'
            '👷 Técnico: {{nombre_tecnico}}\n'
            '📍 Dirección: {{direccion}}\n\n'
            'Si necesitas ayuda, puedes responder a este mensaje.\n'
            '¡Gracias por confiar en ImporGas JJ! 💙'
        )
        values = {'nombre_cliente': visit.cliente.nombre, 'numero_visita': visit.numero_tarea,
                  'tipo_servicio': visit.get_tipo_tarea_display(), 'nombre_tecnico': technician_name(visit),
                  'fecha_visita': visit.fecha.strftime('%d/%m/%Y'), 'hora_visita': visit.hora.strftime('%H:%M'),
                  'direccion': visit.cliente.direccion}
    templates = [t for t in QuickReply.objects.filter(name=name, active=True) if 'whatsapp_web' in t.channels]
    text = templates[0].text if len(templates) == 1 else default
    for key, value in values.items():
        text = text.replace('{{' + key + '}}', str(value))
    if '{{' in text or '}}' in text:
        raise ValueError('Plantilla inválida')
    return text


def transition(event, status, error='', *, delay=None):
    event.status = status
    event.error = error
    event.next_attempt = timezone.now() + delay if delay else None
    event.save(update_fields=['status', 'error', 'next_attempt'])


def authorized(event):
    from .views import _normalized_colombian_phone
    visit = event.visit
    if event.kind in ('maintenance', 'maintenance_resend'):
        equipment = event.equipment
        phone = _normalized_colombian_phone(equipment.cliente.telefono)
        return phone if (equipment.reminders_enabled and equipment.authorized_at and not equipment.revoked_at
                         and phone == equipment.authorized_phone) else None
    phone = _normalized_colombian_phone(visit.cliente.telefono)
    return phone if (visit.whatsapp_authorized_at and not visit.whatsapp_revoked_at
                     and phone == visit.whatsapp_authorized_phone) else None


@shared_task(name='AppVisits.maintenance.send_automation')
def send_automation(pk):
    if not enabled():
        return
    with transaction.atomic():
        event = VisitAutomation.objects.select_for_update().get(pk=pk)
        now = timezone.now()
        if event.status not in ('pending', 'waiting') or event.due_at > now or (event.next_attempt and event.next_attempt > now):
            return
        visit = event.visit
        if visit is None:
            transition(event, 'cancelled', 'Visita eliminada.')
            return
        if event.kind in ('maintenance', 'maintenance_resend'):
            equipment = event.equipment
            if not equipment.active or equipment.cycle != event.snapshot.get('cycle'):
                transition(event, 'cancelled', 'Equipo retirado o ciclo reemplazado.')
                return
        elif visit.estado in ('cancelada', 'finalizada') or snapshot(visit) != event.snapshot:
            transition(event, 'cancelled', 'Agendamiento reemplazado o cerrado.')
            return
        phone = authorized(event)
        if not phone:
            transition(event, 'waiting', 'Autorización pendiente o revocada.', delay=timedelta(hours=24))
            return
        session = matching_session(phone)
        if not session:
            integrations = list(ChannelIntegration.objects.filter(channel='whatsapp_web', active=True,
                connection_status='connected', external_account_id=settings.WHATSAPP_GATEWAY_CONNECTION_ID)[:2])
            reason = 'Gateway desconectado.'
            if len(integrations) == 1:
                try:
                    result = gateway_request('/internal/whatsapp/check-number/', {'connection_id': integrations[0].external_account_id, 'phone': phone})
                    reason = {'confirmed': 'Pendiente de nueva interacción con el cliente.', 'not_registered': 'Número sin WhatsApp confirmado.',
                              'invalid_number': 'Número inválido.', 'disconnected': 'Gateway desconectado.'}.get(result.get('status'), 'Verificación temporalmente indisponible.')
                except Exception:
                    reason = 'Verificación temporalmente indisponible.'
            event.attempts += 1
            event.last_attempt = now
            event.save(update_fields=['attempts', 'last_attempt'])
            transition(event, 'waiting', reason, delay=timedelta(minutes=min(1440, 15 * 2 ** min(event.attempts, 6))))
            return
        if session.integration.external_account_id != settings.WHATSAPP_GATEWAY_CONNECTION_ID:
            transition(event, 'waiting', 'Cuenta de WhatsApp no configurada.', delay=timedelta(hours=1))
            return
        try:
            text = render_text(event)
        except ValueError:
            transition(event, 'failed', 'Plantilla inválida.')
            return
        message, created = ChatMessage.objects.get_or_create(client_message_id=str(event.operation_id), defaults={
            'session': session, 'text': text, 'sender_type': 'agent', 'direction': 'outbound',
            'status': 'queued', 'message_type': 'text', 'metadata': {'origin': 'visit_automation', 'automation_id': event.pk, 'visit_id': visit.pk},
        })
        if not created:
            transition(event, 'uncertain', 'Verifica la operación previa en el CRM.')
            return
        event.attempts += 1
        event.last_attempt = now
        event.save(update_fields=['attempts', 'last_attempt'])
        transition(event, 'processing')
    # Re-read the authorization and schedule immediately before entering the transport.
    fresh = VisitAutomation.objects.get(pk=pk)
    current = fresh.visit
    if fresh.kind in ('maintenance', 'maintenance_resend'):
        current_valid = fresh.equipment.active and fresh.equipment.cycle == fresh.snapshot.get('cycle')
    else:
        current_valid = current is not None and current.estado not in ('cancelada', 'finalizada') and snapshot(current) == fresh.snapshot
    if not current_valid or not authorized(fresh):
        VisitAutomation.objects.filter(pk=pk, status='processing').update(status='cancelled', error='Autorización o programación modificada antes de enviar.')
        ChatMessage.objects.filter(pk=message.pk, status='queued').update(status='failed')
        return
    try:
        dispatch_outbound_message(message)
        message.refresh_from_db()
        if not message.external_message_id or message.status not in ('sent', 'delivered', 'read'):
            raise RuntimeError('Unconfirmed delivery')
    except Exception:
        VisitAutomation.objects.filter(pk=pk, status='processing').update(status='uncertain', error='Entrega incierta. Revisa el CRM antes de repetir.')
    else:
        VisitAutomation.objects.filter(pk=pk, status='processing').update(status='sent', sent_at=timezone.now(), error='')
    try:
        publish_crm_event('message.updated', session_id=session.pk, message_id=message.pk)
    except Exception:
        logger.warning('Visit automation CRM event unavailable id=%s', pk)


@shared_task(name='AppVisits.maintenance.recover_automations')
def recover_automations():
    if not enabled():
        return
    from django.db.models import Q
    now = timezone.now()
    for event in VisitAutomation.objects.filter(status__in=['processing', 'uncertain'], last_attempt__lt=now - timedelta(minutes=10))[:100]:
        message = ChatMessage.objects.filter(client_message_id=str(event.operation_id), status__in=['sent', 'delivered', 'read']).exclude(external_message_id__isnull=True).exclude(external_message_id='').first()
        if message:
            VisitAutomation.objects.filter(pk=event.pk, status__in=['processing', 'uncertain']).update(status='sent', sent_at=message.external_timestamp or now, error='')
        elif event.status == 'processing':
            VisitAutomation.objects.filter(pk=event.pk, status='processing').update(status='uncertain', error='Verifica el CRM antes de repetir.')
    due = VisitAutomation.objects.filter(status__in=['pending', 'waiting'], due_at__lte=now).filter(Q(next_attempt__isnull=True) | Q(next_attempt__lte=now)).order_by('due_at', 'pk')
    for pk in due.values_list('pk', flat=True)[:100]:
        enqueue(pk)
