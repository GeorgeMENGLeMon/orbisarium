# 0001 Codex-Only Runtime

Decision: use Python + systemd as the long-running runtime and Codex as a supervisor/writer/repair
agent.

Why:

- It is easier to migrate across VPS providers.
- It keeps data and runs replayable without depending on an agent product runtime.
- It matches OpenAI harness guidance: make repo state, logs, metrics, and contracts legible to agents.

Consequences:

- Codex Automations are helpful but not primary.
- ChatGPT account auth is treated as a protected server secret.
- API key auth remains a future fallback.
