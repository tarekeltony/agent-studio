<div align="center">

<img src="web/av-claude.png" width="56" alt=""> <img src="web/av-codex.png" width="56" alt=""> <img src="web/av-agy.png" width="56" alt=""> <img src="web/av-hermes.png" width="56" alt=""> <img src="web/av-kimi.png" width="56" alt=""> <img src="web/av-deepseek.png" width="56" alt="">

# Agent Studio

**One desktop workspace where several AI agents work on your task together.**

Claude, Codex, Antigravity (agy), Hermes, Kimi and DeepSeek join the same conversation, split the work, review each
other and hand you one result, on your own machine.

![Platform](https://img.shields.io/badge/platform-Windows%2011-0F7C8C)
![Python](https://img.shields.io/badge/python-3.14-2B2F33)
![Electron](https://img.shields.io/badge/electron-45-2B2F33)
![Tests](https://img.shields.io/badge/tests-495%20passing-5A7A1E)
![UI](https://img.shields.io/badge/UI-Arabic%20%2B%20English-0F7C8C)
![Status](https://img.shields.io/badge/status-private-lightgrey)

[Features](#features) ·
[How it works](#how-it-works) ·
[Quick start](#quick-start) ·
[Ways of working](#ways-of-working) ·
[Privacy](#privacy-and-safety) ·
[Backup and restore](#backup-and-restore) ·
[Project layout](#project-layout) ·
[Roadmap](#roadmap)

</div>

![Agent Studio home](docs/images/home-en.png)

## Why

Every AI agent is strong at something different, and each lives in its own window. Agent Studio puts them in one
room: you write the task once, the agents answer, discuss, review each other's work and produce one final answer you
can trust, with every step visible.

## Features

| | |
|---|---|
| **A team in one conversation** | Claude, Codex, agy, Hermes and Kimi are members of every conversation; DeepSeek is optional. `@name` talks to one agent. |
| **Companions** | Each agent appears beside the conversation as its own figure when it has something to tell you (a finished reply, a file, a failure, news from another conversation), then leaves when you close it. |
| **`/` menu: every agent's skills and tools** | Type `/` to search the skills, commands, plugins and MCP servers of all six agents (filter by agent, kind and category). The chosen item runs natively inside that agent, and anything an agent cannot run is labelled instead of faked. |
| **Improve request** | One click rewrites your request into a clearer brief before you send it, in a new conversation or in the middle of one. |
| **Take back a queued message** | A message still waiting for a busy agent can be withdrawn before anyone receives it. |
| **Ways of working** | Auto, group chat, independent review, discussion, split work, one agent, or "Hermes leads" as coordinator. Switch mid-conversation. |
| **Live steps in plain words** | Each step an agent takes shows what it does and why, with timers and expected time from past runs. |
| **Stop and Steer** | Stop any reply or the whole run (the full process tree is contained); steer a running task without ending it. |
| **Final answer you can check** | Independent verification, reviews bound to exact versions, file diffs and "save as reference". |
| **Private side chat** | A note to one agent that never enters the shared conversation. |
| **While you were away** | A card on return: who replied, new files, failures and what waits for you. |
| **Library** | References, house rules and the current data baseline agents rely on, in one place. |
| **Self-organising list** | Conversations name and file themselves into projects; list by time or by project. |
| **Clickable files and links** | Paths and addresses in replies open on click (documents only, inside allowed folders). |
| **Voice** | Talk to the team hands-free; each agent answers in its own voice. |
| **Teams and schedules** | Saved teams, executable workflows, programs and scheduled runs. |
| **Phone app** | Android app with live view, control and alerts through an end-to-end encrypted relay. |
| **Arabic and English** | Full right-to-left Arabic interface and a generated English one; light and dark themes; text size control. |
| **Daily backup** | A clean backup every day (sensitive conversations left out) and a one-command restore. |

<details>
<summary><b>More screenshots</b></summary>

| Conversation with companions | Dark mode |
|---|---|
| ![Conversation](docs/images/conversation-en.png) | ![Dark](docs/images/conversation-dark.png) |

| `/` menu: skills and tools of all six agents | Arabic interface |
|---|---|
| ![Slash menu](docs/images/slash-menu.png) | ![Arabic](docs/images/home-ar.png) |

<sub>Screenshots use the built-in sample agents (test mode), not real conversations.</sub>

</details>

## How it works

```mermaid
flowchart LR
    U[You] --> UI[Desktop app<br/>Electron + web UI]
    P[Phone app] -. encrypted relay .-> L[Link]
    UI --> S[Local service<br/>FastAPI, loopback only]
    L --> S
    S --> O[Orchestrator<br/>routing, rounds, review]
    O --> B[ask_peer bridge]
    B --> C[Claude Code]
    B --> X[Codex CLI]
    B --> G[agy]
    B --> H[Hermes]
    B --> K[Kimi CLI]
    B --> Q[DeepSeek]
    S --> D[(SQLite<br/>meta + content)]
```

- **Local only.** The service listens on `127.0.0.1` with a fresh token every start, Host and Origin checks, and no
  shell endpoint. Agent text is sanitised and can never trigger app actions.
- **Each agent keeps its own memory.** Every agent continues its own native session, so its context survives between
  rounds; Agent Studio adds shared task state (instructions, corrections, decisions) to every call.
- **Contained processes.** Each call runs in a Windows Job Object; Stop ends the whole process tree.
- **Two databases.** `meta.sqlite` holds structure and `content.sqlite` holds message bodies, both in WAL mode.

## Quick start

**Requirements:** Windows 11, Python 3.14, Node 20+, and the agent CLIs you want to use (signed in).

```powershell
gh repo clone tarekeltony/agent-studio
cd agent-studio
python -m pip install -r requirements.txt
.\Start-AgentStudio.cmd
```

The browser opens the app. To build the desktop app:

```powershell
cd desktop
npm install
npm run dist
```

## Ways of working

| Way | What happens | Good for |
|---|---|---|
| **Auto** | The app picks the agents and the pattern from the request | Most tasks |
| **Group chat** | Everyone answers, then they react to each other | Quick opinions |
| **Independent review** | Each works alone, then answers are compared | Decisions that need a second opinion |
| **Discussion** | Agents debate in turns; one writes the wrap-up | Options and trade-offs |
| **Split work** | Parallel workstreams plus a reviewer | Larger deliverables |
| **One agent** | Fastest single answer | Simple requests |
| **Hermes leads** | Hermes plans, assigns and integrates | Multi-step projects |

## Privacy and safety

- A conversation marked **sensitive** is never sent for automatic naming, never appears in shared summaries, is kept
  out of the agents' own saved history and is left out of every backup.
- File opening from replies accepts only document types inside the agents' work folders, the deliverables folder and
  approved folders. Programs, scripts and macro files are only shown in Explorer, never run.
- Keys live in Windows DPAPI files outside the repo; nothing secret is committed (`.gitignore` blocks keys, APKs,
  databases and settings).

See [SECURITY.md](SECURITY.md).

## Backup and restore

The code lives here; conversations never do. The app makes one clean backup a day (`%LOCALAPPDATA%\AgentStudio\backups\daily`,
last 7 kept) and the machine's nightly encrypted cloud backup carries it, together with the phone app's signing key.
On a new computer follow [RESTORE.md](RESTORE.md); `tools/restore_backup.py` rebuilds the data folder in one command.

## Project layout

```text
studio/        Local service: server, orchestrator, routing, store, voice, backups, teams, schedules
web/           Interface: v3.js / v3.css (Arabic source), v3en.* (generated English), agent pictures
desktop/       Electron shell and installer build
mobile/        Android app (no Gradle build) and its encrypted link
i18n/          English translations used by tools/build_en.py
tools/         English build, feature guard, restore, remote control, phone link
tests/         495 tests with fixture agents (no real agent calls)
eval/          Evaluation tasks and fixtures
docs/images/   Screenshots
```

## Development

```powershell
cd tests
python -m pytest -q -p no:cacheprovider
```

- Edit the Arabic interface (`web/v3.js`), then rebuild English: `python tools/build_en.py --extract`, fill
  `i18n/en.json`, `python tools/build_en.py`, `python tools/build_en.py --check`.
- Before every install run `python tools/feature_guard.py <folder>`; it refuses a tree that dropped a feature.

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Roadmap

- [ ] Personal details (names, folders, templates) moved to a local profile file
- [ ] Open-source release from a fresh history, with a license decision
- [ ] Installer that upgrades in place
- [ ] Phone app 12-hour times and alerts from real conversations verified
- [ ] macOS and Linux support

## License

Private. All rights reserved. See [LICENSE](LICENSE). An open-source license will be chosen before any public release.

## Acknowledgements

Built on [FastAPI](https://fastapi.tiangolo.com), [Electron](https://www.electronjs.org),
[marked](https://marked.js.org), [DOMPurify](https://github.com/cure53/DOMPurify) and [MQTT.js](https://github.com/mqttjs/MQTT.js),
and on the agent tools themselves: Claude Code, Codex, Antigravity, Hermes, Kimi and DeepSeek.
