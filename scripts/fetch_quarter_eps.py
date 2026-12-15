"""逐家抓公開資訊觀測站綜合損益表（ajax_t164sb04）的官方單季基本每股盈餘。可中斷續跑：已抓到的查詢不重抓。

每次查詢的頁面同時有「本年該季」與「去年同季」兩個單季欄。查最新財報年度的第 1～3 季（已公布者），
第 4 季沒有單季欄，實際值仍由 build_accuracy.py 以全年減第 3 季累計。
金融業（產業代號 17）不列入預估誤差統計，略過。
用法：python scripts/fetch_quarter_eps.py --minutes 290   # 跑到時間上限就存檔結束，下次接著抓
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pandas as pd  # noqa: E402

from twdata import xbrl  # noqa: E402
from twdata import common  # noqa: E402
from twdata.common import HISTORY, PARTS  # noqa: E402

OUT = PARTS / "eps_q" / "eps_q.csv"
FIELDS = ["code", "year", "quarter", "query_year", "query_quarter", "eps", "status"]
RETRY = {"查無資料", "頁面格式不符", "頁面沒有基本每股盈餘"}   # 可能是還沒公布或暫時錯誤，下次重試


def queries(latest_year: int, latest_quarter: int) -> list[tuple[int, int]]:
    """最新財報年度已公布的第 1～3 季。"""
    return [(latest_year, q) for q in range(1, min(latest_quarter, 3) + 1)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=290)
    ap.add_argument("--codes", default="", help="只抓指定代號（逗號分隔），測試用")
    ap.add_argument("--delay", type=float, default=3.0, help="每次請求最少間隔秒數")
    a = ap.parse_args()
    common.DELAY = a.delay
    t0 = time.time()
    q = pd.read_csv(HISTORY / "quarterly.csv", dtype={"code": str}, usecols=["code", "year", "quarter", "eps"]).dropna()
    y, qq = tuple(q.sort_values(["year", "quarter"]).iloc[-1][["year", "quarter"]].astype(int))
    co = pd.read_csv(HISTORY / "companies.csv", dtype={"code": str, "industry_code": str})
    codes = a.codes.split(",") if a.codes else co.loc[co["industry_code"] != "17", "code"].tolist()

    rows = []
    if OUT.exists():
        rows = pd.read_csv(OUT, dtype={"code": str, "eps": str}).to_dict("records")
    done_q = {(r["code"], int(r["query_year"]), int(r["query_quarter"])) for r in rows if r["status"] not in RETRY}
    rows = [r for r in rows if (r["code"], int(r["query_year"]), int(r["query_quarter"])) in done_q]
    todo = [(c, yy, q2) for yy, q2 in queries(y, qq) for c in codes if (c, yy, q2) not in done_q]
    print(f"查詢 {y} 年第 1～{min(qq, 3)} 季（含去年同季）；待查 {len(todo)} 次", flush=True)
    n = 0
    for code, yy, q2 in todo:
        if (time.time() - t0) / 60 > a.minutes:
            print("到達時間上限，存檔後結束，下次接著抓", flush=True)
            break
        try:
            res = xbrl.quarter_eps_query(code, yy, q2)
        except Exception as e:  # noqa: BLE001  單一公司失敗不影響其他公司，下次重試
            print(f"  ! {code} {yy}Q{q2} 失敗：{e}", flush=True)
            continue
        base = {"code": code, "query_year": yy, "query_quarter": q2}
        if isinstance(res, str):
            rows.append({**base, "year": yy, "quarter": q2, "status": res})
        else:
            rows += [{**base, "year": y3, "quarter": q3, "eps": "" if v is None else f"{v:g}", "status": "ok"}
                     for (y3, q3), v in res.items()]
        n += 1
        if n % 25 == 0:
            print(f"已查 {n} 次，{(time.time() - t0) / 60:.0f} 分鐘", flush=True)
            _save(rows)
    _save(rows)
    print(f"本次完成 {n} 次，剩 {len(todo) - n} 次", flush=True)


def _save(rows):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows({k: ("" if isinstance(v, float) and v != v else v) for k, v in r.items()} for r in rows)
    os.replace(tmp, OUT)


if __name__ == "__main__":
    main()
