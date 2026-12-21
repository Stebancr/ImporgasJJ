"""Durable, consent-bound completion notification using the existing CRM transport."""
import hashlib
import logging
import uuid
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

from crmChat.models import ChatMessage, ChatAttachment, ChatSession, ChannelIdentity, QuickReply, ChannelIntegration
from crmChat.attachment_validation import validate_chat_upload
from crmChat.realtime import publish_crm_event
from .models import VisitaTecnica

logger = logging.getLogger(__name__)


def set_status(visit, state, reason=''):
    visit.whatsapp_notificacion_estado = state
    visit.whatsapp_notificacion_error = reason
    visit.save(update_fields=['whatsapp_notificacion_estado', 'whatsapp_notificacion_error'])


def enqueue(visit_id):
    try:
        send_notification.delay(visit_id)
    except Exception:
        logger.warning('Visit WhatsApp queue unavailable id=%s', visit_id)


@transaction.atomic
def queue_notification(visit_id):
    visit = VisitaTecnica.objects.select_for_update().get(pk=visit_id)
    if visit.whatsapp_notificacion_estado in ('enviada', 'procesando', 'incierta'):
        return
    if not visit.whatsapp_authorized_at or visit.whatsapp_revoked_at:
        set_status(visit, 'manual', 'Pendiente de autorización del cliente.')
        return
    if visit.whatsapp_attempts >= 3:
        return
    if visit.estado != VisitaTecnica.ESTADO_FINALIZADA or not visit.pdf_final:
        return
    if not visit.whatsapp_operation_id:
        visit.whatsapp_operation_id = uuid.uuid4()
        visit.save(update_fields=['whatsapp_operation_id'])
    set_status(visit, 'pendiente')
    transaction.on_commit(lambda: enqueue(visit_id), robust=True)


def matching_session(phone):
    from .views import _normalized_colombian_phone
    from crmChat.apps.whatsapp_web.jids import normalize_user_jid
    sessions = ChatSession.objects.select_related('integration', 'contact').filter(
        channel='whatsapp_web', status__in=['bot', 'waiting', 'active'],
        integration__active=True, integration__connection_status='connected',
        last_customer_message_at__gte=timezone.now() - timedelta(hours=24),
    ).order_by('-last_customer_message_at')
    matches = []
    for session in sessions:
        if not session.contact or _normalized_colombian_phone(session.contact.phone) != phone:
            continue
        identity = ChannelIdentity.objects.filter(integration=session.integration,
            contact=session.contact, external_id=session.external_thread_id).first()
        if not identity:
            continue
        canonical = normalize_user_jid(session.external_thread_id)
        profile = identity.profile_data or {}
        aliases = {normalize_user_jid(item) for item in profile.get('jid_aliases', [])}
        aliases.add(canonical)
        reply = normalize_user_jid(profile.get('reply_jid')) or canonical
        if f'{phone}@s.whatsapp.net' not in aliases or reply not in aliases:
            continue
        if reply.endswith('@s.whatsapp.net') and reply != f'{phone}@s.whatsapp.net':
            continue
        if session.messages.filter(sender_type='user', direction='inbound', external_message_id__isnull=False).exists():
            matches.append(session)
    if len({(s.contact_id, s.integration_id) for s in matches}) != 1:
        return None
    return matches[0]


@shared_task(name='AppVisits.whatsapp_notifications.send_notification')
def send_notification(visit_id):
    from .views import _normalized_colombian_phone, _pdf_source_hash
    from crmChat.apps.meta.services import dispatch_outbound_message
    with transaction.atomic():
        visit = VisitaTecnica.objects.select_for_update().select_related('cliente').get(pk=visit_id)
        if visit.whatsapp_notificacion_estado != 'pendiente':
            return
        if (visit.whatsapp_last_attempt and visit.whatsapp_attempts
                and visit.whatsapp_last_attempt > timezone.now() - timedelta(minutes=2 ** min(visit.whatsapp_attempts, 3))):
            return
        phone = _normalized_colombian_phone(visit.cliente.telefono)
        if not phone or phone != visit.whatsapp_authorized_phone or not visit.whatsapp_authorized_at or visit.whatsapp_revoked_at:
            set_status(visit, 'manual', 'Número o autorización no verificable.')
            return
        session = matching_session(phone)
        if not session:
            integrations = list(ChannelIntegration.objects.filter(
                channel='whatsapp_web', active=True, connection_status='connected')[:2])
            if len(integrations) != 1:
                set_status(visit, 'manual', 'Gateway desconectado o cuenta de WhatsApp ambigua.')
                return
            from crmChat.apps.whatsapp_web.services import gateway_request
            try:
                result = gateway_request('/internal/whatsapp/check-number/', {
                    'connection_id': integrations[0].external_account_id, 'phone': phone,
                }).get('status')
            except Exception:
                result = 'temporary_error'
            if result == 'temporary_error' and visit.whatsapp_attempts < 2:
                visit.whatsapp_attempts += 1
                visit.whatsapp_last_attempt = timezone.now()
                visit.save(update_fields=['whatsapp_attempts', 'whatsapp_last_attempt'])
                set_status(visit, 'pendiente', 'Verificación temporalmente indisponible.')
                return
            reasons = {
                'confirmed': 'Cuenta encontrada. Solicita una nueva interacción antes de enviar.',
                'not_registered': 'El número no tiene una cuenta de WhatsApp confirmada.',
                'invalid_number': 'Número inválido.',
                'disconnected': 'Gateway desconectado.',
                'temporary_error': 'Error temporal de verificación. Reintenta más tarde.',
            }
            set_status(visit, 'manual', reasons.get(result, 'No se pudo verificar la cuenta de WhatsApp.'))
            return
        legacy = ChatMessage.objects.filter(metadata__origin='visit_completion', metadata__visit_id=visit.pk).exclude(
            client_message_id=str(visit.whatsapp_operation_id)).exists()
        if legacy and not visit.whatsapp_sent_at:
            set_status(visit, 'incierta', 'Existe una notificación anterior. Verifica la conversación.')
            return
        message = ChatMessage.objects.filter(client_message_id=str(visit.whatsapp_operation_id)).first()
        if message:
            if message.session_id != session.pk:
                set_status(visit, 'incierta', 'La conversación original cambió.')
                return
            if message.status in ('sent', 'delivered', 'read'):
                set_status(visit, 'enviada')
                return
            if message.status in ('processing', 'failed'):
                set_status(visit, 'incierta', 'Verifica el envío anterior antes de repetir.')
                return
        else:
            try:
                if (visit.estado != VisitaTecnica.ESTADO_FINALIZADA or visit.pdf_estado != 'generado'
                        or not visit.pdf_final or visit.pdf_source_hash != _pdf_source_hash(visit)):
                    raise ValueError('PDF no vigente')
                limit = getattr(settings, 'CRM_ATTACHMENT_MAX_BYTES', 25 * 1024 * 1024)
                with visit.pdf_final.open('rb') as source:
                    content = source.read(limit + 1)
                if len(content) != visit.pdf_bytes or hashlib.sha256(content).hexdigest() != visit.pdf_sha256:
                    raise ValueError('PDF no íntegro')
                filename = f'Informe_Visita_{visit.pk}.pdf'
                upload = SimpleUploadedFile(filename, content, content_type='application/pdf')
                validate_chat_upload(upload)
            except Exception:
                set_status(visit, 'error', 'PDF no disponible o inválido.')
                return
            values = {
                'nombre_cliente': visit.cliente.nombre,
                'numero_visita': visit.numero_tarea,
                'fecha_visita': visit.fecha.strftime('%d/%m/%Y'),
                'tipo_visita': visit.get_tipo_tarea_display(),
            }
            from .maintenance import INSTALLATIONS, technician_name
            values['nombre_tecnico'] = technician_name(visit)
            default = (
                '¡Hola, {{nombre_cliente}}! 😊\n\n'
                '✅ *¡Ya realizamos tu visita técnica!*\n\n'
                '📋 Visita: {{numero_visita}}\n'
                '🔧 Servicio: {{tipo_visita}}\n'
                '📅 Fecha: {{fecha_visita}}\n'
                '👷 Técnico: {{nombre_tecnico}}\n\n'
                '📎 Te compartimos el informe técnico adjunto para que puedas consultarlo cuando lo necesites.\n\n'
                '🛠️ Recuerda realizar el mantenimiento preventivo periódico de tu equipo. Si tienes dudas, estamos para ayudarte.\n\n'
                '¡Gracias por confiar en ImporGas JJ! 💙'
            )
            template_name = 'Visita técnica finalizada'
            if visit.tipo_tarea in INSTALLATIONS or visit.tipo_tarea.startswith('instalacion_'):
                report = visit.reporte
                values['equipo'] = report.equipo_otro if report.equipo == 'otro' else report.get_equipo_display()
                values['fecha_instalacion'] = values['fecha_visita']
                template_name = 'Instalación completada'
                default = (
                    '¡Hola, {{nombre_cliente}}! 😊\n\n'
                    '✅ *¡Ya realizamos tu visita técnica y la instalación de tu {{equipo}}!*\n\n'
                    '📋 Visita: {{numero_visita}}\n'
                    '📅 Fecha de instalación: {{fecha_instalacion}}\n'
                    '👷 Técnico: {{nombre_tecnico}}\n\n'
                    '📎 Adjuntamos el informe técnico para que lo tengas a mano.\n\n'
                    '🛠️ Recuerda realizar el mantenimiento preventivo anual para cuidar tu equipo y favorecer su buen funcionamiento. '
                    'Cuando llegue el momento, estaremos encantados de ayudarte a agendarlo.\n\n'
                    '¡Gracias por elegir ImporGas JJ! 💙'
                )
            templates = list(QuickReply.objects.filter(active=True, name=template_name))
            templates = [template for template in templates if 'whatsapp_web' in template.channels]
            text = templates[0].text if len(templates) == 1 else default
            for key, value in values.items():
                text = text.replace('{{' + key + '}}', str(value))
            if '{{' in text or '}}' in text:
                set_status(visit, 'error', 'La plantilla contiene variables no admitidas.')
                return
            message = ChatMessage.objects.create(session=session, text=text, sender_type='agent',
                direction='outbound', status='queued', message_type='document',
                client_message_id=str(visit.whatsapp_operation_id),
                metadata={'origin': 'visit_completion', 'visit_id': visit.pk})
            # Reuse immutable, integrity-checked report, without creating another media file.
            ChatAttachment.objects.create(message=message, file=visit.pdf_final.name,
                original_name=filename, mime_type='application/pdf', size=len(content),
                metadata={'protected': True, 'sha256': visit.pdf_sha256, 'state': 'stored'})
        visit.whatsapp_attempts += 1
        visit.whatsapp_last_attempt = timezone.now()
        visit.save(update_fields=['whatsapp_attempts', 'whatsapp_last_attempt'])
        set_status(visit, 'procesando')
    try:
        dispatch_outbound_message(message)
        message.refresh_from_db()
        if message.status not in ('sent', 'delivered', 'read') or not message.external_message_id:
            raise RuntimeError('Missing confirmation')
        VisitaTecnica.objects.filter(pk=visit_id).update(whatsapp_notificacion_estado='enviada',
            whatsapp_notificacion_error='', whatsapp_sent_at=timezone.now())
    except Exception:
        VisitaTecnica.objects.filter(pk=visit_id).update(whatsapp_notificacion_estado='incierta',
            whatsapp_notificacion_error='No se confirmó el envío. Verifica el CRM antes de reenviar.')
    finally:
        try:
            publish_crm_event('message.updated', session_id=session.pk, message_id=message.pk)
        except Exception:
            logger.warning('Visit CRM event unavailable id=%s', visit_id)


@shared_task(name='AppVisits.whatsapp_notifications.recover_pending')
def recover_pending():
    now = timezone.now()
    for visit in VisitaTecnica.objects.filter(whatsapp_notificacion_estado='pendiente').order_by('pk')[:100]:
        if (visit.whatsapp_last_attempt is None or
                visit.whatsapp_last_attempt <= now - timedelta(minutes=2 ** min(visit.whatsapp_attempts, 3))):
            enqueue(visit.pk)
    stalled = VisitaTecnica.objects.filter(
        whatsapp_notificacion_estado__in=['procesando', 'incierta'],
        whatsapp_last_attempt__lt=now - timedelta(minutes=10))
    for visit in stalled:
        message = ChatMessage.objects.filter(client_message_id=str(visit.whatsapp_operation_id)).first()
        if message and message.status in ('sent', 'delivered', 'read') and message.external_message_id:
            VisitaTecnica.objects.filter(pk=visit.pk, whatsapp_operation_id=visit.whatsapp_operation_id).update(
                whatsapp_notificacion_estado='enviada', whatsapp_notificacion_error='',
                whatsapp_sent_at=message.external_timestamp or now)
        elif visit.whatsapp_notificacion_estado == 'procesando':
            VisitaTecnica.objects.filter(pk=visit.pk, whatsapp_operation_id=visit.whatsapp_operation_id,
                whatsapp_notificacion_estado='procesando').update(
                whatsapp_notificacion_estado='incierta',
                whatsapp_notificacion_error='Verifica el CRM antes de repetir.')
