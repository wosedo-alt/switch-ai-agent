#!/usr/bin/env python3
"""朝の確認ボード用データ作成ツール

リポジトリ内の記録（タスク表・承認依頼・職務記述書）と経営レポートの集計結果をまとめ、
ダッシュボード「Switch 朝の確認ボード」に載せる JSON ファイルと、
同じ内容の Markdown（朝の確認メモ）を作る。

使い方:
    python3 tools/asa/build_board.py --data data/sample --as-of 2026-12-18 --out-dir <出力フォルダ>
    （--md <ファイル> を付けると朝の確認メモも出力）

出力（各ファイルは {"rows": [...], "meta": [...]}）:
    kpi.json        経営指標（1行）
    concerns.json   売上・資金繰りの懸念
    tasks.json      タスク一覧（workspace/tasks/tasks.csv）
    approvals.json  承認依頼の一覧（workspace/approvals/*.md）
    staff.json      AI社員の一覧（docs/jd/*.md）
Python 標準ライブラリのみ使用。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "keiei"))
import report  # noqa: E402

JST = dt.timezone(dt.timedelta(hours=9))


def read_tasks(path: pathlib.Path, as_of: dt.date) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            due = (r.get("期限") or "").strip()
            state = (r.get("状態") or "").strip()
            overdue = bool(due) and state not in ("完了", "中止") and dt.date.fromisoformat(due) < as_of
            rows.append({
                "タスクID": r["タスクID"].strip(),
                "内容": r["内容"].strip(),
                "担当": r["担当"].strip(),
                "期限": due or None,
                "状態": state,
                "承認要否": (r.get("承認要否") or "").strip(),
                "期限超過": "はい" if overdue else "いいえ",
                "備考": (r.get("備考") or "").strip(),
            })
    return rows


def _decision(text: str) -> str:
    sec = text.split("## 代表の判断", 1)
    body = sec[1] if len(sec) == 2 else ""
    if re.search(r"\[[xX]\]\s*承認", body):
        return "承認済"
    if re.search(r"\[[xX]\]\s*修正", body):
        return "差し戻し"
    if re.search(r"\[[xX]\]\s*却下", body):
        return "却下"
    return "承認待ち"


def read_approvals(folder: pathlib.Path) -> list[dict]:
    rows = []
    for p in sorted(folder.glob("A-*.md")):
        text = p.read_text(encoding="utf-8")
        m = re.search(r"## お願いしたいこと[^\n]*\n+(.+)", text)
        d = re.search(r"起票日時：\s*(\d{4}-\d{2}-\d{2})", text)
        aid = re.match(r"(A-\d{8}-\d+)", p.name)
        rows.append({
            "承認ID": aid.group(1) if aid else p.stem,
            "内容": m.group(1).strip() if m else p.stem,
            "起票日": d.group(1) if d else None,
            "状態": _decision(text),
            "ファイル": str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else p.name,
        })
    return rows


def read_staff(folder: pathlib.Path) -> list[dict]:
    rows = []
    for p in sorted(folder.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        title = re.search(r"# 職務記述書 (\d{2}) (.+)", text)
        state = re.search(r"- 状態：(.+)", text)
        mission = re.search(r"## 使命\n(.+)", text)
        if not title:
            continue
        rows.append({
            "No": title.group(1),
            "担当": title.group(2).strip(),
            "状態": state.group(1).strip() if state else "★不明",
            "使命": mission.group(1).strip() if mission else "",
        })
    return rows


def build(data_dir: pathlib.Path, as_of: dt.date) -> dict:
    a = report.analyze(report.load_dataset(data_dir), as_of)
    kind = "仮データ" if a["has_sample"] else "実績"
    cash = a["cash"]
    kpi = [{
        "基準日": as_of.isoformat(),
        "対象期間": f"{a['window'][0]}〜{a['latest']}",
        "データ区分": kind,
        "直近12ヶ月売上": a["ttm"]["売上高"],
        "直近12ヶ月粗利益": a["ttm"]["粗利益"],
        "直近12ヶ月営業利益": a["ttm"]["営業利益"],
        "年商目標": a["target"],
        "目標進捗率": round(a["progress"] * 100, 1) if a["progress"] is not None else None,
        "残り月数": a["remain"],
        "必要成長率": round(a["req_cagr"] * 100, 1) if a["req_cagr"] is not None else None,
        "現預金": cash.values["現預金残高"] if cash else None,
        "現預金基準日": cash.key[0].isoformat() if cash else None,
        "現預金月数": round(a["cash_months"], 1) if a["cash_months"] is not None else None,
        "安全ライン月数": a["safety"],
        "データ欠け件数": len(a["missing"]),
        "今期": f"{a['fy']['期首']}〜{a['fy']['期末']}" if a.get("fy") else None,
        "今期累計売上": a["fy"]["累計売上"] if a.get("fy") else None,
        "今期経過月数": a["fy"]["経過月数"] if a.get("fy") else None,
    }]
    concerns = [{"No": i + 1, "懸念": c} for i, c in enumerate(report.concerns(a))]
    return {
        "kpi": kpi,
        "concerns": concerns,
        "tasks": read_tasks(ROOT / "workspace" / "tasks" / "tasks.csv", as_of),
        "approvals": read_approvals(ROOT / "workspace" / "approvals"),
        "staff": read_staff(ROOT / "docs" / "jd"),
        "_kind": kind,
    }


def code_meta(inputs: str) -> list[dict]:
    return [
        {"label": "build_board.py", "value": pathlib.Path(__file__).read_text(encoding="utf-8"),
         "type": "code", "lang": "python"},
        {"label": "Input", "value": inputs},
    ]


def render_md(b: dict, as_of: dt.date) -> str:
    k = b["kpi"][0]
    L = [f"# 朝の確認 {as_of}（{b['_kind']}）", ""]
    if b["_kind"] == "仮データ":
        L += ["> ⚠ 経営指標は動作確認用の仮データです。実績ではありません。", ""]
    L += ["## 経営指標",
          f"- 直近12ヶ月売上：{report.yen(k['直近12ヶ月売上'])}（目標 {report.yen(k['年商目標'])} の {k['目標進捗率']}%）",
          f"- 必要な伸び：年 {k['必要成長率']}%（残り {k['残り月数']}ヶ月）",
          f"- 現預金：{report.yen(k['現預金'])}（{k['現預金基準日']}、月平均販管費の {k['現預金月数']}ヶ月分）", "",
          "## 懸念"] + [f"- {c['懸念']}" for c in b["concerns"]] + ["", "## 承認待ち"]
    waiting = [x for x in b["approvals"] if x["状態"] == "承認待ち"]
    L += [f"- {x['承認ID']}：{x['内容']}（{x['起票日']}）" for x in waiting] or ["- なし"]
    L += ["", "## タスク（未完了）"]
    open_ = [t for t in b["tasks"] if t["状態"] not in ("完了", "中止")]
    L += [f"- {'⚠期限超過 ' if t['期限超過'] == 'はい' else ''}{t['タスクID']} [{t['状態']}] {t['担当']}：{t['内容']}"
          f"（期限 {t['期限'] or '未定'}）" for t in open_] or ["- なし"]
    L += ["", "## AI社員の状態"] + [f"- {s['No']} {s['担当']}：{s['状態']}" for s in b["staff"]]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="朝の確認ボード用データ作成")
    p.add_argument("--data", required=True, help="経営データのフォルダ（例：data/sample）")
    p.add_argument("--as-of", default=dt.datetime.now(JST).date().isoformat())
    p.add_argument("--out-dir", required=True, help="JSONの出力フォルダ")
    p.add_argument("--md", help="朝の確認メモ（Markdown）の出力先")
    args = p.parse_args(argv)
    as_of = dt.date.fromisoformat(args.as_of)
    try:
        b = build(pathlib.Path(args.data), as_of)
    except report.DataError as e:
        print(f"データエラー: {e}", file=sys.stderr)
        return 2
    out = pathlib.Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    inputs = {
        "kpi": f"{args.data}/*.csv", "concerns": f"{args.data}/*.csv",
        "tasks": "workspace/tasks/tasks.csv", "approvals": "workspace/approvals/A-*.md",
        "staff": "docs/jd/*.md",
    }
    for name, src in inputs.items():
        (out / f"{name}.json").write_text(
            json.dumps({"rows": b[name], "meta": code_meta(src)}, ensure_ascii=False), encoding="utf-8")
    if args.md:
        pathlib.Path(args.md).write_text(render_md(b, as_of), encoding="utf-8")
    print(f"作成しました: {out}（{b['_kind']}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
