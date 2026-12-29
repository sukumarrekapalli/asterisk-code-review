# Setting up Asterisk

Asterisk reviews GitLab merge requests and posts its findings as inline comments. You need three things:

1. **A model server** with an OpenAI-compatible API: [Ollama](https://ollama.com), [vLLM](https://docs.vllm.ai),
   LM Studio, or a hosted provider. See [models.md](models.md) for what works well.
2. **A GitLab bot user** with an API token.
3. **The Asterisk server**, run with Docker Compose, on Kubernetes, or as a GitLab CI job.

## 1. Create the GitLab bot user

1. Create a GitLab user for the reviewer, for example `asterisk-bot`. A separate user makes it clear which comments
   came from the reviewer and lets you filter them.
2. Give it the **Developer** role on the projects (or the group) it should review.
3. Sign in as that user and create a personal access token with the `api` scope. Store it in your secret manager.
4. Make up a webhook secret, for example with `openssl rand -hex 20`.

## 2. Run the server

### Option A: Docker Compose (one machine)

```bash
cd deploy/docker
cp .env.example .env        # fill in the token, secret and model settings
docker compose up -d
curl -s http://localhost:3000/   # should answer
```

### Option B: Kubernetes

```bash
kubectl apply -f deploy/kubernetes/asterisk.yaml
kubectl -n asterisk create secret generic asterisk-secrets \
  --from-literal=GITLAB__PERSONAL_ACCESS_TOKEN='<bot api token>' \
  --from-literal=GITLAB__SHARED_SECRET='<webhook secret>'
kubectl -n asterisk rollout restart deployment/asterisk
kubectl -n asterisk rollout status deployment/asterisk
```

Edit the ConfigMap in `asterisk.yaml` for your GitLab address and model server first. The image is published for
`linux/amd64` and `linux/arm64`. Then expose `/webhook` with your ingress controller; `ingress.example.yaml` shows
the shape.

### Option C: GitLab CI job (no inbound route)

If GitLab cannot reach your cluster (for example gitlab.com and a private network), run the review as a CI job
instead. Include `deploy/gitlab-ci/asterisk-review.gitlab-ci.yml` in the project's pipeline and set the
`ASTERISK_GITLAB_TOKEN`, `ASTERISK_MODEL` and `ASTERISK_MODEL_BASE_URL` CI/CD variables. The runner must reach your
model server. Slash commands do not work in this mode.

## 3. Add the webhook in GitLab

In the project (or group): **Settings → Webhooks → Add new webhook**.

| Field | Value |
|---|---|
| URL | `https://<your host>/webhook` |
| Secret token | the webhook secret from step 1 |
| Trigger | **Merge request events** and **Comments** |
| SSL verification | on |

GitLab must be able to reach that URL. gitlab.com needs a public address; a self-hosted GitLab can use an internal one.
Requests without the right secret are rejected with 401.

## 4. Try it

Open a merge request, or push to an open one. The review appears as a summary comment and inline comments. How long
it takes depends on the model server: a few minutes on a GPU server that runs requests in parallel, longer on a
single-request server.

In MR comments you can also write:

| Comment | What it does |
|---|---|
| `/review` | review the MR again |
| `/remember <note>` | save a team note that later reviews of this project take into account |
| `/remember list`, `/remember forget <id>` | list or delete notes |

## 5. Teach it your team's rules

Put Markdown files in `.ai-review/rules/` on the target branch of a project, one rule per file:

```markdown
---
paths: ["src/billing/**"]
severity: P1
---
Money is always an integer number of cents. Never use floats for amounts.
```

Rules are read from the target branch, so a merge request cannot change the rules of its own review. `AGENTS.md`
and `CLAUDE.md` in the repository are used as context too.

## Updating and rolling back

- **Settings:** change the ConfigMap (or `.env`) and restart the server.
- **New version:** change the image tag and apply. Images are tagged with the release version.
- **Roll back:** `kubectl -n asterisk rollout undo deployment/asterisk`, or put the previous tag back.

## Troubleshooting

| Symptom | Check |
|---|---|
| Nothing happens on a new MR | The webhook's "Recent events" in GitLab: is the call delivered, and does it get 200? |
| 401 in the webhook log | The secret token in GitLab differs from `GITLAB__SHARED_SECRET`. |
| Review never arrives | The server log: model server unreachable or timing out. Raise `CONFIG__AI_TIMEOUT` or lower the concurrency settings. |
| Comments are too noisy | Raise `STACK_REVIEW__MIN_SEVERITY` to `P1`, lower `STACK_REVIEW__MAX_COMMENTS`. |
| It misses obvious bugs | Use a stronger model, keep `STACK_REVIEW__HUNT` on, see [models.md](models.md). |
