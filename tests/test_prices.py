"""抓價來源與日期檢查的離線測試（不連網）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from twdata import sources

HEAD = "日期,證券代號,證券名稱,成交股數,成交金額,開盤價,最高價,最低價,收盤價,漲跌價差,成交筆數\n"


def twse_csv(day="1151231", second=None):
    return (HEAD + f'"{day}","0050","元大台灣50","1","1","1","1","1","99.00","0","1"\n'
            f'"{day}","1101","台泥","1,000","1","1","1","1","24.25","0","1"\n'
            f'"{second or day}","2330","台積電","1","1","1","1","1","1,500.00","0","1"\n'
            f'"{day}","1213","大飲","0","0","","","","","0","0"\n')


def responses(**kw):
    otc = kw.get("otc", "1151231")
    return {
        sources.TWSE_PRICE_URL: kw.get("twse", twse_csv()),
        sources.TPEX_PRICE_URL: json.dumps([{"Date": otc, "SecuritiesCompanyCode": "1240", "Close": "50.5"},
                                            {"Date": otc, "SecuritiesCompanyCode": "006201", "Close": "9"}]),
        sources.TWSE_PE_URL.format(d="20261231"): json.dumps(kw.get("pe", {
            "stat": "OK", "date": "20261231",
            "fields": ["證券代號", "證券名稱", "收盤價", "殖利率(%)", "股利年度", "本益比", "股價淨值比", "財報年/季"],
            "data": [["1101", "台泥", "24.25", "3.30", 114, "69.29", "0.78", "115/3"],
                     ["2330", "台積電", "1,500.00", "1.00", 114, "-", "9.00", "115/3"]]})),
        sources.TPEX_PE_URL: json.dumps([{"Date": kw.get("otc_pe", "1151231"), "SecuritiesCompanyCode": "1240",
                                          "PriceEarningRatio": "11.39", "YieldRatio": "0.95", "PriceBookRatio": "1.60"}]),
    }


def run(**kw):
    table, orig = responses(**kw), sources.fetch
    sources.fetch = lambda url, *a, **k: table[url]      # 用到沒列出的網址（例如舊 OpenAPI）會 KeyError
    try:
        return {r["code"]: r for r in sources.prices()}
    finally:
        sources.fetch = orig


def fails(text, **kw):
    try:
        run(**kw)
    except ValueError as e:
        assert text in str(e), f"錯誤訊息不含「{text}」：{e}"
        return
    raise AssertionError(f"應該報錯：{text}")


def main():
    got = run()
    assert set(got) == {"1101", "2330", "1213", "1240"}, got.keys()      # 排除 ETF
    assert {r["date"] for r in got.values()} == {"2026-12-31"}
    assert got["1101"] == dict(code="1101", date="2026-12-31", close=24.25, pe=69.29, pb=0.78, dividend_yield=3.3)
    assert got["2330"]["close"] == 1500 and got["2330"]["pe"] is None
    assert got["1213"]["close"] is None                                  # 無成交留空，不補值
    assert got["1240"] == dict(code="1240", date="2026-12-31", close=50.5, pe=11.39, pb=1.6, dividend_yield=0.95)

    fails("日期不同", twse=twse_csv("1151230"))                            # 這次的問題：上市慢一天
    fails("日期不同", otc="1151230")
    fails("只有一個資料日期", twse=twse_csv(second="1151230"))
    fails("櫃買中心本益比是 2026-12-30", otc_pe="1151230")
    fails("證交所本益比是 2026-12-30", pe={"stat": "OK", "date": "20261230", "fields": [], "data": [["1101"]]})
    fails("沒有資料", pe={"stat": "很抱歉，沒有符合條件的資料!"})
    fails("找不到", twse="<html>維護中</html>")
    fails("沒有資料", twse=HEAD)
    print("test_prices：全部通過")


if __name__ == "__main__":
    main()
