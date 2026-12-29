
# Revisión funcional del Inbox · INBOX-04 a INBOX-07

Revisión de la rama de pruebas sobre la versión `5a9498e`. Se usaron negocios, citas y mensajes ficticios. Las respuestas de Meta se simularon. Las pruebas automatizadas de GitHub para cada revisión son el registro de resultados.

## Hallazgos reproducidos y correcciones

| Caso | Resultado antes de la corrección | Comportamiento que verifican las pruebas |
|---|---|---|
| Baja mediante ID y contacto posterior por teléfono | Se volvía a habilitar la respuesta | El bloqueo se conserva si ambos identificadores aparecieron juntos en un mensaje firmado del mismo negocio y conexión. |
| Baja por teléfono y contacto posterior solo con ID | Se volvía a habilitar la respuesta | Se aplica el mismo control en sentido inverso. Un negocio distinto conserva sus propios permisos. |
| Remitente en dos fichas | Se podía contestar desde la última ficha | Se suspenden las respuestas integradas y los recordatorios mientras haya ambigüedad. Las fichas siguen separadas. |
| Revisión del más reciente primero | Se podía responder con pendientes y el orden de vinculación podía dejar la respuesta bloqueada después | La respuesta espera a que termine la revisión del remitente. Vincular textos antiguos de la misma identidad conserva la referencia al más reciente. |
| El proveedor devuelve el mismo ID en dos intentos distintos | La segunda confirmación producía un error interno | El segundo intento queda sin confirmar. El ID conserva su primera asociación. Se impide repetir el intento. |

## Controles adicionales

- **Recepción.** El propietario puede registrar una baja desde la cola privada con confirmación explícita. La acción se audita y mantiene el contenido fuera de la bandeja compartida. Funciona sin permisos de envío.
- **Equipo.** Las lecturas son personales y los cambios de responsable llevan versión. El cliente comprueba la sesión antes de cada solicitud y antes de usar su respuesta. Si cambia la sesión, limpia el Inbox y los borradores.
- **Recordatorios.** Las comprobaciones de identidad se comparten con las respuestas. El permiso requiere coincidencia exacta de la ficha, la conexión y los identificadores. La baja prevalece. La cita, la plantilla y el permiso se comprueban al confirmar.
- **Pruebas.** Los casos están en [recepción](../tests/test_wa_inbox.py), [respuestas](../tests/test_wa_replies.py), [equipo](../tests/test_inbox_team.py), [citas](../tests/test_wa_appointments.py) y [concurrencia](../tests/test_commerce_concurrency.py). La revisión conserva la migración 040.

## Límites antes de una prueba conectada

- Si el proveedor nunca presentó juntos el ID y el teléfono, NURA no puede establecer por sí sola que pertenecen a la misma persona. Verificar las identidades y los permisos antes de habilitarlos.
- Las solicitudes de baja redactadas libremente requieren revisión humana. Los mensajes ambiguos permanecen pendientes y los vínculos erróneos ya confirmados requieren revisión manual. No hay reasignación automática ni reactivación automática de bajas.
- Revisar la lista de operadores y destinatarios, resolver el pendiente WA-01 y validar el número, la plantilla, las bajas y los acuses reales con un participante autorizado. Una prueba simulada no acredita entrega real. Mantener los envíos desactivados hasta contar con autorización.
