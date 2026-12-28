#!/usr/bin/env python3
"""中華民國人口地理資訊儀表板：每日檢查戶政司 API，有新公告月份就下載並加總。
南開科技大學長照系 大衛林老師 開發

只用 Python 標準函式庫。資料集（皆為村里層級）：
  ODRP014 村里戶數、單一年齡人口／ODRP010 出生死亡結婚離婚／ODRP011 遷入遷出
產出：
  data/data_YYYMM.json  單月資料
  data/history.json     趨勢用：[總人口, 65歲以上, 當月出生, 近12個月出生, 出生率‰]
  data/births_extra.json 主要資料集缺漏的月份，以 ODRP061（各月人口與出生數）補上，僅供計算
  data/index.json       可選月份      data/status.json   本次檢查結果（不進版本庫）
"""
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = os.environ.get("RIS_API", "https://www.ris.gov.tw/rs-opendata/api/v1/datastore/")
DATA = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
RETRY_WAIT = float(os.environ.get("RETRY_WAIT", "5"))
HISTORY_MONTHS = 25   # 出生率需要期初人口與連續 12 個月出生數；25 個月可讓最近 13 個月都有出生率
FORMAT = 2            # 單月檔格式；2 起鄉鎮市區含出生人數，舊格式會自動重抓
TW = timezone(timedelta(hours=8))
TOTAL = "全臺合計"
TOTAL_AREA = 36194.45
AREA = {  # 縣市土地面積（km²）
    "新北市": 2052.52, "臺北市": 271.80, "桃園市": 1220.97, "臺中市": 2214.86, "臺南市": 2191.62,
    "高雄市": 2952.17, "宜蘭縣": 2143.60, "新竹縣": 1427.67, "苗栗縣": 1820.35, "彰化縣": 1074.41,
    "南投縣": 4106.44, "雲林縣": 1290.96, "嘉義縣": 1903.81, "屏東縣": 2776.09, "臺東縣": 3518.01,
    "花蓮縣": 4626.81, "澎湖縣": 126.86, "基隆市": 132.76, "新竹市": 104.15, "嘉義市": 60.025,
    "金門縣": 151.65, "連江縣": 28.80,
}


class NetError(Exception):
    """連不上 API"""


class DataError(Exception):
    """API 有回應，但內容不完整或不合理"""


# ---------- 年月 ----------
def shift(ym, n):
    k = int(ym[:-2]) * 12 + int(ym[-2:]) - 1 - n
    return f"{k // 12}{k % 12 + 1:02d}"


def label(ym):
    return f"{int(ym[:-2])}年{int(ym[-2:])}月"


# ---------- 下載 ----------
def fetch(code, ym, page):
    url = f"{API}{code}/{ym}?PAGE={page}"
    err = None
    for i in range(4):
        if i:
            time.sleep(RETRY_WAIT * i)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (population dashboard)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8-sig"))
        except (OSError, ValueError) as e:
            err = e
    raise NetError(f"{code}/{ym} 第 {page} 頁：{err}")


def fetch_all(code, ym):
    """全部頁面；該月尚未公告時回傳 None"""
    first = fetch(code, ym, 1)
    if first.get("responseCode") != "OD-0101-S" or not first.get("responseData"):
        return None
    rows = list(first["responseData"])
    pages = int(first.get("totalPage") or 1)
    with ThreadPoolExecutor(4) as ex:
        for p, j in zip(range(2, pages + 1), ex.map(lambda p: fetch(code, ym, p), range(2, pages + 1))):
            if not j.get("responseData"):
                raise DataError(f"{code}/{ym} 第 {p} 頁沒有資料")
            rows += j["responseData"]
    size = int(first.get("totalDataSize") or 0)
    if size and size != len(rows):
        raise DataError(f"{code}/{ym} 筆數不符：{len(rows)}/{size}")
    return rows


# ---------- 欄位（部分月份如 11504，API 回傳中文欄位名稱） ----------
def pick(row, *keys):
    for k in keys:
        if row.get(k) not in (None, ""):
            return row[k]
    return None


def num(v):
    m = re.match(r"\s*-?\d+", str(v if v is not None else "").replace(",", ""))
    return int(m.group()) if m else 0


def need(rows, code, ym, *keys):
    """關鍵欄位若整批不存在，代表 API 又改了欄位名稱：停下來，不可當成 0"""
    if not any(pick(r, *keys) is not None for r in rows):
        raise DataError(f"{code}/{ym} 找不到欄位 {keys[0]}，欄位名稱可能已變更")


def age_keys(a, sex):
    zh = "男" if sex == "m" else "女"
    if a == 100:
        return f"people_age_100up_{sex}", f"100歲以上-{zh}", f"100歲以上_{zh}"
    return f"people_age_{a:03d}_{sex}", f"{a}歲-{zh}", f"{a}歲_{zh}"


SITE = ("site_id", "區域別")
AGE = [(age_keys(a, "m"), age_keys(a, "f")) for a in range(101)]
K14 = {"pop": ("people_total", "人口數", "人口數_合計"), "m": ("people_total_m", "人口數-男", "人口數_男"),
       "f": ("people_total_f", "人口數-女", "人口數_女"), "hh": ("household_no", "戶數")}
K10 = {"birth": ("birth_total", "出生數", "出生數_合計"), "death": ("death_total", "死亡數", "死亡人數"),
       "marr": ("marry_pair", "結婚對數"), "div": ("divorce_pair", "離婚對數")}
K11 = {"inn": [("in_total_m", "遷入人數_合計_男", "遷入人數-合計-男"), ("in_total_f", "遷入人數_合計_女", "遷入人數-合計-女")],
       "out": [("out_total_m", "遷出人數_合計_男", "遷出人數-合計-男"), ("out_total_f", "遷出人數_合計_女", "遷出人數-合計-女")]}
SUMS = ("pop", "hh", "m", "f", "birth", "death", "inn", "out", "marr", "div")


def blank(name=""):
    return {"name": name, **{k: 0 for k in SUMS}, "am": [0] * 101, "af": [0] * 101}


# ---------- 加總 ----------
def aggregate(ym):
    """回傳 {鄉鎮市區: 加總}；任一資料集尚未公告時回傳 None"""
    r14, r10, r11 = (fetch_all(c, ym) for c in ("ODRP014", "ODRP010", "ODRP011"))
    if not (r14 and r10 and r11):
        return None
    for keys in (SITE, AGE[0][0], AGE[65][1], AGE[100][0], *K14.values()):
        need(r14, "ODRP014", ym, *keys)
    for keys in (SITE, *K10.values()):
        need(r10, "ODRP010", ym, *keys)
    for keys in (SITE, *K11["inn"], *K11["out"]):
        need(r11, "ODRP011", ym, *keys)

    towns = {}

    def town(row, code):
        s = pick(row, *SITE)
        if s is None:
            raise DataError(f"{code}/{ym} 有資料列缺少區域別")
        s = re.sub(r"\s", "", str(s))
        return towns.setdefault(s, blank(s))

    for r in r14:
        t = town(r, "ODRP014")
        for a, (km, kf) in enumerate(AGE):
            t["am"][a] += num(pick(r, *km))
            t["af"][a] += num(pick(r, *kf))
        for k, keys in K14.items():
            t[k] += num(pick(r, *keys))
    for r in r10:
        t = town(r, "ODRP010")
        for k, keys in K10.items():
            t[k] += num(pick(r, *keys))
    for r in r11:
        t = town(r, "ODRP011")
        for k, pair in K11.items():
            t[k] += sum(num(pick(r, *keys)) for keys in pair)
    return {k: t for k, t in towns.items() if t["pop"] > 0}


def rnd(v, d):  # 與原 JavaScript 版相同的四捨五入
    p = 10 ** d
    x = int(v * p + 0.5) / p
    return int(x) if x == int(x) else x


def metrics(name, s):
    age = lambda a, b: sum(s["am"][a:b + 1]) + sum(s["af"][a:b + 1])
    c, e = age(0, 14), age(65, 100)
    w = s["pop"] - c - e
    area = TOTAL_AREA if name == TOTAL else AREA.get(name)
    groups = lambda arr: [sum(arr[g:g + 5]) for g in range(0, 100, 5)] + [arr[100]]
    return {
        "name": name, "pop": s["pop"], "m": s["m"], "f": s["f"], "hh": s["hh"], "c": c, "w": w, "e": e,
        "eR": rnd(e / s["pop"] * 100, 2), "e75": age(75, 100), "e85": age(85, 100),
        "sexR": rnd(s["m"] / s["f"] * 100, 2), "aging": rnd(e / c * 100, 2) if c else None,
        "dep": rnd((c + e) / w * 100, 2), "depY": rnd(c / w * 100, 2), "depO": rnd(e / w * 100, 2),
        "dens": rnd(s["pop"] / area, 1) if area else None, "area": area,
        "birth": s["birth"], "death": s["death"], "inn": s["inn"], "out": s["out"],
        "nat": s["birth"] - s["death"], "soc": s["inn"] - s["out"], "marr": s["marr"], "div": s["div"],
        "c100": age(100, 100), "cR": rnd(c / s["pop"] * 100, 2), "wR": rnd(w / s["pop"] * 100, 2),
        "hhS": rnd(s["pop"] / s["hh"], 2) if s["hh"] else None,
        "pyr": {"m": groups(s["am"]), "f": groups(s["af"])},
    }


def build(ym):
    """下載、加總並檢核一個月份；尚未公告回傳 None，資料不合理則丟出 DataError"""
    towns = aggregate(ym)
    if towns is None:
        return None
    groups = {TOTAL: blank()}
    for t in towns.values():
        for g in (TOTAL, t["name"][:3]):
            s = groups.setdefault(g, blank())
            for k in SUMS:
                s[k] += t[k]
            for k in ("am", "af"):
                s[k] = [x + y for x, y in zip(s[k], t[k])]

    tot = groups[TOTAL]
    if tot["pop"] < 20_000_000 or len(towns) < 360:
        raise DataError(f"{ym} 資料不完整（{tot['pop']} 人、{len(towns)} 鄉鎮市區）")
    if set(groups) - {TOTAL} != set(AREA):
        raise DataError(f"{ym} 縣市名稱不符：{sorted(set(groups) ^ set(AREA) ^ {TOTAL})}")
    if tot["m"] + tot["f"] != tot["pop"] or sum(tot["am"]) + sum(tot["af"]) != tot["pop"]:
        raise DataError(f"{ym} 男女或各年齡合計與總人口不符")
    if not all(tot[k] for k in SUMS):
        raise DataError(f"{ym} 有全國合計為 0 的項目")

    def trow(t):
        c, e = (sum(t["am"][a:b]) + sum(t["af"][a:b]) for a, b in ((0, 15), (65, 101)))
        return [t["name"], t["pop"], t["hh"], t["m"], t["f"], c, t["pop"] - c - e, e, t["birth"]]

    return {
        "v": FORMAT, "ym": ym, "label": label(ym), "fetched": datetime.now(TW).strftime("%Y/%m/%d %H:%M:%S"),
        "townCount": len(towns), "regions": {k: metrics(k, s) for k, s in groups.items()},
        "towns": sorted(map(trow, towns.values()), key=lambda r: -r[1]),
    }


# ---------- 存檔 ----------
def write(name, obj):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(DATA / name)


def stored():
    return sorted((m.group(1) for p in DATA.glob("data_*.json")
                   if (m := re.fullmatch(r"data_(\d{5})\.json", p.name))), reverse=True)


def load(ym):
    return json.loads((DATA / f"data_{ym}.json").read_text(encoding="utf-8"))


def save(d):
    write(f"data_{d['ym']}.json", d)
    write("index.json", {"months": stored()})


def read_extra():
    p = DATA / "births_extra.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def fetch_extra(ym):
    """ODRP014／010／011 任一缺月時的替代來源；回傳 {鄉鎮市區: [人口, 出生數]} 或 None"""
    rows = fetch_all("ODRP061", ym)
    if not rows:
        return None
    for k in ("site_id", "people_total", "birth_total"):
        need(rows, "ODRP061", ym, k)
    out = {}
    for r in rows:
        t = out.setdefault(re.sub(r"\s", "", str(r["site_id"])), [0, 0])
        t[0] += num(r.get("people_total"))
        t[1] += num(r.get("birth_total"))
    out = {k: v for k, v in out.items() if v[0] > 0}
    if len(out) < 360 or sum(v[0] for v in out.values()) < 20_000_000 or {k[:3] for k in out} != set(AREA) \
            or not sum(v[1] for v in out.values()):
        raise DataError(f"ODRP061/{ym} 資料不完整")
    return out


def birth_stats(ym, series):
    """series＝{年月: (人口, 出生數)}；回傳近 12 個月出生人數與出生率（‰），資料不足回傳 None
    出生率＝近 12 個月出生人數 ÷ 期初與期末人口平均 × 1000（全年 12 月即為該年粗出生率）"""
    span = [series.get(shift(ym, i)) for i in range(13)]
    if any(x is None or x[1] is None for x in span[:12]):
        return None, None
    b12 = sum(x[1] for x in span[:12])
    if span[12] is None:
        return b12, None
    return b12, rnd(b12 / ((span[0][0] + span[12][0]) / 2) * 1000, 2)


def finalize():
    """由所有單月檔重算近 12 個月出生人數、出生率，並重建 history.json"""
    docs = {ym: d for ym in stored() if "regions" in (d := load(ym))}
    reg, town = {}, {}
    for ym, d in docs.items():
        for n, r in d["regions"].items():
            reg.setdefault(n, {})[ym] = (r["pop"], r["birth"])
        for t in d["towns"]:
            town.setdefault(t[0], {})[ym] = (t[1], t[8] if len(t) > 8 else None)
    hist = {}
    for ym, towns in read_extra().items():
        if ym in docs:
            continue
        total = {}
        for n, (pop, b) in towns.items():
            town.setdefault(n, {})[ym] = (pop, b)
            for g in (TOTAL, n[:3]):
                s = total.setdefault(g, [0, 0])
                s[0] += pop
                s[1] += b
        for g, v in total.items():
            reg.setdefault(g, {})[ym] = tuple(v)
        hist[ym] = {g: [v[0], None, v[1], None, None] for g, v in total.items()}
    for ym in sorted(docs):
        d = docs[ym]
        before = json.dumps(d)
        for n, r in d["regions"].items():
            r["b12"], r["bR"] = birth_stats(ym, reg[n])
        d["towns"] = [[*t[:8], t[8] if len(t) > 8 else None, *birth_stats(ym, town[t[0]])] for t in d["towns"]]
        if json.dumps(d) != before:
            write(f"data_{ym}.json", d)
        hist[ym] = {n: [r["pop"], r["e"], r["birth"], r["b12"], r["bR"]] for n, r in d["regions"].items()}
    write("history.json", dict(sorted(hist.items())))


def main():
    now = datetime.now(TW)
    this = f"{now.year - 1911}{now.month:02d}"
    have, added, problems = stored(), [], []

    def attempt(ym):
        """True＝已存檔；False＝尚未公告或失敗"""
        try:
            d = build(ym)
        except (NetError, DataError) as e:
            problems.append(str(e))
            print("失敗", e)
            return False
        if d is None:
            print(ym, "尚未公告")
            return False
        save(d)
        added.append(ym)
        print(f"已儲存 {ym}：{d['regions'][TOTAL]['pop']:,} 人，{d['townCount']} 鄉鎮市區")
        return True

    # 由上個月往前找最新公告月份
    for off in range(1, 5):
        ym = shift(this, off)
        if ym in have or attempt(ym):
            break
    # 補齊最近 25 個月的缺漏，並重抓舊格式的月份
    if stored():
        newest = stored()[0]
        for i in range(HISTORY_MONTHS):
            ym = shift(newest, i)
            if ym not in added and (ym not in stored() or load(ym).get("v", 1) < FORMAT):
                extra = read_extra()
                if ym in extra or attempt(ym) or ym in stored():
                    continue
                try:
                    if t := fetch_extra(ym):
                        write("births_extra.json", {**extra, ym: t})
                        print(f"{ym} 改用 ODRP061 補人口與出生數")
                except (NetError, DataError) as e:
                    problems.append(str(e))
                    print("失敗", e)
    finalize()
    write("index.json", {"months": stored()})

    ok = not problems and bool(stored())
    write("status.json", {"checked": now.strftime("%Y/%m/%d %H:%M"), "ok": ok,
                          "latest": (stored() or [None])[0], "added": added, "problems": problems[:5]})
    print("最新月份：", (stored() or ["無"])[0], "新增：", added or "無")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
