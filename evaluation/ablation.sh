#!/bin/sh
# Second blind set (evaluation/blind2): retrieval with and without the coverage check,
# then the A/B/C/D ablation of the two evidence stages, then put the server back to its
# normal configuration (both stages on, no per-request override).
#
#   export GATEWAY_ADMIN_TOKEN=...  GATEWAY_KEY_ID=...      # in this terminal only
#   sh evaluation/ablation.sh
#   sh evaluation/ablation.sh regression     # also rerun dev, holdout and blind set 1 with both stages on
#
# 30 cases x 3 runs x 4 configs = 360 assistant requests, about 75-90 minutes and, at
# deepseek-flash peak list prices, roughly $2.5-3 of gateway balance. The regression
# round adds about 250 requests (~$1.7).
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export GATEWAY_ADMIN_URL=${GATEWAY_ADMIN_URL:-http://127.0.0.1:8080}
: "${GATEWAY_ADMIN_TOKEN:?export GATEWAY_ADMIN_TOKEN first (the value in the gateway run configuration)}"
: "${GATEWAY_KEY_ID:?export GATEWAY_KEY_ID first (the travel key id from /admin/keys)}"

echo "== gateway key balance (the run stops by itself if it runs out)"
curl -sf -H "X-Admin-Token: $GATEWAY_ADMIN_TOKEN" "$GATEWAY_ADMIN_URL/admin/keys/$GATEWAY_KEY_ID" | python3 -c '
import json, sys
key = json.load(sys.stdin)
print({k: v for k, v in key.items() if "balance" in k.lower() or "credit" in k.lower()})' || true

cd "$ROOT/deploy"
sh prepare.sh
echo "== deploy with per-request evidence configs allowed (X-Eval-Config)"
# Restore the normal API even when a runner exits early (e.g. quota).
restore_preview() {
  cd "$ROOT/deploy" || return 1
  TRAVEL_EVAL_OVERRIDES=false TRAVEL_OTLP_ENDPOINT=${TRAVEL_OTLP_ENDPOINT:-http://host.docker.internal:4318} \
    docker compose --profile monitoring up -d --no-deps --wait api || return 1
  # nginx resolves the Compose upstream address at startup.
  docker compose exec -T web nginx -s reload
}
trap 'rc=$?; trap - EXIT; restore_preview || exit 1; exit "$rc"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
TRAVEL_EVAL_OVERRIDES=true TRAVEL_OTLP_ENDPOINT=${TRAVEL_OTLP_ENDPOINT:-http://host.docker.internal:4318} \
  docker compose --profile monitoring up -d --build --wait

cd "$ROOT"
backend/.venv/bin/python evaluation/ablation/run.py --check
echo "== retrieval, blind set 2 (all configurations, incl. full+coverage)"
python3 evaluation/retrieval/run.py --split blind2
echo "== ablation A/B/C/D, blind set 2"
backend/.venv/bin/python evaluation/ablation/run.py --repeat 3

echo "== restore normal API configuration"
restore_preview
trap - EXIT INT TERM HUP


if [ "${1:-}" = regression ]; then
  cd "$ROOT"
  TAG=evidence
  python3 evaluation/retrieval/run.py --tag "$TAG"
  python3 evaluation/retrieval/run.py --split holdout --tag "$TAG"
  python3 evaluation/retrieval/run.py --split blind --tag "$TAG"
  backend/.venv/bin/python evaluation/agent_v2/run.py --split dev --repeat 3 --tag "$TAG"
  backend/.venv/bin/python evaluation/agent_v2/run.py --split holdout --repeat 3 --tag "$TAG"
  backend/.venv/bin/python evaluation/agent_v2/run.py --split blind --repeat 3 --tag "$TAG"
fi
echo "== done: evaluation/blind2/report-retrieval-blind2.md, evaluation/ablation/report-blind2.md"
