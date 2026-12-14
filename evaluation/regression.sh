#!/bin/sh
# Redeploy and run the regression round: retrieval and assistant on dev, holdout and the
# first two blind sets (both now regression sets), written beside the first runs (--tag);
# the first runs stay as the frozen-set and blind results.
#
#   export GATEWAY_ADMIN_TOKEN=...  GATEWAY_KEY_ID=...      # in this terminal only
#   sh evaluation/regression.sh <new-tag>
#   RESUME=1 sh evaluation/regression.sh <tag>     # finish a round that stopped: skips the
#                                                  # steps whose results exist, never reruns them
#
# Every runner refuses to overwrite a recorded result. A tag that already has results is
# refused unless RESUME=1, so an old round can never be overwritten or silently skipped.
#
# Blind set 2 runs through evaluation/ablation/run.py with the default configuration (D),
# which needs TRAVEL_EVAL_OVERRIDES=true for the per-turn evidence it records; the
# deployment goes back to normal at the end.
set -eu
TAG=${1:?give a tag for this round, e.g. reliability3}
RESUME=${RESUME:-0}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export GATEWAY_ADMIN_URL=${GATEWAY_ADMIN_URL:-http://127.0.0.1:8080}

: "${GATEWAY_ADMIN_TOKEN:?export GATEWAY_ADMIN_TOKEN first (the value in the gateway run configuration)}"
: "${GATEWAY_KEY_ID:?export GATEWAY_KEY_ID first (the travel key id from /admin/keys)}"

E="$ROOT/evaluation"
existing=$(ls "$E"/retrieval/results-*-"$TAG".jsonl "$E"/agent_v2/results-*-"$TAG".jsonl \
              "$E"/blind/results-*-"$TAG".jsonl "$E"/blind2/results-*-"$TAG".jsonl \
              "$E"/ablation/results-*-"$TAG".jsonl 2>/dev/null || true)
if [ -n "$existing" ] && [ "$RESUME" != 1 ]; then
  echo "Tag '$TAG' already has results:"; echo "$existing"
  echo "Pick a new tag, or RESUME=1 to finish that round."; exit 1
fi

# step <result file> <command...>: run unless the result exists (only reachable with RESUME=1)
step() {
  out=$1; shift
  if [ -f "$out" ]; then echo "== skip (already recorded): $out"; return; fi
  "$@"
}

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
PY=backend/.venv/bin/python
echo "== retrieval: dev, holdout"
step "$E/retrieval/results-dev-$TAG.jsonl" python3 evaluation/retrieval/run.py --tag "$TAG"
step "$E/retrieval/results-holdout-$TAG.jsonl" python3 evaluation/retrieval/run.py --split holdout --tag "$TAG"
echo "== assistant: dev, holdout (3 runs each)"
step "$E/agent_v2/results-dev-$TAG.jsonl" $PY evaluation/agent_v2/run.py --split dev --repeat 3 --tag "$TAG"
step "$E/agent_v2/results-holdout-$TAG.jsonl" $PY evaluation/agent_v2/run.py --split holdout --repeat 3 --tag "$TAG"
echo "== blind set 1, now a regression set (first run kept as the blind result)"
step "$E/blind/results-retrieval-blind-$TAG.jsonl" python3 evaluation/retrieval/run.py --split blind --tag "$TAG"
step "$E/blind/results-agent-blind-$TAG.jsonl" $PY evaluation/agent_v2/run.py --split blind --repeat 3 --tag "$TAG"
echo "== blind set 2, now a regression set (default configuration D)"
step "$E/blind2/results-retrieval-blind2-$TAG.jsonl" python3 evaluation/retrieval/run.py --split blind2 --tag "$TAG"
step "$E/ablation/results-blind2-$TAG.jsonl" $PY evaluation/ablation/run.py --set blind2 --configs D --repeat 3 --tag "$TAG"

echo "== restore normal API configuration"
restore_preview
trap - EXIT INT TERM HUP

echo "== done: report-*-$TAG.md under evaluation/retrieval, agent_v2, blind, blind2 and ablation"
