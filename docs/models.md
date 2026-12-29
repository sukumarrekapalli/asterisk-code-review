# Choosing and connecting a model

Asterisk talks to models through [LiteLLM](https://docs.litellm.ai), so any OpenAI-compatible server works, and so do
the hosted providers LiteLLM supports. Two settings choose the model:

```
CONFIG__MODEL=openai/<model id as your server lists it>
OPENAI__API_BASE=http://<server>/v1
```

`STACK_REVIEW__VERIFIER_MODEL` can point the verify step at a different model; empty means the same one.

## Self-hosted servers

| Server | Base URL | Parallel calls | Notes |
|---|---|---|---|
| vLLM | `http://<host>:8000/v1` | `STACK_REVIEW__HUNT_CONCURRENCY=8`, `STACK_REVIEW__VERIFY_CONCURRENCY=8` | Batches requests, so parallel calls cost little extra time. The fastest choice for teams. |
| Ollama | `http://<host>:11434/v1` | hunt `1`, verify `2` | Handles one request at a time per model unless `OLLAMA_NUM_PARALLEL` is raised, which needs more GPU memory. |
| LM Studio, llama.cpp server | their `/v1` address | `1` to `2` | Fine for trying Asterisk on a workstation. |

Set `CONFIG__CUSTOM_MODEL_MAX_TOKENS` to the context window your server really gives the model (Ollama's default is
small; set `num_ctx` for the model). Reviews need at least 32k tokens; 64k or more is better.

### What we measured

The sample-shop test merge request (6 known bugs) with the settings in `deploy/` on vLLM serving
`qwen3.8-flash-next`, 8 parallel calls: 4 min 5 s, 5 of the 6 bugs posted. The same review on a shared Ollama server with
`qwen3.6` (4-bit, 1-2 calls at a time) took 17 min 42 s and also posted 5 of the 6.

Raw throughput on the same 5,700-token prompt: vLLM gave 55 tokens/s for one request and 281 tokens/s total with 8 at
once; Ollama gave 38 tokens/s for one and 59 tokens/s with 2 at once.

## Recommended open models

Pick the strongest coding model your hardware can serve with a 64k+ context. Models that support tool calling let the
verifier search the repository (`STACK_REVIEW__INVESTIGATE`); without tool support it falls back to a plain check.
The Qwen 3.x coder and instruct families worked well in our tests. Keep the model's own reasoning ("thinking") on:
turning it off made reviews faster but missed more bugs.

## Hosted models

| Provider | `CONFIG__MODEL` | Key |
|---|---|---|
| OpenAI | `openai/<model>` (leave `OPENAI__API_BASE` empty) | `OPENAI__KEY` |
| Anthropic | `anthropic/<model>` | `ANTHROPIC__KEY` |
| Others | see the LiteLLM provider list | per provider |

With a hosted model the diff and related code are sent to that provider. Check that your organisation allows it.
For Claude models, `STACK_REVIEW__CLAUDE_MAX_TOKENS` limits the output of the tool-using calls.
