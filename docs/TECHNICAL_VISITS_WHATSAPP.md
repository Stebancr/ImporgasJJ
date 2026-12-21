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

## Continuación: QR, seguridad y conversaciones

Base de la rama: origin/dev 4cc209fcbb4e31cbfb2480bd63ed1a495f670cda. Trabajo previo: 2eb88206 y 7a4eb955. Las referencias remotas se actualizaron y origin/dev no cambió. No se incorporaron commits de otros worktrees.

### Diagnóstico QR

El ensayo reproduce nueve desconexiones temporales 408 hasta agotar el contador, solicita dos veces un nuevo QR simultáneamente, comprueba una única apertura del socket, ignora eventos anteriores, comprueba vencimiento y renovación. La operación manual anterior de reconnect mantenía el contador agotado; force_qr eliminaba autenticación antes de terminar el socket precedente; los temporizadores del QR podían modificar el estado después de otro intento. Además, la interfaz bloqueaba el botón durante reconnecting y podía conservar el último estado en tiempo real después de perder conexión. El nuevo flujo cancela temporizadores, restablece el contador manual, conserva credenciales, identifica la generación del socket y la revisión del QR, y vuelve a comprobar la autorización Socket.IO antes de entregar estados sensibles. La preparación de la caché de salida se realiza antes de abrir el socket para registrar listeners sin una espera intermedia.

No se atribuye el fallo real de la cuenta a una causa específica de red o autenticación de WhatsApp, porque los eventos de desconexión de aquel incidente no están disponibles. El gateway local se observó healthy, sin reinicios, y no se cambió su sesión. La prueba de vinculación real sigue pendiente de autorización. Credenciales registradas inválidas requieren revisión y autorización expresa para desvincular.

### Vulnerabilidades del árbol npm anterior

| Paquete | Antes | Después | Mínimo corregido conocido | Severidad | Introducido por / impacto |
|---|---|---|---|---|---|
| body-parser | 2.3.0 | 2.4.0 | 2.4.0 | alta | Express; DoS GHSA-27r3-jxmh-p828 |
| engine.io | 6.6.10 | 6.6.13 | 6.6.13 | alta | Socket.IO; DoS GHSA-v775-f652-7rv6 y GHSA-c8pq-854x-25q2 |
| follow-redirects | 1.16.0 | 1.16.3 | posterior a 1.16.1 | alta | Axios; fuga de credenciales GHSA-q3jh-wrc6-jgq8, GHSA-8r9p-f939-6h3c y GHSA-mrwp-f3q8-3g9p |
| ip-address | 10.7.2 | 10.7.7 | posterior a 10.7.3 | moderada | express-rate-limit; DoS GHSA-rxp7-6hxx-x8q5 |
| music-metadata | 11.15.0 | 11.16.1 | 11.16.0 | moderada | Baileys; análisis multimedia GHSA-f94x-6692-553q, GHSA-5gfj-9q3v-qfp3, GHSA-53v6-4h7p-p4gj, GHSA-jjpr-9cvf-cq55 |
| qs | 6.16.0 | 6.17.2 | 6.16.1 para el aviso inicial | moderada | Express/body-parser; DoS GHSA-6pq8-jhm2-2vcw |
| semver | 7.8.5 | 7.8.6 | 7.8.6 | moderada | sharp; ReDoS GHSA-rfgr-cjwv-66j6 |
| sharp | 0.35.4 | 0.35.6 | 0.35.5 | alta | procesamiento multimedia; CVE-2026-96889 |
| socket.io-adapter | 2.5.8 | 2.5.9 | actualización del árbol ws | alta | Socket.IO/WS |
| source-map-js | 1.2.1 | 1.3.0 | 1.2.2 | alta | postcss; DoS GHSA-68fv-2mgg-jv7q |
| tinypool | 1.1.1 | retirado del árbol | 2.1.2 o eliminar dependencia | crítica | Vitest; ejecución de código GHSA-5gmw-xhrv-c9v3 y GHSA-85c8-ppgw-ccpr |
| vite | 7.3.6 | 7.3.8 | 7.3.8 en serie 7 | crítica | Vitest; GHSA-p4f5-76q4-ffq7 y avisos de archivos/editores |
| vitest | 3.2.7 | 4.1.12 | 4.1.12 con mocker corregido y sin tinypool | crítica | herramientas de pruebas |
| ws | 8.21.3 | 8.23.4 | 8.23.0 | alta | Baileys/engine.io/socket.io-adapter; DoS GHSA-37g9-w4hg-h9qr |
| zod | 4.1.11 | 4.6.6 | 4.6.6 | alta | validación de solicitudes GHSA-mrhx-c7xc-m3w5 |
| @vitest/mocker | 3.2.7 | 4.1.12 | 4.1.12 | moderada | Vitest; GHSA-82fw-gwwq-j7x9 y GHSA-qxg6-89mg-rqv8 |

Referencias verificables en https://github.com/advisories/ seguido del identificador GHSA. Versiones finales exactas en package-lock.json. Baileys permanece 7.0.0-rc14, Express 5.1.0 y Socket.IO 4.8.1; se actualizaron las transitivas. No se cambió el formato de autenticación por versiones. La regeneración del lockfile desde un manifiesto explícito en carpeta temporal y la restricción de Vite a 7.3.8 solucionaron un fallo npm 10 de resolución esbuild de la primera propuesta. npm ci y auditorías de producción/desarrollo observaron cero vulnerabilidades en ese lockfile. La compatibilidad real de sesiones debe comprobarse con una cuenta de pruebas.

### Apertura administrativa

El endpoint POST de WhatsApp de visita admite open_conversation. Usa la cuenta configurada, valida el teléfono normalizado, aliases JID/LID y la correspondencia de contacto. Reutiliza el hilo existente, incluso cerrado para consulta histórica. Al faltar, exige consentimiento y consulta individual confirmada para crear una conversación pendiente de interacción sin mensajes. No concede permiso de envío. La bandeja abre el ID directo por un filtro validado y usa las autorizaciones existentes. La ventana de 24 horas se conserva. La recuperación de notificaciones inciertas puede conciliar el estado confirmado persistido en el CRM y nunca reenvía automáticamente una operación incierta.

Rollback: detener gateway/workers de la revisión, volver a construir el código anterior con su lockfile correspondiente sin tocar directorios de autenticación ni volúmenes; mantener el esquema aditivo de 0012. Se mantiene pendiente la prueba real expresamente autorizada.

### Resultado de validación de la continuación

- Docker/Django: check sin errores, makemigrations --check sin cambios, migrate --plan correcto. 246 pruebas AppVisits, crmChat y transactional_mail aprobadas. PostgreSQL y Redis de CI healthy.
- Gateway: npm ci reproducible con npm 10, npm audit y npm audit --omit=dev cero hallazgos, npm ls --all exitoso, 40 pruebas en 7 archivos aprobadas y compilación TypeScript exitosa.
- Frontend: TypeScript, ESLint y build aprobados. Chromium confirmó envío simulado de la visita y navegación directa al hilo, con capturas en 1440, 768 y 390 px. También verificó el botón Generar nuevo QR a partir de un estado de reconexión agotada. El placeholder de imagen en esa captura es deliberadamente ficticio.
- Los tests de entrega utilizan el transporte simulado. El QR de prueba de gateway es un evento simulado, no una vinculación real; no se desconectó el gateway local ni se usó información de clientes.
- Advertencia residual del build frontend: chunk principal mayor a 500 kB. No hay nuevas migraciones en esta continuación.
