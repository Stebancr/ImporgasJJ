"""Administrative equipment and reminder endpoints; no remote calls on reads."""
import uuid
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ClienteVisita, InstalledEquipment, VisitAutomation, VisitaTecnica, TipoVisita
from .permissions import IsAdminUser
from .maintenance import anniversary, due_datetime, ensure_reminder, enqueue, record_schedule, UNSENT, MAINTENANCE, INSTALLATIONS, BOGOTA
from .whatsapp_conversations import open_visit_conversation
from .views import _normalized_colombian_phone
from usuarios.models import Credenciales
from crmChat.models import ChatMessage


class IsEquipmentAdministrator(IsAdminUser):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.is_active


class EquipmentUpdate(serializers.Serializer):
    brand = serializers.CharField(required=False, allow_blank=True, max_length=100)
    reference = serializers.CharField(required=False, allow_blank=True, max_length=100)
    serial_number = serializers.CharField(required=False, allow_blank=True, max_length=100)
    next_maintenance_on = serializers.DateField(required=False)
    maintenance_interval_years = serializers.IntegerField(required=False, min_value=1, max_value=10)
    active = serializers.BooleanField(required=False)


class ScheduleMaintenance(serializers.Serializer):
    fecha = serializers.DateField()
    hora = serializers.TimeField()
    tecnico_id = serializers.IntegerField(required=False, allow_null=True)
    tipo_tarea = serializers.CharField(max_length=50)
    whatsapp_consent_source = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate_fecha(self, value):
        if value < timezone.localdate(timezone=BOGOTA):
            raise serializers.ValidationError('La fecha no puede ser anterior a hoy.')
        return value

    def validate_tipo_tarea(self, value):
        installation = self.context.get('installation', False)
        valid = (value in INSTALLATIONS or value.startswith('instalacion_')) if installation else (value in MAINTENANCE or value.startswith('mantenimiento_'))
        if not valid or not TipoVisita.objects.filter(codigo=value, activo=True).exists():
            raise serializers.ValidationError('Selecciona un tipo de servicio activo y compatible.')
        return value

    def validate_tecnico_id(self, value):
        if value is not None and not Credenciales.objects.filter(pk=value, tipo_usuario=1, estado=1).exists():
            raise serializers.ValidationError('Técnico inválido.')
        return value


def present(equipment):
    reminder = equipment.reminders.first()
    last_sent = equipment.reminders.filter(sent_at__isnull=False).order_by('-sent_at').first()
    last_message = ChatMessage.objects.filter(client_message_id=str(last_sent.operation_id)).values_list('text', flat=True).first() if last_sent else None
    return {'id': equipment.pk, 'cliente': equipment.cliente.nombre, 'telefono': equipment.cliente.telefono,
            'equipo': equipment.equipment_type, 'brand': equipment.brand, 'reference': equipment.reference,
            'serial_number': equipment.serial_number, 'address': equipment.address,
            'installed_on': equipment.installed_on, 'last_maintenance_on': equipment.last_maintenance_on,
            'next_maintenance_on': equipment.next_maintenance_on, 'maintenance_interval_years': equipment.maintenance_interval_years,
            'active': equipment.active, 'reminders_enabled': equipment.reminders_enabled,
            'consent_valid': bool(equipment.authorized_at and not equipment.revoked_at and equipment.authorized_phone == _normalized_colombian_phone(equipment.cliente.telefono)),
            'installation_visit': equipment.installation_visit_id, 'status': reminder.status if reminder else 'pending',
            'sent_at': last_sent.sent_at if last_sent else None, 'last_attempt': reminder.last_attempt if reminder else None,
            'last_message': last_message, 'error': reminder.error if reminder else '',
            'history': list(equipment.maintenance_visits.values('id', 'numero_tarea', 'fecha', 'estado').order_by('-fecha')[:50])}


class EquipmentList(APIView):
    permission_classes = [IsEquipmentAdministrator]

    def get(self, request):
        latest = VisitAutomation.objects.filter(equipment_id=OuterRef('pk')).order_by('-created_at', '-pk')
        qs = InstalledEquipment.objects.select_related('cliente', 'installation_visit').annotate(reminder_state=Subquery(latest.values('status')[:1])).order_by('next_maintenance_on', 'pk')
        today = timezone.localdate(timezone=BOGOTA)
        mode = request.query_params.get('filter', '')
        if mode == 'upcoming':
            qs = qs.filter(next_maintenance_on__gt=today, active=True)
        elif mode == 'overdue':
            qs = qs.filter(next_maintenance_on__lte=today, active=True)
        elif mode == 'completed':
            qs = qs.filter(last_maintenance_on__isnull=False)
        elif mode == 'active':
            qs = qs.filter(active=True)
        elif mode == 'pending':
            qs = qs.filter(reminder_state__in=['pending', 'waiting', 'processing'])
        elif mode == 'failed':
            qs = qs.filter(reminder_state__in=['failed', 'uncertain'])
        elif mode == 'sent':
            qs = qs.filter(reminder_state='sent')
        paginator = LimitOffsetPagination()
        paginator.default_limit = 25
        paginator.max_limit = 100
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response([present(row) for row in page])


class EquipmentAction(APIView):
    permission_classes = [IsEquipmentAdministrator]

    @transaction.atomic
    def patch(self, request, pk):
        equipment = get_object_or_404(InstalledEquipment.objects.select_for_update(), pk=pk)
        serializer = EquipmentUpdate(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if 'next_maintenance_on' in data and data['next_maintenance_on'] < (equipment.last_maintenance_on or equipment.installed_on):
            raise serializers.ValidationError({'next_maintenance_on': 'La fecha no puede ser anterior a la última atención.'})
        previous_interval = equipment.maintenance_interval_years
        previous_date = equipment.next_maintenance_on
        for field, value in data.items():
            setattr(equipment, field, value)
        if equipment.maintenance_interval_years != previous_interval and data.get('next_maintenance_on', previous_date) == previous_date:
            equipment.next_maintenance_on = anniversary(equipment.last_maintenance_on or equipment.installed_on, equipment.maintenance_interval_years)
        equipment.save()
        event = ensure_reminder(equipment)
        if event.status in UNSENT or event.status == 'cancelled':
            event.due_at = due_datetime(equipment.next_maintenance_on)
            event.status = 'pending' if equipment.active else 'cancelled'
            event.next_attempt = None
            event.error = '' if equipment.active else 'Equipo retirado.'
            event.save(update_fields=['due_at', 'status', 'next_attempt', 'error'])
        return Response(present(equipment))

    @transaction.atomic
    def post(self, request, pk):
        equipment = get_object_or_404(InstalledEquipment.objects.select_for_update(), pk=pk)
        action = request.data.get('action')
        reminder = ensure_reminder(equipment)
        event = equipment.reminders.first() or reminder
        if action == 'authorize':
            source = request.data.get('source')
            phone = _normalized_colombian_phone(equipment.cliente.telefono)
            if not phone or not isinstance(source, str) or not source.strip() or len(source) > 200:
                raise serializers.ValidationError({'source': 'Registra la evidencia de autorización para recordatorios de mantenimiento.'})
            equipment.authorized_phone = phone
            equipment.authorized_at = timezone.now()
            equipment.consent_source = source.strip()
            equipment.revoked_at = None
            equipment.reminders_enabled = True
        elif action == 'suspend':
            equipment.reminders_enabled = False
            equipment.revoked_at = timezone.now()
        elif action == 'retry':
            if event.status not in UNSENT or not equipment.active:
                return Response({'error': 'El recordatorio no admite reintento automático.'}, status=409)
        elif action == 'resend':
            if request.data.get('confirm') is not True or not equipment.active:
                return Response({'error': 'Confirma el reenvío de un recordatorio aceptado.'}, status=409)
            try:
                operation = uuid.UUID(str(request.data.get('request_id')))
            except (ValueError, TypeError):
                raise serializers.ValidationError({'request_id': 'Identificador de reenvío inválido.'})
            key = f'equipment:{equipment.pk}:manual:{operation}'
            if VisitAutomation.objects.filter(event_key=key).exists():
                return Response(present(equipment))
            if event.status != 'sent':
                return Response({'error': 'El último recordatorio no está aceptado.'}, status=409)
            manual, _ = VisitAutomation.objects.get_or_create(event_key=key, defaults={
                'visit': equipment.installation_visit, 'equipment': equipment, 'kind': 'maintenance_resend',
                'due_at': timezone.now(), 'snapshot': {'cycle': equipment.cycle},
            })
            transaction.on_commit(lambda: enqueue(manual.pk), robust=True)
            return Response(present(equipment))
        elif action == 'open_conversation':
            from crmChat.views import _is_agent
            if not _is_agent(request.user):
                return Response({'error': 'Sin permiso CRM.'}, status=403)
            visit = equipment.installation_visit
            if equipment.authorized_at and not equipment.revoked_at and equipment.reminders_enabled:
                visit.whatsapp_authorized_phone = equipment.authorized_phone
                visit.whatsapp_authorized_at = equipment.authorized_at
                visit.whatsapp_revoked_at = None
            session = open_visit_conversation(visit, request.user)
            return Response({'session_id': session.pk})
        elif action in ('schedule', 'schedule_installation'):
            if not equipment.active:
                raise serializers.ValidationError({'equipment': 'El equipo está retirado.'})
            installation = action == 'schedule_installation'
            serializer = ScheduleMaintenance(data=request.data, context={'installation': installation})
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            ClienteVisita.objects.select_for_update().get(pk=equipment.cliente_id)
            if installation:
                existing = VisitaTecnica.objects.filter(cliente=equipment.cliente, tipo_tarea=data['tipo_tarea'], fecha=data['fecha'], hora=data['hora'], estado__in=['pendiente', 'en_proceso']).first()
            else:
                existing = equipment.maintenance_visits.filter(estado__in=['pendiente', 'en_proceso']).first()
            if existing:
                return Response({'visit_id': existing.pk, 'numero_tarea': existing.numero_tarea})
            visit = VisitaTecnica.objects.create(cliente=equipment.cliente, equipo_mantenimiento=None if installation else equipment,
                fecha=data['fecha'], hora=data['hora'], tipo_tarea=data['tipo_tarea'],
                tipo_tarea_etiqueta=TipoVisita.objects.get(codigo=data['tipo_tarea']).nombre,
                tecnico_id=data.get('tecnico_id'), creado_por=request.user, descripcion='Nueva instalación' if installation else f'Mantenimiento de {equipment.equipment_type}', pdf_estado='pendiente')
            if data.get('whatsapp_consent_source'):
                phone = _normalized_colombian_phone(equipment.cliente.telefono)
                if not phone:
                    raise serializers.ValidationError({'whatsapp_consent_source': 'Teléfono inválido.'})
                visit.whatsapp_authorized_phone = phone
                visit.whatsapp_authorized_at = timezone.now()
                visit.whatsapp_consent_source = data['whatsapp_consent_source']
                visit.save(update_fields=['whatsapp_authorized_phone', 'whatsapp_authorized_at', 'whatsapp_consent_source'])
            record_schedule(visit.pk)
            if visit.tecnico_id:
                from .views import _schedule_visit_assignment_notification
                _schedule_visit_assignment_notification(visit.pk)
            return Response({'visit_id': visit.pk, 'numero_tarea': visit.numero_tarea}, status=201)
        else:
            raise serializers.ValidationError({'action': 'Acción inválida.'})
        equipment.save()
        if event.status in UNSENT:
            event.status = 'waiting' if action == 'suspend' else 'pending'
            event.error = 'Recordatorios suspendidos.' if action == 'suspend' else ''
            event.next_attempt = None
            event.save(update_fields=['status', 'error', 'next_attempt'])
            if action != 'suspend':
                transaction.on_commit(lambda: enqueue(event.pk), robust=True)
        return Response(present(equipment))
