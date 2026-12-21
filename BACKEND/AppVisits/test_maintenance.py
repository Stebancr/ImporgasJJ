from datetime import date, time, timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.utils import timezone
from crmChat.models import ChannelIntegration, ChannelIdentity, CRMContact, ChatSession, ChatMessage
from .models import ClienteVisita, VisitaTecnica, ReporteVisita, InstalledEquipment, VisitAutomation
from .maintenance import anniversary, record_schedule, record_completion, send_automation, due_datetime
from .whatsapp_notifications import queue_notification, send_notification
from .views import _persist_visit_pdf


@override_settings(VISIT_WHATSAPP_AUTOMATION_ENABLED=True, WHATSAPP_GATEWAY_CONNECTION_ID='primary')
class AnnualMaintenanceTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        media = override_settings(MEDIA_ROOT=directory.name)
        media.enable()
        self.addCleanup(media.disable)
        self.customer = ClienteVisita.objects.create(nombre='Cliente prueba', telefono='3001112233', direccion='Calle ficticia')
        self.visit = VisitaTecnica.objects.create(cliente=self.customer, tipo_tarea='instalacion_calentador',
            fecha=date(2024, 2, 29), hora=time(9), whatsapp_authorized_phone='573001112233',
            whatsapp_authorized_at=timezone.now(), whatsapp_consent_source='Prueba')
        integration = ChannelIntegration.objects.create(name='Prueba', channel='whatsapp_web', external_account_id='primary',
            active=True, connection_status='connected')
        contact = CRMContact.objects.create(name=self.customer.nombre, phone='573001112233')
        ChannelIdentity.objects.create(contact=contact, integration=integration, external_id='573001112233@s.whatsapp.net',
            profile_data={'reply_jid': '573001112233@s.whatsapp.net'})
        self.session = ChatSession.objects.create(contact=contact, integration=integration, channel='whatsapp_web',
            external_thread_id='573001112233@s.whatsapp.net', last_customer_message_at=timezone.now(), status='active')
        ChatMessage.objects.create(session=self.session, text='Hola', sender_type='user', direction='inbound', external_message_id='inbound-1')

    def complete(self, visit):
        ReporteVisita.objects.create(visita=visit, persona_atiende='Cliente', equipo='calentador', ubicacion_equipo='cocina',
            motivo_servicio='Prueba', solucion_realizada='Prueba finalizada')
        return _persist_visit_pdf(visit.pk)

    @patch('crmChat.apps.whatsapp_web.services.gateway_request')
    def test_complete_cycle_via_gateway_mock(self, gateway):
        gateway.side_effect = [{'external_message_id': 'schedule'}, {'external_message_id': 'installation'}, {'external_message_id': 'reminder'}]
        event = record_schedule(self.visit.pk)
        self.assertEqual(record_schedule(self.visit.pk).pk, event.pk)
        send_automation(event.pk)
        send_automation(event.pk)
        event.refresh_from_db()
        self.assertEqual(event.status, 'sent')
        confirmation = ChatMessage.objects.get(client_message_id=str(event.operation_id))
        self.assertIn('¡Hola, Cliente prueba! 😊', confirmation.text)
        self.assertIn('📅 Fecha:', confirmation.text)
        self.assertIn('📋 Visita: #', confirmation.text)
        self.assertTrue(confirmation.text.endswith('💙 ¡Gracias por confiar en ImporGas JJ! 🧡'))
        self.assertIn('Pendiente de asignación', confirmation.text)
        self.assertNotIn('{{', confirmation.text)
        self.visit = self.complete(self.visit)
        record_completion(self.visit.pk)
        equipment = InstalledEquipment.objects.get()
        self.assertEqual(equipment.next_maintenance_on, date(2025, 2, 28))
        self.assertEqual(equipment.reminders.count(), 1)
        queue_notification(self.visit.pk)
        send_notification(self.visit.pk)
        self.visit.refresh_from_db()
        completed = ChatMessage.objects.get(client_message_id=str(self.visit.whatsapp_operation_id))
        self.assertEqual(completed.attachments.count(), 1)
        self.assertIn('¡Hola, Cliente prueba! 😊', completed.text)
        self.assertIn('¡Ya realizamos tu visita técnica', completed.text)
        self.assertIn('📎', completed.text)
        self.assertIn('mantenimiento preventivo anual', completed.text)
        self.assertIn('🏠 Equipo: Calentador', completed.text)
        self.assertTrue(completed.text.endswith('💙 ¡Gracias por elegir ImporGas JJ! 🧡'))
        self.assertNotIn('{{', completed.text)
        self.assertEqual(completed.status, 'sent')
        equipment.reminders_enabled = True
        equipment.authorized_at = timezone.now()
        equipment.authorized_phone = '573001112233'
        equipment.consent_source = 'Autorización prueba'
        equipment.save()
        reminder = equipment.reminders.get()
        send_automation(reminder.pk)
        send_automation(reminder.pk)
        reminder.refresh_from_db()
        self.assertEqual(reminder.status, 'sent')
        reminder_message = ChatMessage.objects.get(client_message_id=str(reminder.operation_id))
        self.assertIn('¡Hola, Cliente prueba! 😊', reminder_message.text)
        self.assertIn('🛠️', reminder_message.text)
        self.assertIn('agendar tu mantenimiento anual', reminder_message.text)
        self.assertTrue(reminder_message.text.endswith('💙 ¡Gracias por confiar en ImporGas JJ! 🧡'))
        self.assertNotIn('{{', reminder_message.text)
        self.assertEqual(gateway.call_count, 3)
        followup = VisitaTecnica.objects.create(cliente=self.customer, equipo_mantenimiento=equipment,
            tipo_tarea='mantenimiento_calentador', fecha=date(2025, 3, 2), hora=time(9))
        self.complete(followup)
        record_completion(followup.pk)
        equipment.refresh_from_db()
        self.assertEqual(equipment.last_maintenance_on, date(2025, 3, 2))
        self.assertEqual(equipment.next_maintenance_on, date(2026, 3, 2))
        self.assertEqual(equipment.reminders.count(), 2)
        self.assertEqual(equipment.cycle, 2)
        from .maintenance_views import present
        data = present(equipment)
        self.assertEqual(data['status'], 'pending')
        self.assertIn('mantenimiento preventivo', data['last_message'])
        self.assertIsNotNone(data['sent_at'])

    @override_settings(VISIT_WHATSAPP_TEST_RECIPIENT='573184663204')
    @patch('AppVisits.maintenance.dispatch_outbound_message')
    def test_release_recipient_guard_blocks_other_number(self, dispatch):
        event = record_schedule(self.visit.pk)
        send_automation(event.pk)
        event.refresh_from_db()
        self.assertEqual(event.status, 'waiting')
        self.assertIn('alcance de la prueba', event.error)
        self.assertFalse(ChatMessage.objects.filter(client_message_id=str(event.operation_id)).exists())
        dispatch.assert_not_called()
        self.visit = self.complete(self.visit)
        queue_notification(self.visit.pk)
        send_notification(self.visit.pk)
        self.visit.refresh_from_db()
        self.assertEqual(self.visit.whatsapp_notificacion_estado, 'manual')
        self.assertIn('alcance de la prueba', self.visit.whatsapp_notificacion_error)

    def test_non_eligible_service_omits_maintenance_advice_and_empty_fields(self):
        from .notification_templates import render_completion, render_event
        self.visit.tipo_tarea = 'visita_urbana'
        self.visit.cliente.direccion = ''
        self.visit.cliente.save(update_fields=['direccion'])
        self.visit.save(update_fields=['tipo_tarea'])
        event = record_schedule(self.visit.pk)
        scheduled = render_event(event)
        self.assertNotIn('📍 Dirección:', scheduled)
        self.assertIn('Pendiente de asignación', scheduled)
        self.visit = self.complete(self.visit)
        text = render_completion(self.visit)
        self.assertNotIn('mantenimiento preventivo anual', text)
        self.assertIn('✅ *¡Ya realizamos tu visita técnica!*', text)
        self.assertTrue(text.endswith('💙 ¡Gracias por elegir ImporGas JJ! 🧡'))

    def test_reschedule_and_cancel_without_duplicate(self):
        initial = record_schedule(self.visit.pk)
        self.visit.hora = time(12)
        self.visit.save(update_fields=['hora'])
        changed = record_schedule(self.visit.pk)
        self.assertEqual(changed.kind, 'updated')
        self.assertEqual(record_schedule(self.visit.pk).pk, changed.pk)
        initial.refresh_from_db()
        self.assertEqual(initial.status, 'cancelled')
        self.visit.estado = 'cancelada'
        self.visit.save(update_fields=['estado'])
        record_schedule(self.visit.pk)
        changed.refresh_from_db()
        self.assertEqual(changed.status, 'cancelled')

    @patch('AppVisits.maintenance.gateway_request', return_value={'status': 'not_registered'})
    def test_waiting_for_interaction_and_revoked_consent(self, gateway):
        self.session.last_customer_message_at = timezone.now() - timedelta(days=2)
        self.session.save(update_fields=['last_customer_message_at'])
        event = record_schedule(self.visit.pk)
        send_automation(event.pk)
        event.refresh_from_db()
        self.assertEqual(event.status, 'waiting')
        self.assertIn('sin WhatsApp', event.error)
        self.assertEqual(ChatMessage.objects.filter(direction='outbound').count(), 0)
        self.visit.whatsapp_revoked_at = timezone.now()
        self.visit.save(update_fields=['whatsapp_revoked_at'])
        VisitAutomation.objects.filter(pk=event.pk).update(next_attempt=None)
        send_automation(event.pk)
        event.refresh_from_db()
        self.assertIn('revocada', event.error)
        self.assertEqual(gateway.call_count, 1)

    @patch('AppVisits.maintenance.dispatch_outbound_message', side_effect=TimeoutError)
    def test_uncertain_never_retries(self, dispatcher):
        event = record_schedule(self.visit.pk)
        send_automation(event.pk)
        send_automation(event.pk)
        event.refresh_from_db()
        self.assertEqual(event.status, 'uncertain')
        self.assertEqual(dispatcher.call_count, 1)
        self.assertEqual(ChatMessage.objects.filter(client_message_id=str(event.operation_id)).count(), 1)

    def test_rollback_safe_defaults_exist_in_postgresql(self):
        from django.db import connection
        if connection.vendor != 'postgresql':
            self.skipTest('PostgreSQL schema assertion')
        with connection.cursor() as cursor:
            cursor.execute("""SELECT column_name, column_default FROM information_schema.columns
                WHERE table_schema = current_schema() AND table_name = 'visita_tecnica'
                AND column_name IN ('whatsapp_authorized_phone', 'whatsapp_consent_source', 'whatsapp_attempts')""")
            defaults = dict(cursor.fetchall())
        self.assertEqual(len(defaults), 3)
        self.assertTrue(all(value is not None for value in defaults.values()))

    def test_multiple_equipment_retirement_and_leap_year(self):
        self.assertEqual(anniversary(date(2024, 2, 29)), date(2025, 2, 28))
        self.complete(self.visit)
        other = VisitaTecnica.objects.create(cliente=self.customer, tipo_tarea='instalacion_secadora', fecha=date(2024, 8, 1), hora=time(9))
        self.complete(other)
        self.assertEqual(InstalledEquipment.objects.count(), 2)
        equipment = InstalledEquipment.objects.get(installation_visit=self.visit)
        equipment.active = False
        equipment.save(update_fields=['active'])
        reminder = equipment.reminders.get()
        send_automation(reminder.pk)
        reminder.refresh_from_db()
        self.assertEqual(reminder.status, 'cancelled')

    def test_visit_api_accepts_explicit_pending_technician_and_consent(self):
        from rest_framework.test import APIClient
        from usuarios.models import Credenciales
        from .models import TipoVisita
        TipoVisita.objects.get_or_create(codigo='revision_periodica', defaults={'nombre': 'Revisión'})
        admin = Credenciales.objects.create(usuario='schedule-test-admin', tipo_usuario=4, estado=1)
        client = APIClient()
        client.force_authenticate(admin)
        response = client.post('/visits/', {'cliente_nombre': 'Cliente ficticio', 'cliente_telefono': '3001112233',
            'cliente_correo': 'qa@example.invalid', 'cliente_direccion': 'Calle ficticia',
            'tipo_tarea': 'revision_periodica', 'fecha': (timezone.localdate() + timedelta(days=1)).isoformat(),
            'hora': '09:00', 'tecnico_id': None, 'whatsapp_consent_source': 'Consentimiento ficticio'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        visit = VisitaTecnica.objects.get(pk=response.data['id'])
        self.assertIsNone(visit.tecnico_id)
        self.assertEqual(visit.whatsapp_authorized_phone, '573001112233')
        self.assertEqual(visit.automations.count(), 1)
        self.assertEqual(response.data['whatsapp_schedule_status']['status'], 'pending')

    @patch('AppVisits.maintenance.enqueue')
    def test_future_due_and_recovery(self, enqueue_mock):
        from .maintenance import recover_automations
        self.complete(self.visit)
        reminder = InstalledEquipment.objects.get().reminders.get()
        VisitAutomation.objects.filter(pk=reminder.pk).update(due_at=timezone.now() + timedelta(days=1))
        send_automation(reminder.pk)
        reminder.refresh_from_db()
        self.assertEqual(reminder.status, 'pending')
        recover_automations()
        enqueue_mock.assert_not_called()
        VisitAutomation.objects.filter(pk=reminder.pk).update(due_at=timezone.now() - timedelta(minutes=1))
        recover_automations()
        enqueue_mock.assert_called_once_with(reminder.pk)

    def test_admin_equipment_schedule_uses_same_customer_and_is_idempotent(self):
        from rest_framework.test import APIClient
        from usuarios.models import Credenciales
        from .models import TipoVisita
        self.complete(self.visit)
        equipment = InstalledEquipment.objects.get()
        TipoVisita.objects.get_or_create(codigo='mantenimiento_calentador', defaults={'nombre': 'Mantenimiento'})
        admin = Credenciales.objects.create(usuario='maintenance-test-admin', tipo_usuario=4, estado=1)
        technician = Credenciales.objects.create(usuario='maintenance-test-tech', tipo_usuario=1, estado=1)
        client = APIClient()
        url = f'/visits/mantenimientos/{equipment.pk}/'
        client.force_authenticate(technician)
        self.assertEqual(client.get('/visits/mantenimientos/').status_code, 403)
        client.force_authenticate(admin)
        self.assertEqual(client.get('/visits/mantenimientos/').data['count'], 1)
        payload = {'action': 'schedule', 'fecha': (timezone.localdate() + timedelta(days=1)).isoformat(),
                   'hora': '09:00', 'tipo_tarea': 'mantenimiento_calentador', 'tecnico_id': None}
        first = client.post(url, payload, format='json')
        self.assertEqual(first.status_code, 201, first.data)
        second = client.post(url, payload, format='json')
        self.assertEqual(second.data['visit_id'], first.data['visit_id'])
        visit = equipment.maintenance_visits.get()
        self.assertEqual(visit.cliente_id, self.customer.pk)
        self.assertIsNone(visit.tecnico_id)
        self.assertEqual(visit.automations.count(), 1)
        self.assertEqual(client.post(url, {'action': 'authorize', 'source': 'Autorización prueba'}, format='json').status_code, 200)
        import uuid
        equipment.reminders.update(status='sent', sent_at=timezone.now())
        request_id = str(uuid.uuid4())
        resend = {'action': 'resend', 'confirm': True, 'request_id': request_id}
        self.assertEqual(client.post(url, resend, format='json').status_code, 200)
        self.assertEqual(client.post(url, resend, format='json').status_code, 200)
        self.assertEqual(equipment.reminders.filter(kind='maintenance_resend').count(), 1)
        self.assertEqual(client.post(url, {**resend, 'request_id': str(uuid.uuid4())}, format='json').status_code, 409)
        TipoVisita.objects.get_or_create(codigo='instalacion_secadora', defaults={'nombre': 'Instalación'})
        installation = client.post(url, {**payload, 'action': 'schedule_installation', 'tipo_tarea': 'instalacion_secadora'}, format='json')
        self.assertEqual(installation.status_code, 201, installation.data)
        new_visit = VisitaTecnica.objects.get(pk=installation.data['visit_id'])
        self.assertEqual(new_visit.cliente_id, self.customer.pk)
        self.assertIsNone(new_visit.equipo_mantenimiento_id)
        self.complete(new_visit)
        self.assertEqual(InstalledEquipment.objects.filter(cliente=self.customer).count(), 2)
        self.assertEqual(client.post(url, {'action': 'suspend'}, format='json').status_code, 200)
        equipment.refresh_from_db()
        self.assertFalse(equipment.reminders_enabled)
        self.assertIsNotNone(equipment.revoked_at)


from django.test import TransactionTestCase
from concurrent.futures import ThreadPoolExecutor
from django.db import close_old_connections


@override_settings(VISIT_WHATSAPP_AUTOMATION_ENABLED=False)
class ConcurrentSchedulingTest(TransactionTestCase):
    def test_two_transactions_create_one_confirmation(self):
        customer = ClienteVisita.objects.create(nombre='Cliente', telefono='3001112233', direccion='Prueba')
        visit = VisitaTecnica.objects.create(cliente=customer, tipo_tarea='instalacion_calentador', fecha=date.today(), hora=time(9))

        def schedule():
            close_old_connections()
            try:
                return record_schedule(visit.pk).pk
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: schedule(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(VisitAutomation.objects.filter(visit=visit).count(), 1)

    @override_settings(VISIT_WHATSAPP_AUTOMATION_ENABLED=True, WHATSAPP_GATEWAY_CONNECTION_ID='primary')
    def test_two_workers_claim_one_message(self):
        customer = ClienteVisita.objects.create(nombre='Cliente', telefono='3001112233', direccion='Prueba')
        visit = VisitaTecnica.objects.create(cliente=customer, tipo_tarea='instalacion_calentador', fecha=date.today(), hora=time(9),
            whatsapp_authorized_at=timezone.now(), whatsapp_authorized_phone='573001112233')
        integration = ChannelIntegration.objects.create(name='Prueba', channel='whatsapp_web', external_account_id='primary', active=True, connection_status='connected')
        contact = CRMContact.objects.create(name='Cliente', phone='573001112233')
        ChannelIdentity.objects.create(contact=contact, integration=integration, external_id='573001112233@s.whatsapp.net', profile_data={'reply_jid': '573001112233@s.whatsapp.net'})
        session = ChatSession.objects.create(contact=contact, integration=integration, channel='whatsapp_web', external_thread_id='573001112233@s.whatsapp.net', status='active', last_customer_message_at=timezone.now())
        ChatMessage.objects.create(session=session, text='Hola', direction='inbound', sender_type='user', external_message_id='inbound-concurrency')
        with patch('AppVisits.maintenance.enqueue'):
            event = record_schedule(visit.pk)

        def send(message):
            ChatMessage.objects.filter(pk=message.pk).update(status='sent', external_message_id='ww:primary:confirmed')

        def worker():
            close_old_connections()
            try:
                send_automation(event.pk)
            finally:
                close_old_connections()

        with patch('AppVisits.maintenance.dispatch_outbound_message', side_effect=send) as dispatcher:
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda _: worker(), range(2)))
            dispatcher.assert_called_once()
        event.refresh_from_db()
        self.assertEqual(event.status, 'sent')
        self.assertEqual(ChatMessage.objects.filter(client_message_id=str(event.operation_id)).count(), 1)
