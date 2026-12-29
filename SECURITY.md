# Security

Please report security problems privately through GitHub's "Report a vulnerability" button on this repository,
not in a public issue. Include the version, how to reproduce it and the impact you see.

## How Asterisk handles your code and credentials

- The code under review goes only to the model server you configure. With a self-hosted model it never leaves your
  network. With a hosted model (OpenAI, Anthropic and others) the diff and related code are sent to that provider.
- The GitLab token is read from the environment. When Asterisk clones a repository for context, the token goes in an
  HTTP header, never in the URL, and the clone is deleted after the review.
- The webhook rejects every request without the shared secret (`X-Gitlab-Token`).
- The container runs as a non-root user with a read-only root filesystem.
- Review text from the model is treated as untrusted: it is posted as a comment and never executed.
