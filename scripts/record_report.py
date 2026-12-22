"""Save verified market reporting and append only missing private chart values."""
import argparse
from bisect import bisect_left
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import re
import sys

from refresh import (
    CONTENT, LABELS, ROOT, SEOUL, build_notes, ensure, load_rates, previous_year,
    read_json, save_json, validate_researched,
)

PRIVATE = ROOT / "private"
PRIVATE_MARKET = PRIVATE / "market.json"
SITE = ROOT / "site"

def public_note(record):
    closes = record["closes"]
    ensure(set(closes) == set(LABELS), "S&P 500·나스닥 종합·코스피·코스닥의 종가가 필요합니다.")
    for value in closes.values():
        ensure(type(value) in (int, float) and math.isfinite(value) and value > 0, "종가는 양의 숫자여야 합니다.")
    us = record["us_session"]
    kr = record["kr_session"]
    fact = (f"미국 {us} 정규장 종가는 S&P 500 {closes['sp']:,.2f}, 나스닥 종합 {closes['nasdaq']:,.2f}였습니다. "
            f"한국 {kr} 정규장 종가는 코스피 {closes['kospi']:,.2f}, 코스닥 {closes['kosdaq']:,.2f}였습니다.")
    note = {key: record[key] for key in ("date", "us_session", "kr_session", "title", "interpretation", "follow_up", "sources")}
    note.update(fact=fact, kind="researched")
    ensure(all(isinstance(note[key], str) and note[key].strip() for key in ("title", "interpretation", "follow_up")),
           "제목·해석·다음 확인 문장이 필요합니다.")
    return note

def merge_private(record, market, rates):
    rows = {row["date"]: row for row in market["observations"]}
    session = record["kr_session"]
    stale_kr = session != record["date"]
    if not stale_kr:
        row = rows.setdefault(session, {
            "date": session, "us": record["us_session"], "sp": None, "nasdaq": None,
            "kospi": None, "kosdaq": None, "treasury": None, "yield10": None,
        })
        ensure(row["us"] in (None, record["us_session"]), f"{session}: 기존 미국 관측일과 충돌합니다.")
        row["us"] = record["us_session"]
        for key, value in record["closes"].items():
            if row[key] is None:
                row[key] = value
            else:
                ensure(round(row[key], 2) == round(value, 2), f"{session}: {LABELS[key]} 기존 종가와 충돌합니다.")
    rate_days = sorted(rates)
    for row in rows.values():
        if row["yield10"] is not None:
            continue
        day = date.fromisoformat(row["date"])
        index = bisect_left(rate_days, day) - 1
        if index >= 0 and (day - rate_days[index]).days <= 7:
            observed = rate_days[index]
            row["treasury"] = observed.isoformat()
            row["yield10"] = rates[observed]
    market["observations"] = [rows[key] for key in sorted(rows)]
    market["as_of"] = max(market["as_of"], record["date"])
    market["from_date"] = previous_year(date.fromisoformat(market["as_of"])).isoformat()
    return market

def inline_json(name, dataset):
    safe = json.dumps(dataset, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return f'<script type="application/json" id="inline-{name}">{safe}</script>'

def render_private(market):
    today = date.fromisoformat(market["as_of"])
    window = {**market, "observations": [
        row for row in market["observations"] if market["from_date"] <= row["date"] <= market["as_of"]
    ]}
    events = read_json(CONTENT / "events.json")
    notes = build_notes(today)
    document = (SITE / "index.html").read_text(encoding="utf-8")
    styles = (SITE / "assets" / "dashboard.css").read_text(encoding="utf-8")
    library = (SITE / "assets" / "echarts.min.js").read_text(encoding="utf-8")
    app = (SITE / "assets" / "dashboard.js").read_text(encoding="utf-8")
    license_text = (SITE / "assets" / "echarts-LICENSE.txt").read_text(encoding="utf-8")
    ensure(not re.search(r"</script", library + app, re.I) and "-->" not in license_text,
           "HTML에 내장할 자산 형식이 바뀌었습니다.")
    document = document.replace('<link rel="stylesheet" href="assets/dashboard.css">', "<style>\n" + styles + "\n</style>")
    document = document.replace('<script src="assets/echarts.min.js" defer></script>', "")
    document = document.replace('<script src="assets/dashboard.js" defer></script>', "")
    data_nodes = "\n".join(inline_json(key, value) for key, value in (
        ("market", window), ("events", events), ("notes", notes),
    ))
    before, closing, rest = document.rpartition("</body>")
    document = before + data_nodes + "\n<!--\n" + license_text + "\n-->\n<script>\n" + library + "\n</script>\n<script>\n" + app + "\n</script>\n" + closing + rest
    (PRIVATE / "trend-decoder-full.html").write_text(document, encoding="utf-8", newline="\n")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="path to verified research JSON")
    args = parser.parse_args()
    try:
        record = read_json(args.input)
        note = public_note(record)
        day = validate_researched(note)
        ensure(day <= datetime.now(SEOUL).date(), "미래 날짜의 보고서는 저장할 수 없습니다.")
        path = CONTENT / "reports" / (day.isoformat() + ".json")
        if path.exists():
            ensure(read_json(path) == note, f"{day}: 이미 등록된 공개 해설이 있습니다.")
        local = merge_private(record, read_json(PRIVATE_MARKET), load_rates()) if PRIVATE_MARKET.exists() else None
        save_json(path, note)
        if local is not None:
            save_json(PRIVATE_MARKET, local)
            render_private(local)
        print(f"{path.relative_to(ROOT)} · " + ("로컬 차트 갱신" if local is not None else "로컬 차트 원본 없음"))
    except (ValueError, TypeError, AttributeError, KeyError, OSError) as error:
        print(f"Trend Decoder: {error}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
