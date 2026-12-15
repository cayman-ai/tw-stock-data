"""官方單季 EPS：頁面解析與統計採用的離線測試。"""
import csv
import sys
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_accuracy import quarter_eps  # noqa: E402
from fetch_quarter_eps import queries  # noqa: E402
from twdata.xbrl import parse_quarter_eps  # noqa: E402


def page(head, values):
    cells = "".join(f"<td>{v}</td><td></td>" for v in values)
    blank = "".join("<td></td><td></td>" for _ in values)
    heads = "".join(f"<th>{h}</th>" for h in head)
    return (f"<table><tr><th>會計項目</th>{heads}</tr>"
            f"<tr><td>基本每股盈餘</td>{blank}</tr><tr><td>基本每股盈餘</td>{cells}</tr>"
            f"<tr><td>稀釋每股盈餘</td>{cells}</tr></table>")


def write_csv(file, rows):
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=dict.fromkeys(k for r in rows for k in r))
        writer.writeheader()
        writer.writerows(rows)


def main():
    # 第 3 季：單季欄在前（官方 2330 115 年第 3 季 29.43、114 年第 3 季 17.44）
    q3 = page(["115年第3季", "114年第3季", "115年01月01日至115年09月30日", "114年01月01日至114年09月30日"],
              ["29.43", "17.44", "78.75", "46.75"])
    assert parse_quarter_eps(q3, 2026, 3) == {(2026, 3): 29.43, (2025, 3): 17.44}
    # 第 1 季：累計欄在前，單季欄在後
    q1 = page(["115年01月01日至115年03月31日", "115年第1季", "114年01月01日至114年03月31日", "114年第1季"],
              ["3.84", "3.84", "12.64", "12.64"])
    assert parse_quarter_eps(q1, 2026, 1) == {(2026, 1): 3.84, (2025, 1): 12.64}
    # 第 1 季只有累計欄（官方 9960 115 年第 1 季 0.53、114 年第 1 季 0.41）
    q1c = page(["115年01月01日至115年03月31日", "114年01月01日至114年03月31日"], ["0.53", "0.41"])
    assert parse_quarter_eps(q1c, 2026, 1) == {(2026, 1): 0.53, (2025, 1): 0.41}
    q3c = page(["115年01月01日至115年09月30日", "114年01月01日至114年09月30日"], ["1", "2"])
    assert parse_quarter_eps(q3c, 2026, 3) == "頁面格式不符"      # 第 3 季沒有單季欄不能用累計
    assert parse_quarter_eps(q3, 2026, 2) == "頁面格式不符"
    assert parse_quarter_eps("<table><tr><td>公司代號</td></tr></table>", 2026, 3) == "沒有單一損益表"
    assert parse_quarter_eps("查無所需資料", 2026, 3) == "查無資料"
    assert queries(2026, 3) == [(2026, 1), (2026, 2), (2026, 3)]
    assert queries(2026, 4) == [(2026, 1), (2026, 2), (2026, 3)]
    assert queries(2027, 1) == [(2027, 1)]

    with TemporaryDirectory() as tmp:
        parts = Path(tmp) / "parts" / "is"
        base = {"code": "1001", "year": "2026", "parent_net_income": "1"}
        write_csv(parts / "sii_2026Q2.csv", [{**base, "quarter": "2", "eps": "11.24"}, {**base, "code": "1002", "quarter": "2", "eps": "1"}])
        write_csv(parts / "sii_2026Q3.csv", [{**base, "quarter": "3", "eps": "18.75"}, {**base, "code": "1002", "quarter": "3", "eps": "2"}])
        write_csv(parts / "sii_2026Q4.csv", [{**base, "quarter": "4", "eps": "20"}])
        # 累計相減 18.75 − 11.24 = 7.51，官方單季 7.50；1002 沒抓到官方值，維持相減
        write_csv(parts.parent / "eps_q" / "eps_q.csv", [
            {"code": "1001", "year": "2026", "quarter": "3", "query_year": "2026", "query_quarter": "3", "eps": "7.5", "status": "ok"},
            {"code": "1001", "year": "2026", "quarter": "4", "query_year": "2026", "query_quarter": "3", "eps": "9", "status": "ok"},
            {"code": "1002", "year": "2026", "quarter": "3", "query_year": "2027", "query_quarter": "3", "eps": "5", "status": "ok"},   # 隔年重編數不用
            {"code": "1002", "year": "2026", "quarter": "3", "query_year": "2026", "query_quarter": "3", "eps": "", "status": "查無資料"},
        ])
        cache = {}
        q3v = quarter_eps(parts, "2026Q3", {}, cache)
        assert q3v == {"1001": Decimal("7.5"), "1002": Decimal("1")}
        assert quarter_eps(parts, "2026Q4", {}, cache) == {"1001": Decimal("1.25")}   # 第 4 季一律全年減第 3 季累計
    print("官方單季 EPS 測試全部通過")


if __name__ == "__main__":
    main()
