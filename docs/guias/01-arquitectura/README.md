<!-- docs/guias/01-arquitectura/README.md -->
# Comprender la arquitectura del laboratorio

## Objetivo

Una API de cotización de envíos con persistencia, un asistente sobre políticas (RAG), un agente y procesamiento analítico. La infraestructura se retiró el 2026-12-19; las imágenes son evidencia histórica, no servicios disponibles.

![Diagrama: el cliente llama a Cloud Run (FastAPI), que usa Cloud SQL y Gemini en Vertex AI y publica en Pub/Sub; una función de 2.ª generación escribe en BigQuery; Cloud Scheduler lanza el Job de reconciliación, que republica los faltantes por Pub/Sub](imagenes/arquitectura.svg)

- El cliente llama a la API FastAPI en Cloud Run.
- Cloud SQL (PostgreSQL con pgvector) guarda las cotizaciones y los fragmentos de las políticas.
- Gemini en Vertex AI genera las respuestas y los embeddings de RAG.
- Pub/Sub desacopla la escritura analítica: una función de 2.ª generación escribe cada evento en BigQuery.
- Un Job diario, lanzado por Cloud Scheduler, compara los ids de Cloud SQL y BigQuery y republica los faltantes.

El diagrama omite IAM, Artifact Registry, CI/CD y Workload Identity Federation para facilitar la lectura. La versión completa es el diagrama de [Architecture](../../../README.md#architecture) del README principal.

## Preparar y desplegar

Seguir [Deploy from scratch](../../../README.md#deploy-from-scratch) en el README: versiones, variables, bootstrap y Terraform.
- El bootstrap crea el bucket del estado; `infra/` gestiona los recursos de la aplicación.
- La imagen Docker se publica en Artifact Registry y Cloud Run ejecuta el contenedor.
- Cada carga de trabajo usa su propia cuenta de servicio con permisos acotados; no hay claves en el repositorio.
- No ejecutar `apply` sin revisar el plan.

## Comprobar

El servicio responde a `/health`, los Jobs terminan bien y la revisión activa de Cloud Run usa la imagen publicada.

No hay capturas suficientes de B1/B2 para documentar sus pantallas paso a paso. Esta guía es un mapa conceptual; los detalles están en [1.4](../../etapas/1.4.md), [1.5](../../etapas/1.5.md) y [3.7](../../etapas/3.7.md), y las decisiones en [ND-002](../../design/002-cloud-sql.md) y [ND-003](../../design/003-terraform.md).
