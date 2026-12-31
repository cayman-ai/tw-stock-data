# tw-stock-data 規格書（v1.1，2026-11-18 依兩輪審查修訂）

台股上市＋上櫃全市場基本面資料庫，供「冰火島・股票島」的 EPS 速查與選股篩選頁使用。個人使用，資料全部來自官方公開來源。

## 1. 範圍

- 公司：上市（TWSE）＋上櫃（TPEx）普通股。不含興櫃、ETF、特別股、存託憑證。
- 歷史長度：季報 20 季、月營收 60 個月、股利 5 個盈餘年度、股價與本益比只要最新一日（歷史本益比 36 個月為加分項，非必要）。
- 金額單位一律存「千元」，與官方彙總表一致；EPS、股利存「元」。

## 2. 資料來源（優先順序）

1. **全市場彙總表**（一次一個期間、全部公司），務必優先使用：
   - 月營收：公開資訊觀測站每月營收彙總表（上市、上櫃各一張／月）。
   - 季報：公開資訊觀測站「綜合損益表／資產負債表」彙總報表（依產業格式分表，一季數張）。
   - 現金流量（營業現金流、資本支出）：若彙總表沒有，才逐家抓 XBRL（參考 `legacy/scripts/ingest_xbrl.py`）。
   - 股利：證交所／櫃買中心 OpenAPI（見 `legacy/src/official-sources.mjs`）與公開資訊觀測站股利分派彙總。
   - 股價、本益比、股價淨值比、殖利率：證交所官網 STOCK_DAY_ALL／BWIBBU_d（不用 OpenAPI，它隔天清晨才換日）、櫃買中心對應 OpenAPI。四份資料的日期必須相同，否則報錯、不更新。
2. 逐家抓取只用在彙總表缺的欄位。
3. 實際網址與欄位以實測為準；`legacy/` 是舊專案 CT-EPS-Analytics 的程式，已驗證可用的抓法請沿用。

**禮貌抓取**：每次請求間隔 ≥ 1.5 秒、失敗退避重試 3 次、帶 User-Agent、可中斷續跑（已抓過的期間不重抓）。原始回應存 `data/raw/`（.gitignore，不上傳）。

## 3. 輸出檔（全部上傳 GitHub，除了 data/raw）

```
data/history/companies.csv        code,name,market,industry,listed_shares
data/history/monthly_revenue.csv  code,year,month,revenue
data/history/quarterly.csv        code,year,quarter,revenue,gross_profit,operating_expense,operating_income,
                                  non_operating,pretax_income,income_tax,net_income,parent_net_income,
                                  eps,parent_equity,total_liabilities,total_assets,operating_cash_flow,capex
                                  （全部為「單季」數值；累計數要自行轉單季）
data/history/dividends.csv        code,earnings_year,cash_dividend,stock_dividend
data/latest/prices.csv            code,date,close,pe,pb,dividend_yield
data/site/stocks.json             網頁讀取用成品，見第 5 節
reports/coverage.md               各資料集覆蓋率、缺漏清單
reports/validation.md             抽樣核對結果
reports/backtest.md               全市場回測結果
```

## 4. 計算方法（已由 12 檔回測選定，見 reference/backtest/）

**今年預估 EPS**（主算法「旺淡季營收＋近四季淨利率」）
- 已公布季度：直接加總實際 EPS。
- 全年營收 ＝ 今年已公布月份累計 × 旺淡季係數。旺淡季係數 ＝ 前 2～4 個完整年度「全年營收 ÷ 同期累計營收」的中位數；不足 2 年改用月平均年化。
- 剩餘營收 ＝ 全年營收 − 已公布季度的財報營收。
- 剩餘 EPS ＝ 剩餘營收 × 近四季淨利率（近四季歸屬母公司淨利 ÷ 近四季營收）÷ 股數。
- 股數 ＝ 最新一季歸屬母公司淨利 ÷ 最新一季 EPS。
- 另外計算「舊版算法」（`reference/backtest/bt.py` 的 old_method）與「近四季 EPS」供回測比較。

**近四季 ROE** ＝ 近四季歸屬母公司淨利 ÷（四季前期末權益＋最新期末權益）÷ 2

**預估股利** ＝ 預估 EPS × 近 5 年平均配發率（現金、股票分開）。某年 EPS ≤ 0 的年度不列入平均。

**外部股東權益報酬率** ＝ 預估 EPS ÷ 股價（等於預估本益比的倒數）

**自由現金流** ＝ 營業現金流 − 資本支出。輸出：近四季每股自由現金流、自由現金流殖利率、近 5 年自由現金流為正的年數。

**其他篩選欄位**：單月營收年增率、累計營收年增率、去年 EPS、EPS 成長率、毛利率、營益率、預估本益比、股價淨值比、預估現金殖利率、近 5 年平均配發率、連續配息年數、盈餘含金量（近四季營業現金流 ÷ 近四季淨利）、負債比。

**可信度**：近 8 季淨利率標準差大或營收年增率波動大者標 `low_confidence: true`。

## 5. data/site/stocks.json

```json
{
  "as_of": "2026-11-18",
  "sources_date": {"monthly_revenue": "2026-10", "quarterly": "2026Q3", "price": "2026-11-17"},
  "stocks": [
    {
      "code": "2330", "name": "台積電", "market": "上市", "industry": "半導體業",
      "flags": {"excluded_industry": false, "loss": false, "ytd_revenue_decline": false, "low_confidence": false},
      "price": 0, "pe": 0, "pb": 0,
      "eps": {"forecast": 0, "last_year": 0, "growth": 0, "published": [{"q":1,"eps":0}], "estimated": [{"q":4,"eps":0,"actual_months":1}],
              "margin_ttm": 0, "seasonal_factor": 0, "shares": 0},
      "roe_ttm": 0, "external_roe": 0,
      "dividend": {"cash": 0, "stock": 0, "cash_ratio": 0, "stock_ratio": 0, "history": [{"y":2025,"eps":0,"cash":0,"stock":0}], "yield": 0},
      "revenue": {"latest_month": "2026-10", "mom_yoy": 0, "ytd_yoy": 0},
      "fcf": {"per_share_ttm": 0, "yield": 0, "positive_years_5y": 0},
      "quality": {"gross_margin": 0, "operating_margin": 0, "cash_conversion": 0, "debt_ratio": 0, "dividend_streak": 0}
    }
  ]
}
```
- 比率一律存小數（0.123 ＝ 12.3%）。缺資料存 `null`，不可補 0。
- `excluded_industry`：產業為營建、金融保險（含銀行、證券、保險、金控）。
- `loss`：近四季 EPS ≤ 0 或今年預估 EPS ≤ 0。
- `ytd_revenue_decline`：累計營收年增率 < 0。
- 檔案目標 < 5 MB。

## 6. 每日更新

- `scripts/update_daily.py`：只抓新期間（新月營收、新季報、最新股價），重算 stocks.json。
- 之後由 Claude 設定 GitHub Actions 排程；本階段只要確保腳本可在 Linux、Python 3.11 無互動執行。

## 7. 完成標準

1. 覆蓋率：上市櫃普通股 ≥ 95% 有完整的最新四季財報與近 24 個月營收；缺漏清單寫進 reports/coverage.md。
2. 抽樣核對：2330、2454、2603、5904、6488 的季營收、EPS、權益、月營收、股利，與公開資訊觀測站逐筆一致（容差 0.5%），結果寫進 reports/validation.md。
3. 全市場回測：用 2024、2025 年、5 月底／8 月底／11 月底三個時點，比較主算法、舊版算法、近四季 EPS 的誤差中位數與平均誤差（排除營建、金融），寫進 reports/backtest.md。
4. 自動測試：計算函式有單元測試，全部通過。

## 8. v1.1 修訂（2026-11-18，依 Codex 兩輪審查）

1. **預估年度**：`target_year`＝已有月營收的最新年度。1～3 月上一年度年報未出前，繼續預估上一年度；網頁一律標示「預估 YYYY 年」，不寫「今年」。
2. **營收口徑**：月營收先用「已公布季度財報營收 ÷ 同期月營收」換算到財報口徑（`revenue_basis_ratio`），全年與各季明細用同一套換算。全年月營收估計不低於已公布月營收累計。比例超出 0.8～1.25 標為可信度低。
3. **自由現金流**：使用者 2026-11-18 決定抓精確資本支出。資本支出逐家查公開資訊觀測站現金流量表網頁（ajax_t164sb05，「取得不動產、廠房及設備」，年初至季末累計），每家 4 次查詢涵蓋近四季與近 6 年全年；與舊站 XBRL 數字逐筆一致。`fcf`＝營業現金流−資本支出；資本支出尚未抓到的公司為 null。`fcf_approx`（營業＋投資現金流）保留作參考。
4. **股利未知狀態**：資料中最新盈餘年度沒有除權息紀錄 →「尚未配發或資料未到」（null，不列入平均）；較早年度沒有紀錄 → 未配發（0）。連續配息年數從最近已確認年度往前數，輸出 `dividend_streak_through`。
5. **股數基礎**：以「累計母公司淨利 ÷ 累計 EPS」推算股數（|EPS|≥0.3 才推），與最新一季差距超過 20% 時換算到目前股數（`share_factor`）。已知限制：未使用官方股本變動事件，增資當季的加權平均股數、股利除權息日股數無法精確處理。
6. **抓取**：每期存檔前檢查筆數與必要欄位有值比例，不達標就報錯不寫檔；所有抓取指令一律串行執行。
7. **核對容差**：金額 0.5%；每股數字（EPS、股利）四捨五入到小數兩位後須完全相同。除權息實際配發（例：2454 2023 年 55.01 元）與決議數（55 元）的差異屬口徑不同，於報告列明。
8. **配發率平均**：單一年度（現金＋股票）÷ EPS 超過 150% 的年度不列入平均（沿用舊站規則）。
9. **EPS 成長率**：去年 EPS 低於 0.5 元時不計算（基期太低，成長率失真），輸出 null。
10. **主算法業外調整**（2026-11-18 全市場回測勝出，整體誤差中位數 16.9%→15.9%）：近四季淨利率計算時，近四季業外損益改用「近八季單季中位數 × 4」，依稅率與母公司持股比例調整，避免一次性業外收益外推。
11. **回測定位**：使用事後整理的資料，結論是「各算法相對準確度」，不是當時可得的精確誤差。

## 9. 自動排程

- `.github/workflows/daily.yml`：週一～五台北 18:31，抓公司、股價、月營收（最新 2 個月重抓）、季報（最新一季重抓）、股利，重算 history 與 stocks.json；任一步失敗不提交。
- `.github/workflows/capex.yml`：每 6 小時續抓資本支出，每次最多 290 分鐘；新一季財報出來後自動補抓。
- 所有寫入工作共用 concurrency 群組，同時只會有一個在跑。
- `.github/workflows/snapshot.yml`（2026-12-15 加）：料敵機先預估值存檔，供日後「預估 vs 財報實際」統計。只讀 stocks.json，不重算。
  - `data/snapshots/daily/YYYY-MM-DD.csv`：每天最後一份預估值，保留 7 天。
  - `data/snapshots/estimates/YYYY-MM-DD.csv`：節點日的定格檔。節點＝12/31，以及 1、4、7、10 月「10 日起第一個上班日」（月營收申報期限遇假日順延，2026-12-15 使用者決定）；上班日依證交所休市日期表（`data/snapshots/calendar/`，每年自動抓一次）。節點日隔天由當天備份定格，之後永不覆蓋；`index.csv` 記錄每份的來源日與資料日。節點日當天沒有備份時改用前 3 天內最近一份並出警告。
  - 欄位含預估 EPS 與區間、已公布季 EPS、預估股利、股數、預估母公司淨利（預估 EPS × 股數）、期初權益（前一年第 4 季母公司權益）與預估全年 ROE。
  - 失敗時開 GitHub issue 通知；手動補救用 workflow_dispatch 的 promote／as_node。

## 10. 單季預估與預估誤差統計

### 10.1 單季預估

`stocks.json` 每檔新增 `eps_q`。目標是最近已有損益表資料的財報季之後一季。目標季財報尚未公布、該季三個月的月營收都有數值，且能算出單季 EPS 時才產生物件。不符合時 `eps_q: null`，同層 `eps_q_note` 說明具體原因，缺月營收時列出實際缺少的月份。若 EPS 可算但前季權益缺值或不大於 0，保留物件並將 `roe` 設為 `null`。所有比率以小數存放。

| 欄位 | 意義與算法 |
| --- | --- |
| `period` | 預估季，如 `2026Q3` |
| `months` | 3 |
| `revenue` | 該季三個月月營收合計 × 現有 `eps.revenue_basis_ratio`，千元 |
| `margin` | 最新已公布季母公司淨利 ÷ 當季營收，不調整業外，營收須大於 0 |
| `margin_quarter` | 淨利率所用財報季 |
| `parent_net_income` | 預估單季營收 × 淨利率，千元 |
| `eps` | 預估單季母公司淨利 ÷ 現有 `eps.shares_thousand`，元，股數須大於 0 |
| `prior_equity` | 最新已公布季之季末歸屬母公司權益，千元 |
| `roe` | 預估單季母公司淨利 ÷ 前季末母公司權益，權益須大於 0。個股頁同時顯示單季與年化（× 4） |
| `note` | 個別欄位無法計算的原因，資料齊全則為 `null` |

`stocks.json` 必須小於 5,000,000 bytes。每日備份只在既有欄位之後追加 `q_period, q_revenue, q_margin, q_margin_quarter, q_eps, q_parent_net_income, q_prior_equity, q_roe`，直接取 `eps_q` 的對應值。`eps_q` 為 `null` 時，這八欄留空。既有定格規則、索引欄位及定格檔維持原樣。

### 10.2 統計資料結構

`scripts/build_accuracy.py` 在每日排程重算 `stocks.json` 後輸出 `data/site/accuracy.json`。

- 根層包含 `as_of`（統計產生日期）、`periods`（已有財報實際值）及 `pending`（有節點預估、對應股票尚無實際 EPS 或淨利資料）。無節點檔時，兩個陣列皆為空。
- 以期別及節點日分組，`id` 為 `YYYYQn` 或 `YYYY`，`kind` 為 `quarter` 或 `annual`。`node_date` 為定格節點日，`source_date` 優先取 `index.csv` 的來源日，舊檔可用備份列的 `snapshot_date`。同一期若出現在不同節點，各自保留供比較。
- `pending` 另含 `expected_actual_date`。第一至第三季分別用 5/15、8/14、11/14，第四季與全年用次年 3/31。
- `periods` 每組含 `eps`、`roe`，各有 `n`（相對誤差樣本數）、`excluded`（排除原因和檔數）、`mean_abs_err`、`within_10`、`bias`、`extreme` 及 `top10`。前十名每筆提供 `code, name, estimate, actual, relative_error`。空樣本的比率或平均值為 `null`。ROE 額外提供 `mean_abs_pp`（百分點）及 `pp_n`（百分點樣本數）。

### 10.3 統計來源與規則

- 單季僅比較節點檔中 `q_period` 和 `q_eps` 均有值的列。空白 `q_eps` 不列入期別或 `pending`。實際 EPS 的 Q1～Q3 優先採公開資訊觀測站綜合損益表（ajax_t164sb04）的官方單季基本每股盈餘，由 `scripts/fetch_quarter_eps.py`（排程 `eps_q.yml`，每 6 小時續抓）逐家存入 `data/parts/eps_q/eps_q.csv`，頁面也有去年同季欄，但隔年財報的去年同季可能經追溯重編，統計只用當年度財報本身的單季數字；金融業不抓。尚未抓到官方單季值的公司，與 Q4（官方無單季欄），改用財報 `data/parts/is/{sii,otc}_YYYYQn.csv` 原始累計數：Q1 直接取累計，Q2～Q4 用本季累計減上一季累計，Q4 為全年年報減 Q3 累計；累計相減可能因四捨五入與官方單季差 0.01 元（使用者 2026-12-15 決定改採官方單季）。所需數值任一缺漏則為 `null`。同公司同季跨市場時重用 `build_history.py` 的去重規則。股本大幅變動時，預估採最新股數，財報採當期加權股數，誤差可能偏大。實際 ROE＝`data/history/quarterly.csv` 的單季實際母公司淨利 ÷ 節點 `q_prior_equity`。舊節點檔沒有 `q_` 欄位時，只讀其適用的全年資料。
- 全年只取 12/31 節點，預估用 `eps_forecast`、`est_roe_full_year`。實際 EPS 與母公司淨利用公開資訊觀測站 `data/parts/is/{sii,otc}_YYYYQ4.csv` 的全年累計數。同一公司兩市場均有紀錄時，以節點記錄的市場為準。實際 ROE＝全年實際母公司淨利 ÷ 節點 `begin_equity`。公開資訊觀測站採平均權益，所以 ROE 數字會不同。
- EPS 依序排除營建、金融（`industry`）、預估或實際缺值（`missing`）、實際 EPS 絕對值低於全年 0.5 元或單季 0.2 元（`low_actual_eps`）。ROE 從 EPS 合格樣本中取預估與實際資料齊全、分母大於 0 者；排除項為 `outside_eps_sample`、`invalid_equity`、`missing`。實際 ROE 為 0 只納入平均差百分點，並另列相對誤差排除件數 `excluded.actual_zero`。
- 相對誤差＝（預估 − 實際）÷ |實際|。平均誤差取相對誤差的絕對值平均。整體偏差取相對誤差的正負平均，正值表示高估。兩者都排除絕對相對誤差大於 300% 的極端值，另列極端值檔數。
- ±10% 以內比例＝絕對相對誤差 ≤ 10% 的檔數 ÷ 相對誤差樣本數，分母包含極端值。誤差前十名依絕對相對誤差遞減，並列依代碼排列，包含極端值。
- ROE 平均差百分點為兩值絕對差的平均 × 100，單季的兩值先各乘 4 年化。百分點樣本保留實際值為 0 與極端值。
