# 交付清单

对应 `docs/DSH_DEVELOPMENT.md` 第 6 节交付物与最终要求。所有内容均在本地，未推送 GitHub、未公开部署。

## 1. 可直接启动的应用

| 交付物 | 位置 | 状态 |
| --- | --- | --- |
| Windows 一键启动（双入口） | `一键启动.bat` | ✅ |
| 仅研究者工作台 | `研究者工作台.bat` | ✅ |
| 停止服务 | `停止应用.bat` | ✅ |
| 启动/停止脚本 | `scripts/start_all.ps1`、`scripts/stop_all.ps1` | ✅ |
| 学生端 | `coach_app.py`（8501） | ✅ |
| 研究者工作台 | `research_console.py`（8502） | ✅ |
| 演示数据生成 | `scripts/seed_demo_study.py`（首次启动自动执行） | ✅ |
| 依赖 | `requirements.txt`；配置示例 `.env.example` | ✅ |

启动入口仅绑定 `127.0.0.1`，不对外开放。

## 2. 研究者操作说明

- `docs/RESEARCHER_GUIDE.md`：登录、研究/批次、分组、阶段控制、过程监控、双评、AI 辅助、统计、导出备份、FAQ、正式研究检查清单。
- `README.md`：一键启动、两入口差异、九类困难表、数据安全、配置、测试、常见问题。

## 3. 依赖与配置示例

- `requirements.txt`：streamlit / openai / python-dotenv，版本区间固定。
- `.env.example`：`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`、`RESEARCH_CONSOLE_ACCESS_CODE`、`CREATIVE_THINKING_DB`。
- 无密钥可离线运行；配置真实密钥后同一代码路径切换到真实模型，无需改代码。

## 4. 数据字典

- `docs/DATA_DICTIONARY.md`：schema v4 全部研究表、字段含义、枚举值、导出字段、隐私与保留。
- 迁移策略：只加表/列，旧版表保留；迁移前自动备份（`src/research/store.py`）。

## 5. 演示步骤

- `docs/DEMO_WALKTHROUGH.md`：10 分钟演示脚本（学生端直接体验/研究参与者、研究者端总览/记录/双评/统计/导出），含观察点与常见问题。
- 合成演示研究：参与者 `D01`–`D08`，含前测、训练、迁移、6 份双评样例；页头标注“示例数据”。

## 6. 验收报告

- `docs/ACCEPTANCE_REPORT.md`：A–G 逐项填写，区分“代码已实现 / 离线测试通过 / 真实环境待验”。
- 测试：`python -m unittest discover -s tests -t .` → 528 项通过（2026-12-12）。
- 浏览器端到端：学生端研究参与者 `P099` 完整走通三阶段并写入研究库；研究者工作台各页可操作。

## 7. 模拟实验复现与切换真实服务

**复现（离线/演练）**

```powershell
# 独立演练库，不影响正式数据
$env:CREATIVE_THINKING_DB = "$env:TEMP\ctc-demo.db"
python scripts\seed_demo_study.py
python -m streamlit run coach_app.py --server.port 8501
python -m streamlit run research_console.py --server.port 8502
```

**切换真实服务（受控）**

1. 在 `.env` 填 `DEEPSEEK_API_KEY`；
2. 研究者工作台把研究的 `scaffold_source` 设为 `real`；
3. 用 1–2 个合成编号试跑，确认 `research_hints.source=real` 且无 `fallback_reason`；
4. 正式研究前再切换研究库路径并备份。

## 8. 合成数据与演练标记

- 演示研究标题带“（示例数据）”，页面说明“不代表真实研究结果”。
- 验收报告与本文档均注明数据为合成。
- 禁止把演示库数据当作真实研究结果；正式研究请新建研究并清空/隔离演示库。

## 9. 仍需本人确认的事项

1. 真实 `DEEPSEEK_API_KEY` 的小样本联调（模型输出质量、超时、费用）。
2. 研究授权码更换（默认 `866530` 仅体验）。
3. 评分者培训与 5–10 份合成样本试评。
4. 2–3 名初中生的界面可用性小样本试用（非研究数据）。
5. 伦理、监护人同意、数据保留期限与学校要求。

## 10. Git 与文档索引

- 提交记录见最终汇报与 `git log --oneline`。
- 代码审查：`docs/CODE_REVIEW_2026-12-12.md`
- 进度记录：`docs/DEVELOPMENT_PROGRESS.md`