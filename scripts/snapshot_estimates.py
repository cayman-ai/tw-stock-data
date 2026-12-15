"""料敵機先預估值存檔（只讀 stocks.json，不重算、不改任何預估邏輯）

每次執行（依台北日期 T）：
1. 把當下 data/site/stocks.json 的預估值存成 data/snapshots/daily/T.csv（同一天重跑會覆蓋成當天最後狀態）。
2. 刪掉 7 天前的每日備份（保留 T 與前 6 天）。
3. 節點日：12/31，以及 1、4、7、10 月「10 日起第一個上班日」（月營收申報期限，10 日遇假日順延；
   上班日依證交所公布的休市日期，存在 data/snapshots/calendar/，週末與休市日不算上班日）。
   節點日 D 過了之後，第一次執行就把
   「D 當天最後一份每日備份」定格成 data/snapshots/estimates/D.csv，寫入後永不覆蓋。
   D 當天沒有任何備份（排程沒跑到）時，改用 D 之前最近一份（只要不早於 D−3）；仍沒有就報錯。
   節點日當天只寫每日備份，隔天才定格，確保用到 D 當天最後的資料。

手動補救：python scripts/snapshot_estimates.py --promote 2027-01-08 --as-node 2027-01-11
"""
import argparse
import csv
import io
import json
import shutil
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TPE = timezone(timedelta(hours=8))
REVENUE_MONTHS = {1, 4, 7, 10}
HOLIDAY_URL = "https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?date={y}0101&response=json"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X) tw-stock-data/1.0 (+https://github.com/cayman-ai/tw-stock-data)"}
KEEP_DAYS = 7
MAX_FALLBACK_DAYS = 3
MIN_STOCKS = 1500
MIN_FORECAST_SHARE = 0.85
STALE_DAYS = 7

QUARTER_FIELDS = ("period", "revenue", "margin", "margin_quarter", "eps",
                  "parent_net_income", "prior_equity", "roe")

COLS = ["snapshot_date", "as_of", "src_revenue", "src_quarterly", "src_price", "target_year",
        "code", "name", "market", "industry", "price",
        "eps_forecast", "eps_low", "eps_high", "range_pct", "eps_last_year", "eps_ttm",
        "published_eps_sum", "published", "estimated", "latest_quarter", "months_published",
        "margin_ttm", "seasonal_factor", "revenue_basis_ratio", "shares_thousand",
        "est_parent_net_income", "begin_equity", "est_roe_full_year",
        "roe_ttm", "external_roe", "div_cash", "div_stock", "cash_ratio", "stock_ratio",
        "low_confidence", "excluded_industry", "note"] + ["q_" + field for field in QUARTER_FIELDS]
INDEX_COLS = ["node_date", "source_date", "as_of", "src_revenue", "src_quarterly", "src_price",
              "target_year", "stocks", "with_forecast", "created_at"]


def to_date(v) -> date:
    """支援 2027-01-01、20270101、116/01/01（民國）。"""
    t = str(v).strip().replace("/", "-")
    if t.isdigit() and len(t) == 8:
        t = f"{t[:4]}-{t[4:6]}-{t[6:]}"
    y, m, d = (int(x) for x in t.split("-"))
    return date(y + 1911 if y < 1911 else y, m, d)


def parse_holidays(doc: dict, year: int) -> list:
    """證交所休市日期表 → 該年休市日（不含「開始／最後交易日」「僅辦理結算交割」這類照常上班的日子）。"""
    if doc.get("stat") != "ok" or not doc.get("data"):
        raise ValueError(f"證交所 {year} 年休市日期表沒有資料（stat={doc.get('stat')}）")
    fields = [str(x) for x in doc.get("fields") or []]
    di = next((i for i, f in enumerate(fields) if "日期" in f), 0)
    ni = next((i for i, f in enumerate(fields) if "名稱" in f), 1 if di == 0 else 0)
    out = []
    for row in doc["data"]:
        name, d = str(row[ni]), to_date(row[di])
        if d.year != year:
            raise ValueError(f"日期 {d} 不在 {year} 年，表格格式可能改了")
        if "交易日" in name or "結算交割" in name:
            continue
        out.append(d.isoformat())
    if len(out) < 5:
        raise ValueError(f"{year} 年休市日只有 {len(out)} 天，不合理")
    return sorted(set(out))


def load_calendar(cal_dir: Path, year: int, fetch=True):
    """回傳該年休市日集合；本機沒有就向證交所抓一次並存檔。抓不到回傳 None。"""
    p = cal_dir / f"twse-holidays-{year}.json"
    if p.exists():
        return {date.fromisoformat(x) for x in json.loads(p.read_text(encoding="utf-8"))["holidays"]}
    if not fetch:
        return None
    url = HOLIDAY_URL.format(y=year)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            hol = parse_holidays(json.loads(r.read().decode("utf-8")), year)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::抓不到證交所 {year} 年休市日期：{e}")
        return None
    cal_dir.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"year": year, "source": url, "fetched_at": datetime.now(TPE).isoformat(timespec="seconds"),
                             "holidays": hol}, ensure_ascii=False, indent=0), encoding="utf-8")
    return set(map(date.fromisoformat, hol))


def is_workday(d: date, hol: set) -> bool:
    return d.weekday() < 5 and d not in hol


def is_node(d: date, hol=None) -> bool:
    """hol＝該年休市日集合；None 表示行事曆不明，只用週末判斷。"""
    if (d.month, d.day) == (12, 31):
        return True
    if d.month not in REVENUE_MONTHS or d.day < 10:
        return False
    h = hol or set()
    first = date(d.year, d.month, 10)
    while not is_workday(first, h):
        first += timedelta(days=1)
    return d == first


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        return repr(round(v, 6)).rstrip("0").rstrip(".") if v != int(v) else str(int(v))
    return str(v)


def begin_equity(quarterly_csv: Path, year: int) -> dict:
    """前一年度第 4 季期末歸屬母公司權益（千元），供全年 ROE＝全年母公司淨利 ÷ 期初權益。"""
    out = {}
    with quarterly_csv.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["year"] == str(year - 1) and row["quarter"] == "4" and row["parent_equity"]:
                out[row["code"]] = float(row["parent_equity"])
    return out


def build_rows(doc: dict, snap: date, eq0: dict) -> list:
    src = doc.get("sources_date", {})
    rows = []
    for s in doc["stocks"]:
        e = s.get("eps") or {}
        dv = s.get("dividend") or {}
        fl = s.get("flags") or {}
        pub = e.get("published") or []
        rng = e.get("range") or [None, None]
        f, sh = e.get("forecast"), e.get("shares_thousand")
        ni = round(f * sh) if f is not None and sh else None
        b = eq0.get(s["code"])
        quarter = s.get("eps_q") or {}
        rows.append({
            "snapshot_date": snap.isoformat(), "as_of": doc.get("as_of"),
            "src_revenue": src.get("monthly_revenue"), "src_quarterly": src.get("quarterly"), "src_price": src.get("price"),
            "target_year": e.get("target_year", doc.get("target_year")),
            "code": s["code"], "name": s.get("name"), "market": s.get("market"), "industry": s.get("industry"),
            "price": s.get("price"),
            "eps_forecast": f, "eps_low": rng[0], "eps_high": rng[1], "range_pct": e.get("range_pct"),
            "eps_last_year": e.get("last_year"), "eps_ttm": e.get("ttm"),
            "published_eps_sum": round(sum(p["eps"] for p in pub), 2) if pub and all(p.get("eps") is not None for p in pub) else None,
            "published": "|".join(f"Q{p['q']}:{fmt(p['eps'])}" for p in pub),
            "estimated": "|".join(f"Q{p['q']}:{fmt(p['eps'])}" + (f"({p['actual_months']})" if p.get("actual_months") is not None else "")
                                  for p in (e.get("estimated") or [])),
            "latest_quarter": e.get("latest_quarter"), "months_published": e.get("months_published"),
            "margin_ttm": e.get("margin_ttm"), "seasonal_factor": e.get("seasonal_factor"),
            "revenue_basis_ratio": e.get("revenue_basis_ratio"), "shares_thousand": sh,
            "est_parent_net_income": ni, "begin_equity": b,
            "est_roe_full_year": round(ni / b, 4) if ni is not None and b and b > 0 else None,
            "roe_ttm": s.get("roe_ttm"), "external_roe": s.get("external_roe"),
            "div_cash": dv.get("cash"), "div_stock": dv.get("stock"),
            "cash_ratio": dv.get("cash_ratio"), "stock_ratio": dv.get("stock_ratio"),
            "low_confidence": fl.get("low_confidence"), "excluded_industry": fl.get("excluded_industry"),
            "note": e.get("note"),
            **{"q_" + field: quarter.get(field) for field in QUARTER_FIELDS},
        })
    return rows


def to_csv(rows: list) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: fmt(r[k]) for k in COLS})
    return buf.getvalue()


def check(doc: dict, rows: list):
    n = len(rows)
    nf = sum(1 for r in rows if r["eps_forecast"] is not None)
    if n < MIN_STOCKS:
        raise SystemExit(f"::error::stocks.json 只有 {n} 檔（< {MIN_STOCKS}），不存檔")
    if nf / n < MIN_FORECAST_SHARE:
        raise SystemExit(f"::error::有預估 EPS 的只有 {nf}/{n} 檔（< {MIN_FORECAST_SHARE:.0%}），不存檔")
    return n, nf


def read_meta(p: Path) -> dict:
    with p.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    r0 = rows[0]
    return {"as_of": r0["as_of"], "src_revenue": r0["src_revenue"], "src_quarterly": r0["src_quarterly"],
            "src_price": r0["src_price"], "target_year": r0["target_year"], "stocks": len(rows),
            "with_forecast": sum(1 for r in rows if r["eps_forecast"])}


def promote(out: Path, src_day: date, node: date, now: datetime) -> str:
    daily, est = out / "daily", out / "estimates"
    est.mkdir(parents=True, exist_ok=True)
    dst = est / f"{node.isoformat()}.csv"
    if dst.exists():
        return f"節點 {node} 已定格，不覆蓋"
    srcf = daily / f"{src_day.isoformat()}.csv"
    if not srcf.exists():
        raise SystemExit(f"::error::找不到每日備份 {srcf.name}")
    shutil.copyfile(srcf, dst)
    idx = est / "index.csv"
    new = not idx.exists()
    with idx.open("a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=INDEX_COLS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow({"node_date": node.isoformat(), "source_date": src_day.isoformat(),
                    "created_at": now.isoformat(timespec="seconds"), **read_meta(dst)})
    return f"節點 {node} 定格完成（來源：{src_day} 每日備份）"


def run(today: date, out: Path, site: Path, quarterly: Path, now: datetime, fetch_calendar=True):
    msgs, errors = [], []
    cal_dir = out / "calendar"
    cal = load_calendar(cal_dir, today.year, fetch_calendar)
    if cal is None:
        errors.append(f"沒有證交所 {today.year} 年休市日期，節點日暫時只用週末判斷")
    if today.month == 12 and load_calendar(cal_dir, today.year + 1, fetch_calendar) is None:
        msgs.append(f"::warning::證交所 {today.year + 1} 年休市日期還抓不到，1 月會再試")
    doc = json.loads(site.read_text(encoding="utf-8"))
    rows = build_rows(doc, today, begin_equity(quarterly, int(doc["target_year"])))
    n, nf = check(doc, rows)
    daily = out / "daily"
    daily.mkdir(parents=True, exist_ok=True)
    (daily / f"{today.isoformat()}.csv").write_text(to_csv(rows), encoding="utf-8")
    msgs.append(f"每日備份 {today}：{n} 檔，{nf} 檔有預估 EPS（資料日 {doc.get('as_of')}）")
    for p in sorted(daily.glob("*.csv")):
        try:
            d = date.fromisoformat(p.stem)
        except ValueError:
            continue
        if d <= today - timedelta(days=KEEP_DAYS):
            p.unlink()
            msgs.append(f"刪除過期備份 {p.name}")
    # 已過去（不含今天）且在備份保留期內的節點日，補定格
    for back in range(1, KEEP_DAYS):
        node = today - timedelta(days=back)
        if node.year != today.year and (node.month, node.day) != (12, 31):
            continue
        if not is_node(node, cal) or (out / "estimates" / f"{node.isoformat()}.csv").exists():
            continue
        src = next((node - timedelta(days=k) for k in range(MAX_FALLBACK_DAYS + 1)
                    if (daily / f"{(node - timedelta(days=k)).isoformat()}.csv").exists()), None)
        if src is None:
            errors.append(f"節點 {node} 沒有可用的每日備份（{node} 前 {MAX_FALLBACK_DAYS} 天內都沒有），需人工決定")
            continue
        msgs.append(promote(out, src, node, now))
        if src != node:
            msgs.append(f"::warning::節點 {node} 當天沒有備份，改用 {src} 的備份")
    stale = (today - date.fromisoformat(doc["as_of"])).days if doc.get("as_of") else None
    if stale is None or stale > STALE_DAYS:
        errors.append(f"stocks.json 資料日 {doc.get('as_of')} 已超過 {STALE_DAYS} 天沒更新")
    return msgs, errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="台北日期 YYYY-MM-DD（預設今天）")
    ap.add_argument("--out", default=str(ROOT / "data" / "snapshots"))
    ap.add_argument("--promote", help="手動補救：把這天的每日備份定格為節點")
    ap.add_argument("--as-node", help="搭配 --promote：節點日期")
    a = ap.parse_args()
    now = datetime.now(TPE)
    out = Path(a.out)
    if a.promote:
        node = date.fromisoformat(a.as_node)
        if not is_node(node, load_calendar(out / "calendar", node.year)):
            raise SystemExit(f"::error::{node} 不是節點日")
        print(promote(out, date.fromisoformat(a.promote), node, now))
        return
    today = date.fromisoformat(a.date) if a.date else now.date()
    msgs, errors = run(today, out, ROOT / "data" / "site" / "stocks.json", ROOT / "data" / "history" / "quarterly.csv", now)
    print("\n".join(msgs))
    for e in errors:
        print(f"::error::{e}")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
