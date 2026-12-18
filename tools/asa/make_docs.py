#!/usr/bin/env python3
"""朝の確認ボードのデータセット定義（ダッシュボードの store 文書）を JSON ファイルに書き出す。

使い方: python3 tools/asa/make_docs.py --assets <assets.json> --out-dir .board-build [--page]
  assets.json は {"kpi": "/_blob/...", ...} の対応表。--page を付けると files/index.html も出力する。
"""
import argparse, datetime as dt, json, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCHEDULE = "毎朝 6:47（日本時間）に定期タスクがリポジトリから作り直してアップロード"
DEFS = {
    "kpi": ("経営指標（直近12ヶ月）", "tools/keiei/report.py の集計結果。売上・粗利益・営業利益・現預金・目標進捗。"),
    "concerns": ("売上・資金繰りの懸念", "tools/keiei/report.py が経営データから判定した懸念の文。"),
    "tasks": ("タスク表", "リポジトリの workspace/tasks/tasks.csv。期限超過は基準日で判定。"),
    "approvals": ("承認依頼", "リポジトリの workspace/approvals/ の承認依頼。状態は「代表の判断」欄のチェックで判定。"),
    "staff": ("AI社員の一覧", "リポジトリの docs/jd/ の職務記述書の状態。"),
}

p = argparse.ArgumentParser()
p.add_argument("--assets", required=True)
p.add_argument("--out-dir", required=True)
p.add_argument("--sample", action="store_true", help="経営指標が仮データのとき")
p.add_argument("--page", action="store_true")
a = p.parse_args()
assets = json.loads(pathlib.Path(a.assets).read_text())
out = pathlib.Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
now = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="seconds")
for k, (title, desc) in DEFS.items():
    if k not in assets:
        continue
    if a.sample and k in ("kpi", "concerns"):
        title = "Sample " + title + "（仮データ）"
        desc += " 現在は data/sample/ の架空の値から作成しており、実績ではない。"
    doc = {"title": title, "description": desc,
           "source": {"kind": "file", "url": assets[k], "name": f"{k}.json", "format": "json"},
           "updated": {"at": now, "by": "AI統括責任者（定期タスク）"},
           "schedule": SCHEDULE, "staleAfterHours": 48}
    (out / f"datasets_{k}.json").write_text(json.dumps(doc, ensure_ascii=False))
if a.page:
    (out / "files_index.json").write_text(json.dumps(
        {"text": (ROOT / "tools/asa/board/index.html").read_text(encoding="utf-8")}, ensure_ascii=False))
    (out / "dash_meta.json").write_text(json.dumps({"title": "Switch 朝の確認ボード", "lang": "ja"}, ensure_ascii=False))
print("ok", out)
