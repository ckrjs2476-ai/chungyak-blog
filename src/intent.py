"""검색 의도 검사 (사용자 지적 2026-11-28: 형식은 맞는데 검색한 사람이 원하는 답이 없던 문제).

대표 키워드로 검색한 사람이 가장 먼저 알고 싶은 답이 첫 문단에 있어야 한다.
- 공모주 '○○ 공모주/청약/공모가/수요예측': 청약일·공모가 첫 문단, 배정 공고일·납입일·청약 증권사는 첫 두 문단 안(수요예측·상장일은 데이터가 생기면 추가)
- 청약 '○○ 청약 일정': 접수 날짜 / '○○ 분양가': 금액 / '○○ 당첨 가점': 점수
- 전세 '○○ 아파트 전세': 전세 금액(억·만 원)
- 관리비 '○○ 관리비'(단지·지역): 세대당 한 달 금액
- 드론 교육(2026-12-02 교육 주제 해제): 비용→원, 기간→일·주·개월·시간, 나이→세·살, 종류→1~4종, 국비→지원 조건, 난이도·합격→점·%
"""
from __future__ import annotations

import re

DATE = re.compile(r"\d{1,2}월\s*\d{1,2}일|\d{1,2}월\s*\d{1,2}\s*[~～-]\s*\d{1,2}일")
MONEY = re.compile(r"\d[\d,]*\s*억|\d[\d,]*\s*만\s*[\d,]*\s*원")
WON = re.compile(r"\d[\d,]*\s*(만\s*[\d,]*\s*)?원")
GONGMOJU_TOPIC = re.compile(r"수수료|자금|구주|인수단|설립|본사|발행제|정정|주관사|규모|증거금|일정$|스팩")
GWANRIBI_TOPIC = re.compile(r"항목|장기수선|고지서|난방비|전기료|경비비|승강기|수선비|공용관리비|계획|계산")


def _paras(body: str) -> list[str]:
    ps = [p.strip() for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    return [p for p in ps if not p.startswith(("#", "!", "|", ">"))]


def intent_errors(meta: dict, body: str, blog: str) -> list[str]:
    kw = str(meta.get("keyword") or "").strip()
    ps = _paras(body)
    p1 = ps[0] if ps else ""
    p12 = " ".join(ps[:2])
    errs: list[str] = []
    tag = "[검색 의도]"
    if blog == "gongmoju" and str(meta.get("type")) == "ipo" and re.search(r"공모주|공모가|수요예측|청약", kw) and not GONGMOJU_TOPIC.search(kw):
        if not DATE.search(p1):
            errs.append(f"{tag} '{kw}' 검색자는 청약 일정을 먼저 찾습니다. 첫 문단에 청약일(○월 ○~○일)을 쓰세요.")
        if not re.search(r"공모가|희망", p1):
            errs.append(f"{tag} 첫 문단에 공모가(확정 전이면 희망 공모가 범위)를 쓰세요.")
        if not re.search(r"배정|환불|납입|주관|증권", p12):
            errs.append(f"{tag} 첫 두 문단 안에 배정 공고일·납입일이나 청약할 증권사(주관사)를 쓰세요. 청약하려는 사람이 다음에 찾는 정보입니다.")
    elif blog == "cheongyak":
        if "일정" in kw and not DATE.search(p1):
            errs.append(f"{tag} '{kw}' 검색자는 접수 날짜를 찾습니다. 첫 문단에 특별공급·1순위·당첨자 발표 날짜를 쓰세요.")
        if "분양가" in kw and not MONEY.search(p1):
            errs.append(f"{tag} '{kw}' 검색자는 금액을 찾습니다. 첫 문단에 분양가(억·만 원)를 쓰세요.")
        if "가점" in kw and not re.search(r"\d+\s*점", p1):
            errs.append(f"{tag} '{kw}' 검색자는 커트라인을 찾습니다. 첫 문단에 당첨 가점(○점)을 쓰세요.")
    elif blog == "jeonse" and re.search(r"(구|시|군|동)\s*아파트\s*전세$|전세\s*(시세|가격)$", kw):
        if not MONEY.search(p1):
            errs.append(f"{tag} '{kw}' 검색자는 전세가가 얼마인지 찾습니다. 첫 문단에 전세 금액(억·만 원)을 쓰세요. 전세가율은 그다음입니다.")
    elif blog == "gwanribi" and kw.endswith("관리비") and not GWANRIBI_TOPIC.search(kw):
        if not re.search(r"세대|한 달|월", p1) or not MONEY.search(p1):
            errs.append(f"{tag} '{kw}' 검색자는 한 달에 얼마 내는지 찾습니다. 첫 문단에 세대당 한 달 관리비(만 원)를 쓰세요. ㎡당 값은 그다음입니다.")
    elif blog == "drone":
        need = [
            (r"비용|가격|응시료|수수료|얼마", WON, "금액(○만 ○원)"),
            (r"기간|며칠|얼마나\s*걸", re.compile(r"\d+\s*(일|주|개월|시간)"), "기간(○일·○시간)"),
            (r"나이|몇\s*살|연령", re.compile(r"\d+\s*(세|살)"), "나이 기준(만 ○세)"),
            (r"자격증.*(종류|차이|구분)", re.compile(r"[1-4]\s*종.*[1-4]\s*종"), "종별 구분(1종~4종)"),
            (r"국비|내일배움|국가\s*지원", re.compile(r"내일배움|자부담|\d+\s*%|지원\s*(대상|조건|금액)"), "지원 조건(대상·자부담 비율)"),
            (r"난이도|합격|커트", re.compile(r"\d+\s*(점|%)"), "합격 기준(○점·○%)"),
        ]
        for kre, are, what in need:
            if re.search(kre, kw) and not are.search(p1):
                errs.append(f"{tag} '{kw}' 검색자는 {what}을 먼저 찾습니다. 첫 문단에 그 답을 숫자로 쓰세요(출처 노트에 있는 숫자만).")
    return errs


def title_form(title: str) -> str:
    """제목 꼴(2026-12-02: 4개 블로그 최근 글 제목이 전부 '키워드, ~' 한 꼴이라 돌려쓰게 함)."""
    t = title or ""
    if "?" in t:
        return "질문형"
    if " vs " in t or " VS " in t:
        return "비교형"
    if re.search(r"\d+\s*가지", t):
        return "목록형"
    if ":" in t or "|" in t:
        return "콜론형"
    if ", " in t[:32]:
        return "쉼표형"
    return "문장형"


def title_form_errors(meta: dict, blog: str, root) -> list[str]:
    import json
    from pathlib import Path as _P
    pub = _P(root) / ("data/published.json" if blog == "cheongyak" else f"blogs/{blog}/data/published.json")
    try:
        posts = json.loads(pub.read_text("utf-8")).get("posts", [])
    except Exception:  # noqa: BLE001
        return []
    prev = [title_form(p.get("title", "")) for p in sorted(posts, key=lambda x: str(x.get("published_at", "")))[-3:]]
    me = title_form(meta.get("title", ""))
    if len(prev) == 3 and all(f == me for f in prev):
        return [f"[제목 꼴] 직전 3편이 모두 '{me}' 제목이에요. 같은 꼴이 계속되면 대량 생산처럼 보입니다. "
                "질문형('키워드는? 답')·콜론형('키워드: 핵심')·문장형('키워드는 ~예요')·목록형('키워드 N가지')·비교형('A vs B') 중 다른 꼴로, 대표 키워드는 앞 25자 안에 그대로."]
    return []


# ── 같은 틀 반복 검사 (2026-12-06 사용자 지시: 애드센스 '가치 없는 콘텐츠' 해결. 주간 독립 검토에서
#    청약·전세·공모주·관리비 모두 '제목 꼴·첫 문장·캡처 문장·마무리가 같은 틀'로 대량 생산 느낌이 지적됨)
def _clean(t: str) -> str:
    keep = []
    for ln in t.splitlines():
        s = ln.strip()
        if s.startswith(("!", "출처", "<", "|---", "| ---")) or "자주 묻는 질문" in s:
            continue
        keep.append(ln)
    t = "\n".join(keep)
    t = re.sub(r"\]\([^)]*\)", "]", t)          # 링크 주소
    t = re.sub(r"https?://\S+", " ", t)
    return t


def _norm_words(t: str) -> list[str]:
    t = re.sub(r"[0-9][0-9,.]*", "N", _clean(t))
    return re.findall(r"[가-힣]+|N", t)


def _grams(t: str, n: int = 4) -> set[str]:
    w = _norm_words(t)
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def _first_sentence(body: str) -> str:
    ps = _paras(body)
    return re.split(r"(?<=[.!?요다])\s", ps[0])[0] if ps else ""


def template_errors(meta: dict, body: str, blog: str, root, prev_n: int = 6) -> list[str]:
    """직전 글들과 같은 문장 틀(이름·숫자만 바뀐 문장)이 많으면 막는다."""
    from pathlib import Path as _P
    d = _P(root) / ("posts/published" if blog == "cheongyak" else f"blogs/{blog}/posts/published")
    files = sorted(d.glob("*.md"))[-prev_n:]
    me = str(meta.get("slug") or "")
    prev = []
    for f in files:
        t = f.read_text("utf-8")
        if me and f"slug: \"{me}\"" in t or (me and f"slug: {me}" in t):
            continue
        prev.append(t.split("\n---", 2)[-1] if t.startswith("---") else t)
    if len(prev) < 3:
        return []
    errs: list[str] = []
    tag = "[같은 틀]"
    fs = _grams(_first_sentence(body), 3)
    same_first = sum(1 for p in prev if fs and len(fs & _grams(_first_sentence(p), 3)) / max(1, len(fs)) >= 0.45)
    if same_first >= 2:
        errs.append(f"{tag} 첫 문장이 직전 글 {same_first}편과 같은 틀이에요(이름·숫자만 바뀜). 질문에 답하는 건 같아도 문장 구성을 새로 쓰세요.")
    mine = _grams(body, 5)
    counts: dict[str, int] = {}
    for p in prev:
        for g in mine & _grams(p, 5):
            counts[g] = counts.get(g, 0) + 1
    unit = {"N", "억", "만", "원", "건", "월", "일", "위", "곳", "년", "원으로", "원입니다", "원이", "원과", "원인데", "원이라", "원이어서"}
    shared = [g for g, c in counts.items() if c >= 2 and sum(w in unit for w in g.split()) < 2]
    if len(shared) > 6:
        ex = " / ".join(sorted(shared, key=len, reverse=True)[:4])
        errs.append(f"{tag} 직전 글 2편 이상과 똑같은 문장 조각이 {len(shared)}개예요(기준 6개 이하). 예: {ex}. "
                    "캡처 설명·마무리 인용문·소제목 꼴 같은 고정 문장을 이 글에 맞게 새로 쓰세요.")
    return errs
