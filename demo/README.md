# Orbisarium · 本地阅读与查证切片

这是从主工程中提取的第一批可运行课程代码，包含现有 React 界面、FastAPI 服务、SQLite 存储、材料版本与批注逻辑。预览使用明确标注的合成文章、虚构研究员和实验室，不需要账号、模型密钥或主工程数据库。

当前可以使用 Stream 搜索与筛选、完整原文阅读、人物与机构目录、出处查看、收藏、阅读位置、单段高亮和笔记。收藏与批注由真实后端保存，使用同一课程状态目录重启后仍可读取。

**人物目录浏览已经接入；独立关注订阅、持续观察、完整 Deep Research、长期 Memory、内置登录浏览器与 Jev 决策器仍属于后续范围。** 本预览禁止外网取材和新 Agent 执行，没有观察定时器；库中的方法与关系样例用于检查读模型，不是本产品完成了研究的证明。

![课程版 Stream 与原文阅读](docs/media/stream-preview.png)

## 安装与打开

在仓库根目录进入本代码目录。推荐 Python 3.12；源代码要求 Python 3.11 以上。前端沿用 Node `^22.12.0 || >=24.0.0`，本次验证环境为 macOS、Python 3.12 和 Node 26。

```bash
cd implementation/orbisarium-reader
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps -e .
npm --prefix webui ci --ignore-scripts
npm --prefix webui run build:course
.venv/bin/python -m course_preview --port 5193
```

打开 **http://127.0.0.1:5193**。服务只监听本机回环地址，使用 `Ctrl+C` 停止。端口被占用时使用另一个 `--port`，不要结束其他应用。

这是**源代码检出＋editable 安装**的交付方式。前端和测试材料随本目录提供，不承诺单独安装 wheel 后脱离代码目录运行。普通构建用于回归现有界面；`build:course` 才会显示 `Demo data` 并选择 synthetic 研究数据集。

## 建议先走一遍

1. 在 Stream 打开“关注研究员：从目录到原文”，查看合成资料标识。
2. 点击 Lin 的档案，或进入 `Library → Directory → People`，检查人物、材料和研究方向之间的导航。
3. 返回文章，收藏，并在一个段落内选择文字添加笔记。
4. 查看 `Evidence and sources`。没有足够依据的判断应呈现缺口，不补造结论。
5. 刷新页面，再停止并重启同一预览，确认收藏、笔记和阅读状态保存。

![课程版人物目录](docs/media/library-preview.png)

## 数据与边界

- 默认状态位于本目录被 Git 忽略的 `.runtime/`，不会读取或克隆主应用数据。也可用 `--state /path/to/new-course-state` 指定空目录。
- 非空的非课程目录会被拒绝；主应用私有运行目录及其子目录也会被拒绝。课程 Cookie 使用独立名称，不覆盖同一主机其他端口上的主应用会话。
- 本地文章均为合成文本。研究 Library 只开放 synthetic 数据集；测试包另保留上游经整理的公开文献元数据／摘录和合成夹具，原始文献正文不随包提供。
- 添加链接、刷新来源、启动调查等当前不可用的操作会明确返回错误，不暗中排队或调用网络。现有界面的这些入口保留，以便后续按阶段接入。
- 没有复制私人名册、文章库、Cookie、凭据、数据库、Agent 会话、运行日志、云配置或模型密钥。

## 测试

```bash
.venv/bin/python -m pytest -q
npm --prefix webui run check
npm --prefix webui run test:browser
```

浏览器回归另外需要本机可用的 Chrome。它使用独立临时数据和受控取材响应，不连接真实研究站点；测试进程结束后关闭自身服务。`npm run check` 会生成普通构建，回到课程预览前应再次运行 `build:course`。

## 怎样结合软件工程学习

| 入口 | 可追踪的职责 |
| --- | --- |
| `webui/src/app/App.tsx` | 用户任务、界面状态、异步读取与交互 |
| `src/getinfo/workbench/app.py` | 内部接口、输入验证、同源会话与命令边界 |
| `src/getinfo/workbench/store.py` | 收藏、阅读位置、文章版本与批注一致性 |
| `src/getinfo/source_documents/` | 原始材料、版本与来源定位 |
| `src/getinfo/workbench/library.py` | 对象身份、目录导入、查询和关联导航 |
| `src/course_preview.py` | 本批课程装配、合成材料及启用范围 |
| `tests/test_course_preview.py` | 独立启动、保存恢复、权限与隔离验收 |

[需求分析报告](../../requirements-analysis/mzq-requirements-analysis/trace-reader/submission/requirements.md)说明目标行为；[系统设计报告](../../system-design/mzq-system-design/trace-reader/submission/design.md)解释目标架构。本切片只完成其中一部分，逐项对应及实际验证见[本阶段进度](docs/progress.md)。

核心代码来源和课程适配清单见 `source-manifest.json`。课程仓库承接协作和阶段交付，产品主仓库继续独立维护；不通过修改远端地址替换主仓库。
