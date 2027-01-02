# NURA CRM

NURA CRM reúne conversaciones, citas, cotizaciones, ventas y cobros en el historial de cada cliente. Cada negocio tiene sus propios datos, permisos y módulos.

**Tu Día 3.0 · en revisión** · Basado en [Tu Día #72](https://github.com/joseluisespinosa111095-droid/NURA/pull/72). Sin migraciones adicionales a `048`.

[Guía rápida](#guía-rápida) · [WhatsApp](#whatsapp-en-el-inbox) · [Modules](#what-is-available) · [Local setup](#local-development) · [Deployment](#deployment-and-schema-checks) · [Tests](#tests)

## Estado actual de NURA

| Área | Qué puedes hacer hoy |
|---|---|
| Inicio y Tu Día | Consultar las citas de hoy debajo de las acciones de venta y cotización, revisar pendientes y retomar contactos. |
| Agenda | Configurar horarios y pausas por integrante, consultar disponibilidad y reprogramar citas sin perder el historial. |
| Inbox compartido | Asignar conversaciones, filtrar mensajes sin leer y consultar tiempos de respuesta. Cada integrante tiene su propio contador. |
| WhatsApp · piloto restringido | Responder desde NURA con texto, respuestas rápidas, notas de voz y archivos. Enviar cotizaciones en PDF desde una ficha vinculada. |
| Reportes avanzados | Comparar doce meses, consultar resultados por vendedor, fijar metas y descargar Excel o PDF. |
| Comercio | Importar el catálogo desde Excel o CSV, cotizar, registrar ventas directas o con cotización, cobrar en abonos y consultar el corte de caja. Las existencias importadas son informativas. |
| [NURA Intelligence](docs/INTELLIGENCE.md) | Los dueños autorizados pueden consultar indicadores en **Mi negocio** y pedir sugerencias de seguimiento. El dueño decide qué acciones realizar. |

## Guía rápida

1. **Inicio → Tu Día.** Selecciona un grupo de pendientes o abre «Ver todo». Los contadores representan tareas y un cliente puede tener varias.
2. **Clientes → Perfil.** Busca al cliente o crea su registro. En **Citas** puedes consultar visitas anteriores. Marcar una cita como atendida conserva el historial. El cobro se registra por separado.
3. **Cotizaciones.** Agrega productos o servicios del catálogo. La fecha de seguimiento indica cuándo contactar al cliente. **Válida hasta** indica cuándo vence la propuesta y es opcional.
4. **Ventas.** Registra una venta desde una cotización aceptada o usa **Nueva venta** para vender directamente. Si vendes sin identificar al cliente, cobra el importe completo. Para registrar un abono, abre **Registrar pago** desde el perfil.
5. **Tu Día → Retomar contacto.** Revisa el motivo, prepara el mensaje y edítalo antes de copiarlo o abrir WhatsApp. El envío es manual.

### Seguimientos en Tu Día

- **Hoy** muestra los pendientes por prioridad. **Filtrar** abre las categorías y sus conteos. Las tarjetas de seguimiento muestran la fecha, la última nota y los accesos a **Llamar**, **WhatsApp** y **Agendar** según los datos y permisos disponibles.
- Si el cliente pide otra llamada dentro de dos semanas, toca **Registrar seguimiento → 2 semanas → Guardar**. El resultado inicial es **Hablé con el cliente**. Puedes agregar una nota o elegir otra fecha y hora en la zona del negocio. También puedes elegir mañana, 3 días, 1 semana o 1 mes.
- Si solo cambió la fecha, usa **••• → Solo posponer**. No registra contacto. **Deshacer fecha** recupera la fecha anterior cuando existe y conserva el historial. **Mover al final** solo cambia el orden temporal de la lista.
- En **Resultado**, **No contestó** propone mañana si aún no hay fecha. **Otros resultados y canales** abre el formulario detallado. Las cotizaciones y ventas se completan en sus formularios habituales. Para cambiar una cita, abre **Agenda**.
- **Próximos** muestra los seguimientos y citas desde mañana. **Cambiar fecha** mueve una llamada o el seguimiento de una cotización. Un acuerdo futuro evita el aviso de inactividad de 72 horas. Se conservan los avisos independientes de vencimiento y cobranza.
- **Completados** reúne los resultados que registraste en Tu Día y las citas o llamadas atendidas o sin respuesta que registraste en Agenda durante el día local. Posponer, preparar un mensaje o abrir WhatsApp no cuenta como resultado.

Para ajustar los avisos del equipo, abre **Configuración → Ajustar seguimientos** con la cuenta del dueño. Para conciliar los cobros del negocio, abre **Ventas → Corte de caja**. Ambas funciones requieren el módulo comercial.

### Inicio comercial

Los negocios con Comercio comparten la vista de Inicio. Las citas de hoy conservan su lugar debajo de las acciones rápidas. En **Tu Día** el equipo puede abrir los pendientes por categoría. El **Resumen comercial** alterna entre Hoy y Este mes y permite consultar saldos y detalles. Los botones disponibles dependen del rol.

Los propietarios también ven **Avance comercial** con el cumplimiento de las metas de ventas y cobros del mes y la gráfica interactiva de los últimos 12 meses. Toca una barra para consultar las cifras de ese mes. **Ver reporte completo** abre Resultados en el mes actual, donde puedes editar las metas. La consulta existente de resumen reutiliza los importes del mes y añade el historial agregado solo para propietarios.

**Intelligence** conserva su autorización independiente. Para propietarios de negocios habilitados, Tu Día muestra prioridades personalizadas. Las organizaciones sin una selección explícita heredan la lista de IDs de `NURA_INTELLIGENCE_TENANTS` en Render. Compartir el diseño no habilita el asistente ni envía información a un proveedor de IA.

Pruebas de Inicio y reportes con `python -m pytest -q tests/test_daily_brief.py tests/test_monthly_report.py`.

### Superadministrador · Plan y uso

Abre **Organizaciones → ficha del negocio → Plan y uso** con la cuenta de plataforma. El registro de plataforma no admite suscripciones. Las cuentas comerciales no tienen acceso a estos controles.

| Control | Comportamiento |
|---|---|
| Paquete y estado | Essential, Intelligence o Pro. Registro manual de prueba, activa, pago pendiente o cancelada. El estado y el paquete no cobran, cambian permisos ni suspenden cuentas. Para suspender usa el control existente de organización. |
| Prueba | Inicio y último día inclusivos en la zona del negocio. El panel distingue pruebas programadas, vigentes y vencidas. |
| Usuarios | El límite incluye a los propietarios activos. Vacío significa sin límite. Se comprueba al crear y reactivar. No se puede reducir por debajo de los usuarios activos. |
| Intelligence | Permitir, desactivar o heredar del servidor. El permiso explícito prevalece sobre la lista del piloto. Sigue limitado a propietarios activos con CORE y COMMERCE. Recarga la sesión comercial para actualizar la interfaz. |
| WhatsApp | Desactivar pausa la recepción y el envío de mensajes nuevos. Se mantienen el historial, los estados de entrega y las bajas de texto. Las entradas durante la pausa no se recuperan. Permitir requiere una línea previamente configurada y conserva las reglas de operador, consentimiento, destinatario y ventana. No conecta líneas ni habilita plantillas. |
| Módulos | Consulta los módulos habilitados. Editarlos abre el formulario existente con sus dependencias y guardado independiente. |
| Uso | Avance de configuración, usuarios con actividad registrada en siete días y último evento. La IA muestra reservas diarias de análisis comercial, no tokens ni facturación. Archivos incluye documentos, fotos de catálogo, imágenes y miniaturas inmobiliarias y adjuntos de WhatsApp guardados. Excluye metadatos, logos y copias de seguridad. |

`GET /api/platform/tenants/{tenant_id}/subscription` devuelve cifras agregadas y condiciones. `PATCH` requiere CSRF, los campos de la sección `settings` y su revisión vigente. Se audita en la misma transacción. Si hay conflicto, actualiza y revisa los cambios antes de guardar. No se copian credenciales ni contenidos de los clientes.

Pruebas con `python -m pytest -q tests/test_platform_admin.py tests/test_platform_plan_ui.py tests/test_business_insights.py tests/test_wa_replies.py`. El trabajo de PostgreSQL verifica la contención por el último cupo.

### WhatsApp en el Inbox

1. Abre **Inbox → WhatsApp · Por vincular**. Si solo conoces el teléfono, abre la conversación marcada **Sin registrar**. **Pedir nombre** prepara un borrador que puedes editar.
2. Pulsa **Enviar** para mandar el texto directamente. Puedes escribir de nuevo sin esperar otra respuesta. La ventana de 24 horas se cuenta desde el último mensaje recibido. En computadora, Enter envía y Mayús + Enter agrega una línea.
3. Cuando identifiques a la persona, elige un contacto existente o crea uno. Revisa el historial antes de compartirlo con el equipo. Contestar deja el número pendiente de registro hasta que confirmes la vinculación.
4. En el chat vinculado, pulsa **+** para ver las acciones disponibles según tu rol y los módulos del negocio. Puedes agendar, cotizar, registrar una venta, crear un seguimiento, abrir el perfil o guardar una nota interna. Las notas quedan en NURA y son visibles para el equipo.
5. Consulta el estado de cada envío. **Aceptado** indica que Meta recibió la solicitud. **Entregado** confirma la entrega. Si el resultado está sin confirmar, revisa el estado antes de volver a enviar. Si aparece **Fallido**, el operador verá el código de Meta cuando esté disponible y una orientación para los errores conocidos. Los intentos anteriores sin código mantienen su estado original.

**Alcance del piloto.** Solo una cuenta autorizada puede responder a los dos números de prueba con consentimiento. El plazo de 24 horas se cuenta desde el último mensaje entrante. Una respuesta del negocio no reinicia el plazo. La palabra **BAJA** bloquea nuevos envíos. No se envían recordatorios ni respuestas automáticas. Consulta la [guía de operación](docs/INBOX_05.md).

**Actualización automática.** Con el Inbox visible, el operador del piloto recibe avisos de cambios en los chats vinculados, los de **Sin registrar** y los estados de entrega. El chat se actualiza sin pulsar **Actualizar**. Si se corta la conexión, las consultas periódicas siguen activas. El contador combina los mensajes compartidos sin leer con un aviso por chat sin registrar, visible solo para el operador del piloto. Abrir el chat privado descarta su aviso en la sesión actual. Al recargar la página se reinician las lecturas privadas. En **Más filtros → Activar sonido** puedes habilitar un aviso sonoro mientras NURA está visible.

**Respuestas rápidas.** Guarda plantillas de WhatsApp o de ambos canales en **Inbox → Plantillas**. En un chat habilitado usa **+ → Respuestas rápidas** o escribe `/` en el campo vacío. Revisa los datos y pulsa **Usar borrador**. Un contacto sin registrar requiere completar el nombre si la plantilla lo usa. Solo se envía al pulsar Enviar o usar el atajo habitual de teclado. Las plantillas locales no permiten iniciar conversaciones fuera de la ventana de respuesta.

#### Archivos, voz y cotizaciones

| Acción | Pasos desde el chat |
|---|---|
| Adjuntar un archivo | Pulsa **+ → Adjuntar**, elige una foto, video, audio, PDF, Word o Excel y comprueba el destinatario. El límite de entrada es de 16 MiB por archivo. |
| Grabar una nota de voz | Pulsa **+ → Nota de voz** y permite el acceso al micrófono. Pulsa **Detener** para escucharla antes de enviarla o **Cerrar** para descartarla. La grabación dura hasta tres minutos. |
| Revisar un adjunto | Pulsa **Ver** en el mensaje. Puedes reproducir audio y video, ver fotos y consultar PDF si el navegador lo permite. Word y Excel muestran un extracto de texto. |
| Enviar una cotización | Con Comercio habilitado, abre el chat de la ficha vinculada y pulsa **+ → Enviar PDF**. Selecciona la cotización, revisa el documento y confirma con **Enviar por WhatsApp**. |

La selección de un archivo o una cotización no envía nada por sí sola. Si cambian los mensajes o la cotización durante el envío, vuelve a abrir el chat y comprueba el historial antes de repetir la operación.

**Privacidad.** Los adjuntos se guardan en PostgreSQL, asociados al negocio, la línea y el mensaje. Solo la cuenta autorizada del piloto puede abrirlos en NURA. Al vincular un chat, el equipo puede consultar el texto del historial confirmado. Consulta el [aviso de privacidad y eliminación de datos](https://nura-crm-oregon.onrender.com/privacidad#whatsapp).

**Estado de WhatsApp.** El operador del piloto puede abrir el indicador del Inbox o ir a Configuración → Integraciones. Al arrancar y cada 15 minutos, NURA consulta el [estado de envío de Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/support/health-status), los dos permisos de WhatsApp y, si se pueden comprobar, las tareas del usuario en la cuenta de mensajes. Solo la lectura de la línea admite un reintento por tiempo de espera o error 5xx. La comprobación nunca envía mensajes.

El Inbox visible consulta el diagnóstico guardado cada minuto. Aparece una alerta interna si falta un permiso, cambia la asignación de la cuenta, se rechaza la credencial o pasan más de 17 minutos sin una lectura vigente. **Acceso limitado a plantillas** identifica la asignación de solo lectura. **Acceso sin verificar** indica que Meta no confirmó la asignación. Los avisos del perfil o de facturación pueden coexistir con una respuesta entregada. Las alertas no cambian los permisos ni bloquean o reintentan envíos.

**Historial de 48 horas.** El gráfico resume 192 intervalos de 15 minutos. Cada barra toma el estado de mayor prioridad en cuatro intervalos. Los huecos corresponden a periodos sin datos. El historial empieza con el despliegue de la versión 045 y sobrevive a reinicios. Mide las comprobaciones de acceso, no el porcentaje de mensajes entregados. El panel separa hasta ocho estados consecutivos distintos de los últimos diez intentos de envío, sin teléfonos ni contenido. Operativo requiere una consulta válida y que el último envío esté entregado o leído, tenga menos de 24 horas y sea posterior al arranque.

**Validación del piloto.** Las pruebas automáticas usan WhatsApp simulado. En el piloto se confirmó la entrega de texto y de una foto saliente. Faltan pruebas reales de recepción de adjuntos, videos, audios, documentos, cotizaciones, micrófono y reproducción en iPhone.

**Pendiente de ampliar.** Quedan pendientes las notificaciones en segundo plano y la conexión de una línea propia por negocio.

## Technical overview

FastAPI serves a Tailwind CSS and vanilla JavaScript SPA. SQLAlchemy and Alembic manage PostgreSQL in production. The sections below cover feature access, integration boundaries and operating procedures.

- [Pilot acceptance journeys (ES, schema 026)](docs/HAPPY_PATHS.md)
- [Private real estate operating rules (ES)](docs/REAL_ESTATE_PILOT.md)
- [Release, backup and recovery (schema 026)](docs/OPERATIONS.md)

## What is available

“Established” describes existing operating workflows. It makes no claim about adoption, uptime or suitability for a particular business. A deployed pilot still requires acceptance with representative users.

| Area | Access and maturity | User outcome |
|---|---|---|
| CORE | Required for commercial organizations · established | Manage prospects, customers, documents, team roles and branding. Schedule calls and meetings, then work the daily queue and record outcomes. |
| LENDING | Optional with CORE · established | Originate direct loans, calculate schedules, record and reverse payments, manage collections and print contracts using the configured lender identity. |
| BROKER | Optional with CORE · established | Track a case across partner lenders, compare offers, select one and record funding and commission. |
| COMMERCE | Optional with CORE · operational, undergoing pilot validation | Reuse catalog items, quote a lead or customer, prepare a PDF or WhatsApp message, confirm sending manually and book a linked appointment. Register a won quote as a sale for an active customer, record payment in full or interest-free installments and issue payment receipts. |
| REAL_ESTATE | Optional with CORE alone · **private pilot RE-01 through RE-04.1**, disabled by default | Manage developments, individual units, private photos, interested contacts, visits, assigned follow-ups and closings. Track a referral and its externally received payment. |
| PLATFORM | Dedicated platform tenant and superadmin · established administration | Provision organizations and owners, manage status and entitlements, review platform audit events and aggregate adoption. |

PLATFORM is an administrative context outside the assignable module catalog. FINANCING remains unassignable. COMMERCE installments belong to sales and work independently of LENDING. Enabling REAL_ESTATE is a per-organization decision. Server-side tenant, module and role checks determine access, even when an action is hidden in the UI.

### Agenda por integrante

1. En **Perfil y Equipo → Gestión de Equipo y Accesos**, crea una cuenta individual por integrante dentro del negocio. Define su rol según el acceso que necesita. Los permisos del rol siguen vigentes en toda la aplicación.
2. En **Agenda → Horario y equipo**, el administrador selecciona quién atiende, los días abiertos, la apertura, el cierre y las pausas. Guarda para activar la agenda del equipo. Las horas sugeridas se pueden editar antes de guardar. Revisa la zona horaria. Los negocios sin configurar conservan su flujo previo.
3. Selecciona una columna y una hora o pulsa **Agendar**. Busca un cliente existente o crea uno si tu rol lo permite. Elige servicio, duración de 15 a 120 minutos y responsable. La disponibilidad se calcula en la zona del negocio. La agenda continúa compartida entre el equipo con acceso a CORE.
4. Una cita que termina justo al inicio de otra es válida. La agenda permite simultaneidad entre integrantes con clientes distintos. Una cita anterior sin responsable se reserva por 30 minutos para todos hasta que se asigne en **Reprogramar**. Cambiar horarios o excluir a un integrante conserva las citas pendientes, que deben revisarse.
5. Las llamadas siguen el flujo de seguimiento existente. Para cambiar una cita usa **Reprogramar**. Al cancelar o registrar un resultado se libera el espacio y se conserva la visita en el historial.

For configured businesses, the calendar API requires an active assigned_user_id and duration_minutes on new meetings. service_name is optional. POST /api/leads/calendar/settings is owner-only, uses revision and requires CSRF. GET /api/leads/calendar/slots accepts day, contact and an optional ignore_id for rescheduling. The server rechecks the full interval under a tenant row lock before committing. Revision 036 does not infer staff from appointment creators. Downgrading removes assignments and settings.

### Commercial follow-up

**Inicio** shows appointments and a daily summary. **Tu Día** orders tasks by urgency, explains the recommendation and lets the team narrow the list to quotes, outreach, collections or scheduled work. Moving an item to the end affects the current session only. **Resultados** includes recent CRM activity.

[Priority rules](services/intelligence.py) run when data loads. A meeting within an hour takes priority. An attended visit can raise the priority of an accepted quote without a sale when the contact, quote reference and organization match within seven days. A missed visit can prompt rebooking for up to seven days. These rules and editable profile drafts work without Gemini. **NURA IA** is the separate conversational assistant.

#### Reminder settings

Owners with CORE and COMMERCE can change these values for their entire organization. Businesses without saved settings use the defaults.

| Setting in days | Default | Allowed | When the reminder appears |
|---|---:|---:|---|
| `expiry_days` | 3 | 0–30 | An open quote has an explicit `valid_until` date from today through the notice window. Zero means the expiry date only. Free-text terms are never parsed. |
| `visit_days` | 14 | 1–30 | The latest attended visit falls within the lookback period and there is no pending follow-up or later sale. |
| `return_days` | 90 | 30–365 | The last purchase reaches the inactivity threshold. The suggestion window lasts another 90 days. Recent receipts and later recorded interactions can suppress it. |

For example, a threshold of 180 days gives a return window of 180–270 days after purchase. Existing tasks can take precedence. An open quote already in the queue keeps one card when it nears expiry. The separate 72-hour inactivity filter remains available. These rules never schedule messages, change appointments or post payments.

| Endpoint | Contract |
|---|---|
| `GET /api/daily-queue` | Source queues, ordered priorities, reasons, suggestions and summary. Includes `reminders` for commercial teams. |
| `GET /api/daily-queue?brief=true` | Counts, top reason and accepted quote value without linked sales in MXN cents. This value represents potential sales. |
| `POST /api/daily-queue/reminders` | Owner only. Submit the three integer settings, current `revision` and CSRF header. Refresh after HTTP 409 to review another editor’s changes. |
| `GET /api/directory/{kind}/{id}` | Contact profile with at most one recommended next action. Existing role checks apply to sales and collections. |

### Reporte comercial mensual y análisis avanzado

Con el rol de propietario y el módulo Comercio, abre **Comercial → Resultados → Reporte mensual**. La pestaña **Actividad** conserva los filtros de siempre. Usa las flechas o el selector para consultar otro mes. Los importes están en MXN y el corte sigue la hora del negocio.

- **Ventas y ticket promedio** incluyen ventas directas y ventas vinculadas a cotizaciones. El ticket divide el importe vendido entre el número de ventas.
- **Conversión** cuenta las cotizaciones creadas en el mes que ya tenían una venta registrada al corte. Marcar una cotización como ganada no basta. El indicador muestra un guion cuando no hay cotizaciones.
- **Productos y servicios** agrupa las descripciones guardadas en las ventas. Puedes ordenar por importe después de descuentos o por cantidad. Las ventas sin desglose verificable se cuentan en el total y se indican aparte.
- **Cobranza** separa los pagos de ventas del mes de los pagos de ventas anteriores. Abre **Por forma de pago** para consultar el desglose. El saldo vencido forma parte del total por cobrar y solo incluye cuotas con fecha anterior al día del corte.

**Comparaciones.** El mes actual se compara hasta el mismo día y hora del mes anterior y del mismo mes del año pasado. Si falta ese día, se usa el último instante del mes de referencia. Los meses cerrados se comparan completos. La conversión cambia en puntos porcentuales. Sin base válida se omite la variación.

**Últimos 12 meses.** Toca una barra para consultar sus cifras. El selector muestra ventas y cobros juntos, cada serie por separado o la conversión. El último mes es el seleccionado. Los anteriores muestran sus cierres completos, incluso cuando las tarjetas superiores comparan periodos parciales. Los cobros se cuentan en el mes del pago. Una venta posterior al cierre no cambia la conversión de un mes cerrado.

**Desempeño por vendedor.** Se agrupan las ventas, el ticket, las cotizaciones y los cobros por la persona que registró cada operación. La auditoría identifica al autor de ventas y cotizaciones. Si falta una atribución inequívoca, se muestra «Sin atribuir». El cobro se acredita a quien lo registró, que puede ser otra persona.

**Metas del mes.** En «Editar metas» define importes positivos en MXN para ventas y cobros del negocio. Puedes cambiar el mes con las flechas y dejar un campo vacío para quitar esa meta. El porcentaje compara el resultado al corte con la meta completa y puede superar el 100 %. Si alguien más la modifica, vuelve a abrir el mes antes de guardar.

**Descargas.** Cada archivo se calcula al solicitarlo, con el corte y la zona del negocio. Excel tiene seis hojas con filtros, valores numéricos y una gráfica editable. El PDF incluye gráfica, comparaciones, metas y desgloses paginados. Los archivos están en español y solo contienen agregados, nombres del equipo y descripciones de productos o servicios. Protege los archivos que descargues.

| API de propietario con Comercio | Contrato |
|---|---|
| `GET /api/commerce/monthly-report?month=YYYY-MM` | El mes es opcional. Importes en centavos, cantidades en centésimas y tasas en puntos base. Agrega `&export=xlsx` o `&export=pdf` para descargar. |
| `POST /api/commerce/monthly-report/goals` | Requiere CSRF, `month`, `revision` de la respuesta, `sold` y `collected` en centavos o null. Un conflicto de revisión devuelve 409. |

Los cálculos usan registros internos y no envían datos a IA. Pruebas específicas con `python -m pytest -q tests/test_monthly_report.py tests/test_commercial_review.py tests/test_platform_admin.py`.

### Sales and daily cash reconciliation

A won quote still needs a sale record. Direct sales use `POST /api/commerce/sales` with integer MXN cents, quantities in hundredths, a per-line discount in cents and a retry key. Repeating a sale creates an editable draft with historical prices and no discounts. Payment plans require a customer.

**Ventas → Corte de caja** covers commercial payments across the organization for the current day in the organization’s time zone. Owners, credit advisors and operations officers can review and save closes. Sales agents cannot access them.

- **Total cobrado** includes cash, cards, transfers and other receipts dated today, including payments on earlier sales. Loan collections are separate.
- **Saldo pendiente** covers outstanding balances on sales made today. For example, a $500 payment on an older sale adds $500 to receipts and leaves this figure unchanged.
- **Diferencia** equals counted cash excluding the opening float minus recorded cash receipts. Review the difference before confirming.
- **Corregir efectivo contado** opens a recount for the same local day if the totals are unchanged. Submit a different counted amount with correction_reason (conteo, captura or fondo) and the current revision. Each correction creates an audited version.
- **Historial** preserves the operator, timestamp, amounts and revision. A later transaction permits another cumulative close. Use the latest revision for that day. Adding revisions together double-counts receipts.

Read `GET /api/commerce/cash-close` before submitting `POST /api/commerce/cash-close` with `day`, `revision`, `counted`, `expected` (the returned amounts) and the CSRF header. Refresh on HTTP 409. Browse previous snapshots with `GET /api/commerce/cash-close/history` and the optional `before` ID. Saving a close leaves sales and payments unchanged.

Set the zone before entering transactions. For a later change, reconcile the last close and coordinate a quiet period with staff. Reload active sessions after saving. Timestamps remain UTC. Displayed appointment times, regenerated receipts and open reporting windows follow the selected zone. Saved close amounts and days stay fixed. New close versions also retain their display zone. Review transactions around midnight before and after a change.

### Inbox · INBOX-01, INBOX-02 and INT-04

- CORE teams can log customer messages manually in Inbox or open the channel history from a profile. Search by name, filter by state or channel and use the existing profile, booking, quote and sale flows subject to their usual permissions. Converted leads retain their original threads, accessible from the customer. Never join contacts by phone.
- An incoming entry requires a reply, a confirmed external send reopens the conversation, and an internal note preserves its state. Resolve and reopen explicitly. Notes are visible to the organization team. Manual entries have no provider receipts or scheduled sends. Email and standard WhatsApp drafts open externally. The restricted Cloud API pilot supports direct WhatsApp replies under INBOX-05. Instagram and Messenger support manual records only.
- Owners manage WhatsApp and email templates with `{{cliente}}`, `{{negocio}}`, `{{servicio}}`, `{{fecha}}` and `{{hora}}`. The first two use contact and organization data. Review the other fields manually. Drafts remain in memory during the session. Authentication emails are separate.
- API under `/api/inbox`. Run `python -m pytest tests/test_inbox.py -q` and the regular PostgreSQL migration checks.

### INBOX-03 · WhatsApp test-number pilot

Off by default. An owner can open Integrations from Settings or Inbox. The pilot uses an isolated transcript, never a production phone, patient history or customer record. It does not onboard clients, import conversations, synchronize the commercial inbox or send scheduled messages. The server operator must verify the sender is a Meta test number and the recipient is a consenting tester before activation.

1. In a test environment upgrade to head. Create a Meta test sender and add one approved test recipient. Use a dedicated commercial test organization with CORE enabled. Verify the tenant ID, WABA ID, phone number ID and approved recipient digits independently.
2. Store WA_APP_SECRET and a distinct random WA_VERIFY_TOKEN (at least 24 characters each) in the secret manager. Restrict logs and suppress webhook query strings upstream. Never commit tokens, add them to the browser or paste them in support tickets.
3. Set WA_PILOT_BINDINGS as a secret JSON array. Each object requires tenant_id (positive integer), waba_id and phone_id (numeric strings), peer (international digits without plus). One binding per business, one business per test sender. Invalid configuration disables the pilot. Set WA_PILOT_ENABLED=true. Leave WA_PILOT_SEND unset for receive-only testing.
4. In Meta, verify the public HTTPS callback at /api/wa-pilot/webhook and subscribe the test account to messages. Only signed texts from the configured peer are recorded. Send from the approved phone and refresh Integrations. Check both the message and tenant isolation. The panel shows the last 50 events. Test text remains stored in the pilot table even after disabling the connection. Use synthetic data only.
5. For a controlled reply, configure WA_GRAPH_VERSION with a supported Graph API version including the v prefix. Set the binding's token to the scoped test access token and send to the JSON boolean true. Set WA_PILOT_SEND=true only for an authorized live test. Confirm manually. One attempt is permitted for the latest inbound text within 24 hours. No automatic retries on timeouts or ambiguous results. Refresh for delivery and read receipts. Acceptance does not imply delivery. A new incoming message is required after a failed or unresolved attempt.
6. Disable WA_PILOT_SEND first, then WA_PILOT_ENABLED, revoke test credentials and unsubscribe the test webhook when done. Turning off the integration does not delete data. No Meta developer approval or production coexistence is implied by a passing test suite.

Run `python -m pytest tests/test_wa_pilot.py -q` with mocked delivery and synthetic fixtures. The implementation follows [Meta verification](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint) and [delivery status events](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status).

### INBOX-04 · WhatsApp message review

Disabled by default. This separate webhook accepts signed text messages for explicitly mapped businesses. The restricted pilot also accepts supported media from approved senders. It never imports the INBOX-03 test transcript. In **Inbox → WhatsApp · Por vincular**, owners can select a contact or create one, then share just this message or explicitly remember the sender. Remembering a link does not enable replies or grant consent. See [configuration and test scope](docs/INBOX_04.md).

### INBOX-05 · Direct WhatsApp replies

[Optional outbound testing](docs/INBOX_05.md) has separate server-side controls. In the restricted pilot the authorized owner can send text, attachments and voice notes within 24 hours of the last signed inbound message. Unregistered numbers stay in **WhatsApp · Por vincular** until the owner explicitly shares the reviewed conversation with a new or existing contact. States distinguish requested, accepted, sent, delivered, read, failed and unconfirmed. A manual entry cannot trigger a provider request. The two-participant Render pilot restricts replies to a single configured owner and keeps reminders disabled. The server checks the recipient, conversation and opt-out state again after the media upload. Quote PDFs require COMMERCE and a matching linked contact. See [private storage and file processing](docs/INBOX_05.md#private-media).

### INBOX-06 · Shared Inbox

CORE teams can claim and transfer conversations, filter by assignee and unread status, and see waiting and response times. The sidebar counter and in-app notices are personal. While NURA is visible, it checks for unread messages every 25 seconds. Outside the live WhatsApp pilot, choose **Ver nuevos** to refresh an open conversation. They only cover entries already in the shared history. See [permissions and timing rules](docs/INBOX_06.md).

### INBOX-07 · Appointment reminders

[Controlled template messages](docs/INBOX_07.md) require a separate owner action, documented permission for reminders and an approved utility template for the business. Only the scheduled date and time are substituted. Disabled by default. No bulk sends, scheduled jobs or marketing.

### Integration boundaries

| Workflow | Behavior |
|---|---|
| Profile and Inbox drafts | Staff review and send externally. Opening WhatsApp or recording a manual confirmation does not verify delivery. |
| WhatsApp Cloud API | Isolated test sender, reviewed Inbox queue and controlled replies are disabled by default. The restricted pilot supports multimedia and keeps appointment reminders off. A passing test suite does not establish live delivery. |
| Resend | Optional password recovery only. See [email setup](#activating-password-recovery-by-email). |

### Disponibilidad al cotizar y vender

Al agregar productos del catálogo a una cotización o venta directa, abre **Existencias por sucursal** y selecciona una sucursal para ver el detalle. **Actualizar** vuelve a consultar los datos guardados en NURA. Los servicios y conceptos libres quedan fuera del cálculo.

- NURA suma las cantidades de las líneas con el mismo artículo. Cada sucursal se evalúa por separado. Si pides cuatro llantas y hay dos en cada sucursal, ambas muestran un faltante de dos.
- Una lectura de cero indica que no quedan unidades. Una cantidad desconocida o de hace más de 24 horas requiere verificación. Si la consulta falla, el borrador sigue disponible y puedes volver a consultar.
- En **Catálogo → Importar o exportar catálogo**, la vista previa muestra las cantidades anteriores y nuevas por sucursal y la hora de observación en UTC. Dos cantidades distintas para el mismo artículo, sucursal e instante bloquean toda la carga. Corrige el archivo o usa la fecha real de un conteo posterior.

La consulta es informativa. Cotizar o registrar la venta no reserva ni descuenta existencias. La conexión con Epos Now sigue en modo de simulación.

### Visual catalog

[Plan de producto y pendientes por fase](docs/ROADMAP.md) · [Pruebas de aceptación](docs/HAPPY_PATHS.md) · [Revisión técnica](docs/REVISION_035.md)

**Schema revision 035** added optional SKU, barcode, brand, category and attributes. Owners can open **Catálogo → Importar o exportar catálogo** for a sample, template, active catalog export, column mapping and atomic preview/confirmation. Use a single XLSX sheet or UTF-8 CSV, up to 3 MB, 5,000 data rows and 40 columns. Save codes as text. Prices use MXN and a decimal point. Blank optional cells retain existing values. IDs belong to the originating organization. Omit ID NURA for new rows and include SKU or barcode. Photos stay in NURA.

Stock is informational. Use Stock:Centro and Fecha:Centro for a branch or Fecha UTC for a shared observation date. The file updates specified locations only, with a maximum of 15 per organization. After 24 hours the UI asks staff to verify quantities. The Epos Now simulator uses fixtures only. It cannot read or change a real POS. The preference selector does not schedule synchronization.


Open **Catálogo** from the sidebar, Cotizaciones or Ventas. Search active products and services by name or description, then filter by type. Each entry shows its MXN price and an optional photo. Editing and deactivating an item preserve existing quotes and recorded sales.

Owners, sales agents and credit advisors can manage items. Operations officers have read access. All routes require COMMERCE and use the authenticated organization. The browser accepts JPEG, PNG or WebP up to 12 MB, scales to 960 px and sends a Base64 JPEG. The server validates and re-encodes a metadata-free JPEG up to 760 px. The item list returns `has_photo` and loads images separately as needed.

| Operation | Contract |
|---|---|
| Create | `POST /api/commerce/items` accepts optional `photo_base64` without a data URL prefix |
| Edit | `PATCH /api/commerce/items/{id}` preserves an omitted photo, replaces a supplied photo and clears it on explicit null |
| Read photo | `GET /api/commerce/items/{id}/photo` returns a private JPEG or 404 for missing, inactive or cross-organization items |

### Activation and results

- **Owner** — after provisioning, `/api/onboarding` derives progress from business details, applicable module records and review of the daily queue. A mixed organization gets both sets of steps. Completing the guide alone does not prove a sale or a successful pilot.
- **Commercial team** — `/api/commerce/results` reports quotes, manually confirmed sends, queue outcomes, appointments and registered sales. Conversion uses distinct quotes created in the selected period. Only explicitly linked bookings count toward booking conversion. Installment visits count as appointments. Real estate visits are excluded from this count. A won quote still needs a sale record.
- **Real estate owner** — `/api/real-estate/results` reports opportunity, visit, follow-up and closing activity. See the [pilot guide](docs/REAL_ESTATE_PILOT.md) for observation windows.
- **Superadmin** — `/api/platform/adoption` summarizes progress, last activity and seven-day usage by organization. Commercial counts depend on COMMERCE. Use the real estate report for property closings.

## Repository map

| Location | Responsibility |
|---|---|
| [main.py](main.py), [index.html](index.html) | Application assembly and router registration, SPA markup and authoritative script loading order |
| [core](core), [dependencies](dependencies), [schemas](schemas) | Configuration, security, schema checks, session, permissions and request contracts |
| [db_config.py](db_config.py), [models.py](models.py), [alembic/versions](alembic/versions) | Connection settings, ORM and migrations 001–045, 047–048 |
| [routers](routers) | HTTP endpoints. Calendar lives in leads, sales under /api/commerce |
| [services](services), [services/external](services/external) | Domain rules, serializers, audit and provider adapters |
| [static/css](static/css), [static/js](static/js) | app.css and real-estate.css, directory.css, inbox.css, integrations.css, scripts 00–20 including 09b |
| [tests](tests), [scripts](scripts), [.github/workflows](.github/workflows) | Regression tests, health and recovery checks, CI |

### Code index

Names below are file stems. A row groups related code for navigation. It does not define module dependencies.

| Area | Routers (.py) | Services (.py) | Browser scripts (.js) |
|---|---|---|---|
| Shell and administration | health, auth, admin, platform, assistant | modules, audit, external/email, external/gemini | 00-ui-kit, 02-http-i18n, 03-core-auth, 04-platform, 08-team-assistant, 09-extensions |
| Contacts and daily work | dashboard, directory, customers, leads, daily_queue | customer_detail, serializers_core, daily_queue, intelligence | 05-dashboard-customers, 06-leads, 11-calendar, 12-daily-queue, 15-home, 18-directory |
| Direct credit | loans | financial_engine, serializers_lending | 01-financial-engine, 07-loans-payments, 09b-lending-extensions |
| Brokerage | broker | broker | 10-broker |
| Quotations and sales | commerce, sales | commerce, whatsapp_helper, sales, sales_pdf, cash_close | 13-commerce, 14-sales |
| Inbox and test messaging | inbox, wa_pilot, wa_inbox | wa_webhook, wa_replies, wa_media, wa_files, wa_appointments, inbox_team | 19-inbox, inbox-whatsapp, inbox-media, inbox-replies, inbox-appointments, inbox-team, 20-integrations |
| Setup and reporting | activation | activation | 16-activation |
| Private property pilot | real_estate | real_estate, estate_media, estate_opportunities, estate_referrals, estate_followups | 17-real-estate |

### Schema and documentation precedence

The single expected head is **048**. Check [core/config.py](core/config.py), [core/schema_guard.py](core/schema_guard.py) and [the migration chain](alembic/versions) together. Back up the database and verify restoration before a downgrade.

| Revision | Change | Data removed on downgrade |
|---|---|---|
| [048](alembic/versions/048_tenant_subscriptions.py) | Tenant subscriptions | Empty on upgrade. Downgrade blocked while overrides or plans exist. |
| [047](alembic/versions/047_commercial_goals.py) | Commercial goals | Optional monthly sales and collections targets per tenant, with edit revision |
| [045](alembic/versions/045_wa_health.py) | Restricted WhatsApp monitor | Per-tenant and per-line access checks in 15-minute slots |
| [044](alembic/versions/044_wa_rejections.py) | WhatsApp delivery diagnostics | Numeric rejection codes only |
| [043](alembic/versions/043_wa_media.py) | Private WhatsApp attachments | Downgrade blocked while files or pending downloads exist |
| [042](alembic/versions/042_wa_chat.py) | WhatsApp Inbox | Private conversations and one reservation per send position |
| [041](alembic/versions/041_wa_contact_links.py) | WhatsApp Inbox | Owner-confirmed sender links and automatic message provenance |
| [040](alembic/versions/040_wa_appointments.py) | Opt-in and reminders | Evidence, template references and one attempt per appointment |
| [039](alembic/versions/039_inbox_team.py) | Shared Inbox | Assignments and personal read positions |
| [038](alembic/versions/038_wa_replies.py) | Reviewed text replies and opt-outs | Reply status, reservation and withdrawal records |
| [037](alembic/versions/037_wa_inbox.py) | Owner review queue and provider deduplication | Queue, sender metadata and origin links |
| [036](alembic/versions/036_team_calendar.py) | Team calendars, service, duration and original booking | Schedule settings and assignment metadata |
| [035](alembic/versions/035_catalog.py) | Optional identifiers, inventory snapshots and sandbox preference | Catalog metadata and connection preferences |
| [034](alembic/versions/034_follow_up_rules.py) | Per-business reminder settings | Saved preferences |
| [033](alembic/versions/033_cash_closes.py) | Quote validity and commercial cash closes | Validity dates and close history |
| [032](alembic/versions/032_wa_pilot.py) | Isolated test messaging | Test transcript |
| [031](alembic/versions/031_inbox.py) | Inbox threads, messages and templates | Conversation history and templates |
| [030](alembic/versions/030_catalog_photos.py) | Optional catalog JPEGs | Catalog photos |

Earlier milestones include branding (019), customer terms (020), commercial sales (021), real estate inventory through follow-ups (022–026), waived loan interest (027), appointment history (028) and direct sales with line snapshots (029).

The [December 10 evidence](docs/EV_A2_2026-12-10.md) and [architecture proposal](docs/AI_AGENT_BLUEPRINT.md) describe an earlier baseline. Keep their historical values intact. For current behavior check the registered routes, module guards, migrations and tests. Update this index and the relevant acceptance guide when these contracts change.

## Key Environment Variables

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | Yes (prod) | Runtime SQLAlchemy connection string (PostgreSQL in production; SQLite in local dev). |
| `MIGRATION_DATABASE_URL` | For Alembic | Direct PostgreSQL connection string used by `alembic` (falls back to `DATABASE_URL`). |
| `ENVIRONMENT` | Recommended | `production` or `development`. Production enforces HTTPS cookies, strict `schema_guard`, and no dev email logs. |
| `RENDER` | Set by Render | `true` on Render deployments; enables production safety checks. |
| `RATE_LIMIT_HMAC_SECRET` | Yes (prod) | High-entropy secret (≥ 32 chars) for HMAC-hashed login rate-limit keys. |
| `GEMINI_API_KEY` | Optional | Google AI API key used by `services/external/gemini.py` (`google-genai`). |
| `GEMINI_MODEL` | Optional | Gemini model identifier (default: `gemini-2.5-flash`). |
| `CRM_TIMEZONE` | Optional | Fallback business timezone. Superadmins can select an IANA zone at organization creation or under View / Edit → Modules → Zona horaria del negocio. CORE stores crm_timezone. Existing organizations inherit the service setting until configured. |
| `EMAIL_PROVIDER` | Optional | Leave unset or use `NONE` for assisted reset. Set `RESEND` only after setup. |
| `PASSWORD_RESET_BASE_URL` | With Resend | Trusted HTTPS origin of the app, e.g. `https://nura-crm-oregon.onrender.com`. No paths or query parameters. |
| `RESEND_FROM_EMAIL` | With Resend | Single sender address on a verified domain, without a display name. |
| `RESEND_API_KEY` | With Resend | Sending key stored only as a server-side secret. |

### Activating password recovery by email

1. Keep the provider disabled until the sending domain is ready. The application can stay on Render. The sender and app domains serve different purposes.
2. Verify a sending subdomain in Resend using its DNS instructions. Disable open and click tracking for recovery messages. Create a sending-only key restricted to that domain.
3. Configure the origin, sender and secret in Render, then enable the provider last. Never put a key or recovery link in source control or support logs.
4. Check `GET /api/auth/recovery-mode` and use a controlled test account to verify receipt, opening the link, changing the password and rejection of a reused link. The capability check validates local settings only. API acceptance does not establish inbox delivery.
5. To roll back, set `EMAIL_PROVIDER=NONE` and restart. Assisted reset remains available. No migration is required.

Resend links use a URL fragment to keep the token out of the initial HTTP request. The login page also accepts existing administrator links. Links expire after 30 minutes. Delivery runs after the generic response in an in-process task with a separate database session. It is best effort, with bounded HTTP timeouts and no automatic retries. A process restart may interrupt a request. On failure, request another link or contact an administrator. The integration covers password recovery only.

Run `python -m pytest tests/test_resend_recovery.py -q` for simulated delivery tests. These tests do not send email.

---

## Local Development

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
$env:ENVIRONMENT = "development"
$env:RENDER = "false"
$env:DATABASE_URL = "sqlite:///./nura-local.sqlite3"
$env:MIGRATION_DATABASE_URL = $env:DATABASE_URL
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

## Deployment and schema checks

This branch keeps the deployed schema at `048`. The pending WhatsApp PR #66 is separate. Reconcile its unapplied migration with the deployed head before integration. Do not rewrite deployed migrations. Removing subscription rows may reinstate server defaults. Do not downgrade with stored plans or overrides.

Render builds with `pip install -r requirements.txt` and starts with
`alembic upgrade head && python -m scripts.check_private_db && uvicorn main:app --host 0.0.0.0 --port 10000`.
Render applies pending migrations and runs the private database check before FastAPI validates the schema at startup. After deployment, verify the commit in Render and check `GET /api/health` for HTTP 200. The expected Alembic revision is `048`. Verify [release controls](docs/OPERATIONS.md) before merging.
Use the current schema and startup command above when consulting the older [operations guide](docs/OPERATIONS.md) before changing a schema, region or access rule.

## Tests

Use Python 3.12 with `requirements-test.txt` and a local Chrome or Chromium installation.
Run `python -m pytest -q` in a development shell with production variables removed.
Tests use ephemeral SQLite databases. Leave `NURA_TEST_POSTGRES_URL` unset except for
the isolated PostgreSQL test described in the operations guide. Use a fresh database per run.


For focused regression checks on commercial follow-up, drafts, permissions and closes, run the following from the repository root.

```sh
python -m pytest -q tests/test_intelligence.py tests/test_follow_up_rules.py tests/test_recovery_and_close.py
```

For Inbox and WhatsApp changes, run the focused tests before the full suite.

```sh
python -m pytest -q tests/test_inbox.py tests/test_inbox_team.py tests/test_wa_inbox.py tests/test_wa_contacts.py tests/test_wa_replies.py tests/test_wa_media.py tests/test_wa_appointments.py tests/test_wa_pilot.py
python -m pytest -q tests/test_platform_admin.py -k fastapi_route_inventory
```

CI runs SQLite and Chrome in four parallel groups. Each test file stays on one runner so module fixtures are shared. A separate runner checks PostgreSQL migrations, concurrency and backup restoration. The required `regression` check waits for all of them. To reproduce a group on the same commit, use its index from the job name.

```sh
python -m pytest -q -p scripts.ci_shard --ci-shard 1/4 -k 'not test_06_postgres_triggers_and_concurrency'
```

See [GitHub Actions](https://github.com/joseluisespinosa111095-droid/NURA/actions/workflows/ci.yml) for results by commit. The automated tests use simulated messaging. Confirm live delivery separately with consenting pilot participants.
