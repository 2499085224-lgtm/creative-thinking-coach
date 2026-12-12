# 验收报告（A–G）

- 验收对象：`creative-thinking-coach` v2 研究版（学生端 + 研究者工作台）
- 验收日期：2026-12-12
- 数据：全部为代码合成的演示研究或临时数据库，未使用真实学生数据
- 代码基线：见结尾 Git 提交记录
- 环境：Windows 11、Python 3.14.7（`.venv-opencode`）、Streamlit 1.60.0、离线运行，未配置真实 `DEEPSEEK_API_KEY`

结论速览：

| 项 | 代码已实现 | 离线测试通过 | 真实浏览器/环境待验 |
| --- | --- | --- | --- |
| A 启动与离线流程 | 是 | 是 | 部分（真实浏览器演示已验证三关；研究流程见下） |
| B 两组调用隔离与恢复 | 是 | 是 | 待真实密钥下复核模型请求数（当前无密钥，无法观测真实调用） |
| C 九类困难与分级支架 | 是 | 是 | 规则/策略已端到端演练，真实模型输出质量待人工复核 |
| D 逻辑链节点编辑器与跨阶段隔离 | 是 | 是 | 真实浏览器已验证节点增删/预览/文本往返路径（见 D） |
| E 过程数据、恢复、导出、旧库升级 | 是 | 是 | 仅离线测试覆盖；未做多名真实学生并发 |
| F 权限、盲评、演练库隔离 | 是 | 是 | 真实浏览器已验证界面可进入；权限拒绝路径以测试为准 |
| G 双评、仲裁、AI 辅助评分、导出回查 | 是 | 是 | 合成数据已走通；真实评分者流程待人工演练 |

## A. 新环境启动与离线流程

- 依赖：`requirements.txt` 固定为 `streamlit>=1.40,<2.0`、`openai>=1.50,<3.0`、`python-dotenv>=1.0,<2.0`。
- 配置：`.env.example` 列出 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / 研究授权码；无密钥时读取为空，应用不报错。
- 一键启动：`一键启动.bat`（学生端 8501 + 研究者工作台 8502）、`研究者工作台.bat`、`停止应用.bat`；脚本仅绑定 `127.0.0.1`。
- 冷启动实测：删除研究库后运行启动脚本，自动生成合成演示研究并返回两个可访问地址；`curl` 返回 Streamlit 页面（标题正确）。
- 离线演示：`直接体验` 不写研究库、完全离线，8 分钟内走完三关与迁移；`reset`/刷新不会串到其他参与者。
- **未覆盖**：在没有 Python 的全新机器上从零安装依赖的耗时与权限，需要人工按 README 验证一次。

## B. 实验组/对照组与模型调用隔离

- 学生端按运行记录的唯一 `group_name` 决定是否有 AI：对照组运行 `group_name=control`，训练页不显示求助按钮，服务端也不会调用支架服务；前测、迁移后测一律无 AI。
- 研究模式的支架服务由 `ScaffoldService` 统一入口：无密钥或未配置 `scaffold_source=real` 时不发起网络请求，记录 `source=mock/template`；真实调用失败时记录 `source=fallback` 与原因，学生端只看到“提示暂时没有生成成功”。
- 事件记录区分 `hint_requested` / `hint_returned` / `hint_failed` / `stage_submitted` / `run_resumed`，可用于核对调用次数。
- 离线测试：`test_scaffold_service` 用模拟客户端验证正常、非法 JSON、超时、连接错误、空内容；`test_coach_app` 验证对照组无求助入口、前测/迁移无模型服务。
- **待验**：配置真实密钥后，用两个合成账号分别走完，核对服务端日志中模型请求只出现在实验组训练阶段（本机无可用密钥）。

## C. 九类困难、分级支架与降级

- `src/scaffold/detectors.py` 对概念、逻辑链、提问三模块各生成三个困难码，包含正反例与优先级、证据片段；`tests/test_scaffold_detectors.py` 覆盖 0/1 级输入、空格分隔、循环链、双重否定、缺少机制词等边界。
- `src/scaffold/policy.py` 实现：首轮 1 级、同级重复请求升级、跨轮同困难升级、最多 3 级、同一回答同级别去重、困难切换重置、无困难时维持性 0 级提示；`tests/test_scaffold_policy.py`（10 项）与 `tests/test_scaffold_service.py`（22 项）覆盖。
- `src/scaffold/library.py` 提供 9×3 提示模板，`templates` 断言无答案泄露；`model` 输出仅允许“聚焦句 + 聚焦追问”，超过长度/编号/答案泄露则回退模板。
- 降级：模型异常、超时、非法输出、泄题检查失败均回退到模板，并写入 `fallback_reason`；学生端不因提示失败中断三关。
- **待验**：真实模型对不同困难描述的识别准确率与提示质量，需要研究者小样本人工审阅 9×3 条提示。

## D. 逻辑链节点编辑器与跨阶段隔离

- 节点模式：每节点一个输入框，支持上移/下移/删除、添加节点（上限 8）、粘贴整链按行拆分、文本模式与节点模式往返、规范化预览。
- 边界：单节点 ≤200 字、整链 ≤2000 字、至少 2 个非空节点；提交前提示缺失原因；草稿保存在会话内，跨阶段不串内容。
- 浏览器实测：在真实浏览器中点“添加节点”→填写两节点→预览显示顺序→切换文本模式顺序保持→提交成功；`tests/test_coach_app.py` 覆盖种子渲染、单节点拦截、文本往返。
- 小屏：CSS 在 ≤720px 时收缩布局；未在真实平板做像素级验证。

## E. 过程数据、恢复、导出、备份与旧库升级

- 过程数据：每次尝试写 `research_responses`（含 attempt_number、耗时），每次提示写 `research_hints`（困难码、级别、原因、证据 JSON、模板/模型、回退原因、模型名、prompt/policy 版本），关键动作写 `research_events`。
- 恢复：同一编号重新进入会复用未完成运行；刷新由 Streamlit 会话保持；断网重试由客户端异常处理记录 `hint_failed` 并给出可重试提示。
- 导出：宽表 CSV 一行一名参与者（前后测、训练、困难次数、提示级别、AI/人工评分分列），JSON 为完整嵌套；导出只保留每个 `(run_id, step_key)` 的最新版本（`_final_rows`），并附数据字典。
- 备份：`backup()` 使用 SQLite 在线备份 API 写到 `data/backups/`；修复了 `.db-wal` 无备份时还原 WAL 丢失问题。
- 旧库升级：`SCHEMA_VERSION=4`，迁移只新增表/列（`study_batches`、`rubric_versions`、`score_items`、`score_arbitrations`、`audit_log` 等）；`test_research_store` 用 v3 库升级两次验证数据保留。
- 一致性：`test_research_store` 覆盖重复提交只计一次、同一回答重复求助不重复计数、导出与入库逐项一致。
- **待验**：真实课堂 20–40 人并发写入（SQLite WAL + 5s 超时，预计可承受，但需实测）。

## F. 权限、盲评与演练隔离

- 研究者工作台需要口令（默认 `866530`，可用 `RESEARCH_CONSOLE_PASSCODE` 覆盖，兼容旧名 `RESEARCH_CONSOLE_ACCESS_CODE`），错误口令不进入页面；学生端编号 + 后端 `condition` 校验，跨研究编号被拒绝。
- 评分者只看到随机“记录码”（非参与者编号），盲评包不含组别、轮次、AI 来源；`blind_queue` 只取处于可评分阶段的已完成运行。
- 演练：`CREATIVE_THINKING_DB` 指向临时库即可；演示研究使用 `data/research.db` 中的合成数据，页头标注“示例数据”，可与真实研究库分离。
- 撤回：`remove_participant` 删除参与者及其运行、回答、提示、事件并写审计；`test_research_store` 验证撤回后不再进入导出。
- **待验**：授权码错误时的界面提示与锁定策略（当前无失败次数限制），建议正式研究前加登录限速或由部署层限制。

## G. 双评、仲裁、AI 辅助评分与回查

- 双评：`build_blind_packet` 生成记录码映射；`save_score` 按量规校验维度完整与 0–3（迁移量规 0–4）整数；`paired_scores` / `arbitration_candidates` 计算一致与分歧（差异 ≥2 进入仲裁）。
- 仲裁：`save_arbitration` 要求两评分均已完成，记录最终分与理由，原始两评分保留。
- AI 辅助评分：`src/research/ai_scoring.py` 独立模型调用，失败重试与本地回退（标注 `source=fallback`），结果写入 `score_items(rater='ai')`，不覆盖人工分；`ai_vs_human` 单独统计。
- 导出回查：宽表包含 `r1_total`、`r2_total`、`final_total`、`ai_total` 与六维分；`scores_export.json` 包含仲裁与 AI 明细。
- 离线测试：`test_scoring_kappa.py`（39 项）、`test_scoring_ai_rubric.py`（10 项）、`test_research_store.py` 的双评用例、`test_scaffold_service.py`（22 项，含超时/坏 JSON/回退模板）。
- **待验**：真实评分者按 `docs/SCORING_PROTOCOL.md` 走一遍双盲流程，核对加权 Kappa 与仲裁记录。

## 测试与启动证据

- 离线测试：`python -m unittest discover -s tests -t .` → **528 项全部通过**（2026-12-12 16:28，约 60 秒）。
- 冷启动：默认库缺失时自动生成演示研究 `db1cb4b379ae4bd0954d909ad643aa8d`，8501/8502 均返回页面。
- 浏览器端到端（研究者工作台）：审核登录 → 研究设置 → 参与者（新增 `P099`，自动平衡到实验组）→ 训练记录 → 双评工作台（评分者/仲裁/进度三个页签可见）→ 统计分析（组间图表渲染）→ 导出与备份（CSV/JSON 下载按钮、备份、审计日志）。
- 浏览器端到端（学生端，研究参与者 P099）：前测（无 AI 提示）→ 训练三关（概念→逻辑链节点编辑器→科学提问）→ 迁移后测（铁钉生锈）→ 完成页；数据库核对：3 个运行全部 `completed`，5 条回答（含 3 个 `*_final`），1 条概念提示（`NONE`/0 级/模板来源），事件正常写入。
- 浏览器端到端（演示模式）：欢迎页 → 三关 → 迁移 → 完成页，未写研究库。

## 未完成/待人工确认

1. **真实密钥联调**：本机无 `DEEPSEEK_API_KEY`，模型调用、超时、非法 JSON 降级只经模拟客户端验证；正式使用前请按 README 配置并在实验组做 2–3 次真实调用核对。
2. **评分者培训**：`docs/SCORING_PROTOCOL.md` 与量规需要评分者试评 5–10 份合成样本，确认理解一致后再正式双评。
3. **真实学生小样本预试**：界面文案、8 分钟节奏、平板横屏经验需要在 2–3 名初中生上试用（非研究数据）。
4. **隐私与伦理**：默认口令 `866530` 仅供体验，正式研究必须更换；研究库应放在受控目录并定期备份。
5. **统计口径**：`src/research/stats.py` 为探索性统计（描述统计、配对差值、加权 Kappa/ICC），正式论文中的推断统计需研究者按预注册方案单独执行。

## 关联文档

- 开发需求：`docs/DSH_DEVELOPMENT.md`
- 操作说明：`docs/RESEARCHER_GUIDE.md`、`docs/DEMO_WALKTHROUGH.md`
- 数据字典：`docs/DATA_DICTIONARY.md`
- 评分方案：`docs/SCORING_PROTOCOL.md`、`src/research/rubrics.py`（量规与锚点）
- 进度记录：`docs/DEVELOPMENT_PROGRESS.md`
- 交付清单：`docs/SUBMISSION_CHECKLIST.md`
