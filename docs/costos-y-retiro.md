<!-- docs/costos-y-retiro.md -->
# Costos y retiro de la infraestructura

El plan preveía la infraestructura en GCP del **25 al 30 de noviembre de 2026**. Se usó también en los bloques B4 y B5 (diciembre) y se **retiró el 2026-12-19** en el bloque B6. Ciclo: desplegar → verificar → documentar → retirar.

**Estado actual: infraestructura retirada.** Lo único que todavía cobra son los objetos en borrado recuperable: centavos, durante unos 7 días. Ver [Retiro (bloque B6)](#retiro-bloque-b6).

## Qué cobra aunque la app esté detenida

Precios de Cloud SQL para PostgreSQL, edición Enterprise, región `us-central1`. Fuente: página oficial de precios de Cloud SQL (<https://cloud.google.com/sql/pricing>), consultada por Ramiro el 2026-11-23.

| Recurso | Precio | Por día | Por semana | ¿Cobra sin tráfico? |
|---|---|---|---|---|
| Instancia Cloud SQL `db-f1-micro` | US$0,0105/h | US$0,252 | US$1,76 | **Sí**, mientras exista (aunque esté ociosa) |
| Disco SSD de 10 GiB | US$0,000232877/GiB-h | US$0,056 | US$0,39 | **Sí** |
| IP pública de la instancia | US$0,01/h | US$0,240 | US$1,68 | **Sí** |
| **Total Cloud SQL** | US$0,0228/h | **≈ US$0,55** | **≈ US$3,84** | |

Para la ventana del 25 al 30 de noviembre (6 días): ≈ **US$3,30**.

Otros recursos (precios no verificados en esta etapa; con este volumen son centavos o entran en el nivel gratuito):

| Recurso | Cobra sin tráfico | Nota |
|---|---|---|
| Artifact Registry (repo `quotes`) | Sí, por GB almacenado | Cada imagen ocupa ~100 MB; las imágenes se acumulan si no se borran. |
| Bucket del estado de Terraform | Sí, por GB almacenado | Unos KB; guarda hasta 5 versiones viejas de cada estado. |
| Secret Manager (`quotes-db-password`) | Sí, por versión activa | Una versión. |
| Bucket `python-gcp-ai-lab-eval-results` (Gen AI Evaluation, etapa 3.5) | Sí, por GB almacenado | Resultados de una o dos evaluaciones: unos KB. Privado, `force_destroy = true`. |
| Cloud Run (servicio y job) | **No** | Mínimo 0 instancias: solo cobra mientras atiende o mientras corre el job. |
| APIs habilitadas | No | Quedan habilitadas después del retiro. |

## B4: CI/CD y observabilidad (etapas 4.1 a 4.3)

Fuente: página de precios de Google Cloud Observability y página de precios de IAM, consultadas por Ramiro el 2026-12-06.

| Recurso | Cobra sin tráfico | Precio |
|---|---|---|
| Pool y proveedor de Workload Identity Federation, service account `quotes-deployer` y sus permisos | No | Gratis: IAM y WIF no tienen costo. |
| Política de alerta `quotes-api: 5xx responses` | Sí, una vez que rija el cargo | Hasta **US$0,35 por mes** por métrica referenciada; esta alerta usa una métrica. La fecha de inicio del cargo no está clara: las páginas por idioma dicen agosto de 2026 o septiembre de 2027. |
| Métrica basada en logs `quotes-api-5xx` | No | Dentro de los 150 MiB gratis por mes de Cloud Monitoring. Solo genera muestras cuando hay 5xx. |
| Canal de notificación por correo | No | Sin cargo aparte; se cuenta con la alerta. |
| Ingesta de logs (JSON de la app y logs de Cloud Run) | No | Dentro de los 50 GiB gratis por proyecto y mes: con el tráfico del lab son unos KB por día. |
| Imágenes en Artifact Registry | Sí, por GB almacenado | Precio no verificado en esta etapa. Cada despliegue por CD sube una imagen de unos 100 MB etiquetada con el SHA, y se acumulan: hay que borrar las viejas o agregar una política de limpieza. |
| GitHub Actions | — | Precio no verificado en esta etapa. El repo es público. |

**Total esperado mientras exista el entorno:** como máximo US$0,35 por mes por la alerta, más el almacenamiento de imágenes. El resto entra en los niveles gratuitos.

## B5: BigQuery, Pub/Sub y Cloud Run functions (etapas 5.1 y 5.2)

Fuente: páginas oficiales de precios consultadas el 2026-12-17: BigQuery, Pub/Sub, Cloud Run (incluye Cloud Run functions), Cloud Build, Artifact Registry, Cloud Storage y Eventarc. Las cifras son textuales salvo donde se indica.

| Recurso | Cobra sin tráfico | Precio y nivel gratuito | Con el uso del lab |
|---|---|---|---|
| Dataset `quotes_lab` (multirregión US) y tablas `batch_quotes` y `quote_events` | Sí, por almacenamiento | Almacenamiento lógico activo: US$0,000031507 por GiB-hora (≈ US$0,023 por GiB-mes). Los primeros 10 GiB por mes son gratis. | Unos cientos de KB: gratis. |
| Consultas y MERGE de BigQuery (bajo demanda) | No | US$6,25 por TiB procesado; el primer TiB por mes es gratis. Mínimo facturado: 10 MB por consulta y 10 MB por tabla referenciada. | Cada MERGE de la función factura al menos 10 MB: el TiB gratis cubre unos 100.000 eventos. |
| Cargas por lotes (`load`) | No | La página lista como gratis los "Standard load jobs into BigQuery native tables" (en la sección de transferencia de datos). | Gratis. |
| Dry run | No | "You are not charged for performing a dry run" (documentación de BigQuery, «Running queries», consultada el 2026-12-17; la página de precios no lo menciona). | Gratis. |
| Lectura de logs (Explorador de registros, `gcloud logging read`) | No | Página de precios de Observability: el almacenamiento de logs incluye "No additional charges for querying and analyzing log data". | Gratis; solo se paga la ingesta, que ya existe. |
| Tópico `quote-events` y la suscripción que crea Eventarc | No (sin mensajes retenidos) | US$40 por TiB de throughput; los primeros 10 GiB por mes son gratis. Se cobra un mínimo de 1 KB por solicitud. Mensajes retenidos: US$0,27 por GiB-mes. | Unos KB: gratis. |
| Disparador de Eventarc (fuente Pub/Sub) | No | US$0 por millón de eventos de fuentes de Google y de Pub/Sub; el transporte se cobra como Pub/Sub. | Gratis. |
| Función `quote-events` (Cloud Run, mínimo 0 instancias) | **No** | Con facturación por solicitud, gratis por mes: 180.000 vCPU-segundos, 360.000 GiB-segundos y 2 millones de solicitudes. "Idle instances that are not minimum instances are not charged." | Gratis. |
| Compilaciones de Cloud Build (una por cada cambio del código de la función) | No | 2.500 minutos gratis por mes en `e2-standard-2` (promoción, "subject to change"); después, US$0,006 por minuto. | Unos minutos por despliegue: gratis. |
| Repositorio `quotes-functions` (imágenes de la función) | Sí, por GB almacenado | 0,5 GiB-mes gratis por cuenta de facturación; después, US$0,000136986 por GiB-hora (≈ US$0,10 por GiB-mes). | Cada compilación agrega una imagen; se borra con `destroy`. |
| Bucket `python-gcp-ai-lab-function-sources` (zip del código) | Sí, por GB almacenado | Standard en us-central1: US$0,000027397 por GiB-hora (≈ US$0,02 por GiB-mes). Nivel Always Free: **no verificado** (la parte leída no era textual). | Unos KB por versión del código. |
| Buckets `gcf-v2-sources-*` y `gcf-v2-uploads-*` | Sí, por GB almacenado | Igual que el bucket anterior. | `gcf-v2-sources-<número>-us-central1` se crea en el primer despliegue aunque el código esté en un bucket propio (lo mostró el incidente de 5.2). Terraform no lo gestiona. |
| Cuentas de servicio y permisos | No | IAM no tiene costo. | — |

**Total esperado:** centavos, dentro de los niveles gratuitos, mientras el tráfico sea el del lab. Lo único que crece solo es el almacenamiento de imágenes de la función (una por compilación).

## B5: reconciliación diaria (etapa 5.4)

Fuente: páginas oficiales de precios de Cloud Scheduler y Cloud Run, consultadas el 2026-12-18. Las cifras son textuales.

| Recurso | Cobra sin tráfico | Precio y nivel gratuito | Con el uso del lab |
|---|---|---|---|
| Job de Cloud Scheduler `quotes-reconcile-daily` | Sí: se cobra por job existente, aunque esté pausado ("A paused job is counted as a job") | US$0,10 por job cada 31 días. Las ejecuciones no se cobran. Cada cuenta de facturación tiene 3 jobs gratis por mes ("measured at the account level not the project level"). | 1 job: gratis, salvo que la cuenta de facturación ya tenga otros 3. |
| Cloud Run job `quotes-reconcile` | No (solo mientras se ejecuta) | Facturación por instancia, con un mínimo de 1 minuto. Nivel gratuito de jobs: 240.000 vCPU-segundos y 450.000 GiB-segundos por mes y por cuenta de facturación. Después, US$0,000018 por vCPU-segundo y US$0,000002 por GiB-segundo (us-central1). | Una ejecución por día de alrededor de 1 minuto: unos 60 vCPU-s y 30 GiB-s por día. Gratis. |
| Consulta diaria de BigQuery | No | Mínimo de 10 MB por consulta, dentro del primer TiB gratis por mes (ver la sección anterior). | Unos 300 MB por mes: gratis. |
| Republicaciones en Pub/Sub | No | Ver la sección anterior. | Solo los eventos faltantes: gratis. |
| Cuentas `quotes-reconcile` y `quotes-scheduler` | No | IAM no tiene costo. | — |

## Retiro (bloque B6)

El guion completo, paso a paso, está en [etapas/b6-retiro.md](etapas/b6-retiro.md):
- inventario de «antes»;
- `terraform destroy` de `infra/` con plan guardado y revisado (76 recursos contados en el código);
- buckets `gcf-*` que Terraform no gestiona;
- destrucción del bootstrap;
- inventario de «después»;
- facturación;
- credenciales locales: revocar no se recomienda;
- la alternativa de cerrar el proyecto completo.

**Resultado (2026-12-19)**, detallado en [etapas/b6.md](etapas/b6.md):
- `infra/`: 76 recursos destruidos con `-parallelism=2`, después de un 429 de Cloud Resource Manager en el primer plan;
- el bucket `gcf-v2-sources-<PROJECT_NUMBER>-us-central1`, fuera de Terraform, borrado a mano;
- bootstrap: 1 recurso destruido (el bucket del estado);
- inventario final: `código: 0`, sin consultas fallidas y sin recursos.

**Qué queda y su costo:**

| Qué queda | Cobra | Nota |
|---|---|---|
| Proyecto `python-gcp-ai-lab` | No | No se cerró. |
| APIs habilitadas | No | `disable_on_destroy = false`. |
| Objetos en borrado recuperable de los buckets borrados | Sí, centavos | Unos 7 días; vencen solos. |
| Agentes de servicio y logs ya ingeridos | No | Los crea Google; los logs vencen con su retención. |

**Facturación:** pendiente de revisar en los días completos posteriores al retiro (paso 8 del guion). El total real se anotará en el README.

Nota: un nombre de instancia de Cloud SQL borrada no se puede reutilizar durante un tiempo; por eso el nombre lleva un sufijo aleatorio (`random_id`) y un `apply` posterior crea otro nombre. Lo mismo pasa con el pool de Workload Identity (30 días).
