#!/usr/bin/env bash
# scripts/inventario.sh
# Lista los recursos del laboratorio que pueden generar costo. Solo lee; no cambia nada.
# Uso (Git Bash): bash scripts/inventario.sh [PROYECTO] [REGION]
# Todos los comandos llevan --project explícito; no depende del proyecto activo de gcloud.
# Sale con código 1 si alguna consulta falló (una consulta fallida nunca se ve como vacía).
set -u

PROJECT="${1:-python-gcp-ai-lab}"
REGION="${2:-us-central1}"

section() {
  printf '\n== %s ==\n' "$1"
}

# Consultas que fallaron (permisos, autenticación, red...). Una consulta fallida nunca
# se muestra como vacía: se informa con su código de salida y el script termina con 1.
FAILURES=0

# Corre un comando de listado (a gcloud le agrega --quiet). Distingue tres casos:
#   falló     -> "CONSULTA FALLIDA (código N)", el comando y su salida de error;
#   vacío     -> "(sin recursos)" (gcloud solo dice "Listed 0 items." en stderr);
#   con datos -> la salida tal cual.
run() {
  local out status
  if [ "$1" = "gcloud" ]; then
    out="$("$@" --quiet 2>&1)"
  else
    out="$("$@" 2>&1)"
  fi
  status=$?
  if [ "$status" -ne 0 ]; then
    FAILURES=$((FAILURES + 1))
    printf 'CONSULTA FALLIDA (código %s): %s\n%s\n' "$status" "$*" "$out"
    return 1
  fi
  out="$(grep -v '^Listed 0 items\.$' <<<"$out")"
  if [ -z "${out//[[:space:]]/}" ]; then
    echo "(sin recursos)"
  else
    printf '%s\n' "$out"
  fi
}

# APIs habilitadas, consultadas una sola vez. Si la consulta falla, no se puede saber
# nada del proyecto: se muestra el error y se termina.
ENABLED_APIS="$(gcloud services list --enabled --project "$PROJECT" --format="value(config.name)" --quiet 2>&1)"
status=$?
if [ "$status" -ne 0 ] || [ -z "$ENABLED_APIS" ]; then
  echo "CONSULTA FALLIDA (código ${status}): gcloud services list --enabled --project ${PROJECT}" >&2
  echo "$ENABLED_APIS" >&2
  exit 1
fi

# Si una API está apagada, no puede haber recursos de ese tipo: se informa y se salta.
api_on() {
  if grep -qx "$1" <<<"$ENABLED_APIS"; then
    return 0
  fi
  echo "(API $1 deshabilitada: no hay recursos de este tipo)"
  return 1
}

echo "Inventario del proyecto ${PROJECT} ($(date -u +%Y-%m-%dT%H:%M:%SZ))"

section "Cloud Run: servicios"
api_on run.googleapis.com && run gcloud run services list --project "$PROJECT" \
  --format="table(metadata.name,region,status.url,metadata.labels.lab)"

section "Cloud Run: jobs"
api_on run.googleapis.com && run gcloud run jobs list --project "$PROJECT" \
  --format="table(metadata.name,region,metadata.labels.lab)"

section "Cloud SQL: instancias (cobran aunque no haya tráfico)"
api_on sqladmin.googleapis.com && run gcloud sql instances list --project "$PROJECT" \
  --format="table(name,databaseVersion,region,settings.tier,state,settings.userLabels.lab)"

section "Cloud SQL: backups"
if api_on sqladmin.googleapis.com; then
  instances="$(gcloud sql instances list --project "$PROJECT" --format="value(name)" --quiet 2>&1)"
  status=$?
  [ "$status" -eq 0 ] && instances="$(grep -v '^Listed 0 items\.$' <<<"$instances")"
  if [ "$status" -ne 0 ]; then
    FAILURES=$((FAILURES + 1))
    printf 'CONSULTA FALLIDA (código %s): gcloud sql instances list\n%s\n' "$status" "$instances"
  elif [ -z "$instances" ]; then
    echo "(sin instancias: no puede haber backups)"
  else
    for instance in $instances; do
      echo "-- ${instance}"
      run gcloud sql backups list --instance "$instance" --project "$PROJECT" \
        --format="table(id,windowStartTime,type,status)"
    done
  fi
fi

section "GKE: clusters"
api_on container.googleapis.com && run gcloud container clusters list --project "$PROJECT" --format="table(name,location,status)"

section "Cloud Functions"
api_on cloudfunctions.googleapis.com && run gcloud functions list --project "$PROJECT" --format="table(name,state,environment)"

section "Cloud Storage: buckets"
run gcloud storage buckets list --project "$PROJECT" \
  --format="table(name,location,versioning_enabled,labels.lab)"

section "Artifact Registry: repositorios (incluye gcf-artifacts de Cloud Functions)"
api_on artifactregistry.googleapis.com && run gcloud artifacts repositories list --project "$PROJECT" \
  --format="table(name.basename(),format,location,sizeBytes,labels.lab)"

section "Artifact Registry: imágenes del repo quotes"
if api_on artifactregistry.googleapis.com; then
  repos="$(gcloud artifacts repositories list --project "$PROJECT" --location "$REGION" --format="value(name.basename())" --quiet 2>&1)"
  status=$?
  [ "$status" -eq 0 ] && repos="$(grep -v '^Listed 0 items\.$' <<<"$repos")"
  if [ "$status" -ne 0 ]; then
    FAILURES=$((FAILURES + 1))
    printf 'CONSULTA FALLIDA (código %s): gcloud artifacts repositories list\n%s\n' "$status" "$repos"
  elif ! grep -qx "quotes" <<<"$repos"; then
    echo "(el repositorio quotes no existe: sin imágenes)"
  else
    run gcloud artifacts docker images list "${REGION}-docker.pkg.dev/${PROJECT}/quotes" --project "$PROJECT" \
      --include-tags --format="table(package.basename(),tags,createTime.date())"
  fi
fi

section "Secret Manager: secretos"
api_on secretmanager.googleapis.com && run gcloud secrets list --project "$PROJECT" --format="table(name.basename(),createTime.date(),labels.lab)"

section "Pub/Sub: topics y suscripciones"
if api_on pubsub.googleapis.com; then
  run gcloud pubsub topics list --project "$PROJECT" --format="table(name.basename(),labels.lab)"
  run gcloud pubsub subscriptions list --project "$PROJECT" --format="table(name.basename(),topic.basename())"
fi

section "Eventarc: disparadores (el de la función crea su propia suscripción)"
api_on eventarc.googleapis.com && run gcloud eventarc triggers list --project "$PROJECT" \
  --location "$REGION" --format="table(name.basename(),transport.pubsub.topic.basename(),labels.lab)"

section "Cloud Scheduler: jobs (sin etiquetas: el recurso no las admite)"
api_on cloudscheduler.googleapis.com && run gcloud scheduler jobs list --project "$PROJECT" \
  --location "$REGION" --format="table(name.basename(),schedule,timeZone,state)"

section "BigQuery: datasets"
api_on bigquery.googleapis.com && run bq ls --project_id "$PROJECT"

section "Workload Identity: pools"
api_on iam.googleapis.com && run gcloud iam workload-identity-pools list --location global --project "$PROJECT" \
  --format="table(name.basename(),state)"

section "Red: direcciones IP y forwarding rules (las reservadas cobran)"
if api_on compute.googleapis.com; then
  run gcloud compute addresses list --project "$PROJECT" --format="table(name,address,region,status)"
  run gcloud compute forwarding-rules list --project "$PROJECT" --format="table(name,region,IPAddress)"
fi

section "Resultado"
if [ "$FAILURES" -gt 0 ]; then
  echo "${FAILURES} consulta(s) fallida(s): este inventario NO está completo. Revisar los errores de arriba."
  exit 1
fi
echo "Todas las consultas respondieron (las vacías dicen \"(sin recursos)\")."
