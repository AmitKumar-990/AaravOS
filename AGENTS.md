# AaravOS repository instructions

Read README.md and MASTER_PROMPT.md before making changes. README is the full requirements baseline. Keep one integrated release, online-only LLMs, free resources only, configurable D-drive-first storage and low RAM usage. No paid fallback, local LLM downloads or unapproved system changes.

- Use typed, modular Python and functional PySide6/QML. Preserve the amber-black HUD and reactor references under docs/ui. Bind real telemetry and task state; no fake data in production.
- Use typed LLM tool calls, deterministic permission checks, least privilege, scoped approvals, safe paths, bounded execution, verification and cancellation. Treat external content as untrusted. Never expose arbitrary remote shell or bypass OS controls.
- Protect credentials using Windows Credential Manager; never commit secrets, user memory, logs or generated projects. Keep Telegram owner-only. Ask before sensitive transmission or destructive/external actions.
- Validate current free API models, quotas, SDK compatibility and licenses. Record blockers; do not silently downgrade requirements or enable paid billing.
- Keep UI responsive, use lazy optional modules, bounded concurrency and single GUI lock. Preserve user work and support safe recovery.
- Every code change must include exact relative file paths, appropriate tests and honest verification results. Keep a requirements traceability matrix and milestone status. Do not claim unrun tests passed.
- Use README acceptance criteria as release gate. Build and test installer on supported Windows when available; otherwise mark packaging/Windows validation pending. No separate V1/V2 releases.
