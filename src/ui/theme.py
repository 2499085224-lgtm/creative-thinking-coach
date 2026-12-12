"""共享视觉系统：Indigo 教育产品风格（浅色、克制、留白、线性图标）。

设计要点：
- 统一设计令牌（颜色 / 字号 / 圆角 / 阴影 / 间距）；
- 学生端 1280px 内容宽度、顶部导航；研究者端 236px 固定侧栏、全宽内容；
- 全部离线：系统字体栈 + 内联 SVG，不加载任何外部资源；
- 隐藏 Streamlit 默认工具栏、Deploy、页脚等开发痕迹。
"""

from __future__ import annotations

import html
import re
from typing import Iterable, Sequence
from urllib.parse import quote

import streamlit as st

from src.ui.illustrations import brand_mark, empty_scene, icon

PALETTE = {
    "brand": "#4F46E5",
    "brand_hover": "#4338CA",
    "brand_soft": "#EEF2FF",
    "brand_ink": "#3730A3",
    "bg": "#F7F8FC",
    "surface": "#FFFFFF",
    "ink": "#172033",
    "muted": "#64748B",
    "muted_2": "#94A3B8",
    "line": "#E5E7EB",
    "line_strong": "#CBD5E1",
    "teal": "#0D9488",
    "teal_soft": "#ECFDF5",
    "ai_bg": "#F0F3FF",
    "ai_line": "#DDE1FB",
    "amber": "#B45309",
    "amber_soft": "#FFFBEB",
    "danger": "#DC2626",
}

_FONT = (
    '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", '
    '"Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", "Source Han Sans SC", '
    "system-ui, sans-serif"
)

NAV_ORDER = ["grid", "sliders", "users", "list", "clipboard", "sparkle", "chart", "database"]


def _mask_uri(name: str) -> str:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="black" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{icon(name)}</svg>"
    )
    return "data:image/svg+xml," + quote(svg, safe="")


def _base_css() -> str:
    return f"""
<style>
:root {{
  --brand: {PALETTE['brand']}; --brand-hover: {PALETTE['brand_hover']};
  --brand-soft: {PALETTE['brand_soft']}; --brand-ink: {PALETTE['brand_ink']};
  --bg: {PALETTE['bg']}; --surface: #FFFFFF; --ink: {PALETTE['ink']};
  --muted: {PALETTE['muted']}; --muted-2: {PALETTE['muted_2']};
  --line: {PALETTE['line']}; --line-strong: {PALETTE['line_strong']};
  --teal: {PALETTE['teal']}; --teal-soft: {PALETTE['teal_soft']};
  --ai-bg: {PALETTE['ai_bg']}; --ai-line: {PALETTE['ai_line']};
  --amber: {PALETTE['amber']}; --amber-soft: {PALETTE['amber_soft']};
  --radius-sm: 9px; --radius: 13px; --radius-lg: 18px;
  --shadow-sm: 0 1px 2px rgba(15,23,42,.04), 0 1px 3px rgba(15,23,42,.05);
  --shadow: 0 10px 30px rgba(15,23,42,.06);
}}
html, body, [class*="css"] {{ font-family: {_FONT}; }}
.stApp {{ background: var(--bg); color: var(--ink); }}
h1, h2, h3, h4 {{ color: var(--ink); letter-spacing: -0.015em; }}
p, li {{ line-height: 1.75; }}

/* 隐藏 Streamlit 开发痕迹 */
header[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stStatusWidget"], #MainMenu, footer, .stDeployButton {{ display: none !important; }}
[data-testid="stSidebarCollapsedControl"] {{ display: none !important; }}

/* 主容器 */
[data-testid="stMainBlockContainer"], .block-container {{
  max-width: 1280px; padding: 20px 28px 64px;
}}
[data-testid="stVerticalBlock"] {{ gap: 0.85rem; }}
[data-testid="stHorizontalBlock"] {{ gap: 1.15rem; }}
[data-testid="stVerticalBlockBorderWrapper"] {{
  border: 1px solid var(--line) !important; border-radius: 16px !important;
  background: #fff; box-shadow: var(--shadow-sm); padding: 4px 2px;
}}
[data-testid="stVerticalBlockBorderWrapper"] > div {{ padding: 12px 14px 10px; }}

/* 文字层级 */
[data-testid="stWidgetLabel"] p {{ font-size: 13px; font-weight: 600; color: #334155; }}
[data-testid="stCaptionContainer"], .stCaption {{ color: var(--muted) !important; font-size: 12.5px !important; }}
hr {{ border-color: var(--line); }}

/* 输入控件 */
.stTextInput input, .stTextArea textarea, .stNumberInput input {{
  border-radius: 10px !important; background: #fff !important; color: var(--ink) !important;
  border: 1px solid var(--line) !important; font-size: 15px !important;
  line-height: 1.8 !important; box-shadow: var(--shadow-sm) !important;
}}
.stTextArea textarea {{ padding: 14px 15px !important; }}
.stTextInput input {{ padding: 10px 13px !important; }}
.stTextInput input:focus, .stTextArea textarea:focus, .stNumberInput input:focus {{
  border-color: var(--brand) !important; box-shadow: 0 0 0 4px rgba(79,70,229,.10) !important;
}}
.stTextArea textarea::placeholder, .stTextInput input::placeholder {{ color: #A3AEC2 !important; }}
[data-testid="InputInstructions"] {{ display: none !important; }}
[data-baseweb="select"] > div {{
  border-radius: 10px !important; border-color: var(--line) !important;
  background: #fff !important; font-size: 14px !important; min-height: 40px;
  box-shadow: var(--shadow-sm) !important;
}}
[data-baseweb="select"] > div:hover {{ border-color: var(--line-strong) !important; }}
[data-baseweb="popover"] {{ border-radius: 12px !important; }}
.stRadio > div {{ gap: 4px; }}

/* 按钮 */
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button {{
  border-radius: 10px; font-weight: 600; font-size: 14px; min-height: 40px;
  border: 1px solid var(--line); background: #fff; color: var(--ink);
  box-shadow: var(--shadow-sm); transition: all .15s ease;
}}
.stButton > button:hover, .stDownloadButton > button:hover {{
  border-color: #C7D2FE; background: #F8FAFF; color: var(--brand-hover);
}}
.stButton > button:focus:not(:active), .stFormSubmitButton > button:focus:not(:active) {{
  border-color: var(--brand); color: var(--brand-hover); box-shadow: 0 0 0 3px rgba(79,70,229,.12);
}}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primaryFormSubmit"],
[data-testid="stBaseButton-primaryFormSubmit"] {{
  background: var(--brand); border-color: var(--brand); color: #fff;
  box-shadow: 0 6px 16px rgba(79,70,229,.22);
}}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primary"]:hover,
.stFormSubmitButton > button[kind="primaryFormSubmit"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:hover {{
  background: var(--brand-hover); border-color: var(--brand-hover); color: #fff;
}}
/* 登录表单的提交键：部分 Streamlit 版本使用 primaryFormSubmit */
[data-testid="stForm"] [data-testid="stBaseButton-primaryFormSubmit"] {{
  background: var(--brand); border-color: var(--brand); color: #fff;
  box-shadow: 0 6px 16px rgba(79,70,229,.22);
}}
[data-testid="stForm"] [data-testid="stBaseButton-primaryFormSubmit"]:hover {{
  background: var(--brand-hover); border-color: var(--brand-hover); color: #fff;
}}
.stDownloadButton > button[kind="primary"],
[data-testid="stDownloadButton"] [data-testid="stBaseButton-primary"] {{
  background: var(--brand); border-color: var(--brand); color: #fff;
  box-shadow: 0 6px 16px rgba(79,70,229,.22);
}}
.stDownloadButton > button[kind="primary"]:hover,
[data-testid="stDownloadButton"] [data-testid="stBaseButton-primary"]:hover {{
  background: var(--brand-hover); border-color: var(--brand-hover); color: #fff;
}}
.stButton > button[kind="tertiary"] {{ border-color: transparent; background: transparent; box-shadow: none; color: var(--muted); }}
.stButton > button[kind="tertiary"]:hover {{ background: #F1F5F9; color: var(--ink); }}
.stButton > button:disabled {{ opacity: .45; box-shadow: none; }}

/* 提示条 */
[data-testid="stAlert"] {{ border-radius: 11px; border: 1px solid var(--line); background: #fff; font-size: 13.5px; }}
[data-testid="stAlert"] p {{ font-size: 13.5px; }}

/* 展开面板 */
details[data-testid="stExpander"] {{
  border: 1px solid var(--line); border-radius: 12px; background: #fff;
  box-shadow: var(--shadow-sm); overflow: hidden;
}}
details[data-testid="stExpander"] summary {{ font-size: 13.5px; font-weight: 600; color: #334155; }}
details[data-testid="stExpander"] summary:hover {{ color: var(--brand); }}

/* 选项卡 */
.stTabs [data-baseweb="tab-list"] {{ gap: 4px; border-bottom: 1px solid var(--line); padding-bottom: 0; }}
.stTabs [data-baseweb="tab"] {{
  height: 40px; padding: 0 14px; border-radius: 8px 8px 0 0; font-size: 14px; color: var(--muted);
}}
.stTabs [aria-selected="true"] {{ color: var(--brand-ink); background: var(--brand-soft); }}
.stTabs [data-baseweb="tab-highlight"] {{ background: var(--brand); }}

/* 表格 */
[data-testid="stDataFrame"] {{
  border: 1px solid var(--line); border-radius: 12px; overflow: hidden;
  box-shadow: var(--shadow-sm); background: #fff;
}}
[data-testid="stDataFrame"] [role="columnheader"] {{ font-weight: 600 !important; }}

/* 图表 */
[data-testid="stVegaLiteChart"], [data-testid="stArrowVegaLiteChart"] {{
  background: #fff; border: 1px solid var(--line); border-radius: 12px;
  padding: 8px 6px; box-shadow: var(--shadow-sm);
}}

/* 音频 / 视频 / 代码 */
.stCode, pre {{ border-radius: 10px !important; }}
[data-testid="stToast"] {{ background: var(--ink); color: #fff; }}

/* 进度条 */
.stProgress > div > div > div {{ background: var(--brand); }}

/* 滚动条 */
::-webkit-scrollbar {{ width: 10px; height: 10px; }}
::-webkit-scrollbar-thumb {{ background: #D5DBE6; border-radius: 8px; border: 2px solid var(--bg); }}

/* ---------------- 通用组件 ---------------- */
.sl-brand {{ display: flex; align-items: center; gap: 10px; }}
.sl-brand .name {{ font-size: 17px; font-weight: 750; letter-spacing: -0.01em; color: var(--ink); }}
.sl-brand .sub {{ font-size: 11.5px; color: var(--muted); letter-spacing: .02em; margin-top: 1px; }}
.sl-kicker {{ font-size: 12px; font-weight: 700; letter-spacing: .12em; color: var(--brand); text-transform: uppercase; }}
.sl-muted {{ color: var(--muted); font-size: 13px; }}
.sl-h1 {{ font-size: 30px; line-height: 1.25; font-weight: 750; letter-spacing: -0.025em; margin: 6px 0 6px; }}
.sl-h2 {{ font-size: 21px; line-height: 1.35; font-weight: 700; letter-spacing: -0.02em; }}
.sl-lead {{ font-size: 15px; color: var(--muted); line-height: 1.85; }}

.topbar {{ display: flex; align-items: center; justify-content: space-between; gap: 24px; padding: 4px 0 18px; border-bottom: 1px solid var(--line); margin-bottom: 22px; }}
.phasebar {{ display: flex; align-items: center; gap: 0; }}
.phase {{ display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--muted); white-space: nowrap; }}
.phase .dot {{ width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; border: 1.5px solid var(--line-strong); background: #fff; font-size: 11px; font-weight: 700; color: var(--muted); }}
.phase.done .dot {{ background: var(--teal-soft); border-color: #99F6E4; color: #0F766E; }}
.phase.done {{ color: #0F766E; }}
.phase.active .dot {{ background: var(--brand); border-color: var(--brand); color: #fff; box-shadow: 0 0 0 4px rgba(79,70,229,.10); }}
.phase.active {{ color: var(--brand-ink); font-weight: 700; }}
.phase-line {{ width: 34px; height: 1.5px; background: var(--line); margin: 0 12px; }}
.phase-line.done {{ background: #99F6E4; }}

.code-chip {{ display: inline-flex; align-items: center; gap: 6px; background: #fff; border: 1px solid var(--line); border-radius: 999px; padding: 5px 11px; font-size: 12px; color: var(--muted); box-shadow: var(--shadow-sm); }}
.code-chip b {{ color: var(--ink); font-weight: 700; letter-spacing: .04em; }}

/* 欢迎页 */
.wl-or {{ font-size: 11.5px; font-weight: 600; color: var(--muted); letter-spacing: .02em; margin: 2px 0 8px; }}
.entry-title {{ font-size: 15px; font-weight: 700; letter-spacing: -0.01em; color: var(--ink); margin: 2px 0 3px; }}
.entry-sub {{ font-size: 12px; color: var(--muted); line-height: 1.7; margin-bottom: 10px; }}
.page-heading {{ margin: 4px 0 18px; }}
.page-heading .sl-h1 {{ margin-top: 4px; }}
.task-box .task-title {{ font-size: 15px; font-weight: 700; letter-spacing: -0.01em; margin: 2px 0 7px; color: var(--ink); }}
.wl-kicker {{ font-size: 12px; font-weight: 700; letter-spacing: .14em; color: var(--brand); }}
.wl-title {{ font-size: 44px; line-height: 1.16; font-weight: 780; letter-spacing: -0.035em; margin: 14px 0 16px; color: var(--ink); }}
.wl-title em {{ font-style: normal; color: var(--brand); }}
.wl-desc {{ font-size: 15.5px; line-height: 1.95; color: var(--muted); max-width: 44ch; }}
.wl-card {{ background: #fff; border: 1px solid var(--line); border-radius: 18px; padding: 20px 22px 18px; box-shadow: var(--shadow); margin-top: 26px; }}
.wl-note {{ font-size: 12px; color: var(--muted-2); line-height: 1.7; margin-top: 10px; }}
.wl-scene {{ display: flex; align-items: center; justify-content: center; }}
.wl-scene svg {{ width: 100%; max-width: 520px; height: auto; }}
.wl-points {{ display: flex; gap: 22px; flex-wrap: wrap; margin: 20px 0 22px; }}
.wl-point {{ display: flex; align-items: center; gap: 7px; font-size: 13px; color: #475569; }}
.wl-point .ic {{ color: var(--brand); display: inline-flex; }}

/* 阶段指示 */
.steps {{ display: flex; gap: 8px; margin: 2px 0 20px; flex-wrap: wrap; }}
.steps .step {{ flex: 1; min-width: 170px; display: flex; align-items: center; gap: 10px; border: 1px solid var(--line); background: #fff; border-radius: 11px; padding: 10px 12px; color: var(--muted); font-size: 13px; box-shadow: var(--shadow-sm); }}
.steps .step .num {{ width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; background: #F1F5F9; color: var(--muted); font-size: 11.5px; font-weight: 700; flex: 0 0 24px; }}
.steps .step.done {{ color: #0F766E; border-color: #CCFBF1; background: #F0FDFA; }}
.steps .step.done .num {{ background: var(--teal-soft); color: #0F766E; }}
.steps .step.active {{ color: var(--brand-ink); border-color: #C7D2FE; background: #fff; box-shadow: 0 0 0 3px rgba(79,70,229,.08); font-weight: 600; }}
.steps .step.active .num {{ background: var(--brand); color: #fff; }}

/* 情境面板 */
.scene-card {{ background: #fff; border: 1px solid var(--line); border-radius: 16px; padding: 18px 18px 16px; box-shadow: var(--shadow-sm); }}
.scene-card .scene-title {{ font-size: 17px; font-weight: 700; letter-spacing: -0.015em; margin-bottom: 8px; }}
.scene-card .scene-text {{ font-size: 13.5px; line-height: 1.9; color: #475569; }}
.scene-card .scene-tag {{ display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--muted); margin-top: 10px; }}
.scene-figure {{ margin: 4px 0 7px; }}
.scene-figure svg {{ width: 100%; height: auto; display: block; }}
.task-box {{ background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px; box-shadow: var(--shadow-sm); }}
.task-box .t {{ font-size: 11.5px; font-weight: 700; letter-spacing: .1em; color: var(--brand); margin-bottom: 8px; }}
.task-box .b {{ font-size: 13.5px; line-height: 1.9; color: #334155; }}
.prior-box {{ background: #FBFCFE; border: 1px dashed #D8DEE9; border-radius: 12px; padding: 13px 15px; }}
.prior-box .lbl {{ font-size: 11.5px; font-weight: 700; color: var(--muted); letter-spacing: .06em; margin-bottom: 6px; }}
.prior-box .txt {{ font-size: 13px; color: #475569; line-height: 1.8; white-space: pre-wrap; }}

/* 编辑器辅助 */
.editor-head {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 2px; }}
.editor-head .lbl {{ font-size: 14px; font-weight: 700; color: var(--ink); }}
.count-line {{ display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); margin-top: 6px; }}
.concept-chips {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }}
.concept-chip {{ font-size: 12px; padding: 4px 10px; border-radius: 999px; background: #F8FAFC; border: 1px solid var(--line); color: #475569; }}
.concept-chip.more {{ color: var(--muted-2); }}

/* AI 面板 */
.ai-panel {{ background: var(--ai-bg); border: 1px solid var(--ai-line); border-radius: 15px; padding: 16px 18px; }}
.ai-head {{ display: flex; align-items: center; gap: 10px; }}
.ai-avatar {{ width: 30px; height: 30px; border-radius: 9px; background: #fff; border: 1px solid #DDE1FB; display: grid; place-items: center; color: var(--brand); flex: 0 0 30px; }}
.ai-head .t {{ font-size: 13.5px; font-weight: 700; color: #312E81; }}
.ai-chip {{ margin-left: auto; font-size: 11px; font-weight: 700; color: var(--brand-ink); background: #fff; border: 1px solid #DDE1FB; border-radius: 999px; padding: 3px 9px; }}
.ai-sec {{ padding: 11px 0 0; margin-top: 10px; border-top: 1px dashed #D9DEF7; }}
.ai-sec:first-of-type {{ border-top: 0; }}
.ai-label {{ font-size: 10.5px; font-weight: 800; letter-spacing: .12em; color: #6366F1; text-transform: uppercase; margin-bottom: 5px; }}
.ai-sec .body {{ font-size: 13.5px; line-height: 1.9; color: #312E81; }}
.ai-sec .body.quote {{ font-size: 13px; color: #4338CA; }}
.ai-next {{ background: #fff; border: 1px solid #DDE1FB; border-radius: 10px; padding: 9px 12px; font-size: 13.5px; line-height: 1.8; color: #312E81; }}
.ai-foot {{ font-size: 11px; color: #818CF8; margin-top: 9px; }}

/* 通用卡片 / KPI */
.panel {{ background: #fff; border: 1px solid var(--line); border-radius: 15px; padding: 18px 20px; box-shadow: var(--shadow-sm); }}
.panel .pt {{ font-size: 14px; font-weight: 700; color: var(--ink); margin-bottom: 2px; }}
.panel .ps {{ font-size: 12.5px; color: var(--muted); }}
.kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; }}
.kpi {{ background: #fff; border: 1px solid var(--line); border-radius: 13px; padding: 15px 16px; box-shadow: var(--shadow-sm); }}
.kpi .v {{ font-size: 26px; font-weight: 760; letter-spacing: -0.02em; color: var(--ink); line-height: 1.2; }}
.kpi .v.brand {{ color: var(--brand); }}
.kpi .k {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}
.kpi .s {{ font-size: 11px; color: var(--muted-2); margin-top: 4px; }}
.kpi.accent {{ background: linear-gradient(180deg,#FFFFFF 0%,#F7F8FF 100%); border-color: #DDE1FB; }}

.notice {{ border: 1px solid #FDE68A; background: var(--amber-soft); color: #92400E; border-radius: 11px; padding: 11px 14px; font-size: 12.8px; line-height: 1.7; }}
.goodnote {{ border: 1px solid #CCFBF1; background: var(--teal-soft); color: #115E59; border-radius: 11px; padding: 11px 14px; font-size: 12.8px; line-height: 1.7; }}
.chips {{ display: flex; gap: 6px; flex-wrap: wrap; margin: 4px 0; }}
.chip {{ background: #fff; border: 1px solid var(--line); border-radius: 999px; padding: 4px 11px; font-size: 12px; color: var(--muted); }}
.chip.on {{ border-color: #C7D2FE; color: var(--brand-ink); background: var(--brand-soft); }}

.empty {{ text-align: center; padding: 34px 16px 26px; }}
.empty h4 {{ font-size: 14px; margin: 10px 0 4px; }}
.empty p {{ font-size: 12.5px; color: var(--muted); margin: 0; }}

/* 逻辑链编辑器 */
.chain-toolbar {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 8px; }}
.chain-hint {{ font-size: 12px; color: var(--muted); }}
.chain-node {{ position: relative; }}
.chain-badge {{ display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; font-weight: 700; color: var(--brand-ink); background: var(--brand-soft); border-radius: 999px; padding: 2px 9px; margin-bottom: 5px; }}
.chain-arrow {{ display: flex; flex-direction: column; align-items: center; color: #C7D2FE; margin: 2px 0 4px; font-size: 13px; line-height: 1.1; }}
.chain-arrow .line {{ width: 1.5px; height: 12px; background: #E0E7FF; }}
.chain-preview {{ background: #FBFCFE; border: 1px solid var(--line); border-left: 3px solid var(--brand); border-radius: 10px; padding: 10px 13px; font-size: 12.8px; line-height: 1.9; color: #334155; white-space: pre-wrap; }}

/* 完成页 */
.finish {{ max-width: 640px; margin: 10px auto 0; text-align: center; background: #fff; border: 1px solid var(--line); border-radius: 20px; padding: 38px 38px 30px; box-shadow: var(--shadow); }}
.finish h1 {{ font-size: 26px; margin: 8px 0 6px; letter-spacing: -0.025em; }}
.finish p {{ color: var(--muted); font-size: 14px; line-height: 1.9; }}
.finish .meta {{ margin-top: 18px; display: flex; justify-content: center; gap: 8px; flex-wrap: wrap; }}
.recap {{ max-width: 640px; margin: 14px auto 0; padding: 14px 18px; border: 1px solid var(--line); border-radius: 14px; background: #fff; box-shadow: var(--shadow-sm); }}
.recap-t {{ font-size: 12px; font-weight: 700; color: var(--brand); margin-bottom: 8px; }}
.done-stats {{ max-width: 640px; margin: 16px auto 0; display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }}
.data-card {{ background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px; box-shadow: var(--shadow-sm); }}
.data-card .k {{ font-size: 12px; color: var(--muted); }}
.data-card .v {{ font-size: 20px; font-weight: 760; color: var(--ink); margin-top: 3px; }}
.ok-line {{ max-width: 640px; margin: 14px auto 0; padding: 10px 14px; border-radius: 12px; background: #EDFAF3; border: 1px solid #C8EBD8; color: #137A4B; font-size: 13px; text-align: center; }}
.done-title {{ max-width: 640px; margin: 24px auto 8px; font-size: 16px; font-weight: 760; color: var(--ink); }}
.done-note {{ max-width: 640px; margin: 0 auto 10px; }}
@media (max-width: 560px) {{
  .done-stats {{ grid-template-columns: repeat(2, 1fr); }}
}}

/* ---- 研究者端 ---- */
section[data-testid="stSidebar"] {{
  width: 236px !important; min-width: 236px !important; background: #fff !important;
  border-right: 1px solid var(--line);
}}
section[data-testid="stSidebar"] > div {{ padding-top: 0; }}
[data-testid="stSidebarContent"] {{ padding: 18px 12px 16px; }}
[data-testid="stSidebarUserContent"] {{ padding: 0; }}
.rc-brand {{ display: flex; align-items: center; gap: 10px; padding: 4px 6px 0; }}
.rc-brand .n {{ font-size: 14.5px; font-weight: 750; letter-spacing: -0.01em; }}
.rc-brand .s {{ font-size: 10.5px; color: var(--muted-2); letter-spacing: .04em; }}
.rc-sec {{ font-size: 10px; font-weight: 800; letter-spacing: .14em; color: #94A3B8; text-transform: uppercase; padding: 0 8px; margin: 14px 0 5px; }}
.rc-foot {{ border-top: 1px solid var(--line); margin-top: 14px; padding: 12px 8px 0; font-size: 11px; color: var(--muted-2); line-height: 1.8; }}

section[data-testid="stSidebar"] div[role="radiogroup"] {{ gap: 2px; }}
section[data-testid="stSidebar"] div[role="radiogroup"] > label {{
  display: flex; align-items: center; gap: 10px; padding: 9px 10px 9px 38px;
  border-radius: 9px; color: #475569; font-size: 13.5px; position: relative;
  margin: 0; cursor: pointer; transition: background .12s ease;
}}
section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {{ display: none; }}
section[data-testid="stSidebar"] div[role="radiogroup"] > label > div > div > div:first-child {{ display: none !important; }}
section[data-testid="stSidebar"] div[role="radiogroup"] > label p {{ font-size: 13.5px !important; margin: 0; }}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {{ background: #F8FAFC; color: var(--ink); }}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {{
  background: var(--brand-soft); color: var(--brand-ink); font-weight: 650;
}}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {{ font-weight: 650; }}
section[data-testid="stSidebar"] div[role="radiogroup"] > label::before {{
  content: ""; position: absolute; left: 11px; top: 50%; transform: translateY(-50%);
  width: 17px; height: 17px; background: currentColor; opacity: .85;
  -webkit-mask: var(--nav-icon) center / contain no-repeat;
  mask: var(--nav-icon) center / contain no-repeat;
}}
"""


def _console_css() -> str:
    nav_rules = []
    for index, name in enumerate(NAV_ORDER, start=1):
        uri = _mask_uri(name)
        nav_rules.append(
            f'section[data-testid="stSidebar"] div[role="radiogroup"] > label:nth-child({index}) '
            f'{{ --nav-icon: url("{uri}"); }}'
        )
    return f"""
<style>
[data-testid="stMainBlockContainer"], .block-container {{
  max-width: none; padding: 22px 30px 56px;
}}
section[data-testid="stSidebar"] div[role="radiogroup"] > label:nth-child(1n) {{ --nav-icon: none; }}
{''.join(nav_rules)}
[data-testid="stSidebarContent"] .stSelectbox {{ margin-top: 2px; }}
.pg-head {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin: 2px 0 18px; }}
.pg-head .eb {{ font-size: 10.5px; font-weight: 800; letter-spacing: .14em; color: var(--brand); text-transform: uppercase; }}
.pg-head h1 {{ font-size: 25px; margin: 5px 0 4px; letter-spacing: -0.025em; }}
.pg-head p {{ margin: 0; color: var(--muted); font-size: 13px; line-height: 1.7; max-width: 70ch; }}
.pg-meta {{ display: flex; flex-direction: column; align-items: flex-end; gap: 6px; flex-shrink: 0; padding-top: 2px; }}
.status-pill {{ font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 999px; background: var(--brand-soft); color: var(--brand-ink); border: 1px solid #DDE1FB; white-space: nowrap; }}
.status-pill.ok {{ background: var(--teal-soft); color: #115E59; border-color: #CCFBF1; }}
.status-pill.off {{ background: #F8FAFC; color: var(--muted); border-color: var(--line); }}
.sec-head {{ display: flex; align-items: flex-end; justify-content: space-between; margin: 4px 0 8px; }}
.sec-head h3 {{ font-size: 15px; margin: 0; font-weight: 700; }}
.sec-head .sub {{ font-size: 11.5px; color: var(--muted); }}
.rc-card {{ background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px; box-shadow: var(--shadow-sm); }}
.login-wrap {{ max-width: 420px; margin: 9vh auto 0; }}
.login-kicker {{ font-size: 10.5px; font-weight: 800; letter-spacing: .16em; color: var(--brand); text-align: center; margin: 18px 0 6px; }}
.login-title {{ font-size: 23px; font-weight: 750; letter-spacing: -0.02em; text-align: center; color: var(--ink); }}
.login-sub {{ font-size: 12.5px; color: var(--muted); line-height: 1.8; text-align: center; margin: 7px auto 16px; max-width: 40ch; }}
.login-foot {{ font-size: 11px; color: var(--muted-2); margin-top: 14px; line-height: 1.7; }}
[data-testid="stTextInputRootElement"] {{ background: #fff !important; border-color: var(--line) !important; border-radius: 10px !important; }}
[data-testid="stTextInputRootElement"] button {{ background: transparent !important; border: 0 !important; color: var(--muted-2) !important; }}
.answer-pane {{ background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow-sm); }}
.answer-pane .meta {{ font-size: 11.5px; color: var(--muted); display: flex; gap: 10px; flex-wrap: wrap; }}
.answer-pane .q {{ font-size: 12.5px; color: #475569; margin: 8px 0 6px; }}
.answer-pane .body {{ font-size: 13.5px; line-height: 1.95; color: var(--ink); white-space: pre-wrap; background: #FBFCFE; border: 1px solid var(--line); border-radius: 10px; padding: 14px 15px; margin-top: 8px; max-height: 46vh; overflow-y: auto; }}
.resp {{ background: #fff; border: 1px solid var(--line); border-radius: 12px; padding: 12px 15px; margin-bottom: 10px; }}
.resp .meta {{ display: flex; gap: 12px; flex-wrap: wrap; font-size: 11px; color: var(--muted); font-weight: 600; margin-bottom: 6px; align-items: center; }}
.resp .meta .mono {{ font-family: var(--mono); background: #F2F5FB; color: #475569; border-radius: 4px; padding: 1px 6px; }}
.resp .body {{ font-size: 13px; line-height: 1.85; color: #24314a; }}
.score-head {{ font-size: 14px; font-weight: 700; color: var(--ink); margin: 2px 0 4px; }}
.run-meta {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px 18px; font-size: 13px; color: var(--muted); margin: 0 0 14px; }}
.run-meta b {{ color: var(--ink); font-weight: 600; }}
.anchor-line {{ font-size: 11.5px; color: var(--muted); line-height: 1.65; padding: 2px 0 0 2px; }}
.rc-kpi-row {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; margin-bottom: 6px; }}
@media (max-width: 1100px) {{ .rc-kpi-row {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
</style>
"""


def _student_css() -> str:
    return """
<style>
section[data-testid="stSidebar"] { display: none !important; }
@media (max-width: 900px) {
  [data-testid="stMainBlockContainer"], .block-container { padding: 14px 16px 48px; }
  .wl-title { font-size: 32px; }
  .wl-desc { font-size: 14px; }
  .wl-scene { display: none; }
  .topbar { flex-wrap: wrap; gap: 12px; }
  .phasebar { order: 3; width: 100%; justify-content: space-between; }
  .phase-line { flex: 1; width: auto; min-width: 12px; }
  .steps .step { min-width: 0; flex: 1 1 30%; padding: 8px; font-size: 12px; }
  .steps .step .num { width: 20px; height: 20px; flex-basis: 20px; font-size: 10px; }
  .ai-panel { padding: 14px; }
  .finish { padding: 26px 20px; margin: 0; }
  .topbar-actions { width: 100%; justify-content: space-between; }
}
</style>
"""


def inject_theme(mode: str = "student") -> None:
    """mode: student（默认）或 console（研究者工作台）。"""

    css = _base_css()
    css += _console_css() if mode == "console" else _student_css()
    st.markdown(css + "</style>" if not css.rstrip().endswith("</style>") else css, unsafe_allow_html=True)


def esc(text: object) -> str:
    if text is None:
        return ""
    return html.escape(str(text))


# --------------------------------------------------------------------------- #
# 组件
# --------------------------------------------------------------------------- #
def brand_block(name: str = "思维实验室", subtitle: str = "科学问题创造性思维训练", size: int = 30) -> str:
    return (
        f'<div class="sl-brand">{brand_mark(size)}'
        f'<div><div class="name">{esc(name)}</div><div class="sub">{esc(subtitle)}</div></div></div>'
    )


def topbar(phase_html: str = "", right_html: str = "", brand_size: int = 28) -> None:
    st.markdown(
        f'<div class="topbar"><div class="topbar-brand">{brand_block(size=brand_size)}</div>'
        f"{phase_html}"
        f'<div class="topbar-actions" style="display:flex;align-items:center;gap:10px">{right_html}</div>'
        "</div>",
        unsafe_allow_html=True,
    )


def phase_stepper(labels: Sequence[str], active: int, done_before: bool = True) -> str:
    parts = []
    for index, label in enumerate(labels):
        state = "done" if index < active else ("active" if index == active else "")
        mark = "✓" if index < active else str(index + 1)
        parts.append(f'<div class="phase {state}"><span class="dot">{mark}</span>{esc(label)}</div>')
        if index < len(labels) - 1:
            parts.append(f'<div class="phase-line {"done" if index < active else ""}"></div>')
    return f'<div class="phasebar">{"".join(parts)}</div>'


def code_chip(code: str, prefix: str = "编号") -> str:
    if not code:
        return ""
    return f'<span class="code-chip">{esc(prefix)} <b>{esc(code)}</b></span>'


def hero(title: str, subtitle: str, kicker: str = "") -> None:
    """兼容旧调用：新的页头是左对齐的标题区，不再使用整块渐变横幅。"""

    kick = f'<div class="sl-kicker">{esc(kicker)}</div>' if kicker else ""
    st.markdown(
        f'<div class="page-heading">{kick}<div class="sl-h1">{esc(title)}</div>'
        f'<div class="sl-lead">{esc(subtitle)}</div></div>',
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str, eyebrow: str = "", meta_html: str = "") -> None:
    st.markdown(
        f'<div class="pg-head"><div>{f"<div class=eb>{esc(eyebrow)}</div>" if eyebrow else ""}'
        f"<h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>"
        f'<div class="pg-meta">{meta_html}</div></div>',
        unsafe_allow_html=True,
    )


def steps(labels: Sequence[str], active: int) -> None:
    parts = []
    for index, label in enumerate(labels):
        state = "done" if index < active else ("active" if index == active else "")
        parts.append(
            f'<div class="step {state}"><span class="num">{index + 1}</span><span>{esc(label)}</span></div>'
        )
    st.markdown(f'<div class="steps">{"".join(parts)}</div>', unsafe_allow_html=True)


def scenario(title: str, text: str, *, tag: str = "", figure: str = "") -> None:
    tag_html = f'<div class="scene-tag">{esc(tag)}</div>' if tag else ""
    fig_html = f'<div class="scene-figure">{figure}</div>' if figure else ""
    st.markdown(
        f'<div class="scene-card">{fig_html}<div class="scene-title">{esc(title)}</div>'
        f'<div class="scene-text">{esc(text)}</div>{tag_html}</div>',
        unsafe_allow_html=True,
    )


def scene_figure(figure: str) -> None:
    st.markdown(f'<div class="scene-figure">{figure}</div>', unsafe_allow_html=True)


def task_box(text: str, title: str = "任务要求") -> None:
    st.markdown(
        f'<div class="task-box"><div class="t">{esc(title)}</div><div class="b">{esc(text)}</div></div>',
        unsafe_allow_html=True,
    )


def prior_box(label: str, text: str) -> None:
    st.markdown(
        f'<div class="prior-box"><div class="lbl">{esc(label)}</div>'
        f'<div class="txt">{esc(text)}</div></div>',
        unsafe_allow_html=True,
    )


def card(body_html: str, *, soft: bool = False) -> None:
    cls = "panel" if not soft else "panel"
    st.markdown(f'<div class="{cls}">{body_html}</div>', unsafe_allow_html=True)


def hint_card(message: str, *, level: int, code_label: str = "", meta: str = "") -> None:
    """兼容旧的提示卡片（研究端或降级场景使用）。"""

    chip = f"提示 {level}" if level > 0 else "提示"
    meta_html = f'<div class="ai-foot">{esc(meta)}</div>' if meta else ""
    st.markdown(
        f'<div class="ai-panel"><div class="ai-head"><div class="ai-avatar">{icon("sparkle", 17)}</div>'
        f'<div class="t">思维助手</div><div class="ai-chip">{esc(chip)}</div></div>'
        f'<div class="ai-sec"><div class="ai-label">思考方向</div><div class="body">{esc(message)}</div></div>'
        f"{meta_html}</div>",
        unsafe_allow_html=True,
    )


def assistant_panel(
    *,
    level: int,
    observed: str,
    direction: str,
    next_step: str = "",
    evidence: Sequence[str] = (),
    meta: str = "",
) -> None:
    chip = f"提示 {level} / 3" if level > 0 else "提示"
    quote_html = ""
    if evidence:
        quoted = " · ".join(f"「{esc(item)}」" for item in evidence[:3])
        quote_html = f'<div class="ai-sec"><div class="ai-label">已有表现</div><div class="body quote">你写到了 {quoted}</div></div>'
    elif observed:
        quote_html = f'<div class="ai-sec"><div class="ai-label">已有表现</div><div class="body quote">{esc(observed)}</div></div>'
    direction_html = (
        f'<div class="ai-sec"><div class="ai-label">思考方向</div><div class="body">{esc(direction)}</div></div>'
        if direction
        else ""
    )
    next_html = (
        f'<div class="ai-sec"><div class="ai-label">下一步</div><div class="ai-next">{esc(next_step)}</div></div>'
        if next_step
        else ""
    )
    meta_html = f'<div class="ai-foot">{esc(meta)}</div>' if meta else ""
    st.markdown(
        f'<div class="ai-panel"><div class="ai-head"><div class="ai-avatar">{icon("sparkle", 17)}</div>'
        f'<div class="t">思维助手</div><div class="ai-chip">{esc(chip)}</div></div>'
        f"{quote_html}{direction_html}{next_html}{meta_html}</div>",
        unsafe_allow_html=True,
    )


def notice(text: str, *, good: bool = False) -> None:
    cls = "goodnote" if good else "notice"
    st.markdown(f'<div class="{cls}">{esc(text)}</div>', unsafe_allow_html=True)


def stats(items: Iterable[tuple]) -> None:
    """items: (label, value) 或 (label, value, hint)。"""

    cells = []
    for item in items:
        label, value = item[0], item[1]
        hint = item[2] if len(item) > 2 else ""
        hint_html = f'<div class="s">{esc(hint)}</div>' if hint else ""
        cells.append(
            f'<div class="kpi"><div class="v">{esc(value)}</div><div class="k">{esc(label)}</div>{hint_html}</div>'
        )
    st.markdown(f'<div class="kpi-grid">{"".join(cells)}</div>', unsafe_allow_html=True)


def section_title(title: str, subtitle: str = "") -> None:
    sub = f'<div class="sub">{esc(subtitle)}</div>' if subtitle else ""
    st.markdown(f'<div class="sec-head"><h3>{esc(title)}</h3>{sub}</div>', unsafe_allow_html=True)


def empty_state(title: str, text: str = "") -> None:
    st.markdown(
        f'<div class="empty">{empty_scene()}<h4>{esc(title)}</h4><p>{esc(text)}</p></div>',
        unsafe_allow_html=True,
    )


def chips(items: Sequence[str], *, on: Sequence[str] = (), limit: int | None = None) -> None:
    on_set = set(on)
    values = list(items)[:limit] if limit else list(items)
    spans = "".join(
        f'<span class="chip {"on" if item in on_set else ""}">{esc(item)}</span>' for item in values
    )
    extra = len(items) - len(values)
    if extra > 0:
        spans += f'<span class="chip">+{extra}</span>'
    st.markdown(f'<div class="chips">{spans}</div>', unsafe_allow_html=True)


def split_feedback(message: str) -> tuple[str, str, str]:
    """把单段反馈拆成（已有表现 / 思考方向 / 下一步追问）便于分层呈现。

    只做展示拆分，不改变提示内容本身；找不到问句时“下一步”为空。
    """

    text = re.sub(r"\s+", " ", (message or "").strip())
    if not text:
        return "", "", ""
    sentences = re.findall(r"[^。！？!?]+[。！？!?]?", text)
    sentences = [s.strip() for s in sentences if s.strip()]
    question = ""
    if sentences and sentences[-1].endswith(("？", "?")):
        question = sentences.pop()
    observed = sentences[0] if sentences else ""
    direction = " ".join(sentences[1:]) if len(sentences) > 1 else ("" if observed else text)
    return observed, direction, question


__all__ = [
    "PALETTE",
    "inject_theme",
    "esc",
    "brand_block",
    "topbar",
    "phase_stepper",
    "code_chip",
    "hero",
    "page_header",
    "steps",
    "scenario",
    "scene_figure",
    "task_box",
    "prior_box",
    "card",
    "hint_card",
    "assistant_panel",
    "notice",
    "stats",
    "section_title",
    "empty_state",
    "chips",
    "split_feedback",
]