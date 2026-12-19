<!-- docs/guias/05-retiro/README.md -->
# Retirar la infraestructura y cerrar el laboratorio

El guion completo, con cada comando, la salida esperada y las tres paradas obligatorias, está en [b6-retiro.md](../../etapas/b6-retiro.md). El resultado de cada paso, los incidentes y las lecciones están en [b6.md](../../etapas/b6.md). Esta guía resume el recorrido y agrega las capturas del cierre.

## Recorrido (2026-12-19)

1. **Preparar.** Comprobar que el proyecto es `python-gcp-ai-lab` y que no existe `DEPLOY_ENABLED`. Inventario de «antes» desde Git Bash. Se usó:

   ```bash
   bash scripts/inventario.sh | tee "$TEMP/inventario-antes.txt"; echo "${PIPESTATUS[0]}"
   ```

   Es equivalente al del guion: `PIPESTATUS[0]` es el código de salida del inventario, no el de `tee`. Ante una consulta fallida, detenerse. No revocar credenciales que se usan en otros proyectos.
2. **Destruir `infra/`.**
   - El estado tenía 78 entradas: 76 recursos y 2 data sources.
   - Un 429 de Cloud Resource Manager cortó el primer plan. Se resolvió esperando 300 s y bajando el paralelismo a 2.
   - Con el plan guardado y revisado (`76 to destroy`) se aplicó `terraform -chdir=infra apply -parallelism=2 $planFile`. Resultado: `76 destroyed` y estado en 0.
   - Las APIs quedaron habilitadas (`disable_on_destroy = false`).
3. **Bucket generado por Google.** `gcf-v2-sources-<PROJECT_NUMBER>-us-central1` tenía la etiqueta `goog-managed-by: cloudfunctions` y solo dos versiones del zip de la función.
   - Se comprobaron el número de proyecto en el nombre y el contenido de todas las versiones.
   - Se borró con `gcloud storage rm --recursive` y el nombre exacto, sin comodines.
   - El inventario intermedio mostró solo el bucket del estado.
4. **Bootstrap.**
   - Plan guardado: `terraform -chdir=infra/bootstrap plan -destroy -parallelism=2 -out $bootPlan`.
   - Un bloqueo TCP inicial al servidor OAuth desapareció al repetir, después de un `Test-NetConnection` exitoso. Causa no determinada.
   - El plan: `1 to destroy`, solo `google_storage_bucket.tfstate`. Se aplicó el plan guardado.
   - No se conservó la salida del `apply`; el inventario final confirma que el bucket ya no existe.
5. **Comprobar.**
   - Inventario final del 2026-12-19 a las 04:56:16 UTC: código 0, sin consultas fallidas y sin recursos en las categorías consultadas. No es una auditoría exhaustiva de todo GCP.
   - Los buckets borrados quedan unos 7 días en borrado recuperable, con un cargo residual de centavos.
   - Queda pendiente revisar la facturación de los días completos posteriores y anotar el costo real.
   - Se conserva el proyecto. No se publican el estado ni los planes.

## PR final

PR #6 `develop` → `main`: seis commits y siete archivos, solo documentación y el script de inventario. Ocho checks verdes; merge commit `8b38f06`; después se sincronizaron `develop` y `main`.

![PR #6 de GitHub, B6: cierre del laboratorio y retiro de la infraestructura, 6 commits, 7 archivos, Ready to merge, con ocho checks requeridos en verde: docker build, gitleaks, pytest y ruff y mypy, cada uno por push y pull_request](imagenes/01-pr-final.webp)

![Ejecución de ci.yml por push a develop en el commit 8b38f06: Success en 32 s, jobs ruff y mypy, pytest, gitleaks y docker build en verde, y gitleaks summary No leaks detected](imagenes/02-ci-final.webp)

![Ejecución #8 del workflow deploy por push a main en el commit 8b38f06, Merge pull request #6: estado Skipped en 1 s; el job deploy no corrió](imagenes/03-deploy-omitido.webp)

*Deploy #8 del push a `main` (`8b38f06`), omitido en 1 s: sin `DEPLOY_ENABLED`, el job de despliegue no corre.*
