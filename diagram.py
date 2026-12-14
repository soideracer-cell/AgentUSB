"""Offline HTML/SVG diagram generator and freshness checker for AgentUSB."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

AUTO_MARKER = "<!-- generated-by: agentusb -->"

MODE_LABELS = {
    "program": "程序自动",
    "agent": "助手执行",
    "hybrid": "混合编排",
}

ASSET_SUBDIR_LABELS = {
    "fonts": ("字体包", "字幕与排版共用的中英文字体"),
    "templates": ("排版模板", "字幕样式、文档或页面结构模板"),
    "glossaries": ("术语词表", "翻译专有名词与统一译法对照表"),
    "media": ("音画素材", "片头片尾、水印图标与提示音效"),
    "samples": ("测试样本", "用于新环境一键体检的小视频与音频"),
}


def is_auto_generated(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:512]
    except OSError:
        return False
    return AUTO_MARKER in head


def resolve_diagram_path(asset_dir: Path, spec: dict[str, Any]) -> Path:
    custom_rel = spec.get("diagram")
    if isinstance(custom_rel, str) and custom_rel.strip():
        return (asset_dir / custom_rel.strip()).resolve()
    return (asset_dir / "diagram.html").resolve()


def check_diagram_freshness(asset_dir: Path, diagram_path: Path | None) -> dict[str, Any]:
    """Check whether a workflow diagram exists and whether custom diagrams lag behind source edits."""
    if diagram_path is None or not diagram_path.is_file():
        return {"exists": False, "mode": "missing", "stale": True, "reason": "尚未生成流程图"}

    auto = is_auto_generated(diagram_path)
    diag_mtime = diagram_path.stat().st_mtime
    watched: list[Path] = []
    for name in ("spec.yaml", "run.py", "workflow.md"):
        p = asset_dir / name
        if p.is_file():
            watched.append(p)
    scripts_dir = asset_dir / "scripts"
    if scripts_dir.is_dir():
        watched.extend(p for p in scripts_dir.rglob("*") if p.is_file())

    newer = [p.name for p in watched if p.stat().st_mtime > diag_mtime + 1.0]
    if auto:
        return {
            "exists": True,
            "mode": "auto",
            "stale": bool(newer),
            "reason": f"源定义已更新 ({', '.join(newer)})，建议运行 hub.py index 刷新" if newer else None,
        }
    return {
        "exists": True,
        "mode": "custom",
        "stale": bool(newer),
        "reason": f"手工流程图可能已过期，以下文件更新更晚: {', '.join(newer)}" if newer else None,
    }


def _truncate_text(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)] + "…"


def _is_semantic_actor(actor: str) -> bool:
    return actor.strip().lower() in {"model", "agent", "ai", "llm", "hybrid", "semantic"}


def _actor_label(actor: str) -> str:
    low = actor.strip().lower()
    if low in {"model", "llm"}:
        return "本地/外部模型"
    if low in {"agent", "ai"}:
        return "助手决策"
    if low == "hybrid":
        return "人机协同"
    return "确定性脚本"


def _normalize_steps(asset: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    raw_steps = spec.get("steps")
    if isinstance(raw_steps, list) and raw_steps:
        normalized: list[dict[str, Any]] = []
        id_to_index: dict[str, int] = {}
        for idx, item in enumerate(raw_steps, start=1):
            if isinstance(item, str):
                step_obj: dict[str, Any] = {"title": item, "detail": "", "actor": "script", "artifact": ""}
            elif isinstance(item, dict):
                step_obj = dict(item)
            else:
                continue
            step_id = str(step_obj.get("id") or idx)
            id_to_index[step_id] = idx
            normalized.append(
                {
                    "index": idx,
                    "id": step_id,
                    "title": str(step_obj.get("title") or step_obj.get("name") or f"步骤 {idx}"),
                    "detail": str(step_obj.get("detail") or step_obj.get("description") or ""),
                    "actor": str(step_obj.get("actor") or "script"),
                    "artifact": str(step_obj.get("artifact") or step_obj.get("output") or ""),
                    "tool": str(step_obj.get("tool") or ""),
                    "loop_to_raw": step_obj.get("loop_to"),
                    "loop_label": str(step_obj.get("loop_label") or "打回重试"),
                }
            )
        for st in normalized:
            raw_target = st.pop("loop_to_raw", None)
            target_idx = None
            if isinstance(raw_target, int) and 1 <= raw_target <= len(normalized):
                target_idx = raw_target
            elif isinstance(raw_target, str) and raw_target in id_to_index:
                target_idx = id_to_index[raw_target]
            st["loop_to"] = target_idx
        return normalized

    # Fallback overview when spec.yaml does not yet declare explicit `steps`.
    inputs = spec.get("inputs") or {}
    outputs = spec.get("outputs") or {}
    mode = str(asset.get("mode") or "agent")
    in_names = ", ".join(inputs.keys()) if isinstance(inputs, dict) and inputs else "待补充输入参数"
    out_names = ", ".join(outputs.keys()) if isinstance(outputs, dict) and outputs else "待补充输出产物"
    return [
        {
            "index": 1,
            "id": "1",
            "title": "准备输入参数",
            "detail": f"接收调用方传入参数：{in_names}",
            "actor": "script",
            "artifact": "输入配置",
            "tool": "",
            "loop_to": None,
            "loop_label": "",
        },
        {
            "index": 2,
            "id": "2",
            "title": f"执行工作流（{MODE_LABELS.get(mode, mode)}）",
            "detail": asset.get("description") or "尚未在 spec.yaml 中配置详细 steps 节点",
            "actor": "script" if mode == "program" else "agent",
            "artifact": spec.get("execution", {}).get("entry") or spec.get("execution", {}).get("guide") or "核心流程",
            "tool": "",
            "loop_to": None,
            "loop_label": "",
        },
        {
            "index": 3,
            "id": "3",
            "title": "输出阶段结果",
            "detail": f"生成并交出产物：{out_names}",
            "actor": "script",
            "artifact": out_names,
            "tool": "",
            "loop_to": None,
            "loop_label": "",
        },
    ]


def _render_steps_svg(steps: list[dict[str, Any]]) -> str:
    card_x = 96
    card_w = 560
    card_h = 60
    gap = 20
    top_pad = 24
    has_loop = any(st.get("loop_to") for st in steps)
    svg_h = top_pad + len(steps) * card_h + max(0, len(steps) - 1) * gap + 56

    parts: list[str] = [
        f'<svg viewBox="0 0 700 {svg_h}" width="100%" role="img" xmlns="http://www.w3.org/2000/svg">',
        '<defs>',
        '<marker id="arrow-gray" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
        '<path d="M2 1L8 5L2 9" fill="none" stroke="#888780" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker>',
        '<marker id="arrow-purple" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
        '<path d="M2 1L8 5L2 9" fill="none" stroke="#534AB7" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker>',
        "</defs>",
    ]

    if len(steps) > 1:
        y_start = top_pad + card_h // 2
        y_end = top_pad + (len(steps) - 1) * (card_h + gap) + card_h // 2
        parts.append(f'<line x1="{card_x + 26}" y1="{y_start}" x2="{card_x + 26}" y2="{y_end}" stroke="#B4B2A9" stroke-width="1.5"/>')

    centers: dict[int, float] = {}
    for idx, st in enumerate(steps):
        y = top_pad + idx * (card_h + gap)
        centers[st["index"]] = y + card_h / 2
        semantic = _is_semantic_actor(st["actor"])
        bg = "#EEEDFE" if semantic else "#F1EFE8"
        border = "#534AB7" if semantic else "#5F5E5A"
        circle_bg = "#CECBF6" if semantic else "#D3D1C7"
        title_fg = "#3C3489" if semantic else "#2C2C2A"
        sub_fg = "#534AB7" if semantic else "#5F5E5A"
        role_fg = "#534AB7" if semantic else "#888780"

        title = html.escape(_truncate_text(st["title"], 24))
        detail_raw = st["detail"] or (f"调用工具：{st['tool']}" if st["tool"] else "")
        detail = html.escape(_truncate_text(detail_raw, 34))
        artifact = html.escape(_truncate_text(st["artifact"], 20))
        actor_txt = html.escape(_actor_label(st["actor"]))

        parts.append(f'<rect x="{card_x}" y="{y}" width="{card_w}" height="{card_h}" rx="10" fill="{bg}" stroke="{border}" stroke-width="0.8"/>')
        parts.append(f'<circle cx="{card_x + 26}" cy="{y + card_h / 2}" r="13" fill="{circle_bg}" stroke="{border}" stroke-width="0.8"/>')
        parts.append(
            f'<text x="{card_x + 26}" y="{y + card_h / 2}" text-anchor="middle" dominant-baseline="central" '
            f'font-size="12" font-weight="600" fill="{title_fg}" font-family="system-ui, sans-serif">{st["index"]}</text>'
        )
        parts.append(
            f'<text x="{card_x + 52}" y="{y + 22}" font-size="14" font-weight="600" fill="{title_fg}" '
            f'font-family="system-ui, sans-serif">{title}</text>'
        )
        parts.append(
            f'<text x="{card_x + 52}" y="{y + 42}" font-size="12" fill="{sub_fg}" '
            f'font-family="system-ui, sans-serif">{detail}</text>'
        )
        if artifact:
            parts.append(
                f'<text x="{card_x + card_w - 14}" y="{y + 22}" text-anchor="end" font-size="11" fill="{sub_fg}" '
                f'font-family="ui-monospace, Consolas, monospace">{artifact}</text>'
            )
        parts.append(
            f'<text x="{card_x + card_w - 14}" y="{y + 42}" text-anchor="end" font-size="12" fill="{role_fg}" '
            f'font-family="system-ui, sans-serif">{actor_txt}</text>'
        )

    if has_loop:
        lane = 0
        for st in steps:
            target = st.get("loop_to")
            if not target or target not in centers:
                continue
            lane += 1
            x_rail = max(24, card_x - 24 - (lane - 1) * 18)
            y_from = centers[st["index"]]
            y_to = centers[target]
            parts.append(
                f'<path d="M{card_x} {y_from} L{x_rail} {y_from} L{x_rail} {y_to} L{card_x - 4} {y_to}" '
                f'fill="none" stroke="#534AB7" stroke-width="1.4" marker-end="url(#arrow-purple)"/>'
            )
            mid_y = (y_from + y_to) / 2
            lbl = html.escape(_truncate_text(st.get("loop_label") or "打回", 6))
            parts.append(
                f'<text x="{x_rail - 4}" y="{mid_y}" text-anchor="end" dominant-baseline="central" '
                f'font-size="11" fill="#534AB7" font-family="system-ui, sans-serif">{lbl}</text>'
            )

    legend_y = svg_h - 24
    parts.append(f'<rect x="{card_x}" y="{legend_y - 5}" width="10" height="10" rx="3" fill="#D3D1C7" stroke="#5F5E5A" stroke-width="0.8"/>')
    parts.append(
        f'<text x="{card_x + 16}" y="{legend_y}" dominant-baseline="central" font-size="12" fill="#5F5E5A" '
        f'font-family="system-ui, sans-serif">确定性脚本：同输入必同输出</text>'
    )
    parts.append(f'<rect x="{card_x + 215}" y="{legend_y - 5}" width="10" height="10" rx="3" fill="#CECBF6" stroke="#534AB7" stroke-width="0.8"/>')
    parts.append(
        f'<text x="{card_x + 231}" y="{legend_y}" dominant-baseline="central" font-size="12" fill="#534AB7" '
        f'font-family="system-ui, sans-serif">语义决策：模型或助手参与，可替换模型</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def _format_kv_pills(items: Any, empty_text: str) -> str:
    if isinstance(items, dict) and items:
        chips: list[str] = []
        for k, v in items.items():
            meta = ""
            if isinstance(v, dict):
                parts = []
                if v.get("required"):
                    parts.append("必填")
                if "default" in v:
                    parts.append(f"默认: {v['default']}")
                if parts:
                    meta = f" ({', '.join(parts)})"
            chips.append(f'<span class="pill"><code>{html.escape(str(k))}</code>{html.escape(meta)}</span>')
        return "".join(chips)
    return f'<span class="muted">{html.escape(empty_text)}</span>'


def render_workflow_diagram(asset: dict[str, Any], spec: dict[str, Any], hub_root: Path, force: bool = False) -> tuple[Path, bool]:
    """Generate diagram.html for a workflow. Returns (path, written) preserving custom files unless forced."""
    asset_dir = hub_root / asset["dir"]
    target_path = resolve_diagram_path(asset_dir, spec)
    if target_path.is_file() and not force and not is_auto_generated(target_path):
        return target_path, False

    steps = _normalize_steps(asset, spec)
    svg = _render_steps_svg(steps)
    mode_label = MODE_LABELS.get(str(asset.get("mode") or ""), str(asset.get("mode") or ""))
    deps = asset.get("dependencies") or []
    deps_html = (
        "".join(f'<span class="pill">{html.escape(f"{d.get("kind")}:{d.get("name")}")}</span>' for d in deps)
        if deps
        else '<span class="muted">无外部强制依赖</span>'
    )
    inputs_html = _format_kv_pills(spec.get("inputs"), "未声明输入参数")
    outputs_html = _format_kv_pills(spec.get("outputs"), "未声明输出产物")

    rel_overview = "../" * len(Path(asset["dir"]).parts) + "overview.html"
    title = html.escape(str(asset.get("name") or asset["id"]))
    desc = html.escape(str(asset.get("description") or ""))
    asset_id = html.escape(str(asset["id"]))
    version = html.escape(str(asset.get("version") or "0.1.0"))

    page = f"""{AUTO_MARKER}
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · 工作流流程图</title>
<style>
  body {{ margin: 0; padding: 28px 18px 48px; background: #faf9f5; color: #2c2c2a; font-family: system-ui, -apple-system, "Microsoft YaHei", sans-serif; }}
  .wrap {{ max-width: 780px; margin: 0 auto; }}
  .topbar {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; font-size: 13px; }}
  .back {{ color: #534ab7; text-decoration: none; font-weight: 500; }}
  .back:hover {{ text-decoration: underline; }}
  .badge {{ background: #eeedfe; color: #3c3489; border: 1px solid #cecbf6; padding: 3px 10px; border-radius: 999px; font-size: 12px; }}
  .card {{ background: #ffffff; border: 1px solid #e2e0d8; border-radius: 14px; padding: 20px 22px; margin-bottom: 16px; box-shadow: 0 2px 8px rgba(44,44,42,0.04); }}
  h1 {{ margin: 0 0 6px; font-size: 22px; color: #1f1f1d; }}
  .sub {{ margin: 0; font-size: 14px; color: #5f5e5a; line-height: 1.6; }}
  .meta-row {{ display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 12px; font-size: 12px; color: #75746e; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin-bottom: 16px; }}
  .mini h3 {{ margin: 0 0 8px; font-size: 13px; color: #5f5e5a; }}
  .pill {{ display: inline-block; background: #f1efe8; border: 1px solid #d3d1c7; border-radius: 6px; padding: 2px 8px; font-size: 12px; margin: 2px 6px 2px 0; }}
  .muted {{ font-size: 12px; color: #888780; }}
  .diagram-box {{ overflow-x: auto; }}
  .foot {{ text-align: center; font-size: 12px; color: #888780; margin-top: 12px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <a class="back" href="{html.escape(rel_overview)}">← 返回仓库总览</a>
    <span class="badge">{html.escape(mode_label)} · 版本 {version}</span>
  </div>
  <div class="card">
    <h1>{title}</h1>
    <p class="sub">{desc}</p>
    <div class="meta-row">
      <span>标识：<code>{asset_id}</code></span>
      <span>位置：<code>{html.escape(asset['dir'])}</code></span>
    </div>
  </div>
  <div class="grid">
    <div class="card mini"><h3>输入参数</h3><div>{inputs_html}</div></div>
    <div class="card mini"><h3>输出产物</h3><div>{outputs_html}</div></div>
    <div class="card mini"><h3>运行依赖</h3><div>{deps_html}</div></div>
  </div>
  <div class="card diagram-box">
    {svg}
  </div>
  <div class="foot">由 AgentUSB 自动根据工作流契约生成，修改步骤后运行 <code>hub.py index</code> 即可同步刷新</div>
</div>
</body>
</html>
"""
    target_path.write_text(page, encoding="utf-8")
    return target_path, True


def render_hub_overview(catalog: dict[str, Any], hub_root: Path, assets_dir: Path | None = None) -> Path:
    """Render D:\\AgentUSB\\overview.html summarizing all Workflows, Tools, Skills, and Assets."""
    assets = catalog.get("assets", [])
    workflows = [a for a in assets if a.get("type") == "workflow"]
    tools = [a for a in assets if a.get("type") == "tool"]
    skills = [a for a in assets if a.get("type") == "skill"]

    def _wf_card(wf: dict[str, Any]) -> str:
        mode = MODE_LABELS.get(str(wf.get("mode") or ""), str(wf.get("mode") or ""))
        diag_rel = wf.get("diagram")
        link_html = (
            f'<a class="btn" href="{html.escape(diag_rel)}">查看流程图 →</a>'
            if diag_rel
            else '<span class="muted">暂无流程图</span>'
        )
        return (
            '<div class="item">'
            f'<div class="item-head"><strong>{html.escape(wf.get("name") or wf["id"])}</strong><span class="tag">{html.escape(mode)}</span></div>'
            f'<p>{html.escape(wf.get("description") or "暂无说明")}</p>'
            f'<div class="item-foot"><code>{html.escape(wf["id"])}</code>{link_html}</div>'
            "</div>"
        )

    def _simple_card(item: dict[str, Any]) -> str:
        return (
            '<div class="item">'
            f'<div class="item-head"><strong>{html.escape(item.get("name") or item["id"])}</strong></div>'
            f'<p>{html.escape(item.get("description") or "暂无说明")}</p>'
            f'<div class="item-foot"><code>{html.escape(item["id"])}</code></div>'
            "</div>"
        )

    wf_html = "".join(_wf_card(w) for w in workflows) if workflows else '<div class="empty">还没有收录工作流，迁移第一条进来后就会自动出现在这里。</div>'
    tool_html = "".join(_simple_card(t) for t in tools) if tools else '<div class="empty">还没有收录公共工具。</div>'
    skill_html = "".join(_simple_card(s) for s in skills) if skills else '<div class="empty">还没有收录技能说明。</div>'

    asset_cards: list[str] = []
    if assets_dir and assets_dir.is_dir():
        for key, (cn_name, cn_desc) in ASSET_SUBDIR_LABELS.items():
            sub = assets_dir / key
            count = sum(1 for p in sub.rglob("*") if p.is_file() and not p.name.startswith(".")) if sub.is_dir() else 0
            asset_cards.append(
                '<div class="item">'
                f'<div class="item-head"><strong>{html.escape(cn_name)}</strong><span class="tag">{count} 个文件</span></div>'
                f'<p>{html.escape(cn_desc)}</p>'
                f'<div class="item-foot"><code>assets/{html.escape(key)}</code></div>'
                "</div>"
            )
    assets_html = "".join(asset_cards) or '<div class="empty">公共素材抽屉尚未初始化。</div>'

    overview_path = hub_root / "overview.html"
    gen_at = html.escape(str(catalog.get("generated_at") or ""))
    page = f"""{AUTO_MARKER}
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AgentUSB 个人能力仓库总览</title>
<style>
  body {{ margin: 0; padding: 28px 18px 48px; background: #faf9f5; color: #2c2c2a; font-family: system-ui, -apple-system, "Microsoft YaHei", sans-serif; }}
  .wrap {{ max-width: 960px; margin: 0 auto; }}
  .hero {{ background: #ffffff; border: 1px solid #e2e0d8; border-radius: 16px; padding: 22px 24px; margin-bottom: 20px; }}
  .hero h1 {{ margin: 0 0 6px; font-size: 24px; }}
  .hero p {{ margin: 0; font-size: 14px; color: #5f5e5a; }}
  .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-top: 16px; }}
  .stat {{ background: #f1efe8; border: 1px solid #d3d1c7; border-radius: 10px; padding: 12px 14px; }}
  .stat .num {{ font-size: 22px; font-weight: 700; color: #3c3489; }}
  .stat .lbl {{ font-size: 12px; color: #5f5e5a; margin-top: 2px; }}
  h2 {{ font-size: 17px; margin: 22px 0 10px; color: #2c2c2a; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }}
  .item {{ background: #ffffff; border: 1px solid #e2e0d8; border-radius: 12px; padding: 15px 16px; display: flex; flex-direction: column; justify-content: space-between; }}
  .item-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }}
  .item p {{ margin: 0 0 12px; font-size: 13px; color: #5f5e5a; line-height: 1.5; }}
  .item-foot {{ display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: #75746e; }}
  .tag {{ background: #eeedfe; color: #3c3489; border: 1px solid #cecbf6; padding: 2px 8px; border-radius: 999px; font-size: 11px; white-space: nowrap; }}
  .btn {{ color: #534ab7; text-decoration: none; font-weight: 600; }}
  .btn:hover {{ text-decoration: underline; }}
  .empty {{ background: #ffffff; border: 1px dashed #d3d1c7; border-radius: 12px; padding: 16px; font-size: 13px; color: #888780; }}
  .foot {{ text-align: center; font-size: 12px; color: #888780; margin-top: 26px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <h1>AgentUSB 个人能力仓库总览</h1>
    <p>能力跟着你走，流程图随着工作流同步刷新。点击任意工作流卡片即可查看直观流程图。</p>
    <div class="stats">
      <div class="stat"><div class="num">{len(workflows)}</div><div class="lbl">工作流</div></div>
      <div class="stat"><div class="num">{len(tools)}</div><div class="lbl">公共工具</div></div>
      <div class="stat"><div class="num">{len(skills)}</div><div class="lbl">技能经验</div></div>
      <div class="stat"><div class="num">{len(asset_cards)}</div><div class="lbl">公共素材抽屉</div></div>
    </div>
  </div>
  <h2>工作流（点击查看流程图）</h2>
  <div class="grid">{wf_html}</div>
  <h2>公共工具</h2>
  <div class="grid">{tool_html}</div>
  <h2>技能经验</h2>
  <div class="grid">{skill_html}</div>
  <h2>公共素材抽屉</h2>
  <div class="grid">{assets_html}</div>
  <div class="foot">索引更新时间：{gen_at} · 刷新命令：<code>python {html.escape(str(hub_root / "hub.py"))} index</code></div>
</div>
</body>
</html>
"""
    overview_path.write_text(page, encoding="utf-8")
    return overview_path
