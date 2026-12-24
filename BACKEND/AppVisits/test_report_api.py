from datetime import date, time
from hashlib import sha256
from tempfile import TemporaryDirectory

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from usuarios.models import Credenciales
from .models import ClienteVisita, VisitaTecnica, ReporteVisita
from .views import _persist_visit_pdf

TEST_TOKEN = '01234567890123456789'


@override_settings(VISIT_REPORT_API_TOKEN_SHA256=sha256(TEST_TOKEN.encode()).hexdigest(),
                   FRONTEND_PUBLIC_URL='https://www.imporgasjj.com')
class VisitReportTests(APITestCase):
    def setUp(self):
        cache.delete('visit-report-api:requests')
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        creator = Credenciales.objects.create(usuario='creador-qa', tipo_usuario=4, estado=1)
        technician = Credenciales.objects.create(usuario='tecnico-qa', tipo_usuario=1, estado=1)
        client = ClienteVisita.objects.create(nombre='Cliente QA', telefono='3001234567', direccion='Prueba')
        self.visit = VisitaTecnica.objects.create(
            cliente=client, creado_por=creator, tecnico=technician, fecha=date(2026, 1, 15),
            hora=time(10), tipo_tarea='revision_periodica', tipo_tarea_etiqueta='Revisión periódica',
            costo_inicial='100000.00', valor_visita='120000.00',
        )
        self.url = reverse('visitas-integracion')

    def get_report(self, params=None):
        return self.client.get(self.url, params or {}, HTTP_AUTHORIZATION=f'Bearer {TEST_TOKEN}')

    def test_token_required_and_read_only(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(self.client.get(self.url, HTTP_AUTHORIZATION='Bearer invalid').status_code, 401)
        self.assertEqual(self.client.get(self.url, HTTP_AUTHORIZATION='Bearer 11111111111111111111').status_code, 401)
        self.assertEqual(self.client.get(self.url, {'token': TEST_TOKEN}).status_code, 401)
        self.assertEqual(self.client.post(self.url, {}, format='json', HTTP_AUTHORIZATION=f'Bearer {TEST_TOKEN}').status_code, 405)
        self.assertIn(self.client.get(reverse('visitas-list-create'), HTTP_AUTHORIZATION=f'Bearer {TEST_TOKEN}').status_code, (401, 403))
        with override_settings(VISIT_REPORT_API_TOKEN_SHA256=''):
            self.assertEqual(self.get_report().status_code, 401)

    def test_fields_filters_and_pagination(self):
        response = self.get_report({'numero_visita': self.visit.numero_tarea, 'page_size': 1})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['count'], 1)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response.data['results'][0], {
            'numero_visita': self.visit.numero_tarea, 'fecha': '2026-01-15', 'creada_por': 'creador-qa',
            'tecnico': 'tecnico-qa', 'cliente': 'Cliente QA', 'telefono': '3001234567',
            'tipo_servicio': 'Revisión periódica', 'costo_inicial': '100000.00', 'costo_final': '120000.00',
            'estado': 'Pendiente', 'pdf': None,
        })
        self.assertEqual(self.get_report({'fecha_desde': '2026-01-16'}).data['count'], 0)
        self.assertEqual(self.get_report({'estado': 'incorrecto'}).status_code, 400)
        self.assertEqual(self.get_report({'fecha_desde': '2026-02-01', 'fecha_hasta': '2026-01-01'}).status_code, 400)

    def test_signed_pdf_for_finalized_visit(self):
        ReporteVisita.objects.create(visita=self.visit, persona_atiende='Cliente QA', equipo='estufa',
                                      ubicacion_equipo='cocina', motivo_servicio='Revisión', solucion_realizada='Finalizada')
        visit = _persist_visit_pdf(self.visit.pk)
        pdf = self.get_report().data['results'][0]['pdf']
        self.assertTrue(pdf.startswith('https://www.imporgasjj.com/api/visits/'))
        from urllib.parse import urlparse
        parsed = urlparse(pdf)
        path = parsed.path.removeprefix('/api')
        download = self.client.get(path + '?' + parsed.query)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download['Content-Type'], 'application/pdf')
        self.assertTrue(b''.join(download.streaming_content).startswith(b'%PDF-'))
        visit.estado = 'pendiente'
        visit.save(update_fields=['estado'])
        self.assertIsNone(self.get_report().data['results'][0]['pdf'])

    def test_token_rotation_rejects_old_token(self):
        next_token = '22222222222222222222'
        with override_settings(VISIT_REPORT_API_TOKEN_SHA256=sha256(next_token.encode()).hexdigest()):
            self.assertEqual(self.get_report().status_code, 401)
            self.assertEqual(self.client.get(self.url, HTTP_AUTHORIZATION=f'Bearer {next_token}').status_code, 200)
