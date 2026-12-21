"""Open a CRM thread for a visit without sending a WhatsApp message."""
from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import ValidationError

from crmChat.models import CRMContact, ChannelIdentity, ChannelIntegration, ChatSession, ChatAuditEvent
from crmChat.apps.whatsapp_web.jids import normalize_user_jid


@transaction.atomic
def open_visit_conversation(visit, actor):
    from .views import _normalized_colombian_phone
    phone = _normalized_colombian_phone(visit.cliente.telefono)
    if not phone:
        raise ValidationError({'error': 'Número colombiano inválido.'})
    jid = f'{phone}@s.whatsapp.net'
    integrations = list(ChannelIntegration.objects.select_for_update().filter(
        channel='whatsapp_web', active=True,
        external_account_id=settings.WHATSAPP_GATEWAY_CONNECTION_ID))
    if len(integrations) != 1:
        raise ValidationError({'error': 'No existe una cuenta de WhatsApp inequívoca.'})
    integration = integrations[0]
    identities = list(ChannelIdentity.objects.select_related('contact').filter(integration=integration))
    matches = [identity for identity in identities if (
        normalize_user_jid(identity.external_id) == jid or
        jid in {normalize_user_jid(alias) for alias in (identity.profile_data or {}).get('jid_aliases', [])})]
    contact_ids = {identity.contact_id for identity in matches}
    if len(contact_ids) > 1:
        raise ValidationError({'error': 'La identidad de WhatsApp requiere revisión.'})
    if matches:
        contact = matches[0].contact
        if _normalized_colombian_phone(contact.phone) != phone:
            raise ValidationError({'error': 'El teléfono del contacto no coincide.'})
        sessions = list(ChatSession.objects.select_for_update().filter(
            channel='whatsapp_web', integration=integration, contact=contact,
            external_thread_id__in=[identity.external_id for identity in matches]).order_by('-updated_at'))
        active = [session for session in sessions if session.status != 'closed']
        if len(active) > 1:
            raise ValidationError({'error': 'Hay varias conversaciones activas; revisa el CRM.'})
        if active or sessions:
            return active[0] if active else sessions[0]
    else:
        if (not visit.whatsapp_authorized_at or visit.whatsapp_revoked_at
                or visit.whatsapp_authorized_phone != phone):
            raise ValidationError({'error': 'Registra la autorización del cliente antes de crear una conversación.'})
        if integration.connection_status != 'connected':
            raise ValidationError({'error': 'Gateway desconectado.'})
        try:
            from crmChat.apps.whatsapp_web.services import gateway_request
            result = gateway_request('/internal/whatsapp/check-number/', {
                'connection_id': integration.external_account_id, 'phone': phone})
        except Exception:
            raise ValidationError({'error': 'No se pudo consultar WhatsApp.'}) from None
        if result.get('status') != 'confirmed':
            raise ValidationError({'error': 'La cuenta de WhatsApp no está confirmada.'})
        contacts = [contact for contact in CRMContact.objects.select_for_update().exclude(phone='')
                    if _normalized_colombian_phone(contact.phone) == phone]
        if len(contacts) > 1:
            raise ValidationError({'error': 'Hay contactos duplicados para ese número.'})
        if contacts and ChannelIdentity.objects.filter(contact=contacts[0], integration=integration).exists():
            raise ValidationError({'error': 'El contacto tiene una identidad que requiere revisión.'})
        contact = contacts[0] if contacts else CRMContact.objects.create(name=visit.cliente.nombre, phone=phone)
        ChannelIdentity.objects.create(contact=contact, integration=integration, external_id=jid,
            profile_data={'jid_aliases': [jid], 'reply_jid': jid})
    session = ChatSession.objects.create(channel='whatsapp_web', integration=integration,
        contact=contact, external_thread_id=jid, user_name=contact.name, status='waiting')
    ChatAuditEvent.objects.create(actor=actor, action='visit.whatsapp_conversation_opened',
        details={'visit_id': visit.pk, 'session_id': session.pk})
    return session
