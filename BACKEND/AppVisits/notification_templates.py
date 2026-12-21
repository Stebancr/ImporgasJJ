"""WhatsApp visit copy and release recipient guard, shared by all visit tasks."""
import re
from zoneinfo import ZoneInfo
from django.conf import settings
from django.utils import timezone
from crmChat.models import QuickReply

BOGOTA = ZoneInfo('America/Bogota')
INSTALLATIONS = {'instalacion_calentador', 'instalacion_secadora'}
MAINTENANCE = {'mantenimiento_calentador', 'mantenimiento_estufa', 'mantenimiento_acumulacion', 'mantenimiento_turco', 'revision_periodica'}
THANKS_TRUST = '💙 ¡Gracias por confiar en ImporGas JJ! 🧡'
THANKS_CHOOSE = '💙 ¡Gracias por elegir ImporGas JJ! 🧡'


def is_installation(visit):
    return visit.tipo_tarea in INSTALLATIONS or visit.tipo_tarea.startswith('instalacion_')


def is_maintenance(visit):
    return visit.tipo_tarea in MAINTENANCE or visit.tipo_tarea.startswith('mantenimiento_')


def recipient_allowed(phone):
    """Empty is unrestricted; any configured value must be a valid exact number."""
    restricted = getattr(settings, 'VISIT_WHATSAPP_TEST_RECIPIENT', '').strip()
    return not restricted or bool(re.fullmatch(r'573\d{9}', restricted) and phone == restricted)


def technician_name(visit):
    if not visit.tecnico:
        return 'Pendiente de asignación'
    name = visit.tecnico.usuario_rel.nombre_completo if visit.tecnico.usuario_rel else visit.tecnico.usuario
    return name.strip() or 'Pendiente de asignación'


def greeting(name):
    return '¡Hola, {{nombre_cliente}}! 😊' if name else '¡Hola! 😊'


def render_template(name, default, values):
    templates = [t for t in QuickReply.objects.filter(name=name, active=True) if 'whatsapp_web' in t.channels]
    text = templates[0].text if len(templates) == 1 else default
    for key, value in values.items():
        text = text.replace('{{' + key + '}}', str(value or ''))
    if '{{' in text or '}}' in text:
        raise ValueError('Plantilla inválida')
    return text


def render_event(event):
    visit = event.visit
    if event.kind in ('maintenance', 'maintenance_resend'):
        equipment = event.equipment
        values = {'nombre_cliente': equipment.cliente.nombre.strip(), 'equipo': equipment.equipment_type.strip().lower(),
                  'fecha_ultima_atencion': (equipment.last_maintenance_on or equipment.installed_on).strftime('%d/%m/%Y')}
        if not values['equipo']:
            raise ValueError('Equipo no registrado')
        default = (greeting(values['nombre_cliente']) + '\n\n'
                   '🛠️ *¡Es momento de cuidar tu {{equipo}}!*\n\n'
                   'Recuerda realizar el mantenimiento preventivo para ayudar a conservar el buen funcionamiento de tu equipo.\n\n'
                   '📲 Responde a este mensaje y con gusto te ayudaremos a agendar tu mantenimiento anual.\n\n' + THANKS_TRUST)
        return render_template('Recordatorio de mantenimiento anual', default, values)

    updated = event.kind == 'updated'
    values = {'nombre_cliente': visit.cliente.nombre.strip(), 'numero_visita': visit.numero_tarea,
              'tipo_servicio': visit.get_tipo_tarea_display(), 'nombre_tecnico': technician_name(visit),
              'fecha_visita': visit.fecha.strftime('%d/%m/%Y'), 'hora_visita': visit.hora.strftime('%H:%M'),
              'direccion': visit.cliente.direccion.strip()}
    title = '📅 *Hemos actualizado tu visita técnica.*' if updated else '✅ *¡Tu visita técnica ya está agendada!*'
    date_label = '📅 Nueva fecha: ' if updated else '📅 Fecha: '
    support = 'Si tienes alguna inquietud, puedes responder a este mensaje.' if updated else 'Si necesitas ayuda, puedes responder a este mensaje.'
    address = '\n📍 Dirección: {{direccion}}' if values['direccion'] else ''
    default = (greeting(values['nombre_cliente']) + '\n\n' + title + '\n\n'
               '📋 Visita: #{{numero_visita}}\n🔧 Servicio: {{tipo_servicio}}\n' + date_label + '{{fecha_visita}}\n'
               '🕒 Hora: {{hora_visita}}\n👷 Técnico: {{nombre_tecnico}}' + address + '\n\n' + support + '\n\n' + THANKS_TRUST)
    return render_template('Visita técnica actualizada' if updated else 'Visita técnica agendada', default, values)


def render_completion(visit):
    report = visit.reporte
    equipment = (report.equipo_otro if report.equipo == 'otro' else report.get_equipo_display()).strip()
    completed_on = timezone.localtime(visit.pdf_generado_en, BOGOTA).date() if visit.pdf_generado_en else visit.fecha
    values = {'nombre_cliente': visit.cliente.nombre.strip(), 'numero_visita': visit.numero_tarea,
              'tipo_servicio': visit.get_tipo_tarea_display(), 'tipo_visita': visit.get_tipo_tarea_display(),
              'equipo': equipment, 'fecha_finalizacion': completed_on.strftime('%d/%m/%Y'),
              'fecha_visita': visit.fecha.strftime('%d/%m/%Y'), 'fecha_instalacion': visit.fecha.strftime('%d/%m/%Y'),
              'nombre_tecnico': technician_name(visit)}
    equipment_line = '\n🏠 Equipo: {{equipo}}' if equipment else ''
    advice = ('\n\n🛠️ Recuerda realizar el mantenimiento preventivo anual para cuidar tu equipo, según las recomendaciones del fabricante.'
              if equipment and (is_installation(visit) or is_maintenance(visit)) else '')
    default = (greeting(values['nombre_cliente']) + '\n\n✅ *¡Ya realizamos tu visita técnica!*\n\n'
               '📋 Visita: #{{numero_visita}}\n🔧 Servicio: {{tipo_servicio}}' + equipment_line + '\n'
               '📅 Fecha: {{fecha_finalizacion}}\n👷 Técnico: {{nombre_tecnico}}\n\n'
               '📎 Adjuntamos el informe técnico para que puedas consultarlo cuando lo necesites.' + advice + '\n\n' + THANKS_CHOOSE)
    return render_template('Instalación completada' if is_installation(visit) else 'Visita técnica finalizada', default, values)
