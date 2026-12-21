import time as wait
from datetime import date, time, timedelta
from django.conf import settings
from django.utils import timezone
from AppVisits.models import ClienteVisita, VisitaTecnica, ReporteVisita, InstalledEquipment, VisitAutomation
from AppVisits.maintenance import record_schedule, record_completion, recover_automations, anniversary
from AppVisits.whatsapp_notifications import queue_notification
from AppVisits.views import _persist_visit_pdf
from crmChat.models import ChannelIntegration, ChannelIdentity, CRMContact, ChatSession, ChatMessage
assert settings.DEBUG and settings.DATABASES['default']['NAME']=='imporgas_ci' and settings.DATABASES['default']['HOST']=='database'
assert settings.WHATSAPP_GATEWAY_CONNECTION_ID=='annual-ci-mock' and settings.WHATSAPP_GATEWAY_URL=='http://annual-maintenance-flow-mock:3001'
assert not ClienteVisita.objects.filter(nombre='CI mocked annual full cycle').exists(), 'Already ran; avoid duplicating synthetic records'
customer=ClienteVisita.objects.create(nombre='CI mocked annual full cycle',telefono='3001112233',direccion='Calle ficticia')
integration=ChannelIntegration.objects.create(name='CI mock only',channel='whatsapp_web',external_account_id='annual-ci-mock',active=True,connection_status='connected')
contact=CRMContact.objects.create(name='CI mock only',phone='573001112233')
ChannelIdentity.objects.create(contact=contact,integration=integration,external_id='573001112233@s.whatsapp.net',profile_data={'reply_jid':'573001112233@s.whatsapp.net'})
session=ChatSession.objects.create(contact=contact,integration=integration,external_thread_id='573001112233@s.whatsapp.net',channel='whatsapp_web',status='active',last_customer_message_at=timezone.now())
ChatMessage.objects.create(session=session,text='Entrada simulada CI',direction='inbound',sender_type='user',external_message_id='ci-mock-inbound-annual')
today=timezone.localdate()
installed=anniversary(today-timedelta(days=1),-1)
visit=VisitaTecnica.objects.create(cliente=customer,tipo_tarea='instalacion_calentador',fecha=installed,hora=time(9),whatsapp_authorized_phone='573001112233',whatsapp_authorized_at=timezone.now(),whatsapp_consent_source='Autorización ficticia CI')
def wait_for(obj, field, state):
    for _ in range(40):
        obj.refresh_from_db()
        if getattr(obj,field)==state:
            return
        if getattr(obj,field) in ('uncertain','failed','incierta','error'):
            raise RuntimeError('CI delivery failure: '+getattr(obj,field))
        wait.sleep(0.5)
    raise RuntimeError('CI delivery timed out: '+str(getattr(obj,field)))
event=record_schedule(visit.pk)
wait_for(event,'status','sent')
print({'schedule':'accepted_mock','duplicate_count':VisitAutomation.objects.filter(event_key=event.event_key).count()},flush=True)
ReporteVisita.objects.create(visita=visit,persona_atiende='CI',equipo='calentador',ubicacion_equipo='cocina',motivo_servicio='Prueba',solucion_realizada='Prueba')
visit=_persist_visit_pdf(visit.pk)
queue_notification(visit.pk)
wait_for(visit,'whatsapp_notificacion_estado','enviada')
completion=ChatMessage.objects.get(client_message_id=str(visit.whatsapp_operation_id))
assert completion.attachments.count()==1 and completion.attachments.get().file.name==visit.pdf_final.name
print({'installation':'accepted_mock','stored_pdf':True,'attachments':1},flush=True)
equipment=InstalledEquipment.objects.get(installation_visit=visit)
equipment.reminders_enabled=True; equipment.authorized_phone='573001112233'; equipment.authorized_at=timezone.now(); equipment.consent_source='Consentimiento ficticio CI'; equipment.save()
assert equipment.next_maintenance_on==anniversary(installed)
reminder=equipment.reminders.get()
recover_automations.delay()
wait_for(reminder,'status','sent')
recover_automations.delay()
print({'reminder':'accepted_mock','due':str(equipment.next_maintenance_on),'operation_count':ChatMessage.objects.filter(client_message_id=str(reminder.operation_id)).count()},flush=True)
maintenance=VisitaTecnica.objects.create(cliente=customer,equipo_mantenimiento=equipment,tipo_tarea='mantenimiento_calentador',fecha=today,hora=time(9))
ReporteVisita.objects.create(visita=maintenance,persona_atiende='CI',equipo='calentador',ubicacion_equipo='cocina',motivo_servicio='Prueba',solucion_realizada='Prueba')
_persist_visit_pdf(maintenance.pk)
record_completion(maintenance.pk)
equipment.refresh_from_db()
assert equipment.cycle==2 and equipment.next_maintenance_on==anniversary(today)
assert ChatMessage.objects.filter(session=session,direction='outbound').count()==3
print({'next_cycle':equipment.cycle,'next_due':str(equipment.next_maintenance_on),'outbound_messages':3,'new_cycle_recorded':True},flush=True)
