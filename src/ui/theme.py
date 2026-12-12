"""学生端与研究端的共享视觉层：暖色纸感 + 绿色主色 + 大圆角卡片。

只做两件事：注入一段作用域明确的 CSS，以及提供几个返回 HTML 的小组件。
不依赖外部图片，离线也能保持一致的观感。
"""

from __future__ import annotations

import html
from typing import Iterable, Sequence

import streamlit as st

PALETTE = {
    "paper": "#F7F3EA",
    "card": "#FFFDF8",
    "ink": "#22302A",
    "muted": "#6D7B73",
    "green": "#2F6B4F",
    "green_soft": "#E4EFE7",
    "orange": "#D9773B",
    "orange_soft": "#FBEADF",
    "line": "#E4DDD0",
}

_CSS = """
<style>
:root {
  --paper: #F7F3EA; --card: #FFFDF8; --ink: #22302A; --muted: #6D7B73;
  --green: #2F6B4F; --green-soft: #E4EFE7; --orange: #D9773B;
  --orange-soft: #FBEADF; --line: #E4DDD0;
}
.stApp { background: var(--paper); color: var(--ink); }
html, body, [class*="css"] {
  font-family: "Noto Sans SC", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
}
.block-container { max-width: 860px; padding-top: 2.2rem; padding-bottom: 5rem; }
h1, h2, h3 { color: var(--ink); letter-spacing: .01em; }
p, li, label, .stMarkdown { line-height: 1.75; }

.hero {
  background: linear-gradient(135deg, #2F6B4F 0%, #3E7D5C 55%, #5C9B74 100%);
  border-radius: 24px; padding: 34px 36px; color: #FFFFFF; margin-bottom: 26px;
  box-shadow: 0 16px 40px rgba(47, 107, 79, .22);
}
.hero .kicker {
  font-size: .82rem; letter-spacing: .22em; text-transform: uppercase;
  opacity: .82; margin-bottom: 10px;
}
.hero h1 { color: #FFFFFF; font-size: 2.05rem; margin: 0 0 10px 0; }
.hero p { color: rgba(255,255,255,.9); margin: 0; font-size: 1rem; }

.card {
  background: var(--card); border: 1px solid var(--line); border-radius: 18px;
  padding: 22px 24px; margin: 14px 0; box-shadow: 0 6px 18px rgba(34, 48, 42, .05);
}
.card.soft { background: #FBF8F1; }
.scene-title { font-size: 1.16rem; font-weight: 700; margin-bottom: 6px; }
.scene-text { color: var(--muted); font-size: .98rem; }
.muted { color: var(--muted); font-size: .9rem; }

.steps { display: flex; gap: 10px; margin: 4px 0 22px; flex-wrap: wrap; }
.steps .step {
  flex: 1; min-width: 150px; border: 1px solid var(--line); border-radius: 14px;
  padding: 12px 14px; background: var(--card); color: var(--muted); font-size: .9rem;
}
.steps .step.done { border-color: #BCD8C7; background: var(--green-soft); color: var(--green); }
.steps .step.active {
  border-color: var(--green); background: #FFFFFF; color: var(--green);
  box-shadow: 0 4px 14px rgba(47,107,79,.12);
}
.steps .num { font-weight: 700; margin-right: 6px; }

.hint {
  border-left: 5px solid var(--green); background: #FFFFFF; border-radius: 14px;
  padding: 18px 20px; margin: 16px 0; box-shadow: 0 6px 18px rgba(34,48,42,.06);
}
.hint .badge {
  display: inline-block; background: var(--green-soft); color: var(--green);
  border-radius: 999px; padding: 3px 12px; font-size: .8rem; font-weight: 700;
  margin-bottom: 10px;
}
.hint .msg { font-size: 1.02rem; line-height: 1.85; }
.hint .meta { margin-top: 10px; color: var(--muted); font-size: .84rem; }

.hint.level-2 { border-left-color: var(--orange); }
.hint.level-2 .badge { background: var(--orange-soft); color: var(--orange); }

.notice {
  background: var(--orange-soft); border: 1px solid #F0CFB7; color: #8A4A20;
  border-radius: 14px; padding: 14px 16px; font-size: .92rem;
}
.goodnote {
  background: var(--green-soft); border: 1px solid #C7DFD0; color: #24513C;
  border-radius: 14px; padding: 14px 16px; font-size: .92rem;
}
.chips { display: flex; gap: 8px; flex-wrap: wrap; margin: 6px 0; }
.chip {
  background: #FFFFFF; border: 1px solid var(--line); border-radius: 999px;
  padding: 5px 13px; font-size: .82rem; color: var(--muted);
}
.chip.on { border-color: var(--green); color: var(--green); background: var(--green-soft); }

.statrow { display: flex; gap: 12px; flex-wrap: wrap; }
.stat {
  flex: 1; min-width: 120px; background: var(--card); border: 1px solid var(--line);
  border-radius: 16px; padding: 16px 18px;
}
.stat .v { font-size: 1.65rem; font-weight: 800; color: var(--green); }
.stat .k { color: var(--muted); font-size: .85rem; }

.stButton > button {
  border-radius: 14px; font-weight: 600; border: 1px solid var(--line);
  padding: .6rem 1.1rem;
}
.stButton > button[kind="primary"] {
  background: var(--green); border-color: var(--green); color: #FFFFFF;
}
.stButton > button[kind="primary"]:hover { background: #275C43; border-color: #275C43; }
.stTextArea textarea, .stTextInput input {
  border-radius: 14px !important; background: #FFFFFF !important;
  border: 1px solid var(--line) !important; font-size: 1rem !important;
  line-height: 1.7 !important;
}
.stTextArea textarea:focus, .stTextInput input:focus {
  border-color: var(--green) !important; box-shadow: 0 0 0 3px rgba(47,107,79,.12) !important;
}
.lab-tip {
  background: #F3F7F4; border: 1px dashed #C7DFD0; border-radius: 12px;
  padding: 9px 14px; color: var(--muted); font-size: .86rem; margin-bottom: 10px;
}
.lab-chain-step { font-size: .8rem; font-weight: 700; color: var(--green); margin: 2px 0 4px; }
.lab-chain-arrow { text-align: center; color: #A9BCB0; font-size: 1.05rem; line-height: 1.2; margin: 2px 0; }
.lab-label { font-size: .84rem; font-weight: 700; color: var(--muted); margin: 14px 0 6px; }
.lab-chain-preview {
  background: #FFFFFF; border: 1px solid var(--line); border-left: 4px solid var(--green);
  border-radius: 12px; padding: 12px 15px; font-size: .92rem; line-height: 1.9;
  color: var(--ink); white-space: normal;
}
.stTextArea textarea::placeholder { color: #B4BFB9; }
section[data-testid="stSidebar"] { background: #F2EDE2; }
section[data-testid="stSidebar"] .stMarkdown { font-size: .9rem; }
div[data-testid="stToast"] { background: #22302A; color: #FFFFFF; }
</style>
"""


def inject_theme() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def esc(text: object) -> str:
    return html.escape(str(text or ""))


def hero(title: str, subtitle: str, kicker: str = "科学思维训练") -> None:
    st.markdown(
        f'<div class="hero"><div class="kicker">{esc(kicker)}</div>'
        f"<h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>",
        unsafe_allow_html=True,
    )


def steps(labels: Sequence[str], active: int) -> None:
    parts = []
    for index, label in enumerate(labels):
        state = "done" if index < active else ("active" if index == active else "")
        parts.append(
            f'<div class="step {state}"><span class="num">{index + 1}</span>{esc(label)}</div>'
        )
    st.markdown(f'<div class="steps">{"".join(parts)}</div>', unsafe_allow_html=True)


def scenario(title: str, text: str, *, tag: str = "") -> None:
    tag_html = f'<div class="muted">{esc(tag)}</div>' if tag else ""
    st.markdown(
        f'<div class="card"><div class="scene-title">{esc(title)}</div>'
        f'<div class="scene-text">{esc(text)}</div>{tag_html}</div>',
        unsafe_allow_html=True,
    )


def card(body_html: str, *, soft: bool = False) -> None:
    cls = "card soft" if soft else "card"
    st.markdown(f'<div class="{cls}">{body_html}</div>', unsafe_allow_html=True)


def hint_card(
    message: str,
    *,
    level: int,
    code_label: str = "",
    meta: str = "",
) -> None:
    cls = "hint level-2" if level >= 2 else "hint"
    if level <= 0:
        badge = "小提示" + (f" · {esc(code_label)}" if code_label else "")
    else:
        badge = f"第 {level} 级提示" + (f" · {esc(code_label)}" if code_label else "")
    meta_html = f'<div class="meta">{esc(meta)}</div>' if meta else ""
    st.markdown(
        f'<div class="{cls}"><div class="badge">{badge}</div>'
        f'<div class="msg">{esc(message)}</div>{meta_html}</div>',
        unsafe_allow_html=True,
    )


def notice(text: str, *, good: bool = False) -> None:
    cls = "goodnote" if good else "notice"
    st.markdown(f'<div class="{cls}">{esc(text)}</div>', unsafe_allow_html=True)


def stats(items: Iterable[tuple[str, object]]) -> None:
    cells = "".join(
        f'<div class="stat"><div class="v">{esc(value)}</div><div class="k">{esc(label)}</div></div>'
        for label, value in items
    )
    st.markdown(f'<div class="statrow">{cells}</div>', unsafe_allow_html=True)


def chips(items: Sequence[str], *, on: Sequence[str] = ()) -> None:
    on_set = set(on)
    spans = "".join(
        f'<span class="chip {"on" if item in on_set else ""}">{esc(item)}</span>'
        for item in items
    )
    st.markdown(f'<div class="chips">{spans}</div>', unsafe_allow_html=True)


__all__ = [
    "PALETTE",
    "inject_theme",
    "esc",
    "hero",
    "steps",
    "scenario",
    "card",
    "hint_card",
    "notice",
    "stats",
    "chips",
]