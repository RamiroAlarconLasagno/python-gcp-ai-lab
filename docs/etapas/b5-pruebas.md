<!-- docs/etapas/b5-pruebas.md -->
# Pruebas de B5 (5.1 y 5.2): guion para PowerShell

Lo corre Ramiro, en PowerShell, desde la raíz del repo, con Avast activo y con ADC (`gcloud auth application-default login`) ya configurado. Claude no ejecuta nada que llame a Google.

**Qué es imprescindible:**

| Bloque | Para el criterio | Por qué |
|---|---|---|
| 1. Carga por lotes (`check` y `--dry_run`) | **Imprescindible para 5.1** | Es literalmente el criterio: la consulta coincide con lo calculado en local y el dry run informa los bytes. |
| 2. De punta a punta: el `quote_id` en BigQuery | **Imprescindible para 5.2** | Muestra que una cotización real llega una vez a BigQuery. |
| 2. Log `quote event published` de la API | Opcional | Confirma de dónde vino el evento. |
| 3. Duplicado: `row_count = 1` | **Imprescindible para 5.2** | Es el criterio: una sola fila aunque el evento se repita. |
| 3. Logs `stored` y `duplicate ignored` | Opcional (recomendado) | Muestra que la segunda entrega llegó y la MERGE la ignoró; sin esto, `row_count = 1` no distingue entre «ignorado» y «nunca llegó». |
| 4. Suscripción de Eventarc | Opcional | Preparación de la prueba de fallo; resuelve la duda de 24 h o 7 días de retención. |

La prueba de fallo con reintento (quitar permisos) **no está acá**: va aparte y necesita la autorización de Ramiro.

**Si algo falla por certificados** (Avast): no desactivar la verificación; pegar el error textual.

## Bloque 0: variables (una vez por sesión de PowerShell)

```powershell
$region      = "us-central1"
$batchTable  = terraform -chdir=infra output -raw batch_quotes_table
$eventsTable = terraform -chdir=infra output -raw quote_events_table
$topic       = terraform -chdir=infra output -raw quote_events_topic
$url         = terraform -chdir=infra output -raw service_url
$batchTable; $eventsTable; $topic; $url
```

- `terraform output -raw`: lee un valor del estado de Terraform (no crea ni cambia nada).
- La última línea los muestra para confirmar que ninguno está vacío.
- **Costo:** ninguno.
- **Esperado:** `python-gcp-ai-lab.quotes_lab.batch_quotes`, `python-gcp-ai-lab.quotes_lab.quote_events`, `projects/python-gcp-ai-lab/topics/quote-events` y la URL `https://quotes-api-...run.app`.

## Bloque 1 (5.1): carga por lotes — imprescindible para 5.1

```powershell
uv run python -m scripts.batch_quotes generate
uv run python -m scripts.batch_quotes validate
uv run python -m scripts.batch_quotes expected
uv run python -m scripts.batch_quotes load --table $batchTable
uv run python -m scripts.batch_quotes check --table $batchTable
bq query --use_legacy_sql=false --dry_run "SELECT zone, mode, COUNT(*) AS quotes, ROUND(AVG(total), 2) AS avg_total FROM ``$batchTable`` GROUP BY zone, mode"
```

| Comando | Qué hace | Costo | Salida esperada |
|---|---|---|---|
| `generate` | Escribe `data/batch/quotes.csv`: 1000 filas, semilla 42, un defecto cada 25. Local. | Ninguno | `1000 filas en data\batch\quotes.csv` |
| `validate` | Separa `valid.csv` y `rejected.csv`, recalculando cada cotización. Local. | Ninguno | `válidas: 960 -> ...; rechazadas: 40 -> ...`, seguido de 40 líneas `línea N: motivo` (seis motivos que se repiten). |
| `expected` | Cantidad y promedio por zona y modalidad, calculados en local. | Ninguno | Los 8 valores de abajo. |
| `load` | Carga `valid.csv` en `batch_quotes` con `WRITE_TRUNCATE` (repetirlo no duplica). | Gratis: las cargas estándar no se cobran. | `filas cargadas: 960 en python-gcp-ai-lab.quotes_lab.batch_quotes` |
| `check` | Dry run (bytes estimados), corre la consulta y la compara con `expected`. | El dry run es gratis. La consulta factura el mínimo de 10 MB, dentro del TiB gratis por mes. | `dry run: N bytes a procesar ...` y `coinciden`. Si dice `DIFERENCIA`, pegar la salida. |
| `bq query --dry_run` | El mismo dry run con la CLI: valida la consulta y estima los bytes sin correrla. La comilla invertida doble escribe una sola dentro de la cadena de PowerShell. | Gratis | `Query successfully validated. ... will process upper bound of N bytes of data.` con el mismo `N` que `check`. |

**Los 8 promedios conocidos** (salida de `expected`):

```
amba          standard     132      28541.67
amba          urgent       116      43295.69
international standard     126     133571.43
international urgent       121     188801.65
local         standard     106      17454.72
local         urgent       115      27121.30
national      standard     111      39567.57
national      urgent       133      59672.93
```

**Bytes esperados:** unas decenas de KB (la consulta lee solo `zone`, `mode` y `total` de 960 filas). El valor exacto es el que reporten los dos dry runs, y deben coincidir entre sí.

## Bloque 2 (5.2): de punta a punta — imprescindible para 5.2

```powershell
$token = gcloud auth print-identity-token
$body  = @{ zone = "amba"; weight_kg = 2.5; length_cm = 20; width_cm = 15; height_cm = 10; mode = "standard" } | ConvertTo-Json
$quote = Invoke-RestMethod -Method Post -Uri "$url/quotes" -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" -Body $body
Remove-Variable token
$quote.id; $quote.total
Start-Sleep -Seconds 30
bq query --use_legacy_sql=false "SELECT quote_id, total, inserted_at FROM ``$eventsTable`` WHERE quote_id = '$($quote.id)'"
```

| Comando | Qué hace | Costo | Salida esperada |
|---|---|---|---|
| `$token = gcloud auth print-identity-token` | Guarda un token de identidad (1 h) en una variable, **sin mostrarlo**. | Ninguno | Nada en pantalla. |
| `$body = @{...} \| ConvertTo-Json` | Arma el cuerpo de la cotización conocida desde una tabla de PowerShell, sin escribir JSON a mano. | Ninguno | Nada. |
| `Invoke-RestMethod -Method Post ...` | `POST /quotes` al servicio privado con el token. La API guarda la cotización y publica `quote.created`. | Una solicitud a Cloud Run, Cloud SQL y Pub/Sub: dentro de los niveles gratuitos. | Nada (queda en `$quote`). |
| `Remove-Variable token` | Borra el token de la sesión. | Ninguno | Nada. |
| `$quote.id; $quote.total` | Muestra el id y el total. | Ninguno | Un UUID y `12800.00`. |
| `Start-Sleep -Seconds 30` | Espera a que la función procese el evento (puede arrancar en frío). | Ninguno | Nada. |
| `bq query ...` | Busca ese `quote_id` en `quote_events`. | Mínimo de 10 MB, dentro del TiB gratis. | **1 fila** con ese `quote_id`, `12800.00` y la hora de inserción. Si sale vacía, esperar 30 s más y repetir solo esta consulta. |

**Opcional, log de la API** (Explorador de registros, proyecto `python-gcp-ai-lab`; reemplazar `<ID>` por `$quote.id`):

```
resource.type="cloud_run_revision"
resource.labels.service_name="quotes-api"
jsonPayload.message="quote event published"
jsonPayload.quote_id="<ID>"
```

Esperado: una entrada `INFO` con `quote_id` y `message_id`. Si en cambio aparece `quote event not published` (ERROR), pegarla.

## Bloque 3 (5.2): evento duplicado — imprescindible para 5.2

```powershell
$dupId = [guid]::NewGuid().ToString()
uv run python -m scripts.publish_quote_event --topic $topic --quote-id $dupId --times 2
Start-Sleep -Seconds 60
bq query --use_legacy_sql=false "SELECT COUNT(*) AS row_count FROM ``$eventsTable`` WHERE quote_id = '$dupId'"
$dupId
```

| Comando | Qué hace | Costo | Salida esperada |
|---|---|---|---|
| `$dupId = [guid]::NewGuid()...` | Genera un UUID nuevo para esta prueba. | Ninguno | Nada. |
| `scripts.publish_quote_event --times 2` | Publica dos veces el mismo `quote.created` (cotización conocida, mismo `quote_id`) con `google-cloud-pubsub` y ADC. El JSON lo arma el script. | Dos mensajes de unos cientos de bytes (se factura 1 KB por solicitud), dentro de los 10 GiB gratis. Dos ejecuciones de la función y dos MERGE de 10 MB mínimo: gratis. | `quote_id <dupId>` y dos líneas `publicación N: message_id ...` con ids distintos. |
| `Start-Sleep -Seconds 60` | Da tiempo a las dos entregas: la función procesa de a una. | Ninguno | Nada. |
| `bq query ... COUNT(*)` | Cuenta las filas de ese `quote_id`. | Mínimo de 10 MB, dentro del TiB gratis. | **`row_count = 1`**. (No usar `rows` como alias: `ROWS` es palabra reservada en BigQuery.) |
| `$dupId` | Muestra el id para el filtro de logs. | Ninguno | El UUID. |

**Logs de la función** (opcional, recomendado). Explorador de registros, proyecto `python-gcp-ai-lab`; reemplazar `<ID>` por `$dupId`:

```
resource.type="cloud_run_revision"
resource.labels.service_name="quote-events"
jsonPayload.quote_id="<ID>"
```

Esperado, en orden de tiempo:
1. `quote event stored` (INFO).
2. `quote event duplicate ignored` (INFO), con el mismo `quote_id` y otro `event_id`.

Si aparecen tres o más entregas, también está bien: Pub/Sub entrega al menos una vez, y todas después de la primera deben decir `duplicate ignored`. Si alguna dice `quote event write failed` o `discarded`, pegarla.

El filtro va en la consola y no en `gcloud logging read` porque PowerShell 5.1 rompe las comillas dobles al pasarlas a `gcloud`.

**Costo de leer logs:** ninguno; solo se paga la ingesta, que ya ocurre.

## Bloque 4: suscripción de Eventarc (solo lectura) — opcional

```powershell
gcloud functions describe quote-events --region $region --format="yaml(state,eventTrigger)"
$trigger = gcloud functions describe quote-events --region $region --format="value(eventTrigger.trigger)"
$sub = gcloud eventarc triggers describe $trigger --format="value(transport.pubsub.subscription)"
$sub
gcloud pubsub subscriptions describe $sub --format="yaml(ackDeadlineSeconds,messageRetentionDuration,retryPolicy,deadLetterPolicy,expirationPolicy)"
```

| Comando | Qué hace | Costo | Salida esperada |
|---|---|---|---|
| `gcloud functions describe ... yaml(state,eventTrigger)` | Muestra el estado de la función y su disparador. | Ninguno | `state: ACTIVE`; `eventTrigger` con `retryPolicy: RETRY_POLICY_RETRY`, el tópico `quote-events`, `serviceAccountEmail: quotes-fn-trigger@...` y `trigger: projects/.../triggers/...`. |
| `$trigger = ...value(eventTrigger.trigger)` | Guarda el nombre completo del disparador de Eventarc. | Ninguno | Nada. |
| `$sub = gcloud eventarc triggers describe ...` | Saca la suscripción de Pub/Sub que creó Eventarc. | Ninguno | Nada. |
| `$sub` | La muestra. | Ninguno | `projects/python-gcp-ai-lab/subscriptions/eventarc-us-central1-...` |
| `gcloud pubsub subscriptions describe ...` | Muestra la retención, el plazo de confirmación y la política de reintentos. | Ninguno | Ver abajo. |

**Qué mirar en la suscripción:**
- `ackDeadlineSeconds`: la documentación de Eventarc dice 10 (observado: 600).
- `messageRetentionDuration`: `86400s` (24 h, página de Eventarc) o `604800s` (7 días, página de reintentos). Es la ventana real de reintentos (observado: `86400s`, 24 h).
- `retryPolicy`: se espera un retroceso exponencial con `minimumBackoff: 10s` y `maximumBackoff: 600s`.
- `deadLetterPolicy`: se espera que no aparezca (sin cola de mensajes muertos).
- `expirationPolicy`: anotar lo que muestre.

**Si falla:**
- Si `gcloud functions describe` no encuentra la función: agregar `--gen2`.
- Si `gcloud eventarc triggers describe $trigger` rechaza el nombre completo: usar solo la última parte (`$trigger.Split('/')[-1]`) con `--location $region`.

## Limpieza

- `data/batch/` es local y está en `.gitignore`; se puede borrar.
- Las filas de prueba quedan en `quote_events`. Se van con el dataset en el retiro (B6).
