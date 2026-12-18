<!-- docs/etapas/b5-prueba-reconciliacion.md -->
# Prueba de la reconciliación (5.4): guion para PowerShell

Lo corre Ramiro, en PowerShell, desde la raíz del repo, con Avast activo. Claude no ejecuta nada que llame a Google. No borra datos.

**Qué es imprescindible:**

| Bloque | Para el criterio |
|---|---|
| 0. Apply, PR y CD | Imprescindible (sin esto no hay Job ni código). |
| 1. Dry run: `missing_count >= 1` con los ids | **Imprescindible.** |
| 2. Ejecución real: `republished = missing_count` y `stored` en la función | **Imprescindible.** |
| 3. Cada id una vez en BigQuery | **Imprescindible.** |
| 4. Segunda ejecución: `missing_count = 0` | **Imprescindible.** |
| 5. Ejecución lanzada por Cloud Scheduler | Recomendado: prueba los permisos del scheduler sin esperar a las 04:00. |
| 6. Borrar una fila y recuperarla | Opcional, **necesita la autorización de Ramiro**; no está en este guion. |

**Costo de todo el guion:** centavos o nada.
- 4 o 5 ejecuciones del Job, de alrededor de 1 minuto cada una, dentro del nivel gratuito.
- Consultas de BigQuery que facturan el mínimo de 10 MB, dentro del TiB gratis.
- Unos pocos mensajes de Pub/Sub.
- El job de Cloud Scheduler es gratis si la cuenta de facturación no tiene otros 3.

**Ventana:** las cotizaciones sin evento son del 16/12 y del 17/12. La ventana de 7 días las incluye si la prueba se corre hasta el 23/12. Después, agregar `--window-days,30` en los `--args` de los bloques 1 y 2 (el bloque 4 también).

## Bloque 0: apply, PR y CD

### 0a. Terraform

```powershell
$env:TF_VAR_alert_email = Read-Host "Correo para alertas"
$region = "us-central1"
$image = gcloud run services describe quotes-api --region $region --format="value(spec.template.spec.containers[0].image)"
$image
$planFile = Join-Path $env:TEMP "b5-reconcile.tfplan"
terraform -chdir=infra validate
terraform -chdir=infra plan -var "image=$image" -out $planFile
```

| Comando | Qué hace | Esperado |
|---|---|---|
| `Read-Host` | Pide el correo de alertas sin guardarlo en el repo. | Nada. |
| `gcloud run services describe ...` | Lee la imagen desplegada. El Job nuevo se crea con ella; después el CD la actualiza. | Una línea `us-central1-docker.pkg.dev/.../api:<commit>`. |
| `terraform validate` | Valida la configuración, sin llamar a Google. | `Success! The configuration is valid.` |
| `terraform plan ... -out` | Compara con GCP y guarda el plan en `%TEMP%`. | **`Plan: 14 to add, 0 to change, 0 to destroy.`**, con los recursos de la tabla de [5.4.md](5.4.md) y el output `reconcile_job`. |

**Si el plan muestra cualquier otra cosa:** no aplicar. Borrar el plan y pegar la salida.

```powershell
terraform -chdir=infra apply $planFile
Remove-Item $planFile
Remove-Item Env:TF_VAR_alert_email
terraform -chdir=infra output -raw reconcile_job
```

| Comando | Qué hace | Esperado |
|---|---|---|
| `terraform apply $planFile` | Aplica exactamente el plan guardado. Crea las 2 cuentas y sus permisos, el Job, el job de Scheduler y los permisos del deployer. | `Apply complete! Resources: 14 added, 0 changed, 0 destroyed.` |
| `Remove-Item $planFile` | Borra el plan, que guarda las variables (también el correo) en texto plano. | Nada. |
| `Remove-Item Env:...` | Borra el correo de la sesión. | Nada. |
| `terraform output -raw reconcile_job` | Confirma el nombre del Job. | `quotes-reconcile` |

**Si el apply falla:**
- **El job de Scheduler falla en el primer intento,** porque el agente de servicio recién se está creando: esperar unos minutos, hacer un plan nuevo y aplicar.
- **Cualquier otro error:** pegarlo textual.

### 0b. PR y CD

1. **Push de `develop`:** lo haces tú.
2. **PR de `develop` a `main`:** con el CI en verde, merge.
3. **Comprobar el CD:** el workflow «Deploy» debe terminar en verde. El paso «Actualizar la imagen de los Jobs» ahora incluye `quotes-reconcile`.
4. **Comprobar las imágenes:**

```powershell
gcloud run jobs describe quotes-reconcile --region $region --format="value(spec.template.spec.template.spec.containers[0].image)"
gcloud run services describe quotes-api --region $region --format="value(spec.template.spec.containers[0].image)"
```

- **Qué hace:** muestra la imagen del Job y la de la API.
- **Esperado:** la misma imagen, con el commit del merge. Si el Job sigue con la imagen anterior, el CD no lo actualizó: no seguir y revisar el log del CD.

**Si el CD falla en `gcloud run jobs update quotes-reconcile`:** lo más probable es que falte `run.developer` sobre el Job o actAs sobre `quotes-reconcile` para el deployer. Pegar el error.

## Bloque 1: dry run (imprescindible)

```powershell
gcloud run jobs execute quotes-reconcile --region $region --wait --args="-m,scripts.reconcile,--window-days,7,--min-age-minutes,60,--max-republish,500,--dry-run"
```

- **Qué hace:** ejecuta el Job una vez, reemplazando sus argumentos para agregar `--dry-run`. Consulta Cloud SQL y BigQuery y lista los faltantes, sin publicar nada.
  - `--wait` espera a que termine.
  - Reemplazar argumentos requiere `run.jobs.runWithOverrides`, que tienes como Owner.
- **Permisos:** no cambia ninguno.
- **Esperado:** `Execution [quotes-reconcile-xxxxx] has successfully completed.`

**Logs** (Explorador de registros, proyecto `python-gcp-ai-lab`):

```
resource.type="cloud_run_job"
resource.labels.job_name="quotes-reconcile"
(jsonPayload.message="reconciliation finished" OR jsonPayload.message="quote event missing")
```

Esperado:
- Una entrada `quote event missing` por cada cotización sin evento, con su `quote_id`. Al menos la del smoke test del 16/12 y la primera del bloque 2 del 17/12.
- Al final, `reconciliation finished` con `dry_run: true` y `missing_count >= 1` (igual a la cantidad de líneas anteriores), además de `republished: 0`.
- Anotar `sql_count`, `bq_count` y `missing_count`.

Guardar los ids para el bloque 3 (reemplazar por los de los logs):

```powershell
$ids = @("<id-1>", "<id-2>")
```

**Si sale distinto:**
- **`missing_count = 0`:** revisar las fechas, porque puede ser la ventana (ver arriba). Si las cotizaciones están en la ventana, pegar el resumen.
- **La ejecución falla:** buscar entradas `ERROR` del Job, por ejemplo `Access Denied` de BigQuery o un error de conexión a Cloud SQL, y pegarlas.

## Bloque 2: ejecución real (imprescindible)

```powershell
gcloud run jobs execute quotes-reconcile --region $region --wait
```

- **Qué hace:** ejecuta el Job con sus argumentos de Terraform, sin `--dry-run`, y republica `quote.created` para cada faltante.
- **Permisos:** no cambia ninguno. Usa los de `quotes-reconcile`.
- **Esperado:** `has successfully completed`, porque el código de salida es 0 si se republicó todo.

**Logs del Job** (mismo filtro del bloque 1, cambiando `quote event missing` por `quote event republished`):
- Una entrada `quote event republished` por id, con su `message_id`.
- `reconciliation finished` con `dry_run: false`, **`republished` igual a `missing_count`**, `failed: 0` y `limit_reached: false`.

**Logs de la función** (reemplazar `<ID>` por cada id):

```
resource.type="cloud_run_revision"
resource.labels.service_name="quote-events"
jsonPayload.quote_id="<ID>"
```

Esperado: `quote event stored` para cada id. La función procesa los eventos de a uno, así que tarda unos segundos por id.

**Si sale distinto:**
- **`failed > 0`:** buscar `quote event republish failed` con su traza. Lo más probable es que falte `pubsub.publisher` sobre el tópico.
- **`stored` no aparece:** revisar la función con el filtro de 5.2.

## Bloque 3: cada id una vez en BigQuery (imprescindible)

```powershell
$eventsTable = terraform -chdir=infra output -raw quote_events_table
Start-Sleep -Seconds 60
$inList = ($ids | ForEach-Object { "'$_'" }) -join ","
bq query --use_legacy_sql=false "SELECT quote_id, COUNT(*) AS row_count FROM ``$eventsTable`` WHERE quote_id IN ($inList) GROUP BY quote_id"
```

| Comando | Qué hace | Esperado |
|---|---|---|
| `terraform output -raw quote_events_table` | Nombre de la tabla de eventos. | `python-gcp-ai-lab.quotes_lab.quote_events` |
| `Start-Sleep -Seconds 60` | Da tiempo a que la función escriba todos los ids. | Nada. |
| `$inList = ...` | Arma la lista `'id1','id2'` para el `IN`. | Nada. |
| `bq query ...` | Cuenta las filas de cada id. Factura el mínimo de 10 MB, dentro del TiB gratis. | **Una fila por id, cada una con `row_count = 1`.** |

**Si falta un id:** esperar otro minuto y repetir solo la consulta. Si sigue faltando, revisar los logs de la función para ese id. **Si algún id tiene `row_count = 2`:** pegar la consulta y los logs; no debería pasar.

## Bloque 4: segunda ejecución (imprescindible)

```powershell
gcloud run jobs execute quotes-reconcile --region $region --wait
```

- **Qué hace:** vuelve a ejecutar el Job real. Como ya no falta nada, no publica.
- **Esperado:** `has successfully completed`. En los logs, `reconciliation finished` con **`missing_count = 0`** y `republished: 0`.
- **Si `missing_count > 0`:** alguno de los ids del bloque 2 todavía no se había escrito. La ejecución lo republica, sin daño (MERGE idempotente). Esperar un minuto, repetir este bloque y pegar el resultado.

## Bloque 5: ejecución lanzada por Cloud Scheduler (recomendado)

```powershell
gcloud scheduler jobs describe quotes-reconcile-daily --location $region --format="yaml(schedule,timeZone,state,httpTarget.uri,httpTarget.oauthToken.serviceAccountEmail)"
gcloud scheduler jobs run quotes-reconcile-daily --location $region
Start-Sleep -Seconds 90
gcloud run jobs executions list --job quotes-reconcile --region $region --limit 3
```

| Comando | Qué hace | Permisos | Esperado |
|---|---|---|---|
| `gcloud scheduler jobs describe ...` | Muestra la configuración del job de Scheduler. | Ninguno | `schedule: 0 4 * * *`, `timeZone: America/Argentina/Buenos_Aires`, `state: ENABLED`, la URI `.../jobs/quotes-reconcile:run` y `quotes-scheduler@...`. |
| `gcloud scheduler jobs run ...` | Fuerza una ejecución ahora, como si fueran las 04:00: Scheduler llama a la API de Cloud Run con el token de `quotes-scheduler`. | Usa `run.invoker` de `quotes-scheduler`; no cambia nada. | Sin salida. |
| `Start-Sleep -Seconds 90` | Espera a que arranque y termine. | Ninguno | Nada. |
| `gcloud run jobs executions list ...` | Lista las últimas ejecuciones del Job. | Ninguno | Una ejecución nueva, completada, unos segundos después del `run`. En los logs, `missing_count = 0`. |

**Si no aparece una ejecución nueva:** en la consola de Cloud Scheduler, el último resultado del job dirá el error.
- `PERMISSION_DENIED`: falta `run.invoker` sobre el Job.
- `UNAUTHENTICATED`: problema con el token.

Pegar el error.

## Cierre

Con los bloques 1 a 4 (y el 5, si se corrió), la 5.4 queda verificada. Datos para registrar en 5.4.md:
- los contadores de los bloques 1, 2 y 4;
- la cantidad de ids;
- los `row_count` del bloque 3;
- la hora de la ejecución del bloque 5.

Los ids de las cotizaciones se pueden registrar: son UUID sin datos personales.
