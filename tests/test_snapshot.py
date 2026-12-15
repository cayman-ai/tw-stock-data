"""預估值存檔的離線測試：python tests/test_snapshot.py"""
import csv
import json
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import snapshot_estimates as se  # noqa: E402

NOW = datetime(2027, 1, 11, 9, 0, tzinfo=se.TPE)


def fake(tmp: Path, as_of="2027-01-08", n=1600, forecast=True):
    stocks = [{"code": f"{1000 + i}", "name": f"公司{i}", "market": "上市", "industry": "電子",
               "price": 50.0, "roe_ttm": 0.1, "external_roe": 0.06,
               "eps": {"target_year": 2026, "forecast": 3.0 if forecast else None, "range": [2.7, 3.3], "range_pct": 0.1,
                       "last_year": 2.5, "ttm": 2.9, "shares_thousand": 1000.0, "latest_quarter": "2026Q3",
                       "published": [{"q": 1, "eps": 0.7}, {"q": 2, "eps": 0.8}, {"q": 3, "eps": 0.75}],
                       "estimated": [{"q": 4, "eps": 0.75, "actual_months": 3}], "months_published": 12},
               "dividend": {"cash": 1.5, "stock": 0.0, "cash_ratio": 0.5, "stock_ratio": 0.0},
               "flags": {"low_confidence": False, "excluded_industry": False}} for i in range(n)]
    site = tmp / "stocks.json"
    site.write_text(json.dumps({"as_of": as_of, "target_year": 2026, "stocks": stocks,
                                "sources_date": {"monthly_revenue": "2026-12", "quarterly": "2026Q3", "price": as_of}}), encoding="utf-8")
    q = tmp / "quarterly.csv"
    q.write_text("code,year,quarter,parent_equity\n1000,2025,4,20000\n1000,2026,3,99999\n", encoding="utf-8")
    return site, q


HOL = {2026: ["2026-01-01", "2026-02-16", "2026-04-03", "2026-10-09", "2026-10-26"],
       2027: ["2027-01-01", "2027-02-05", "2027-02-08", "2027-04-05", "2027-10-11"]}


def calendar(out):
    (out / "calendar").mkdir(parents=True, exist_ok=True)
    for y, h in HOL.items():
        (out / "calendar" / f"twse-holidays-{y}.json").write_text(json.dumps({"year": y, "holidays": h}), encoding="utf-8")


def run(tmp, out, d, **kw):
    site, q = fake(tmp, **kw)
    calendar(out)
    return se.run(date.fromisoformat(d), out, site, q, NOW, fetch_calendar=False)


def test_nodes():
    h27 = set(map(date.fromisoformat, HOL[2027]))
    D = date.fromisoformat
    assert se.is_node(D("2026-12-31"), set())
    assert not se.is_node(D("2027-01-10"), h27) and se.is_node(D("2027-01-11"), h27)          # 週六 → 週一
    assert se.is_node(D("2027-04-12"), h27) and se.is_node(D("2027-07-12"), h27)
    assert not se.is_node(D("2027-10-11"), h27) and se.is_node(D("2027-10-12"), h27)          # 國慶週日 → 週一補假 → 週二
    assert se.is_node(D("2027-10-11"), None)                                                  # 沒有行事曆時只看週末
    assert se.is_node(D("2026-04-10"), set()) and not se.is_node(D("2026-04-13"), set())
    assert not se.is_node(D("2027-02-10"), h27) and not se.is_node(D("2027-01-09"), h27)
    doc = {"stat": "ok", "fields": ["名稱", "日期", "星期", "說明"], "data": [["中華民國開國紀念日", "2027-01-01", "五", "放假"], ["國曆新年開始交易日", "2027-01-04", "一", ""],
                                  ["市場無交易，僅辦理結算交割作業", "2027-02-03", "三", ""], ["春節", "2027-02-05", "五", ""],
                                  ["春節", "2027-02-08", "一", ""], ["和平紀念日", "2027-03-01", "一", ""], ["兒童節", "2027-04-05", "一", ""],
                                  ["國慶日補假", "2027-10-11", "一", ""]]}
    assert se.parse_holidays(doc, 2027) == ["2027-01-01", "2027-02-05", "2027-02-08", "2027-03-01", "2027-04-05", "2027-10-11"]
    doc2 = {"stat": "ok", "fields": ["日期", "名稱", "說明"],
            "data": [["116/01/01", "中華民國開國紀念日", ""], ["20270104", "國曆新年開始交易日", ""], ["2027-02-05", "春節", ""],
                     ["2027-02-08", "春節", ""], ["2027-03-01", "和平紀念日", ""], ["2027-04-05", "兒童節", ""], ["2027-10-11", "國慶日補假", ""]]}
    assert se.parse_holidays(doc2, 2027) == ["2027-01-01", "2027-02-05", "2027-02-08", "2027-03-01", "2027-04-05", "2027-10-11"]
    for bad in ({"stat": "查無資料"}, {"stat": "ok", "data": [["x", "2026-01-01", "", ""]] * 6}):
        try:
            se.parse_holidays(bad, 2027)
            raise AssertionError("應該報錯")
        except ValueError:
            pass


def rows(p):
    with p.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def main():
    test_nodes()
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        out = tmp / "snap"
        est = out / "estimates"
        # 1/10 週六不是節點；節點 1/11 當天只寫每日備份，不定格
        run(tmp, out, "2027-01-10")
        _, err = run(tmp, out, "2027-01-11")
        assert not err and (out / "daily" / "2027-01-11.csv").exists() and not est.exists()
        r = rows(out / "daily" / "2027-01-11.csv")[0]
        assert r["eps_forecast"] == "3" and r["est_parent_net_income"] == "3000" and r["begin_equity"] == "20000"
        assert r["est_roe_full_year"] == "0.15" and r["published"] == "Q1:0.7|Q2:0.8|Q3:0.75" and r["published_eps_sum"] == "2.25"
        assert r["estimated"] == "Q4:0.75(3)" and r["low_confidence"] == "0"
        # 隔天：用 1/11 的備份定格，1/10 不定格
        msgs, err = run(tmp, out, "2027-01-12", as_of="2027-01-12")
        assert not err and (est / "2027-01-11.csv").exists() and not (est / "2027-01-10.csv").exists(), msgs
        assert rows(est / "2027-01-11.csv")[0]["snapshot_date"] == "2027-01-11"
        idx = rows(est / "index.csv")
        assert len(idx) == 1 and idx[0]["source_date"] == "2027-01-11" and idx[0]["stocks"] == "1600"
        # 定格後永不覆蓋
        frozen = (est / "2027-01-11.csv").read_bytes()
        (out / "daily" / "2027-01-11.csv").write_text("x", encoding="utf-8")
        run(tmp, out, "2027-01-13")
        assert (est / "2027-01-11.csv").read_bytes() == frozen and len(rows(est / "index.csv")) == 1
        # 7 天前的每日備份會刪掉，保留 7 份
        for k in range(10, 20):
            run(tmp, out, f"2027-01-{k}")
        names = sorted(p.stem for p in (out / "daily").glob("*.csv"))
        assert names == [f"2027-01-{k}" for k in range(13, 20)], names

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        out = tmp / "snap"
        # 節點日當天排程沒跑：改用前一天的備份，並出警告
        run(tmp, out, "2026-12-30")
        msgs, err = run(tmp, out, "2027-01-01")
        assert not err and rows(out / "estimates" / "2026-12-31.csv")[0]["snapshot_date"] == "2026-12-30"
        assert any("warning" in m for m in msgs)

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        out = tmp / "snap"
        # 節點前後都沒有備份：報錯、不亂補
        _, err = run(tmp, out, "2027-04-14")
        assert err and not (out / "estimates" / "2027-04-12.csv").exists()
        # 手動補救
        print(se.promote(out, date(2027, 4, 14), date(2027, 4, 12), NOW))
        assert (out / "estimates" / "2027-04-12.csv").exists()
        # 資料太舊：照存但報錯
        _, err = run(tmp, out, "2027-04-20", as_of="2027-04-01")
        assert err and (out / "daily" / "2027-04-20.csv").exists()
        # stocks.json 異常：不存檔
        for kw in ({"n": 100}, {"forecast": False}):
            try:
                run(tmp, out, "2027-04-21", **kw)
                raise AssertionError("應該報錯")
            except SystemExit:
                pass
        assert not (out / "daily" / "2027-04-21.csv").exists()
    print("全部通過")


if __name__ == "__main__":
    main()
