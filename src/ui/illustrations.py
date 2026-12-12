"""离线 SVG 插画与图标：全部内联，不依赖网络字体或图片文件。

插画只呈现题面已经给出的现象（苹果、冰箱、盐水、铁钉、潮湿空气等），
不添加变量提示、科学解释或答案线索。
"""

from __future__ import annotations

# --------------------------------------------------------------------------- #
# 基础图标（线性，currentColor）
# --------------------------------------------------------------------------- #
ICON_PATHS: dict[str, str] = {
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.6"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6"/>',
    "sliders": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3.5 19c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5"/><path d="M16 5.4a3.2 3.2 0 0 1 0 5.4M17.5 14.2c2 .7 3.2 2.4 3.5 4.8"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3.6" cy="6" r="1"/><circle cx="3.6" cy="12" r="1"/><circle cx="3.6" cy="18" r="1"/>',
    "clipboard": '<rect x="4" y="4" width="16" height="17" rx="2.4"/><path d="M9 4.2V3h6v1.2"/><path d="M8.5 11.5l2.4 2.4 4.6-4.6"/>',
    "sparkle": '<path d="M12 3.2l1.9 5.1 5.1 1.9-5.1 1.9L12 17.2l-1.9-5.1L5 10.2l5.1-1.9z"/><path d="M19 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
    "chart": '<path d="M4 20V4"/><path d="M4 20h16"/><rect x="7" y="12" width="3" height="5" rx=".8"/><rect x="12" y="8" width="3" height="9" rx=".8"/><rect x="17" y="5" width="3" height="12" rx=".8"/>',
    "download": '<path d="M12 3.5v11"/><path d="M7.5 10.5L12 15l4.5-4.5"/><path d="M4 19.5h16"/>',
    "logout": '<path d="M14 4h4a1.5 1.5 0 0 1 1.5 1.5v13A1.5 1.5 0 0 1 18 20h-4"/><path d="M10 8l-4 4 4 4"/><path d="M6 12h9"/>',
    "arrow-right": '<path d="M4.5 12h15"/><path d="M14 6.5l5.5 5.5-5.5 5.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4 7h16"/><path d="M9 7V4.8h6V7"/><path d="M6.5 7l1 13h9l1-13"/><path d="M10 11v5M14 11v5"/>',
    "up": '<path d="M12 19V5"/><path d="M6 11l6-6 6 6"/>',
    "down": '<path d="M12 5v14"/><path d="M6 13l6 6 6-6"/>',
    "check": '<path d="M4.5 12.5l5 5 10-11"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2.2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
    "database": '<ellipse cx="12" cy="5.5" rx="7.5" ry="3"/><path d="M4.5 5.5v13c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-13"/><path d="M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    "flask": '<path d="M9.5 3.5h5M10.5 3.5v5.2L5.6 17a2.6 2.6 0 0 0 2.3 3.8h8.2a2.6 2.6 0 0 0 2.3-3.8l-4.9-8.3V3.5"/><path d="M7.6 14.5h8.8"/>',
    "nodes": '<circle cx="5.5" cy="18" r="2.2"/><circle cx="12" cy="6" r="2.2"/><circle cx="18.5" cy="18" r="2.2"/><path d="M6.6 16.1l4.3-8.2M13.1 7.9l4.3 8.2"/>',
    "book": '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15.5H6.5A2.5 2.5 0 0 0 4 21z"/><path d="M4 18.5A2.5 2.5 0 0 1 6.5 16H20"/>',
    "alert": '<path d="M12 4l9 16H3z"/><path d="M12 10v4.5"/><circle cx="12" cy="17.2" r=".6" fill="currentColor" stroke="none"/>',
    "eye": '<path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    "quote": '<path d="M9 7H5.5A1.5 1.5 0 0 0 4 8.5V12h5V8.5"/><path d="M20 7h-3.5A1.5 1.5 0 0 0 15 8.5V12h5V8.5"/><path d="M4 12c0 4 2.2 6 5 6M15 12c0 4 2.2 6 5 6"/>',
}


def icon(name: str, size: int = 18, *, stroke: float = 1.7, cls: str = "") -> str:
    """返回内联 SVG 图标字符串（无外部依赖）。"""

    paths = ICON_PATHS.get(name, ICON_PATHS["grid"])
    classes = f' class="{cls}"' if cls else ""
    return (
        f'<svg{classes} width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{paths}</svg>'
    )


_BRAND = (
    '<svg width="{size}" height="{size}" viewBox="0 0 32 32" fill="none" aria-hidden="true">'
    '<rect width="32" height="32" rx="9" fill="#4F46E5"/>'
    '<path d="M15.6 6.2l1.8 5.9 5.9 1.9-5.9 1.9-1.8 5.9-1.8-5.9-5.9-1.9 5.9-1.9z" fill="#fff"/>'
    '<circle cx="22.6" cy="22.4" r="1.8" fill="#A5B4FC"/>'
    '<circle cx="9.6" cy="23.6" r="1.3" fill="#A5B4FC"/>'
    "</svg>"
)


def brand_mark(size: int = 28) -> str:
    return _BRAND.format(size=size)


# --------------------------------------------------------------------------- #
# 学生首页插画：显微镜、原子轨道、思维节点、实验器材
# --------------------------------------------------------------------------- #
def welcome_scene() -> str:
    return """
<svg viewBox="0 0 560 500" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="科学探索插画">
  <circle cx="292" cy="250" r="208" fill="#EEF2FF"/>
  <circle cx="292" cy="250" r="208" stroke="#E0E7FF" stroke-width="1"/>
  <g opacity=".55" stroke="#C7D2FE" stroke-width="1.2">
    <circle cx="292" cy="250" r="150"/>
    <circle cx="292" cy="250" r="92" stroke-dasharray="3 7"/>
  </g>

  <!-- 原子 -->
  <g transform="translate(375 128)" stroke="#818CF8" stroke-width="1.7">
    <ellipse cx="0" cy="0" rx="46" ry="18" transform="rotate(-24)"/>
    <ellipse cx="0" cy="0" rx="46" ry="18" transform="rotate(36)"/>
    <ellipse cx="0" cy="0" rx="46" ry="18" transform="rotate(96)"/>
    <circle cx="0" cy="0" r="7" fill="#4F46E5" stroke="none"/>
    <circle cx="40" cy="-14" r="3.4" fill="#0D9488" stroke="none"/>
    <circle cx="-32" cy="22" r="3" fill="#F59E0B" stroke="none"/>
  </g>

  <!-- 显微镜 -->
  <g stroke="#312E81" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
    <path d="M196 392h120"/>
    <path d="M214 392c2-20 14-31 34-31h30c20 0 32 11 34 31" fill="#fff"/>
    <path d="M256 361l-6-40"/>
    <rect x="232" y="204" width="42" height="120" rx="10" fill="#fff" transform="rotate(-13 253 264)"/>
    <path d="M244 214l-33 6M262 323l10 3"/>
    <rect x="226" y="170" width="44" height="20" rx="6" fill="#C7D2FE" transform="rotate(-13 248 180)"/>
    <path d="M286 300l44 30"/>
    <circle cx="332" cy="332" r="15" fill="#EEF2FF" stroke="#0D9488"/>
    <rect x="268" y="330" width="52" height="10" rx="3" fill="#E0E7FF"/>
  </g>

  <!-- 思维节点网络 -->
  <g stroke="#A5B4FC" stroke-width="1.6">
    <path d="M96 250l58-38M154 212l52 44M206 256l-44 62M162 318l-66-68"/>
    <path d="M100 158l54 54M338 372l38 40M376 412l46-18"/>
  </g>
  <g>
    <circle cx="96" cy="250" r="9" fill="#fff" stroke="#4F46E5" stroke-width="2"/>
    <circle cx="154" cy="212" r="7" fill="#4F46E5"/>
    <circle cx="206" cy="256" r="10" fill="#EEF2FF" stroke="#0D9488" stroke-width="2"/>
    <circle cx="162" cy="318" r="6" fill="#0D9488"/>
    <circle cx="100" cy="158" r="6" fill="#fff" stroke="#818CF8" stroke-width="2"/>
    <circle cx="338" cy="372" r="7" fill="#fff" stroke="#4F46E5" stroke-width="2"/>
    <circle cx="376" cy="412" r="5" fill="#F59E0B"/>
    <circle cx="422" cy="394" r="8" fill="#EEF2FF" stroke="#818CF8" stroke-width="2"/>
  </g>

  <!-- 烧杯 -->
  <g transform="translate(120 350)" stroke="#0F766E" stroke-width="2.2" stroke-linejoin="round">
    <path d="M4 0h50M14 0v18l-12 44a8 8 0 0 0 7.7 10h38.6A8 8 0 0 0 56 62L44 18V0" fill="#fff"/>
    <path d="M9 42h40" stroke="#99F6E4" stroke-width="3"/>
    <circle cx="24" cy="52" r="3" fill="#99F6E4" stroke="none"/>
    <circle cx="36" cy="47" r="2" fill="#99F6E4" stroke="none"/>
  </g>

  <!-- 分子 -->
  <g transform="translate(430 290)" stroke="#F59E0B" stroke-width="2">
    <circle cx="0" cy="0" r="10" fill="#FFFBEB"/>
    <circle cx="26" cy="16" r="7" fill="#FDE68A"/>
    <circle cx="-22" cy="18" r="6" fill="#FDE68A"/>
    <path d="M8 7l12 6M-8 8l-8 6"/>
  </g>

  <!-- 装饰点阵 -->
  <g fill="#C7D2FE">
    <circle cx="72" cy="92" r="2"/><circle cx="90" cy="92" r="2"/><circle cx="72" cy="110" r="2"/><circle cx="90" cy="110" r="2"/>
    <circle cx="486" cy="112" r="2"/><circle cx="504" cy="112" r="2"/><circle cx="486" cy="130" r="2"/><circle cx="504" cy="130" r="2"/>
  </g>
</svg>
"""


# --------------------------------------------------------------------------- #
# 情境插画：苹果变色
# --------------------------------------------------------------------------- #
def apple_scene() -> str:
    return """
<svg viewBox="0 0 420 220" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="切开的苹果、冰箱与淡盐水">
  <rect x="1" y="1" width="418" height="218" rx="16" fill="#FBFCFE" stroke="#EEF0F6"/>
  <path d="M24 176h232" stroke="#E2E8F0" stroke-width="2" stroke-linecap="round"/>

  <!-- 完整苹果 -->
  <g transform="translate(96 112)">
    <path d="M0-22c-18-14-42 2-40 26 2 26 22 52 40 52s38-26 40-52c2-24-22-40-40-26z" fill="#F87171"/>
    <path d="M-6-24c0-10 5-17 13-20" stroke="#92400E" stroke-width="4" stroke-linecap="round"/>
    <path d="M7-38c8-6 20-5 26 1-6 9-17 12-26 6z" fill="#34D399"/>
    <path d="M-30-6c-4 12-3 26 3 38" stroke="#FCA5A5" stroke-width="5" stroke-linecap="round" opacity=".8"/>
  </g>

  <!-- 切开的半个苹果 -->
  <g transform="translate(196 118)">
    <path d="M-38-20c-10 10-12 30-4 44 7 12 20 18 32 16 13-2 24-12 28-26 4-15-2-30-16-36-8-3-16-2-24-2" fill="#FDE68A"/>
    <path d="M-34-22c8-4 20-4 28 0" stroke="#F87171" stroke-width="7" stroke-linecap="round"/>
    <ellipse cx="-14" cy="2" rx="5" ry="7" fill="#92400E" transform="rotate(-18 -14 2)"/>
    <ellipse cx="12" cy="-2" rx="5" ry="7" fill="#92400E" transform="rotate(14 12 -2)"/>
    <path d="M-40 8c8 6 20 9 30 8" stroke="#FCD34D" stroke-width="3" stroke-linecap="round" opacity=".8"/>
  </g>

  <!-- 褐色切片 -->
  <g transform="translate(268 126)">
    <path d="M-22-14c-8 6-10 18-4 27 6 10 18 14 28 11 11-3 18-13 17-24-1-11-10-19-21-19-7 0-14 2-20 5z" fill="#D6A15E"/>
    <path d="M-16-10c5-4 12-5 18-3" stroke="#B45309" stroke-width="4" stroke-linecap="round" opacity=".7"/>
    <ellipse cx="0" cy="5" rx="4" ry="6" fill="#92400E"/>
  </g>

  <!-- 冰箱 -->
  <g transform="translate(330 58)" stroke="#94A3B8" stroke-width="2" stroke-linejoin="round">
    <rect x="0" y="0" width="62" height="132" rx="7" fill="#fff"/>
    <path d="M0 48h62M11 18v18M11 62v24"/>
  </g>

  <!-- 盐水碗 -->
  <g transform="translate(34 150)" stroke="#0F766E" stroke-width="2">
    <path d="M0 0h74c-3 18-16 28-37 28S3 18 0 0z" fill="#F0FDFA"/>
    <path d="M6 8c10 5 22 7 31 6 10-1 20-4 30-8" stroke="#99F6E4" stroke-width="3"/>
  </g>
  <g transform="translate(48 150)" fill="#5EEAD4">
    <circle cx="8" cy="-2" r="2"/><circle cx="30" cy="-5" r="2.4"/><circle cx="50" cy="-2" r="2"/>
  </g>
</svg>
"""


# --------------------------------------------------------------------------- #
# 情境插画：铁钉生锈
# --------------------------------------------------------------------------- #
def rust_scene() -> str:
    return """
<svg viewBox="0 0 420 220" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="铁钉、潮湿空气、油与油漆">
  <rect x="1" y="1" width="418" height="218" rx="16" fill="#FBFCFE" stroke="#EEF0F6"/>
  <path d="M24 176h372" stroke="#E2E8F0" stroke-width="2" stroke-linecap="round"/>

  <!-- 铁钉（生锈） -->
  <g transform="translate(96 66) rotate(18)">
    <path d="M0 0h150l16 10-16 10H0z" fill="#CBD5E1"/>
    <path d="M150 0l18 10-18 10z" fill="#94A3B8"/>
    <g fill="#B45309">
      <circle cx="26" cy="6" r="3.4"/><circle cx="38" cy="13" r="2.6"/><circle cx="58" cy="4" r="2.2"/>
      <circle cx="72" cy="12" r="3"/><circle cx="94" cy="7" r="2.4"/><circle cx="112" cy="14" r="3.2"/>
      <circle cx="130" cy="6" r="2.2"/><circle cx="142" cy="12" r="2.6"/>
    </g>
    <path d="M20 3c14 3 34 4 52 1" stroke="#92400E" stroke-width="2" opacity=".55"/>
  </g>

  <!-- 水滴 -->
  <g stroke="#38BDF8" stroke-width="2" fill="#E0F2FE">
    <path d="M92 168c0 6-4 10-9 10s-9-4-9-10 9-13 9-13 9 7 9 13z"/>
    <path d="M330 96c0 5-3 8-7 8s-7-3-7-8 7-10 7-10 7 5 7 10z"/>
  </g>

  <!-- 油盘 -->
  <g transform="translate(196 130)" stroke="#94A3B8" stroke-width="2">
    <ellipse cx="52" cy="34" rx="52" ry="16" fill="#fff"/>
    <path d="M0 34c0-9 23-16 52-16s52 7 52 16" fill="#FEF3C7" stroke="none"/>
    <path d="M4 34c0 9 22 16 48 16s48-7 48-16" fill="#fff"/>
    <ellipse cx="52" cy="30" rx="40" ry="10" fill="#FDE68A" opacity=".8"/>
  </g>

  <!-- 油漆桶 -->
  <g transform="translate(330 40)" stroke="#94A3B8" stroke-width="2" stroke-linejoin="round">
    <path d="M6 30h56v66a8 8 0 0 1-8 8H14a8 8 0 0 1-8-8z" fill="#fff"/>
    <path d="M6 42h56" />
    <path d="M14 30c0-10 9-18 20-18s20 8 20 18" stroke="#0D9488"/>
    <path d="M18 56h32" stroke="#5EEAD4" stroke-width="6" stroke-linecap="round"/>
  </g>

  <!-- 海边栏杆 -->
  <g transform="translate(34 70)" stroke="#94A3B8" stroke-width="2.4" stroke-linecap="round">
    <path d="M0 6h64M14 6V0M34 6V0M54 6V0"/>
    <path d="M14 6v86M54 6v86"/>
    <path d="M20 46c6-3 12-3 18-1M30 66c7-3 14-2 19 1" stroke="#B45309" stroke-width="3"/>
  </g>
</svg>
"""


# --------------------------------------------------------------------------- #
# 完成页
# --------------------------------------------------------------------------- #
def complete_scene() -> str:
    return """
<svg viewBox="0 0 260 210" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="完成">
  <circle cx="130" cy="102" r="86" fill="#EEF2FF"/>
  <circle cx="130" cy="102" r="64" fill="#fff" stroke="#C7D2FE" stroke-width="1.6"/>
  <circle cx="130" cy="102" r="44" fill="#ECFDF5" stroke="#99F6E4"/>
  <path d="M110 102l14 14 26-30" stroke="#0D9488" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
  <g stroke="#A5B4FC" stroke-width="1.6">
    <path d="M46 60l22 14M200 54l-18 16M44 150l24-14M204 152l-20-16"/>
  </g>
  <g fill="#fff" stroke="#4F46E5" stroke-width="2">
    <circle cx="46" cy="60" r="6"/><circle cx="200" cy="54" r="6"/><circle cx="44" cy="150" r="6"/><circle cx="204" cy="152" r="6"/>
  </g>
  <g fill="#F59E0B">
    <circle cx="196" cy="96" r="3"/><circle cx="62" cy="104" r="3"/><circle cx="130" cy="22" r="2.6"/>
  </g>
  <path d="M92 184h76" stroke="#E2E8F0" stroke-width="3" stroke-linecap="round"/>
</svg>
"""


def empty_scene() -> str:
    return """
<svg viewBox="0 0 96 80" width="96" height="80" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <rect x="14" y="18" width="68" height="48" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1.6"/>
  <path d="M30 36h30M30 46h20" stroke="#CBD5E1" stroke-width="2.4" stroke-linecap="round"/>
  <circle cx="70" cy="20" r="9" fill="#EEF2FF" stroke="#C7D2FE"/>
  <path d="M70 16v5" stroke="#818CF8" stroke-width="2" stroke-linecap="round"/>
</svg>
"""


__all__ = [
    "ICON_PATHS",
    "icon",
    "brand_mark",
    "welcome_scene",
    "apple_scene",
    "rust_scene",
    "complete_scene",
    "empty_scene",
]