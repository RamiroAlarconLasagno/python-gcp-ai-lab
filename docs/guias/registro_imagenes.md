<!-- docs/guias/registro_imagenes.md -->
# Registro de imágenes

Las capturas las aportó Ramiro; el diagrama se generó para estas guías. Las 12 imágenes se revisaron a resolución completa el 2026-12-19 en busca de tokens, correos, números de proyecto, IDs sensibles, rutas locales y datos personales. Sus metadatos solo tienen un perfil de color (sin EXIF ni XMP).

| Archivo | Contenido | Origen | Revisión de privacidad | Uso |
|---|---|---|---|---|
| [01-arquitectura/imagenes/arquitectura.svg](01-arquitectura/imagenes/arquitectura.svg) | Arquitectura lógica: API, Cloud SQL, Gemini, eventos y reconciliación. | Diagrama generado | Sin datos sensibles | Guía 01 |
| [02-api-ia/imagenes/01-swagger.webp](02-api-ia/imagenes/01-swagger.webp) | Swagger con los cinco endpoints y los esquemas. | Captura, local | Sin datos sensibles | Guía 02 y README principal |
| [02-api-ia/imagenes/02-cotizacion.webp](02-api-ia/imagenes/02-cotizacion.webp) | Cotización estándar local: HTTP 200, 12800.00 ARS, peso facturable 3 kg, 4 días. | Captura, local | Un `id` de cotización ficticia; nada sensible | Guía 02 |
| [02-api-ia/imagenes/03-rag-vigencia.webp](02-api-ia/imagenes/03-rag-vigencia.webp) | `/ask` sobre la vigencia de 48 horas, con fuente, modelo y versión del prompt. | Captura, Cloud Run por proxy | Cabeceras `x-cloud-trace-context` y `x-request-id` de un servicio ya retirado: no dan acceso a nada | Guía 02 |
| [02-api-ia/imagenes/04-agente.webp](02-api-ia/imagenes/04-agente.webp) | Precio impuesto: el agente usa `get_quote` y responde 12800.00 ARS en lugar de 100 pesos. | Captura, Cloud Run por proxy | Igual que la anterior | Guía 02 y README principal |
| [03-ci-cd/imagenes/01-checks.webp](03-ci-cd/imagenes/01-checks.webp) | Checks requeridos del ruleset, mientras se agregaba docker build. | Captura, GitHub | Sin datos sensibles | Guía 03 |
| [03-ci-cd/imagenes/02-pr-ci.webp](03-ci-cd/imagenes/02-pr-ci.webp) | PR #1 de B4 listo para fusionar, con 8 checks. | Captura, GitHub | Usuario y avatar públicos de GitHub | Guía 03 |
| [03-ci-cd/imagenes/03-cloud-run.webp](03-ci-cd/imagenes/03-cloud-run.webp) | Cloud Run antes de la 5.4: servicio y Jobs `quotes-ingest` y `quotes-migrate`. | Captura, consola de GCP | **Redactada:** se tapó la foto de perfil de la cuenta de Google (esquina superior derecha) con el color de la barra. Se ve el nombre visible del proyecto, que no es sensible. | Guía 03 |
| [03-ci-cd/imagenes/04-metrica.webp](03-ci-cd/imagenes/04-metrica.webp) | Métrica de logs `quotes-api-5xx`: contador de respuestas >= 500. | Captura, consola de GCP | Ruta `projects/python-gcp-ai-lab/...` con el ID del proyecto (público), no el número | Guía 03 |
| [05-retiro/imagenes/01-pr-final.webp](05-retiro/imagenes/01-pr-final.webp) | PR #6 listo para fusionar, con los ocho checks requeridos en verde. | Captura, GitHub | Usuario y avatar públicos de GitHub | Guía 05 y README principal |
| [05-retiro/imagenes/02-ci-final.webp](05-retiro/imagenes/02-ci-final.webp) | CI de `develop` en `8b38f06`, verde en 32 s, gitleaks sin hallazgos. | Captura, GitHub | Usuario y avatar públicos de GitHub | Guía 05 |
| [05-retiro/imagenes/03-deploy-omitido.webp](05-retiro/imagenes/03-deploy-omitido.webp) | Deploy #8 del push a `main` (`8b38f06`), omitido en 1 s. | Captura, GitHub | Usuario y avatar públicos de GitHub | Guía 05 |

Faltan capturas de B1/B2, de la evaluación de B3 y de BigQuery (B5); no se reconstruyeron.
