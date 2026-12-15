"""單季預估與存檔欄位的離線測試。"""
import csv
import io
import math
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_site import add_quarter_estimate, quarter_estimate
from snapshot_estimates import QUARTER_FIELDS, build_rows, to_csv


def main():
    qd = {(2026, 2): {"eps": 1, "revenue": 1000, "parent_net_income": 200, "parent_equity": 800}}
    months = {(2026, month): 200 for month in (7, 8, 9)}
    eps = {"shares_thousand": 40, "revenue_basis_ratio": 0.8}
    mid = {key: value for key, value in months.items() if key != (2026, 9)}
    est, mid_note = quarter_estimate(qd, mid, eps)
    assert est is None and "9 月營收" in mid_note
    assert quarter_estimate(qd, {**months, (2026, 9): None}, eps)[0] is None
    assert quarter_estimate(qd, {(2026, 8): 200}, eps) == (None, "缺 7 月、9 月營收")

    est, note = quarter_estimate(qd, months, eps)
    assert note is None and est == {
        "period": "2026Q3", "revenue": 480, "months": 3, "margin": 0.2, "margin_quarter": "2026Q2",
        "parent_net_income": 96, "eps": 2.4, "prior_equity": 800, "roe": 0.12, "note": None,
    }
    assert quarter_estimate({**qd, (2026, 3): {"parent_equity": 900}}, months, eps)[0] == est
    assert quarter_estimate({**qd, (2026, 3): {"eps": 2}}, months, eps)[0] is None
    assert quarter_estimate({**qd, (2026, 3): {"revenue": 1000}}, months, eps)[0] is None
    assert quarter_estimate({}, months, eps)[0] is None

    new_year = {(2027, month): 200 for month in range(1, 4)}
    est_new, _ = quarter_estimate({(2026, 4): qd[(2026, 2)]}, new_year, eps)
    assert est_new["period"] == "2027Q1" and est_new["margin_quarter"] == "2026Q4"

    for revenue in (None, 0, -100):
        invalid_qd = {(2026, 2): {"eps": 1, "revenue": revenue, "parent_net_income": 200, "parent_equity": -1}}
        missing, reason = quarter_estimate(invalid_qd, months, eps)
        assert missing is None and "前季財報營收" in reason
    for shares in (None, 0, -3, math.inf):
        invalid, reason = quarter_estimate(qd, months, {**eps, "shares_thousand": shares})
        assert invalid is None and "股數" in reason
    invalid, reason = quarter_estimate(qd, months, {**eps, "revenue_basis_ratio": 0})
    assert invalid is None and "換算比例" in reason
    invalid, reason = quarter_estimate(qd, {**months, (2026, 9): -1}, eps)
    assert invalid is None and "9 月營收為負值" == reason
    for equity in (None, 0, -1):
        no_equity, note = quarter_estimate({(2026, 2): {**qd[(2026, 2)], "parent_equity": equity}}, months, eps)
        assert note is None and no_equity["eps"] == 2.4 and no_equity["roe"] is None
        assert "權益" in no_equity["note"]
    loss, _ = quarter_estimate({(2026, 2): {**qd[(2026, 2)], "parent_net_income": -200}}, months, eps)
    assert math.isclose(loss["eps"], -2.4) and math.isclose(loss["roe"], -0.12)

    no_estimate = {"code": "2330", "eps": eps}
    add_quarter_estimate(no_estimate, qd, mid)
    assert no_estimate["eps_q"] is None and no_estimate["eps_q_note"] == mid_note
    # 4804 的 2026Q1 財報營收為 0，下一季有三個月營收仍無法計算 EPS。
    root = Path(__file__).resolve().parents[1]
    with (root / "data/history/quarterly.csv").open(encoding="utf-8", newline="") as stream:
        row4804 = next(row for row in csv.DictReader(stream)
                       if (row["code"], row["year"], row["quarter"]) == ("4804", "2026", "1"))
    with (root / "data/history/monthly_revenue.csv").open(encoding="utf-8", newline="") as stream:
        months4804 = {(2026, int(row["month"])): float(row["revenue"]) for row in csv.DictReader(stream)
                      if row["code"] == "4804" and row["year"] == "2026" and row["month"] in {"4", "5", "6"}}
    fields = ("eps", "revenue", "parent_net_income", "parent_equity")
    qd4804 = {(2026, 1): {field: float(row4804[field]) for field in fields}}
    no_eps = {"code": "4804", "eps": eps}
    add_quarter_estimate(no_eps, qd4804, months4804)
    assert no_eps["eps_q"] is None and "前季財報營收" in no_eps["eps_q_note"]
    rows = build_rows({"stocks": [no_estimate, no_eps, {"code": "2603", "eps": eps, "eps_q": est}]},
                      date(2026, 10, 12), {})
    reader = csv.DictReader(io.StringIO(to_csv(rows)))
    suffix = ["q_" + key for key in QUARTER_FIELDS]
    assert reader.fieldnames[-len(suffix):] == suffix
    empty, invalid, filled = reader
    assert all(row[field] == "" for row in (empty, invalid) for field in suffix)
    assert filled["q_period"] == "2026Q3" and filled["q_eps"] == "2.4" and filled["q_roe"] == "0.12"
    print("單季預估與存檔測試全部通過")


if __name__ == "__main__":
    main()
