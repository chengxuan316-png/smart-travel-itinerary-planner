#!/bin/sh
# Redeploy and run the regression round: retrieval and assistant, dev and holdout,
# written beside the first runs (--tag), which stay as the frozen-set results.
#
#   export GATEWAY_ADMIN_TOKEN=...  GATEWAY_KEY_ID=...      # in this terminal only
#   sh evaluation/regression.sh areas
#
# Needs the gateway running on :8080 with its Tempo (see deploy/README.md, 全链路监控).
set -eu
TAG=${1:-areas}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export GATEWAY_ADMIN_URL=${GATEWAY_ADMIN_URL:-http://127.0.0.1:8080}

: "${GATEWAY_ADMIN_TOKEN:?export GATEWAY_ADMIN_TOKEN first (the value in the gateway run configuration)}"
: "${GATEWAY_KEY_ID:?export GATEWAY_KEY_ID first (the travel key id from /admin/keys)}"

echo "== gateway: is deepseek-flash priced? (estimated cost needs it)"
curl -sf -H "X-Admin-Token: $GATEWAY_ADMIN_TOKEN" "$GATEWAY_ADMIN_URL/admin/models" | python3 -c '
import json, sys
models = json.load(sys.stdin)
rows = models if isinstance(models, list) else models.get("models", models.get("data", []))
flash = [m for m in rows if (m.get("name") or m.get("alias") or m.get("id")) == "deepseek-flash"]
price = flash and (flash[0].get("inputPrice"), flash[0].get("outputPrice"))
print("deepseek-flash price per 1M tokens (input, output):", price)
if not price or price[0] in (None, 0):
    sys.exit("No price: add SPRING_APPLICATION_JSON to the gateway run configuration and restart it.")
'

echo "== redeploy (catalog digest, frontend, images)"
cd "$ROOT/deploy"
sh prepare.sh
TRAVEL_OTLP_ENDPOINT=${TRAVEL_OTLP_ENDPOINT:-http://host.docker.internal:4318} \
  docker compose --profile monitoring up -d --build --wait

cd "$ROOT"
echo "== retrieval"
python3 evaluation/retrieval/run.py --tag "$TAG"
python3 evaluation/retrieval/run.py --split holdout --tag "$TAG"
echo "== assistant (26 cases x 3 runs)"
backend/.venv/bin/python evaluation/agent_v2/run.py --split dev --repeat 3 --tag "$TAG"
backend/.venv/bin/python evaluation/agent_v2/run.py --split holdout --repeat 3 --tag "$TAG"
echo "== done: evaluation/*/report-*-$TAG.md"
