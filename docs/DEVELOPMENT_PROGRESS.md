# 开发进度与接续记录（DSH 研究版升级）

> 本文件用于跨会话接续开发：每完成一个模块更新状态、测试结果与剩余任务。
> 需求来源：`docs/DSH_DEVELOPMENT.md`；理论依据：`D:\大三上\院课题\研究设计产出\01_理论框架与三阶段AI支架库.md`、`02_人工双评分规准与文献精读汇总.md`。
> 最近一次代码审查：`docs/CODE_REVIEW_2026-12-12.md`；验收报告：`docs/ACCEPTANCE_REPORT.md`。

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

- 全量测试：`.venv-opencode\Scripts\python.exe -m unittest discover -s tests -t .`（当前 **528 tests OK**，约 60s；会打印大量 streamlit “missing ScriptRunContext” 噪音，非失败）。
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