"""차트 도우미.

matplotlib 기본 폰트에는 한글이 없어서 제목, 범례의 한글이 네모(□)로 깨져요.
set_korean_font() 를 한 번 부르면 운영체제에 맞는 한글 폰트를 찾아서 설정해 줘요.
"""

from __future__ import annotations

import platform

import matplotlib as mpl
from matplotlib import font_manager

# 운영체제별로 기본 설치되어 있는 한글 폰트 (앞에 있을수록 먼저 시도)
FONT_CANDIDATES = {
    "Darwin": ["AppleGothic", "Apple SD Gothic Neo"],  # macOS
    "Windows": ["Malgun Gothic"],  # 맑은 고딕
    "Linux": [],
}
# 어느 OS 든 설치되어 있으면 쓸 수 있는 공통 후보
COMMON_FALLBACKS = ["NanumGothic", "Noto Sans CJK KR", "Noto Sans KR"]


def installed_fonts() -> set[str]:
    return {f.name for f in font_manager.fontManager.ttflist}


def set_korean_font(verbose: bool = True) -> str | None:
    """설치된 한글 폰트를 골라 matplotlib 기본 폰트로 설정하고, 고른 이름을 돌려줘요.

    찾지 못하면 None 을 돌려주고 설정은 바꾸지 않아요 (그래서 findfont 경고가 쏟아지지 않아요).
    """
    candidates = FONT_CANDIDATES.get(platform.system(), []) + COMMON_FALLBACKS
    available = installed_fonts()
    for name in candidates:
        if name in available:
            mpl.rcParams["font.family"] = name
            mpl.rcParams["axes.unicode_minus"] = False  # 한글 폰트에서 마이너스(-) 기호가 깨지는 것 방지
            if verbose:
                print(f"한글 폰트: {name}")
            return name
    if verbose:
        print("한글 폰트를 찾지 못했어요. 나눔고딕을 설치해 보세요: https://hangeul.naver.com/font")
    return None
