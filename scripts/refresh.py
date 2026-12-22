
"""Build the three public datasets from provider closes and official releases."""
import argparse
import calendar
import csv
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import io
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "site" / "data"
CONTENT = ROOT / "content"
SEOUL = timezone(timedelta(hours=9))
EOD = "https://eodhd.com/api/"
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
FED = "https://www.federalreserve.gov/feeds/press_monetary.xml"
BOK = "https://www.bok.or.kr/portal/bbs/P0000559/news.rss?menuNo=200690"
PRICES = ("sp", "nasdaq", "kospi", "kosdaq")
KEYS = (*PRICES, "yield10")
LABELS = dict(zip(PRICES, ("S&P 500", "나스닥 종합", "코스피", "코스닥"), strict=True))
SOURCES = [
    {"label": "주가지수 · EODHD", "url": "https://eodhd.com/financial-apis/api-for-historical-data-and-volumes"},
    {"label": "미 10년물 · 미 재무부", "url": TREASURY + "TextView?type=daily_treasury_yield_curve"},
]
SYMBOL_ALIASES = {
    "sp": {"GSPC", "SPX", "SP500", "SANDP500", "SANDP500INDEX", "SP500INDEX"},
    "nasdaq": {"IXIC", "NASDAQ", "NASDAQCOMPOSITE", "NASDAQCOMPOSITEINDEX"},
    "kospi": {"KS11", "KOSPI", "KOSPICOMPOSITE", "KOSPICOMPOSITEINDEX", "KOREACOMPOSITESTOCKPRICEINDEX"},
    "kosdaq": {"KQ11", "KOSDAQ", "KOSDAQCOMPOSITE", "KOSDAQCOMPOSITEINDEX"},
}
SYMBOL_ENV = {key: "EODHD_" + key.upper() for key in PRICES}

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

def index_name(text):
    return re.sub(r"[^A-Z0-9]", "", str(text).upper().replace("&", "AND"))

def resolve_symbols(token):
    configured = {key: os.environ.get(SYMBOL_ENV[key], "").strip().upper() for key in PRICES}
    if any(not symbol for symbol in configured.values()):
        query = urlencode({"api_token": token, "fmt": "json"})
        catalog = json.loads(download("EODHD 지수 종목 목록", EOD + "exchange-symbol-list/INDX?" + query))
        ensure(isinstance(catalog, list), "EODHD 지수 목록에 접근할 수 없습니다.")
        for key, symbol in configured.items():
            if symbol:
                continue
            candidates = {
                entry["Code"].upper() for entry in catalog
                if isinstance(entry, dict) and isinstance(entry.get("Code"), str)
                and {index_name(entry["Code"]), index_name(entry.get("Name"))} & SYMBOL_ALIASES[key]
            }
            ensure(len(candidates) == 1,
                   f"{LABELS[key]} 공급자 심볼을 확정할 수 없습니다. 저장소 변수 {SYMBOL_ENV[key]}에 정확한 지수 심볼을 지정하세요.")
            configured[key] = next(iter(candidates)) + ".INDX"
    ensure(all(re.fullmatch(r"[A-Z0-9^_.-]{1,32}", code) for code in configured.values()),
           "EODHD 심볼 형식이 잘못되었습니다.")
    ensure(len(set(configured.values())) == len(PRICES), "서로 다른 지표에 같은 EODHD 심볼을 지정할 수 없습니다.")
    return configured

def price_history(key, symbol, token, start, end):
    query = urlencode({"api_token": token, "fmt": "json", "from": start, "to": end, "period": "d"})
    data = json.loads(download(LABELS[key], EOD + "eod/" + quote(symbol, safe="") + "?" + query))
    ensure(isinstance(data, list), f"{LABELS[key]}: 일별 종가 응답이 없습니다.")
    closes = {}
    for row in data:
        day, close = date.fromisoformat(row["date"]), float(row["close"])
        ensure(start <= day <= end and day not in closes and math.isfinite(close) and close > 0,
               f"{LABELS[key]}: 잘못되거나 중복된 일별 시세")
        closes[day] = round(close, 2)
    ensure(len(closes) >= 225, f"{LABELS[key]}: 1년 분량의 일별 종가가 부족합니다.")
    return closes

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

def market_snapshots(prices, rates, cutoff):
    domestic, american = set(prices["kospi"]), set(prices["sp"])
    ensure(domestic == set(prices["kosdaq"]), "코스피·코스닥 거래일이 일치하지 않습니다.")
    ensure(american == set(prices["nasdaq"]), "미국 두 지수의 거래일이 일치하지 않습니다.")
    recent = max(domestic)
    ensure(0 <= (cutoff - recent).days <= 6, "한국 지수 최신 거래일이 갱신되지 않았습니다.")
    lower = previous_year(recent)
    us_days, rate_days = sorted(american), sorted(rates)
    output = []
    for day in sorted(day for day in domestic if lower <= day <= recent):
        us_index = bisect_left(us_days, day) - 1
        rate_index = bisect_left(rate_days, day) - 1
        ensure(min(us_index, rate_index) >= 0, f"{day}: 직전 미국 자료를 찾을 수 없습니다.")
        us, treasury = us_days[us_index], rate_days[rate_index]
        ensure(max((day - us).days, (day - treasury).days) <= 7, f"{day}: 미국 가격이나 금리 자료가 오래됐습니다.")
        output.append({
            "date": day.isoformat(), "us": us.isoformat(), "treasury": treasury.isoformat(),
            "sp": prices["sp"][us], "nasdaq": prices["nasdaq"][us],
            "kospi": prices["kospi"][day], "kosdaq": prices["kosdaq"][day], "yield10": rates[treasury],
        })
    return {
        "schema": 1, "from_date": lower.isoformat(), "as_of": recent.isoformat(),
        "provider": "eodhd-us-treasury", "sources": SOURCES, "observations": output,
    }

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

def build_notes(market, curated):
    curated_by_date = {entry["date"]: entry for entry in curated}
    notes = []
    prior = None
    for row in market["observations"]:
        day = row["date"]
        if day in curated_by_date:
            notes.append(curated_by_date[day])
        elif prior is None:
            closes = ", ".join(f"{label} {row[key]:,.2f}" for key, label in LABELS.items())
            notes.append({
                "date": day, "title": "비교 기간의 첫 거래일",
                "fact": f"{closes}입니다. 미 10년물은 {row['yield10']:.2f}%입니다.",
                "interpretation": "이 거래일의 값은 표시 기간 안에서 확인할 수 있는 첫 서울 스냅샷입니다.",
                "follow_up": "다음 거래일 값을 확인해 지수별 방향과 금리 변화를 비교합니다.",
                "kind": "generated", "sources": market["sources"],
            })
        else:
            closes = []
            comparisons = {}
            for key, label in LABELS.items():
                same_us_close = key in ("sp", "nasdaq") and row["us"] == prior["us"]
                change = (row[key] / prior[key] - 1) * 100
                closes.append(f"{label} {row[key]:,.2f}" + (" (직전 미국 종가 유지)" if same_us_close else f" ({change:+.2f}%)"))
                if not same_us_close:
                    comparisons[key] = change
            moves = round((row["yield10"] - prior["yield10"]) * 100)
            same_treasury = row["treasury"] == prior["treasury"]
            yield_label = "직전 미국 관측 유지" if same_treasury else f"{moves:+d}bp"
            fact = "직전 서울 스냅샷 대비 " + ", ".join(closes) + f"입니다. 미 10년물은 {row['yield10']:.2f}% ({yield_label})입니다."
            highs = [key for key, value in comparisons.items() if value > 0.005]
            lows = [key for key, value in comparisons.items() if value < -0.005]
            if highs and lows:
                title = "주요 지수 방향 엇갈림"
                strongest = max(highs, key=comparisons.get)
                weakest = min(lows, key=comparisons.get)
                interpretation = f"비교 가능한 지수 중 {LABELS[strongest]}의 상승폭과 {LABELS[weakest]}의 하락폭이 가장 컸습니다."
            elif highs:
                title = "상승한 지수가 우세한 거래일"
                interpretation = "직전 스냅샷에서 종가가 바뀐 지수 중 상승 방향이 우세했습니다."
            elif lows:
                title = "하락한 지수가 우세한 거래일"
                interpretation = "직전 스냅샷에서 종가가 바뀐 지수 중 하락 방향이 우세했습니다."
            else:
                title = "주요 지수 변화 제한"
                interpretation = "비교 가능한 지수들의 변화폭이 ±0.005% 이내였습니다."
            follow_up = "다음 완료 거래일에 주요 지수의 방향과 미 10년물 금리 변화가 이어지는지 비교합니다."
            notes.append({"date": day, "title": title, "fact": fact, "interpretation": interpretation,
                          "follow_up": follow_up, "kind": "generated", "sources": market["sources"]})
        prior = row
    return {"schema": 1, "as_of": market["as_of"], "notes": notes}

def check_links(links):
    ensure(isinstance(links, list) and bool(links), "출처 링크가 없습니다.")
    for link in links:
        url = urlsplit(link["url"])
        ensure(link["label"] and url.scheme == "https" and url.hostname, "출처 링크 형식이 잘못됐습니다.")

def validate(market, events, notes):
    ensure(all(item["schema"] == 1 for item in (market, events, notes)), "지원하지 않는 데이터 스키마")
    rows = market["observations"]
    ensure(225 <= len(rows) <= 270, "1년 거래일 수가 비정상입니다.")
    days = [date.fromisoformat(row["date"]) for row in rows]
    as_of = date.fromisoformat(market["as_of"])
    lower = date.fromisoformat(market["from_date"])
    ensure(days == sorted(set(days)) and as_of == days[-1] and lower == previous_year(as_of)
           and 0 <= (days[0] - lower).days <= 7 and all(day.weekday() < 5 for day in days),
           "시장 날짜 범위나 거래일 순서가 잘못됐습니다.")
    for row, day in zip(rows, days, strict=True):
        for stamp in ("us", "treasury"):
            delta = (day - date.fromisoformat(row[stamp])).days
            ensure(1 <= delta <= 7, f"{day}: 미국 현지 가격·금리 날짜 오류")
        ensure(all(type(row[key]) in (float, int) and math.isfinite(row[key]) for key in KEYS)
               and all(row[key] > 0 for key in PRICES), f"{day}: 잘못된 시세")
    check_links(market["sources"])
    included = {day.isoformat() for day in days}
    note_dates = [entry["date"] for entry in notes["notes"]]
    ensure(notes["as_of"] == market["as_of"] and note_dates == sorted(included),
           "해설과 시세 날짜가 일치하지 않습니다.")
    for note in notes["notes"]:
        ensure(note["kind"] in {"curated", "generated"} and all(note[key].strip() for key in
               ("title", "fact", "interpretation", "follow_up")), "거래일 해설이 비어 있습니다.")
        check_links(note["sources"])
    seen = set()
    for event in events["events"]:
        day = date.fromisoformat(event["date"])
        key = event_key(event)
        ensure(lower <= day <= as_of and key not in seen and event["title"].strip()
               and event["description"].strip(), "중복되거나 범위를 벗어난 이벤트")
        check_links([{"label": event["source"], "url": event["url"]}])
        seen.add(key)

def refresh(token):
    current = datetime.now(SEOUL)
    cutoff = current.date() - timedelta(days=current.hour < 17)
    start = previous_year(cutoff) - timedelta(days=14)
    symbols = resolve_symbols(token)
    with ThreadPoolExecutor(max_workers=7) as pool:
        price_jobs = {key: pool.submit(price_history, key, symbol, token, start, cutoff) for key, symbol in symbols.items()}
        rate_job = pool.submit(rate_history, start, cutoff - timedelta(days=1))
        feed_jobs = [pool.submit(read_policy_events, name, endpoint, current)
                     for name, endpoint in [("미 연준", FED), ("한국은행", BOK)]]
        market = market_snapshots({key: job.result() for key, job in price_jobs.items()}, rate_job.result(), cutoff)
        archived = read_json(CONTENT / "events.json")
        releases = [event for job in feed_jobs for event in job.result()]
    merged = merge_events(archived["events"], releases)
    events = {"schema": 1, "events": [item for item in merged if market["from_date"] <= item["date"] <= market["as_of"]]}
    notes = build_notes(market, read_json(CONTENT / "notes.json")["notes"])
    validate(market, events, notes)
    for name, value in [("market", market), ("events", events), ("notes", notes)]:
        save_json(DATA / (name + ".json"), value)
    save_json(CONTENT / "events.json", {"schema": 1, "events": merged})
    return market, events, notes

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--validate", action="store_true", help="validate the local deployed JSON bundle")
    modes.add_argument("--preview", action="store_true", help="build daily notes from the existing local market sample")
    args = parser.parse_args()
    try:
        if args.validate or args.preview:
            market = read_json(DATA / "market.json")
            events = read_json(DATA / "events.json")
            if args.preview:
                notes = build_notes(market, read_json(CONTENT / "notes.json")["notes"])
                validate(market, events, notes)
                save_json(DATA / "notes.json", notes)
            else:
                notes = read_json(DATA / "notes.json")
                validate(market, events, notes)
        else:
            token = os.environ.get("EODHD_API_TOKEN", "").strip()
            ensure(bool(token), "GitHub Actions Secret EODHD_API_TOKEN을 추가해야 시세를 갱신할 수 있습니다.")
            market, events, notes = refresh(token)
        print(f'{market["as_of"]}: {len(market["observations"])} observations, {len(events["events"])} events, {len(notes["notes"])} daily notes')
    except (ValueError, TypeError, AttributeError, KeyError, OSError, ET.ParseError) as error:
        print(f"Trend Decoder: {error}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
