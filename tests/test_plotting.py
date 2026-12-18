import matplotlib as mpl
import pytest

from stock_research import plotting


@pytest.mark.parametrize(
    "system, fonts, expected",
    [
        ("Darwin", {"AppleGothic", "DejaVu Sans"}, "AppleGothic"),
        ("Windows", {"Malgun Gothic"}, "Malgun Gothic"),
        ("Linux", {"NanumGothic"}, "NanumGothic"),
        ("Darwin", {"NanumGothic"}, "NanumGothic"),  # Mac 폰트가 없으면 공통 후보로
        ("Darwin", {"DejaVu Sans"}, None),  # 아무것도 없으면 설정을 바꾸지 않음
    ],
)
def test_set_korean_font(monkeypatch, system, fonts, expected):
    monkeypatch.setattr(plotting.platform, "system", lambda: system)
    monkeypatch.setattr(plotting, "installed_fonts", lambda: fonts)
    with mpl.rc_context():
        before = list(mpl.rcParams["font.family"])
        assert plotting.set_korean_font(verbose=False) == expected
        if expected:
            assert mpl.rcParams["font.family"] == [expected]
            assert mpl.rcParams["axes.unicode_minus"] is False
        else:
            assert list(mpl.rcParams["font.family"]) == before
