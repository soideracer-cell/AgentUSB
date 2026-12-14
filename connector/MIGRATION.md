# AgentUSB Migration Guide (For AI Agents)

Use this guide when the user asks you to migrate an existing script, tool, workflow, or operational guide from another project into `AgentUSB` (`D:\AgentUSB` by default, or `$env:AGENTUSB_HOME`).

---

## 0. Mandatory Guardrails

1. **Inspect first, propose before writing**: Read the source workflow/scripts and search existing AgentUSB assets (`python D:\AgentUSB\hub.py list`) before creating or modifying files. Present a concise migration plan (what goes into `tools/`, `workflows/`, `skills/`, `.runtimes/`, and what stays in the source project) and get user confirmation before writing.
2. **Never copy secrets or personal data**: Strip API keys, cookies, tokens, personal IDs, logs, caches, and private state. Declare required secrets as `env:<VAR_NAME>` dependencies or document external injection.
3. **Avoid duplicate maintenance**: Clarify with the user whether `AgentUSB` becomes the single source of truth (source project keeps a thin caller or retires the duplicate) or whether the source project remains primary (AgentUSB wraps it thinly).

---

## 1. Triage: What Goes Where?

Do not dump an entire project into `AgentUSB`. Classify each piece first:

| Source Item | Destination in `AgentUSB` | Notes |
|---|---|---|
| Generic engines, binaries, model weights (`ffmpeg`, `uv`, Whisper/TTS weights, Ollama) | `.runtimes/` or **external dependency** | Engines/models are **not** Tools. Never duplicate multi-GB weights into `tools/` or `workflows/`. |
| Shared static materials (fonts, ASS/doc templates, translation glossaries, logos/SFX, test samples) | `assets/` (`fonts/`, `templates/`, `glossaries/`, `media/`, `samples/`) | Use `AGENTUSB_ASSETS_DIR` when referencing shared static materials across workflows. |
| Single, reusable operation with clear I/O (e.g. extract audio, transcribe audio, crop image) | `tools/<slug>/` | One focused capability (`tool:<domain>.<name>`). Check `hub.py search` first to reuse existing Tools. |
| End-to-end reusable task pipeline | `workflows/<slug>/` | Orchestrates Tools, private `scripts/`, and/or Agent steps (`workflow:<domain>.<name>`). |
| Usage heuristics, parameter choices, safety rules, domain SOP | `skills/<slug>/SKILL.md` | Agent-readable guidance (`skill:<slug>`). |
| Project-specific glue, UI/chat adapters, local DBs, credentials | **Leave in source project** | Do not migrate one-off or host-bound glue into AgentUSB. |
| Existing workflow engines (e.g. `ComfyUI` JSON, `n8n` flow) | `workflows/<slug>/resources/` + thin `run.py` | Wrap the engine's native entrypoint; do **not** rewrite its internal graph in Python. |

---

## 2. Choose the Workflow Execution Mode

Pick the simplest mode that fits how the workflow actually runs:

1. **`program` (`spec.yaml` + `run.py`)**
   - Deterministic, repeatable steps with clear inputs and outputs.
   - Directly executable via `python D:\AgentUSB\hub.py run <id> --input ...`.
   - Keep workflow-only glue inside `workflows/<slug>/scripts/` instead of forcing it into public `tools/`.
2. **`agent` (`spec.yaml` + `workflow.md`)**
   - Requires AI judgment, flexible browsing/filtering, or host/MCP tools.
   - Executed by the Agent reading `workflow.md` via `hub.py describe <id>`.
3. **`hybrid` (`spec.yaml` + `workflow.md` + `scripts/` or sub-tools)**
   - Deterministic parts live in `tools/` or `workflows/<slug>/scripts/` (runnable as `program` helpers); `workflow.md` instructs the Agent on which step to run, what parameters to pass, and where AI judgment intervenes.
   - Note: `hub.py run` only executes `execution.mode: program` directly. For `agent` and `hybrid` workflows, set `execution.mode` to `agent` or `hybrid` and make `workflow.md` the primary guide.

---

## 3. Portability & Contract Requirements

### A. Paths and Environment
- **No hardcoded machine paths** (e.g. `C:\Users\...`) in `run.py` or `spec.yaml`.
- When `hub.py run` launches a `program` asset, it automatically:
  - Sets `AGENTUSB_ROOT`, `AGENTUSB_ASSETS_DIR`, `AGENTUSB_RUN_DIR`, and (if `--input` was given) `AGENTUSB_INPUT_FILE`.
  - Sets `UV_PYTHON_INSTALL_DIR` and `UV_CACHE_DIR` to `.runtimes/`.
  - Prepends `.runtimes/bin` (containing `uv.exe`, `ffmpeg.exe`, `ffprobe.exe`) to `PATH`.
  - Loads overrides from `local.env.yaml` (if present, expanding `${HUB_ROOT}`).
- If a Python asset needs third-party packages, include a minimal `pyproject.toml` (and `uv.lock` once synced). `hub.py run` will automatically execute it via `uv run --project <asset_dir> python <entry>` and rebuild `.venv` from local cache if the folder was moved.

### B. Standard CLI & JSON Output Envelope (`mode: program`)
`hub.py run` invokes `run.py` with:
```text
--input <path_to_json>   (if --input was passed to hub.py run)
--out-dir <run_dir>      (always passed; write all output artifacts here)
```

`run.py` should write artifacts into `--out-dir` and print a single JSON object to `stdout` using **absolute paths** for produced files:
```json
{
  "status": "success",
  "outputs": {
    "artifact_path": "D:\\AgentUSB\\runs\\20261214_...\\result.srt"
  },
  "warnings": [],
  "error": null
}
```
On partial failure or error, return `"status": "error"` (or `"partial"`) with a clear human-readable `"error"` string and non-zero exit code on hard failure.

### C. Dependency Declarations (`spec.yaml`)
Use formats supported by `hub.py check`:
- `ffmpeg` or `bin:ffmpeg` — binary expected in `.runtimes/bin` or `PATH`
- `env:OPENAI_API_KEY` — required environment variable
- `runtime:gpt_sovits_root` — runtime/model folder resolved via `local.env.yaml` `runtimes.<name>` or `.runtimes/models/<name>`
- `mcp:bilibili` — advisory external MCP server requirement

---

## 4. Templates

### Tool `spec.yaml` (`tools/<slug>/spec.yaml`)
```yaml
id: tool:media.extract-audio
type: tool
name: Extract Audio
version: 0.1.0
description: Extract mono 16kHz WAV audio from a local video file.
tags: [media, audio, ffmpeg]
execution:
  mode: program
  entry: run.py
inputs:
  video_path: {type: string, required: true}
  sample_rate: {type: integer, default: 16000}
outputs:
  audio_path: {type: string}
dependencies:
  - bin:ffmpeg
```

### Program Workflow `spec.yaml` (`workflows/<slug>/spec.yaml`)
```yaml
id: workflow:media.bilingual-subtitle
type: workflow
name: Bilingual Subtitle Pipeline
version: 0.1.0
description: Generate bilingual SRT subtitles from a local video file.
tags: [media, subtitle, whisper]
execution:
  mode: program
  entry: run.py
inputs:
  video_path: {type: string, required: true}
  target_lang: {type: string, default: zh}
outputs:
  subtitle_path: {type: string}
dependencies:
  - bin:ffmpeg
steps:
  - {id: extract, title: 抽取音轨, detail: ffmpeg 抽 16k 单声道 WAV, actor: script, artifact: audio.wav}
  - {id: transcribe, title: 词级转写, detail: Whisper 输出词级时间戳, actor: script, artifact: transcript.json}
  - {id: split, title: 语义重切分, detail: 按停顿标点重切字幕条, actor: script, artifact: cues.json}
  - {id: translate, title: 翻译与长度回压, detail: 分批翻译并校验长度上限, actor: model, artifact: translated.json, loop_to: translate, loop_label: 超长打回}
  - {id: render, title: 渲染双语字幕, detail: ASS 双样式渲染与封装, actor: script, artifact: mp4 / ass / srt}
  - {id: qc, title: 质检回读校验, detail: 检查越界/重叠/漏译只标不改, actor: agent, artifact: qc.json}
```

> **Human-readable Diagrams (`diagram.html`)**: Every workflow should declare `steps:` in `spec.yaml` (with `actor: script | model | agent` and `artifact`) so `hub.py index` automatically renders an offline Chinese HTML/SVG flowchart (`diagram.html`) and updates `overview.html`. If a workflow uses a hand-crafted custom `diagram.html` (without `<!-- generated-by: agentusb -->`), keep it updated whenever you modify `spec.yaml`, `run.py`, or `workflow.md` (`hub.py check` flags stale diagrams).

### Agent / Hybrid Workflow `spec.yaml` (`workflows/<slug>/spec.yaml`)
```yaml
id: workflow:research.bilibili-ai-patrol
type: workflow
name: Bilibili AI Patrol
version: 0.1.0
description: Read-only patrol of AI videos on Bilibili producing structured summaries.
tags: [bilibili, research, patrol]
execution:
  mode: hybrid
  guide: workflow.md
inputs:
  topic_keywords: {type: array, required: false}
  max_videos: {type: integer, default: 4}
outputs:
  report_markdown: {type: string}
dependencies:
  - mcp:bilibili
```

### Minimal `run.py` Boilerplate
```python
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to JSON input file")
    parser.add_argument("--out-dir", required=True, help="Output directory for artifacts")
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Implement capability logic here and return absolute artifact paths.
    result = {
        "status": "success",
        "outputs": {"out_dir": str(out_dir), "echo": payload},
        "warnings": [],
        "error": None,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

---

## 5. Verification Checklist (Required After Every Migration)

1. Rebuild the catalog and sync diagrams:
   ```powershell
   python D:\AgentUSB\hub.py index
   ```
2. Verify discovery, contract rendering, and human-readable diagram:
   ```powershell
   python D:\AgentUSB\hub.py search "<keyword>"
   python D:\AgentUSB\hub.py describe <asset_id>
   python D:\AgentUSB\hub.py view <workflow_id> --no-open
   ```
3. Verify dependencies:
   ```powershell
   python D:\AgentUSB\hub.py check <asset_id>
   ```
4. Smoke-test execution:
   - For `program` assets: run `python D:\AgentUSB\hub.py run <asset_id> --input '<json>'` and verify the output JSON and generated artifact files in `runs/`.
   - For `agent` / `hybrid` assets: verify `workflow.md` references valid asset IDs and all required sub-scripts run cleanly.
5. Keep `AgentUSB` clean: delete any temporary scratch inputs and ensure no secrets or cache files leaked into asset folders.
