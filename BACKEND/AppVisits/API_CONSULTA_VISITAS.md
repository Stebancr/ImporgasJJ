# API de consulta de visitas técnicas

Método GET /api/visits/integracion/

Autenticación: Authorization: Bearer <token de 20 dígitos>. Se configura únicamente el hash SHA-256 mediante VISIT_REPORT_API_TOKEN_SHA256 en el backend. Vacío o inválido desactiva el acceso. Un nuevo hash revoca el token anterior. No utilizar el token como parámetro de URL.

Parámetros opcionales: fecha_desde y fecha_hasta (AAAA-MM-DD), numero_visita (coincidencia exacta), estado (código del estado), page y page_size (100 por defecto, máximo 200). La respuesta paginada contiene count, next, previous y results. Los importes se devuelven como cadenas decimales de dos posiciones o null si faltan. El costo final es valor_visita, como en el archivo Excel actual.

Cada resultado contiene numero_visita, fecha, creada_por, tecnico, cliente, telefono, tipo_servicio, costo_inicial, costo_final, estado y pdf. El enlace PDF firmado utiliza la ruta protegida existente, es válido durante siete días y se puede abrir directamente. Devuelve null si el informe no está disponible o la visita no está finalizada. Consultar el informe nunca genera documentos ni modifica visitas. Los enlaces ya emitidos siguen su vencimiento y revocación existentes aunque se rote el token de la API.

El token permite consultar todas las visitas técnicas. Guardarlo en un gestor de secretos del consumidor, utilizar HTTPS en producción y conservar las respuestas con protección de datos personales. La API está limitada a 60 consultas por minuto y no permite métodos de escritura.
