# NURA · Plan de producto

Seguimiento al 26 de diciembre de 2026. La prioridad es captar clientes, convertir, dar seguimiento y facilitar la recompra. La caja y las existencias externas siguen a cargo del sistema de origen.

En cada cambio, conservar el ID, actualizar el estado y enlazar pruebas o decisiones. Distinguir revisión, despliegue y validación de usuarios. La hoja de planeación original es una referencia manual. Los ejemplos y las pruebas de CI no cuentan como uso real.

Ver [validación](HAPPY_PATHS.md), [operación](OPERATIONS.md) y [revisión técnica](REVISION_035.md). El [PR 34](https://github.com/joseluisespinosa111095-droid/bank-assistant-api/pull/34) se publicó como 7484149 con revisión 035. Las pruebas de aceptación siguen abiertas.

## Auditoría del 26 de diciembre · [controles operativos](OPERATIONS.md)

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| OPS-01 | Esperar pruebas antes de publicar | P0 | [Verificado en #35](https://github.com/joseluisespinosa111095-droid/bank-assistant-api/actions/runs/52042892173) · CI 02:18:24 UTC, inicio 02:18:27 UTC | CI | Render inicia después del éxito de regression en el mismo commit de main. Verificar horas y versión. |
| OPS-02 | Proteger main | P0 | [Activo y verificado](https://github.com/joseluisespinosa111095-droid/bank-assistant-api/settings/rules/30598049) | CI | PR obligatorio, rama actualizada, regression obligatorio, sin borrado ni reemplazo forzado. |
| OPS-03 | Monitorear capacidad y errores | P0 | Activo #35 · disco ≈9 % de 1 GB, base 14.46 MB · validar recepción | EV-E1 | Verificar muestra en Render, disco real, errores 5xx y recepción de avisos. |
| OPS-04 | Corregir recuento sin movimientos nuevos | P0 | [Implementado · validar piloto](../tests/test_business_day.py) | PIL-02 | Conservar corte original, motivo y autor al corregir de 100 a 0. Rechazar duplicado exacto. |
| OPS-05 | Fecha local por negocio | P0 | [Implementado · validar piloto](../tests/test_business_day.py) | PIL-02 | Cobro a las 00:30 en Playa del Carmen coincide con corte, agenda y recibo locales. |
| CAT-05 | Selección y búsqueda paginada | P0 | [Implementado · validar móvil piloto](HAPPY_PATHS.md#cat-05) | CAT-01 | Distinguir homónimos por SKU en cotización y venta. Medir 5,000 artículos en el móvil piloto con meta de apertura menor a 2 s. |
| CAT-06 | Exportación reutilizable | P1 | Reproducido localmente | CAT-04 | Reimportar exportación extensa de 15 sucursales y resolver el límite de 5,001 activos sin perder filas. |
| OPS-06 | Rendimiento y adopción | P1 | Pendiente | EV-E1 | Medir Tu Día con 50,000 eventos, paginar adopción y distinguir importaciones de actividad comercial. |

EV-E2 mantiene abierta la conciliación de la copia restaurada. Repetir SEG-01 al activar cada integración.

## A · Validación del CRM

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| PIL-01 | Probar el recorrido dental completo | P0 | Ensayo local aprobado · falta uso real | PR33 | Dos citas vinculadas, asistencia en historial, venta y recibo por el importe correcto. Registrar tiempo y ayuda. |
| PIL-02 | Validar abonos, caja y traspaso de roles | P0 | [Pruebas locales aprobadas](../tests/test_commerce_concurrency.py) · validar en piloto | PIL-01 | Saldo final cero. Recibos únicos. El vendedor no cobra y caja concilia la última versión del día. |
| SEG-01 | Aislamiento entre negocios | P0 | [Pruebas locales aprobadas](HAPPY_PATHS.md#seg-01) · validar integraciones reales | PR36 | La segunda no accede a fotos, PDF, notas, conversaciones, importaciones ni cobros de la primera. Repetir por cada integración. |
| UX-01 | Auditoría móvil y escritorio | P1 | Parcial | PIL-01 | Registrar tiempo, clics y errores de búsqueda, cotización, descarga PDF, impresión, venta y regreso al perfil. Resolver el primer obstáculo repetido. |
| ONB-01 | Primer uso sin ayuda | P1 | Parcial | PIL-01 | Medir minutos al primer flujo útil y ayuda del fundador. Meta inicial ≤60 min. Probar inicio guiado de cinco minutos por separado. |
| ONB-02 | Plantillas de alta por industria | P2 | Propuesto | ONB-01 | El usuario elige ejemplos, los reconoce como ficticios y puede retirarlos sin alterar registros reales. |
| CRM-03 | Calidad de las recomendaciones | P1 | Por validar | PR33 | Comparar alertas útiles, repetidas y omitidas. Probar vencimientos, visitas y recuperación con reglas distintas en dos negocios. |
| DOC-01 | Actualizar guías antiguas | P1 | Publicado · #34 · validar | PR33 | Guías de prueba y recuperación revisadas contra el servicio actual. Mantener la evidencia histórica separada. |

## B · Catálogo universal

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| RT-01 | Muestra de comercio piloto y otra industria | P0 | Pendiente | — | Documentar SKU, variantes, códigos con ceros, moneda, precio, sucursal, fecha y cantidad. Identificar campos ausentes. |
| CAT-01 | Identidad universal del producto | P0 | Publicado · #34 · validar | RT-01 | Productos homónimos se distinguen por clave. La medida de llanta es opcional. Servicios sin existencias siguen funcionando. |
| INTG-01 | Conectores y fuente de datos por negocio | P1 | Publicado · #34 · validar | CAT-01 | Se conserva el ID externo y la procedencia por sucursal. Una fuente externa protegida no se sobrescribe desde Excel. |
| CAT-02 | Importar Excel y CSV | P1 | Publicado · #34 · validar | CAT-01 | Lee XLSX y CSV con acentos, precios MXN y códigos como texto. Permite cancelar sin escribir. Rechaza archivos no válidos. |
| CAT-03 | Duplicados, cambios masivos y bitácora | P1 | Publicado · #34 · validar | CAT-02, INTG-01 | Muestra altas, cambios y errores por fila. Repetir la misma carga no duplica productos ni suma existencias. Queda registro del responsable. |
| CAT-04 | Plantilla y exportación | P1 | Publicado · #34 · validar | CAT-03 | Exportar y volver a importar conserva códigos, precios y sucursales. El reporte de errores permite corregir filas. |
| INV-01 | Consulta de existencias por sucursal | P1 | Publicado · #34 · validar | INTG-01, CAT-03 | Distingue cero, desconocido y dato antiguo. Muestra fuente y hora por sucursal. Permite ocultar inventario en servicios. |
| INV-01b | Disponibilidad al cotizar y vender | P1 | En revisión | INV-01 | Suma líneas del mismo producto, compara por sucursal y señala faltantes sin reservar unidades. Rechaza conteos contradictorios del mismo instante en Excel y CSV. |
| EPOS-01 | Preparar conexión de solo lectura | P1 | Publicado · #34 · validar | INTG-01, SEG-01 | Pruebas con dos empresas y datos ficticios. No escribe en el POS, no expone credenciales ni comparte datos. |

## C · Epos Now y sucursales

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| EV-E3 | Acceso real a Epos Now | P0 | Por validar | RT-01 | Anotar endpoints y campos autorizados, frecuencia disponible y si existen eventos de cambios. Sin guardar secretos aquí. |
| EPOS-02 | Leer productos y precios | P1 | Pendiente | EPOS-01, EV-E3 | Comparar una muestra con el POS. Repetir sincronización y probar cambios de precio, bajas y variantes sin duplicar. |
| EPOS-03 | Leer stock de las dos sucursales | P1 | Pendiente | EPOS-02, INV-01 | Reconciliar ambas sucursales. Una falla deja visible la hora del último dato y nunca se convierte en stock cero. |
| RT-02 | Buscar y cotizar desde una conversación | P1 | Pendiente | EPOS-03 | Preparar una cotización de cuatro unidades, advertir faltantes y conservar la referencia sin reservar ni descontar stock. |
| EPOS-04 | Historial de compras externas | P1 | Pendiente | EPOS-02, EV-E3 | Una compra aparece una vez. Una identidad dudosa pasa a revisión. No se crea un segundo cobro ni se suma al corte local. |
| RT-03 | Vista comercial multisucursal | P1 | Propuesto | EPOS-03, EPOS-04 | Comparar por sucursal y consolidado sin mezclar cobros de NURA y Epos Now. Importes en MXN. |
| RT-04 | Diferencias entre servicio y ticket | P2 | Propuesto | EPOS-04 | Comparar lo instalado con lo cobrado por SKU y cantidad. Revisar excepciones sin modificar Epos Now. |
| INT-10 | Seguimiento basado en compras | P2 | Pendiente | EPOS-04, CRM-03 | Sugerir recompra o mantenimiento con compra vinculada. Excluir devoluciones, contactos recientes y casos sin permiso. |

## D · WhatsApp y correo

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| WA-01 | Resolver error 131031 de Meta | P0 | Bloqueado | Meta | Guardar folio si existe y confirmar entrega con un evento delivered o read. No inferir la causa por facturación. Sin reintentos masivos. |
| INBOX-03 | Validar el piloto aislado de WhatsApp | P1 | Parcial | WA-01, SEG-01 | Un mensaje entrante se registra una vez. Respuesta manual, estado final y aislamiento comprobados. Desactivar al terminar. |
| EV-E4 | Condiciones de Meta y Gemini | P1 | Por validar | Proveedores | Registrar opciones por canal y negocio, responsables y presupuesto. Confirmar elegibilidad antes de usar números reales. |
| INBOX-04 | Recepción integrada en Inbox | P1 | [Solo texto en revisión, falta validar con Meta](INBOX_04.md) | INBOX-03, EV-E4 | No duplica eventos ni une contactos solo por teléfono. Permite asignar conversaciones dudosas para revisión. |
| INBOX-05 | Respuestas reales con confirmación | P1 | [Rama de pruebas con proveedor simulado, falta validar entrega](INBOX_05.md) | INBOX-04 | Diferencia solicitud, aceptación, entrega y fallo. Impide duplicados y respeta bajas. |
| INBOX-06 | Bandeja multicanal y seguimientos | P2 | [Bandeja compartida en pruebas, otros canales pendientes](INBOX_06.md) | INBOX-05 | Origen visible y seguimiento asignable. Validar permisos por red antes de habilitarla. Envíos programados requieren decisión separada. |
| INBOX-07 | Recordatorios de cita por WhatsApp | P2 | [Plantillas y permisos en pruebas simuladas](INBOX_07.md) | INBOX-05, WA-01, EV-E4 | Revalidar plantilla y cita, exigir permiso y confirmación, comprobar bajas y duplicados. Falta validar con Meta. |
| WA-02 | Responder consultas de disponibilidad | P2 | Propuesto | RT-02, INBOX-04 | Cuando falte información o esté desactualizada, derivar a una persona. Las promociones requieren fuente aprobada. |
| DOM-01 | Dominio y remitente de NURA | P1 | Pendiente | Decisión de dominio | DNS y remitente verificados. Origen HTTPS de la app probado. La app puede seguir en Render. |
| EMAIL-01 | Activar recuperación con Resend | P1 | Parcial | DOM-01 | Recibir el correo, cambiar contraseña y rechazar enlace reutilizado. Mantener vía asistida para contingencias. |
| EMAIL-02 | Cotizaciones por correo | P1 | Pendiente | DOM-01 | Destinatario y PDF correctos, sin notas privadas. Registrar resultado y controlar reintentos. |
| EMAIL-03 | Recordatorios de cita | P2 | Pendiente | DOM-01 | Una cita reprogramada no dispara el recordatorio anterior. Probar baja y deduplicación. |
| EMAIL-04 | Recibos por correo | P2 | Pendiente | DOM-01, PIL-02 | Folio e importe coinciden. Reenviar el recibo no genera otro pago. |

## E · Seguridad y continuidad

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| EV-E1 | Infraestructura actual y capacidad | P0 | Parcial · ver revisión | A2 | Evidencia vigente de conexiones, red privada, límites, latencia y alertas. Separar la prueba histórica del estado actual. |
| EV-E2 | Recuperación y bases anteriores | P0 | [Restauración verificada · falta conciliación SQL](OPERATIONS.md#recovery) | EV-E1 | Registrar ventana recuperable y ensayo aislado con tiempos y responsable. La prueba de CI con datos sintéticos no demuestra el respaldo real. |
| E3-03 | Retención de registros y alertas | P1 | Parcial · ver revisión | EV-E1 | Documentar qué se conserva, durante cuánto y quién atiende. Verificar que no se exponen secretos ni datos de clientes. |
| T2-REV | Revisar brechas de auditoría antiguas | P1 | Parcial · ver revisión | T2 | Relacionar cada código con evidencia, sustitución o pendiente. Registrar decisión sobre almacenamiento inmutable externo. |
| T3-P4 | Política de conservación por tipo de dato | P1 | Decisión | E3-03, EV-E4 | Política aprobada con revisión especializada, plazos y excepciones. No ejecutar borrados a partir de borradores. |
| OLA-1 | Cierre histórico de T1, T3, T4 y T5 | P1 | Por validar | EV-E1, EV-E2, EV-E3, EV-E4, T3-P4 | Clasificar T4, T5, umbrales y FINANCING con evidencia o decisión pendiente. Registrar cierre sin reabrir automáticamente fases antiguas. |

## F · Validación comercial

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| VAL-01 | Medir el valor del piloto dental | P0 | Pendiente | PIL-01 | Comparar periodos iguales, vencimientos originales y acciones documentadas. Separar datos de prueba y medir citas atendidas a 30 días. |
| COM-01 | Definir paquetes y precios de NURA | P1 | Decisión | VAL-01 | Matriz con límites, moneda, precio, costos de canal y soporte. Validar con clientes antes de publicar. |
| COM-02 | Segundo consultorio y piloto de pago | P1 | Pendiente | COM-01, ONB-01 | Medir uso real cuatro de cinco días operativos durante dos semanas, tiempo de ayuda y cobro efectivo. |
| COM-03 | Evaluar expansión a 90 días | P1 | Decisión | COM-02, VAL-01 | Criterio propuesto para ampliar con dos negocios que paguen, una renovación, margen positivo y mejor seguimiento. Documentar decisión. |
| COM-04 | Embajadores y referidos de NURA | P2 | Decisión | COM-03 | Definir base, cancelaciones, atribución y rentabilidad antes de ofrecer condiciones. Separar de referidos inmobiliarios. |
| COM-05 | Identidad y preparación comercial | P2 | Decisión | COM-01 | Versionar la propuesta comercial y documentar qué formalización exige cada proveedor. No asumir constitución concluida. |

## G · Otros pilotos y expansión

| ID | Entrega | Prioridad | Estado | Depende de | Criterio de cierre |
|---|---|---|---|---|---|
| RE-05 | Piloto privado de dos inmuebles | P1 | Por validar | SEG-01 | Al cerrar A, B conserva estado y seguimiento. Comprobar permisos, moneda y referido. Medir tiempo de vinculación y zona horaria. |
| RE-06 | Oferta inmobiliaria y captación externa | P2 | Decisión | RE-05 | Separar el servicio CRM del envío de prospectos. Acordar responsable y medir visitas que llegan a oferta en 45 días. |
| BRK-PIL | Piloto con bróker o franquicia | P2 | Por validar | SEG-01 | Verificar comparación, selección, fondeo y comisión sin compartir datos entre negocios. |
| LEN-PIL | Piloto independiente de crédito | P2 | Por validar | SEG-01 | Validar préstamo, abono, reversión y mora con datos ficticios. Mantener separado de pagos comerciales y comercio piloto. |
| INTG-02 | Otros conectores de comercio | P3 | Propuesto | INTG-01, EPOS-03 | Elegir un segundo proveedor solo con negocio solicitante, acceso confirmado y caso de uso medible. |
| INV-02 | Inventario propio para negocios sin POS | P3 | Decisión | INV-01 | Decidir por separado ajustes y movimientos. No desplazar el inventario de Epos Now en comercio piloto. |
