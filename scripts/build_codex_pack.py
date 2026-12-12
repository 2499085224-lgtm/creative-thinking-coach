"""Build the illustrated Word review pack for Codex.

Usage:
    python scripts/build_codex_pack.py
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images" / "showcase"
OUT = ROOT / "docs" / "CODEX_REVIEW_PACK.docx"

GREEN = RGBColor(0x2F, 0x6B, 0x4F)
INK = RGBColor(0x23, 0x2A, 0x27)
MUTED = RGBColor(0x5F, 0x6B, 0x66)
CREAM = "F5F1E8"


def set_cell_shading(cell, color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def set_cn_font(run, name: str = "微软雅黑", size: float | None = None, color=None, bold=None) -> None:
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color
    if bold is not None:
        run.bold = bold


def heading(doc: Document, text: str, level: int = 1) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14 if level == 1 else 10)
    p.paragraph_format.space_after = Pt(6)
    run = p.add_run(text)
    set_cn_font(run, size=16 if level == 1 else 12.5, color=GREEN, bold=True)
    if level == 1:
        pPr = p._p.get_or_add_pPr()
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "8")
        bottom.set(qn("w:space"), "4")
        bottom.set(qn("w:color"), "2F6B4F")
        borders.append(bottom)
        pPr.append(borders)


def para(doc: Document, text: str, *, size: float = 10.5, color=INK, bold: bool = False,
         space_after: float = 4, align=None) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.35
    if align is not None:
        p.alignment = align
    run = p.add_run(text)
    set_cn_font(run, size=size, color=color, bold=bold)


def bullet(doc: Document, text: str) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(text)
    set_cn_font(run, size=10.5, color=INK)


def caption(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(10)
    run = p.add_run(text)
    set_cn_font(run, size=9, color=MUTED)


def image(doc: Document, name: str, text: str, width_cm: float = 15.8) -> None:
    path = IMAGES / name
    if not path.exists():
        raise FileNotFoundError(path)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(str(path), width=Cm(width_cm))
    caption(doc, text)


def table(doc: Document, header: list[str], rows: list[list[str]], widths: list[float] | None = None) -> None:
    t = doc.add_table(rows=1, cols=len(header))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.style = "Table Grid"
    for idx, text in enumerate(header):
        cell = t.rows[0].cells[idx]
        set_cell_shading(cell, "2F6B4F")
        cell.text = ""
        run = cell.paragraphs[0].add_run(text)
        set_cn_font(run, size=9.5, color=RGBColor(0xFF, 0xFF, 0xFF), bold=True)
    for row in rows:
        cells = t.add_row().cells
        for idx, text in enumerate(row):
            cells[idx].text = ""
            run = cells[idx].paragraphs[0].add_run(text)
            set_cn_font(run, size=9, color=INK)
    if widths:
        for row in t.rows:
            for idx, width in enumerate(widths):
                row.cells[idx].width = Cm(width)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def build() -> Path:
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.2)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(10.5)
    style.font.color.rgb = INK
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

    # Footer
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run("思维实验室 · 实现图文说明 · 给 Codex 的审阅包 · 2026-12-12")
    set_cn_font(run, size=8, color=MUTED)

    # Cover
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("思维实验室")
    set_cn_font(run, size=30, color=GREEN, bold=True)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("科学问题创造性思维训练智能体")
    set_cn_font(run, size=20, color=INK, bold=True)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("实现图文说明 · 给 Codex 的审阅包")
    set_cn_font(run, size=13, color=MUTED)
    doc.add_paragraph()
    para(doc, "本文件用真实运行截图说明系统的样子与行为，供独立代码审阅使用。", align=WD_ALIGN_PARAGRAPH.CENTER, color=MUTED)
    para(doc, "项目路径：E:\\26暑期项目\\chuang\\creative-thinking-coach", align=WD_ALIGN_PARAGRAPH.CENTER, color=MUTED)
    para(doc, "版本：2026-12-12 本轮修复后（含未提交改动）", align=WD_ALIGN_PARAGRAPH.CENTER, color=MUTED)
    doc.add_page_break()

    # What this is
    heading(doc, "1. 先看这里：这是什么、怎么用这份材料")
    para(doc,
         "这是一个面向初中生的科学问题创造性思维训练应用，同时支持一项院课题的实验实施："
         "前测（无 AI）→ 训练（实验组有支架、对照组无支架）→ 迁移后测（无 AI）。"
         "系统记录学生的每次作答、提示请求与阶段事件，供研究者做双评、AI 辅助评分与统计。")
    para(doc, "本材料不是宣传页，而是“实现档案”。建议审阅顺序：")
    bullet(doc, "先读本文件，了解运行形态与关键机制；")
    bullet(doc, "再读仓库 README.md、docs/DSH_DEVELOPMENT.md（需求）、docs/ACCEPTANCE_REPORT.md（验收）；")
    bullet(doc, "然后看代码：coach_app.py（学生端）、research_console.py（研究者端）、src/scaffold/（九类困难与支架）、src/research/（研究数据层）；")
    bullet(doc, "最后跑测试：python -m unittest discover -s tests -t .（当前 528 项通过，不需要联网或真实 API）。")
    para(doc, "截图全部来自本机真实运行，数据库是临时演示库（编号 D01–D07、P099–P101），不含真实学生数据。", color=MUTED, size=9.5)

    heading(doc, "2. 研究设计与学生动线")
    para(doc, "学生只需要一个参与者编号，不需要账号密码。进入后按三个页签推进，系统按阶段自动保存。")
    table(
        doc,
        ["阶段", "是否有 AI", "学生做什么", "系统记录什么"],
        [
            ["前测", "无", "围绕“苹果切开为什么变色”独立写概念、逻辑链、问题", "首次作答文本、用时、完成状态"],
            ["训练", "实验组有；对照组无", "概念发散 → 因果链 → 科学提问，每阶段可求助", "每次尝试、提示层级、提示文本、采用情况"],
            ["迁移后测", "无", "独立完成“铁钉生锈”新情境", "最终作答；作为迁移与评分主材料"],
        ],
        widths=[2.2, 3.2, 6.4, 4.6],
    )
    para(doc, "对照组在训练阶段看到与实验组相同的任务，但不出现求助按钮，也不会调用模型；"
              "两组的前测和后测完全一致，保证比较公平。", size=9.5, color=MUTED)

    heading(doc, "3. 学生端真实界面")
    image(doc, "showcase-03-student-pretest.png", "图 1  前测：无 AI，提示“这一步帮助研究者了解起点”。")
    image(doc, "showcase-04b-student-hint-level1.png", "图 2  训练·概念发散：请求帮助后先给“第 1 级”开放性启发，只指方向，不给答案。")
    image(doc, "showcase-05-student-hint-level2.png", "图 3  同一回答再次求助：升到第 2 级，指出具体缺失（日常词 → 科学概念）。")
    image(doc, "showcase-06-student-hint-level3.png", "图 4  第三次求助：第 3 级给可套用句式，学生仍须自己填。")
    para(doc, "三层支架的差异不是“越来越长”，而是帮助类型不同：方向 → 定位 → 结构。"
              "同一回答内重复求助不重复给同级提示；学生修改回答后，重新从第 1 级开始。", size=9.5, color=MUTED)
    image(doc, "showcase-07-student-logic-chain.png", "图 5  因果链：节点式编辑，可增删、上下移动，也可切换为整段文本。")
    image(doc, "showcase-08-student-question-hint.png", "图 6  科学提问：识别“泛泛的为什么”，引导补充可改变/可测量的因素。")
    image(doc, "showcase-09-student-transfer.png", "图 7  迁移后测：新情境（铁钉生锈），明确“没有 AI 提示，请独立完成”。")
    image(doc, "showcase-10-student-complete.png", "图 8  完成页：只显示编号，提示可交给研究者确认。")

    heading(doc, "4. 九类困难与差异化支架（实现口径）")
    para(doc, "需求文档定义了 D1（概念）、D2（逻辑）、D3（提问）三组九类困难。实现上采用“规则检测 + 模型判断”的组合："
              "规则先给出可解释的候选，模型在受控输出结构内确认；两者都不可用时回退到规则结果，模型不可用不影响流程。")
    table(
        doc,
        ["代码", "困难", "典型信号", "第 1 级（方向）", "第 2 级（定位）", "第 3 级（结构）"],
        [
            ["D1-1", "日常词混入", "苹果、果肉、好吃", "把日常词换成科学概念", "指出哪几个词需要替换", "给“现象→概念”句式"],
            ["D1-2", "概念类别单一", "只写物质，没有条件/变化", "换一个角度想", "点出缺少的类别", "给分类清单框架"],
            ["D1-3", "概念空泛", "东西、变化、影响", "把模糊词变具体", "追问“具体指什么”", "给具体化句式"],
            ["D2-1", "因果跳跃", "A 直接到 C", "补上中间一步", "指出断点位置", "给“因为…所以…”链"],
            ["D2-2", "循环/同义反复", "A 因为 A", "区分原因与结果", "指出重复处", "给“先…再…最后…”结构"],
            ["D2-3", "缺少机制", "只说“会变色”", "问“怎么发生的”", "指向机制词（酶、氧化）", "给机制链模板"],
            ["D3-1", "泛泛的为什么", "为什么会…", "改写成可检验问题", "提示改变/测量因素", "给“如果…会…”句式"],
            ["D3-2", "不可检验", "能不能让它更好", "聚焦可观察结果", "指出不可测量处", "给操作化句式"],
            ["D3-3", "变量不清", "温度有影响吗", "明确改变什么、测什么", "指出缺失变量", "给变量对照表"],
        ],
        widths=[1.4, 2.1, 2.7, 3.2, 3.4, 3.4],
    )
    para(doc, "提示文案不是通用鼓励，而是引用学生原话、指出具体位置，再给最小一步。"
              "完整模板在 src/scaffold/library.py，规则在 detectors.py，调用与层级策略在 policy.py / service.py。", size=9.5, color=MUTED)

    heading(doc, "5. 研究者工作台")
    image(doc, "showcase-00-console-login.png", "图 9  研究者入口：口令保护；默认口令仅供本机演示，正式研究须修改。")
    image(doc, "showcase-11-console-overview-updated.png", "图 10  概览：参与者、分组、各阶段完成情况与提示层级分布。")
    image(doc, "showcase-12-console-records.png", "图 11  训练记录：逐条查看作答、提示与事件日志，可导出单次运行 JSON。")
    image(doc, "showcase-13-console-review.png", "图 12  双评工作台：盲评队列隐藏组别，差异 ≥2 分进入仲裁。")
    image(doc, "showcase-14-console-ai.png", "图 13  AI 辅助评分：独立于人工双评；无密钥时可切换规则演示，结果标注来源。")
    image(doc, "showcase-15-console-stats.png", "图 14  统计分析：描述统计、组间比较、前后测增益与效应量。")
    image(doc, "showcase-16-console-export.png", "图 15  导出与备份：长表（每次运行一行）、审计日志、数据库备份。")

    heading(doc, "6. 数据与工程实现")
    table(
        doc,
        ["层", "位置", "职责"],
        [
            ["学生端", "coach_app.py", "三阶段流程、节点式逻辑链、求助交互、自动保存与续做"],
            ["研究者端", "research_console.py", "研究/批次/参与者、记录查看、双评、AI 评分、统计、导出、备份"],
            ["支架引擎", "src/scaffold/", "九类困难定义、规则检测、层级策略、模板库、模型结构化调用与回退"],
            ["研究数据", "src/research/", "研究库 schema v4、评分、仲裁、统计、AI 评分与导出"],
            ["旧版兼容", "app.py + src/*.py", "原有三阶段训练与 SQLite v3 数据保持可用，不被新入口破坏"],
        ],
        widths=[2.4, 4.8, 8.8],
    )
    para(doc, "技术栈：Python 3.12、Streamlit、SQLite（WAL）、OpenAI 兼容接口（DeepSeek）。"
              "不需要前端构建；双击“启动应用.bat”即可同时启动学生端 8501 与研究者端 8502。")
    para(doc, "隐私与安全：学生只用编号；不采集姓名；密钥只从环境变量/.env 读取，不入库、不写日志；"
              "研究者口令可用环境变量覆盖；导出为本地 CSV/JSON，不自动上传。")

    heading(doc, "7. 验证状态")
    bullet(doc, "528 项离线测试通过（python -m unittest discover -s tests -t .），覆盖检测、策略、层级、模型回退、数据库迁移、双评、仲裁、统计与导出。")
    bullet(doc, "浏览器端到端：研究者登录 → 概览 → 参与者 → 记录 → 双评 → AI 评分 → 统计 → 导出；学生端前测 → 三层提示 → 逻辑链 → 提问 → 迁移 → 完成。")
    bullet(doc, "旧数据兼容：schema v3 自动增量迁移到 v4；旧入口 app.py 与 335 项旧测试保持通过。")
    bullet(doc, "本轮截图过程中发现并修复：概览阶段统计全 0、研究者端原本无登录、提示层级英文标签、侧栏完成状态只显示前测、导出表标题与粒度不符。")

    heading(doc, "8. 已知边界与需要人工确认的事")
    bullet(doc, "真实模型 API 尚未在正式网络环境联调；当前验证使用模拟响应与规则回退。")
    bullet(doc, "默认研究者口令 866530 只适合本机演示；正式使用前必须通过环境变量 RESEARCH_CONSOLE_PASSCODE 修改。")
    bullet(doc, "九类困难模板需要学科教师试用后微调措辞；AI 评分的效度需要与人工双评对照后再决定是否用于正式分析。")
    bullet(doc, "初中生可用性尚未做真实课堂试用；当前只做了开发者走查与浏览器端到端测试。")
    bullet(doc, "研究伦理、知情同意、数据保留期限需由研究者与学校确认。")

    heading(doc, "9. 建议 Codex 这样审")
    para(doc, "请把它当作一个真实项目做独立审查：先自己读代码和文档，再判断下面的说法是否成立，不要只看这份说明。")
    bullet(doc, "正确性：三阶段状态机能否续做、重复提交、断点恢复；提示层级是否会越级或重复。")
    bullet(doc, "数据一致性：schema 迁移是否幂等；双评/仲裁/统计是否只使用已完成且有效的记录；导出是否泄露组别给评分者。")
    bullet(doc, "安全与隐私：口令、密钥、日志、错误信息是否可能泄露敏感内容；SQL 是否参数化。")
    bullet(doc, "边界与失败：模型超时、返回非法 JSON、空回答、超长回答、并发写入时的行为。")
    bullet(doc, "研究效度：对照组是否真的没有 AI；迁移后测是否完全无提示；AI 评分是否与人工评分隔离。")
    para(doc, "约束：不要改变研究理论框架（三阶段、九类困难、三层支架、双评流程），不要引入真实学生数据，不要联网调用真实模型。"
              "可以提结构性重构建议，但请先给出可复现的问题与影响。", size=9.5, color=MUTED)

    para(doc, "附：更完整的验收证据见 docs/ACCEPTANCE_REPORT.md；研究操作见 docs/RESEARCHER_GUIDE.md；"
              "评分口径见 docs/SCORING_PROTOCOL.md 与 docs/DATA_DICTIONARY.md。", size=9, color=MUTED)

    doc.core_properties.title = "思维实验室 · 实现图文说明（给 Codex 的审阅包）"
    doc.core_properties.author = "Research Training App"
    doc.core_properties.subject = "科学问题创造性思维训练智能体"
    doc.save(OUT)
    return OUT


if __name__ == "__main__":
    path = build()
    print(path)