"""單季與全年預估誤差的離線測試。"""
import csv
import math
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_accuracy import build, compare, deadline, quarter_eps


def write_csv(file, rows):
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=dict.fromkeys(key for row in rows for key in row))
        writer.writeheader()
        writer.writerows(rows)


def quarter_row(code, **kwargs):
    return {"code": code, "name": code, "q_period": "2026Q3", "q_eps": "1.1", "q_roe": "0.11",
            "q_prior_equity": "100", **kwargs}


def main():
    def sample(code, eps="1", income="10", **kwargs):
        return quarter_row(code, **kwargs), (Decimal(eps) if eps is not None else None,
                                             Decimal(income) if income is not None else None)

    entries = [
        sample("1001"),                                                         # +10% 邊界
        sample("1002", eps="-1", income="-10", q_eps="-1.2", q_roe="-0.12"),     # -20%
        sample("1003", q_eps="5", q_roe="0.5"),                                  # +400% 極端值
        sample("1004", eps="0.2", income="0", q_eps="0.2", q_roe="0.01"),          # EPS 門檻邊界，ROE 實際為 0
        sample("1005", eps="-0.19"),
        sample("1006", excluded_industry="1"),
        sample("1007", eps=None),
        sample("1008", q_eps="", income=None),
        sample("1009", q_eps="1", q_prior_equity="0"),
        sample("1010", q_eps="4", q_roe="", income=None),                         # +300% 邊界
    ]
    eps, roe = compare(entries, "quarter")
    assert eps["n"] == 6 and eps["extreme"] == 1
    assert eps["excluded"] == {"industry": 1, "missing": 2, "low_actual_eps": 1}
    assert math.isclose(eps["mean_abs_err"], 0.66) and math.isclose(eps["bias"], 0.58)
    assert eps["within_10"] == 3 / 6 and eps["top10"][0]["code"] == "1003"
    assert roe["n"] == 3 and roe["extreme"] == 1 and roe["bias"] == -0.05
    assert roe["excluded"] == {"outside_eps_sample": 4, "invalid_equity": 1, "missing": 1, "actual_zero": 1}
    assert roe["pp_n"] == 4 and roe["mean_abs_pp"] == 44
    assert compare([entries[1]], "quarter")[0]["bias"] == -0.2
    quarter_deadlines = ["2026-05-15", "2026-08-14", "2026-11-14", "2027-03-31"]
    assert [deadline(f"2026Q{i}") for i in range(1, 5)] == quarter_deadlines

    with TemporaryDirectory() as temp:
        data = Path(temp)
        today = date(2026, 12, 15)
        assert build(data, today) == {"as_of": "2026-12-15", "periods": [], "pending": []}
        nodes = data / "snapshots" / "estimates"
        history = data / "history" / "quarterly.csv"
        write_csv(history, [
            {"code": "1001", "year": "2026", "quarter": "3", "eps": "9", "parent_net_income": "10", "share_factor": "0.5"},
            {"code": "1001", "year": "2026", "quarter": "4", "eps": "", "parent_net_income": ""},
        ])
        write_csv(data / "history/companies.csv", [{"code": "1001", "market": "上市"}])
        parts = data / "parts/is"
        q2 = {"code": "1001", "year": "2026", "quarter": "2", "eps": "2.75", "parent_net_income": "20"}
        q3 = {**q2, "quarter": "3", "eps": "3.75", "parent_net_income": "200"}
        write_csv(parts / "sii_2026Q1.csv", [{**q2, "quarter": "1", "eps": "1.25"}])
        write_csv(parts / "sii_2026Q2.csv", [q2])
        write_csv(parts / "sii_2026Q3.csv", [q3, {**q3, "code": "1002"}])
        write_csv(parts / "otc_2026Q3.csv", [{**q3, "eps": "8"}])
        cached = {}
        assert quarter_eps(parts, "2026Q1", {}, cached)["1001"] == Decimal("1.25")
        assert quarter_eps(parts, "2026Q3", {"1001": "sii"}, cached) == {"1001": Decimal("1")}
        assert quarter_eps(parts, "2026Q3", {"1001": "otc"}, {}) == {"1001": Decimal("5.25")}
        annual_row = {"code": "1001", "name": "甲", "market": "上市", "target_year": "2025",
                      "begin_equity": "100", "eps_forecast": "0.55", "est_roe_full_year": "0.11",
                      "snapshot_date": "2025-12-30"}
        write_csv(nodes / "2025-12-31.csv", [annual_row, {**annual_row, "code": "1002"}])
        write_csv(data / "parts/is/sii_2025Q4.csv", [
            {"code": "1001", "eps": "0.5", "parent_net_income": "10"},
            {"code": "1002", "eps": "-0.49", "parent_net_income": "-9"},
        ])
        write_csv(data / "parts/is/otc_2025Q4.csv", [{"code": "1001", "eps": "0.9", "parent_net_income": "90"}])
        write_csv(nodes / "2026-10-12.csv", [quarter_row("1001"), quarter_row("4804", q_eps="")])
        write_csv(nodes / "2026-07-10.csv", [quarter_row("4804", q_period="2026Q2", q_eps="")])
        write_csv(nodes / "2026-12-31.csv", [{**annual_row, "target_year": "2026", "snapshot_date": "2026-12-31"}])
        write_csv(nodes / "2027-01-11.csv", [quarter_row("1001", q_period="2026Q4")])
        write_csv(nodes / "index.csv", [{"node_date": "2026-10-12", "source_date": "2026-10-09"}])
        doc = build(data, today)
        quarter, annual = doc["periods"]
        assert quarter["id"] == "2026Q3" and quarter["eps"]["top10"][0]["actual"] == 1
        assert quarter["eps"]["excluded"]["missing"] == 0
        assert quarter["roe"]["top10"][0]["actual"] == 0.1
        assert quarter["node_date"] == "2026-10-12" and quarter["source_date"] == "2026-10-09"
        assert annual["kind"] == "annual" and annual["source_date"] == "2025-12-30"
        assert annual["eps"]["n"] == 1 and annual["eps"]["excluded"]["low_actual_eps"] == 1
        assert annual["eps"]["within_10"] == 1 and annual["roe"]["mean_abs_pp"] == 1
        assert {p["id"]: p["expected_actual_date"] for p in doc["pending"]} == {
            "2026Q4": "2027-03-31", "2026": "2027-03-31",
        }
    official = Path(__file__).resolve().parents[1] / "data/parts/is"
    cached = {}
    assert quarter_eps(official, "2025Q3", {"2380": "sii"}, cached)["2380"] == Decimal("-0.26")
    assert quarter_eps(official, "2025Q4", {"2380": "sii"}, cached)["2380"] == Decimal("0.25")
    print("預估誤差測試全部通過")


if __name__ == "__main__":
    main()
