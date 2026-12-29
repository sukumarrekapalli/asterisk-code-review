#!/usr/bin/env bash
# Review the current branch of a local git repository against a target branch. The review is written to
# <repo>/review.md; nothing is posted anywhere.
#
#   scripts/review-local.sh <repo-path> [target-branch] [stock|stack]
#
# stock = PR-Agent as shipped, stack = with the Asterisk pipeline (default).
#
# Needs Docker and the CLI image:
#   docker build -f reviewer/docker/Dockerfile --target cli -t asterisk-cli:dev reviewer
#
# Model settings (any OpenAI-compatible server: Ollama, vLLM, LM Studio, a hosted API):
#   REVIEW_MODEL     LiteLLM model name, e.g. openai/qwen3.6 (default) or openai/<name served by vLLM>
#   MODEL_BASE_URL   default http://host.docker.internal:11434/v1 (Ollama on this machine)
#   MODEL_API_KEY    default "none"; read from your shell, never put it on the command line
#   VERIFIER_MODEL   defaults to REVIEW_MODEL
# Any STACK_REVIEW__*, PR_REVIEWER__* or CONFIG__* variable set in your shell is passed on and wins over the defaults.
set -euo pipefail
abspath() { (cd "$1" && { pwd -W 2>/dev/null || pwd; }); }
REPO="$(abspath "$1")"
TARGET="${2:-main}"
MODE="${3:-stack}"
HERE="$(abspath "$(dirname "$0")")"
SRC="${PR_AGENT_SRC:-$(abspath "$HERE/../reviewer/pr_agent")}"
IMAGE="${REVIEWER_IMAGE:-asterisk-cli:dev}"
MODEL="${REVIEW_MODEL:-openai/qwen3.6}"
VERIFIER="${VERIFIER_MODEL:-$MODEL}"
export OPENAI__API_BASE="${MODEL_BASE_URL:-http://host.docker.internal:11434/v1}"
export OPENAI__KEY="${MODEL_API_KEY:-none}"
STACK=false; [ "$MODE" = "stack" ] && STACK=true

EXTRA=(-e OPENAI__API_BASE -e OPENAI__KEY)
while IFS= read -r name; do EXTRA+=(-e "$name"); done < <(env | grep -oE '^(STACK_REVIEW|PR_REVIEWER|CONFIG)__[A-Z0-9_]+' || true)

# REVIEW_MODEL=anthropic/<model> reviews with Claude: the code under review is then sent to Anthropic.
# The key comes from ANTHROPIC_API_KEY in your shell and is passed by name, so it never shows in a command line or log.
case "$MODEL$VERIFIER" in *anthropic/*|*claude*)
  [ -n "${ANTHROPIC_API_KEY:-}" ] || { echo "REVIEW_MODEL=$MODEL needs ANTHROPIC_API_KEY set in your shell" >&2; exit 2; }
  export ANTHROPIC__KEY="$ANTHROPIC_API_KEY"; EXTRA+=(-e ANTHROPIC_API_KEY -e ANTHROPIC__KEY);;
esac

export MSYS_NO_PATHCONV=1
docker run --rm \
  -v "$SRC:/app/pr_agent:ro" \
  -v "$REPO:/repo" -w /repo \
  -e CONFIG__GIT_PROVIDER=local \
  -e CONFIG__MODEL="$MODEL" \
  -e 'CONFIG__FALLBACK_MODELS=[]' \
  -e CONFIG__CUSTOM_MODEL_MAX_TOKENS="${MODEL_MAX_TOKENS:-65536}" \
  -e CONFIG__AI_TIMEOUT="${MODEL_TIMEOUT:-600}" \
  -e CONFIG__PUBLISH_OUTPUT_PROGRESS=false \
  -e CONFIG__TEMPERATURE=0.2 \
  -e LITELLM_OFFLINE_MODE=true \
  -e PR_REVIEWER__REQUIRE_MERGE_RECOMMENDATION=true \
  -e PR_REVIEWER__NUM_MAX_FINDINGS=8 \
  -e LOCAL__REVIEW_PATH=/repo/review.md \
  -e STACK_REVIEW__ENABLED="$STACK" \
  -e STACK_REVIEW__VERIFIER_MODEL="$VERIFIER" \
  -e STACK_REVIEW__REVIEW_PASSES="${REVIEW_PASSES:-2}" \
  -e STACK_REVIEW__MIN_SEVERITY="${MIN_SEVERITY:-P2}" \
  "${EXTRA[@]}" \
  --add-host host.docker.internal:host-gateway \
  --entrypoint sh "$IMAGE" -c "git config --global --add safe.directory /repo && python /app/pr_agent/cli.py --pr_url $TARGET review"
