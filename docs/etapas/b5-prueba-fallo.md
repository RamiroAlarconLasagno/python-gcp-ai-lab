<!-- docs/etapas/b5-prueba-fallo.md -->
# Prueba de fallo con reintento (5.2): guion para PowerShell

**Necesita la autorización explícita de Ramiro antes de empezar.** La prueba quita un permiso real y lo restaura con Terraform. La corre Ramiro, en PowerShell, desde la raíz del repo, con Avast activo. Claude no ejecuta nada.

**Qué demuestra:** si BigQuery rechaza la escritura, la función lanza una excepción y Pub/Sub reintenta la entrega. Cuando vuelve el permiso, el mismo evento queda escrito una sola vez.

**Qué toca:** solo el permiso `roles/bigquery.dataEditor` de `quotes-fn-runtime` sobre la tabla `quote_events`. No toca la API ni la tabla `batch_quotes`. La API puede seguir publicando eventos mientras dura la prueba: también fallan, y se escriben solos al restaurar el permiso, mientras no pasen 24 h.

**Límite de tiempo:** la suscripción retiene los mensajes 24 h (`86400s`, observado en el bloque 4) y no tiene cola de mensajes fallidos. Si el permiso no vuelve en ese plazo, los eventos de la prueba se pierden sin aviso. Restaurar en el mismo día.

**Costo:** prácticamente nada.
- Cada reintento es una ejecución de la función (gratis en el nivel gratuito).
- Las consultas que fallan no se cobran: la página de precios de BigQuery dice "You aren't charged for queries that return an error".
- La MERGE final y las consultas de verificación facturan el mínimo de 10 MB, dentro del TiB gratis.

**Documentación consultada (docs.cloud.google.com, 2026-12-17):**
- `bq remove-iam-policy-binding` y `bq add-iam-policy-binding` (referencia de la CLI `bq` y «Control access to resources with IAM»);
- `bq get-iam-policy` sirve para tablas, no para datasets; el acceso al dataset se ve con `bq show`;
- permisos de `roles/bigquery.jobUser` (no incluye ningún `bigquery.tables.*`) y de `roles/bigquery.dataEditor` (incluye `bigquery.tables.getData` y `bigquery.tables.updateData`);
- propagación de IAM: "Typically 2 minutes, potentially 7 minutes or longer".

## Paso 0: variables

```powershell
$project = "python-gcp-ai-lab"
$region  = "us-central1"
$fnSa    = "quotes-fn-runtime@python-gcp-ai-lab.iam.gserviceaccount.com"
$table   = "python-gcp-ai-lab:quotes_lab.quote_events"
$eventsTable = terraform -chdir=infra output -raw quote_events_table
$topic   = terraform -chdir=infra output -raw quote_events_topic
$eventsTable; $topic
```

- **Qué hace:** guarda los nombres que usan los pasos siguientes. `terraform output -raw` solo lee el estado.
- **Permisos:** ninguno.
- **Esperado:** `python-gcp-ai-lab.quotes_lab.quote_events` y `projects/python-gcp-ai-lab/topics/quote-events`.

## Paso 1 (solo lectura): ¿el único permiso de escritura es el que vamos a quitar?

Si la cuenta tuviera otro camino para escribir en la tabla, la prueba no fallaría y no demostraría nada. Se revisan los cuatro lugares desde donde podría venir: la tabla, el dataset, el proyecto y lo que esté por encima del proyecto.

```powershell
# 1a. Tabla
bq get-iam-policy --format=prettyjson --table=true $table

# 1b. Dataset: entradas de la cuenta y tipos de entrada (sin mostrar correos)
$access = (bq show --format=prettyjson "${project}:quotes_lab" | Out-String | ConvertFrom-Json).access
$access | Where-Object { ($_ | Out-String) -match "quotes-fn-runtime" }
$access | ForEach-Object { "{0,-7} {1}" -f $_.role, (($_.PSObject.Properties.Name | Where-Object { $_ -ne "role" }) -join ",") }

# 1c. Proyecto: roles de la cuenta, y si hay grupos o dominios con roles
gcloud projects get-iam-policy $project --flatten="bindings[].members" --filter="bindings.members:serviceAccount:$fnSa" --format="table(bindings.role,bindings.condition.title)"
gcloud projects get-iam-policy $project --flatten="bindings[].members" --filter="bindings.members:group OR bindings.members:domain" --format="table(bindings.role)"
gcloud iam roles describe roles/bigquery.jobUser --format="yaml(includedPermissions)" | Select-String "bigquery.tables"

# 1d. Por encima del proyecto
gcloud projects get-ancestors $project
```

| Comando | Qué hace | Permisos que toca | Esperado |
|---|---|---|---|
| 1a. `bq get-iam-policy --table=true` | Muestra la política IAM de la tabla. | Ninguno (lectura) | Un solo `binding`: `roles/bigquery.dataEditor` con `serviceAccount:quotes-fn-runtime@...`. |
| 1b. `$access = ...` | Lee la lista de acceso del dataset `quotes_lab` y la guarda, sin mostrarla. | Ninguno | Nada. |
| 1b. `Where-Object ... quotes-fn-runtime` | Muestra solo las entradas del dataset que nombran a la cuenta de la función. | Ninguno | **Nada.** La cuenta no tiene acceso a nivel de dataset. |
| 1b. `ForEach-Object ...` | Lista cada entrada del dataset como rol y tipo de entrada, sin los correos. | Ninguno | `OWNER specialGroup`, `WRITER specialGroup`, `READER specialGroup` y, probablemente, `OWNER userByEmail` (quien creó el dataset con Terraform; no lo confirmé en la documentación). |
| 1c. Roles de la cuenta en el proyecto | Lista los roles de `quotes-fn-runtime` en el proyecto. | Ninguno | **Solo `roles/bigquery.jobUser`**, sin condición. |
| 1c. Grupos o dominios con roles en el proyecto | Detecta un acceso indirecto, a través de un grupo que incluyera a la cuenta. | Ninguno | **Nada** (en un proyecto personal no suele haber grupos). |
| 1c. `roles describe roles/bigquery.jobUser` | Busca permisos sobre tablas dentro de `jobUser`. | Ninguno | **Nada**: `jobUser` solo permite crear trabajos, no leer ni escribir tablas. |
| 1d. `get-ancestors` | Muestra si el proyecto está dentro de una carpeta u organización (que podrían heredar roles). | Ninguno | Solo el proyecto (`python-gcp-ai-lab  project`). |

Por qué alcanza con esto:
- `specialGroup` `projectWriters` y `projectOwners` son los editores y propietarios del proyecto. La cuenta no lo es: en 1c solo tiene `jobUser`.
- `OWNER userByEmail` es tu usuario, no la cuenta de la función.

**Si algo sale distinto, no seguir:**
- Más de un binding en la tabla, cualquier entrada en 1b o un rol distinto de `jobUser` en 1c: la prueba no demostraría nada. Pegar la salida.
- Entradas `groupByEmail`, `domain` o `iamMember` con `WRITER` u `OWNER` en el dataset, o grupos en el proyecto: también pegar.
- Si 1d muestra una carpeta u organización: avisar sin pegar sus IDs, y revisar sus políticas antes de seguir.
- Privacidad: estas salidas pueden mostrar tu correo; no las pegues en archivos públicos.

## Paso 2: quitar el permiso de escritura

```powershell
bq remove-iam-policy-binding --member="serviceAccount:$fnSa" --role=roles/bigquery.dataEditor --table=true $table
bq get-iam-policy --format=prettyjson --table=true $table
Start-Sleep -Seconds 300
```

| Comando | Qué hace | Permisos que toca | Esperado |
|---|---|---|---|
| `bq remove-iam-policy-binding ... --table=true` | Lee la política de la tabla y le quita ese binding, en un paso. Es la sintaxis de la documentación: `--member`, `--role` y `--table=true` para tablas o vistas. | **Quita** `roles/bigquery.dataEditor` de `quotes-fn-runtime` en `quote_events`. Nada más. | La política nueva, sin ese binding (puede quedar solo el `etag`). |
| `bq get-iam-policy ...` | Confirma que la política quedó sin el binding. | Ninguno | Sin `bindings`, o con una lista vacía. |
| `Start-Sleep -Seconds 300` | Espera 5 minutos para que el cambio se propague (normalmente 2 min, a veces 7 o más). | Ninguno | Nada. |

Desde acá, Terraform ve una diferencia: un `terraform plan` mostraría `1 to add`. Es esperado hasta el paso 4.

## Paso 3: publicar un evento nuevo y mirar los reintentos

```powershell
$failId = [guid]::NewGuid().ToString()
uv run python -m scripts.publish_quote_event --topic $topic --quote-id $failId --times 1
$failId
```

| Comando | Qué hace | Permisos que toca | Esperado |
|---|---|---|---|
| `$failId = ...` | Genera un UUID nuevo, solo para esta prueba. | Ninguno | Nada. |
| `scripts.publish_quote_event --times 1` | Publica un `quote.created` con ese `quote_id` (ADC y `google-cloud-pubsub`). | Usa tu permiso de publicación; no cambia ninguno. | `quote_id <failId>` y `publicación 1: message_id ...`. |
| `$failId` | Muestra el id para el filtro de logs. | Ninguno | El UUID. |

**Filtro de logs** (Explorador de registros, proyecto `python-gcp-ai-lab`; reemplazar `<ID>` por `$failId`):

```
resource.type="cloud_run_revision"
resource.labels.service_name="quote-events"
jsonPayload.quote_id="<ID>"
```

Esperado:
- Varias entradas `ERROR` `quote event write failed, will retry`, con el mismo `quote_id` y el mismo `event_id`.
- En `jsonPayload.error`, un `Forbidden` o `Access Denied` de BigQuery que nombra un permiso `bigquery.tables.*`.
- Intervalos crecientes, de unos 10 s, 20 s, 40 s, 80 s..., hasta un máximo de 10 min. Pub/Sub no garantiza intervalos exactos; lo que importa es que crezcan.
- **Ninguna** entrada `quote event stored`.

Opcional, las respuestas HTTP de la función (deben ser 500):

```
resource.type="cloud_run_revision"
resource.labels.service_name="quote-events"
httpRequest.status=500
```

Dejarlo fallar 3 o 4 veces (unos 3 minutos) antes de restaurar.

**Si sale distinto:**
- **`quote event stored` en el primer intento:** el permiso todavía no se había propagado, así que la prueba no vale (y queda una fila de prueba, sin problema). Esperar 5 minutos más y repetir el paso 3 con un `$failId` nuevo.
- **`quote event discarded`:** el evento se consideró inválido y no se reintenta, así que la prueba no vale. Pegar la entrada.
- **Ningún log después de 2 minutos:** revisar en la consola que la función siga `ACTIVE` y pegar lo que veas.

## Paso 4: restaurar el permiso con Terraform

```powershell
$env:TF_VAR_alert_email = Read-Host "Correo para alertas"
$image = gcloud run services describe quotes-api --region $region --format="value(spec.template.spec.containers[0].image)"
$planFile = Join-Path $env:TEMP "b5-restaurar.tfplan"
terraform -chdir=infra plan -var "image=$image" -out $planFile
```

| Comando | Qué hace | Permisos que toca | Esperado |
|---|---|---|---|
| `$env:TF_VAR_alert_email = Read-Host ...` | Pide el correo de alertas (variable obligatoria de Terraform) sin escribirlo en un archivo del repo. | Ninguno | Nada. |
| `$image = gcloud run services describe ...` | Lee la imagen desplegada de `quotes-api` (está en `ignore_changes`; así el plan no depende de eso). | Ninguno | Nada. |
| `$planFile = ...` | Ruta del plan guardado, en `%TEMP%`, fuera del repo. | Ninguno | Nada. |
| `terraform plan ... -out $planFile` | Compara el estado con GCP y guarda el plan. | Ninguno (no aplica) | `google_bigquery_table_iam_member.fn_runtime_events will be created` y **`Plan: 1 to add, 0 to change, 0 to destroy.`** |

**Si el plan muestra cualquier otra cosa** (más recursos, cambios o destrucciones): **no aplicar.** Borrar el plan y restaurar con `bq` (ver «Si la restauración falla»).

```powershell
terraform -chdir=infra apply $planFile
Remove-Item $planFile
Remove-Item Env:TF_VAR_alert_email
```

| Comando | Qué hace | Permisos que toca | Esperado |
|---|---|---|---|
| `terraform apply $planFile` | Aplica exactamente el plan guardado, sin volver a preguntar. | **Vuelve a dar** `roles/bigquery.dataEditor` a `quotes-fn-runtime` sobre `quote_events`. | `Apply complete! Resources: 1 added, 0 changed, 0 destroyed.` |
| `Remove-Item $planFile` | Borra el plan guardado, que incluye las variables en texto plano (también el correo). | Ninguno | Nada. |
| `Remove-Item Env:TF_VAR_alert_email` | Borra el correo de la sesión. | Ninguno | Nada. |

## Paso 5: verificación final

El permiso puede tardar unos minutos en propagarse, y el siguiente reintento puede tardar hasta 10 minutos (`maximumBackoff: 600s`). En total, hasta unos 15 a 20 minutos.

```powershell
Start-Sleep -Seconds 600
bq query --use_legacy_sql=false "SELECT COUNT(*) AS row_count FROM ``$eventsTable`` WHERE quote_id = '$failId'"
bq get-iam-policy --format=prettyjson --table=true $table
```

| Comando | Qué hace | Permisos que toca | Esperado |
|---|---|---|---|
| `Start-Sleep -Seconds 600` | Espera 10 minutos. | Ninguno | Nada. |
| `bq query ... COUNT(*)` | Cuenta las filas del `quote_id` de la prueba. | Ninguno | **`row_count = 1`**. Si da 0, esperar 5 minutos más y repetir solo esta consulta. |
| `bq get-iam-policy ...` | Confirma que el binding volvió. | Ninguno | Otra vez un solo binding: `roles/bigquery.dataEditor` de `quotes-fn-runtime`. |

**En los logs** (el mismo filtro del paso 3): los `ERROR` `quote event write failed, will retry` y, **después de ellos**, una entrada `INFO` `quote event stored`, con el mismo `quote_id` y el mismo `event_id`.

**Opcional:** un `terraform plan` nuevo (con los comandos del paso 4, sin `-out`) debe decir `No changes.`.

## Si la restauración falla

- **El plan muestra más que `1 to add`, o el apply falla:** restaurar el permiso con `bq`, con la misma sintaxis documentada:

  ```powershell
  bq add-iam-policy-binding --member="serviceAccount:$fnSa" --role=roles/bigquery.dataEditor --table=true $table
  ```

  - **Qué hace:** vuelve a dar exactamente el permiso que se quitó.
  - **Esperado:** la política con el binding.
  - **Después:** un `terraform plan` debe decir `No changes.`, porque Terraform encuentra el binding que espera. Si dice otra cosa, pegar la salida y no aplicar.
- **El apply falla por certificados (Avast):** no esquivarlo. Restaurar con `bq` como arriba y pegar el error.
- **`row_count = 0` después de 20 minutos con el permiso restaurado:**
  - Revisar en los logs si los reintentos siguen y qué dice `jsonPayload.error`.
  - Si el error ya no es de permisos, pegarlo.
  - Mientras no pasen 24 h desde la publicación, el evento se sigue reintentando.
- **Pasaron más de 24 h sin restaurar:** el evento se perdió (limitación documentada en ND-008; la 5.4 la cubre). Restaurar igual el permiso, porque los eventos nuevos lo necesitan.
- **`row_count = 2` o más:** no debería pasar (la MERGE es idempotente y la función está serializada). Pegar la consulta y los logs de ese `quote_id`.
