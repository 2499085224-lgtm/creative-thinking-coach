# 开发进度与接续记录（DSH 研究版升级）

> 本文件用于跨会话接续开发：每完成一个模块更新状态、测试结果与剩余任务。
> 需求来源：`docs/DSH_DEVELOPMENT.md`；理论依据：`D:\大三上\院课题\研究设计产出\01_理论框架与三阶段AI支架库.md`、`02_人工双评分规准与文献精读汇总.md`。
> 最近一次代码审查：`docs/CODE_REVIEW_2026-12-12.md`；研究版验收：`docs/ACCEPTANCE_REPORT.md`；学生单入口采集验收：`docs/STUDENT_COLLECTION_ACCEPTANCE.md`。

## 一、总体架构

| 层 | 位置 | 说明 |
| --- | --- | --- |
| 支架引擎 | `src/scaffold/` | 九类困难目录、三级最低必要帮助模板、本地可解释检测、策略裁决、模型输出守卫、诊断提示词、服务编排 |
| 研究平台 | `src/research/` | v4 研究库（同一 SQLite、独立版本表）、仓储、参与者与分组、运行/作答/提示/事件、盲评队列、仲裁、导出、审计 |
| 评分 | `src/research/kappa.py`、`scoring.py` | Cohen κ / 加权 κ / ICC 2,1、分歧清单；AI 辅助评分落库在 `src/research/store.py`（rater_type='ai'） |
| 学生端 | `coach_app.py` + `src/ui/` | 演示 / 前测 / 实验组 / 对照组 / 迁移后测；初中生体验 |
| 研究者端 | `research_console.py` | 仅本机 + 口令；批次、协议、参与者、过程数据、盲评、评分、质检 |
| 兼容 | `app.py` | 既有单会话原型保持可运行，不改旧表语义 |

## 二、模块状态

| 模块 | 状态 | 测试 | 备注 |
| --- | --- | --- | --- |
| M0 进度文档 | ✅ 完成 | - | 本文件 |
| M1 支架引擎 | ✅ 完成 | `tests/test_scaffold_*` | 9 类困难 × 3 级模板；策略/守卫/模型路径；真实模型降级 |
| M2 研究数据库 | ✅ 完成 | `tests/test_research_store.py` | schema v4；旧库自动备份迁移；Windows 句柄问题已修 |
| M3 研究流程服务 | ✅ 完成 | `tests/test_research_store.py` | 建研究/批次/参与者/分组/运行恢复/事件幂等/审计 |
| M4 评分一致性 | ✅ 完成 | `tests/test_scoring.py` | κ、加权 κ、ICC(2,1)、分歧对 |
| M5 AI 辅助评分与导出 | ✅ 完成 | `tests/test_ai_scoring.py`、store 测试 | 独立 ai 分、盲评队列、仲裁、最终分导出、宽表/JSON 导出 |
| M6 学生端 | ✅ 完成 | `tests/test_coach_app.py` | 演示/研究双模式、前测/训练/迁移、节点编辑器、断点恢复 |
| M7 研究者端 | ✅ 完成 | `tests/test_console.py` | 总览、参与者、训练记录、阶段控制、双评、统计、AI 辅助、导出备份 |
| M8 启动与文档 | ✅ 完成 | 手工冷启动 | 一键启动/停止、README、操作说明、数据字典、评分方案 |
| M9 浏览器 E2E | ✅ 完成（合成数据） | 手工 | 学生端 P099 三阶段走通；研究者端各页可操作 |
| M10 验收 | ✅ 初稿 | - | `docs/ACCEPTANCE_REPORT.md`，A–G 已逐项填写 |
| M11 学生单入口采集 | ✅ 完成 | `tests/test_coach_app.py`、`test_research_*` | 免控制台发码、单页实验流程、每人 JSON、下载/可选上传、离线收件；见第七节 |

## 三、关键设计决策

1. **不把困难等级交给模型**：模型只返回受约束的诊断编码与原文证据；等级、升级权限、文案最终由服务端策略裁决并落库，保证可复现与不泄题。
2. **模板兜底**：离线/演示用确定性模板（源自理论文档三级支架表），真实模型产物必须通过引用、泄题、长度、问句数量守卫，否则回退模板并记录 `fallback_reason`。
3. **去重**：作答指纹（归一化文本 SHA-256）在任务实例内去重，空作答不生成指纹；模型请求以 `request_key` 唯一约束去重，重复提交/刷新不升级、不重复计费。
4. **数据隔离**：研究库 `data/research.db`（可用 `CREATIVE_THINKING_DB` 覆盖）；演示数据为同一库内的合成研究，页头标注；测试只用临时 SQLite。
5. **研究者入口独立**：`research_console.py` 独立进程、绑定 127.0.0.1、口令登录，不出现在学生端导航。
6. **盲评**：评分界面隐藏组别/阶段/参与者与模型反馈，仅保留随机记录号；映射表单独导出且带泄露警示。
7. **评分完整性**：只有 `completed` 运行可评分；仲裁要求两名评分者均有分；最终分优先仲裁 → 人工均分 → 仅 AI。
8. **AI 辅助评分独立**：单独调用、单独表、不与人工分合并；拒答/缺证据时置空并标记复核。

## 四、测试与接续

- 全量测试：`.venv-opencode\Scripts\python.exe -m unittest discover -s tests -t .`（当前 **572 tests OK**，约 63s；会打印大量 streamlit “missing ScriptRunContext” 噪音，非失败）。
- 启动：`一键启动.bat`；停止：`停止应用.bat`。
- 已知限制：
  - `.env` 已配置真实 `DEEPSEEK_API_KEY`（勿提交）；自动测试仍不联网，真实模型路径由模拟客户端覆盖，尚未在正式网络环境联调。
  - 研究者口令默认 `866530`，正式研究前必须通过 `RESEARCH_CONSOLE_PASSCODE` 更换。
  - 真实课堂并发（SQLite）未实测；建议每场 40 人以内并定期备份。
- 下一步（人工确认项）：真实密钥小样本联调、评分者试评、初中生小样本试用的界面反馈。

## 五、给 Codex 的审阅包（2026-12-12）

- `docs/CODEX_REVIEW_PACK.docx`：图文说明（15 张真实截图，9 节，约 2.4 MB）；生成脚本 `scripts/build_codex_pack.py`。
- `docs/CODEX_PROMPT.md`：可直接粘给 Codex 的审阅提示词（含路径、7 项检查、约束）。
- `docs/CODEX_REVIEW_NOTES.md`：docx 的文字版，供无法解析 docx 时使用。
- 截图源：`docs/images/showcase/`（17 张，1440×900）。
- 生成环境：bundled Python + python-docx 1.2.0；本机无 LibreOffice/Word 导出能力，未做 PDF 视觉校验，只做了文本与结构检查。

## 六、界面重做（2026-12-12 晚，已实现并 E2E 验证）

目标：把原型界面升级为初中生愿意用、研究者看得懂的产品化界面，同时不改变研究与评分逻辑。

- 新增 `src/ui/illustrations.py`：原创 SVG 插画（显微镜实验台、苹果变色、逻辑链、提问卡片、完成页），无外部资源、无网络依赖。
- 重写 `src/ui/theme.py` 的视觉系统：暖白底 `#F7F8FC`、靛蓝主色 `#4F46E5`、薄荷绿状态色；统一页头、卡片、按钮、输入框、侧栏、表格与图表样式；同步 `.streamlit/config.toml`。
- 学生端 `coach_app.py`：
  - 首页改为品牌化欢迎页（一句话定位 + 三步说明 + 演示/编号入口 + 隐私说明）；
  - 训练页固定顶栏（品牌/阶段/退出），情境、任务、作答、求助四块在 1440×900 内可见；
  - 逻辑链节点改为「标题行 + ↑/↓/删除 + 全宽输入」；
  - 完成页统一「研究完成 / 演示完成」，演示页增加“这一轮你写下的概念”回顾卡。
- 研究者端 `research_console.py`：
  - 独立登录页与侧栏导航（概览/研究设置/参与者/训练记录/双评/AI 辅助/统计/导出），带当前研究切换；
  - 概览 KPI、九类困难漏斗、阶段完成概览、审计日志；
  - 训练记录改为“列表 + 详情”，答案与提示分栏展示；
  - 双评改为“运行队列 + 评分表”两栏，评分表标注 0–4 / 0–2 锚点；
  - 统计页修复 Vega 图数据不匹配（宽表→长表），空值显示「—」；
  - 导出预览改中文列，状态/阶段/任务全部中文化；下载按钮改内容宽度。
- 本轮浏览器 E2E（临时库 `D:\大三上\院课题\.demo-data`，合成数据 P100–P102）修复的真实缺陷：
  1. `_prior_text()` 误读 `ResponseRecord.text` → `answer_text`（会红屏）；
  2. 学生提交后回看为空：演示答案改存 `demo_answers` 普通状态（避免直接写 widget key 触发 StreamlitAPIException）；
  3. 前测/后测“你的回答”重复显示；
  4. 完成页步骤条仍高亮“迁移后测”；
  5. 双评整数维度 `number_input` 浮点默认值触发 `%d` 警告；
  6. 训练记录/导出状态 `in_progress` 显示英文。
- 测试：`528 tests OK`（`.venv-opencode\Scripts\python.exe -m unittest discover -s tests -t .`）。
- 截图：`docs/images/student-home.png`、`student-training.png`、`console-login.png`、`console-stats.png` 已换为新界面（1440×900/2048 宽，合成数据）。
- 启动方式不变：`一键启动.bat`（学生端 8501，研究者端 8502）。
- 仍需人工确认：初中生真实试用后的可读性反馈；正式研究前更换研究者口令与 `.env` 密钥。

## 七、学生单入口采集（2026-12-12 晚，已实现并端到端验证）

目标：研究者只发参与码，学生无需研究者控制台即完成前测、训练、迁移后测并交回一份完整 JSON。控制台保留但默认不启动。

### 已完成

- **编号**：`src/research/codes.py`（`K7Q2-M9X4` 格式、HMAC 防猜测、组别无泄漏）、`src/research/access.py`（登录/恢复/接管/退出）、`tools/make_roster.py`；`生成编号表.bat`、`导入编号表.bat`。名单支持 `participant_id` 或 `participant_code` 列。
- **学生端**：`coach_app.py` 单入口；欢迎页输入参与码；前测 3 项→训练 3 阶段→迁移后测 3 项→完成页；进度自动保存、刷新/换设备恢复；同码并发提示接管；完成态不回退。对照组无提示按钮，训练模型调用为 0。
- **数据文件**：`src/research/submission.py` 生成九块 JSON（meta/pretest/training/posttest/ai_interactions/difficulty_history/revision_history/timing/transfer），加 `integrity`（内容摘要，可离线复算）与 `validation`（下载前自检），文件名带研究/批次/编号/时间/提交号；`submitted_at` 取完成时间。
- **下载与上传**：完成页一键下载，每次点击都记录 `download` 事件且字节快照不变；`tools/upload_server.py` 可选本机收件（token、2MB 上限、原子落盘、`receipts.csv`）；学生端从 `.env`/`data/upload_endpoint.txt`/研究配置读地址，失败不影响下载。
- **离线收件**：`src/research/receiver.py` + `tools/research_receiver.py` + `检查回收文件.bat`：校验、按文件哈希去重、按提交号识别冲突（保留完整性可验证的文件）、名单外编号、缺交清单、CSV 清单与 zip（原件只读不改）。
- **手机适配**：欢迎/完成页在 390×844 下双列指标卡、全宽按钮；顶栏阶段条在窄屏收起。

### 关键修复（本轮真实缺陷）

1. `integrity.sha256` 覆盖 `submission_id` 前/后不一致，导致下载文件自检失败 → 重排 `finalize()` 并新增 `content_hash`/`integrity_ok`。
2. 完成页重复点击下载只记一次 → 改为每次触发都记录。
3. 收件扫描把“同提交号不同内容”算作重复、有效份数虚高、名单外编号无提示 → 重写 `scan()`，新增 `accepted`/`unexpected`、按提交号分组与完整性优先。
4. 收件名单只认 `participant_id` → 兼容 `participant_code`。
5. 完成页统计卡无样式、下载按钮在桌面过宽 → `done-stats` 网格 + 居中按钮列。
6. 8521 学生端误连默认库：应用读 `CREATIVE_THINKING_DB`，启动脚本参数需与该变量一致（验收记录）。

### 测试与验收

- 全量 `572 tests OK`；提交/收件/上传协议另有针对性测试（摘要复算、重复、冲突、401、名单外、篡改副本保留原件）。
- 浏览器实测：P3001（实验组）九项走通、真实下载 JSON 并与库逐项比对；P002（对照组）无提示；1366×768 与 390×844 截图见 `docs/images/student-collection/`。
- 报告：`docs/STUDENT_COLLECTION_ACCEPTANCE.md`（A–F 逐项与未验证事项）。

### 仍需人工确认

- 真机（iOS/Android 微信）与公网 HTTPS 上传未实测；正式研究前请用 1–2 名真实学生走一遍并检查下载文件。
- 旧版 P001/P002 文件生成于摘要修复前，`integrity` 可能不可复算；正式数据请全部用当前版本采集。