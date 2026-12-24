# Security Policy

## Reporting a Vulnerability
If you discover a security vulnerability in ScoreOS, please **do not** open a public issue containing exploit details or credentials.

Instead, report it privately via GitHub Security Advisories (**Security → Advisories → Report a vulnerability**) on this repository with:
1. A concise description of the issue and affected component.
2. Steps to reproduce.
3. Any suggested mitigation.

## Security Model (Local-First)
- ScoreOS binds to `127.0.0.1` by default so your study library stays on your machine.
- External AI API keys are encrypted at rest with Fernet (`data/config/secret.key`, or OS keyring when available), redacted from logs, and never returned in plaintext from API endpoints.
- Local ZIP backups created from **Settings → Storage** intentionally exclude `secret.key`.
- Retrieved document snippets are placed inside delimited `<retrieved_context>` tags to mitigate prompt injection.
- Uploaded filenames are sanitized and path-validated strictly inside `data/uploads/`.
- When you connect a cloud AI provider, only the top retrieved excerpts for your current question (or a rendered page sent for Vision processing) leave your device.
- Never commit `.env`, `data/`, or API keys to version control.
