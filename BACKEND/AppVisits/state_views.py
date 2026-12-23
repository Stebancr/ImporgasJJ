from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView
import json

from .models import VisitaTecnica, CambioEstadoVisita
from .permissions import IsAdminUser
from .serializers import VisitaDetailSerializer

TRANSITIONS = {
    'pendiente': ('agendada', 'en_proceso', 'cancelada'),
    'agendada': ('pendiente', 'en_proceso', 'cancelada'),
    'en_proceso': ('agendada', 'cancelada'),
    'finalizada': ('reabierta',),
    'reabierta': ('en_proceso', 'cancelada'),
    'cancelada': ('pendiente',),
}


class StateSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(choices=VisitaTecnica.ESTADO_CHOICES)
    motivo = serializers.CharField(required=False, allow_blank=True, max_length=2000)


class VisitStateView(APIView):
    permission_classes = [IsAdminUser]

    @transaction.atomic
    def post(self, request, pk):
        visit = get_object_or_404(VisitaTecnica.objects.select_for_update(), pk=pk)
        serializer = StateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        state = serializer.validated_data['estado']
        reason = serializer.validated_data.get('motivo', '')
        if state == visit.estado:
            return Response(VisitaDetailSerializer(visit).data)
        if state not in TRANSITIONS.get(visit.estado, ()):
            raise serializers.ValidationError({'estado': 'Transición no permitida. Finaliza mediante el reporte técnico.'})
        if state in ('reabierta', 'cancelada') and not reason:
            raise serializers.ValidationError({'motivo': 'Indica el motivo.'})
        change = CambioEstadoVisita(visita=visit, usuario=request.user, anterior=visit.estado, nuevo=state, motivo=reason)
        if state == 'reabierta':
            if not visit.pdf_final and hasattr(visit, 'reporte'):
                from .views import _persist_visit_pdf
                visit = _persist_visit_pdf(visit.pk, actor=request.user)
            change.pdf_anterior = visit.pdf_final.name or ''
            if hasattr(visit, 'reporte'):
                report = visit.reporte
                change.reporte_anterior = json.loads(json.dumps({
                    field.name: report.firma_cliente.name if field.name == 'firma_cliente' else getattr(report, field.name)
                    for field in report._meta.fields if field.name not in ('visita', 'firma_base64')
                }, cls=DjangoJSONEncoder))
            visit.pdf_link_version += 1
            visit.pdf_estado = 'pendiente'
            visit.pdf_error = ''
        change.save()
        visit.estado = state
        visit.save(update_fields=['estado', 'pdf_link_version', 'pdf_estado', 'pdf_error', 'fecha_actualizacion'])
        return Response(VisitaDetailSerializer(visit).data)


class ArchivedReportView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request, pk, revision_id):
        revision = get_object_or_404(CambioEstadoVisita, pk=revision_id, visita_id=pk)
        if not revision.pdf_anterior or not revision.pdf_anterior.storage.exists(revision.pdf_anterior.name):
            return Response({'detail': 'Informe no disponible.'}, status=404)
        response = FileResponse(revision.pdf_anterior.open('rb'), as_attachment=True, filename='informe-anterior.pdf', content_type='application/pdf')
        response['Cache-Control'] = 'private, no-store'
        return response
