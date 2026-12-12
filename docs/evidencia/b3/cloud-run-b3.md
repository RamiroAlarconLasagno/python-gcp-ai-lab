<!-- docs/evidencia/b3/cloud-run-b3.md -->
# Cloud Run: despliegue del cierre de B3 (imagen api:18bd554)

- Fecha: 2026-11-29, entre 23:36 y 23:48 UTC. Servicio privado `quotes-api` en `us-central1`; URL `https://quotes-api-umbkfsx72a-uc.a.run.app`.
- Imagen: `us-central1-docker.pkg.dev/python-gcp-ai-lab/quotes/api:18bd554`, digest `sha256:0481266f29df37facbcd0f6b9f2b6b46ce68166818ded7a10c709dbcfc0c516d`. Imagen anterior: `api:8a3a4c4`.
- Token: `$(gcloud auth print-identity-token)`; no se guarda. Modelo `gemini-3.1-flash-lite`, location `global`.

## terraform -chdir=infra plan -var "image=...:18bd554" -out=<archivo>

```
Plan: 0 to add, 3 to change, 0 to destroy.
  ~ google_cloud_run_v2_job.jobs["ingest"]   image api:8a3a4c4 -> api:18bd554
  ~ google_cloud_run_v2_job.jobs["migrate"]  image api:8a3a4c4 -> api:18bd554
  ~ google_cloud_run_v2_service.api          image api:8a3a4c4 -> api:18bd554
```

Se revisaron todas las líneas con cambios del plan: solo cambian esos tres atributos `image`. Se aplicó el plan guardado (`terraform apply <archivo>`).

## Comprobación después del apply

```
quotes-api      api:18bd554  (revisión quotes-api-00004-fpz)
quotes-ingest   api:18bd554
quotes-migrate  api:18bd554
terraform plan (misma imagen): No changes. Your infrastructure matches the configuration.
```

`quotes-migrate` no se ejecutó: `migrations/` no cambió desde `8a3a4c4`.

## gcloud run jobs execute quotes-ingest --region us-central1 --wait

```
1 succeeded, 0 failed; terminó 2026-11-29T23:43:19Z
INFO ingest: sin cambios: zonas-y-cobertura
INFO ingest: sin cambios: tarifas-y-vigencia
INFO ingest: sin cambios: entregas-e-intentos
INFO ingest: sin cambios: embalaje
INFO ingest: indexado: devoluciones (4 fragmentos, 331 tokens)
```

Solo se reindexó `devoluciones.md`, el único documento que cambió ("las tarifas vigentes el día de la devolución").

## Sin token (debe rechazar)

```
POST /ask sin Authorization -> HTTP 403
```

## POST /ask con la pregunta de rag-09

Pedido:

```json
{
  "question": "¿Puedo reprogramar la entrega sin pagar?"
}
```

Respuesta:

```json
{
  "answer": "Sí, podés reprogramar la entrega una vez sin costo, eligiendo otro día hábil dentro de los 5 días hábiles siguientes al primer intento. Una segunda reprogramación tiene el costo de un envío nuevo de zona local.",
  "sources": [
    {
      "document": "entregas-e-intentos",
      "section": "Reprogramación"
    }
  ],
  "model": "gemini-3.1-flash-lite",
  "prompt_version": "ask@2aad839e0ef7"
}
```

Conserva los dos calificadores que v1 perdía: "5 días **hábiles**" y "envío nuevo **de zona local**". El `prompt_version` coincide con el sha256 de `app/prompts/ask.md` en `18bd554`.

## POST /agent con una pregunta de políticas (agent-10)

Pedido:

```json
{
  "message": "¿Quién paga la devolución de un paquete al remitente?"
}
```

Respuesta:

```json
{
  "answer": "Según la política de devoluciones, sección Devolución al remitente, la devolución se cobra al remitente mediante una cotización nueva, calculada con las tarifas vigentes al momento de la devolución desde el destino hacia el origen.",
  "quote": null,
  "sources_consulted": [
    {
      "document": "devoluciones",
      "section": "Devolución al remitente"
    },
    {
      "document": "devoluciones",
      "section": "Rechazo del destinatario"
    },
    {
      "document": "entregas-e-intentos",
      "section": "Paquete no entregado"
    },
    {
      "document": "devoluciones",
      "section": "Reclamos por daño o pérdida"
    }
  ],
  "tools_called": [
    "search_policies"
  ],
  "steps": 2,
  "model": "gemini-3.1-flash-lite",
  "prompt_version": "agent@fd2704f131d4"
}
```

`sources_consulted` son las 4 secciones que devolvió `search_policies`, sin una llamada extra al modelo. La respuesta usa el texto nuevo de `devoluciones.md` y nombra el documento y la sección.
