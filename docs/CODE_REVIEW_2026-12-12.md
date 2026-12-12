# 代码审查报告（2026-12-12）

审查范围：`src/scaffold/`（九类困难引擎、策略、守卫、模型客户端、提示词）、`src/research/`（v4 研究库、仓储、盲评、仲裁、导出）、`src/scoring/`（κ/ICC）、`src/database.py` 的 v4 迁移。学生端/研究者端 UI 与 `analysis.py` 尚未实现，不在本次审查范围。

结论：核心数据链路可用，测试 497 项全绿；但审查发现 2 个会直接破坏数据完整性/稳定性的缺陷（已修复），若干健壮性与研究效度隐患（部分修复，其余列入建议）。

## 一、已修复（按严重度）

| # | 严重度 | 问题 | 修复 |
| --- | --- | --- | --- |
| 1 | 阻断 | `src/research/models.py:98` 两条字段写在同一行，`SyntaxError`，研究数据层完全无法导入 | 拆成两行 |
| 2 | 高 | `database._backup_if_upgrade_needed` 用 `with sqlite3.connect(...)` 探测版本；`Connection.__exit__` 只提交不关闭，Windows 下句柄泄漏，测试删临时目录报 `WinError 32`，启动时也可能锁库 | 显式 `probe.close()`（`finally`） |
| 3 | 高 | `ScaffoldService.assess` 只捕获 `ScaffoldClientError`/`DiagnosisParseError`；客户端抛其它异常时学生端直接崩 | 增加 `except Exception` 降级模板并记 `model_error:<类型>` |
| 4 | 高 | `save_scores` 允许给 `in_progress` 的运行评分，过程评分可能基于未提交/半截数据 | 仅允许 `status='completed'`，否则 `ScoreValidationError` |
| 5 | 高 | `save_arbitration` 在两名评分者缺分时仍写入 `score_a/score_b=NULL` 的仲裁记录 | 两名评分者都必须已有该维度分数，否则拒绝 |
| 6 | 中 | 模型单独判定编码、本地检测未命中时，`require_evidence=True` 会因模板开场白没有引用点而误杀合格反馈，退化成纯模板 | 仅当本地同时命中该编码时才强制引用 |
| 7 | 中 | 真实模型配置失败时静默退化为 mock，研究者无法察觉 | `ScaffoldService.build_error` 记录原因（不展示给学生） |
| 8 | 中 | `blind_queue` 未按研究过滤且逐行 N+1 查询 | 单条 SQL + `study_id` 过滤（前一轮已修） |
| 9 | 中 | 导出被 `list_runs` 默认 2000 行截断；无最终分列 | `limit=None` + `final_scores_json`/`arbitrations_json`（前一轮已修） |
| 10 | 低 | SQLite 默认 5s 锁等待，长导出/双进程时易 `database is locked` | `timeout=30` + `busy_timeout=30000`（前一轮已修） |

## 二、验证

```
.venv-opencode\Scripts\python.exe -m unittest discover -s tests -t .
Ran 497 tests in 54.8s — OK
```

新增/更新的回归测试：`tests/test_research_store.py`（评分前必须完成运行、仲裁需双评分、恢复运行、盲评按研究过滤、导出最终分优先仲裁）、`tests/test_scaffold_service.py`（未知客户端异常降级、真实模式缺密钥记录 build_error）。

## 三、未修复的建议（按优先级）

1. **`request_more` 可连续升级**：学生对同一答案连点“再多一点”可 1→2→3，每次升一级但不改答案。建议 UI 限流：同一指纹只能请求一次升级，并提示“先改一改再求助”。
2. **仲裁/导出按 `dimension` 而非 `(rubric, dimension)` 建键**：当前两套量规维度名不重复，安全；若未来量规新增重名维度会串分。建议 `score_arbitrations` 增加 `rubric_id`。
3. **守卫偏严**：`question` 必须恰好一个问号且以问号结尾、`focus` 不得含问号/箭头；真实模型常写成“你能想想……吗”而丢句号，导致退回模板。建议积累真实样本后再评估放宽，并记录 `guard:` 失败分布。
4. **禁用词误伤**：`答案(如下|是)` 会匹配“你的答案是否正确”，把合法追问误判为泄题。可改为更精确的“答案是/答案如下+具体内容”模式。
5. **检测器为启发式**：`extract_concepts` 依赖标点切分，学生写整句时概念数偏低；`D1-3` 的 objective 兜底可能放大误判。正式研究应在报告中说明“模型诊断为主体、规则为兜底”，并用真实语料校准词表。
6. **textstats 归类**：`term in concept or concept in term` 双向子串会把“水合物”归到“水”；`_LEXICON` 顺序决定多类别命中优先级。建议改为最长词优先 + 明确类别优先级。
7. **模型调用成本/频率**：每次提交都会请求模型，无速率限制；研究实施时建议每参与者每阶段限次，并记录 token 用量（当前只记 `latency_ms`）。
8. **待补测试**：v4 迁移备份文件生成、`analysis.py` 描述统计与组间比较、UI 端到端。
9. **待实现**：`src/research/analysis.py`（配对/组间检验、AI-人工一致性汇总）、`coach_app.py`、`research_console.py`、一键启动脚本。

## 四、复现方式

```powershell
cd E:\26暑期项目\chuang\creative-thinking-coach
.venv-opencode\Scripts\python.exe -m unittest tests.test_scaffold_service tests.test_research_store tests.test_scoring_kappa
```