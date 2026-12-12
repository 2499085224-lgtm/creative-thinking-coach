# 学生单入口采集 · 验收报告

> 对应需求：`docs/DSH_STUDENT_COLLECTION.md`。验收时间：2026-12-12。所有验证使用 `data/e2e.db`、合成编号（P3001 等）与模拟/临时模型，不接触真实研究库、`.env` 中的密钥、真实学生或外部收件端点。

## 1. 验收环境

| 项目 | 值 |
| --- | --- |
| 学生端 | `streamlit run coach_app.py --server.port 8521`（`CREATIVE_THINKING_DB=data/e2e.db`、`CT_APP_ENV=development`） |
| 研究者控制台 | 未启动（验收全程） |
| 收件服务 | `tools/upload_server.py --host 127.0.0.1 --port 8766 --inbox data/tmp_upload_inbox --token tk_test`（仅协议验收） |
| 浏览器 | Playwright Chromium：1366×768、390×844 |
| 测试 | `python -m unittest discover -s tests -t .` → **572 项通过** |

## 2. A—F 逐项结论

| 验收项 | 结论 | 证据与说明 |
| --- | --- | --- |
| **单入口** | 通过 | 临时库中生成 8 个参与码，仅凭 `TKWD-RS36` 进入；控制台全程未启动。错码提示“没有找到这个编号”；同码第二窗口提示“正在另一台设备上作答”，可“在这里继续”接管；已完成者再次进入直接到完成页，不新增提交。 |
| **两组全程** | 通过 | 实验组 P3001：前测 3 项 → 训练 3 阶段（困难识别、可点提示但未点）→ 迁移后测 3 项 → 完成页，九项齐全；对照组 P002（上一轮界面验收）：训练页无提示按钮，`ai_interactions=0`、`hints=0`；实验组 P001 观察到 D1-1 连续求助 1→2 级。前测与迁移阶段无模型调用。 |
| **断线与隔离** | 部分通过 | 已验证：刷新续做、换窗口同码接管、P001/P002 不同参与者交错作答互不串数据、断网下载同一快照（重复下载 4 次 SHA256 一致）。**未实测**：磁盘写满/数据库只读等写盘失败、极慢网络超时。代码对写入失败有异常保护与提示，但未做故障注入。 |
| **真实文件** | 部分通过 | 1366×768 与 390×844 均走通登录/欢迎/完成页；P3001 下载 JSON 与数据库逐项比对：九项答案、链节点、逐版原文 19 条、`timing` 阶段事件、`integrity` 复算一致；`validation.errors=[]`。**未实测**：真实手机、微信内置浏览器、iOS Safari；仅 Chromium 视口模拟。 |
| **自动回收** | 部分通过 | 本机服务端到端：成功 200、重复 200（同回执）、同提交号异内容 409、错误口令 401；学生端完成页在服务开启时出现上传按钮，断开服务仍可下载同一快照（上一轮已验收）。**未实测**：超时、权限拒绝、错误回执展示的全部组合（单元测试覆盖了失败分支）。 |
| **离线检查** | 通过 | 合成收件箱 6 个文件（1 正常、1 损坏、1 重复、1 篡改冲突、1 名单外、缺 2 人）：报告“有效 1 / 重复 1 / 冲突 1 / 无效 1 / 名单外 1 / 缺 P3002、P3003”；zip 只含 1 份原件 + 清单；CSV 与研究编号一致；扫描只读，未改原件。 |

## 3. 数据完整性抽查（P3001）

- 文件：`E2E-2026_e259c79585a9472d8c484816_P3001_20261212T115140_fe5144ab.json`
- `meta`：`participant_id=P3001`、`group=experiment`、`mode=formal`、`submitted_at`、`submission_id=fe5144ab56214dc8`；不含姓名。
- 九块结构齐全：`meta`、`pretest`、`training`、`posttest`、`ai_interactions`、`difficulty_history`、`revision_history`、`timing`、`transfer`。
- 原始回答与库中 `research_responses` 九项逐字一致；`revision_history` 19 条、`timing.by_phase.training.stages=7`；迁移锚点 `rusting` 等齐全。
- `integrity.sha256` 声明的值与去掉 `integrity`/`validation` 后复算的值一致；篡改任意正文后 `integrity_ok()` 返回 False（有单测）。

## 4. 自动化测试

```powershell
python -m unittest tests.test_research_submission tests.test_upload_server tests.test_research_receiver -v
python -m unittest discover -s tests -t . -v
```

- 收件/提交/上传相关：提交契约、摘要复算、重复、冲突、401、超时/离线分支、名单外编号、名单列兼容（`participant_id`/`participant_code`）。
- 全量：**572 passed**（离线临时库，未调用真实模型）。

## 5. 实际截图

| 桌面 1366×768 | 手机 390×844 |
| --- | --- |
| ![参与码入口](images/student-collection/01-桌面-参与码入口.png) | ![手机参与码入口](images/student-collection/03-手机-参与码入口.png) |
| ![完成页](images/student-collection/02-桌面-完成页.png) | ![手机完成页](images/student-collection/04-手机-完成页.png) |

## 6. 已知限制与待人工确认

1. 未在真正空项目副本上从零双击启动；验收使用现有项目 + 临时数据库。
2. 未做真机/微信/iOS 实测；移动端为 Chromium 390×844 视口。
3. 自动上传仅在本机回环地址验证；公网 HTTPS、反向代理、跨网段未验证。
4. 上传超时/权限拒绝仅有单元测试，未有真实网络故障注入记录。
5. 两份旧数据文件（P001/P002，schema 1.0）生成于摘要字段修复前，`integrity` 可能不可复算；本轮新文件均通过。研究正式使用前建议用新版本重新走一遍。
6. 编号表默认明文 CSV 存在项目根目录，正式研究请放入受控目录并备份；泄漏后可用 `CT_ENTRY_PEPPER` 轮换。
