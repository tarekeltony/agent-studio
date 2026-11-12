# Security

## Reporting a problem

This repository is private. Report a security problem directly to the owner rather than in an issue, with the steps to
reproduce it and what an attacker could do.

## Design

| Area | Rule |
|---|---|
| Network | The service listens on `127.0.0.1` only, with a fresh token each start, Host and Origin checks and no shell endpoint. |
| Child processes | Agent processes never inherit the service token; each call runs in a Windows Job Object so Stop ends the whole tree. |
| Agent text | Rendered through a sanitiser with no `data-*` attributes, forms or buttons; clicks inside agent text cannot reach app actions. |
| Files | Agents' files are imported only from their own workspace. Opening a path from a reply accepts document types inside allowed folders only; programs, scripts and macro files are shown in Explorer, never run. |
| Secrets | API keys are stored with Windows DPAPI outside the repo; settings drop anything named like a key, secret or password before a backup. |
| Sensitive conversations | Never sent for automatic naming, never in shared summaries, kept out of the agents' saved history and out of every backup. |
| Phone link | End-to-end AES-256-GCM over a public MQTT relay; the relay sees only ciphertext. |

## Never commit

Keys (`secrets/`, `*.jks`, `*.pem`, `.env`), APK builds, databases (`*.sqlite`) or `settings.json`. `.gitignore`
blocks them; check `git status` before every commit anyway.
