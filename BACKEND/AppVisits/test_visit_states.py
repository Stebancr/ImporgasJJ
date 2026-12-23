from datetime import timedelta
from tempfile import TemporaryDirectory

from django.urls import reverse
from django.utils import timezone
from django.test import override_settings
from rest_framework.test import APITestCase

from usuarios.models import Credenciales
from .models import ClienteVisita, VisitaTecnica, CambioEstadoVisita


class VisitStateTests(APITestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        settings = override_settings(MEDIA_ROOT=temp.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.admin = Credenciales.objects.create(usuario='state-admin', tipo_usuario=4, estado=1)
        self.tech = Credenciales.objects.create(usuario='state-tech', tipo_usuario=1, estado=1)
        self.other = Credenciales.objects.create(usuario='state-other', tipo_usuario=1, estado=1)
        self.visit = VisitaTecnica.objects.create(
            cliente=ClienteVisita.objects.create(nombre='Cliente prueba', direccion='Dirección prueba'),
            tecnico=self.tech, tipo_tarea='revision_periodica', fecha=timezone.localdate()+timedelta(days=1), hora='09:00',
        )
        self.client.force_authenticate(self.admin)
        self.state_url = reverse('visitas-estado', args=[self.visit.pk])
        self.finish_url = reverse('visitas-finalizar', args=[self.visit.pk])

    def test_reopen_revise_and_preserve_pdf(self):
        self.assertEqual(self.client.post(self.state_url, {'estado': 'agendada'}, format='json').status_code, 200)
        self.client.force_authenticate(self.tech)
        self.assertEqual(self.client.post(self.state_url, {'estado': 'en_proceso'}, format='json').status_code, 403)
        self.assertEqual(self.client.post(reverse('visitas-iniciar', args=[self.visit.pk]), {}, format='json').status_code, 200)
        report = {'persona_atiende': 'Cliente', 'equipo': 'estufa', 'ubicacion_equipo': 'cocina', 'motivo_servicio': 'Revisión', 'solucion_realizada': 'Original'}
        first = self.client.post(self.finish_url, report, format='json')
        self.assertEqual(first.status_code, 200, first.data)
        self.visit.refresh_from_db()
        self.assertEqual(self.visit.estado, 'finalizada')
        old_pdf = self.visit.pdf_final.name
        number = self.visit.numero_tarea
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(self.state_url, {'estado': 'reabierta'}, format='json').status_code, 400)
        opened = self.client.post(self.state_url, {'estado': 'reabierta', 'motivo':'Corrección del informe'}, format='json')
        self.assertEqual(opened.status_code, 200, opened.data)
        revision = CambioEstadoVisita.objects.get(visita=self.visit, nuevo='reabierta')
        self.assertEqual(revision.pdf_anterior.name, old_pdf)
        self.assertEqual(revision.reporte_anterior['solucion_realizada'], 'Original')
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post(self.finish_url, report, format='json').status_code, 404)
        self.client.force_authenticate(self.tech)
        corrected = self.client.post(self.finish_url, {**report, 'solucion_realizada':'Corrección'}, format='json')
        self.assertEqual(corrected.status_code, 200, corrected.data)
        self.visit.refresh_from_db()
        self.assertEqual(self.visit.estado, 'finalizada')
        self.assertEqual(self.visit.numero_tarea, number)
        self.assertNotEqual(self.visit.pdf_final.name, old_pdf)
        self.assertTrue(revision.pdf_anterior.storage.exists(old_pdf))
        self.assertEqual(self.visit.cambios_estado.filter(nuevo='finalizada').count(), 2)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get(reverse('visitas-informe-anterior', args=[self.visit.pk, revision.pk])).status_code, 200)
