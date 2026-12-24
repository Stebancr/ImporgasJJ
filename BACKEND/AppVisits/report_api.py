"""Read-only technical visit report for an explicitly configured integration."""
import hashlib
import hmac
import re

from django.conf import settings
from rest_framework import serializers
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.throttling import SimpleRateThrottle

from .models import VisitaTecnica
from .views import _public_pdf_url


class VisitReportPrincipal:
    is_authenticated = True


class VisitReportAuthentication(BaseAuthentication):
    def authenticate(self, request):
        configured = getattr(settings, 'VISIT_REPORT_API_TOKEN_SHA256', '').strip().lower()
        parts = get_authorization_header(request).split()
        if not re.fullmatch(r'[0-9a-f]{64}', configured):
            raise AuthenticationFailed('API de visitas no configurada.')
        if len(parts) != 2 or parts[0].lower() != b'bearer' or not re.fullmatch(rb'[0-9]{20}', parts[1]):
            raise AuthenticationFailed('Token inválido o ausente.')
        candidate = hashlib.sha256(parts[1]).hexdigest()
        if not hmac.compare_digest(configured, candidate):
            raise AuthenticationFailed('Token inválido o ausente.')
        return VisitReportPrincipal(), None

    def authenticate_header(self, request):
        return 'Bearer'


class VisitReportThrottle(SimpleRateThrottle):
    rate = '60/min'

    def get_cache_key(self, request, view):
        return 'visit-report-api:requests'


class VisitReportPagination(PageNumberPagination):
    page_size = 100
    page_size_query_param = 'page_size'
    max_page_size = 200


class VisitReportFilters(serializers.Serializer):
    fecha_desde = serializers.DateField(required=False)
    fecha_hasta = serializers.DateField(required=False)
    numero_visita = serializers.CharField(max_length=20, required=False)
    estado = serializers.ChoiceField(choices=VisitaTecnica.ESTADO_CHOICES, required=False)

    def validate(self, attrs):
        if attrs.get('fecha_desde') and attrs.get('fecha_hasta') and attrs['fecha_desde'] > attrs['fecha_hasta']:
            raise serializers.ValidationError('La fecha inicial debe ser anterior o igual a la final.')
        return attrs


class VisitReportSerializer(serializers.ModelSerializer):
    numero_visita = serializers.CharField(source='numero_tarea', read_only=True)
    creada_por = serializers.SerializerMethodField()
    tecnico = serializers.SerializerMethodField()
    cliente = serializers.CharField(source='cliente.nombre', read_only=True)
    telefono = serializers.CharField(source='cliente.telefono', read_only=True)
    tipo_servicio = serializers.CharField(source='get_tipo_tarea_display', read_only=True)
    costo_final = serializers.DecimalField(source='valor_visita', max_digits=12, decimal_places=2, read_only=True)
    estado = serializers.CharField(source='get_estado_display', read_only=True)
    pdf = serializers.SerializerMethodField()

    class Meta:
        model = VisitaTecnica
        fields = ('numero_visita', 'fecha', 'creada_por', 'tecnico', 'cliente', 'telefono',
                  'tipo_servicio', 'costo_inicial', 'costo_final', 'estado', 'pdf')

    @staticmethod
    def employee_name(employee):
        if not employee:
            return None
        return employee.usuario_rel.nombre_completo if employee.usuario_rel else employee.usuario

    def get_creada_por(self, visit):
        return self.employee_name(visit.creado_por)

    def get_tecnico(self, visit):
        return self.employee_name(visit.tecnico)

    def get_pdf(self, visit):
        if (visit.estado != VisitaTecnica.ESTADO_FINALIZADA or not visit.pdf_final
                or not hasattr(visit, 'reporte') or not visit.pdf_final.storage.exists(visit.pdf_final.name)):
            return None
        return _public_pdf_url(visit)


class VisitReportView(ListAPIView):
    authentication_classes = [VisitReportAuthentication]
    permission_classes = [IsAuthenticated]
    renderer_classes = [JSONRenderer]
    throttle_classes = [VisitReportThrottle]
    pagination_class = VisitReportPagination
    serializer_class = VisitReportSerializer
    http_method_names = ['get', 'head', 'options']

    def get_queryset(self):
        filters = VisitReportFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        values = filters.validated_data
        visits = VisitaTecnica.objects.select_related(
            'cliente', 'creado_por__usuario_rel', 'tecnico__usuario_rel', 'reporte',
        ).prefetch_related('evidencias').order_by('-fecha', '-pk')
        for key, field in (('fecha_desde', 'fecha__gte'), ('fecha_hasta', 'fecha__lte'),
                           ('numero_visita', 'numero_tarea'), ('estado', 'estado')):
            if key in values:
                visits = visits.filter(**{field: values[key]})
        return visits

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response
