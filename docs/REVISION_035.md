# Revisión técnica · 26 de diciembre de 2026

## Evidencia y alcance

Se contrastaron las notas de diseño del 2 y 5 de diciembre con el código de main en 5a02332 y el candidato 035. El cierre de diseño de T2 permanece registrado. Esta revisión documenta los puntos que necesitan verificación técnica o una decisión. No certifica cumplimiento ni autoriza cambios de acceso.

| Referencia | Evidencia observada | Seguimiento |
|---|---|---|
| B-01 | services/modules.py valida el nombre del prestamista, conserva otras claves de config_json y devuelve el diccionario. | Pendiente limitar lectura y escritura a campos autorizados por módulo, revisando compatibilidad. |
| B-02 | routers/leads.py consulta por organización. Compartir registros dentro de la organización y aislar organizaciones son comprobaciones distintas. | Validar matriz de lectura, propiedad y traspaso entre dos usuarios del mismo negocio, incluyendo LENDING. |
| B-03 | routers/platform.py requiere superadministrador para el directorio de personal y devuelve nombre y correo. | Confirmar campos mínimos necesarios para soporte antes de cambiar el contrato. |
| B-04 | routers/admin.py usa OWNER_ADMIN sin dependencia explícita de CORE. | Verificar expectativas de administración y recuperación antes de cambiar la política. |
| B-05 | models.py mantiene obligatorio el propietario de leads. routers/leads.py lo copia al convertir. | Conservar las altas humanas y diseñar por separado la identidad de las ingestas externas. |
| B-06 | dependencies/auth.py validaba pertenencia al negocio. | Esta rama también exige que el responsable solicitado esté activo. Revisar otros asignadores antes de cerrar. |
| B-07 | routers/customers.py limita el borrado de documentos al dueño y asesor de crédito. | El botón en 09-extensions.js ahora respeta esos roles. Verificar en dispositivos reales. |
| audit.py | services/audit.py filtra claves de primer nivel. | Se agregan curp y config_json. Auditar objetos anidados y mensajes de error por separado. |
| C-04 | El acuerdo histórico registra opción 3 y propiedad nula solo para ingreso no humano. El modelo actual exige propietario. | Falta validar el contrato completo de actores, asignación y trazabilidad. El simulador no crea contactos. |
| C-07 | models.py rechaza actualización y borrado ORM de la bitácora. | Esto no demuestra retención externa inmutable. Faltan política, costo y prueba de recuperación. |

## EV-E1 y E3-03 · observación de solo lectura

Render reportó como activo el commit a4c0457 del PR 33, con revisión esperada 034. Se observó la configuración de arranque de Alembic, comprobación privada y Uvicorn, con ruta de salud /api/health. No se consultó directamente la tabla de revisiones de producción.

- Web en Oregón, una instancia de 0.5 CPU y 512 MB. Entre 20:42 y 21:42 UTC las muestras de cinco minutos llegaron a 155.1 MiB de memoria y 0.0021 CPU. No hubo tráfico HTTP apreciable en la serie. Esta muestra no permite estimar latencia ni capacidad bajo carga.
- PostgreSQL 18 en Oregón, disponible, 0.1 CPU y 256 MB, disco de 1 GB sin crecimiento automático y lista de acceso externo vacía. Entre 20:44 y 21:44 UTC hubo hasta cinco conexiones y 69.1 MiB de memoria en las muestras. Falta medir espacio libre y contrastar límites del pool.
- Render expone etiquetas de severidad. Faltan evidencia del periodo de retención efectivo, personas con acceso, canal de aviso y recepción de una alerta controlada. Se consultaron metadatos, sin descargar registros de clientes. No se verificó un respaldo real.

## Pruebas reproducibles

Ejecutar la suite de CI y revisar tests/test_catalog_files.py, test_commerce_sales.py, test_recovery_and_close.py, test_platform_admin.py y test_commerce_delivery1.py. Verificar además historial, notas, conversación, roles y permisos en la lista de aceptación. La verificación de hardware móvil y del POS real sigue pendiente.
