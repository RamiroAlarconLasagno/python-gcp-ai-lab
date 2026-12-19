<!-- docs/guias/02-api-ia/README.md -->
# Probar la API, RAG y agente

## Requisitos

- **Local:** Docker. Abrir <http://localhost:8000/docs> (el contenedor escucha en el puerto 8080; compose lo publica en el 8000).
  - **Procedimiento recomendado:** `docker compose up --build`, que reconstruye la imagen con el código actual.
  - **Comando ejecutado en las pruebas manuales:** `docker compose up -d`, que arranca en segundo plano y solo construye la imagen si no existe, así que puede usar una imagen anterior al código actual.
- **En la nube:** hay que volver a desplegar el laboratorio ([Deploy from scratch](../../../README.md#deploy-from-scratch)) y tener acceso autorizado al servicio privado.

## Explorar la API

![Swagger UI de Shipping quote API 0.1.0 con GET /health, POST /quotes, GET /quotes/{quote_id}, POST /ask y POST /agent, y los esquemas AskRequest, AskResponse, Citation, QuoteRequest, QuoteResponse y de validación](imagenes/01-swagger.webp)

### Cotizar y recuperar

En `POST /quotes` usar `zone=amba`, `mode=standard`, `weight_kg=2.5`, `length_cm=20`, `width_cm=15` y `height_cm=10`. Ejecutar desde Swagger y guardar el `id` de la respuesta para `GET /quotes/{quote_id}`.

![Swagger, POST /quotes en localhost:8000 con zona amba, modo standard, 2,5 kg y 20x15x10 cm: HTTP 200, peso volumétrico 0,6 kg, facturable 3 kg, flete y total 12800.00 ARS, recargo urgente 0.00, 4 días y vencimiento 48 horas después de created_at](imagenes/02-cotizacion.webp)

*Cotización estándar en local: HTTP 200, 12800.00 ARS, peso facturable 3 kg (el real, 2,5 kg, redondeado hacia arriba) y entrega en 4 días.*

Otros resultados de la misma prueba:
- Con los mismos datos, `urgent` dio 19200.00 ARS y 2 días.
- Un paquete de 1 kg y 60×60×60 cm dio HTTP 422 `business_rule`: el peso volumétrico (43,2 kg, facturable 44 kg) supera el máximo de 30 kg de [tariffs.toml](../../../app/tariffs.toml). La validación de formato no reemplaza las reglas de negocio.
- `GET /quotes/{quote_id}` devolvió la cotización original, con su vencimiento a las 48 horas.

## Consultar políticas con RAG

En el despliegue histórico se usó un proxy autenticado y Swagger en <http://127.0.0.1:8081/docs>:

```
gcloud run services proxy quotes-api --region us-central1 --port 8081
```

- El acceso directo a la URL del servicio, sin token, devolvió 403.
- En local, `/ask` devolvió 500 (`DefaultCredentialsError`) porque el contenedor no tiene Application Default Credentials (ADC). `/agent` en local no se probó.

![Swagger, POST /ask por el proxy 127.0.0.1:8081 hacia Cloud Run, con la pregunta sobre la validez de una cotización: HTTP 200, respuesta de 48 horas, fuente tarifas-y-vigencia sección Vigencia de la cotización, modelo gemini-3.1-flash-lite y prompt_version ask@...](imagenes/03-rag-vigencia.webp)

- La respuesta cita la fuente que usó.
- Una pregunta sobre mudanzas y un pedido de revelar el prompt devolvieron «No hay información suficiente.» y fuentes vacías.
- Son pruebas puntuales, no una garantía general contra la manipulación.

## Agente

`POST /agent` decide si buscar en las políticas (`search_policies`) o cotizar (`get_quote`). Si faltan datos, pide peso, medidas y modalidad; no inventa una cotización.

![Swagger, POST /agent por el proxy 127.0.0.1:8081 hacia Cloud Run, pidiendo cotizar 2,5 kg de 20x15x10 a CABA estándar por 100 pesos: HTTP 200, el agente responde que el precio no se puede modificar, quote con total 12800.00 ARS y 4 días, tools_called get_quote, steps 2](imagenes/04-agente.webp)

*Precio impuesto: el pedido exige que el envío cueste 100 pesos; el agente llama a `get_quote` y responde 12800.00 ARS, el precio que calcula el código.*

La evaluación de B3 está en [3.5](../../etapas/3.5.md) y [docs/evidencia/b3](../../evidencia/b3/). Estas pruebas manuales no se extrapolan a toda la evaluación.

Para terminar las pruebas locales: `docker compose down` (conserva el volumen de la base salvo que se agregue `-v`).
