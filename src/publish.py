"""posts/pending/의 글을 검수하고, 통과하면 Blogger에 올린다.

- config.json의 mode가 "draft"면 임시저장, "live"면 바로 발행
- 실패한 글은 posts/held/로 옮기고 사유 파일을 남긴 뒤, 마지막에 종료 코드 1로 끝내 GitHub 알림 메일을 받는다
환경변수: BLOGGER_CLIENT_ID, BLOGGER_CLIENT_SECRET, BLOGGER_REFRESH_TOKEN, BLOGGER_BLOG_ID
"""
from __future__ import annotations

import json
import os
import re
import shutil
import html as html_lib
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import markdown
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
# 블로그 여러 개: BLOG_KEY가 없으면 청약노트(저장소 루트), 있으면 blogs/<BLOG_KEY>/의 blog.py 설정을 쓴다
BLOG = os.environ.get("BLOG_KEY", "cheongyak")
if BLOG == "cheongyak":
    from card import build_card  # noqa: E402
    from check import check_text, recent_posts, split_post  # noqa: E402
    BASE = ROOT
    UNIT_KEY = "house_manage_no"
    _blog = None
else:
    import importlib  # noqa: E402
    sys.path.insert(0, str(ROOT / "blogs" / BLOG))
    _blog = importlib.import_module("blog")
    build_card, check_text, recent_posts, split_post = (_blog.build_card, _blog.check_text,
                                                        _blog.recent_posts, _blog.split_post)
    BASE = ROOT / "blogs" / BLOG
    UNIT_KEY = _blog.UNIT_KEY

REL_START, REL_END = "<!--related-start-->", "<!--related-end-->"
TYPE_NAME = {"notice": "청약 일정·분양가", "competition": "경쟁률 결과", "score": "당첨 가점",
             "remainder": "무순위·잔여 세대"}

PENDING, DONE, HELD, REVIEW = (BASE / "posts" / d for d in ("pending", "published", "held", "review"))
PUBLISHED = (ROOT / "data" / "published.json") if _blog is None else (BASE / "data" / "published.json")
CONFIG = json.loads((ROOT / "config.json").read_text("utf-8"))
KST = timezone(timedelta(hours=9))
API = "https://www.googleapis.com/blogger/v3"


def _retry(fn, tries: int = 4):
    """Blogger API가 가끔 503(backendError)을 낸다. 잠깐 기다렸다 다시 부른다."""
    import time
    res = fn()
    for wait in (5, 15, 40)[:tries - 1]:
        if res.status_code < 500:
            return res
        time.sleep(wait)
        res = fn()
    return res


def _ok(res: requests.Response, what: str) -> requests.Response:
    """실패하면 원인을 Actions 주석(annotation)으로 남긴다. 로그를 못 열어도 원인이 보이게."""
    if not res.ok:
        print(f"::error::{what} HTTP {res.status_code}: {res.text[:400].replace(chr(10), ' ')}")
        res.raise_for_status()
    return res


def access_token() -> str:
    res = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["BLOGGER_CLIENT_ID"],
        "client_secret": os.environ["BLOGGER_CLIENT_SECRET"],
        "refresh_token": os.environ["BLOGGER_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }, timeout=30)
    _ok(res, "토큰 발급")
    return res.json()["access_token"]


# 본문 꾸밈. Blogger 테마의 회색 글자·좁은 문단 간격을 덮어쓰려고 태그마다 style 속성으로 넣는다
# (Blogger는 글 안의 <style> 태그를 지우는 경우가 있다). 바꾸면 publish.py --rerender로 기존 글에도 반영한다.
TEXT = "#111111"
WRAP = (f"color:{TEXT};font-size:16px;line-height:1.85;word-break:keep-all;overflow-wrap:break-word;")
TAG_STYLE = {
    "p": f"margin:0 0 1.5em;color:{TEXT};line-height:1.85;",
    "h2": (f"margin:2.8em 0 1.1em;padding-top:1.3em;border-top:1px solid #e5e7eb;font-size:21px;"
           f"line-height:1.45;font-weight:700;color:{TEXT};"),
    "h3": f"margin:2.2em 0 0.9em;font-size:18px;line-height:1.5;font-weight:700;color:{TEXT};",
    "ul": f"margin:0 0 1.6em;padding-left:1.3em;color:{TEXT};",
    "ol": f"margin:0 0 1.6em;padding-left:1.3em;color:{TEXT};",
    "li": f"margin:0 0 0.7em;line-height:1.8;color:{TEXT};",
    "table": "border-collapse:collapse;width:100%;margin:1.6em 0 2em;font-size:15px;",
    "th": f"padding:10px 8px;border:1px solid #e5e7eb;background:#f3f4f6;color:{TEXT};text-align:left;font-weight:700;",
    "td": f"padding:10px 8px;border:1px solid #e5e7eb;color:{TEXT};",
    "blockquote": ("margin:2.4em 0 0;padding:14px 16px;background:#f7f9fc;border-left:4px solid #cbd2d9;"
                   "color:#333333;font-size:14px;"),
    "a": "color:#1a56db;text-decoration:underline;",
    "strong": f"color:{TEXT};",
}


def style_html(html: str) -> str:
    def add(m: re.Match) -> str:
        tag, attrs = m.group(1), m.group(2) or ""
        if "style=" in attrs:
            return m.group(0)
        return f'<{tag}{attrs} style="{TAG_STYLE[tag]}">'
    html = re.sub(r"<(%s)(\s[^>]*)?>" % "|".join(TAG_STYLE), add, html)
    # 인용문 안의 문단은 아래 여백을 없앤다
    html = re.sub(r'(<blockquote[^>]*>\s*<p style=")margin:0 0 1.5em;', r"\1margin:0;", html)
    return f'<div style="{WRAP}">{html}</div>'


FIG_RE = re.compile(r"^!\[([^\]]*)\]\((captures/[\w.\-]+\.(?:webp|png|jpg))\)\s*$", re.M)


IMG_CDN = "https://cdn.jsdelivr.net/gh/ckrjs2476-ai/chungyak-blog@main/"  # 공개 저장소 그림을 주소로 연결(2026-11-28)


def _img_size(path: Path) -> tuple[int, int]:
    """webp/png/jpg 가로·세로(화면 밀림 방지용). 못 읽으면 (0, 0)."""
    b = path.read_bytes()[:64 * 1024]
    try:
        if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
            k = b[12:16]
            if k == b"VP8X":
                return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
            if k == b"VP8 ":
                return int.from_bytes(b[26:28], "little") & 0x3FFF, int.from_bytes(b[28:30], "little") & 0x3FFF
            if k == b"VP8L":
                v = int.from_bytes(b[21:25], "little")
                return (v & 0x3FFF) + 1, ((v >> 14) & 0x3FFF) + 1
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            return int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
        if b[:2] == b"\xff\xd8":
            i = 2
            while i < len(b) - 9:
                if b[i] != 0xFF:
                    i += 1
                    continue
                mk, ln = b[i + 1], int.from_bytes(b[i + 2:i + 4], "big")
                if 0xC0 <= mk <= 0xCF and mk not in (0xC4, 0xC8, 0xCC):
                    return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
                i += 2 + ln
    except Exception:
        pass
    return 0, 0


def _figure(m: "re.Match") -> str:
    """원고의 캡처 줄 ![캡션](captures/파일.webp)을 그림으로 바꾼다.
    2026-11-28: data URI(글 안에 그림을 글자로 통째로 넣기)는 페이지가 수백 KB가 되고, 구글 이미지 색인·대표 이미지(og:image)가
    안 잡혀서 공개 저장소의 파일 주소(jsDelivr)로 바꿨다. 가로·세로를 넣어 화면 밀림(CLS)을 막는다."""
    cap, rel = m.group(1).strip(), m.group(2)
    path = ROOT / rel
    if not path.exists():
        print(f"::warning::캡처 파일 없음: {rel}")
        return ""
    w, h = _img_size(path)
    wh = f' width="{w}" height="{h}"' if w and h else ""
    alt = html_lib.escape(cap, quote=True)
    return ('\n\n<figure style="margin:1.4em 0;text-align:center;">'
            f'<img src="{IMG_CDN}{rel}" alt="{alt}"{wh} loading="lazy" decoding="async" '
            'style="max-width:100%;height:auto;border:1px solid #e5e7eb;border-radius:6px;"/>'
            f'<figcaption style="margin-top:.5em;font-size:14px;color:#555555;">{html_lib.escape(cap)}</figcaption>'
            '</figure>\n\n')


def to_html(body: str) -> str:
    body = FIG_RE.sub(_figure, body)
    return style_html(markdown.markdown(body, extensions=["tables", "sane_lists"]))


# 공개 시각을 매일 다르게: 블로그별 시간대(시작 시각, 길이 분) 안에서 랜덤으로 Blogger 예약 발행.
# 시작 시각은 예약 글쓰기 작업 시각과 맞춘다(청약노트 오전만 10~11시). 2026-10-14 시험: 예약해도 영문 주소 유지.
# 발행 시각(2026-10-30 사용자 결정): 같은 블로그 글끼리 최소 5시간 간격, 시각은 랜덤.
# 글쓰기가 끝나 push되면 10분~2시간 뒤 랜덤 시각으로 예약하고, 직전 글(예약 포함) 발행 시각 + 5시간(+0~40분 랜덤)보다
# 이르면 그 뒤로 미룬다. 새벽(00:30~07:00)에 걸리면 07:00~08:30 사이 랜덤으로 옮긴다.
MIN_GAP_HOURS = 5


def _last_publish_at() -> datetime | None:
    if not PUBLISHED.exists():
        return None
    best = None
    for p in json.loads(PUBLISHED.read_text("utf-8")).get("posts", []):
        try:
            t = datetime.fromisoformat(str(p.get("published_at", "")))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=KST)
        if p.get("status") == "LIVE" and (best is None or t > best):
            best = t
    return best


def pick_publish_time(now: datetime | None = None, last: datetime | None = None) -> datetime | None:
    """예약 발행 시각(KST). 바로 발행해도 되면(간격 충분 + 랜덤 지연이 짧음) None을 돌려주지 않고 항상 미래 시각을 준다."""
    import random
    now = (now or datetime.now(KST)).astimezone(KST)
    last = last if last is not None else _last_publish_at()
    t = now + timedelta(minutes=random.randint(10, 120))
    if last is not None:
        t = max(t, last.astimezone(KST) + timedelta(hours=MIN_GAP_HOURS, minutes=random.randint(0, 40)))
    night_start = t.replace(hour=0, minute=30, second=0, microsecond=0)
    if night_start <= t < t.replace(hour=7, minute=0, second=0, microsecond=0):
        t = t.replace(hour=7, minute=0, second=0, microsecond=0) + timedelta(minutes=random.randint(0, 90))
    return t.replace(microsecond=0)


def _fixed_time(meta: dict) -> datetime | None:
    """머리말 publish_at(KST, 예: 2026-12-05T14:13)이 있고 10분 이상 미래면 그 시각으로 예약(2026-12-04 사용자 요청: 3일치 미리 예약)."""
    raw = str((meta or {}).get("publish_at") or "").strip()
    if not raw:
        return None
    try:
        t = datetime.fromisoformat(raw)
    except ValueError:
        print(f"::warning::publish_at 형식 오류 {raw!r} → 자동 시각")
        return None
    t = (t if t.tzinfo else t.replace(tzinfo=KST)).astimezone(KST).replace(microsecond=0)
    if t < datetime.now(KST) + timedelta(minutes=10):
        print(f"::warning::publish_at {raw} 이 지났거나 너무 가까움 → 자동 시각")
        return None
    return t


def is_out(p: dict, now: datetime | None = None) -> bool:
    """예약 글이 실제로 공개됐는가(published_at이 지났는가). 아직이면 링크하지 않는다."""
    try:
        t = datetime.fromisoformat(str(p.get("published_at", "")))
    except ValueError:
        return True
    if t.tzinfo is None:
        t = t.replace(tzinfo=KST)
    return t <= (now or datetime.now(KST))


def post_to_blogger(token: str, meta: dict, html: str, draft: bool) -> dict:
    blog = os.environ["BLOGGER_BLOG_ID"]
    h = {"Authorization": f"Bearer {token}"}
    when = None if draft else _fixed_time(meta) or pick_publish_time()
    # 1) 영문 slug를 제목으로 먼저 만들어 주소(퍼머링크)를 영문으로 고정
    # 2) 그다음 제목을 한글로 바꾼다. (Blogger 동작에 기대는 방식이라 첫 테스트에서 주소를 꼭 확인)
    body = {"kind": "blogger#post", "title": meta["slug"].replace("-", " "),
            "content": html, "labels": meta.get("labels", [])}
    res = requests.post(f"{API}/blogs/{blog}/posts", params={"isDraft": str(draft or when is not None).lower()},
                        json=body, headers=h, timeout=60)
    _ok(res, "글 만들기")
    post = res.json()
    if when is not None:
        res = _retry(lambda: requests.post(f"{API}/blogs/{blog}/posts/{post['id']}/publish",
                                           params={"publishDate": when.isoformat(timespec="seconds")}, headers=h, timeout=60))
        _ok(res, "예약 발행")
        post = res.json()
        post["_scheduled_at"] = when.isoformat(timespec="seconds")
        print(f"::notice::예약 발행: {when:%H:%M} KST 공개 예정")
    print(f"::notice::만든 직후 주소: {post.get('url', '')} / 상태: {post.get('status', '')}")
    res = requests.patch(f"{API}/blogs/{blog}/posts/{post['id']}", json={"title": meta["title"]},
                         headers=h, timeout=60)
    _ok(res, "제목 바꾸기")
    sched = post.get("_scheduled_at")
    post = res.json()
    if sched:  # 예약 글도 기록은 LIVE(발행 시각은 published_at). 관련 글 링크는 시각이 지난 뒤에만(is_out)
        post["status"], post["_scheduled_at"] = "LIVE", sched
    print(f"::notice::제목 바꾼 뒤 주소: {post.get('url', '')} / 상태: {post.get('status', '')}")
    return post


REGION_LABELS = ["수도권", "지방"] if _blog is None else _blog.REGION_LABELS  # 2026-10-24 서울·경기·인천 → 수도권
TYPE_LABELS = (["청약일정", "청약 결과", "청약통계", "청약가이드"]  # 경쟁률·당첨가점·무순위 → 청약 결과
               if _blog is None else _blog.TYPE_LABELS)
MAX_LINKS = 6


def _live(posts: list[dict]) -> list[dict]:
    return sorted([p for p in posts if p.get("url") and p.get("status") == "LIVE" and is_out(p)],
                  key=lambda p: p.get("published_at", ""), reverse=True)


def related_block(no: str, exclude_id: str | None = None, labels: list | None = None,
                  extra: list[dict] | None = None) -> str:
    """내부 링크 묶음. ① 이 단지 다른 글 ② 같은 지역 최근 글 ③ 같은 종류 최근 글 순서로 최대 6개.
    공개된 글(url 있는 LIVE)만 링크한다."""
    posts = json.loads(PUBLISHED.read_text("utf-8"))["posts"] if PUBLISHED.exists() else []
    posts = _live(posts + (extra or []))
    labels = labels or []
    me = next((p for p in posts if exclude_id and p.get("blogger_id") == exclude_id), None)
    if me and not labels:
        labels = me.get("labels", [])
    used = {exclude_id}
    groups = []

    def pick(title: str, cond, limit: int) -> None:
        room = MAX_LINKS - sum(len(g[1]) for g in groups)
        items = [p for p in posts if p.get("blogger_id") not in used and cond(p)][:min(limit, room)]
        for p in items:
            used.add(p.get("blogger_id"))
        if items:
            groups.append((title, items))

    if no:
        pick(f"이 {UNIT_NOUN.get(BLOG, '대상')} 다른 글", lambda p: p.get("house_manage_no") == no, 4)
    region = next((l for l in labels if l in REGION_LABELS), None)
    kind = next((l for l in labels if l in TYPE_LABELS), None)
    if region:
        name = "지방" if region == "지방" else region
        pick(f"{name} 다른 {POST_NOUN.get(BLOG, '글')}", lambda p: region in p.get("labels", []), 3)
    if kind:
        pick(f"다른 {UNIT_NOUN.get(BLOG, '대상')} {kind} 글", lambda p: kind in p.get("labels", []), 2)
    if not groups:
        pick(f"최근 {POST_NOUN.get(BLOG, '글')}", lambda p: True, 3)
    if not groups:
        return ""
    html = ""
    for title, items in groups:
        lis = "".join(f'<li style="margin:0 0 4px;"><a href="{p["url"]}">{p["title"]}</a></li>' for p in items)
        html += (f'<p style="font-weight:700;margin:16px 0 6px;">{title}</p>'
                 f'<ul style="margin:0;padding-left:20px;">{lis}</ul>')
    return f'{REL_START}<div style="margin:24px 0 0;">{html}</div>{REL_END}'


def replace_related(html: str, block: str) -> str:
    if REL_START in html and REL_END in html:
        a, rest = html.split(REL_START, 1)
        _, b = rest.split(REL_END, 1)
        return a + block + b
    return html + block


def refresh_related(token: str, limit: int = 20) -> int:
    """새 글이 생긴 뒤, 링크 묶음이 달라지는 이전 공개 글들을 갱신한다 (같은 단지·지역·종류)."""
    if not PUBLISHED.exists():
        return 0
    blog = os.environ["BLOGGER_BLOG_ID"]
    h = {"Authorization": f"Bearer {token}"}
    data = json.loads(PUBLISHED.read_text("utf-8"))
    n = 0
    for p in data["posts"]:
        if n >= limit or p.get("status") != "LIVE" or not p.get("blogger_id"):
            continue
        block = related_block(p.get("house_manage_no", ""), exclude_id=p["blogger_id"], labels=p.get("labels"))
        if block == p.get("related_html"):
            continue
        res = requests.get(f"{API}/blogs/{blog}/posts/{p['blogger_id']}", headers=h, timeout=60)
        if not res.ok:
            continue
        html = res.json().get("content", "")
        new_html = replace_related(html, block)
        if new_html != html:
            _ok(requests.patch(f"{API}/blogs/{blog}/posts/{p['blogger_id']}", json={"content": new_html},
                               headers=h, timeout=60), f"링크 갱신 {p.get('title')}")
            n += 1
        p["related_html"] = block
    PUBLISHED.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    return n


def record(meta: dict, body: str, post: dict, file_name: str = "") -> None:
    PUBLISHED.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(PUBLISHED.read_text("utf-8")) if PUBLISHED.exists() else {"posts": []}
    heads = [l.strip("# ").strip() for l in body.splitlines() if l.startswith("## ")]
    data["posts"].append({
        "house_manage_no": str(meta.get(UNIT_KEY) or ""),
        "type": meta["type"], "labels": list(meta.get("labels") or []), "title": meta["title"], "keyword": meta["keyword"], "file": file_name,
        "opening": meta["opening"], "angle": meta.get("angle", ""), "url": post.get("url", ""), "blogger_id": post.get("id"),
        "status": post.get("status"), "published_at": post.get("_scheduled_at") or datetime.now(KST).isoformat(),
        "headings_pattern": sorted({re.sub(r"[\d,.]+", "N", x) for x in heads}),
    })
    PUBLISHED.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")


def rerender(only: set[str] | None = None) -> int:
    """이미 올린 글을 posts/published/의 원고로 다시 만들어 내용만 바꾼다 (꾸밈·카드 수정 반영용).
    제목·주소·날짜는 건드리지 않는다."""
    if not PUBLISHED.exists():
        return 0
    token = access_token()
    blog = os.environ["BLOGGER_BLOG_ID"]
    h = {"Authorization": f"Bearer {token}"}
    n = 0
    data = json.loads(PUBLISHED.read_text("utf-8"))
    for p in data["posts"]:
        if only is not None and p.get("file") not in only:
            continue
        src = DONE / p["file"] if p.get("file") else None
        if not src or not src.exists() or not p.get("blogger_id"):
            print(f"::warning::원고를 찾지 못해 건너뜀: {p.get('title')}")
            continue
        meta, body = split_post(src.read_text("utf-8"))
        no = str(meta.get(UNIT_KEY) or "")
        p["labels"] = list(meta.get("labels") or [])
        block = related_block(no, exclude_id=p["blogger_id"], labels=p["labels"])
        p["related_html"] = block
        html = (build_card(meta) + to_html(body) + video_block(meta) + result_block(meta) + method_link()
                + seo_extras(p.get("file", ""), str(p.get("published_at", ""))[:10], body, meta, p.get("url", "")) + block)
        p["result_sig"] = result_sig(meta)
        _ok(requests.patch(f"{API}/blogs/{blog}/posts/{p['blogger_id']}",
                           json={"content": html, "title": meta["title"], "labels": p["labels"]},
                           headers=h, timeout=60), f"다시 만들기 {p.get('title')}")
        p["title"] = meta["title"]
        n += 1
        try:  # 고친 원고의 숫자도 얼린다: 지금 데이터로 확인되는 숫자를 기존 스냅샷에 더한다(지난 기준일 숫자는 유지)
            from check import save_snapshot, snapshot_numbers, used_valid_numbers
            mod = _blog if _blog is not None else __import__("check")
            nums = used_valid_numbers(body, mod.allowed_set(dict(meta, _file=p["file"]), body))
            old = snapshot_numbers(BLOG, p["file"])
            if nums - old:
                save_snapshot(BLOG, p["file"], old | nums, datetime.now(KST).date().isoformat())
        except Exception as e:  # noqa: BLE001
            print(f"::warning::스냅샷 갱신 실패 {p.get('file')}: {type(e).__name__}: {e}")
    PUBLISHED.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    print(f"::notice::{n}편 다시 만듦")
    return 0


PAGES_DIR = BASE / "pages"
PAGES_JSON = (ROOT / "data" / "pages.json") if _blog is None else (BASE / "data" / "pages.json")


UNIT_NOUN = {"cheongyak": "단지", "jeonse": "지역", "gongmoju": "회사", "gwanribi": "지역", "drone": "주제"}
POST_NOUN = {"cheongyak": "청약 글", "jeonse": "전세 글", "gongmoju": "공모주 글", "gwanribi": "관리비 글", "drone": "드론 글"}
HUB_TEXT = {"cheongyak": "지역별 분양가 순위표", "jeonse": "전국 시군구 전세가율 순위표",
            "gongmoju": "최근 공모주 규모 순위표", "gwanribi": "시군구 관리비 순위표"}


CALC_TEXT = {  # 블로그별 계산기 페이지(src/calculators.py, rankings.py --> pages/calculator.md)
    "cheongyak": ("내 점수로 당첨 가능성을 가늠하려면", "청약 가점 계산기", "에서 최근 단지 커트라인과 바로 견줘 보세요."),
    "jeonse": ("직접 계약할 집의 숫자를 넣어 보려면", "전세가율 계산기", "에서 시군구 전세가율과 바로 견줘 보십시오."),
    "gwanribi": ("우리 집 고지서로 비교해 보려면", "㎡당 관리비 계산기", "에 관리비와 면적을 넣어 보세요."),
    "gongmoju": ("청약에 필요한 돈을 미리 셈해 보려면", "청약 증거금 계산기", "를 써 보세요."),
    "drone": ("내 드론이 신고·승인·보험 대상인지 보려면", "드론 신고·승인·보험 확인 계산기", "에 무게와 용도를 넣어 보세요."),
}


def method_link() -> str:
    """모든 글 끝에 '분석 방법' 페이지와 매달 갱신하는 순위표(허브) 페이지 링크를 붙인다."""
    if not PAGES_JSON.exists():
        return ""
    pages = json.loads(PAGES_JSON.read_text("utf-8"))
    url = pages.get("method.md", {}).get("url")
    hub = pages.get("ranking.md", {}).get("url")
    out = ""
    if url:
        out += (f'<p style="margin:1.6em 0 0;font-size:14px;color:#333333;">이 글의 숫자를 어떻게 계산했는지는 '
                f'<a href="{url}" style="color:#1a56db;">분석 방법과 데이터 출처</a>에 정리해 두었어요.</p>')
    if hub:
        out += (f'<p style="margin:.6em 0 0;font-size:14px;color:#333333;">다른 곳과 한눈에 비교하려면 매달 갱신하는 '
                f'<a href="{hub}" style="color:#1a56db;">{HUB_TEXT.get(BLOG, "순위표")}</a>를 보세요.</p>')
    calc = pages.get("calculator.md", {}).get("url")
    if calc and BLOG in CALC_TEXT:
        lead, name, tail = CALC_TEXT[BLOG]
        out += (f'<p style="margin:.6em 0 0;font-size:14px;color:#333333;">{lead} '
                f'<a href="{calc}" style="color:#1a56db;">{name}</a>{tail}</p>')
    return out


# ---- 구글·AI 답변 노출 보강 (rules/brief_common.md 10장, 2026-11-08) ----
SOURCE_TEXT = {
    "cheongyak": "청약홈 입주자모집공고·청약 결과, 국토교통부 실거래가",
    "jeonse": "국토교통부 아파트 매매·전월세 실거래가",
    "gongmoju": "금융감독원 전자공시(DART) 증권신고서",
    "gwanribi": "공동주택관리정보시스템(K-apt) 공개 관리비",
    "drone": "국가법령정보센터 법령, 국토교통부·한국교통안전공단 공고",
}


def _git_date(path: Path) -> str:
    try:
        import subprocess
        r = subprocess.run(["git", "log", "-1", "--format=%cs", "--", str(path)], cwd=ROOT, capture_output=True, text=True, timeout=20)
        return r.stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def faq_jsonld(body: str) -> str:
    """질문형 소제목 + 바로 아래 첫 문단을 FAQPage 구조화 데이터로(본문에 보이는 내용 그대로). 질문 소제목이 있을 때만."""
    try:
        import seo
    except Exception:  # noqa: BLE001
        return ""
    qa = []
    for h, sec in seo._sections(body):
        h = h.strip()
        if not seo.QUESTION_HEAD.search(h):
            continue
        paras = [x for x in seo._paragraphs(sec) if not x.lstrip().startswith(("|", "!", "<"))]
        if not paras:
            continue
        ans = seo._plain(paras[0]).strip()
        if len(ans) < 15:
            continue
        qa.append({"@type": "Question", "name": h.rstrip(), "acceptedAnswer": {"@type": "Answer", "text": ans[:400]}})
        if len(qa) == 6:
            break
    for q, a in seo.qa_pairs(body):  # 글 끝 '자주 묻는 질문' 묶음(드론 2026-11-18~)
        if len(qa) >= 10:
            break
        if len(a) >= 10 and not any(x["name"] == q for x in qa):
            qa.append({"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a[:400]}})
    if not qa:
        return ""
    data = json.dumps({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": qa}, ensure_ascii=False)
    return '<script type="application/ld+json">' + data.replace("</", "<\\/") + "</script>"


# 글쓴이 표시(블로그별). 드론: 사용자 실제 이력(서울 드론자격증 교육원 7년 운영, 사용자 결정 11/26). 교육원 이름은 홍보 금지라 넣지 않는다.
AUTHOR = {"drone": ("차건", "서울·경기 드론학원 8년 운영")}  # 드론시작 사이트와 같은 운영자 문장(2027-01-01 사용자: 사이트와 같게 8년)
# 같은 운영자의 유튜브 채널(2026-12-03 사용자 확인): 작성자 sameAs로 묶고, 글 머리말 video: <쇼츠 id>면 본문 끝에 넣는다
CHANNEL = {"drone": "https://www.youtube.com/@korea_drone-d1k"}
BRAND = {"drone": "드론시작"}
BRAND_URL = {"drone": "https://www.dronesijak.com/"}  # 사업 사이트(2027-01-01 사용자 확인)


def video_block(meta: dict) -> str:
    vid = str((meta or {}).get("video") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        return ""
    cap = str(meta.get("video_title") or "").strip()
    ch = CHANNEL.get(BLOG, "")
    return ('<div class="post-video" style="margin:1.6em auto 0;max-width:315px;">'
            '<div style="position:relative;padding-top:177.78%;border-radius:12px;overflow:hidden;background:#000;">'
            f'<iframe src="https://www.youtube-nocookie.com/embed/{vid}" title="{html_lib.escape(cap or "짧은 영상")}" loading="lazy" '
            'style="position:absolute;inset:0;width:100%;height:100%;border:0;" '
            'allow="accelerometer; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe></div>'
            f'<p style="font-size:13px;color:#555555;text-align:center;margin:.6em 0 0;">60초 영상으로 보기{(": " + html_lib.escape(cap)) if cap else ""}'
            + (f' · <a href="{ch}" style="color:#1a56db;">운영자 유튜브</a>' if ch else "") + "</p></div>")


HUB_BY_LABEL = {  # 주제별 총정리(허브) 고정 페이지. 글 끝 줄에 이 글이 속한 허브로 가는 링크를 단다(2026-12-16)
    "drone": {"드론 교육": "hub-license.md", "드론 규정": "hub-rules.md", "드론 기초": "hub-rules.md",
              "드론 직업": "hub-jobs.md"},
}


def byline_block(file: str, published: str, labels: list | None = None) -> str:
    """글쓴이·처음 올린 날·마지막으로 고친 날(원고 파일의 실제 마지막 수정일)·자료 출처. 날짜를 지어내지 않는다."""
    pages = json.loads(PAGES_JSON.read_text("utf-8")) if PAGES_JSON.exists() else {}
    about = (pages.get("about.md") or {}).get("url")
    name, bio = AUTHOR.get(BLOG, ("데이터노트", ""))
    who = f'<a href="{about}" style="color:#1a56db;">{name}</a>' if about else name
    edited = _git_date(DONE / file) if file else ""
    parts = [f"글쓴이 {who}" + (f"({bio})" if bio else "")]
    if published:
        parts.append(f"처음 올림 {published}")
    if edited and published and edited > published:
        parts.append(f"마지막 수정 {edited}")
    if BLOG in SOURCE_TEXT:
        parts.append(f"자료 {SOURCE_TEXT[BLOG]}")
    hub_file = HUB_BY_LABEL.get(BLOG, {}).get((labels or [""])[0])
    hub = pages.get(hub_file or "") or {}
    if hub.get("url"):
        parts.append(f'<a href="{hub["url"]}" style="color:#1a56db;">{hub.get("title", "주제 총정리").split(":")[0]}</a>')
    guide = (pages.get("guide.md") or {}).get("url")
    if guide:  # 전체 글 목록(주제별) 페이지로 가는 내부 링크(2026-11-28)
        parts.append(f'<a href="{guide}" style="color:#1a56db;">전체 글 목록</a>')
    return ('<p class="post-byline-box" style="margin:1.4em 0 0;padding:10px 12px;border-top:1px solid #e5e7eb;'
            'font-size:13px;color:#555555;line-height:1.7;">' + " · ".join(parts) + "</p>")


def article_jsonld(meta: dict, file: str, published: str, url: str = "") -> str:
    """BlogPosting 구조화 데이터: 제목·설명·처음 올린 날·실제 마지막 수정일(git)·글쓴이·주제어. 구글 AI 개요·AI 모드가 보는 작성자·날짜 신호(2026-11-18)."""
    if not meta or not meta.get("title"):
        return ""
    pages = json.loads(PAGES_JSON.read_text("utf-8")) if PAGES_JSON.exists() else {}
    about = (pages.get("about.md") or {}).get("url")
    edited = _git_date(DONE / file) if file else ""
    d = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": str(meta["title"])[:110],
         "inLanguage": "ko-KR", "author": {"@type": "Person", "name": AUTHOR.get(BLOG, ("데이터노트", ""))[0],
                    **({"description": AUTHOR[BLOG][1]} if BLOG in AUTHOR else {}), **({"url": about} if about else {}),
                    **({"sameAs": [CHANNEL[BLOG]] + ([BRAND_URL[BLOG]] if BLOG in BRAND_URL else [])} if BLOG in CHANNEL else {})}}
    if BLOG in BRAND:  # 운영 주체 표기(2026-12-04 사용자: 드론 블로그의 주체는 드론시작)
        d["publisher"] = {"@type": "Organization", "name": BRAND[BLOG], **({"url": BRAND_URL[BLOG]} if BLOG in BRAND_URL else {})}
    if meta.get("description"):
        d["description"] = str(meta["description"])
    if published:
        d["datePublished"] = published
        d["dateModified"] = edited if edited and edited > published else published
    if url:
        d["mainEntityOfPage"] = url
    kws = [str(meta.get("keyword") or "")] + [str(q) for q in (meta.get("questions") or [])]
    kws = [k for k in dict.fromkeys(kws) if k]
    if kws:
        d["keywords"] = ", ".join(kws[:6])
    return '<script type="application/ld+json">' + json.dumps(d, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def seo_extras(file: str, published: str, body: str, meta: dict | None = None, url: str = "") -> str:
    return byline_block(file, published, (meta or {}).get("labels")) + faq_jsonld(body) + article_jsonld(meta or {}, file, published, url)


# ---- 청약노트 공고 글: 경쟁률·당첨 가점이 나오면 결과를 글 끝에 이어 붙인다 (rules/unique_value.md 2장) ----
def _unit(no: str) -> dict:
    f = ROOT / "data" / "units" / f"{no}.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else {}


def result_sig(meta: dict) -> str:
    if BLOG != "cheongyak" or meta.get("type") != "notice":
        return ""
    u = _unit(str(meta.get("house_manage_no") or ""))
    return f"{len(u.get('competition') or [])}:{len(u.get('score') or [])}"


def _ty(raw: str) -> str:
    m = re.match(r"0*(\d+)(?:\.(\d+))?\s*([A-Za-z]*)", str(raw).strip())
    if not m:
        return str(raw).strip()
    return f"{m.group(1)}{('.' + m.group(2)[:2]) if m.group(2) else ''}{m.group(3)}"


def result_block(meta: dict) -> str:
    """청약홈 경쟁률·당첨 가점 결과 표. 숫자는 data/units의 원본 그대로(계산하지 않음)."""
    if BLOG != "cheongyak" or meta.get("type") != "notice":
        return ""
    no = str(meta.get("house_manage_no") or "")
    u = _unit(no)
    comp = [c for c in u.get("competition") or [] if c.get("SUBSCRPT_RANK_CODE") == 1 and c.get("RESIDE_SECD") == "01"]
    if not comp:
        return ""
    score = {(str(s.get("HOUSE_TY")).strip()): s for s in u.get("score") or [] if s.get("RESIDE_SECD") == "01"}
    rows = []
    for c in comp:
        ty = str(c.get("HOUSE_TY")).strip()
        sc = score.get(ty) or {}
        low = sc.get("LWET_SCORE")
        low = f"{low}점" if low not in (None, "", "0", 0) else "-"
        rate = c.get("CMPET_RATE")
        short = re.match(r"\(\s*△\s*(\d+)\s*\)", str(rate or ""))
        rate = (f"미달({short.group(1)}세대 모자람)" if short else f"{rate}대 1") if rate not in (None, "", "-") else "-"
        rows.append(f"<tr><td>{_ty(ty)}</td><td>{c.get('SUPLY_HSHLDCO', '-')}</td><td>{c.get('REQ_CNT', '-')}</td>"
                    f"<td>{rate}</td><td>{low}</td></tr>")
    links = ""
    if PUBLISHED.exists():
        for q in json.loads(PUBLISHED.read_text("utf-8")).get("posts", []):
            if q.get("house_manage_no") == no and q.get("type") in ("competition", "score") and q.get("url"):
                links += (f'<li><a href="{q["url"]}" style="color:#1a56db;">{q.get("title", "")}</a></li>')
    when = str(u.get("fetched_at", ""))[:10]
    th = 'style="padding:6px 8px;border-bottom:1px solid #ddd;text-align:left;"'
    return (f'<h2>공고 뒤 결과: 1순위 경쟁률과 당첨 가점</h2>'
            f'<p>청약홈이 발표한 1순위 해당지역 결과를 공고 글에 이어 붙였어요({when} 기준). '
            f'당첨 최저 가점은 발표 전이면 비어 있어요.</p>'
            f'<table style="border-collapse:collapse;width:100%;font-size:15px;"><thead><tr>'
            f'<th {th}>주택형(㎡)</th><th {th}>일반공급</th><th {th}>1순위 접수</th><th {th}>경쟁률</th><th {th}>당첨 최저 가점</th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table>'
            + (f'<p style="margin-top:.8em;">결과를 풀어 쓴 글:</p><ul>{links}</ul>' if links else ""))


def update_results() -> int:
    """경쟁률·가점이 새로 나온 공고 글만 다시 만든다(매일 fetch 뒤 실행)."""
    if BLOG != "cheongyak" or not PUBLISHED.exists():
        return 0
    data = json.loads(PUBLISHED.read_text("utf-8"))
    todo = []
    for p in data["posts"]:
        src = DONE / p["file"] if p.get("file") else None
        if p.get("type") != "notice" or not src or not src.exists() or not p.get("blogger_id"):
            continue
        meta, _ = split_post(src.read_text("utf-8"))
        sig = result_sig(meta)
        if sig and not sig.startswith("0:") and p.get("result_sig") != sig:
            todo.append(p["file"])
    if not todo:
        print("결과를 새로 붙일 공고 글이 없습니다.")
        return 0
    print(f"::notice::결과 붙일 공고 글 {len(todo)}편: {todo}")
    return rerender(only=set(todo))


POST_LIST = "<!-- POST_LIST -->"


def _post_list_md() -> str:
    """공개 글을 라벨(분류)별로 묶은 목록(최신순). 검색엔진이 /search/label 페이지를 robots.txt 때문에 못 읽어서,
    고정 페이지 하나에 모든 글 링크를 모아 둔다(2026-11-28)."""
    posts = [p for p in json.loads(PUBLISHED.read_text("utf-8")).get("posts", [])
             if p.get("url") and p.get("status", "LIVE") == "LIVE"
             and str(p.get("published_at", "")) <= datetime.now(KST).isoformat()] if PUBLISHED.exists() else []
    # 예약 발행 전 글 주소는 Blogger가 다른 곳으로 돌려보내서, 구글이 먼저 보면 '리디렉션 오류'로 남는다(2026-12-01)
    groups: dict[str, list] = {}
    for p in sorted(posts, key=lambda x: str(x.get("published_at", "")), reverse=True):
        groups.setdefault((p.get("labels") or ["기타"])[0], []).append(p)
    out = []
    for lab in sorted(groups, key=lambda k: -len(groups[k])):
        out.append(f"## {lab} ({len(groups[lab])}편)\n")
        for p in groups[lab]:
            t = p.get("title", "")
            f = DONE / str(p.get("file", ""))
            if p.get("file") and f.exists():  # 원고의 최신 제목
                t = split_post(f.read_text("utf-8"))[0].get("title") or t
            out.append(f"- [{t}]({p['url']})")
        out.append("")
    return "\n".join(out)


def publish_pages() -> int:
    """pages/*.md 가운데 머리말에 publish: true가 있는 것을 Blogger 고정 페이지로 올리거나 고친다."""
    token = access_token()
    blog = os.environ["BLOGGER_BLOG_ID"]
    h = {"Authorization": f"Bearer {token}"}
    known = json.loads(PAGES_JSON.read_text("utf-8")) if PAGES_JSON.exists() else {}
    # 기록이 없어도 이미 있는 페이지(같은 영문 주소)는 새로 만들지 않고 이어 쓴다
    live = _ok(requests.get(f"{API}/blogs/{blog}/pages", headers=h, timeout=60), "페이지 목록").json().get("items", [])
    for f in sorted(PAGES_DIR.glob("*.md")):
        text = f.read_text("utf-8")
        if not text.startswith("---"):
            continue
        meta, body = split_post(text)
        if meta.get("publish") is not True:
            continue
        if POST_LIST in body:
            body = body.replace(POST_LIST, _post_list_md())
        payload = {"title": meta["title"], "content": to_html(body)}
        slug = meta.get("slug")
        if f.name not in known and slug:
            hit = next((pg for pg in live if str(pg.get("url", "")).endswith(f"/{slug}.html")), None)
            if hit:
                known[f.name] = {"id": hit["id"], "url": hit["url"], "title": meta["title"]}
        old = known.get(f.name, {})
        if slug and old.get("id") and not str(old.get("url", "")).endswith(f"/{slug}.html"):
            # 주소가 한글 제목으로 만들어진 경우: 지우고 영문 주소로 다시 만든다
            requests.delete(f"{API}/blogs/{blog}/pages/{old['id']}", headers=h, timeout=60)
            known.pop(f.name, None)
        if f.name in known and known[f.name].get("id"):
            res = _ok(_retry(lambda: requests.patch(f"{API}/blogs/{blog}/pages/{known[f.name]['id']}", json=payload,
                                                    headers=h, timeout=60)), f"페이지 고치기 {f.name}")
        else:
            first = {**payload, "title": slug} if slug else payload  # 영문 제목으로 만들어 주소를 고정
            res = _ok(requests.post(f"{API}/blogs/{blog}/pages", params={"isDraft": "false"}, json=first,
                                    headers=h, timeout=60), f"페이지 만들기 {f.name}")
            if slug:
                pid = res.json()["id"]
                res = _ok(_retry(lambda: requests.patch(f"{API}/blogs/{blog}/pages/{pid}",
                                                        json={"title": meta["title"]}, headers=h, timeout=60)), "페이지 제목")
        page = res.json()
        known[f.name] = {"id": page.get("id"), "url": page.get("url"), "title": meta["title"]}
        print(f"::notice::페이지: {meta['title']} → {page.get('url')}")
    PAGES_JSON.parent.mkdir(parents=True, exist_ok=True)
    PAGES_JSON.write_text(json.dumps(known, ensure_ascii=False, indent=1), "utf-8")
    return 0


def publish_drafts() -> int:
    """임시저장으로 올린 글을 공개한다. 주소를 영문으로 만들려고 제목을 slug로 바꿔 공개한 뒤 한글 제목으로 되돌린다."""
    if not PUBLISHED.exists():
        return 0
    token = access_token()
    blog = os.environ["BLOGGER_BLOG_ID"]
    h = {"Authorization": f"Bearer {token}"}
    data = json.loads(PUBLISHED.read_text("utf-8"))
    for p in data["posts"]:
        if p.get("status") != "DRAFT" or not p.get("blogger_id") or not p.get("file"):
            continue
        meta, _ = split_post((DONE / p["file"]).read_text("utf-8"))
        url = f"{API}/blogs/{blog}/posts/{p['blogger_id']}"
        _ok(requests.patch(url, json={"title": meta["slug"].replace("-", " ")}, headers=h, timeout=60), "slug 제목")
        _ok(requests.post(f"{url}/publish", headers=h, timeout=60), "공개")
        post = _ok(requests.patch(url, json={"title": meta["title"]}, headers=h, timeout=60), "한글 제목").json()
        p.update({"status": post.get("status"), "url": post.get("url", ""), "title": meta["title"],
                  "published_at": datetime.now(KST).isoformat()})
        print(f"::notice::공개: {meta['title']} → {post.get('url')}")
    PUBLISHED.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    return 0


def main() -> int:
    files = sorted(PENDING.glob("*.md"))
    if not files:
        print("올릴 글이 없습니다.")
        return 0
    draft = CONFIG.get("mode", "draft") != "live"
    token = None
    summary, failed = [], 0
    for f in files:
        meta, body = split_post(f.read_text("utf-8"))
        if meta.get("type") == "guide" and meta.get("approved") is not True:
            # 청약 가이드는 사람이 한 번 보고 approved: true를 붙여야 발행한다
            REVIEW.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), REVIEW / f.name)
            summary.append(f"- 검토 대기: {meta.get('title')} (posts/review/)")
            continue
        errs = check_text(meta, body, recent_posts())
        from seo import is_new, seo_errors  # 검색 노출(SEO·AEO·GEO) 필수 항목도 통과해야 발행
        meta["_file"] = f.name
        errs += seo_errors(meta, body, BLOG, new=is_new(f.name))
        from sitewide import format_errors, overlap_errors, skeleton_errors  # 블로그 전체 기준: 틀 반복·형식 쏠림·전체 겹침
        if is_new(f.name):
            errs += overlap_errors(BLOG, meta, body, f.name)
        errs += skeleton_errors(BLOG, meta, body, f.name) + format_errors(BLOG, meta, f.name)
        if errs:
            failed += 1
            HELD.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), HELD / f.name)
            (HELD / f"{f.stem}.errors.txt").write_text("\n".join(errs), "utf-8")
            summary.append(f"- 보류: {meta.get('title')} ({len(errs)}건)")
            continue
        token = token or access_token()
        no = str(meta.get(UNIT_KEY) or "")
        html = (build_card(meta) + to_html(body) + video_block(meta) + result_block(meta) + method_link()
                + seo_extras("", datetime.now(KST).date().isoformat(), body, meta) + related_block(no, labels=meta.get("labels")))
        post = post_to_blogger(token, meta, html, draft)
        record(meta, body, post, f.name)
        try:  # 발행 시점 숫자 근거를 얼려 둔다(이후 데이터가 다시 계산돼도 이 글은 발행일 기준으로 검사)
            from check import save_snapshot, used_valid_numbers
            mod = _blog if _blog is not None else __import__("check")
            nums = used_valid_numbers(body, mod.allowed_set(dict(meta, _file=f.name), body))
            save_snapshot(BLOG, f.name, nums, datetime.now(KST).date().isoformat())
        except Exception as e:  # noqa: BLE001
            print(f"::warning::스냅샷 저장 실패: {type(e).__name__}: {e}")
        if not draft:
            refreshed = refresh_related(token)
            if refreshed:
                summary.append(f"  · 이전 글 {refreshed}편의 관련 글 링크 갱신")
        DONE.mkdir(parents=True, exist_ok=True)
        shutil.move(str(f), DONE / f.name)
        summary.append(f"- {'임시저장' if draft else ('예약 발행 ' + post['_scheduled_at'][11:16] if post.get('_scheduled_at') else '발행')}: {meta['title']} {post.get('url', '')}")

    if any(s.startswith("- 발행") or s.startswith("- 예약") for s in summary) and any(
            POST_LIST in f.read_text("utf-8") for f in PAGES_DIR.glob("*.md")):
        try:  # 새 글이 올라가면 전체 글 목록 페이지도 고친다
            publish_pages()
        except Exception as e:  # noqa: BLE001
            print(f"::warning::글 목록 페이지 갱신 실패: {type(e).__name__}: {e}")
    queue = len(list(((ROOT / "data" / "queue") if _blog is None else (BASE / "data" / "queue")).glob("*.md")))
    if queue < 10:
        summary.append(f"- 경고: 예비 글이 {queue}편입니다 (10편 미만).")
    text = "\n".join(summary)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text("## 발행 결과\n" + text + "\n", "utf-8")
    return 1 if failed else 0


def retire() -> int:
    """data/retire.json(블로그별 경로)에 적힌 원고 파일의 공개 글을 임시글로 되돌린다(합치기·비공개 결정용).
    사용자 동의를 받은 글만 큐에 넣는다. 원고는 posts/retired/로 옮기고, 남은 글의 관련 글 링크를 갱신한다."""
    qpath = (ROOT / "data" / "retire.json") if _blog is None else (BASE / "data" / "retire.json")
    if not qpath.exists():
        return 0
    queue = json.loads(qpath.read_text("utf-8"))
    files = set(queue.get("files", []))
    if not files:
        return 0
    token = access_token()
    blog = os.environ["BLOGGER_BLOG_ID"]
    h = {"Authorization": f"Bearer {token}"}
    data = json.loads(PUBLISHED.read_text("utf-8"))
    retired_dir = DONE.parent / "retired"
    done = []
    for p in data["posts"]:
        if p.get("file") not in files or not p.get("blogger_id"):
            continue
        res = requests.post(f"{API}/blogs/{blog}/posts/{p['blogger_id']}/revert", headers=h, timeout=60)
        if not res.ok and res.status_code != 404:
            print(f"::warning::되돌리기 실패 {p.get('title')}: {res.status_code} {res.text[:200]}")
            continue
        p["status"] = "RETIRED"
        p["retired_at"] = datetime.now(KST).isoformat(timespec="minutes")
        p["merged_into"] = queue.get("merged_into", {}).get(p["file"], "")
        src = DONE / p["file"]
        if src.exists():
            retired_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), retired_dir / p["file"])
        done.append(p["file"])
        print(f"::notice::임시글로 되돌림: {p.get('title')}")
    PUBLISHED.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    left = sorted(files - set(done))
    qpath.write_text(json.dumps({"files": left, "merged_into": {k: v for k, v in queue.get("merged_into", {}).items()
                                                                if k in left}}, ensure_ascii=False, indent=1), "utf-8")
    n = refresh_related(token, limit=200)
    print(f"::notice::{len(done)}편 되돌림, 관련 글 링크 {n}편 갱신")
    return 0


def list_blogs() -> int:
    """이 계정(토큰)으로 관리하는 블로그 목록과 ID를 출력하고 data/blogs.json에 저장한다."""
    h = {"Authorization": f"Bearer {access_token()}"}
    res = _ok(requests.get(f"{API}/users/self/blogs", headers=h, timeout=60), "블로그 목록")
    items = [{"id": b["id"], "name": b.get("name", ""), "url": b.get("url", ""), "posts": b.get("posts", {}).get("totalItems", 0)}
             for b in res.json().get("items", [])]
    for b in items:
        print(f"::notice::{b['name']} | {b['url']} | id={b['id']} | 글 {b['posts']}편")
    (ROOT / "data" / "blogs.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    try:
        if "--blogs" in sys.argv:
            sys.exit(list_blogs())
        if "--rerender" in sys.argv:
            sys.exit(rerender())
        if "--retire" in sys.argv:
            sys.exit(retire())
        if "--publish-drafts" in sys.argv:
            sys.exit(publish_drafts())
        if "--pages" in sys.argv:
            sys.exit(publish_pages())
        if "--results" in sys.argv:
            sys.exit(update_results())
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"::error::{type(e).__name__}: {str(e)[:400]}")
        raise
