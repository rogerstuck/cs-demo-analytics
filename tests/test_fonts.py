"""中文字体探测与英文回退的单元测试（不依赖 awpy / 不需要真实中文字体）。

关键回归点：绘图代码原本硬编码 ``Microsoft YaHei / SimHei``，在 Linux 上
matplotlib 会**静默**把中文画成方框（tofu），不报错。现在改为
`setup_cjk_font()` 探测 + `lbl()` 回退英文。
"""

from __future__ import annotations

import src.analysis.common as common


def test_setup_cjk_font_returns_bool():
    ok = common.setup_cjk_font()
    assert isinstance(ok, bool)


def test_setup_cjk_font_is_cached():
    first = common.setup_cjk_font()
    second = common.setup_cjk_font()
    assert first == second


def test_lbl_picks_language_by_font_availability(monkeypatch):
    # 有中文字体 → 返回中文
    monkeypatch.setattr(common, "setup_cjk_font", lambda: True)
    assert common.lbl("首死次数", "opening deaths") == "首死次数"

    # 无中文字体 → 返回英文（避免输出 tofu 方框）
    monkeypatch.setattr(common, "setup_cjk_font", lambda: False)
    assert common.lbl("首死次数", "opening deaths") == "opening deaths"


def test_font_candidates_cover_main_platforms():
    joined = " ".join(common.CJK_FONT_CANDIDATES)
    assert "YaHei" in joined      # Windows
    assert "PingFang" in joined   # macOS
    assert "Noto Sans CJK" in joined  # Linux
