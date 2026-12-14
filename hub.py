"""AgentUSB thin hub CLI for progressive asset discovery, validation, and execution."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any
import webbrowser

HUB_ROOT = Path(__file__).resolve().parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from diagram import (  # noqa: E402
    check_diagram_freshness,
    render_hub_overview,
    render_workflow_diagram,
    resolve_diagram_path,
)

ASSET_KINDS = ("tool", "workflow", "skill")


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass


def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    escaped = False
    for ch in text:
        if escaped:
            current.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_double:
            current.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "{[":
                depth += 1
            elif ch in "}]":
                depth = max(0, depth - 1)
            elif ch == sep and depth == 0:
                parts.append("".join(current).strip())
                current = []
                continue
        current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        inner = val[1:-1]
        if val.startswith('"'):
            return inner.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        return inner.replace("''", "'")
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        return [_parse_scalar(item) for item in _split_top_level(inner)] if inner else []
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        if not inner:
            return {}
        out: dict[str, Any] = {}
        for item in _split_top_level(inner):
            if ":" not in item:
                continue
            k, v = item.split(":", 1)
            out[str(_parse_scalar(k))] = _parse_scalar(v)
        return out
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val


def _prepare_yaml_lines(text: str) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        if raw_line.strip() in ("---", "..."):
            continue
        cleaned = _strip_inline_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))
    return lines


def _split_key_value(content: str) -> tuple[str, str]:
    in_single = False
    in_double = False
    for idx, ch in enumerate(content):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if idx + 1 == len(content) or content[idx + 1].isspace():
                return str(_parse_scalar(content[:idx])), content[idx + 1 :].strip()
    raise ValueError(f"Invalid YAML mapping line: {content}")


def _parse_yaml_block(lines: list[tuple[int, str]], index: int, indent: int) -> tuple[Any, int]:
    if index >= len(lines):
        return {}, index
    if lines[index][1].startswith("- ") or lines[index][1] == "-":
        return _parse_yaml_list(lines, index, indent)
    return _parse_yaml_dict(lines, index, indent)


def _parse_yaml_list(lines: list[tuple[int, str]], index: int, indent: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    while index < len(lines):
        cur_indent, content = lines[index]
        if cur_indent < indent or not (content.startswith("- ") or content == "-"):
            break
        if cur_indent > indent:
            raise ValueError(f"Unexpected indentation in YAML list near: {content}")
        rest = content[1:].strip()
        index += 1
        if not rest:
            if index < len(lines) and lines[index][0] > indent:
                val, index = _parse_yaml_block(lines, index, lines[index][0])
                items.append(val)
            else:
                items.append(None)
            continue
        if ":" in rest and not rest.startswith(("{", "[", '"', "'")):
            try:
                k, v = _split_key_value(rest)
                obj: dict[str, Any] = {}
                if v:
                    obj[k] = _parse_scalar(v)
                elif index < len(lines) and lines[index][0] > indent:
                    obj[k], index = _parse_yaml_block(lines, index, lines[index][0])
                else:
                    obj[k] = None
                if index < len(lines) and lines[index][0] > indent:
                    extra, index = _parse_yaml_dict(lines, index, lines[index][0])
                    obj.update(extra)
                items.append(obj)
                continue
            except ValueError:
                pass
        items.append(_parse_scalar(rest))
    return items, index


def _parse_yaml_dict(lines: list[tuple[int, str]], index: int, indent: int) -> tuple[dict[str, Any], int]:
    mapping: dict[str, Any] = {}
    while index < len(lines):
        cur_indent, content = lines[index]
        if cur_indent < indent:
            break
        if cur_indent > indent:
            raise ValueError(f"Unexpected indentation in YAML mapping near: {content}")
        if content.startswith("- ") or content == "-":
            break
        key, rest = _split_key_value(content)
        index += 1
        if rest:
            mapping[key] = _parse_scalar(rest)
        elif index < len(lines) and lines[index][0] > indent:
            val, index = _parse_yaml_block(lines, index, lines[index][0])
            mapping[key] = val
        else:
            mapping[key] = {}
    return mapping, index


def parse_yaml_text(text: str) -> Any:
    """Parse YAML using PyYAML if installed, falling back to a built-in subset parser."""
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(text)
        return {} if loaded is None else loaded
    except ImportError:
        stripped = text.strip()
        if not stripped:
            return {}
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                pass
        lines = _prepare_yaml_lines(text)
        if not lines:
            return {}
        parsed, _ = _parse_yaml_block(lines, 0, lines[0][0])
        return parsed


def load_yaml_file(path: Path) -> dict[str, Any]:
    data = parse_yaml_text(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected top-level mapping in {path}")
    return data


def parse_markdown_frontmatter(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", text, flags=re.DOTALL)
    if not match:
        return {}, text
    meta = parse_yaml_text(match.group(1))
    return (meta if isinstance(meta, dict) else {}), match.group(2)


def expand_hub_vars(value: str) -> str:
    return value.replace("${HUB_ROOT}", str(HUB_ROOT))


def load_hub_config() -> dict[str, Any]:
    cfg_path = HUB_ROOT / "hub.yaml"
    defaults: dict[str, Any] = {
        "schema_version": 1,
        "name": "AgentUSB",
        "paths": {
            "tools": "tools",
            "workflows": "workflows",
            "skills": "skills",
            "assets": "assets",
            "runs": "runs",
            "runtimes": ".runtimes",
            "runtimes_bin": ".runtimes/bin",
            "uv_python": ".runtimes/python",
            "uv_cache": ".runtimes/uv-cache",
            "models": ".runtimes/models",
            "catalog": "catalog.json",
        },
    }
    if not cfg_path.is_file():
        return defaults
    loaded = load_yaml_file(cfg_path)
    merged = {**defaults, **loaded}
    merged["paths"] = {**defaults["paths"], **(loaded.get("paths") or {})}
    return merged


def load_local_env() -> dict[str, Any]:
    local_path = HUB_ROOT / "local.env.yaml"
    if not local_path.is_file():
        return {"env": {}, "runtimes": {}}
    loaded = load_yaml_file(local_path)
    env_map = {str(k): expand_hub_vars(str(v)) for k, v in (loaded.get("env") or {}).items() if v is not None}
    rt_map = {str(k): expand_hub_vars(str(v)) for k, v in (loaded.get("runtimes") or {}).items() if v is not None}
    return {"env": env_map, "runtimes": rt_map}


def resolve_hub_path(hub_cfg: dict[str, Any], key: str) -> Path:
    rel = hub_cfg["paths"][key]
    p = Path(rel)
    return p if p.is_absolute() else (HUB_ROOT / p)


def build_runtime_env(hub_cfg: dict[str, Any], local_env: dict[str, Any], extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    bin_dir = resolve_hub_path(hub_cfg, "runtimes_bin")
    uv_python_dir = resolve_hub_path(hub_cfg, "uv_python")
    uv_cache_dir = resolve_hub_path(hub_cfg, "uv_cache")

    env["AGENTUSB_ROOT"] = str(HUB_ROOT)
    env["AGENTUSB_ASSETS_DIR"] = str(resolve_hub_path(hub_cfg, "assets"))
    env["UV_PYTHON_INSTALL_DIR"] = str(uv_python_dir)
    env["UV_CACHE_DIR"] = str(uv_cache_dir)
    if bin_dir.is_dir():
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    for k, v in local_env["env"].items():
        env[k] = v
    if extra:
        env.update(extra)
    return env


def _normalize_dependencies(raw_deps: Any) -> list[dict[str, Any]]:
    deps: list[dict[str, Any]] = []
    if not isinstance(raw_deps, list):
        return deps
    for item in raw_deps:
        if isinstance(item, str):
            if ":" in item:
                kind, target = item.split(":", 1)
                deps.append({"kind": kind.strip(), "name": target.strip()})
            else:
                deps.append({"kind": "bin", "name": item.strip()})
        elif isinstance(item, dict):
            deps.append(dict(item))
    return deps


def _scan_spec_dir(base_dir: Path, expected_type: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not base_dir.is_dir():
        return records
    for child in sorted(base_dir.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        spec_path = child / "spec.yaml"
        skill_path = child / "SKILL.md"
        if expected_type == "skill":
            if not skill_path.is_file() and not spec_path.is_file():
                continue
            spec = load_yaml_file(spec_path) if spec_path.is_file() else {}
            fm, _ = parse_markdown_frontmatter(skill_path) if skill_path.is_file() else ({}, "")
            merged = {**fm, **spec}
            asset_id = str(merged.get("id") or f"skill:{child.name}")
            name = str(merged.get("name") or child.name)
            description = str(merged.get("description") or "").strip()
            mode = "agent"
        else:
            if not spec_path.is_file():
                continue
            merged = load_yaml_file(spec_path)
            asset_id = str(merged.get("id") or f"{expected_type}:{child.name}")
            name = str(merged.get("name") or child.name)
            description = str(merged.get("description") or "").strip()
            execution = merged.get("execution") or {}
            mode = str(execution.get("mode") or ("program" if (child / "run.py").is_file() else "agent"))

        tags = merged.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        rel_dir = child.relative_to(HUB_ROOT).as_posix()
        diag_rel: str | None = None
        if expected_type == "workflow":
            diag_path = resolve_diagram_path(child, merged)
            if diag_path.is_file():
                diag_rel = diag_path.relative_to(HUB_ROOT).as_posix()
        records.append(
            {
                "id": asset_id,
                "type": str(merged.get("type") or expected_type),
                "name": name,
                "version": str(merged.get("version") or "0.1.0"),
                "description": description,
                "tags": [str(t) for t in tags],
                "mode": mode,
                "dir": rel_dir,
                "spec": spec_path.relative_to(HUB_ROOT).as_posix() if spec_path.is_file() else None,
                "guide": (
                    (child / "workflow.md").relative_to(HUB_ROOT).as_posix()
                    if (child / "workflow.md").is_file()
                    else (skill_path.relative_to(HUB_ROOT).as_posix() if skill_path.is_file() else None)
                ),
                "diagram": diag_rel,
                "dependencies": _normalize_dependencies(merged.get("dependencies")),
            }
        )
    return records


def _sync_workflow_diagrams(
    assets: list[dict[str, Any]], *, force: bool = False, target_id: str | None = None
) -> list[dict[str, Any]]:
    rendered: list[dict[str, Any]] = []
    for asset in assets:
        if asset.get("type") != "workflow":
            continue
        if target_id and asset["id"] != target_id:
            continue
        spec_path = HUB_ROOT / asset["spec"] if asset.get("spec") else None
        spec = load_yaml_file(spec_path) if spec_path and spec_path.is_file() else {}
        diag_path, written = render_workflow_diagram(asset, spec, HUB_ROOT, force=force)
        rel_diag = diag_path.relative_to(HUB_ROOT).as_posix()
        asset["diagram"] = rel_diag
        rendered.append({"id": asset["id"], "diagram": rel_diag, "written": written})
    return rendered


def build_catalog(hub_cfg: dict[str, Any]) -> dict[str, Any]:
    assets: list[dict[str, Any]] = []
    assets.extend(_scan_spec_dir(resolve_hub_path(hub_cfg, "tools"), "tool"))
    assets.extend(_scan_spec_dir(resolve_hub_path(hub_cfg, "workflows"), "workflow"))
    assets.extend(_scan_spec_dir(resolve_hub_path(hub_cfg, "skills"), "skill"))
    assets.sort(key=lambda a: a["id"])

    seen_ids: set[str] = set()
    for asset in assets:
        if asset["id"] in seen_ids:
            raise ValueError(f"Duplicate asset id detected: {asset['id']}")
        seen_ids.add(asset["id"])

    _sync_workflow_diagrams(assets, force=False)

    catalog = {
        "schema_version": 1,
        "hub_name": hub_cfg.get("name", "AgentUSB"),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "count": len(assets),
        "assets": assets,
    }
    catalog_path = resolve_hub_path(hub_cfg, "catalog")
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    render_hub_overview(catalog, HUB_ROOT, assets_dir=resolve_hub_path(hub_cfg, "assets"))
    return catalog


def load_catalog(hub_cfg: dict[str, Any]) -> dict[str, Any]:
    catalog_path = resolve_hub_path(hub_cfg, "catalog")
    if not catalog_path.is_file():
        return build_catalog(hub_cfg)
    return json.loads(catalog_path.read_text(encoding="utf-8"))


def find_asset(catalog: dict[str, Any], asset_id: str) -> dict[str, Any]:
    for asset in catalog.get("assets", []):
        if asset["id"] == asset_id:
            return asset
    raise KeyError(f"Asset not found: {asset_id}")


def _search_score(asset: dict[str, Any], terms: list[str]) -> int:
    haystack_id = asset["id"].lower()
    haystack_name = asset.get("name", "").lower()
    haystack_desc = asset.get("description", "").lower()
    haystack_tags = " ".join(asset.get("tags", [])).lower()
    score = 0
    for term in terms:
        if term in haystack_id:
            score += 5
        elif term in haystack_name:
            score += 4
        elif term in haystack_tags:
            score += 3
        elif term in haystack_desc:
            score += 2
        else:
            return 0
    return score


def _check_hub_health(hub_cfg: dict[str, Any], local_env: dict[str, Any]) -> dict[str, Any]:
    bin_dir = resolve_hub_path(hub_cfg, "runtimes_bin")
    env = build_runtime_env(hub_cfg, local_env)
    path_str = env.get("PATH", "")

    binaries: dict[str, Any] = {}
    for name in ("uv", "ffmpeg", "ffprobe", "python"):
        resolved = shutil.which(name, path=path_str)
        binaries[name] = {
            "ok": resolved is not None,
            "path": resolved,
            "bundled": bool(resolved and Path(resolved).resolve().is_relative_to(bin_dir.resolve())) if bin_dir.is_dir() else False,
        }

    dirs: dict[str, Any] = {}
    for key in ("tools", "workflows", "skills", "assets", "runs", "runtimes", "uv_python", "uv_cache", "models"):
        p = resolve_hub_path(hub_cfg, key)
        dirs[key] = {"path": str(p), "exists": p.is_dir()}

    return {
        "hub_root": str(HUB_ROOT),
        "local_env_present": (HUB_ROOT / "local.env.yaml").is_file(),
        "binaries": binaries,
        "directories": dirs,
        "ok": binaries["uv"]["ok"] and all(v["exists"] for v in dirs.values()),
    }


def _check_asset_dependencies(
    asset: dict[str, Any], hub_cfg: dict[str, Any], local_env: dict[str, Any]
) -> dict[str, Any]:
    env = build_runtime_env(hub_cfg, local_env)
    path_str = env.get("PATH", "")
    results: list[dict[str, Any]] = []
    all_ok = True

    for dep in asset.get("dependencies", []):
        kind = str(dep.get("kind", "bin"))
        name = str(dep.get("name", ""))
        if kind == "bin":
            resolved = shutil.which(name, path=path_str)
            ok = resolved is not None
            results.append({"kind": kind, "name": name, "ok": ok, "resolved": resolved})
            if not ok:
                all_ok = False
        elif kind == "env":
            ok = bool(env.get(name))
            results.append({"kind": kind, "name": name, "ok": ok})
            if not ok:
                all_ok = False
        elif kind == "runtime":
            rt_val = local_env["runtimes"].get(name) or str(resolve_hub_path(hub_cfg, "models") / name)
            ok = Path(rt_val).exists()
            results.append({"kind": kind, "name": name, "ok": ok, "path": rt_val})
            if not ok:
                all_ok = False
        else:
            # External declarations (e.g. mcp:bilibili) are advisory rather than verifiable on PATH.
            results.append({"kind": kind, "name": name, "ok": True, "advisory": True})

    asset_dir = HUB_ROOT / asset["dir"]
    uv_exe = shutil.which("uv", path=path_str)
    if (asset_dir / "pyproject.toml").is_file() and uv_exe is None:
        all_ok = False
        results.append({"kind": "bin", "name": "uv", "ok": False, "resolved": None})

    if asset.get("type") == "workflow":
        spec = load_yaml_file(HUB_ROOT / asset["spec"]) if asset.get("spec") else {}
        diag_path = resolve_diagram_path(asset_dir, spec)
        fresh = check_diagram_freshness(asset_dir, diag_path)
        diag_ok = fresh["exists"] and not fresh["stale"]
        if not diag_ok:
            all_ok = False
        results.append(
            {
                "kind": "diagram",
                "name": diag_path.relative_to(HUB_ROOT).as_posix() if diag_path.is_relative_to(HUB_ROOT) else str(diag_path),
                "ok": diag_ok,
                "mode": fresh["mode"],
                "reason": fresh["reason"],
            }
        )

    return {"asset_id": asset["id"], "ok": all_ok, "checks": results}


def _ensure_uv_venv_healthy(asset_dir: Path, uv_exe: str, env: dict[str, str]) -> None:
    """Rebuild an asset's .venv from local cache if its recorded base path became stale after folder relocation."""
    venv_dir = asset_dir / ".venv"
    cfg_file = venv_dir / "pyvenv.cfg"
    if not cfg_file.is_file():
        return
    cfg_text = cfg_file.read_text(encoding="utf-8", errors="replace")
    uv_python_dir = Path(env["UV_PYTHON_INSTALL_DIR"]).resolve()
    stale = False
    for line in cfg_text.splitlines():
        if line.lower().startswith("home"):
            _, _, home_val = line.partition("=")
            home_path = Path(home_val.strip())
            if not home_path.exists():
                stale = True
            elif uv_python_dir.exists() and ".runtimes" in str(home_path) and not home_path.resolve().is_relative_to(uv_python_dir):
                stale = True
    if not stale:
        return
    shutil.rmtree(venv_dir, ignore_errors=True)
    offline_cmd = [uv_exe, "sync", "--project", str(asset_dir), "--offline"]
    res = subprocess.run(offline_cmd, cwd=str(asset_dir), env=env, capture_output=True, text=True)
    if res.returncode != 0:
        subprocess.run([uv_exe, "sync", "--project", str(asset_dir)], cwd=str(asset_dir), env=env, check=True)


def _load_input_payload(raw_input: str | None) -> tuple[Path | None, dict[str, Any] | None]:
    if not raw_input:
        return None, None
    candidate = Path(raw_input)
    if candidate.is_file():
        return candidate.resolve(), json.loads(candidate.read_text(encoding="utf-8"))
    if raw_input.lstrip().startswith("{"):
        return None, json.loads(raw_input)
    raise FileNotFoundError(f"Input file not found and not valid inline JSON: {raw_input}")


def _cmd_index(args: argparse.Namespace, hub_cfg: dict[str, Any], _local_env: dict[str, Any]) -> int:
    catalog = build_catalog(hub_cfg)
    if args.json:
        print(json.dumps(catalog, ensure_ascii=False, indent=2))
    else:
        print(f"Indexed {catalog['count']} asset(s) into {resolve_hub_path(hub_cfg, 'catalog')}")
    return 0


def _cmd_list(args: argparse.Namespace, hub_cfg: dict[str, Any], _local_env: dict[str, Any]) -> int:
    catalog = load_catalog(hub_cfg)
    assets = catalog.get("assets", [])
    if args.type:
        assets = [a for a in assets if a.get("type") == args.type]
    if args.json:
        print(json.dumps({"count": len(assets), "assets": assets}, ensure_ascii=False, indent=2))
        return 0
    if not assets:
        print("No assets indexed yet. Add assets under tools/, workflows/, or skills/ and run `hub.py index`.")
        return 0
    for a in assets:
        print(f"{a['id']}\t[{a['type']}/{a['mode']}]\t{a['description']}")
    return 0


def _cmd_search(args: argparse.Namespace, hub_cfg: dict[str, Any], _local_env: dict[str, Any]) -> int:
    catalog = load_catalog(hub_cfg)
    terms = [t.lower() for t in args.query.split() if t.strip()]
    matched: list[tuple[int, dict[str, Any]]] = []
    for asset in catalog.get("assets", []):
        if args.type and asset.get("type") != args.type:
            continue
        score = _search_score(asset, terms) if terms else 1
        if score > 0:
            matched.append((score, asset))
    matched.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    results = [pair[1] for pair in matched]
    if args.json:
        print(json.dumps({"query": args.query, "count": len(results), "assets": results}, ensure_ascii=False, indent=2))
        return 0
    if not results:
        print(f"No assets matched query: {args.query}")
        return 0
    for a in results:
        print(f"{a['id']}\t[{a['type']}/{a['mode']}]\t{a['description']}")
    return 0


def _cmd_describe(args: argparse.Namespace, hub_cfg: dict[str, Any], _local_env: dict[str, Any]) -> int:
    catalog = load_catalog(hub_cfg)
    asset = find_asset(catalog, args.id)
    asset_dir = HUB_ROOT / asset["dir"]
    spec_data = load_yaml_file(HUB_ROOT / asset["spec"]) if asset.get("spec") else {}
    guide_text = (HUB_ROOT / asset["guide"]).read_text(encoding="utf-8") if asset.get("guide") else None
    payload = {
        "asset": asset,
        "abs_dir": str(asset_dir),
        "spec": spec_data,
        "guide_markdown": guide_text,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(f"ID: {asset['id']} ({asset['type']}, mode={asset['mode']}, v{asset['version']})")
    print(f"Dir: {asset_dir}")
    print(f"Description: {asset['description']}")
    if spec_data:
        print("\n--- Contract (spec.yaml) ---")
        print(json.dumps(spec_data, ensure_ascii=False, indent=2))
    if guide_text:
        print(f"\n--- Guide ({asset['guide']}) ---")
        print(guide_text.rstrip())
    return 0


def _cmd_check(args: argparse.Namespace, hub_cfg: dict[str, Any], local_env: dict[str, Any]) -> int:
    if not args.id:
        health = _check_hub_health(hub_cfg, local_env)
        if args.json:
            print(json.dumps(health, ensure_ascii=False, indent=2))
        else:
            print(f"Hub Root: {health['hub_root']} (ok={health['ok']})")
            for name, info in health["binaries"].items():
                status = "OK" if info["ok"] else "MISSING"
                tag = " [bundled]" if info["bundled"] else ""
                print(f"  bin {name}: {status}{tag} -> {info['path']}")
            for key, info in health["directories"].items():
                print(f"  dir {key}: {'OK' if info['exists'] else 'MISSING'} -> {info['path']}")
        return 0 if health["ok"] else 1

    catalog = load_catalog(hub_cfg)
    asset = find_asset(catalog, args.id)
    report = _check_asset_dependencies(asset, hub_cfg, local_env)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Check {report['asset_id']}: {'OK' if report['ok'] else 'FAILED'}")
        for item in report["checks"]:
            suffix = f" ({item['reason']})" if item.get("reason") else ""
            print(f"  [{item['kind']}] {item['name']}: {'OK' if item['ok'] else 'WARN/MISSING'}{suffix}")
    return 0 if report["ok"] else 1


def _cmd_render(args: argparse.Namespace, hub_cfg: dict[str, Any], _local_env: dict[str, Any]) -> int:
    catalog = load_catalog(hub_cfg)
    assets = catalog.get("assets", [])
    if args.id:
        find_asset(catalog, args.id)
    rendered = _sync_workflow_diagrams(assets, force=args.force, target_id=args.id)
    catalog_path = resolve_hub_path(hub_cfg, "catalog")
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    overview_path = render_hub_overview(catalog, HUB_ROOT, assets_dir=resolve_hub_path(hub_cfg, "assets"))
    payload = {"overview": str(overview_path), "rendered": rendered}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Overview: {overview_path}")
        for item in rendered:
            state = "updated" if item["written"] else "preserved (custom)"
            print(f"  {item['id']} -> {item['diagram']} [{state}]")
    return 0


def _cmd_view(args: argparse.Namespace, hub_cfg: dict[str, Any], _local_env: dict[str, Any]) -> int:
    catalog = load_catalog(hub_cfg)
    if not args.id:
        target = render_hub_overview(catalog, HUB_ROOT, assets_dir=resolve_hub_path(hub_cfg, "assets"))
    else:
        asset = find_asset(catalog, args.id)
        if asset.get("type") != "workflow":
            raise ValueError(f"Only workflow assets have flow diagrams (got type='{asset.get('type')}').")
        asset_dir = HUB_ROOT / asset["dir"]
        spec = load_yaml_file(HUB_ROOT / asset["spec"]) if asset.get("spec") else {}
        target = resolve_diagram_path(asset_dir, spec)
        if not target.is_file():
            target, _ = render_workflow_diagram(asset, spec, HUB_ROOT, force=False)
    if not args.no_open:
        webbrowser.open(target.resolve().as_uri())
    if args.json:
        print(json.dumps({"path": str(target), "opened": not args.no_open}, ensure_ascii=False, indent=2))
    else:
        print(f"Diagram: {target}")
    return 0


def _cmd_run(args: argparse.Namespace, hub_cfg: dict[str, Any], local_env: dict[str, Any]) -> int:
    catalog = load_catalog(hub_cfg)
    asset = find_asset(catalog, args.id)
    asset_dir = HUB_ROOT / asset["dir"]
    spec = load_yaml_file(HUB_ROOT / asset["spec"]) if asset.get("spec") else {}
    execution = spec.get("execution") or {}
    mode = str(execution.get("mode") or asset.get("mode") or "agent")

    if mode != "program":
        result = {
            "status": "error",
            "outputs": {},
            "warnings": [],
            "error": (
                f"Asset '{asset['id']}' has execution.mode='{mode}', which is not directly runnable via `hub run`. "
                f"Run `hub describe {asset['id']}` and follow its guide."
            ),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    entry_rel = str(execution.get("entry") or "run.py")
    entry_path = (asset_dir / entry_rel).resolve()
    if not entry_path.is_file():
        result = {
            "status": "error",
            "outputs": {},
            "warnings": [],
            "error": f"Execution entry not found: {entry_path}",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1

    if args.out_dir:
        run_dir = Path(args.out_dir).resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", asset["id"])
        run_dir = (resolve_hub_path(hub_cfg, "runs") / f"{stamp}_{safe_id}").resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    input_file, input_obj = _load_input_payload(args.input)
    if input_obj is not None and input_file is None:
        input_file = run_dir / "_input.json"
        input_file.write_text(json.dumps(input_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    extra_env: dict[str, str] = {"AGENTUSB_RUN_DIR": str(run_dir)}
    if input_file is not None:
        extra_env["AGENTUSB_INPUT_FILE"] = str(input_file)
    env = build_runtime_env(hub_cfg, local_env, extra=extra_env)

    uv_exe = shutil.which("uv", path=env.get("PATH", ""))
    if entry_path.suffix == ".py":
        if (asset_dir / "pyproject.toml").is_file() and uv_exe:
            _ensure_uv_venv_healthy(asset_dir, uv_exe, env)
            cmd = [uv_exe, "run", "--project", str(asset_dir), "python", str(entry_path)]
        else:
            cmd = [sys.executable, str(entry_path)]
    elif entry_path.suffix in (".ps1",):
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(entry_path)]
    else:
        cmd = [str(entry_path)]

    if input_file is not None:
        cmd.extend(["--input", str(input_file)])
    cmd.extend(["--out-dir", str(run_dir)])
    if args.extra_args:
        cmd.extend(args.extra_args)

    proc = subprocess.run(cmd, cwd=str(asset_dir), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()

    try:
        parsed = json.loads(stdout) if stdout else {}
        if isinstance(parsed, dict) and "status" in parsed:
            print(json.dumps(parsed, ensure_ascii=False, indent=2))
            return proc.returncode
    except json.JSONDecodeError:
        pass

    envelope = {
        "status": "success" if proc.returncode == 0 else "error",
        "outputs": {"run_dir": str(run_dir), "stdout": stdout} if stdout else {"run_dir": str(run_dir)},
        "warnings": [],
        "error": None if proc.returncode == 0 else (stderr or f"Exited with code {proc.returncode}"),
    }
    print(json.dumps(envelope, ensure_ascii=False, indent=2))
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hub", description="AgentUSB capability hub CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", help="Scan assets and rebuild catalog.json")
    p_index.add_argument("--json", action="store_true", help="Output catalog JSON")

    p_list = sub.add_parser("list", help="List indexed assets")
    p_list.add_argument("--type", choices=ASSET_KINDS, help="Filter by asset type")
    p_list.add_argument("--json", action="store_true", help="Output JSON")

    p_search = sub.add_parser("search", help="Search assets by keyword")
    p_search.add_argument("query", help="Space-separated search terms")
    p_search.add_argument("--type", choices=ASSET_KINDS, help="Filter by asset type")
    p_search.add_argument("--json", action="store_true", help="Output JSON")

    p_describe = sub.add_parser("describe", help="Show full contract and guide for an asset")
    p_describe.add_argument("id", help="Asset identifier")
    p_describe.add_argument("--json", action="store_true", help="Output JSON")

    p_check = sub.add_parser("check", help="Check hub runtimes or an asset's dependencies")
    p_check.add_argument("id", nargs="?", help="Optional asset identifier")
    p_check.add_argument("--json", action="store_true", help="Output JSON")

    p_render = sub.add_parser("render", help="Render workflow HTML diagrams and hub overview")
    p_render.add_argument("id", nargs="?", help="Optional workflow identifier")
    p_render.add_argument("--force", action="store_true", help="Overwrite custom diagram.html")
    p_render.add_argument("--json", action="store_true", help="Output JSON")

    p_view = sub.add_parser("view", help="Open hub overview or a workflow diagram in browser")
    p_view.add_argument("id", nargs="?", help="Optional workflow identifier")
    p_view.add_argument("--no-open", action="store_true", help="Print path without launching browser")
    p_view.add_argument("--json", action="store_true", help="Output JSON")

    p_run = sub.add_parser("run", help="Execute a program-mode Tool or Workflow")
    p_run.add_argument("id", help="Asset identifier")
    p_run.add_argument("--input", help="Path to JSON input file or inline JSON object")
    p_run.add_argument("--out-dir", help="Explicit output directory for run artifacts")
    p_run.add_argument("extra_args", nargs=argparse.REMAINDER, help="Extra arguments forwarded after --")

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "extra_args", None) and args.extra_args[0] == "--":
        args.extra_args = args.extra_args[1:]

    hub_cfg = load_hub_config()
    local_env = load_local_env()

    handlers = {
        "index": _cmd_index,
        "list": _cmd_list,
        "search": _cmd_search,
        "describe": _cmd_describe,
        "check": _cmd_check,
        "render": _cmd_render,
        "view": _cmd_view,
        "run": _cmd_run,
    }
    try:
        return handlers[args.command](args, hub_cfg, local_env)
    except (KeyError, FileNotFoundError, ValueError) as exc:
        print(json.dumps({"status": "error", "outputs": {}, "warnings": [], "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
