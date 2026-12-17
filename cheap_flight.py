"""부산에서 직항으로 가는 일본 도시들의 2박, 3박 왕복 최저가를 달력으로 보여준다 (Google 항공권, SerpApi).

매일 GitHub Actions(.github/workflows/update.yml)가 가격을 받아 index.html과 prices.json을 올린다.
PC는 그 결과를 받아 휴대폰용 PDF만 만든다.

사용법:
    python cheap_flight.py --no-open    # GitHub에서 매일 실행: 가격 조회, index.html 생성
    py cheap_flight.py --pdf            # PC에서 매일 실행: 최신 달력을 받아 PDF로 저장 (조회 없음)
    py cheap_flight.py --selftest       # 가짜 데이터로 자체 점검

키: GitHub 저장소 Secret SERPAPI_KEY. PC에서 조회해 볼 때는 이 폴더 바깥(상위 폴더)의 .env에 SERPAPI_KEY=키
이 폴더는 공개 저장소다. .env 같은 비밀 파일은 절대 넣지 않는다.
"""
import calendar
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import date
from pathlib import Path

ORIGIN = "PUS"
NIGHTS = [2, 3]
# 부산 직항이 있는 일본 공항 (2026-27 겨울). 노선이 바뀌면 여기를 고친다.
# 미야코지마(MMY)는 목·일에만 운항하고 겨울 직항이 조회되지 않아 뺐다.
CITIES = {
    "KIX": "오사카", "FUK": "후쿠오카", "NRT": "도쿄 나리타", "HND": "도쿄 하네다", "CTS": "삿포로",
    "OKA": "오키나와", "NGO": "나고야", "KMJ": "구마모토", "MYJ": "마쓰야마", "TAK": "다카마쓰",
    "FSZ": "시즈오카", "KOJ": "가고시마", "NGS": "나가사키",
}
MAIN = ["KIX", "FUK", "NRT"]  # 처음에 보여줄 도시. 앞에서부터 매일 업데이트한다 (update_order)
NO_CALENDAR = ["KMJ"]  # SerpApi 달력이 빈 결과만 줘서 조회하지 않고 Google 링크만 보여준다

SERPAPI = "https://serpapi.com"
HERE = Path(__file__).parent
PAGE, CACHE, OUT = HERE / "page.html", HERE / "prices.json", HERE / "index.html"
PHONE_PDF = Path(r"G:\내 드라이브\항공권 달력.pdf")  # Google Drive가 휴대폰과 동기화한다
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


def load_key(name):
    env = HERE.parent / ".env"  # 공개 저장소 바깥에 둔다
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            key, _, val = line.partition("=")
            if key.strip() == name:
                return val.strip().strip('"')
    return os.environ.get(name)


def get(path, **params):
    with urllib.request.urlopen(f"{SERPAPI}/{path}?{urllib.parse.urlencode(params)}", timeout=90) as r:
        return json.load(r)


def three_months(today):
    """(오늘, 3개월 뒤 같은 날). 그 달에 없는 날이면 말일."""
    year, mon = divmod(today.year * 12 + today.month - 1 + 3, 12)
    mon += 1
    return today, date(year, mon, min(today.day, calendar.monthrange(year, mon)[1]))


def daily_budget(account, today):
    """남은 무료 횟수를 다음 충전일까지 고르게 나눈 오늘의 조회 수."""
    left = account.get("total_searches_left") or 0
    renewal = account.get("plan_renewal_date")
    days = max(1, (date.fromisoformat(renewal[:10]) - today).days) if renewal else 31
    return min(left, max(1, left // days))


def update_order(cache, budget, today):
    """(도시, 박수)를 조회할 순서로. 매일 볼 도시가 먼저고, 나머지는 오래된 순이며 MAIN은 세 배로 친다."""
    # 세 도시를 매일 보면 6번이 든다. 다른 도시 몫이 남을 때만 셋, 아니면 앞의 둘만 매일 본다.
    daily = MAIN if budget > len(MAIN) * len(NIGHTS) else MAIN[:2]

    def urgency(unit):
        city, nights = unit
        tried = cache.get(f"{city}-{nights}", {}).get("tried")
        if not tried:
            return float("inf")
        return (today - date.fromisoformat(tried)).days * (3 if city in MAIN else 1)
    units = [(c, n) for n in NIGHTS for c in [*MAIN, *(c for c in CITIES if c not in MAIN)] if c not in NO_CALENDAR]
    return sorted(units, key=lambda u: (u[0] in daily, urgency(u)), reverse=True)


def parse_prices(resp):
    """{출발일: 가격}"""
    return {date.fromisoformat(p["outbound_date"]).isoformat(): int(p["price"])
            for p in resp.get("prices") or [] if p.get("price") and p.get("outbound_date")}


def update(cache, budget, fetch, today):
    """fetch(도시, 박수) -> {출발일: 가격}. 빈 결과는 일시적일 때가 많아 한 번 더 조회하고, 그래도 비면 이전 가격을 지킨다."""
    for city, nights in update_order(cache, budget, today):
        for _ in range(2):
            if budget <= 0:
                return
            budget -= 1
            prices = fetch(city, nights)
            entry = cache.setdefault(f"{city}-{nights}", {"prices": {}})
            entry["tried"] = today.isoformat()
            print(f"{CITIES[city]} {nights}박: {len(prices)}일치")
            if prices:
                entry.update(fetched=today.isoformat(), prices=prices)
                break


def build_page(cache, start, end):
    data = {
        "origin": ORIGIN, "nights": NIGHTS, "start": start.isoformat(), "end": end.isoformat(), "main": MAIN,
        "cities": [{"code": c, "name": n, "fares": {k: {"fetched": cache.get(f"{c}-{k}", {}).get("fetched"),
                                  "prices": cache.get(f"{c}-{k}", {}).get("prices", {})} for k in NIGHTS}}
                   for c, n in CITIES.items()],
    }
    text = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return PAGE.read_text(encoding="utf-8").replace("__DATA__", text)


def save_pdf():
    """휴대폰에서 볼 PDF를 Google Drive에 저장한다. 실패해도 PC 달력에는 영향이 없다."""
    # PC를 막 켰을 때는 G: 드라이브가 늦게 나타난다
    for _ in range(24):
        if PHONE_PDF.parent.exists():
            break
        time.sleep(5)
    if not PHONE_PDF.parent.exists() or not EDGE.exists():
        print("휴대폰용 PDF는 건너뜁니다 (Google Drive가 꺼져 있거나 Edge가 없음).")
        return
    # 쓰고 있는 Edge와 부딪히지 않게 임시 프로필로 실행한다
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        made = Path(tmp) / "out.pdf"
        try:
            subprocess.run([EDGE, "--headless", "--disable-gpu", f"--user-data-dir={tmp}/profile",
                            "--no-pdf-header-footer", f"--print-to-pdf={made}", OUT.as_uri()],
                           timeout=90, capture_output=True, check=True)
            # Edge는 PDF를 다 쓰기 전에 먼저 종료되기도 한다
            for _ in range(60):
                if made.exists() and made.read_bytes().rstrip().endswith(b"%%EOF"):
                    break
                time.sleep(1)
            PHONE_PDF.write_bytes(made.read_bytes())
        except (OSError, subprocess.SubprocessError) as e:
            print(f"휴대폰용 PDF를 저장하지 못했습니다: {e}")
            return
    print(f"휴대폰용: {PHONE_PDF}")


def pull_and_pdf():
    """PC용: GitHub가 만든 최신 달력을 받아 PDF로 저장한다."""
    try:
        subprocess.run(["git", "-C", str(HERE), "pull", "-q", "--ff-only", "origin", "main"], timeout=180, check=True,
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        detail = (getattr(e, "stderr", None) or b"").decode(errors="replace").strip()
        print(f"최신 달력을 받지 못해 가지고 있는 달력으로 만듭니다: {detail or e}")
    save_pdf()


def selftest():
    today = date(2026, 12, 17)
    assert daily_budget({"total_searches_left": 227, "plan_renewal_date": "2027-01-16"}, today) == 7
    assert daily_budget({"total_searches_left": 5, "plan_renewal_date": "2027-01-16"}, today) == 1
    assert daily_budget({"total_searches_left": 0, "plan_renewal_date": "2027-01-16"}, today) == 0
    assert three_months(date(2026, 11, 30))[1] == date(2027, 2, 28)
    assert parse_prices({"prices": [{"outbound_date": "2027-02-10", "price": 240000}, {"outbound_date": "2027-02-11"}]}) \
        == {"2027-02-10": 240000}
    assert parse_prices({"error": "x"}) == {}

    def seen(day):
        return {"prices": {"2027-01-01": 1}, "fetched": day, "tried": day}
    cache = {f"{c}-{n}": seen("2026-12-16") for c in CITIES for n in NIGHTS}
    cache["CTS-3"] = seen("2026-12-12")  # 5일 지남
    del cache["OKA-2"]
    asked = []

    def fake(city, nights):
        asked.append(f"{city}-{nights}")
        return {} if asked[-1] == "KIX-2" else {"2027-02-10": 200000}
    update(cache, 6, fake, today)
    assert asked == ["KIX-2", "KIX-2", "FUK-2", "KIX-3", "FUK-3", "OKA-2"]  # 빈 결과는 한 번만 더
    assert [c for c, _ in update_order(cache, 8, today)[:6]].count("NRT") == 2  # 넉넉하면 나리타도 매일
    assert update_order(cache, 5, today)[4] == ("CTS", 3)
    assert cache["KIX-2"]["prices"] == {"2027-01-01": 1} and cache["KIX-2"]["fetched"] == "2026-12-16"
    assert cache["FUK-2"]["fetched"] == "2026-12-17"
    assert not any(c in NO_CALENDAR for c, _ in update_order({}, 8, today))
    page = build_page(cache, *three_months(today))
    assert "__DATA__" not in page and '"2027-02-10": 200000' in page
    print("selftest OK")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if "--pdf" in sys.argv:
        return pull_and_pdf()
    key = load_key("SERPAPI_KEY")
    if not key:
        sys.exit("SERPAPI_KEY가 없습니다. GitHub 저장소 Secret이나 상위 폴더 .env에 넣어주세요")
    start, end = three_months(date.today())
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}

    def fetch(city, nights):
        return parse_prices(get("search", engine="google_flights_calendar", departure_id=ORIGIN, arrival_id=city,
                                type=1, round_trip_days=nights, stops=1, date_range_start=start, date_range_end=end,
                                currency="KRW", hl="ko", gl="kr", no_cache="true", api_key=key))
    try:
        budget = daily_budget(get("account", api_key=key), start)
        print(f"오늘 조회할 횟수: {budget}")
        update(cache, budget, fetch, start)
    except urllib.error.HTTPError as e:
        why = {401: "SERPAPI_KEY를 확인하세요", 429: "조회 횟수를 다 썼습니다"}
        print(f"가격 조회 중단, 이전 가격을 씁니다. SerpApi 오류 {e.code}: {why.get(e.code, e.reason)}")
    except (OSError, ValueError) as e:
        print(f"가격 조회 중단, 이전 가격을 씁니다: {e}")
    if not any(c.get("prices") for c in cache.values()):
        sys.exit("보여줄 가격이 없습니다.")
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(CACHE)
    OUT.write_text(build_page(cache, start, end), encoding="utf-8")
    print(f"달력: {OUT}")
    if "--no-open" not in sys.argv:
        webbrowser.open(OUT.as_uri())


if __name__ == "__main__":
    main()
