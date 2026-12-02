"""드론 정보노트 키워드 조사 (Actions에서 실행).
1) 네이버 검색광고 키워드 도구: 씨앗 키워드의 연관 키워드 + 월 검색 수(PC+모바일) + 경쟁 정도(compIdx)
2) 구글 자동완성: 씨앗마다 구글이 제안하는 검색어
3) 교육 질문(2026-12-02 사용자 결정으로 교육 주제 해제): 교육 키워드 × 질문 꼬리말로 구글 자동완성을 받아 사람들이 실제로 묻는 말을 모은다.
결과: blogs/drone/data/keywords.json, blogs/drone/data/keywords.md"""
import base64, hashlib, hmac, json, os, re, time
from pathlib import Path
import requests

SEEDS = ["드론", "드론비행금지구역", "드론비행규정", "드론기체신고", "드론야간비행", "드론비행승인", "드론보험",
         "드론직업", "드론방제", "드론촬영", "드론배송", "드론쇼", "드론택시", "드론뉴스", "드론종류", "미니드론",
         "농업용드론", "드론배터리", "드론항공촬영", "드론규제", "드론원스톱", "드론조종", "드론교관", "드론측량",
         "드론연봉", "드론산업", "드론축구", "UAM", "드론기술", "드론법",
         "드론자격증", "드론자격증종류", "드론4종자격증", "드론3종자격증", "드론2종자격증", "드론1종자격증",
         "드론교육", "드론학원", "드론자격증국비지원", "드론자격증비용", "드론조종자격증", "드론교관자격증", "드론필기", "드론실기"]
# 교육 질문 수집: 기본어 × 꼬리말(빈칸 포함) → 구글 자동완성
EDU_BASES = ["드론 자격증", "드론 4종 자격증", "드론 3종 자격증", "드론 2종 자격증", "드론 1종 자격증", "드론 국가자격증",
             "드론 학원", "드론 교육", "드론 필기", "드론 실기", "드론 교관", "드론 자격증 국비"]
EDU_TAILS = ["", " 비용", " 기간", " 나이", " 난이도", " 시험", " 취업", " 따는법", " 필요", " 독학", " 온라인", " 합격", " 종류", " 차이", " 혼자", " 후기"]
API = "https://api.searchad.naver.com"
cid, key, sec = (os.environ.get(k, "") for k in ("NAVER_AD_CUSTOMER_ID", "NAVER_AD_API_KEY", "NAVER_AD_SECRET"))


def naver(hints):
    ts = str(int(time.time() * 1000)); uri = "/keywordstool"
    sig = base64.b64encode(hmac.new(sec.encode(), f"{ts}.GET.{uri}".encode(), hashlib.sha256).digest()).decode()
    r = requests.get(API + uri, params={"hintKeywords": ",".join(hints), "showDetail": "1"},
                     headers={"X-Timestamp": ts, "X-API-KEY": key, "X-Customer": cid, "X-Signature": sig}, timeout=30)
    r.raise_for_status()
    return r.json().get("keywordList", [])


def n(v):
    return 5 if isinstance(v, str) and "<" in v else int(v or 0)


out = {}
for i in range(0, len(SEEDS), 5):
    try:
        for k in naver(SEEDS[i:i + 5]):
            kw = k["relKeyword"]
            if "드론" not in kw and kw not in ("UAM",):
                continue
            vol = n(k.get("monthlyPcQcCnt")) + n(k.get("monthlyMobileQcCnt"))
            out[kw] = {"kw": kw, "naver_month": vol, "comp": k.get("compIdx"), "excluded": False, "google_suggest": out.get(kw, {}).get("google_suggest", [])}
    except Exception as e:  # noqa: BLE001
        print(f"::warning::naver {SEEDS[i:i+5]} {e}")
    time.sleep(1)
QUERIES = [s if s == "UAM" else re.sub(r"^드론", "드론 ", s) for s in SEEDS] + [b + t for b in EDU_BASES for t in EDU_TAILS]
for q in dict.fromkeys(QUERIES):
    try:
        r = requests.get("https://suggestqueries.google.com/complete/search", params={"client": "firefox", "hl": "ko", "q": q}, timeout=15)
        for sug in r.json()[1]:
            key2 = sug.replace(" ", "")
            row = out.setdefault(key2, {"kw": sug, "naver_month": None, "comp": None, "excluded": False, "google_suggest": []})
            if q not in row["google_suggest"]:
                row["google_suggest"].append(q)
            row["edu"] = row.get("edu") or any(q.startswith(b) for b in EDU_BASES)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::google {q} {e}")
    time.sleep(0.4)
# 네이버 자동완성(교육 질문 + 씨앗): 네이버 검색창에서 사람들이 실제로 치는 말
for q in dict.fromkeys(QUERIES):
    try:
        r = requests.get("https://ac.search.naver.com/nx/ac", params={"q": q, "con": "1", "frm": "nv", "ans": "2", "r_format": "json",
                         "r_enc": "UTF-8", "r_unicode": "0", "t_koreng": "1", "run": "2", "rev": "4", "q_enc": "UTF-8", "st": "100"},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        for it in (r.json().get("items") or [[]])[0]:
            sug = it[0] if isinstance(it, list) else str(it)
            if "드론" not in sug and "UAM" not in sug:
                continue
            row = out.setdefault(sug.replace(" ", ""), {"kw": sug, "naver_month": None, "comp": None, "excluded": False, "google_suggest": []})
            row.setdefault("naver_suggest", [])
            if q not in row["naver_suggest"]:
                row["naver_suggest"].append(q)
            row["edu"] = row.get("edu") or any(q.startswith(b) for b in EDU_BASES)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::naver-ac {q} {e}")
    time.sleep(0.4)
rows = sorted(out.values(), key=lambda r: (r["excluded"], -(r["naver_month"] or 0)))
Path("blogs/drone/data/keywords.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
lines = ["# 드론 키워드 조사", "", f"연관 키워드 {len(rows)}개 (교육 질문 {sum(1 for r in rows if r.get('edu'))}개)", "",
         "| 키워드 | 네이버 월 검색 | 경쟁 | 구글 자동완성 | 네이버 자동완성 | 교육 |", "| --- | --- | --- | --- | --- | --- |"]
for r in rows:
    lines.append(f"| {r['kw']} | {r['naver_month'] if r['naver_month'] is not None else '-'} | {r['comp'] or '-'} | {'O' if r['google_suggest'] else ''} | {'O' if r.get('naver_suggest') else ''} | {'교육' if r.get('edu') else ''} |")
Path("blogs/drone/data/keywords.md").write_text("\n".join(lines) + "\n", "utf-8")
print(f"::notice::키워드 {len(rows)}개")
