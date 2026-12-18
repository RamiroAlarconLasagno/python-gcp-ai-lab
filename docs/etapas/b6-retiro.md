<!-- docs/etapas/b6-retiro.md -->
# B6: retiro de la infraestructura (guion para PowerShell)

Lo corre Ramiro, en PowerShell, desde la raíz del repo, con Avast activo. Claude no ejecuta nada que llame a Google. Los pasos van en orden: no saltear ninguno.

**Punto sin retorno: el paso 3c (`terraform apply` del plan de destrucción).** Antes de ese paso nada se borró. Después:
- los datos de Cloud SQL (cotizaciones y fragmentos de políticas) y sus backups desaparecen;
- también los datos de BigQuery (`batch_quotes` y `quote_events`).

El paso 6 (bootstrap) es un segundo punto sin retorno, más chico: borra el historial del estado de Terraform.

## Revisión previa del código (hecha por Claude el 2026-12-18)

Nada en `infra/` bloquea `terraform destroy`:

| Recurso | Configuración | Efecto en el destroy |
|---|---|---|
| Cloud SQL (`google_sql_database_instance.main`) | `deletion_protection = false` y `deletion_protection_enabled = false` | Se borra. La documentación de Cloud SQL dice que se borran también "on-demand backups and automated backups". |
| Usuario `quotes` (`google_sql_user.app`) | `deletion_policy = "ABANDON"` | Terraform no lo borra aparte (PostgreSQL no deja borrar un usuario dueño de objetos); se va con la instancia. |
| Cloud Run: servicio `quotes-api` y Jobs `quotes-migrate`, `quotes-ingest` y `quotes-reconcile` | `deletion_protection = false` | Se borran. |
| Dataset `quotes_lab` y sus 2 tablas | `delete_contents_on_destroy = true` y tablas con `deletion_protection = false` | Se borran con sus filas. |
| Buckets `…-eval-results` y `…-function-sources` | `force_destroy = true` | Se borran con su contenido. |
| Repositorios de Artifact Registry `quotes` y `quotes-functions` | Sin opción especial | Se espera que se borren con sus imágenes. **No verificado:** la página de la documentación sobre borrar repositorios dio 404. Si el destroy falla por esto, ver «Si algo falla». |
| APIs (`google_project_service.enabled`) | `disable_on_destroy = false` | **Quedan habilitadas.** El provider dice: "the service will be left enabled when the Terraform resource is destroyed". Una API habilitada no cobra por sí misma. |
| Pool de Workload Identity | Sufijo aleatorio | Queda borrado de forma reversible durante 30 días y después se borra para siempre. Mientras tanto su nombre no se puede reutilizar: por eso lleva sufijo. |
| `random_id` y `random_password` | Solo existen en el estado | Se quitan del estado; no hay nada en GCP. |

**Cantidad esperada, contada en el código:** 76 recursos.

| Archivo | Recursos |
|---|---|
| `apis.tf` | 16 (APIs) |
| `functions.tf` | 14 |
| `reconcile.tf` | 12 |
| `wif.tf` | 10 |
| `sql.tf` | 5 |
| `iam.tf` | 4 |
| `bigquery.tf` | 3 |
| `run.tf` | 3 |
| `monitoring.tf` | 3 |
| `pubsub.tf` | 2 |
| `secrets.tf` | 2 |
| `registry.tf` | 1 |
| `eval.tf` | 1 |

La fuente de verdad es el estado: el paso 3a compara el plan con `terraform state list`.

## Paso 0: decisiones antes de empezar

- **¿Conservar algún dato?** Cloud SQL y BigQuery se borran sin copia, y la documentación de Cloud SQL dice que sin backup final la recuperación requiere contactar a soporte "within 4 days". Si quieres conservar algo (por ejemplo, exportar la tabla `quotes`), hay que hacerlo antes del paso 3c. Este guion no lo incluye: lo decides tú.
- **GitHub:**
  - `DEPLOY_ENABLED` ya se borró en B4, así que un push a `main` no despliega.
  - Comprobarlo en Settings → Secrets and variables → Actions → Variables antes de empezar.

## Paso 1: inventario de «antes»

Desde **Git Bash** (el script es de bash):

```bash
bash scripts/inventario.sh > "$TEMP/inventario-antes.txt"
cat "$TEMP/inventario-antes.txt"
```

- **Qué hace:** lista todo lo que existe en el proyecto, por servicio, y lo guarda en `%TEMP%` (fuera del repo, porque puede tener datos del proyecto).
- **Borra algo:** no.
- **Esperado:**
  - el servicio y los 3 Jobs de Cloud Run;
  - la instancia de Cloud SQL;
  - los buckets: el del estado, `…-eval-results`, `…-function-sources` y `gcf-v2-sources-<número>-us-central1`;
  - los repositorios `quotes` y `quotes-functions`;
  - el secreto;
  - el tópico y la suscripción de Eventarc;
  - el disparador;
  - el job de Scheduler;
  - el dataset;
  - el pool de WIF.

## Paso 2: variables

```powershell
$region = "us-central1"
$env:TF_VAR_alert_email = Read-Host "Correo para alertas"
$planFile = Join-Path $env:TEMP "b6-destroy.tfplan"
```

- **Qué hace:** prepara la región, el correo (obligatorio para Terraform; `destroy` no usa su valor) y la ruta del plan, fuera del repo.
- **Borra algo:** no.

## Paso 3: destruir `infra/`

### 3a. Plan de destrucción guardado

```powershell
terraform -chdir=infra init
(terraform -chdir=infra state list | Where-Object { $_ -notlike "data.*" }).Count
terraform -chdir=infra plan -destroy -var "image=unused" -out $planFile
```

| Comando | Qué hace | Borra algo | Esperado |
|---|---|---|---|
| `terraform init` | Conecta con el estado remoto (bucket del bootstrap). | No | `Terraform has been successfully initialized!` |
| `state list ... .Count` | Cuenta los recursos del estado, sin los data sources. | No | **76** (contado en el código). Si da otro número, anotarlo: el plan debe coincidir con este, no con 76. |
| `plan -destroy ... -out` | Calcula la destrucción y la guarda, sin ejecutarla. `image=unused` alcanza porque no se crea nada. | No | **`Plan: 0 to add, 0 to change, 76 to destroy.`** (o el número del conteo anterior). |

### 3b. Revisar el plan

```powershell
terraform -chdir=infra show -no-color $planFile | Select-String "will be destroyed" | Measure-Object
terraform -chdir=infra show -no-color $planFile | Select-String "will be destroyed"
```

- **Qué hace:** cuenta y lista los recursos que se van a destruir.
- **Borra algo:** no.
- **Esperado:**
  - el mismo número que el paso 3a;
  - solo recursos del laboratorio: `quotes-*`, `quotes_lab`, `quote-events`, el pool `github-*`, los buckets del proyecto, las APIs y `random_*`.
- **Si algo no es del laboratorio, o falta algo:** no seguir. Borrar el plan (`Remove-Item $planFile`) y pegar la lista.

### 3c. Aplicar — PUNTO SIN RETORNO

```powershell
terraform -chdir=infra apply $planFile
```

- **Qué hace:** ejecuta exactamente el plan revisado, sin volver a preguntar.
- **Borra:**
  - Cloud SQL (datos y backups);
  - Cloud Run;
  - la función y su disparador;
  - el tópico;
  - el dataset;
  - los buckets del laboratorio;
  - los repositorios con sus imágenes;
  - el secreto;
  - las cuentas de servicio y sus permisos;
  - la métrica, la alerta y el canal de correo;
  - el pool y el proveedor de WIF;
  - el job de Scheduler.
- **Irreversible:** sí. El pool de WIF se puede recuperar durante 30 días; el resto no.
- **Esperado:** `Destroy complete! Resources: 76 destroyed.` (o el número del paso 3a). Tarda varios minutos, sobre todo Cloud SQL y la función.

```powershell
Remove-Item $planFile
Remove-Item Env:TF_VAR_alert_email
(terraform -chdir=infra state list | Where-Object { $_ -notlike "data.*" }).Count
```

- **Qué hace:** borra el plan (guarda las variables en texto plano), borra el correo de la sesión y vuelve a contar el estado.
- **Esperado:** `0`.

**Si algo falla en 3c:**
- **El destroy se corta con un error** (por ejemplo, `google_sql_database` porque la base tiene conexiones, o un repositorio que no se deja borrar):
  1. Pegar el error textual.
  2. En general alcanza con volver a correr 3a y 3c: el plan nuevo solo incluirá lo que quedó.
  3. No borrar nada a mano antes de mirar el error.
- **Un repositorio de Artifact Registry no se borra por tener imágenes:** pegar el error. La salida sería `gcloud artifacts repositories delete <repo> --location $region`, pero no la corras sin revisarlo antes.

## Paso 4: lo que Terraform no borra

### 4a. Buckets administrados por Google

La API de Cloud Functions crea `gcf-v2-sources-<número de proyecto>-us-central1` en el primer despliegue, y Terraform no lo gestiona (incidente de 5.2). La documentación leída no dice que se borre con la función. Puede haber también un `gcf-v2-uploads-*` o un `gcf-sources-*`.

**Primero, solo lectura:**

```powershell
gcloud storage buckets list --project python-gcp-ai-lab --format="table(name,location,labels)"
$gcfBuckets = gcloud storage buckets list --project python-gcp-ai-lab --format="value(name)" | Where-Object { $_ -match "^(gcf-v2-sources|gcf-v2-uploads|gcf-sources)-" }
$gcfBuckets
foreach ($b in $gcfBuckets) { gcloud storage ls --recursive "gs://$b" }
```

| Comando | Qué hace | Borra algo | Esperado |
|---|---|---|---|
| `buckets list ... table(...)` | Lista **todos** los buckets del proyecto, con sus etiquetas. | No | El bucket del estado (`python-gcp-ai-lab-tfstate`, se borra en el paso 6) y los `gcf-*`. Ningún otro. |
| `$gcfBuckets = ...` | Se queda solo con los nombres que empiezan con `gcf-v2-sources-`, `gcf-v2-uploads-` o `gcf-sources-`. | No | Nada en pantalla. |
| `$gcfBuckets` | Los muestra. | No | Normalmente uno: `gcf-v2-sources-<número>-us-central1`. |
| `gcloud storage ls --recursive` | Lista el contenido de cada uno. | No | Solo objetos de la función: rutas que empiezan con `quote-events/`. |

**Verificación de que no se toca nada ajeno al laboratorio:**
- `--project python-gcp-ai-lab`: el listado es solo de este proyecto, que es exclusivo del laboratorio.
- El filtro exige el prefijo exacto, y el número dentro del nombre es el de este proyecto.
- El contenido debe ser solo de `quote-events/`.

Si aparece un bucket o un objeto que no reconoces: no borrar nada y pegar el listado.

**Después, borrar** (cada bucket con todo su contenido):

```powershell
foreach ($b in $gcfBuckets) { gcloud storage rm --recursive "gs://$b" }
```

- **Qué hace:** borra cada bucket con todos sus objetos. La referencia de `gcloud storage rm` dice que con un bucket como ruta "the bucket is also deleted", y que `--recursive` implica `--all-versions`, así que borra también las versiones viejas.
- **Irreversible:** sí.
- **Esperado:** líneas `Removing gs://…` y, al final, `Removing gs://gcf-v2-sources-…/...`.

### 4b. Credencial local de Docker para Artifact Registry

No cobra; es local. En `%USERPROFILE%\.docker\config.json`, quitar la entrada `us-central1-docker.pkg.dev` de `credHelpers`.

### 4c. Datos locales

- `data/batch/` (CSV de 5.1) e `infra/.build/` (zip de la función): están en `.gitignore`. Se pueden borrar.
- `infra/.terraform/`: caché de providers; se puede borrar.

### 4d. GitHub

Los secrets `GCP_WIF_PROVIDER` y `GCP_DEPLOY_SA` apuntan a recursos que ya no existen. No dan acceso a nada, pero se pueden borrar en Settings → Secrets and variables → Actions. Si se recrea la infraestructura, el pool tendrá otro sufijo y habrá que cargarlos de nuevo.

## Paso 5: comprobar que `infra/` quedó vacío

Desde Git Bash:

```bash
bash scripts/inventario.sh > "$TEMP/inventario-medio.txt"
cat "$TEMP/inventario-medio.txt"
```

- **Esperado:** solo el bucket del estado. Nada de Cloud Run, Cloud SQL (ni backups), funciones, tópicos, suscripciones, disparadores, jobs de Scheduler, datasets, repositorios, secretos, pools de WIF ni IP reservadas.
- **Si queda algo:** no seguir con el paso 6. Pegar la sección correspondiente, porque el estado de Terraform todavía existe y puede servir para limpiarlo.

## Paso 6: destruir el bootstrap (bucket del estado)

Su estado es **local** (`infra/bootstrap/terraform.tfstate`, fuera de Git).

```powershell
$bootPlan = Join-Path $env:TEMP "b6-bootstrap-destroy.tfplan"
terraform -chdir=infra/bootstrap plan -destroy -out $bootPlan
terraform -chdir=infra/bootstrap apply $bootPlan
Remove-Item $bootPlan
```

| Comando | Qué hace | Borra algo | Esperado |
|---|---|---|---|
| `plan -destroy -out` | Calcula la destrucción del bucket del estado. | No | **`Plan: 0 to add, 0 to change, 1 to destroy.`** (`google_storage_bucket.tfstate`). Si dice otra cosa: no aplicar. |
| `apply $bootPlan` | Borra el bucket con todas las versiones del estado de `infra/` (`force_destroy = true`). | **Sí:** el estado y su historial. | `Destroy complete! Resources: 1 destroyed.` |
| `Remove-Item $bootPlan` | Borra el plan. | No | Nada. |

- **Irreversible:** sí. Sin este estado, una infraestructura que hubiera quedado viva ya no se puede destruir con Terraform; por eso el paso 5 va antes.
- **Después:** `infra/bootstrap/terraform.tfstate` y su `.backup` quedan locales y describen un bucket que ya no existe. Se pueden borrar.

## Paso 7: inventario de «después»

Desde Git Bash:

```bash
bash scripts/inventario.sh > "$TEMP/inventario-despues.txt"
cat "$TEMP/inventario-despues.txt"
```

**Esperado:** todas las secciones vacías. Lo único que queda es lo que no cobra y se decidió dejar:
- las APIs habilitadas (`disable_on_destroy = false`);
- las cuentas y agentes de servicio que Google crea solos (por ejemplo, la cuenta por defecto de Compute Engine);
- los logs ya ingeridos, que se conservan con su retención.

**Para la evidencia:** el inventario puede incluir el número de proyecto. Si se publica, reemplazarlo por `<PROJECT_NUMBER>`.

## Paso 8: facturación (al día siguiente)

En la consola: Facturación → Informes, filtrando por el proyecto `python-gcp-ai-lab` y agrupando por servicio.
- **Esperado:** el costo diario de Cloud SQL (≈ US$0,55 por día) baja a cero desde el día del retiro.
- **Ojo con la demora:** el costo de un día puede tardar más de 24 h en aparecer (según la documentación de informes; la frase exacta no la pude verificar). Mirar de nuevo uno o dos días después.
- **Si algún servicio sigue sumando:** correr el inventario y revisar ese servicio.

## Paso 9 (opcional): revocar credenciales locales

```powershell
gcloud auth application-default revoke
gcloud auth revoke
```

| Comando | Qué hace | Irreversible |
|---|---|---|
| `gcloud auth application-default revoke` | "Revokes Application Default Credentials … and deletes the local credential file". Los scripts de Python dejan de autenticarse. | No: se vuelven a crear con `gcloud auth application-default login`. |
| `gcloud auth revoke` | Revoca en el servidor el token de tu cuenta de usuario y lo borra del equipo. `gcloud` deja de tener sesión. | No: `gcloud auth login`. |

Ninguno borra recursos ni afecta al proyecto.

## Alternativa: cerrar el proyecto de GCP completo

Para decidir; este guion no la recomienda. Se haría en lugar de los pasos 3 a 7, o después.

**Qué pasa** (documentación de Resource Manager):
- El proyecto pasa a un período de recuperación de 30 días: "This action immediately moves the project into a 30-day recovery period".
- "Shutting down a project stops all billing and resource usage." El proyecto queda inutilizable enseguida.
- Los propietarios pueden restaurarlo durante esos 30 días; el vínculo con la cuenta de facturación no se restaura solo.
- "Once a project is fully deleted, its ID can't be reused."

**Ventajas:**
- Borra **todo**, incluido lo que Terraform no gestiona: buckets `gcf-*`, APIs habilitadas, agentes de servicio y logs.
- Detiene toda la facturación del proyecto de una vez.
- Es el retiro más difícil de hacer mal.

**Desventajas:**
- El ID `python-gcp-ai-lab` no se puede volver a usar nunca. Para recrear el laboratorio habría que cambiar el ID en `variables.tf` (y en el bootstrap) y en los nombres derivados del ID: los buckets y las URLs de la documentación.
- No prueba que Terraform pueda destruir lo que creó. Un `destroy` limpio es parte de lo que el laboratorio quiere demostrar.
- Durante los 30 días el proyecto sigue contando para la cuota de proyectos de la cuenta.
- Es menos granular: no se puede conservar nada (por ejemplo, el dataset).

**Combinación posible:** correr el guion completo (que prueba el `destroy`) y, después, cerrar el proyecto para eliminar lo que queda (APIs, agentes de servicio, logs).
