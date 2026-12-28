# 中華民國人口地理資訊儀表板（GitHub 版）

南開科技大學長照系　大衛林老師　開發

全國 22 縣市、368 鄉鎮市區的戶籍人口、年齡結構、人口變動趨勢與長照需求試算。畫面與 Google Apps Script 版相同，資料改由 GitHub 每天自動更新，不需要伺服器或 API 金鑰。

## 部署步驟

1. 把本資料夾的**全部內容**放到 repository 的 `main` 分支最上層（要包含 `.github` 資料夾）。
2. **Settings → Pages → Build and deployment → Source** 選 **GitHub Actions**。
3. **Actions → 更新資料並部署網站 → Run workflow**。約幾分鐘後完成，網址為 `https://<帳號>.github.io/<repository 名稱>/`。

若「儲存新資料」步驟出現權限錯誤，到 **Settings → Actions → General → Workflow permissions** 選 **Read and write permissions** 後重跑。

## 自動更新

- 每天台灣時間 06:17 檢查戶政司 API（GitHub 忙碌時可能延後），有新公告月份就下載、加總、檢核並重新部署。戶政司每月公告一次，所以平日檢查多半沒有新資料。
- 最近 25 個月若有缺漏會自動補抓；舊月份會持續保留。網頁選單只列出能算出出生率的月份。
- 檢核不通過（鄉鎮不足、男女合計不符、API 欄位改名等）就不存檔，網站沿用舊資料，並在 Actions 顯示失敗。
- 想立即更新：Actions → Run workflow。

## 出生人數與出生率

- 當月出生人數：戶政司 ODRP010 當月登記出生數。
- 出生率（粗出生率，‰）＝近 12 個月出生人數 ÷ 期初與期末平均人口 × 1,000。選 12 月時即為該年出生率。
- 戶政司 API 缺少 113 年 11 月與 114 年 1 月的部分資料集，這類月份改用 ODRP061（同為戶政司的每月人口與出生數）補上，只用於計算，不列入月份選單。

## 檔案

| 位置 | 內容 |
| --- | --- |
| `index.html` | 網頁 |
| `data/` | 每月資料、趨勢資料、月份清單 |
| `scripts/update_data.py` | 更新程式（Python 標準函式庫） |
| `tests/test_update.py` | 更新程式測試 |
| `vendor/` | D3、TopoJSON、縣市界線（taiwan-atlas）與授權 |
| `.github/workflows/update.yml` | 每日排程與部署 |

本機預覽：在資料夾內執行 `python -m http.server`，開啟 http://localhost:8000 。直接點兩下 `index.html` 無法讀取資料。

## 資料來源

內政部戶政司開放資料 API：ODRP014（單一年齡人口）、ODRP010（出生死亡婚姻）、ODRP011（遷入遷出）、ODRP061（缺月補充）。
