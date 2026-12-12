# 数据字典（研究版 schema v4）

数据库：SQLite，默认 `data/research.db`；可用环境变量 `CREATIVE_THINKING_DB` 指向其他文件。
所有时间字段为 ISO 8601 本地时区字符串；`id` 为整数主键（`research_*` 的主键 id 为字符串 UUID）。
学生姓名不在研究库中；`student_id` 仅用于学校内部编码，可留空。

## 1. 研究组织

### studies

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 研究 ID |
| title | TEXT | 研究名称（学生端下拉显示） |
| description | TEXT | 说明，不含真实身份信息 |
| status | TEXT | `draft` / `recruiting` / `running` / `closed` / `archived` |
| config_json | TEXT | 研究配置：`pretest_task`、`training_task`、`posttest_task`、`scaffold_source`（`real`/`mock`）等 |
| created_at / updated_at | TEXT | 创建/更新时间 |

### batches

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 批次 ID |
| study_id | TEXT | 所属研究 |
| label | TEXT | 如“2026 秋季第一场” |
| note | TEXT | 备注 |
| created_at | TEXT | 创建时间 |

### participants

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 参与者 ID |
| study_id | TEXT | 所属研究 |
| participant_code | TEXT | 匿名编号（3–30 位，自动转大写，唯一于研究内） |
| batch_id | TEXT | 批次，可为空 |
| group_name | TEXT | `experiment` / `control` / `unassigned` |
| student_id | TEXT | 可选校内编码；不要写姓名 |
| note | TEXT | 备注（避免敏感信息） |
| created_at | TEXT | 录入时间 |

### rubric_versions

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 量规版本 ID |
| name | TEXT | `transfer_v1` / `process_v1` |
| version | TEXT | 版本号 |
| dimensions_json | TEXT | 维度、分值、锚点（见 `src/research/rubrics.py`） |
| active | INTEGER | 1=当前可用 |
| created_at | TEXT | 写入时间 |

## 2. 运行与过程数据

### research_runs（一次“阶段作答”= 一个 run）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 运行 ID |
| study_id | TEXT | 研究 |
| participant_id | INTEGER | 参与者 |
| phase | TEXT | `pretest` / `training` / `posttest` |
| task_id | TEXT | `apple_browning` / `iron_rust` |
| group_name | TEXT | 运行创建时冻结的组别（改派不影响已有运行） |
| status | TEXT | `in_progress` / `completed` / `abandoned` |
| scenario_title | TEXT | 情境标题 |
| started_at / completed_at | TEXT | 开始/完成时间 |
| config_json | TEXT | 运行配置（如是否允许提示） |

### research_responses（每阶段每次尝试的作答）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 回答 ID |
| run_id | TEXT | 所属运行 |
| step_key | TEXT | `concept` / `logic` / `question` / `concept_final` / `logic_final` / `question_final` / `final_answer` |
| attempt_number | INTEGER | 第几次尝试（1 起） |
| answer_text | TEXT | 学生原文，未改写 |
| duration_seconds | INTEGER | 从页面进入本阶段到本次保存的秒数 |
| created_at | TEXT | 保存时间 |

### research_hints（每次求助或自动检出）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 提示 ID |
| run_id | TEXT | 所属运行 |
| step_key | TEXT | `concept` / `logic` / `question` |
| difficulty_code | TEXT | `D1-1`…`D3-3` 或 `NONE` |
| level | INTEGER | 0–3；0 表示维持性提示 |
| message | TEXT | 学生看到的提示原文 |
| focus | TEXT | 模型聚焦句；模板路径为空 |
| answer_fingerprint | TEXT | 作答归一化文本 SHA-256（空作答为空） |
| evidence_json | TEXT | 本地检测器证据片段数组 |
| source | TEXT | `real` / `mock` / `template` / `fallback` |
| reason | TEXT | 策略裁决原因（如“同级重复请求升级”） |
| fallback_reason | TEXT | 模型失败/守卫拒绝原因 |
| model_name | TEXT | 模型名（模板路径为空） |
| prompt_version / policy_version | TEXT | 提示词/策略版本，便于复现 |
| latency_ms | INTEGER | 模型往返毫秒 |
| requested_more | INTEGER | 是否点击“再给一点提示” |
| detector_json | TEXT | 检测器完整输出（含各候选分数） |
| created_at | TEXT | 时间 |

### research_events（过程事件）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 事件 ID |
| run_id | TEXT | 所属运行 |
| event_key | TEXT | 幂等键（重复写入被忽略） |
| event_type | TEXT | `run_started` / `run_resumed` / `stage_submitted` / `hint_requested` / `hint_returned` / `hint_failed` / `stage_locked` 等 |
| step_key | TEXT | 相关步骤 |
| metadata_json | TEXT | 小型 JSON；不写答案正文 |
| created_at | TEXT | 时间 |

## 3. 评分

### score_items（每维度一行）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 记录 ID |
| run_id | TEXT | 被评运行 |
| participant_id | INTEGER | 参与者 |
| rubric_id | TEXT | `transfer_v1` / `process_v1` |
| phase | TEXT | 与运行一致 |
| dimension | TEXT | `concept_fluency`…`question_quality`；过程量规为 `difficulty_engagement`… |
| score | REAL | 分数（整数校验） |
| rater_type | TEXT | `human` / `ai` |
| rater_id | TEXT | `R1`/`R2` 或 `ai` |
| blind_group | TEXT | 盲评批次 |
| notes | TEXT | 评分理由（可选，避免写入身份信息） |
| detail_json | TEXT | 维度明细/模型原始返回 |
| created_at | TEXT | 时间 |

### score_arbitrations（分歧仲裁）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 仲裁 ID |
| run_id | TEXT | 运行 |
| dimension | TEXT | 维度 |
| rater_a / rater_b | TEXT | 两位评分者 |
| score_a / score_b | REAL | 原始分 |
| final_score | REAL | 仲裁分 |
| reason | TEXT | 仲裁理由 |
| arbiter | TEXT | 仲裁者 |
| created_at | TEXT | 时间 |

### audit_log（研究管理操作）

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | INTEGER PK | 日志 ID |
| actor | TEXT | 例如 `researcher` |
| action | TEXT | `create_study` / `assign_group` / `remove_participant` / `reset_password` / `lock_stage` 等 |
| target_type / target_id | TEXT | 对象类型/ID |
| detail_json | TEXT | 变更前后摘要（不含答案正文） |
| created_at | TEXT | 时间 |

## 4. 旧版表（保留兼容，不删除）

`students`、`training_sessions`、`training_responses`、`hint_records`、`analysis_records`、`transfer_records`、`training_events`、`stage_instances` 属于旧版单会话原型（`app.py`），研究版不读写；迁移只做加法。

## 5. 导出

- **宽表 CSV**：一行一名参与者，列包括编号、批次、组别、三个阶段完成情况、前后测原文、训练三关最终答案、各困难次数与最高提示级别、R1/R2/仲裁/AI 六维分与总分。
- **JSON**：`export_json` 提供 studies/participants/runs/responses/hints/scores/arbitrations 的完整嵌套。
- **盲评包**：只含记录码、量规文本、待评答案；不含组别、轮次、AI 来源。映射表单独导出并标注泄露风险。

## 6. 隐私与保留

- 研究库不存姓名、学号之外的身份信息；导出前请再次检查 `note` 字段。
- 备份目录 `data/backups/` 与研究库同等敏感；建议加密磁盘或受控目录。
- 撤回参与者会删除其 runs / responses / hints / events 与评分，并写审计。