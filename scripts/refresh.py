
"""Build the public report, official event and Treasury JSON datasets."""
import argparse
import calendar
import csv
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import io
import json
import math
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "site" / "data"
CONTENT = ROOT / "content"
SEOUL = timezone(timedelta(hours=9))
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
FED = "https://www.federalreserve.gov/feeds/press_monetary.xml"
BOK = "https://www.bok.or.kr/portal/bbs/P0000559/news.rss?menuNo=200690"
PRICES = ("sp", "nasdaq", "kospi", "kosdaq")
LABELS = dict(zip(PRICES, ("S&P 500", "나스닥 종합", "코스피", "코스닥"), strict=True))
SOURCES = [
    {"label": "미 10년물 · 미 재무부", "url": TREASURY + "TextView?type=daily_treasury_yield_curve"},
]
def ensure(condition, message):
    if not condition:
        raise ValueError(message)

def download(label, url):
    # Error messages deliberately omit the request URL so API keys never appear in logs.
    message = "응답 없음"
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "TrendDecoder/1.0 (daily static market dashboard)"})
            with urlopen(request, timeout=25) as response:
                payload = response.read(8_000_001)
            ensure(0 < len(payload) <= 8_000_000, f"{label}: 응답 크기 오류")
            return payload
        except HTTPError as error:
            message = f"HTTP {error.code}"
            if error.code not in (408, 425, 429, 500, 502, 503, 504):
                break
        except (TimeoutError, URLError, OSError):
            message = "연결 실패 또는 시간 초과"
        if attempt < 2:
            time.sleep(2 ** attempt)
    raise ValueError(f"{label}: {message}")

def previous_year(day):
    year = day.year - 1
    return date(year, day.month, min(day.day, calendar.monthrange(year, day.month)[1]))

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)

def rate_history(start, end):
    rates = {}
    for year in range(start.year, end.year + 1):
        query = urlencode({"type": "daily_treasury_yield_curve", "field_tdr_date_value": year, "_format": "csv"})
        endpoint = TREASURY + f"daily-treasury-rates.csv/{year}/all?{query}"
        reader = csv.DictReader(io.StringIO(download(f"미 재무부 수익률 {year}", endpoint).decode("utf-8-sig")))
        ensure(reader.fieldnames and {"Date", "10 Yr"}.issubset(reader.fieldnames),
               "미 재무부 응답에 10년물 수익률 열이 없습니다.")
        for row in reader:
            measure = row["10 Yr"]
            if measure and measure not in {"N/A", "ND"}:
                day = datetime.strptime(row["Date"], "%m/%d/%Y").date()
                value = float(measure)
                if start <= day <= end:
                    ensure(day not in rates and math.isfinite(value), "미 재무부 수익률 값이 잘못됐습니다.")
                    rates[day] = value
    ensure(len(rates) >= 225, "미 재무부 10년물 수익률: 1년치 관측값이 부족합니다.")
    return rates

def event_key(event):
    url = urlsplit(event["url"])
    if url.hostname == "www.bok.or.kr":
        article = parse_qs(url.query).get("nttId")
        if article:
            return "bok", article[0]
    return url.hostname, url.path

def read_policy_events(label, endpoint, current):
    root = ET.fromstring(download(label + " RSS", endpoint))
    items = root.findall("./channel/item")
    ensure(bool(items), f"{label} RSS: 기사 목록을 찾을 수 없습니다.")
    events = []
    for item in items:
        title = " ".join(unescape(item.findtext("title", "")).split())
        raw_url = unescape(item.findtext("link", "")).strip()
        url = urlsplit(raw_url.replace("http://", "https://", 1))
        if label == "미 연준":
            if title != "Federal Reserve issues FOMC statement" or url.hostname != "www.federalreserve.gov":
                continue
            match = re.fullmatch(r"/newsevents/pressreleases/monetary(\d{8})[a-z]\.htm", url.path)
            if not match:
                continue
            stamp = item.findtext("pubDate", "")
            try:
                published = parsedate_to_datetime(stamp)
                ensure(published.tzinfo is not None, "미 연준 RSS: 발표 시간대가 없습니다.")
                if published > current:
                    continue
                day = published.astimezone(SEOUL).date()
            except (TypeError, ValueError):
                # FOMC statements are released in U.S. afternoon hours, the next Seoul day.
                day = datetime.strptime(match[1], "%Y%m%d").date() + timedelta(days=1)
            name = "미 연준 FOMC 결정"
            description = "미 연준이 FOMC 정책 결정문을 공개했습니다. 목표금리 범위와 투표 결과는 원문에서 확인할 수 있습니다."
            link = urlunsplit(("https", url.hostname, url.path, "", ""))
        else:
            match = re.fullmatch(r"통화정책\s*방향\s*\(\s*(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})\.?\s*\)", title)
            if not match or url.hostname != "www.bok.or.kr":
                continue
            article = parse_qs(url.query).get("nttId", [""])[0]
            if not article.isdigit():
                continue
            day = date(*map(int, match.groups()))
            name = "한국은행 기준금리 결정"
            description = "한국은행 금융통화위원회의 통화정책방향 결정문입니다. 기준금리 결정과 판단 근거는 원문에서 확인할 수 있습니다."
            link = "https://www.bok.or.kr/portal/bbs/P0000559/view.do?" + urlencode({"menuNo": "200690", "nttId": article, "programType": "newsData"})
        if day <= current.date():
            events.append({"date": day.isoformat(), "title": name, "description": description,
                           "source": label, "url": link, "kind": "official_feed"})
    return events

def merge_events(archive, releases):
    known = {event_key(event): event for event in archive}
    for event in releases:
        known.setdefault(event_key(event), event)
    return sorted(known.values(), key=lambda event: (event["date"], event["url"]))



def archive_path(name):
    return CONTENT / (name + ".json")

def load_rates():
    path = archive_path("treasury-history")
    if not path.exists():
        return {}
    saved = read_json(path)
    ensure(saved["schema"] == 1, "국채 원본의 스키마를 확인하세요.")
    rates = {date.fromisoformat(day): value for day, value in saved["rates"].items()}
    ensure(all(type(value) in (int, float) and math.isfinite(value) for value in rates.values()),
           "국채 원본에 잘못된 수치가 있습니다.")
    return rates

def refresh_sources(current):
    lower = previous_year(current.date())
    rates = load_rates()
    try:
        fresh = rate_history(lower - timedelta(days=1), current.date() - timedelta(days=1))
    except (ValueError, OSError) as error:
        if not rates:
            raise
        print(f"미 재무부 갱신 지연 · 기존 관측값 유지 · {error}", file=sys.stderr)
    else:
        for day, value in fresh.items():
            rates.setdefault(day, value)
        save_json(archive_path("treasury-history"), {
            "schema": 1, "rates": {day.isoformat(): rates[day] for day in sorted(rates)}
        })

    events = read_json(archive_path("events"))["events"]
    updates = []
    for label, endpoint in [("미 연준", FED), ("한국은행", BOK)]:
        try:
            updates.extend(read_policy_events(label, endpoint, current))
        except (ValueError, ET.ParseError, OSError) as error:
            print(f"{label} 갱신 지연 · 기존 이벤트 유지 · {error}", file=sys.stderr)
    save_json(archive_path("events"), {"schema": 1, "events": merge_events(events, updates)})

def check_links(links):
    ensure(isinstance(links, list) and bool(links), "원문 출처가 없습니다.")
    for link in links:
        url = urlsplit(link["url"])
        ensure(link["label"].strip() and url.scheme == "https" and url.hostname and not url.username,
               "원문 출처 링크 형식이 잘못됐습니다.")

def validate_researched(note):
    expected = {"date", "us_session", "kr_session", "title", "fact", "interpretation",
                "follow_up", "kind", "sources"}
    ensure(set(note) == expected and note["kind"] == "researched", "공개 해설 스키마 오류")
    day = date.fromisoformat(note["date"])
    us, kr = date.fromisoformat(note["us_session"]), date.fromisoformat(note["kr_session"])
    ensure(1 <= (day - us).days <= 7 and 0 <= (day - kr).days <= 7
           and us.weekday() < 5 and kr.weekday() < 5, "보고일 대비 시장 거래일이 잘못됐습니다.")
    ensure(all(label in note["fact"] for label in LABELS.values()), "해설에 4개 지수가 모두 필요합니다.")
    ensure({link["market"] for link in note["sources"]} == {"US", "KR"}, "미국·한국 마감 원문이 각각 필요합니다.")
    check_links(note["sources"])
    return day

def build_notes(as_of):
    editorial = {note["date"]: note for note in read_json(archive_path("notes"))["notes"]}
    reports = CONTENT / "reports"
    for path in sorted(reports.glob("*.json")):
        note = read_json(path)
        day = validate_researched(note)
        ensure(path.stem == day.isoformat() and day <= as_of, f"보고일과 파일 이름 또는 오늘 날짜 불일치 · {path.name}")
        editorial[note["date"]] = note
    return {"schema": 1, "as_of": as_of.isoformat(),
            "notes": [editorial[day] for day in sorted(editorial)]}

def make_public_bundle(today):
    lower = previous_year(today)
    observations = []
    for day, value in sorted(load_rates().items()):
        local_day = day + timedelta(days=1)
        if lower <= local_day <= today:
            observations.append({
                "date": local_day.isoformat(), "treasury": day.isoformat(),
                "us": None, "sp": None, "nasdaq": None, "kospi": None, "kosdaq": None, "yield10": value,
            })
    events = [
        event for event in read_json(archive_path("events"))["events"]
        if lower.isoformat() <= event["date"] <= today.isoformat()
    ]
    return ({
        "schema": 1, "as_of": today.isoformat(), "from_date": lower.isoformat(),
        "provider": "treasury", "sources": SOURCES, "observations": observations,
    }, {"schema": 1, "events": events}, build_notes(today))

def validate_public_bundle(market, events, notes):
    ensure(all(item["schema"] == 1 for item in (market, events, notes)), "지원하지 않는 데이터 스키마")
    ensure(market["provider"] == "treasury", "공개 차트 데이터는 미 재무부 시계열만 사용합니다.")
    rows = market["observations"]
    days = [date.fromisoformat(row["date"]) for row in rows]
    as_of, lower = date.fromisoformat(market["as_of"]), date.fromisoformat(market["from_date"])
    ensure(225 <= len(days) <= 270 and lower == previous_year(as_of)
           and days == sorted(set(days)) and lower <= days[0] and days[-1] <= as_of,
           "직전 1년 금리 차트의 관측값 또는 날짜 범위를 확인하세요.")
    for day, row in zip(days, rows, strict=True):
        ensure(all(row[key] is None for key in (*LABELS, "us")), "공개 JSON에 주가지수 시계열이 섞였습니다.")
        ensure((day - date.fromisoformat(row["treasury"])).days == 1 and math.isfinite(row["yield10"]),
               f"금리 관측일 또는 수치 오류 · {day}")
    check_links(market["sources"])
    note_dates = [note["date"] for note in notes["notes"]]
    ensure(notes["as_of"] == market["as_of"] and note_dates == sorted(set(note_dates))
           and bool(note_dates) and note_dates[-1] <= market["as_of"], "해설 자료 또는 날짜 오류")
    for note in notes["notes"]:
        if note["kind"] == "researched":
            validate_researched(note)
        else:
            check_links(note["sources"])
    ids = [event_key(event) for event in events["events"]]
    ensure(len(ids) == len(set(ids)), "중복 이벤트")
    for event in events["events"]:
        ensure(lower <= date.fromisoformat(event["date"]) <= as_of, "이벤트 날짜 범위 오류")
        check_links([{"label": event["source"], "url": event["url"]}])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--validate", action="store_true", help="validate the assembled public JSON bundle")
    modes.add_argument("--refresh", action="store_true", help="fill gaps from the official Treasury and policy sources, then build")
    args = parser.parse_args()
    try:
        current = datetime.now(SEOUL)
        if args.validate:
            market, events, notes = (read_json(DATA / (name + ".json")) for name in ("market", "events", "notes"))
            validate_public_bundle(market, events, notes)
        else:
            if args.refresh:
                refresh_sources(current)
            market, events, notes = make_public_bundle(current.date())
            validate_public_bundle(market, events, notes)
            for name, value in zip(("market", "events", "notes"), (market, events, notes), strict=True):
                save_json(DATA / (name + ".json"), value)
        print(f'{market["as_of"]}: {len(market["observations"])} Treasury observations, '
              f'{len(events["events"])} events, {len(notes["notes"])} reports')
    except (ValueError, TypeError, AttributeError, KeyError, OSError, ET.ParseError) as error:
        print(f"Trend Decoder: {error}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
