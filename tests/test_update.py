"""以本機模擬的戶政司 API 測試更新程式（不連外網）"""
import json, os, subprocess, sys, tempfile, threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import update_data as u

assert u.shift("11501", 1) == "11412" and u.shift("11511", 12) == "11411" and u.label("11504") == "115年4月"

now = datetime.now(timezone(timedelta(hours=8)))
THIS = f"{now.year - 1911}{now.month:02d}"
NEW, OLD = u.shift(THIS, 1), u.shift(THIS, 2)
COUNTIES = list(u.AREA)
TOWNS = [f"{COUNTIES[i % 22]}測試{i}區" for i in range(368)]
MODE = {"unpublished": set(), "break": None, "zh": {OLD}}


def rows(code, ym):
    zh, out = ym in MODE["zh"], []
    for t in TOWNS:
        for v in range(2):  # 每區兩個村里
            r = {"區域別" if zh else "site_id": t}
            if code == "ODRP014":
                m, f = 150, 160
                for a in range(101):
                    r[u.age_keys(a, "m")[1 if zh else 0]] = str(m)
                    r[u.age_keys(a, "f")[1 if zh else 0]] = str(f)
                for k, n in (("pop", 310 * 101), ("m", m * 101), ("f", f * 101), ("hh", 9000)):
                    r[u.K14[k][1 if zh else 0]] = str(n)
            elif code == "ODRP010":
                for k, n in (("birth", 3), ("death", 5), ("marr", 2), ("div", 1)):
                    r[u.K10[k][1 if zh else 0]] = str(n)
                if MODE["break"] == "rename":
                    r = {("x_" + k if k != "site_id" else k): x for k, x in r.items()}
            else:
                for k, n in (("inn", 7), ("out", 6)):
                    for pair in u.K11[k]:
                        r[pair[1 if zh else 0]] = str(n)
            out.append(r)
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        path, page = self.path.split("?PAGE=")
        code, ym = path.strip("/").split("/")
        if MODE["break"] == "down":
            self.send_response(503); self.end_headers(); return
        if ym in MODE["unpublished"]:
            j = {"responseCode": "OD-0102-S", "responseData": []}
        else:
            all_, p = rows(code, ym), int(page)
            j = {"responseCode": "OD-0101-S", "totalPage": "2", "totalDataSize": str(len(all_)),
                 "responseData": all_[(p - 1) * 500:p * 500]}
        b = json.dumps(j).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(b)


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def run(d):
    env = {**os.environ, "DATA_DIR": d, "RIS_API": f"http://127.0.0.1:{srv.server_port}/", "RETRY_WAIT": "0",
           "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    p = subprocess.run([sys.executable, str(ROOT / "scripts/update_data.py")], env=env, capture_output=True, text=True)
    st = json.loads((Path(d) / "status.json").read_text(encoding="utf-8"))
    return p, st


def seed(d, latest):  # 先放 13 個月假資料，只留要測的月份給程式抓
    for i in range(0, 14):
        (Path(d) / f"data_{u.shift(latest, i)}.json").write_text("{}")


with tempfile.TemporaryDirectory() as d:   # 有新月份：加總正確
    seed(d, OLD); p, st = run(d)
    assert p.returncode == 0 and st["added"] == [NEW], p.stdout + p.stderr
    x = json.loads((Path(d) / f"data_{NEW}.json").read_text(encoding="utf-8")); t = x["regions"][u.TOTAL]
    V = 736
    assert t["pop"] == V * 310 * 101 and t["e"] == V * 310 * 36 and t["c"] == V * 310 * 15 and t["c100"] == V * 310
    assert (t["birth"], t["death"], t["inn"], t["out"]) == (V * 3, V * 5, V * 14, V * 12)
    assert len(t["pyr"]["m"]) == 21 and len(x["regions"]) == 23 and len(x["towns"]) == 368
    assert json.loads((Path(d) / "index.json").read_text())["months"][0] == NEW
    p, st = run(d); assert p.returncode == 0 and st["added"] == []   # 再跑一次不重抓

with tempfile.TemporaryDirectory() as d:   # 新月份未公告：不算失敗
    seed(d, OLD); MODE["unpublished"] = {NEW}; p, st = run(d); MODE["unpublished"] = set()
    assert p.returncode == 0 and st["latest"] == OLD

with tempfile.TemporaryDirectory() as d:   # 中文欄位月份（回補）
    seed(d, NEW); (Path(d) / f"data_{OLD}.json").unlink(); p, st = run(d)
    assert p.returncode == 0 and st["added"] == [OLD], p.stdout + p.stderr

for mode in ("rename", "down"):            # 欄位改名、API 停擺：不存錯資料
    with tempfile.TemporaryDirectory() as d:
        seed(d, OLD); MODE["break"] = mode; p, st = run(d); MODE["break"] = None
        assert p.returncode == 1 and not st["ok"] and st["latest"] == OLD, mode

# 以真實已儲存資料驗證：由金字塔重算指標應與檔內一致
for f in (ROOT / "data").glob("data_*.json"):
    for n, r in json.loads(f.read_text(encoding="utf-8"))["regions"].items():
        assert sum(r["pyr"]["m"]) + sum(r["pyr"]["f"]) == r["pop"] == r["c"] + r["w"] + r["e"], (f.name, n)
        assert abs(r["eR"] - r["e"] / r["pop"] * 100) < 0.0051 and r["birth"] and r["death"] and r["inn"] and r["out"], (f.name, n)
print("測試全部通過")
