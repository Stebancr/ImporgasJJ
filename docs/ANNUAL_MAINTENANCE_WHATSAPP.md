# Automatización de visitas y mantenimiento anual

## Alcance y auditoría

Rama `codex/annual-maintenance-whatsapp-reminders`, basada en `2a66e265` (la rama de notificaciones de visitas, con las nueve correcciones previamente verificadas). La referencia `origin/dev` comprobada antes de crear la rama era `4cc209fc` y es antepasado de la base. Los otros worktrees se conservaron.

El proyecto ya finalizaba visitas web y offline mediante `_persist_visit_pdf`, con correo y notificación WhatsApp unificada en `_save_pdf_and_notify`. El CRM registra los mensajes, mantiene identificadores JID/LID y utiliza `dispatch_outbound_message`, adjuntos protegidos y el gateway Baileys 7.0.0-rc14. La nueva implementación usa ese transporte, sin incorporar Meta Cloud API ni otro proveedor. La versión del protocolo de WhatsApp Web se resuelve mediante la corrección heredada; las sesiones persistentes se conservan.

Antes de esta implementación no existía una entidad persistente que diferenciara los equipos de un cliente ni un vencimiento anual con historial. Los formularios de visitas exigían seleccionar técnico y sus guardados no programaban confirmaciones persistentes.

## Activación y configuración

- `VISIT_WHATSAPP_AUTOMATION_ENABLED=false` por defecto. La aplicación almacena las confirmaciones y recordatorios aunque el envío esté desactivado. Activar solo después de validar la autorización, las plantillas y el gateway en el entorno correspondiente. La bandera no altera el flujo previo de finalización de visitas.
- `WHATSAPP_GATEWAY_CONNECTION_ID` identifica el gateway autorizado para las nuevas automatizaciones. Se utiliza la configuración existente de Redis, Celery, autenticación HMAC, sesión y adjuntos.
- Celery Beat ejecuta `AppVisits.maintenance.recover_automations` cada dos minutos; el worker procesa `AppVisits.maintenance.send_automation`. El vencimiento vence a las 09:00 en `America/Bogota`. No se necesita un scheduler adicional ni una tarea ETA de un año en memoria.
- Una fecha de instalación o mantenimiento utiliza la fecha de la visita registrada. Es el dato disponible en el modelo, incluida la sincronización offline. La fecha de mantenimiento es fecha de la atención más N años naturales (por defecto 1, entre 1 y 10). El 29 de febrero se ajusta al último día de febrero cuando el año de destino no es bisiesto. Un equipo vencido sigue pendiente hasta que se documente su mantenimiento.

## Modelo y migración

`InstalledEquipment` preserva un cliente y una visita de instalación únicos por equipo, tipo de equipo, dirección, marca, referencia, serie, fechas, intervalo, ciclo, estado de retiro y autorización específica para recordatorios. Los datos comerciales desconocidos quedan vacíos. La FK nullable `VisitaTecnica.equipo_mantenimiento` vincula cada atención posterior; las filas históricas preexistentes no se reescriben. Desde el panel es posible agendar otra instalación con el mismo cliente, o agendar un mantenimiento vinculado al equipo sin duplicar el cliente.

`VisitAutomation` registra el tipo de evento, una clave lógica única, UUID estable, fecha de vencimiento, estado, intentos, siguiente intento, resultado y fecha de aceptación. Los agendamientos iniciales y sus cambios se diferencian por una revisión; cada equipo tiene una sola operación de recordatorio automático por ciclo. Un reenvío manual requiere confirmación e identificador de solicitud; el mismo identificador no crea otra operación. La instalación completada sigue utilizando el registro idempotente de notificación existente, con PDF definitivo y una plantilla específica.

Migraciones `0013_annual_maintenance_automations` (tablas nuevas, FK nullable, índice y restricción) y `0014_maintenance_manual_resend` (amplía los valores permitidos de tipo de evento). No eliminan columnas ni ejecutan cambios masivos de datos. Las instalaciones existentes no se importan en masa; se registra el equipo cuando se completa y verifica un informe de instalación. Los tipos de tarea de instalación y mantenimiento se identifican mediante los códigos existentes y prefijos `instalacion_`/`mantenimiento_`, además de `revision_periodica` para mantenimiento vinculado. El informe técnico determina el tipo de equipo, incluido el campo Otro; cada instalación registra un equipo. No se deduce qué equipo se atendió solo del nombre del cliente.

## Ciclo funcional

1. Agendar una visita, con técnico asignado o pendiente, y registrar la evidencia de autorización si la persona la proporcionó. En la misma transacción se persiste una confirmación. Un cambio de técnico, fecha, hora o tipo crea la actualización; los eventos pendientes reemplazados o de una visita cancelada se cancelan. Los guardados idénticos reutilizan la operación.
2. Finalizar una instalación desde web, técnico u offline. Solo después del PDF válido se registra el equipo y su primer ciclo de mantenimiento. El mensaje de finalización incorpora el equipo, fecha, técnico, recomendación de mantenimiento preventivo y el PDF adjunto original.
3. En administración, sección Mantenimientos programados, completar marca, referencia, serie, intervalo y consentimiento específico de recordatorios. Suspender/remover el equipo impide nuevos envíos. La autorización se almacena con fecha, origen y teléfono normalizado; se revoca explícitamente al suspender, y la reactivación requiere evidencia.
4. Beat selecciona los eventos vencidos y elegibles con límite de 100 por ejecución. El worker valida fecha, estado, autorización, número y conversación. El mensaje queda en CRM con el mismo UUID del evento. Un contacto sin conversación previa puede abrirse administrativamente por el flujo existente de visitas, con verificación del teléfono.
5. Al completar un mantenimiento vinculado, se registra la fecha, se cierra el evento pendiente del ciclo anterior y se programa el nuevo vencimiento. Una finalización reenviada o repetida no vuelve a aumentar el ciclo. Un equipo retirado conserva su historial.

## Plantillas del CRM

Crear una respuesta rápida activa con canal `whatsapp_web` y uno de los nombres exactos siguientes. Si no existe, se usa un texto predeterminado; las variables no reconocidas provocan un error controlado.

| Nombre | Variables |
|---|---|
| Visita técnica agendada | `nombre_cliente`, `numero_visita`, `tipo_servicio`, `nombre_tecnico`, `fecha_visita`, `hora_visita`, `direccion` |
| Visita técnica actualizada | Las mismas que agendada |
| Visita técnica finalizada | `nombre_cliente`, `numero_visita`, `fecha_visita`, `fecha_finalizacion`, `tipo_visita`, `tipo_servicio`, `equipo`, `nombre_tecnico` |
| Instalación completada | Las mismas que visita finalizada, y `fecha_instalacion` |
| Recordatorio de mantenimiento anual | `nombre_cliente`, `equipo`, `fecha_ultima_atencion` |

Se usan delimitadores `{{variable}}`. La recomendación de mantenimiento es informativa. No se incluyen enlaces de agendamiento no confirmados.

## Seguridad e idempotencia

La autorización para informar sobre una visita y para recordatorios posteriores se registra por separado. Un número con WhatsApp confirmado por `onWhatsApp()` no demuestra identidad ni aceptación. Se conserva el requisito del CRM de una interacción real del cliente durante las últimas 24 horas. Baileys permite técnicamente enviar texto y documentos mediante el protocolo Web, pero es una biblioteca no oficial y no acredita autorización de mensajes proactivos por WhatsApp. La política de la Plataforma Business contempla plantillas aprobadas para iniciar mensajes; esas plantillas no se habilitan mediante las respuestas rápidas locales. Ante ausencia de interacción válida, el evento espera o se gestiona manualmente. No se simulan entradas de clientes, no se ingresa por otro proveedor ni se crea una excepción global a la ventana.

Los eventos se reclaman con bloqueo de fila PostgreSQL y UUID único antes de usar la red. Los dos workers simultáneos no pueden crear una segunda operación. Los fallos anteriores a la entrega se conservan con espera progresiva; una entrega incierta jamás se reenvía automáticamente. Beat recupera operaciones detenidas consultando la confirmación persistida en CRM. Los estados de aceptación se distinguen de la entrega real. Los datos no dependen de la caché ni de la sesión local del gateway. La base de datos y el worker controlan la programación, Redis transporta tareas. Se mantiene el límite y autenticación internos del gateway.

API administrativa: `GET /visits/mantenimientos/` con filtros y paginación. `PATCH /visits/mantenimientos/{id}/` actualiza los datos del equipo. `POST /visits/mantenimientos/{id}/` gestiona autorización, suspensión, reintento, reenvío explícito, apertura CRM o agendamiento. La lectura es local y los permisos existentes de visitas y CRM se verifican para la acción correspondiente.

Fuentes consultadas: [Política de mensajería de WhatsApp Business](https://business.whatsapp.com/policy/) y [documentación de Baileys](https://baileys.wiki/introduction).

## Verificación y rollback

Ejecutar `python manage.py check`, `python manage.py makemigrations --check --dry-run`, `python manage.py migrate --plan` y `python manage.py test AppVisits crmChat transactional_mail --noinput` dentro de Docker. Para frontend usar `npm ci`, `npx tsc --noEmit`, `npm run lint` y `npm run build` en un contenedor. Para gateway `npm ci`, `npm audit`, `npm test`, `npm run build`. Se usan números ficticios y mock del gateway en los tests. El recorrido simulado de instalación, PDF, vencimiento, CRM y mantenimiento posterior se verifica en `AppVisits.test_maintenance`.

Para desactivar envíos, establecer `VISIT_WHATSAPP_AUTOMATION_ENABLED=false` y reiniciar de forma controlada backend, worker y Beat de desarrollo. Conservar las migraciones, tablas, historial y volúmenes. La base anterior a la integración es `2a66e265`; un rollback de código debe hacerse desde Git mediante una rama segura y preservando registros. No revertir destructivamente las dos migraciones una vez existan equipos o notificaciones. No restaurar ni borrar datos, media ni sesiones de Baileys. Antes de cualquier envío real nuevo será necesaria una autorización expresa del número y del alcance de la prueba.

### Evidencia de la validación local

- PostgreSQL 16 y Redis 7 de CI saludables. Las migraciones 0013 y 0014 se aplicaron en `imporgas_ci` y el plan posterior quedó vacío.
- La prueba con dos transacciones concurrentes creó una única confirmación. Dos tareas concurrentes enviaron una sola operación; una confirmación externa colisionada no rotó el UUID.
- Celery Beat y un worker reales procesaron un evento vencido sin consentimiento: `waiting`, autorización pendiente, cero mensajes. El evento permaneció único después de reiniciar ambos contenedores.
- En una segunda prueba de integración, un gateway HTTP local simulado con verificación HMAC y lista de un único destinatario ficticio aceptó tres operaciones distintas. El gateway de prueba descargó el PDF por la URL firmada y verificó el encabezado `%PDF-` y el tipo `application/pdf`. La base registró un PDF adjunto, una confirmación, un recordatorio y un nuevo ciclo después del mantenimiento. El vencimiento inicial fue 2026-12-20 y el siguiente 2027-12-21. Tras la renovación se verificó que el panel puede mostrar el último mensaje anterior junto al recordatorio pendiente del nuevo ciclo.
- Chromium en Docker comprobó la lista, autorización y agendamiento a 1440, 768 y 390 píxeles, sin desplazamiento horizontal de la página. Las capturas se conservaron localmente con datos ficticios.
- `npm audit` del gateway reportó cero vulnerabilidades, con 42 pruebas aprobadas y compilación correcta. La instalación del frontend informó 10 vulnerabilidades de las dependencias existentes (5 moderadas, 3 altas y 2 críticas). El lockfile no fue modificado en esta tarea; se requiere una auditoría independiente antes de aprobar su publicación. TypeScript, lint y build finalizaron correctamente.

Scripts reproducibles de verificación: `scripts/test_maintenance_browser.cjs` (Playwright 1.58.2, API simulada), `scripts/test_maintenance_mock_gateway.py` (servidor HTTP local que exige `MOCK_GATEWAY_SECRET` y rechaza destinatarios diferentes al ficticio) y `scripts/test_maintenance_full_cycle.py` (ejecución desde `manage.py shell` del worker de CI, con `DEBUG`, `imporgas_ci`, `annual-ci-mock` y URL local obligatorios). La prueba HTTP usa las mismas funciones de envío, firma y descarga que la aplicación; nunca se conecta a WhatsApp. Los archivos PDF y capturas son evidencias locales y quedan fuera de Git. Para reproducir el ciclo, iniciar PostgreSQL y Redis del proyecto `visits-whatsapp-ci`, aplicar migraciones, iniciar el mock en su red con nombre `annual-maintenance-flow-mock` y puerto 3001, un backend Gunicorn local con nombre `annual-maintenance-flow-web` en puerto 8000 y un worker con los mismos medios de prueba montados. En el worker configurar `VISIT_WHATSAPP_AUTOMATION_ENABLED=true`, `WHATSAPP_GATEWAY_CONNECTION_ID=annual-ci-mock`, `WHATSAPP_GATEWAY_URL=http://annual-maintenance-flow-mock:3001`, `CRM_GATEWAY_MEDIA_BASE_URL=http://annual-maintenance-flow-web:8000` y la misma clave sintética de CI para `CRM_INTERNAL_SERVICE_TOKEN`. Ejecutar el script por stdin de `python manage.py shell` dentro del worker. El script impide una segunda generación de los registros ficticios; no eliminar datos de una ejecución para repetirla. En una ejecución posterior, usar otra base aislada o las pruebas automatizadas de Django.

No se realizó ningún envío real nuevo. La vinculación de WhatsApp validada en la tarea anterior no se utilizó para esta prueba. Los cambios permanecen en desarrollo local.

Resultado final backend: 259 pruebas descubiertas y ejecutadas, 259 aprobadas, ninguna fallida ni omitida. `check` identificó cero problemas y `makemigrations --check --dry-run` no detectó cambios. Las pruebas incluyeron el agendamiento explícito sin técnico, permisos administrativos, dos workers concurrentes, reenvío manual idempotente, fecha bisiesta, renovación y consulta del último mensaje. Los contenedores temporales de worker, Beat, backend HTTP y mock se detuvieron después de la validación. PostgreSQL y Redis de CI se conservaron saludables, al igual que los registros y archivos de prueba. No se eliminaron volúmenes.

### Prueba real autorizada posterior

Se recuperó la conexión de desarrollo `visit-real-test` y se verificó que la cuenta vinculada correspondía al propio destinatario expresamente autorizado. La visita ficticia #1001 generó los tres mensajes mediante el transporte real Baileys. El worker ordinario comprobó primero que no existía una interacción entrante válida para ese número. La prueba de autoenvío utilizó un adaptador temporal de ejecución limitado a la sesión y visita autorizadas, sin crear entradas ficticias ni modificar el control reactivo de la aplicación. Cada mensaje quedó marcado `development_self_test` y con su UUID persistente. El gateway aceptó confirmación, instalación con PDF y recordatorio anual. El PDF fue comprobado por hash y se registró un único adjunto. El vencimiento efectivo del equipo es 2027-12-21; el vencimiento de la operación se adelantó temporalmente para la prueba y se restauró posteriormente. Se verificaron tres mensajes y tres UUID únicos; no se reenvió ninguna operación.

Durante la primera ejecución se detectó el límite de 100 caracteres de la ruta de almacenamiento compartida con los adjuntos del CRM. Se ajustó la ruta interna al límite de ambos campos conservando el nombre de descarga, y se añadió una prueba con un nombre de cliente largo. La confirmación aceptada se conservó y se continuó únicamente con los dos envíos pendientes.


El titular confirmó la recepción de los tres mensajes. Después de la prueba, se mejoraron los textos predeterminados con saludo personalizado a partir del nombre del cliente de la visita o del equipo asociado, títulos en negrita compatibles con WhatsApp, emojis y bloques de datos legibles. Las plantillas personalizadas activas del CRM se conservan. No se realizó un segundo envío real para probar el diseño del mensaje. La automatización se volvió a desactivar tras la prueba controlada.

## Liberación selectiva sobre main

La rama de liberación parte de `dc672348` (main con revocación JWT y aislamiento del entorno del gateway). Se incorporaron únicamente las funcionalidades de QR, visitas y mantenimiento, preservando la renovación y revocación de Socket.IO y la versión de Zod ya corregida. Baileys conserva `7.0.0-rc14`. Se centralizaron las plantillas en `AppVisits.notification_templates`, con los cuatro mensajes definitivos, fecha de finalización en Bogotá, asteriscos simples y agradecimientos 💙 ... 🧡. Se omite dirección o equipo cuando faltan; la recomendación anual solo corresponde a instalaciones y servicios de mantenimiento elegibles. El nombre procede del cliente de la visita o equipo. Las plantillas CRM personalizadas válidas se conservan.

`VISIT_WHATSAPP_TEST_RECIPIENT` permite restringir las automatizaciones nuevas y la notificación del informe a un único número normalizado durante la prueba controlada. Configuración inválida bloquea los envíos. En producción, mantener esta clave configurada y retirar el límite solo después de confirmar recepción, revisar el backlog y cancelar recordatorios sintéticos pendientes. La bandera `VISIT_WHATSAPP_AUTOMATION_ENABLED` se activa inicialmente solo para el alcance de prueba. La política reactiva sigue requiriendo interacción real del cliente y consentimiento.

El PR de clientes y portada #18 contiene una migración alternativa `AppVisits.0012` y queda fuera de esta liberación; deberá reconciliar su numeración antes de una promoción futura. No se integran los PR de World Office, TCC o pagos. La revisión local mostró 262 pruebas de backend, 46 de gateway, control de JWT y auditoría de runtime del gateway aprobados. Se actualizaron dependencias compatibles del frontend para resolver los hallazgos del control obligatorio de producción.

Auditoría previa del servidor: main limpio en `dc672348`, servicios de aplicación saludables; el gateway responde `logged_out`, la integración configurada está inactiva. El volumen conserva un archivo de autenticación legible con identidad, pero no acredita una sesión actualmente registrada. Se creó y verificó un respaldo privado de PostgreSQL, configuración y archivos de autenticación con permisos restrictivos y se verificó media existente. No se fuerza QR, logout o sustitución de la sesión. La prueba real exige recuperar la conexión existente y comprobar una interacción entrante auténtica; si la cuenta fue desvinculada por el proveedor, se requiere gestión explícita del administrador antes de la activación general.
La migración 0015 conserva valores predeterminados en PostgreSQL para los tres campos no nulos de autorización e intentos agregados en 0012. Así, una imagen anterior puede insertar nuevas visitas sin revertir el esquema. El plan de despliegue aplica todas las migraciones de visitas en una transacción PostgreSQL para evitar una ventana intermedia sin defaults. No se alteran valores históricos ni se elimina información.
