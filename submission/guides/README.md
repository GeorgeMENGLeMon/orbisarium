# Orbisarium 主动研究伙伴

请完整解压文件夹。阅读报告可直接打开 PDF。体验软件请先安装 Python 3.12，运行便携阅读台时会自动安装所缺的 Python 依赖。安装依赖时需要联网，之后可在本机离线、零密钥运行。

## 包内文件

| 文件或目录 | 用途 |
|---|---|
| Orbisarium团队项目报告.pdf、Orbisarium团队项目报告.docx | A4 打印定稿及可编辑原件 |
| 启动 Orbisarium.command、启动 Orbisarium.bat | macOS、Windows 双击启动 |
| orbi-run、orbi-run.cmd | macOS / Linux、Windows 命令行入口 |
| app/ | 便携阅读台源码与预编译网页 |
| demo/ | 独立课程版源码、三篇合成文章、测试及前端构建材料 |
| 安装与运行说明.md、README.md | 分系统操作说明与本速览 |

## 先打开便携阅读台

macOS 双击 `启动 Orbisarium.command`，Windows 双击 `启动 Orbisarium.bat`。也可在解压目录运行 `./orbi-run`（macOS / Linux）或 `.\orbi-run.cmd`（Windows）。浏览器会打开终端显示的本机地址。此路线无需 Node.js、账号或模型密钥。

## 五分钟验收路线

1. 第一分钟，在时间线打开 Production monitoring with Codex 和 Azure Cobalt 200，切换两个标签。
2. 第二分钟，切换到 Azure Cobalt 200，收藏这篇文章，在原文选中文字并写一条批注。刷新后重开文章核对。
3. 第三分钟，打开分屏 Ion 的「研究工具」，勾选另一个已打开版本并点击「核对所选资料」。回执应为「已核对 2 个版本」。在「整理成资料笺」选中 Codex 案例，点击「新建资料笺」，重开后点击两条引文回到原句。用 Local 问答展开匹配依据。
4. 第四分钟，在 Library 打开实体「关系图谱」，拖动画布，切换视角及探索关系，点一条边查看依据并回跳。
5. 第五分钟，在「设置 → 内核与演示」查看评分与工具预算，模拟 V1 → V2，查看 Azure 旧批注转为 stale 以及 HTTP 409 的回执，再重置回 V1。

## 独立课程版

课程版另需 Node.js 22.12 及以上的 22.x，或 24 及以上版本。首次安装 Python 与 npm 依赖需要联网。在 macOS / Linux 从解压目录执行以下命令。Windows 的对应命令见安装说明。

```sh
cd demo
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps -e .
npm --prefix webui ci --ignore-scripts
npm --prefix webui run build:course
.venv/bin/python -m course_preview --port 5193
```

打开 http://127.0.0.1:5193，可在三篇合成资料上验证收藏、批注和重启恢复。便携版 Local 核验只使用本地已有版本。课程版只使用合成文章，不执行外部抓取。操作细节见[安装与运行说明](安装与运行说明.md)。

公开仓库：[GeorgeMENGLeMon/orbisarium](https://github.com/GeorgeMENGLeMon/orbisarium)
