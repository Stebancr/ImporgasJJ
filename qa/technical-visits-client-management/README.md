# Gestión de clientes y reapertura de visitas

## Uso
En Visitas técnicas, abre Clientes para consultar, crear y editar fichas, sus direcciones y el historial. Agendar visita carga la ficha en el formulario. También se puede seleccionar o registrar un cliente directamente desde Nueva visita. La visita guarda una copia de los datos, incluso al elegir una dirección registrada. Una edición posterior de la ficha no modifica esa copia ni el PDF. No se crean credenciales del e-commerce.

Las fichas reutilizan ClienteVisita con claves únicas de teléfono, correo y documento. Las visitas anteriores sin ficha vinculada mantienen sus datos. Las coincidencias se devuelven para selección explícita. Las fichas nuevas requieren teléfono, correo, nombre y dirección según las validaciones existentes del formulario de visitas.

El detalle administrativo permite agendar, iniciar, cancelar, volver a pendiente y reabrir conforme a las transiciones de state_views.py. La finalización requiere el reporte técnico y utiliza el flujo de PDF existente. El motivo es obligatorio al reabrir o cancelar. Los cambios registran responsable, fecha, origen y destino. Al reabrir, el informe previo queda archivado, se revocan sus enlaces anteriores y la orden conserva su identificador. El técnico asignado puede iniciar o finalizar nuevamente; las operaciones offline anteriores a la reapertura se rechazan y una operación nueva mantiene su idempotencia. No se vuelven a enviar automáticamente correos ya registrados.

Las fotografías temporales que ya se purgaron según la política anterior permanecen documentadas en su PDF original; no es posible recuperarlas como archivos independientes. Las evidencias conservadas y las nuevas de correcciones se mantienen. El acceso a los informes anteriores requiere permisos administrativos.

## Migraciones
0012_reusable_visit_contacts, 0013_client_addresses_visit_state y 0014_expand_pdf_path son aditivas (la última amplía la longitud de la ruta). No reescriben visitas históricas. Se aplican en una base aislada durante pruebas. Para integrar posteriormente con main hay que conciliar las ramas de migraciones de AppVisits, porque main ya contiene migraciones distintas de WhatsApp. No revertir migraciones con datos de fichas o informes archivados sin respaldo.

## Pruebas
Docker PostgreSQL aislado: check, makemigrations --check --dry-run, migrate --plan y test AppVisits. TypeScript y Vite en Node 20. El guion ui.cjs utiliza Playwright dentro de Docker con datos sintéticos y API interceptada para comprobar la sección de clientes, selector de dirección y reapertura con motivo en escritorio y móvil. No contacta clientes ni servicios reales. El código nativo de la aplicación móvil de técnicos no está en este repositorio; se comprueban sus endpoints autenticados de consulta, inicio, finalización y sincronización offline mediante las pruebas Django.
