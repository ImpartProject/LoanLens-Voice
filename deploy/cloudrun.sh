#!/usr/bin/env bash
# Deploy LoanLens Voice to Cloud Run with secrets, a self-deleting bucket and a durable token ledger in BigQuery.
# Usage: PROJECT=my-proj REGION=asia-south1 GEMINI_API_KEY=... ./deploy/cloudrun.sh
set -euo pipefail
: "${PROJECT:?}"; : "${REGION:=asia-south1}"; : "${GEMINI_API_KEY:?}"
SVC=loanlens-voice; BUCKET="${PROJECT}-loanlens-tmp"; DS=loanlens_ops
gcloud config set project "$PROJECT"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com artifactregistry.googleapis.com bigquery.googleapis.com logging.googleapis.com

# 1) secrets (never baked into the image)
for s in GEMINI_API_KEY SECRET_KEY ADMIN_TOKEN; do gcloud secrets describe $s >/dev/null 2>&1 || gcloud secrets create $s --replication-policy=automatic; done
printf '%s' "$GEMINI_API_KEY" | gcloud secrets versions add GEMINI_API_KEY --data-file=-
openssl rand -hex 32 | tr -d '\n' | gcloud secrets versions add SECRET_KEY --data-file=-
openssl rand -hex 16 | tr -d '\n' | gcloud secrets versions add ADMIN_TOKEN --data-file=-

# 2) temporary document bucket: uniform access, public access prevented, objects auto-delete after 1 day
gsutil mb -l "$REGION" -b on "gs://${BUCKET}" 2>/dev/null || true
gsutil pap set enforced "gs://${BUCKET}"; gsutil lifecycle set deploy/lifecycle.json "gs://${BUCKET}"

# 3) deploy. WebSockets need long request timeout + session affinity; keep 1 warm instance for voice latency.
gcloud run deploy "$SVC" --source . --region "$REGION" --allow-unauthenticated \
  --timeout 3600 --session-affinity --concurrency 40 --cpu 2 --memory 1Gi --min-instances 1 --max-instances 5 \
  --set-env-vars "GCS_BUCKET=${BUCKET},GOOGLE_CLOUD_PROJECT=${PROJECT},LOG_LEVEL=INFO,ALLOW_DIRECT_LIVE=false" \
  --set-secrets "GEMINI_API_KEY=GEMINI_API_KEY:latest,SECRET_KEY=SECRET_KEY:latest,ADMIN_TOKEN=ADMIN_TOKEN:latest"
RUN_SA=$(gcloud run services describe "$SVC" --region "$REGION" --format='value(spec.template.spec.serviceAccountName)')
gsutil iam ch "serviceAccount:${RUN_SA}:objectAdmin" "gs://${BUCKET}"

# 4) durable token ledger + guardrail audit: structured log lines (event=llm_usage / event=guardrail) -> BigQuery
bq --location=asia-south1 mk -d "$DS" 2>/dev/null || true
gcloud logging sinks create loanlens-ledger "bigquery.googleapis.com/projects/${PROJECT}/datasets/${DS}" \
  --log-filter='resource.type="cloud_run_revision" AND resource.labels.service_name="'"$SVC"'" AND (jsonPayload.event="llm_usage" OR jsonPayload.event="guardrail")' \
  --use-partitioned-tables 2>/dev/null || true
# 5) log-based metrics you can alert on
gcloud logging metrics create loanlens_budget_blocks --description="Budget guard fired" \
  --log-filter='jsonPayload.event="guardrail" AND jsonPayload.stage="budget"' 2>/dev/null || true
gcloud logging metrics create loanlens_injection_blocks --description="Prompt-injection blocks" \
  --log-filter='jsonPayload.event="guardrail" AND jsonPayload.rule:"prompt_injection"' 2>/dev/null || true
URL=$(gcloud run services describe "$SVC" --region "$REGION" --format='value(status.url)')
echo "Deployed: $URL   Admin: $URL/admin   (token in Secret Manager: ADMIN_TOKEN)"
