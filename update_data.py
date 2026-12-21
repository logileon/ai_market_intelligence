"""Independent refresh jobs for Oil Market Intelligence."""
import csv
import json
import math
import os
import time
from datetime import date, datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

EIA = dict(DCOILBRENTEU="RBRTE", DCOILWTICO="RWTC",
           DGASUSGULF="EER_EPMRU_PF4_RGC_DPG", DGASNYH="EER_EPMRU_PF4_Y35NY_DPG",
           DHOILNYH="EER_EPD2F_PF4_Y35NY_DPG", DDFUELUSGULF="EER_EPD2DXL0_PF4_RGC_DPG")
API = "https://api.eia.gov/v2/petroleum/pri/spt/data/"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?"
NETWORK = ("HTTPError:", "ConnectionError:", "Timeout:", "ReadTimeout:",
           "ConnectTimeout:", "RetryError:", "ConnectTimeoutError:")


def download(url):
    for attempt in range(2):
        try:
            with urlopen(url, timeout=35) as response:
                raw = response.read(5000001)
                if len(raw) > 5000000:
                    raise ValueError("Oversized response")
                return raw.decode("utf-8-sig")
        except HTTPError as exc:
            if attempt or exc.code not in (500, 502, 503, 504):
                raise
        except (URLError, TimeoutError, ConnectionError):
            if attempt:
                raise
        time.sleep(3)


def prices_for(code, start, today, key):
    errors = []
    for provider in (["EIA", "FRED"] if key else ["FRED"]):
        try:
            if provider == "EIA":
                params = {"api_key": key, "frequency": "daily", "data[0]": "value",
                          "facets[series][]": EIA[code], "start": start, "end": today,
                          "length": 5000}
                data = json.loads(download(API + "?" + urlencode(params)))["response"]["data"]
                pairs = []
                for item in data:
                    unit = "$/BBL" if code.startswith("DCOIL") else "$/GAL"
                    if item["series"] != EIA[code] or item["units"].upper() != unit:
                        raise ValueError("Unexpected series or units")
                    pairs.append((item["period"], item["value"]))
                source = "https://www.eia.gov/petroleum/prices/"
            else:
                reader = csv.DictReader(download(FRED + urlencode(dict(id=code, cosd=start))).splitlines())
                if reader.fieldnames not in (["DATE", code], ["observation_date", code]):
                    raise ValueError("Unexpected CSV")
                pairs = [(r[reader.fieldnames[0]], r[code]) for r in reader]
                source = "https://fred.stlouisfed.org/series/" + code
            rows = {}
            for day, value in pairs:
                if value in ("", ".", None):
                    continue
                day = date.fromisoformat(day).isoformat()
                val = float(value)
                if not math.isfinite(val) or day in rows:
                    raise ValueError("Invalid price")
                if start <= day <= today:
                    rows[day] = (day, val, code, source)
            if not rows:
                raise ValueError("No observations")
            return list(rows.values()), errors + [provider + " through " + max(rows)]
        except (OSError, ValueError, KeyError, TypeError, csv.Error, AttributeError) as exc:
            # Never include request URLs or API keys in logs.
            errors.append(provider + " " + (str(exc.code) if isinstance(exc, HTTPError) else type(exc).__name__))
    return [], errors


def refresh_prices(c, today, history):
    with c.connect() as db:
        latest = dict(db.execute("SELECT series,max(date) FROM prices GROUP BY series"))
    def fetch(code):
        begin = today - timedelta(days=5*365)
        if not history and code in latest:
            begin = max(begin, date.fromisoformat(latest[code]) - timedelta(days=14))
        return prices_for(code, begin.isoformat(), today.isoformat(), os.getenv("EIA_API_KEY"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        for code, (rows, messages) in zip(c.SERIES, pool.map(fetch, c.SERIES)):
            if rows:
                with c.connect() as db:
                    db.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?)", rows)
            yield dict(source="FRED / EIA " + code, items=len(rows),
                       status="ok" if rows else "error", detail=" | ".join(messages))


def refresh_news(c, now):
    from market.newsapi import fetch_newsapi
    sources = json.loads((c.ROOT / "config/sources.json").read_text(encoding="utf-8"))
    feeds = [s for s in sources if s.get("enabled", True)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for name, rows, error in pool.map(lambda s: c.fetch_feed(s, now), feeds):
            yield dict(source=name, items=0 if error else c.save_news(rows),
                       status="error" if error else "ok", detail=error or f"Relevant: {len(rows)}")
    name, rows, error = fetch_newsapi(now)
    status = "error" if error else "ok" if os.getenv("NEWSAPI_KEY") else "skipped"
    yield dict(source=name, items=c.save_news(rows) if status == "ok" else 0,
               status=status, detail=error or status)


def verify_cache(db, base, expected):
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise RuntimeError("SQLite integrity check failed")
    versions = db.execute("SELECT vintage_id,raw_path,sha256 FROM steo_vintages").fetchall()
    for vid, path, digest in versions:
        if sha256((base / path).read_bytes()).hexdigest() != digest:
            raise RuntimeError("STEO checksum mismatch")
        codes = {r[0] for r in db.execute("SELECT DISTINCT series FROM steo_values WHERE vintage_id=?", (vid,))}
        if not expected <= codes:
            raise RuntimeError("Incomplete STEO cache")
    return bool(versions)


def decision(results, steo, cached):
    for row in steo:
        if row["status"] == "error" and not (cached and row["detail"].startswith(NETWORK)):
            return False
    return any(r["status"] == "ok" for r in results + steo)


def main(mode):
    from market import collect as c, steo as s
    if mode not in ("news", "prices", "history", "steo", "all"):
        raise ValueError("Unknown mode")
    s.initialize_steo()
    now = datetime.now(timezone.utc)
    results, steo = [], []
    def record(rows):
        for row in rows:
            c.log_run(now.isoformat(), **row)
            results.append(row)
    if mode in ("news", "all"):
        record(refresh_news(c, now.isoformat()))
    if mode in ("prices", "history", "all"):
        record(refresh_prices(c, now.date(), mode == "history"))
    if mode in ("steo", "all"):
        steo = s.update_steo()
    print(json.dumps(results + steo, indent=2))
    for row in results + steo:
        if row["status"] == "error" or " | " in row["detail"]:
            print("::warning::Check source " + row["source"])
    with c.connect() as db:
        cached = verify_cache(db, Path(c.DB).parent, set(s.SPECS))
    if not decision(results, steo, cached):
        raise SystemExit("No successful sources or invalid STEO data")


if __name__ == "__main__":
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else "all")
