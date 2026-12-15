"""以定格預估和公開資訊觀測站財報產生 data/site/accuracy.json。"""
import csv
import json
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import mean

import pandas as pd

from build_history import dedupe

DATA = Path(__file__).resolve().parents[1] / "data"
EXCLUDED_INDUSTRY_FLAG = "1"
MIN_ABS_EPS = {"annual": Decimal("0.5"), "quarter": Decimal("0.2")}
WITHIN_ERROR = Decimal("0.10")
EXTREME_ERROR = Decimal("3")
TOP_COUNT = 10
QUARTER_DEADLINES = {1: (5, 15), 2: (8, 14), 3: (11, 14)}
ANNUAL_DEADLINE = (3, 31)
ANNUAL_NODE = (12, 31)
QUARTER_ANNUAL_FACTOR = 4
MARKET_FILE = {"上市": "sii", "上櫃": "otc"}


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def number(value):
    if not value:
        return None
    amount = Decimal(value)
    return amount if amount.is_finite() else None


def report_values(row):
    return number(row["eps"]), number(row["parent_net_income"])


def cumulative_eps(path, period, current_market):
    """以 build_history 相同的市場偏好去重，再取財報累計 EPS。"""
    frames = []
    for market in sorted(MARKET_FILE.values()):
        file = path / f"{market}_{period}.csv"
        if file.is_file():
            frame = pd.read_csv(file, dtype={"code": str, "eps": str})
            frames.append(frame.assign(_market=market))
    if not frames:
        return {}
    reports = dedupe(pd.concat(frames, ignore_index=True), ["code", "year", "quarter"], "is", current_market)
    return {row.code: number(row.eps) for row in reports.itertuples(index=False) if pd.notna(row.eps)}


def official_quarter_eps(path):
    """公開資訊觀測站綜合損益表的官方單季 EPS（scripts/fetch_quarter_eps.py 逐家抓，只有第 1～3 季）。"""
    file = path.parent / "eps_q" / "eps_q.csv"
    if not file.is_file():
        return {}
    values = {}
    for row in read_csv(file):
        # 只用當年度財報本身的數字；隔年財報的「去年同季」欄可能經追溯重編，不是原始口徑
        if row.get("status") == "ok" and row.get("year") == row.get("query_year") and number(row.get("eps")) is not None:
            values[(row["code"], f"{row['year']}Q{row['quarter']}")] = number(row["eps"])
    return values


def quarter_eps(path, period, current_market, cache):
    """實際單季 EPS：第 1～3 季優先用官方單季數字；沒抓到的公司與第 4 季，以累計財報本期減前一期（Q1 直接取累計）。"""
    year, quarter = period.split("Q")
    previous = f"{year}Q{int(quarter) - 1}" if quarter != "1" else None
    for key in (period, previous) if previous else (period,):
        if key not in cache:
            cache[key] = cumulative_eps(path, key, current_market)
    if "_official" not in cache:
        cache["_official"] = official_quarter_eps(path)

    actual = cache[period]
    if previous is None:
        derived = dict(actual)
    else:
        prior_eps = cache[previous]
        derived = {code: value - prior_eps[code] for code, value in actual.items()
                   if value is not None and prior_eps.get(code) is not None}
    if quarter != "4":
        for code in actual:
            official = cache["_official"].get((code, period))
            if official is not None:
                derived[code] = official
    return derived


def annual_values(path, year):
    reports = defaultdict(dict)
    for market in MARKET_FILE.values():
        file = path / f"{market}_{year}Q4.csv"
        if file.is_file():
            for row in read_csv(file):
                reports[row["code"]][market] = report_values(row)
    return reports


def published_annual(reports, row):
    markets = reports.get(row["code"], {})
    if len(markets) == 1:
        return next(iter(markets.values()))
    return markets.get(MARKET_FILE.get(row.get("market")), (None, None))


def deadline(period):
    year = int(period[:4])
    quarter = int(period[-1]) if len(period) > 4 else 4
    if quarter == 4:
        return date(year + 1, *ANNUAL_DEADLINE).isoformat()
    return date(year, *QUARTER_DEADLINES[quarter]).isoformat()


def relative_sample(row, estimate, actual):
    return {"code": row["code"], "name": row["name"], "estimate": estimate,
            "actual": actual, "relative_error": (estimate - actual) / abs(actual)}


def average(values):
    return float(mean(values)) if values else None


def summarize(samples, excluded):
    ordinary = [row["relative_error"] for row in samples if abs(row["relative_error"]) <= EXTREME_ERROR]
    n = len(samples)
    top = sorted(samples, key=lambda row: (-abs(row["relative_error"]), row["code"]))[:TOP_COUNT]
    return {
        "n": n, "excluded": dict(excluded),
        "mean_abs_err": average([abs(error) for error in ordinary]),
        "within_10": sum(abs(row["relative_error"]) <= WITHIN_ERROR for row in samples) / n if n else None,
        "bias": average(ordinary), "extreme": n - len(ordinary),
        "top10": [{key: float(value) if isinstance(value, Decimal) else value
                   for key, value in row.items()} for row in top],
    }


def compare(entries, kind):
    quarter = kind == "quarter"
    eps_field, roe_field, equity_field = (
        ("q_eps", "q_roe", "q_prior_equity") if quarter
        else ("eps_forecast", "est_roe_full_year", "begin_equity")
    )
    eps_samples, roe_samples, pp_diffs = [], [], []
    eps_excluded = Counter(dict(industry=0, missing=0, low_actual_eps=0))
    roe_excluded = Counter(dict(outside_eps_sample=0, invalid_equity=0, missing=0, actual_zero=0))
    for row, (actual_eps, actual_net) in entries:
        estimate_eps = number(row.get(eps_field))
        if row.get("excluded_industry") == EXCLUDED_INDUSTRY_FLAG:
            eps_excluded["industry"] += 1
        elif actual_eps is None or estimate_eps is None:
            eps_excluded["missing"] += 1
        elif abs(actual_eps) < MIN_ABS_EPS[kind]:
            eps_excluded["low_actual_eps"] += 1
        else:
            eps_samples.append(relative_sample(row, estimate_eps, actual_eps))
            equity = number(row.get(equity_field))
            estimate_roe = number(row.get(roe_field))
            if equity is None or equity <= 0:
                roe_excluded["invalid_equity"] += 1
            elif actual_net is None or estimate_roe is None:
                roe_excluded["missing"] += 1
            else:
                actual_roe = actual_net / equity
                pp_diffs.append(abs(estimate_roe - actual_roe) * 100 * (QUARTER_ANNUAL_FACTOR if quarter else 1))
                if actual_roe == 0:
                    roe_excluded["actual_zero"] += 1
                else:
                    roe_samples.append(relative_sample(row, estimate_roe, actual_roe))
            continue
        roe_excluded["outside_eps_sample"] += 1
    roe = summarize(roe_samples, roe_excluded)
    roe.update(mean_abs_pp=average(pp_diffs), pp_n=len(pp_diffs))
    return summarize(eps_samples, eps_excluded), roe


def build(data, as_of):
    doc = {"as_of": as_of.isoformat(), "periods": [], "pending": []}
    nodes_dir = data / "snapshots" / "estimates"
    nodes = sorted(nodes_dir.glob("????-??-??.csv"), reverse=True)
    if not nodes:
        return doc

    index_file = nodes_dir / "index.csv"
    index = {row["node_date"]: row for row in read_csv(index_file)} if index_file.is_file() else {}
    history = data / "history"
    parts = data / "parts" / "is"
    net_income = {(row["code"], f'{row["year"]}Q{row["quarter"]}'): number(row["parent_net_income"])
                  for row in read_csv(history / "quarterly.csv")}
    current_market = None
    annual_cache, quarterly_cache, cumulative_cache = {}, {}, {}
    for file in nodes:
        node = date.fromisoformat(file.stem)
        indexed_source = index.get(file.stem, {}).get("source_date")
        groups = defaultdict(list)
        for row in read_csv(file):
            if row.get("q_period") and number(row.get("q_eps")) is not None:
                period, code = row["q_period"], row["code"]
                if current_market is None:
                    current_market = {company["code"]: MARKET_FILE.get(company["market"], "")
                                      for company in read_csv(history / "companies.csv")}
                if period not in quarterly_cache:
                    quarterly_cache[period] = quarter_eps(parts, period, current_market, cumulative_cache)
                actual = quarterly_cache[period].get(code), net_income.get((code, period))
                groups[(period, "quarter")].append((row, actual))
            if (node.month, node.day) == ANNUAL_NODE and row.get("target_year"):
                period = row["target_year"]
                if period not in annual_cache:
                    annual_cache[period] = annual_values(parts, period)
                groups[(period, "annual")].append((row, published_annual(annual_cache[period], row)))

        for (period, kind), entries in sorted(groups.items(), reverse=True):
            item = {"id": period, "kind": kind, "node_date": file.stem,
                    "source_date": indexed_source or entries[0][0].get("snapshot_date") or None}
            if any(eps is not None or net is not None for _, (eps, net) in entries):
                item["eps"], item["roe"] = compare(entries, kind)
                doc["periods"].append(item)
            else:
                item["expected_actual_date"] = deadline(period)
                doc["pending"].append(item)
    return doc


def main():
    doc = build(DATA, date.today())
    out = DATA / "site" / "accuracy.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    print(f"accuracy.json：{len(doc['periods'])} 組可比對，{len(doc['pending'])} 組等待財報")


if __name__ == "__main__":
    main()
