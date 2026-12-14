---
name: agentusb
description: Discover, inspect, validate, and invoke personal reusable Tools, Workflows, and Skills stored in the portable AgentUSB hub (D:\AgentUSB). Use when the user asks to reuse personal capabilities, check available AgentUSB assets, or run a cross-project workflow.
---

# AgentUSB Thin Connector

AgentUSB is the user's portable personal capability hub. Locate the hub via `$env:AGENTUSB_HOME` if set, otherwise default to `D:\AgentUSB`.

## Core Rules

1. **Progressive disclosure only**: Never read or preload all files under `tools/`, `workflows/`, or `skills/` into context. Always query `hub.py` first.
2. **User-controlled writes**: Do not modify, overwrite, or add shared assets inside `AgentUSB` without explicit user approval.
3. **Preserve external independence**: AgentUSB complements your native tools, terminal, and MCP servers. Do not force external apps into AgentUSB.
4. **Shared static materials live in `assets/`**: When a Tool or Workflow needs reusable fonts, subtitle/report templates, translation glossaries, media overlays, or smoke-test samples, resolve them under `D:\AgentUSB\assets\` (`$env:AGENTUSB_ASSETS_DIR` during `hub run`) rather than hardcoding machine paths or duplicating copies inside each asset.

## Discovery & Execution Workflow

1. **Locate hub CLI**:
   `python D:\AgentUSB\hub.py` (or `D:\AgentUSB\hub.cmd`)
2. **Discover relevant assets**:
   - Browse all: `python D:\AgentUSB\hub.py list [--type tool|workflow|skill]`
   - Search by keyword: `python D:\AgentUSB\hub.py search "<keywords>"`
3. **Inspect before invoking**:
   - Read contract and guide: `python D:\AgentUSB\hub.py describe <asset_id>`
   - Verify dependencies: `python D:\AgentUSB\hub.py check <asset_id>`
4. **Execute according to mode**:
   - **`execution.mode == program`**: Run via `python D:\AgentUSB\hub.py run <asset_id> --input '<json_or_path>'` and parse the returned JSON envelope (`status`, `outputs`, `warnings`, `error`).
   - **`execution.mode == agent` / `hybrid` / `skill`**: Read the `guide_markdown` (`workflow.md` or `SKILL.md`) returned by `describe` and follow its steps using your native tools, MCP tools, or referenced `hub run` sub-tools.

## Maintaining the Index & Human-Readable Diagrams

Whenever an asset is added or its metadata/steps change, rebuild `catalog.json` and sync workflow diagrams (`diagram.html` + `overview.html`):
```powershell
python D:\AgentUSB\hub.py index
```

For workflows, always keep `steps:` in `spec.yaml` (or custom `diagram.html`) up to date whenever workflow steps, inputs, or outputs change. Never read `diagram.html` or `overview.html` into context unless the user specifically asks you to edit or inspect a visual diagram.

## Migrating Existing Workflows or Tools

When the user asks to migrate an existing script, workflow, or guide from another project into AgentUSB, read [MIGRATION.md](MIGRATION.md) in this same connector directory first and follow its triage, portability, and verification checklist.
