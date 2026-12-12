# 给 Codex 的审阅提示词

把下面这段直接粘给 Codex（在项目根目录启动）：

---

请独立审阅这个项目：

`E:\26暑期项目\chuang\creative-thinking-coach`

背景材料：`docs/CODEX_REVIEW_PACK.docx`（图文说明）。如果无法读取 docx，就看 `docs/CODEX_REVIEW_NOTES.md`。
先自己读 `README.md`、`docs/DSH_DEVELOPMENT.md`、`docs/ACCEPTANCE_REPORT.md`，再读代码。
不要相信文档里的结论，逐项核实。

请重点检查：

1. 三阶段流程（前测 / 训练 / 迁移后测）的状态推进、续做、重复提交与断点恢复；
2. 九类困难的检测与三层支架是否符合需求，是否会越级、重复或直接泄露答案；
3. 对照组是否真的没有 AI，迁移后测是否完全无提示；
4. 研究数据（SQLite schema v4）的迁移、双评盲评、仲裁、统计与导出是否一致可靠；
5. 安全与隐私：研究者口令、API 密钥、日志、SQL 注入、错误信息；
6. 边界情况：空/超长回答、模型超时或非法输出、并发写入；
7. 测试是否覆盖上述风险；运行 `python -m unittest discover -s tests -t .` 验证。

约束：不要改变研究理论框架（三阶段、九类困难、三层支架、双评流程），不要使用真实学生数据，不要联网调用真实模型。

输出：按严重性列出问题（位置、复现步骤、影响、建议修法），并给出你实际运行的命令与结果。不要只复述文档。

---

## 说明

- 学生端入口：`coach_app.py`；研究者端：`research_console.py`；支架引擎：`src/scaffold/`；研究数据层：`src/research/`。
- 启动：双击 `启动应用.bat`（学生端 8501，研究者端 8502）。
- 演示库：`data/research.db`（编号 D01–D07、P099–P101，无真实学生数据）。
- 研究者口令：默认 `866530`，仅本机演示用，正式研究须改环境变量 `RESEARCH_CONSOLE_PASSCODE`。
