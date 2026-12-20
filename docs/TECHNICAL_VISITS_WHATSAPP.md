# Notificaciones WhatsApp de visitas técnicas

Base: origin/dev 4cc209fcbb4e31cbfb2480bd63ed1a495f670cda.
Rama: codex/technical-visits-whatsapp-notifications.

La finalización existente genera y valida el PDF antes de registrar correo y solicitar el envío. La tarea persiste un UUID por operación, valida la autorización vinculada al número de la visita, selecciona una conversación reactiva inequívoca, crea un mensaje document con el PDF definitivo y emplea la entrega firmada del CRM. La recuperación de pendientes está programada cada dos minutos. Un estado incierto requiere verificación humana en el CRM antes de repetir. Un reenvío explícito de una operación aceptada usa otro UUID.

Se conserva la ventana de 24 horas. Una conversación antigua o inexistente requiere contacto manual y una nueva interacción. La API oficial de WhatsApp Business permite iniciar comunicaciones mediante plantillas aprobadas con consentimiento, y requiere una integración y autorización independiente de la política de cero costos del proyecto.

Baileys documenta onWhatsApp para verificar existencia de cuenta, pero la existencia no confirma identidad ni consentimiento. La implementación exige una identidad CRM y conversación entrante verificada; consulta únicamente el número autorizado cuando no existe una conversación reciente, sin iniciar conversaciones ni enumerar números. LID se admite cuando existe un alias telefónico verificado en la identidad del canal.

La plantilla interna opcional se configura en CRM con nombre Visita técnica finalizada, canal whatsapp_web y las variables nombre_cliente, numero_visita, fecha_visita y tipo_visita entre dobles llaves. De lo contrario se utiliza el texto predeterminado.

Migración 0012 agrega consentimiento, UUID y seguimiento a VisitaTecnica. Se aplica hacia adelante. Para rollback, detener el worker de esta revisión antes de restaurar el código anterior; conservar el esquema aditivo, archivos y registros de operaciones.

Fuentes: https://baileys.wiki/messaging/chat-management y https://business.whatsapp.com/policy/.

La recepción real requiere una cuenta y destinatario explícitamente autorizados, aprobación de las pruebas y resolución de los hallazgos de dependencias. No se efectuó ningún envío real.

Validación Docker: 245 pruebas backend, 39 pruebas gateway, Django check sin incidencias, makemigrations sin cambios pendientes, TypeScript/lint/build aprobados. npm audit --omit=dev detectó 11 vulnerabilidades del árbol existente (4 moderadas y 7 altas); revisar antes de activar. La prueba real está pendiente de autorización específica.

Chromium: escritorio 1440 px, tableta 768 px y móvil 390 px pasaron con API simulada. Se comprobó consentimiento, activación del botón y estado pendiente sin duplicar la solicitud. Se retiró la indicación antigua de envío manual que aparecía redundante en el detalle.
