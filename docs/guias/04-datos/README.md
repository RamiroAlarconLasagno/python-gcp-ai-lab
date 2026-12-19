<!-- docs/guias/04-datos/README.md -->
# Procesar datos por lotes, eventos y reconciliación

Esta guía no tiene capturas: no se conservaron capturas de BigQuery suficientes. Los resultados salen de las salidas de terminal registradas en [5.1](../../etapas/5.1.md), [5.2](../../etapas/5.2.md) y [5.4](../../etapas/5.4.md), que tienen los comandos completos. Guiones: [b5-pruebas](../../etapas/b5-pruebas.md), [b5-prueba-fallo](../../etapas/b5-prueba-fallo.md) y [b5-prueba-reconciliacion](../../etapas/b5-prueba-reconciliacion.md).

## Carga por lotes (5.1)

Dataset `quotes_lab`, tabla `batch_quotes`. Desde la raíz: `uv run python -m scripts.batch_quotes generate`, y después `validate`, `expected`, `load` y `check`, según [5.1](../../etapas/5.1.md).

Resultados:
- 1000 filas generadas: 960 válidas y 40 rechazadas;
- la carga y los agregados coincidieron con el cálculo local;
- dry run de la consulta: 33.170 bytes.

Antes de cargar se validan los tipos, las reglas de negocio y los duplicados.

## Eventos (5.2)

- La API guarda la cotización en Cloud SQL, publica `quote.created` en Pub/Sub dentro de la misma solicitud y espera la confirmación.
- Si la publicación falla, registra el error y la cotización queda guardada. Esa ventana de pérdida la cubre la reconciliación.
- Eventarc entrega el evento a una función de 2.ª generación, que hace un `MERGE` en BigQuery por `quote_id`, no por `messageId`.
- Concurrencia 1 y una instancia como máximo evitan carreras, porque BigQuery no impone unicidad ([ND-008](../../design/008-quote-events-pubsub-function.md)).

### Verificar entrega y duplicados

- Al crear una cotización y consultar `quote_events` por `quote_id`, la fila apareció unos 4 segundos después.
- Dos mensajes con el mismo `quote_id`, publicados con `scripts.publish_quote_event`, dejaron una sola fila. Se contó con `COUNT(*) AS row_count`, porque `ROWS` es una palabra reservada.
- Los logs mostraron un evento guardado y un duplicado ignorado.

### Verificar reintentos

La suscripción que creó Eventarc tenía:
- retención de 24 h;
- plazo de confirmación (ack deadline) de 600 s;
- backoff de 10 a 600 s;
- ninguna política de dead letter.

Prueba de fallo:
1. Se quitó temporalmente el permiso `dataEditor` de la cuenta de la función sobre la tabla.
2. Se publicó un evento y se observaron respuestas 500.
3. Se restauró el permiso con Terraform (`1 to add`).
4. El evento apareció sin republicarlo.

No repetir esta prueba sin autorización.

## Reconciliar Cloud SQL y BigQuery (5.4)

- **Disparo:** Job `quotes-reconcile`, lanzado por Cloud Scheduler todos los días a las 04:00 (`America/Argentina/Buenos_Aires`).
- **Ventana:** móvil, de 7 días, sin la última hora.
- **Qué hace:** compara ids y trae las cotizaciones completas solo de los faltantes. Las republica por Pub/Sub, así que hay una sola ruta de escritura.

Resultados:

| Ejecución | `sql_count` | `bq_count` | `missing_count` | Resultado |
|---|---|---|---|---|
| Dry run | 5 | 4 | 3 | 0 republicadas |
| Ejecución real | — | — | 3 | 3 republicadas, 0 fallidas |
| Segunda ejecución | 5 | 7 | 0 | Nada que republicar |

- `bq_count` termina mayor que `sql_count` porque BigQuery tiene también los eventos de las pruebas de duplicado y de fallo, con ids inventados. La reconciliación va en una sola dirección ([ND-009](../../design/009-reconciliation-job.md)).
- Una ejecución forzada desde Cloud Scheduler terminó bien, con una tarea.
