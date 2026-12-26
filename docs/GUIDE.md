# Using Aarav

## Startup and emergency controls

Launch as described in [README](../README.md). Each launch starts in standby. START enables execution, the microphone and any configured Telegram connection. Minimise to continue in the background. Click the tray icon to restore. Closing exits.

Use STOP ALL or Ctrl+Alt+Esc. Registration can fail if another program owns the shortcut. While recognition is listening, say "Aarav emergency stop". The connected Telegram owner can send /stopall. Only a local START can reactivate. Cancellation cannot undo a sent message, a completed change or an already launched program. Review Activity before retrying. Audio recognition may be unavailable while speaking or during a stalled transcription. Use the button or keyboard in that case.

## Voice and memory

Windows English speech recognition and SAPI use installed speech resources. Enable Windows microphone access for desktop apps. The wake listener uses the default input. Settings accepts a recording device ID (-1 for default), response volume, speed, motion and a 5-120 second follow-up window (default 30). Say "Stop listening" to end follow-ups. Mute to suspend capture. The voice preview uses installed speech.

Groq Auto, Hindi and English transcription send captured command audio to Groq. Configure an unbilled account first. Mute before changing recognition. Windows English is restored on launch. Recognition can make mistakes. Use Strict mode for individual reviews. Avoid using voice approval around other speakers.

"Remember that my preferred name is Amit" saves the preference in the current conversation. Review it in Memory. History is read-only. Local transcripts and tasks reside in a private but unencrypted database. Do not dictate credentials.

## Connections and work

Use Settings to save only authorised free OpenRouter, Gemini or Groq credentials. Check the displayed data and providers before approval. Limits can pause cloud tasks. Local commands remain available. The app does not guarantee the billing configuration of an external account.

After START, open Telegram, enter a dedicated bot token and your private numeric user ID, confirm sharing and connect. Use /status, /cancel ID, /approve CODE or /stopall. Disconnect prevents future auto-connect. Remove key revokes the local copy. Never share private credentials in chat.

Try "Make a folder named Notes", "Find file report.txt", "Set a timer for 5 minutes" or "Search the internet for the best free Python tutorials". File operations are scoped to the application workspace. Web retrieval is limited to supported public sources. Open History for sources and Activity for approvals, plan status and diagnostics. Review generated code and project trust settings before running it. See the practical checklist for unsupported or unverified actions.

After a unique workspace match from "Find my resume", try "Read it". "Delete that file" moves an eligible file to private recovery. "Restore that file" refuses to overwrite a replacement. Windows Recycle Bin is separate.

After opening a supported result, try "Read that article", "Scroll down", "Previous tab" or "Close tab". STOP ALL ends the reading session. Optional ElevenLabs speech sends spoken text to the provider when enabled. Use Windows speech to keep synthesis local.
