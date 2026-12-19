<!-- docs/etapas/b6-retiro.md -->
# B6: retiro de la infraestructura (guion para PowerShell)

Lo corre Ramiro, en PowerShell, desde la raíz del repo, con Avast activo. Claude no ejecuta nada que llame a Google. Los pasos van en orden: no saltear ninguno.

**Ejecutado el 2026-12-19.** Resultado de cada paso, incidentes y lecciones: [b6.md](b6.md).

**Proyecto:** todos los comandos llevan `--project python-gcp-ai-lab` (o lo toman de Terraform, que tiene el proyecto fijo en `infra/variables.tf`). El proyecto activo de `gcloud` no influye.

**Paradas obligatorias** (marcadas 🛑 en el guion): no seguir sin revisar la salida.
1. Antes del `apply` de destrucción de `infra/` (paso 3c).
2. Antes de borrar los buckets administrados por Google (paso 4b).
3. Antes del `apply` de destrucción del bootstrap (paso 6b).

**Punto sin retorno: el paso 3c.** Antes de ese paso nada se borró. Después:
- los datos de Cloud SQL (cotizaciones y fragmentos de políticas) y sus backups desaparecen;
- también los datos de BigQuery (`batch_quotes` y `quote_events`).

Los pasos 4b y 6b también son irreversibles, pero más chicos: zips del código de la función y el historial del estado de Terraform.

## Revisión previa del código (hecha por Claude el 2026-12-18)

Nada en `infra/` bloquea `terraform destroy`:

| Recurso | Configuración | Efecto en el destroy |
|---|---|---|
| Cloud SQL (`google_sql_database_instance.main`) | `deletion_protection = false` y `deletion_protection_enabled = false` | Se borra. La documentación de Cloud SQL dice que se borran también "on-demand backups and automated backups". |
| Usuario `quotes` (`google_sql_user.app`) | `deletion_policy = "ABANDON"` | Terraform no lo borra aparte (PostgreSQL no deja borrar un usuario dueño de objetos); se va con la instancia. |
| Cloud Run: servicio `quotes-api` y Jobs `quotes-migrate`, `quotes-ingest` y `quotes-reconcile` | `deletion_protection = false` | Se borran. |
| Dataset `quotes_lab` y sus 2 tablas | `delete_contents_on_destroy = true` y tablas con `deletion_protection = false` | Se borran con sus filas. |
| Buckets `…-eval-results` y `…-function-sources` | `force_destroy = true` | Se borran con su contenido (con borrado recuperable; ver el paso 4c). |
| Repositorios de Artifact Registry `quotes` y `quotes-functions` | Sin opción especial | Se espera que se borren con sus imágenes. **No verificado:** la página de la documentación sobre borrar repositorios dio 404. Si el destroy falla por esto, ver «Si algo falla en 3c». |
| APIs (`google_project_service.enabled`) | `disable_on_destroy = false` | **Quedan habilitadas.** El provider dice: "the service will be left enabled when the Terraform resource is destroyed". Una API habilitada no cobra por sí misma. |
| Pool de Workload Identity | Sufijo aleatorio | Queda borrado de forma reversible durante 30 días y después se borra para siempre. Mientras tanto su nombre no se puede reutilizar: por eso lleva sufijo. |
| `random_id` y `random_password` | Solo existen en el estado | Se quitan del estado; no hay nada en GCP. |

**Cantidad esperada, contada en el código: 76 recursos.**

| Archivo | Recursos | Detalle |
|---|---|---|
| `apis.tf` | 16 | `google_project_service.enabled`, un `for_each` sobre 16 APIs |
| `functions.tf` | 14 | 3 cuentas, bucket, zip, repositorio, 6 permisos, función, invocador |
| `reconcile.tf` | 12 | 2 cuentas, 5 permisos del Job, Job, 2 permisos del deployer, invocador, Scheduler |
| `wif.tf` | 10 | incluye `deployer_jobs`, un `for_each` sobre los 2 Jobs de `run.tf` |
| `sql.tf` | 5 | `random_id`, instancia, base, `random_password`, usuario |
| `iam.tf` | 4 | — |
| `bigquery.tf` | 3 | — |
| `run.tf` | 3 | servicio y `google_cloud_run_v2_job.jobs`, un `for_each` sobre `migrate` e `ingest` |
| `monitoring.tf` | 3 | — |
| `pubsub.tf` | 2 | — |
| `secrets.tf` | 2 | — |
| `registry.tf` | 1 | — |
| `eval.tf` | 1 | — |

## Paso 0: decisiones antes de empezar

- **¿Conservar algún dato?** Cloud SQL y BigQuery se borran sin copia, y la documentación de Cloud SQL dice que sin backup final la recuperación requiere contactar a soporte "within 4 days". Si quieres conservar algo (por ejemplo, exportar la tabla `quotes`), hay que hacerlo antes del paso 3c. Este guion no lo incluye: lo decides tú.
- **GitHub:**
  - `DEPLOY_ENABLED` ya se borró en B4, así que un push a `main` no despliega.
  - Comprobarlo en Settings → Secrets and variables → Actions → Variables antes de empezar.

## Paso 1: proyecto activo e inventario de «antes»

```powershell
gcloud config get-value project
```

- **Qué hace:** muestra el proyecto activo de `gcloud`.
- **Es solo informativo:** ningún comando del guion depende de él, porque todos llevan `--project` o lo toman de Terraform.
- **Borra algo:** no.

Desde **Git Bash** (el script es de bash):

```bash
bash scripts/inventario.sh > "$TEMP/inventario-antes.txt"; echo "código: $?"
cat "$TEMP/inventario-antes.txt"
```

- **Qué hace:** lista lo que existe en `python-gcp-ai-lab`, por servicio, y lo guarda en `%TEMP%`, fuera del repo, porque puede tener datos del proyecto. Todos sus comandos llevan `--project` explícito.
- **Cómo leer cada sección:**
  - **Datos:** los recursos.
  - **`(sin recursos)`:** la consulta respondió bien y no hay nada.
  - **`(API … deshabilitada…)`:** la API está apagada, así que no puede haber recursos de ese tipo.
  - **`CONSULTA FALLIDA (código N)`,** con el comando y su error: la consulta no respondió (permisos, sesión vencida, certificados…). **No significa vacío.**
- **Final del inventario:**
  - Con fallos dice `N consulta(s) fallida(s): este inventario NO está completo` y `código: 1`.
  - Sin fallos dice `Todas las consultas respondieron` y `código: 0`.
- **Borra algo:** no.
- **Esperado:** `código: 0` y estos recursos:
  - el servicio y los 3 Jobs de Cloud Run;
  - la instancia de Cloud SQL;
  - los buckets: el del estado, `…-eval-results`, `…-function-sources` y `gcf-v2-sources-<número>-us-central1`;
  - los repositorios `quotes` y `quotes-functions`;
  - el secreto;
  - el tópico, la suscripción de Eventarc y el disparador;
  - el job de Scheduler;
  - el dataset;
  - el pool de WIF.
- **Si hay alguna `CONSULTA FALLIDA`:** resolverla antes de seguir (por ejemplo, `gcloud auth login`), porque el inventario de «antes» es la referencia para comparar.

## Paso 2: variables

```powershell
$region = "us-central1"
$env:TF_VAR_alert_email = Read-Host "Correo para alertas"
$planFile = Join-Path $env:TEMP "b6-destroy.tfplan"
```

- **Qué hace:** prepara la región, el correo (obligatorio para Terraform; `destroy` no usa su valor) y la ruta del plan, fuera del repo.
- **Borra algo:** no.

## Paso 3: destruir `infra/`

### 3a. Conteo del estado y plan de destrucción guardado

```powershell
terraform -chdir=infra init
$state = terraform -chdir=infra state list | Where-Object { $_ -notlike "data.*" }
$state.Count
$state | ForEach-Object { ($_ -split '\[')[0] } | Group-Object | Where-Object { $_.Count -gt 1 } | Format-Table Count, Name
terraform -chdir=infra plan -destroy -var "image=unused" -out $planFile
```

| Comando | Qué hace | Borra algo | Esperado |
|---|---|---|---|
| `terraform init` | Conecta con el estado remoto (bucket del bootstrap). | No | `Terraform has been successfully initialized!` |
| `$state = ...` y `$state.Count` | Lista y cuenta los recursos del estado, sin los data sources. | No | **76.** |
| `Group-Object ...` | Muestra los recursos que aparecen más de una vez, es decir, los que tienen `for_each`. | No | Tres filas: 16 `google_project_service.enabled`, 2 `google_cloud_run_v2_job.jobs` y 2 `google_cloud_run_v2_job_iam_member.deployer_jobs`. |
| `plan -destroy ... -out` | Calcula la destrucción y la guarda, sin ejecutarla. `image=unused` alcanza porque no se crea nada. | No | **`Plan: 0 to add, 0 to change, 76 to destroy.`** |

**Si el conteo no da 76, explicar la diferencia antes de seguir.** No alcanza con anotarla:
1. Comparar las filas del `Group-Object` con las tres esperadas. Si un `for_each` tiene otra cantidad (por ejemplo, otra lista de APIs), esa es la diferencia.
2. Si los `for_each` coinciden, comparar `$state` con la tabla de la revisión previa, archivo por archivo: `$state | Sort-Object`.
3. Cada recurso de más o de menos tiene que tener una explicación. Por ejemplo:
   - un recurso que falló al crearse y quedó fuera del estado;
   - un permiso que se restauró con `bq` en lugar de Terraform;
   - un recurso agregado después de esta revisión.
4. Si no se encuentra la explicación: no seguir. Pegar `$state | Sort-Object` y el resumen del plan.

El número del plan tiene que ser igual a `$state.Count`.

**Si el plan se corta con un `429`** (por ejemplo, de Cloud Resource Manager): esperar unos 5 minutos y repetir el plan con `-parallelism=2`, y usar lo mismo en el `apply` de 3c (`terraform -chdir=infra apply -parallelism=2 $planFile`). Fue lo que pasó en el retiro del 2026-12-19.

### 3b. Revisar el plan

```powershell
$destroyed = terraform -chdir=infra show -no-color $planFile | Select-String "will be destroyed"
$destroyed.Count
$destroyed
```

- **Qué hace:** cuenta y lista los recursos que se van a destruir.
- **Borra algo:** no.
- **Esperado:**
  - el mismo número que `$state.Count`;
  - solo recursos del laboratorio: `quotes-*`, `quotes_lab`, `quote-events`, el pool `github-*`, los buckets del proyecto, las APIs y `random_*`.

### 3c. 🛑 PARADA OBLIGATORIA — y PUNTO SIN RETORNO

Antes de seguir, confirmar:
- [ ] `$state.Count`, el resumen del plan y `$destroyed.Count` dan el mismo número, y cualquier diferencia con 76 está explicada (paso 3a).
- [ ] La lista del paso 3b tiene solo recursos del laboratorio.
- [ ] Se decidió qué hacer con los datos (paso 0).

Si algo no se cumple: `Remove-Item $planFile` y pegar la salida. No aplicar.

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
- **Irreversible:** sí. El pool de WIF se puede recuperar durante 30 días, y los objetos de los buckets quedan en borrado recuperable (paso 4c); el resto no.
- **Esperado:** `Destroy complete! Resources: 76 destroyed.` (o el número explicado en 3a). Tarda varios minutos, sobre todo Cloud SQL y la función.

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
  2. En general alcanza con volver a correr 3a, 3b y 3c (con su parada): el plan nuevo solo incluirá lo que quedó.
  3. No borrar nada a mano antes de mirar el error.
- **Un repositorio de Artifact Registry no se borra por tener imágenes:** pegar el error. La salida sería `gcloud artifacts repositories delete <repo> --location $region --project python-gcp-ai-lab`, pero no la corras sin revisarlo antes.

## Paso 4: lo que Terraform no borra

### 4a. Buckets administrados por Google: listado y comprobaciones (solo lectura)

La API de Cloud Functions crea `gcf-v2-sources-<número de proyecto>-us-central1` en el primer despliegue, y Terraform no lo gestiona (incidente de 5.2). La documentación leída no dice que se borre con la función. Puede haber también un `gcf-v2-uploads-*` o un `gcf-sources-*`.

```powershell
$projectNumber = gcloud projects describe python-gcp-ai-lab --format="value(projectNumber)"
gcloud storage buckets list --project python-gcp-ai-lab --format="table(name,location,labels)"
gcloud storage buckets list --project python-gcp-ai-lab --format="value(name)" | Where-Object { $_ -match "^(gcf-v2-sources|gcf-v2-uploads|gcf-sources)-" } | ForEach-Object { "{0}  número del proyecto en el nombre: {1}" -f $_, ($_ -like "*-$projectNumber-*") }
```

| Comando | Qué hace | Borra algo | Esperado |
|---|---|---|---|
| `$projectNumber = ...` | Guarda el número de este proyecto, sin mostrarlo. | No | Nada. |
| `buckets list ... table(...)` | Lista **todos** los buckets del proyecto, con sus etiquetas. | No | El bucket del estado (`python-gcp-ai-lab-tfstate`, se borra en el paso 6) y los `gcf-*`. Ningún otro. |
| `buckets list ... value(name) \| ...` | Muestra solo los buckets `gcf-*` y comprueba si el nombre contiene el número de este proyecto. | No | Normalmente una línea: `gcf-v2-sources-<número>-us-central1  número del proyecto en el nombre: True`. |

**Contenido de cada bucket `gcf-*`** (escribir el nombre exacto que mostró el listado):

```powershell
gcloud storage ls --recursive "gs://<nombre-exacto>" --project python-gcp-ai-lab
```

- **Qué hace:** lista todos los objetos del bucket.
- **Borra algo:** no.
- **Esperado:** solo rutas que empiezan con `gs://<nombre-exacto>/quote-events/` (el código de la función).

**Para pasar al paso 4b, las tres comprobaciones tienen que dar bien:**
- el bucket aparece en el listado de `--project python-gcp-ai-lab`, un proyecto exclusivo del laboratorio;
- el número dentro del nombre es el de este proyecto (`True`);
- el contenido es solo de `quote-events/`.

Si un bucket da `False`, tiene objetos fuera de `quote-events/` o no lo reconoces: **no se borra.** Pegar el listado.

### 4b. 🛑 PARADA OBLIGATORIA — borrar los buckets aprobados

Antes de seguir, anotar el nombre exacto de cada bucket que pasó las tres comprobaciones del paso 4a. Solo esos se borran, de a uno, **escribiendo el nombre a mano** (sin variables ni bucles):

```powershell
gcloud storage rm --recursive "gs://<nombre-exacto-aprobado>" --project python-gcp-ai-lab
```

- **Qué hace:** borra el bucket con todos sus objetos. La referencia de `gcloud storage rm` dice que con un bucket como ruta "the bucket is also deleted", y que `--recursive` implica `--all-versions`.
- **Qué borra:** ese bucket y los zips de la función. Quedan en borrado recuperable (paso 4c).
- **Irreversible:** en la práctica sí. Hay recuperación durante la retención del borrado recuperable, pero no se va a usar.
- **Esperado:** líneas `Removing gs://<nombre-exacto-aprobado>/quote-events/...` y, al final, `Removing gs://<nombre-exacto-aprobado>/...`.

Repetir el comando por cada bucket aprobado. Comprobar:

```powershell
gcloud storage buckets list --project python-gcp-ai-lab --format="value(name)"
```

- **Esperado:** solo `python-gcp-ai-lab-tfstate`.

### 4c. Borrado recuperable (soft delete), retención y versionado (solo lectura)

Según la documentación de Cloud Storage:
- El borrado recuperable está activo por defecto, con 7 días de retención: "Soft delete is enabled by default for all buckets that support it, with a default retention duration of 7 days".
- Un bucket u objeto borrado "transitions to a soft-deleted state" en lugar de desaparecer.
- Los objetos en ese estado se cobran: "Soft-deleted objects continue to accrue storage charges until their retention period expires".

**Política del bucket del estado** (todavía existe; correr antes del paso 6):

```powershell
gcloud storage buckets describe gs://python-gcp-ai-lab-tfstate --project python-gcp-ai-lab --format="default(soft_delete_policy)"
gcloud storage buckets describe gs://python-gcp-ai-lab-tfstate --project python-gcp-ai-lab --format=json | Select-String -Pattern "versioning|softDelete|retention|lifecycle" -Context 0,3
```

| Comando | Qué hace | Esperado |
|---|---|---|
| `describe ... default(soft_delete_policy)` | Muestra la política de borrado recuperable. Es el comando que da la documentación. | Una retención de `604800` segundos (7 días), salvo que el proyecto tenga otro valor por defecto. |
| `describe ... json \| Select-String ...` | Busca en la descripción completa el versionado, el borrado recuperable, la retención y el ciclo de vida. Los nombres exactos de esos campos en la salida de `gcloud` no los pude verificar; por eso se buscan por palabra. | El versionado activado (`terraform` lo configura así); una regla de ciclo de vida que conserva 5 versiones viejas; ninguna política de retención (bloqueo) que impida borrar. |

**Buckets ya borrados en 4b y en 3c** (solo lectura):

```powershell
gcloud storage ls --buckets --soft-deleted --full --project python-gcp-ai-lab
```

- **Qué hace:** lista los buckets en borrado recuperable (comando de la documentación de buckets borrados).
- **Esperado:** `…-eval-results`, `…-function-sources` y los `gcf-*` borrados, cada uno con su fecha de borrado definitivo.

**Qué queda después y cuánto cuesta:**
- Durante unos 7 días quedan los buckets borrados en borrado recuperable, con sus objetos: zips de la función, resultados de evaluación y versiones del estado. Todo suma unos pocos KB o MB.
- Se cobra almacenamiento por ese tamaño mientras dure la retención: centavos de centavo. Después se borran solos, sin hacer nada.
- No se recomienda acortar ni desactivar la retención para ahorrar ese monto; se deja vencer.
- Si se cerrara el proyecto (ver la alternativa), la documentación dice que los buckets se conservan "the soft delete retention duration or the Google Cloud project recovery window, whichever time period is shorter".

**Si hubiera una política de retención (bloqueo)** en el bucket del estado: el paso 6 fallaría. Pegar la salida antes de seguir.

### 4d. Otros restos locales (opcional)

- **Credencial de Docker para Artifact Registry** (local, no cobra): en `%USERPROFILE%\.docker\config.json`, quitar la entrada `us-central1-docker.pkg.dev` de `credHelpers`.
- **Datos locales:** `data/batch/` (CSV de 5.1), `infra/.build/` (zip de la función) e `infra/.terraform/` (caché de providers). Están en `.gitignore` y se pueden borrar.

### 4e. GitHub (opcional)

Los secrets `GCP_WIF_PROVIDER` y `GCP_DEPLOY_SA` apuntan a recursos que ya no existen. No dan acceso a nada, pero se pueden borrar en Settings → Secrets and variables → Actions. Si se recrea la infraestructura, el pool tendrá otro sufijo y habrá que cargarlos de nuevo.

## Paso 5: comprobar que `infra/` quedó vacío

Desde Git Bash:

```bash
bash scripts/inventario.sh > "$TEMP/inventario-medio.txt"; echo "código: $?"
cat "$TEMP/inventario-medio.txt"
```

- **Esperado:**
  - `código: 0`, sin ninguna `CONSULTA FALLIDA`;
  - solo el bucket del estado;
  - todo lo demás en `(sin recursos)` o con la API deshabilitada: Cloud Run, Cloud SQL (también backups), funciones, tópicos, suscripciones, disparadores, jobs de Scheduler, datasets, repositorios, secretos, pools de WIF e IP reservadas.
- **Pools de WIF:** si el pool borrado aparece con estado `DELETED`, es el borrado reversible de 30 días: está bien.
- **Si hay una `CONSULTA FALLIDA`:** no se puede afirmar que esa sección esté vacía. Resolver el error y repetir el inventario.
- **Si queda algo:** no seguir con el paso 6. Pegar la sección correspondiente, porque el estado de Terraform todavía existe y puede servir para limpiarlo.

## Paso 6: destruir el bootstrap (bucket del estado)

Es **el último recurso de Terraform que se borra**: guarda el estado de `infra/`, que tiene que estar vacío antes (paso 5). Su propio estado es **local** (`infra/bootstrap/terraform.tfstate`, fuera de Git).

### 6a. Plan (solo lectura)

```powershell
$bootPlan = Join-Path $env:TEMP "b6-bootstrap-destroy.tfplan"
terraform -chdir=infra/bootstrap plan -destroy -out $bootPlan
```

- **Qué hace:** calcula la destrucción del bucket del estado y la guarda, sin ejecutarla.
- **Borra algo:** no.
- **Esperado:** `google_storage_bucket.tfstate will be destroyed` y **`Plan: 0 to add, 0 to change, 1 to destroy.`**

### 6b. 🛑 PARADA OBLIGATORIA — aplicar

Antes de seguir, confirmar:
- [ ] El inventario del paso 5 dio `código: 0` y solo muestra el bucket del estado.
- [ ] `terraform -chdir=infra state list` dio 0 recursos (paso 3c).
- [ ] El plan del paso 6a dice `1 to destroy`, y ese recurso es `google_storage_bucket.tfstate`.
- [ ] El paso 4c no mostró ninguna política de retención (bloqueo) en el bucket del estado.

Si algo no se cumple: `Remove-Item $bootPlan` y pegar la salida. No aplicar.

```powershell
terraform -chdir=infra/bootstrap apply $bootPlan
Remove-Item $bootPlan
```

- **Qué hace:** borra el bucket del estado con todas las versiones del estado de `infra/` (`force_destroy = true`).
- **Qué borra:** el estado y su historial. Quedan en borrado recuperable durante la retención (paso 4c).
- **Irreversible:** sí. Sin este estado, una infraestructura que hubiera quedado viva ya no se puede destruir con Terraform; por eso los pasos 5 y 6b van antes.
- **Esperado:** `Destroy complete! Resources: 1 destroyed.`

**Después:** `infra/bootstrap/terraform.tfstate` y su `.backup` quedan locales y describen un bucket que ya no existe. Se pueden borrar.

## Paso 7: inventario de «después»

Desde Git Bash:

```bash
bash scripts/inventario.sh > "$TEMP/inventario-despues.txt"; echo "código: $?"
cat "$TEMP/inventario-despues.txt"
```

**Esperado:** `código: 0` y todas las secciones en `(sin recursos)` o con la API deshabilitada. Lo único que queda es lo que no cobra y se decidió dejar:
- las APIs habilitadas (`disable_on_destroy = false`);
- las cuentas y agentes de servicio que Google crea solos (por ejemplo, la cuenta por defecto de Compute Engine);
- los logs ya ingeridos, que se conservan con su retención;
- los buckets en borrado recuperable, que no aparecen en el listado normal y vencen solos (paso 4c).

Una `CONSULTA FALLIDA` en este inventario significa que esa sección **no está verificada**, no que esté vacía.

**Para la evidencia:** el inventario puede incluir el número de proyecto. Si se publica, reemplazarlo por `<PROJECT_NUMBER>`.

## Paso 8: facturación

En la consola: Facturación → Informes, filtrando por el proyecto `python-gcp-ai-lab` y agrupando por servicio y por día.

- **El día del retiro puede mostrar costo:** incluye el consumo de las horas previas al `destroy`, por ejemplo Cloud SQL hasta que se borró. Es esperado.
- **Lo que se verifica son los días completos posteriores al retiro,** desde el primer día entero después del `destroy`. En esos días no tiene que aparecer **ningún costo nuevo de ningún servicio**: ni Cloud SQL (≈ US$0,55 por día mientras existía), ni Cloud Run, ni Artifact Registry, ni Cloud Scheduler.
- **Lo único aceptable** es un monto ínfimo de Cloud Storage por los objetos en borrado recuperable, durante unos 7 días (paso 4c).
- **Demora:** el costo de un día puede tardar en aparecer. Según la documentación de informes suele estar en un día, aunque puede tardar más de 24 h (no pude verificar la frase exacta). Revisar al menos los dos primeros días completos posteriores, mirando cada uno cuando ya pasaron 24 h desde que terminó.
- **Si un servicio muestra costo en un día completo posterior:** correr el inventario y revisar ese servicio.

## Paso 9: credenciales locales — no recomendado

**No revocar.** Usas `gcloud` y ADC en otro proyecto, y la revocación es global en este equipo, no por proyecto. Como referencia:
- `gcloud auth revoke` revoca en el servidor el token de tu cuenta de usuario y lo borra del equipo;
- `gcloud auth application-default revoke` borra las ADC locales.

Los dos dejarían sin credenciales al otro proyecto. El retiro de este laboratorio no necesita ninguno.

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
