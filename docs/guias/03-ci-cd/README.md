<!-- docs/guias/03-ci-cd/README.md -->
# Configurar y verificar CI/CD y observabilidad

Registros originales: [4.1](../../etapas/4.1.md) (logs y alerta), [4.2](../../etapas/4.2.md) (CI y ruleset) y [4.3](../../etapas/4.3.md) (CD con WIF). Decisión: [ND-005](../../design/005-ci-cd-and-wif.md).

## Proteger `main`

En GitHub, Settings → Rules → Rulesets, el ruleset `proteger-main`.

**Configuración observada** (registrada en B4):
- activo sobre `main`, sin bypass;
- restricción de borrado de la rama habilitada;
- bloqueo de force push habilitado;
- exige PR y los cuatro checks del CI: ruff y mypy, pytest, gitleaks y docker build sin push;
- merge commit y sin aprobaciones obligatorias, porque el laboratorio tiene un solo autor.

**Comportamiento probado:**
- un PR con un test que fallaba a propósito quedó bloqueado por los checks requeridos ([4.2](../../etapas/4.2.md));
- los merges a `main` se hicieron por PR, con los ocho checks en verde.

La restricción de borrado y el bloqueo de force push **no se probaron**: solo se observó que estaban habilitados.

![Ruleset de GitHub, Require status checks to pass, con los checks requeridos ruff y mypy, pytest (unitarios e integración), gitleaks y docker build (sin push), de GitHub Actions](imagenes/01-checks.webp)

*Checks requeridos del ruleset, mientras se agregaba «docker build (sin push)».* En la captura no está marcada «Do not require status checks on creation». Según [4.2](../../etapas/4.2.md), esa opción se marcó solo para poder crear `main`; los PR y las actualizaciones de `main` siguen exigiendo los checks.

## Autenticación y despliegue

- **Secrets de Actions:** `GCP_WIF_PROVIDER` y `GCP_DEPLOY_SA`, con las salidas de Terraform `workload_identity_provider` y `deployer_service_account`. Workload Identity Federation (WIF) cambia la identidad de GitHub por credenciales temporales de Google, sin claves. No publicar los valores.
- **PR `develop` → `main`:** ocho checks (los cuatro del CI, por `push` y por `pull_request`). Se fusiona con merge commit.
- **Despliegue manual:** Actions → deploy → Run workflow sobre `main`.
- **Despliegue automático:** solo con la variable `DEPLOY_ENABLED=true`. Se eliminó al terminar la prueba de 4.3, así que un push a `main` no despliega.

![PR #1 de GitHub, B4: CI/CD, Workload Identity Federation y observabilidad, develop hacia main, 12 commits, 8 checks y 43 archivos, en estado Ready to merge](imagenes/02-pr-ci.webp)

El workflow `deploy`:
1. se autentica con WIF;
2. construye y publica la imagen;
3. actualiza la imagen de los Jobs;
4. ejecuta la migración;
5. despliega `quotes-api`;
6. prueba `/health` y una cotización.

El PR de la prueba del ruleset, bloqueado por el test que fallaba a propósito, se cerró sin integrar el fallo.

![Consola de Cloud Run, Overview del proyecto Python GCP AI Lab: el servicio quotes-api y los Jobs quotes-ingest y quotes-migrate en us-central1, con el gráfico de escalado de 7 días](imagenes/03-cloud-run.webp)

*Vista histórica de Cloud Run, anterior a la etapa 5.4: el servicio `quotes-api` y los Jobs `quotes-ingest` y `quotes-migrate` (`quotes-reconcile` todavía no existía).*

### Trazabilidad

- La etiqueta de la imagen es el SHA del commit.
- El digest del índice OCI puede ser distinto del digest de la imagen que ejecuta Cloud Run. En [4.3](../../etapas/4.3.md) se comprobó que el manifiesto `linux/amd64` del índice era la imagen de la revisión activa.
- Hay que verificar la revisión activa y su tráfico, no solo el nombre de la etiqueta.

## Observabilidad

En Cloud Run → servicio → Observability → Logs se ven:
- las respuestas HTTP 200 y su latencia;
- los logs JSON con `request_id`;
- un acceso sin autenticación, que dio 403.

![Detalle de la métrica basada en logs projects/python-gcp-ai-lab/metrics/quotes-api-5xx: tipo Counter, descripción 5xx responses of quotes-api (incluye 503 llm_unavailable), filtro sobre resource.type cloud_run_revision](imagenes/04-metrica.webp)

La política de alerta suma la métrica en ventanas de 5 minutos y alerta si supera 0 ([monitoring.tf](../../../infra/monitoring.tf)). Se verificó la configuración, no una alerta disparada ni la entrega del correo.

Después de cada merge, sincronizar `develop`:

```
git fetch origin
git merge --ff-only origin/main
git push origin develop
```
