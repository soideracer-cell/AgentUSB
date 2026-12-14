# AgentUSB 个人能力资产仓库

> 能力资产跟着你走，而不是跟着某个 AI 助手或设备走。

这是一个由你个人持有的本地便携能力仓库，用来集中存放可复用的**公共工具**、**工作流**、**经验手册**、**公共素材**以及**随身运行环境**，方便不同的 AI 助手共同调用，也方便以后整包拷走迁移。

---

## 目录说明

- `overview.html`：整个仓库的**可视化总览图**（浏览器打开可点击查看每条工作流的流程图）。
- `catalog.json`：自动扫描生成的**资产总目录清单**（由 `hub.py index` 更新，不需要手改）。
- `hub.py` / `hub.cmd`：仓库**总管命令入口**，负责搜索、查看说明、体检依赖、绘制流程图和运行工具。
- `diagram.py`：负责把工作流自动画成离线中文网页流程图（`diagram.html`）与总览图（`overview.html`）。
- `hub.yaml`：仓库内部各文件夹的路径布局配置。
- `local.env.yaml.example`：本机专属配置模板（需要指定本机特殊路径或环境变量时，复制一份改名为 `local.env.yaml`）。
- `connector/`：给 AI 助手看的**通用接入与迁移指南**（包含 `SKILL.md` 和 `MIGRATION.md`）。
- `.runtimes/`：随身携带的**运行环境与底座库**（已放入 `bin/uv.exe`、`bin/ffmpeg.exe`、`bin/ffprobe.exe`，预留了 `python/`、`uv-cache/`、`models/`）。
- `tools/`：单个好用的**公共工具**抽屉（例如抽音轨、语音转写）。
- `workflows/`：组装好的**完整工作流**抽屉（每条工作流可对应一份自动同步的 `diagram.html` 流程图）。
- `skills/`：给 AI 助手读的**使用经验与规范**抽屉。
- `assets/`：跨工具共用的**静态原材料抽屉**（字体包 `fonts`、排版模板 `templates`、术语词表 `glossaries`、音画素材 `media`、测试样本 `samples`，内附纯中文说明）。
- `runs/`：每次执行工具或工作流时产生的**临时输出与成品目录**。

---

## 常用命令速查

```powershell
# 扫描资产、更新 catalog.json 目录并同步生成流程图与总览图
python D:\AgentUSB\hub.py index

# 列出当前仓库已收录的全部资产
python D:\AgentUSB\hub.py list

# 按关键词搜索资产
python D:\AgentUSB\hub.py search <关键词>

# 查看某个资产的详细契约与使用说明
python D:\AgentUSB\hub.py describe <资产ID>

# 检查仓库运行环境或某个资产的依赖是否就绪
python D:\AgentUSB\hub.py check [<资产ID>]

# 手动刷新流程图（带 --force 可强制覆盖手工精绘图表）
python D:\AgentUSB\hub.py render [<工作流ID>]

# 在默认浏览器中打开仓库总览图或指定工作流的流程图
python D:\AgentUSB\hub.py view [<工作流ID>]

# 运行程序型工具或工作流
python D:\AgentUSB\hub.py run <资产ID> --input <JSON内容或文件路径>
```
