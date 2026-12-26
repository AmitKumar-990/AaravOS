# Practical release checks

Current source only. Open items prevent release.

| Area | Evidence | Still open |
|---|---|---|
| Lifecycle | Windows QML standby, local START, STOP ALL, reactivation, window changes and interrupted queue checks | Installed sign-in, tray recovery and duplicate launch on clean Windows |
| Voice | Synthetic Windows WAV reached Calculator review. Injected transcripts stayed on Dashboard | Physical wake and follow-ups, mixed languages, simultaneous interruption, neural voices |
| Safety | Ctrl+Alt+Esc registration and injected WM_HOTKEY before Qt resumed, button and injected voice stop. Owner stop and replay tests | Physical shortcut dispatch, live owner bot, cancellation during every long operation |
| Desktop | Calculator launch opt-in test. Registry discovery. Prior contextual windows evidence | Voice-driven full lifecycle, Search fallback, unsaved Notepad and early VS Code changes |
| Files | Temp workspace create, edit, find, move, copy, rename and document readback, contextual delete and restore in private recovery | Wider indexed folders, formatting-preserving edits and Recycle Bin |
| Browser | Real Edge results, reading, scroll, tabs and simulated owner stop via injected commands | Physical voice research, synthesis and playback |
| Coding | Prior simulated planner and real offline Edge fixture | Live generation, IDE verification, repair, external AI fallback |
| System | Volume routes, timers, local capture UI and Settings dispatch | Hardware controls, physical mute readback, power and connectivity |
| Telegram | Mock owner text, denial, cancellation and transfer tests | Live owner commands, private attachments and complete remote workflows |
| Recovery | Automated cooldown, consent, receipts, stalled read fallback and restart tests | Other stalled workers, cross-provider live failover and long-running recovery |
| UI | Windows screenshots in docs/screens/voice, no QML warnings in probe | Additional DPI and display configurations |
| Package | Source smoke test | New executable and installer, clean install and uninstall |
