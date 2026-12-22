<h1 align="center">GateForge Intake</h1>

<p align="center">
  <a href="https://github.com/AlexZhang19947/gateforge-intake/actions/workflows/ci.yml"><img src="https://github.com/AlexZhang19947/gateforge-intake/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/python-%3E%3D3.10-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/runtime%20deps-0-10B981?style=flat" alt="Zero Runtime Dependencies" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-08C?style=flat" alt="License: MIT" /></a>
</p>

<p align="center">
  <strong>External intake trigger bot for <a href="https://github.com/AlexZhang19947/gateforge">GateForge</a></strong> — automated read-only issue triage + maintainer-approved delivery trigger, with strict prompt-injection isolation.
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="https://github.com/AlexZhang19947/gateforge">GateForge Core</a> ·
  <a href="#quick-start">Quick Start</a>
</p>

---

## Why GateForge Intake?

Public GitHub Issues and team feedback channels are **untrusted external inputs** — you should never let arbitrary issue text directly edit code or open PRs.

`gateforge-intake` stays completely outside [GateForge Core](https://github.com/AlexZhang19947/gateforge) as a thin, zero-dependency, stateless polling CLI that enforces a **two-stage security gate**:

```mermaid
flowchart LR
    GH["GitHub Issues (Untrusted Input)"] -->|"Poll every 30m (non-reentrant lock)"| S1["Stage 1: Read-Only Triage"]
    S1 -->|"Too short / noise"| POLITE["Polite repro request (0 LLM cost)"]
    S1 -->|"Wrapped in <untrusted_issue_data>"| SCOUT["Read-Only Scout + Idempotent Comment"]
    SCOUT -->|"Maintainer applies gateforge:approved"| VERIFY["Verify actor in trusted_maintainers"]
    VERIFY -->|"Authorized"| GF["Trigger GateForge Core (isolated worktree + hard gates)"]
    VERIFY -->|"Untrusted actor"| DENY["Reject & Audit Log"]
```

### Key Safeguards
- **Prompt-Injection Isolation**: Escapes delimiter tags and wraps external issue titles/bodies inside `<untrusted_issue_data>` blocks; Stage 1 is strictly read-only.
- **Maintainer Label Audit**: Verifies the actual `labeled` event actor against `trusted_maintainers` (and never accepts the bot's own login) before triggering `gateforge run`.
- **Anti-Self-Loop & Noise Filter**: Ignores PRs and bot-authored issues; short/empty issues get a polite zero-cost template reply.
- **Non-Reentrant Poll Lock & Batch Cap**: SQLite monotonic TTL lock prevents overlapping 30-minute polls; `max_issues_per_poll` (default `3`) caps token bursts.
- **100% Externalized Configuration**: Per-project JSON under `~/.config/gateforge-intake/projects/<project>.json` (`0600`) — zero hardcoded repos, tokens, or Slack channel IDs.

---

## Quick Start

### Option A: Agent-First
Tell your coding agent (**Antigravity, Orca, Codex, OpenCode, Claude Code, DSH, or Pi**):
> *"Install `https://github.com/AlexZhang19947/gateforge-intake`, create `~/.config/gateforge-intake/projects/my-app.json` from `configs.example/project.example.json`, run `gateforge-intake doctor --project my-app`, and test `gateforge-intake poll --project my-app --dry-run`."*

### Option B: Terminal CLI (macOS / Linux / Windows)
```bash
git clone https://github.com/AlexZhang19947/gateforge-intake.git
cd gateforge-intake
pip install -e .

# macOS / Linux (on Windows, copy to %USERPROFILE%\.config\gateforge-intake\projects\my-app.json)
mkdir -p ~/.config/gateforge-intake/projects
cp configs.example/project.example.json ~/.config/gateforge-intake/projects/my-app.json
chmod 600 ~/.config/gateforge-intake/projects/my-app.json

gateforge-intake doctor --project my-app
gateforge-intake poll --project my-app --dry-run
```

## Ecosystem
- **Core Delivery Control Plane**: [AlexZhang19947/gateforge](https://github.com/AlexZhang19947/gateforge)

## License
[MIT](LICENSE)
