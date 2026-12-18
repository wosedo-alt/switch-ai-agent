#!/usr/bin/env python3
"""AI経営管理担当：月次経営レポート生成ツール（試作版）

売上・粗利益・営業利益・現預金を別々に集計し、年商目標の進み具合と
資金繰りの警告を、代表報告の7項目形式（Markdown）で出力する。

使い方:
    python3 tools/keiei/report.py --data data/sample --as-of 2026-12-18
    python3 tools/keiei/report.py --data data/sample --as-of 2026-12-18 --out workspace/reports/xxx.md

原則:
    - 欠けているデータは 0 で埋めず「データなし」として報告する。
    - 仮データが含まれていれば、出力の先頭に明記する。
    - 計算値・推測値には、その旨を書く。
Python 標準ライブラリのみ使用。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import pathlib
import sys
from dataclasses import dataclass, field

BUSINESSES = {
    "REHAB": "リハビリテーション",
    "EVENT": "イベント企画運営",
    "ALKEMIX": "Alkemix",
    "FITNESS": "健康支援・フィットネス",
    "CAFE": "脊椎カフェこつこつ",
    "PRODUCE": "プロデュース・コンサル",
}
DATA_KINDS = {"実績", "見込", "仮"}
META_COLS = ["データ区分", "出典", "更新日時"]
STALE_DAYS = 45  # 更新日時がこれより古いと「古いデータ」と警告


class DataError(Exception):
    """入力データの形式エラー。"""


# ---------------------------------------------------------------- 読み込み

@dataclass
class Row:
    key: tuple
    values: dict
    kind: str
    source: str
    updated: dt.datetime


@dataclass
class Dataset:
    business: list = field(default_factory=list)  # key=(年月, 事業コード) values={売上高, 売上原価}
    sga: list = field(default_factory=list)       # key=(年月,) values={販管費}
    cash: list = field(default_factory=list)      # key=(基準日,) values={現預金残高}
    targets: dict = field(default_factory=dict)   # 項目 -> Row


def _int(text: str, where: str) -> int:
    t = (text or "").replace(",", "").replace("円", "").strip()
    if t == "":
        raise DataError(f"{where}: 金額が空です（不明な場合は行ごと入れないでください）")
    try:
        return int(t)
    except ValueError:
        raise DataError(f"{where}: 金額 '{text}' を整数として読めません") from None


def _month(text: str, where: str) -> str:
    try:
        dt.datetime.strptime(text.strip(), "%Y-%m")
    except ValueError:
        raise DataError(f"{where}: 年月 '{text}' は YYYY-MM 形式にしてください") from None
    return text.strip()


def _date(text: str, where: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text.strip())
    except ValueError:
        raise DataError(f"{where}: 日付 '{text}' は YYYY-MM-DD 形式にしてください") from None


def _meta(rec: dict, where: str):
    kind = (rec.get("データ区分") or "").strip()
    if kind not in DATA_KINDS:
        raise DataError(f"{where}: データ区分 '{kind}' は 実績/見込/仮 のいずれかにしてください")
    source = (rec.get("出典") or "").strip()
    if not source:
        raise DataError(f"{where}: 出典が空です（数字には根拠が必要です）")
    try:
        updated = dt.datetime.strptime((rec.get("更新日時") or "").strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        raise DataError(f"{where}: 更新日時は 'YYYY-MM-DD HH:MM' 形式にしてください") from None
    return kind, source, updated


def _read(path: pathlib.Path, required: list[str]):
    if not path.exists():
        raise DataError(f"{path}: ファイルがありません")
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in required + META_COLS if c not in (reader.fieldnames or [])]
        if missing:
            raise DataError(f"{path.name}: 列がありません: {', '.join(missing)}")
        for i, rec in enumerate(reader, start=2):
            yield f"{path.name} {i}行目", rec


def load_dataset(folder: pathlib.Path) -> Dataset:
    ds = Dataset()
    seen = set()
    for where, r in _read(folder / "monthly_business.csv", ["年月", "事業コード", "売上高", "売上原価"]):
        code = r["事業コード"].strip()
        if code not in BUSINESSES:
            raise DataError(f"{where}: 事業コード '{code}' は未定義です")
        key = (_month(r["年月"], where), code)
        if key in seen:
            raise DataError(f"{where}: {key[0]} {code} が重複しています")
        seen.add(key)
        rev, cost = _int(r["売上高"], where), _int(r["売上原価"], where)
        if rev < 0 or cost < 0:
            raise DataError(f"{where}: 売上高・売上原価はマイナスにできません（返品等は備考で別管理）")
        ds.business.append(Row(key, {"売上高": rev, "売上原価": cost}, *_meta(r, where)))

    seen = set()
    for where, r in _read(folder / "monthly_sga.csv", ["年月", "販管費"]):
        key = (_month(r["年月"], where),)
        if key in seen:
            raise DataError(f"{where}: {key[0]} が重複しています")
        seen.add(key)
        ds.sga.append(Row(key, {"販管費": _int(r["販管費"], where)}, *_meta(r, where)))

    for where, r in _read(folder / "cash.csv", ["基準日", "現預金残高"]):
        ds.cash.append(Row((_date(r["基準日"], where),),
                           {"現預金残高": _int(r["現預金残高"], where)}, *_meta(r, where)))

    for where, r in _read(folder / "targets.csv", ["項目", "値"]):
        ds.targets[r["項目"].strip()] = Row((r["項目"].strip(),), {"値": r["値"].strip()}, *_meta(r, where))
    for need in ("年商目標", "目標期限", "現預金安全ライン月数"):
        if need not in ds.targets:
            raise DataError(f"targets.csv: 項目 '{need}' がありません")
    return ds


# ---------------------------------------------------------------- 計算

def month_range(end: str, n: int) -> list[str]:
    y, m = map(int, end.split("-"))
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def months_between(start: str, end: str) -> int:
    """start の翌月から end までの月数（start=2026-11, end=2029-12 → 37）。"""
    y1, m1 = map(int, start.split("-"))
    y2, m2 = map(int, end.split("-"))
    return (y2 - y1) * 12 + (m2 - m1)


def analyze(ds: Dataset, as_of: dt.date) -> dict:
    as_of_month = as_of.strftime("%Y-%m")
    # 締め済みの月 = as_of の月より前のデータがある最新月
    months = sorted({r.key[0] for r in ds.business if r.key[0] < as_of_month})
    if not months:
        raise DataError(f"{as_of} より前の月次データがありません")
    latest = months[-1]
    window = month_range(latest, 12)

    biz = {(r.key[0], r.key[1]): r for r in ds.business}
    sga = {r.key[0]: r for r in ds.sga}

    missing = [(m, c) for m in window for c in BUSINESSES if (m, c) not in biz]
    missing_sga = [m for m in window if m not in sga]

    per_biz = {}
    for c in BUSINESSES:
        rows = [biz[(m, c)] for m in window if (m, c) in biz]
        rev = sum(r.values["売上高"] for r in rows)
        cost = sum(r.values["売上原価"] for r in rows)
        per_biz[c] = dict(
            売上高=rev, 売上原価=cost, 粗利益=rev - cost,
            粗利率=(rev - cost) / rev if rev else None,
            月数=len(rows),
            最新月売上=biz[(latest, c)].values["売上高"] if (latest, c) in biz else None,
        )

    monthly = []
    for m in window:
        rows = [biz[(m, c)] for c in BUSINESSES if (m, c) in biz]
        rev = sum(r.values["売上高"] for r in rows)
        gp = rev - sum(r.values["売上原価"] for r in rows)
        s = sga[m].values["販管費"] if m in sga else None
        monthly.append(dict(
            年月=m, 売上高=rev, 粗利益=gp, 販管費=s,
            # 事業データに欠けがある月は営業利益が過小になるため計算しない
            営業利益=(gp - s) if s is not None and len(rows) == len(BUSINESSES) else None,
            欠け=len(BUSINESSES) - len(rows),
        ))

    ttm_rev = sum(v["売上高"] for v in per_biz.values())
    ttm_gp = sum(v["粗利益"] for v in per_biz.values())
    ttm_sga = sum(sga[m].values["販管費"] for m in window if m in sga)
    ttm_op = ttm_gp - ttm_sga if not missing_sga else None

    # 現預金
    cash_rows = sorted((r for r in ds.cash if r.key[0] <= as_of), key=lambda r: r.key[0])
    cash = cash_rows[-1] if cash_rows else None
    cash_trend = [(r.key[0], r.values["現預金残高"]) for r in cash_rows[-4:]]
    # 現預金の増減と、同じ期間の営業利益の合計を比べる（利益と資金のずれの検出）
    cash_vs_profit = None
    if len(cash_trend) >= 2:
        first, last = cash_trend[0], cash_trend[-1]
        span = [m for m in window if first[0].strftime("%Y-%m") < m <= last[0].strftime("%Y-%m")]
    recent = [m for m in window[-3:] if m in sga]
    avg_sga3 = sum(sga[m].values["販管費"] for m in recent) / len(recent) if recent else None
    op3 = [x["営業利益"] for x in monthly[-3:] if x["営業利益"] is not None and x["欠け"] == 0]
    avg_op3 = sum(op3) / len(op3) if op3 else None
    if len(cash_trend) >= 2 and span:
        mo = {x["年月"]: x for x in monthly}
        ops = [mo[m]["営業利益"] for m in span if m in mo]
        if ops and None not in ops:
            cash_vs_profit = dict(期間=f"{span[0]}〜{span[-1]}", 現預金増減=last[1] - first[1], 営業利益合計=sum(ops))
    safety = float(ds.targets["現預金安全ライン月数"].values["値"])
    cash_months = (cash.values["現預金残高"] / avg_sga3) if cash and avg_sga3 else None
    runway = None
    if cash and avg_op3 is not None and avg_op3 < 0:
        runway = cash.values["現預金残高"] / -avg_op3

    # 決算年度（決算月が分かる場合）：期首月から最新月までの累計売上
    fy = None
    if "決算月" in ds.targets:
        end_m = int(ds.targets["決算月"].values["値"])
        ly, lm = map(int, latest.split("-"))
        start_m = end_m % 12 + 1
        start_y = ly if lm >= start_m else ly - 1
        fy_start = f"{start_y:04d}-{start_m:02d}"
        fy_end_y = start_y + (1 if end_m < start_m else 0)
        fy_months = [m for m in month_range(latest, 12) if m >= fy_start]
        fy_rev = sum(biz[(m, c)].values["売上高"] for m in fy_months for c in BUSINESSES if (m, c) in biz)
        fy_missing = [(m, c) for m in fy_months for c in BUSINESSES if (m, c) not in biz]
        fy = dict(期首=fy_start, 期末=f"{fy_end_y:04d}-{end_m:02d}", 経過月数=len(fy_months),
                  累計売上=fy_rev, 欠け=len(fy_missing))

    # 目標
    target = int(ds.targets["年商目標"].values["値"])
    deadline = dt.date.fromisoformat(ds.targets["目標期限"].values["値"])
    remain = months_between(latest, deadline.strftime("%Y-%m"))
    req_cagr = None
    if ttm_rev > 0 and remain > 0:
        req_cagr = (target / ttm_rev) ** (12 / remain) - 1

    # データ品質
    all_rows = ds.business + ds.sga + ds.cash + list(ds.targets.values())
    kinds = {}
    for r in all_rows:
        kinds[r.kind] = kinds.get(r.kind, 0) + 1
    as_of_dt = dt.datetime.combine(as_of, dt.time(23, 59))
    stale = sorted({r.source for r in all_rows if (as_of_dt - r.updated).days > STALE_DAYS})
    oldest_update = min(r.updated for r in all_rows)
    newest_update = max(r.updated for r in all_rows)
    cash_gap = (dt.date.fromisoformat(latest + "-01").replace(day=28) - cash.key[0]).days if cash else None

    return dict(
        as_of=as_of, latest=latest, window=window,
        per_biz=per_biz, monthly=monthly,
        ttm=dict(売上高=ttm_rev, 粗利益=ttm_gp, 販管費=ttm_sga, 営業利益=ttm_op,
                 粗利率=ttm_gp / ttm_rev if ttm_rev else None),
        cash=cash, avg_sga3=avg_sga3, avg_op3=avg_op3, cash_months=cash_months,
        runway=runway, safety=safety, cash_gap=cash_gap,
        cash_trend=cash_trend, cash_vs_profit=cash_vs_profit,
        fy=fy, target=target, deadline=deadline, remain=remain, req_cagr=req_cagr,
        progress=ttm_rev / target if target else None,
        missing=missing, missing_sga=missing_sga, kinds=kinds, stale=stale,
        has_sample=kinds.get("仮", 0) > 0,
        oldest_update=oldest_update, newest_update=newest_update,
        targets=ds.targets,
    )


# ---------------------------------------------------------------- 出力

def yen(v) -> str:
    return "★データなし" if v is None else f"{round(v):,}円"


def pct(v) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def concerns(a: dict) -> list[str]:
    out = []
    if a["cash_months"] is not None and a["cash_months"] < a["safety"]:
        out.append(f"【計算】現預金 {yen(a['cash'].values['現預金残高'])} は、月平均販管費（直近3ヶ月）の "
                   f"{a['cash_months']:.1f}ヶ月分で、安全ライン {a['safety']:.0f}ヶ月分を下回っています。")
    if a["runway"] is not None:
        out.append(f"【推測】直近3ヶ月の営業赤字が続くと、約 {a['runway']:.1f}ヶ月で現預金が尽きる計算です"
                   "（営業利益と現金の出入りは一致しないため目安）。")
    cvp = a.get("cash_vs_profit")
    if cvp and cvp["現預金増減"] < 0 and cvp["営業利益合計"] >= 0:
        out.append(f"【事実】{cvp['期間']} に現預金は {yen(-cvp['現預金増減'])} 減りましたが、同じ期間の営業利益は "
                   f"{yen(cvp['営業利益合計'])}（黒字）です。【推測】売掛金の回収遅れ・借入返済・設備支出・納税などが"
                   "考えられます。freee の貸借対照表と口座明細で確認が必要です。")
    if a["ttm"]["営業利益"] is not None and a["ttm"]["営業利益"] < 0:
        out.append(f"【事実】直近12ヶ月の営業利益は {yen(a['ttm']['営業利益'])}（赤字）です。")
    if a["req_cagr"] is not None and a["req_cagr"] > 0.5:
        out.append(f"【計算】年商目標まで、売上を年 {pct(a['req_cagr'])} のペースで伸ばし続ける必要があります。")
    if a["missing"]:
        out.append(f"【事実】月次データの欠けが {len(a['missing'])} 件あり、売上は実際より少なく表示されている可能性があります。")
    return out or ["【事実】しきい値を超える懸念はありません。"]


def render(a: dict, saved_to: str | None = None) -> str:
    L = []
    w = L.append
    title_tag = "（仮データ）" if a["has_sample"] else ""
    w(f"# 月次経営レポート {a['as_of']}{title_tag}")
    w("")
    w(f"- 作成：01 AI経営管理担当（tools/keiei/report.py 試作版）／ 確認：00 AI統括責任者")
    w(f"- 対象期間：{a['window'][0]} 〜 {a['latest']}（直近12ヶ月）／ 基準日：{a['as_of']}")
    w(f"- データ更新日時：{a['oldest_update']:%Y-%m-%d %H:%M} 〜 {a['newest_update']:%Y-%m-%d %H:%M}（JST）")
    if a["has_sample"]:
        w("")
        w("> ⚠ **仮データを含みます。** このレポートの数字は動作確認用の架空の値で、株式会社Switchの実績ではありません。")
        w(f"> データ区分の件数：" + "、".join(f"{k} {v}件" for k, v in sorted(a["kinds"].items())))
    w("")

    t = a["ttm"]
    w("## 1. 本日の最重要事項")
    w(f"- 【事実】直近12ヶ月の売上 {yen(t['売上高'])}。年商目標 {yen(a['target'])} に対して {pct(a['progress'])}。")
    if a.get("fy"):
        f = a["fy"]
        note = f"、データ欠け {f['欠け']}件" if f["欠け"] else ""
        w(f"- 【事実】今期（{f['期首']}〜{f['期末']}決算）の累計売上 {yen(f['累計売上'])}（{f['経過月数']}ヶ月分{note}）。")
    w(f"- 【計算】目標期限 {a['deadline']} まで残り {a['remain']}ヶ月。必要な売上の伸び：年 {pct(a['req_cagr'])}（複利）。")
    if a["cash"]:
        cm = f"{a['cash_months']:.1f}ヶ月分" if a["cash_months"] is not None else "★計算不可"
        w(f"- 【事実】現預金 {yen(a['cash'].values['現預金残高'])}（{a['cash'].key[0]}時点）。【計算】月平均販管費の {cm}。")
    else:
        w("- 【事実】現預金：★データなし")
    w("")
    w("## 2. 売上・資金繰りに関する懸念")
    for c in concerns(a):
        w(f"- {c}")
    w("")
    w("## 3. 完了した業務")
    w(f"- 直近12ヶ月（{a['window'][0]}〜{a['latest']}）の事業別売上・粗利益、全社営業利益、現預金を集計")
    w("- データの欠け・古さ・仮データの確認")
    w("")
    w("## 4. 進行中の業務")
    w("- freee 実データへの接続（読み取りのみ）の準備")
    w("")
    w("## 5. 代表の判断が必要な事項")
    if not a.get("fy"):
        w("- 決算月（決算年度の累計売上を出すため）")
    w("- 「年商1億円」を決算年度で見るか、直近12ヶ月で見るか（本レポートは直近12ヶ月を主に、決算年度の累計も併記）")
    if a["targets"]["現預金安全ライン月数"].kind == "仮":
        w(f"- 現預金の安全ライン（現在は仮に {a['safety']:.0f}ヶ月分）")
    if a["missing"]:
        w("- 欠けている月次データの確認（下記「データ品質」参照）")
    w("")
    w("## 6. 次に実施する業務")
    w("- 代表の回答を受けて、freee から事業別の月次数値を取得し、本レポートを実データで作成")
    w("")
    w("## 7. 成果物の保存先")
    w(f"- {saved_to}" if saved_to else "- （未保存：画面表示のみ）")
    w("")

    w("---")
    w("")
    w("## 付録A 全社の数字（直近12ヶ月）")
    w("")
    w("| 区分 | 金額 | 計算方法 |")
    w("|---|---:|---|")
    w(f"| 売上高 | {yen(t['売上高'])} | 6事業の売上高の合計 |")
    w(f"| 粗利益 | {yen(t['粗利益'])} | 売上高 − 売上原価（粗利率 {pct(t['粗利率'])}） |")
    w(f"| 販管費 | {yen(t['販管費'])} | 販売費及び一般管理費の合計 |")
    if t["営業利益"] is None:
        op_note = f"販管費の欠け {len(a['missing_sga'])}ヶ月のため計算しない"
    elif a["missing"]:
        op_note = f"粗利益 − 販管費（※売上データの欠け {len(a['missing'])}件あり、実際と異なる可能性）"
    else:
        op_note = "粗利益 − 販管費"
    w(f"| 営業利益 | {yen(t['営業利益'])} | {op_note} |")
    w(f"| 現預金 | {yen(a['cash'].values['現預金残高'] if a['cash'] else None)} | "
      f"{a['cash'].key[0] if a['cash'] else '—'} 時点の残高（利益とは別物） |")
    w("")
    if a["cash_trend"]:
        w("**現預金の推移**")
        w("")
        w("| 基準日 | 現預金残高 | 前回比 |")
        w("|---|---:|---:|")
        prev = None
        for d, v in a["cash_trend"]:
            diff = "—" if prev is None else f"{v - prev:+,}円"
            w(f"| {d} | {yen(v)} | {diff} |")
            prev = v
        w("")
    w("## 付録B 事業別（直近12ヶ月）")
    w("")
    w("| 事業 | 売上高 | 構成比 | 粗利益 | 粗利率 | 最新月売上 | データ月数 |")
    w("|---|---:|---:|---:|---:|---:|---:|")
    for c, name in BUSINESSES.items():
        b = a["per_biz"][c]
        share = b["売上高"] / t["売上高"] if t["売上高"] else None
        w(f"| {name} | {yen(b['売上高'])} | {pct(share)} | {yen(b['粗利益'])} | {pct(b['粗利率'])} | "
          f"{yen(b['最新月売上'])} | {b['月数']}/12 |")
    w("")
    w("## 付録C 月次推移（全社）")
    w("")
    w("| 年月 | 売上高 | 粗利益 | 販管費 | 営業利益 | 欠け |")
    w("|---|---:|---:|---:|---:|---:|")
    for m in a["monthly"]:
        w(f"| {m['年月']} | {yen(m['売上高'])} | {yen(m['粗利益'])} | {yen(m['販管費'])} | "
          f"{yen(m['営業利益']) if m['欠け'] == 0 else '★欠けあり'} | {m['欠け'] or ''} |")
    w("")
    w("## 付録D データ品質")
    w("")
    if a["missing"]:
        w("- 欠けている月次データ（0円として扱わず、合計から除外）：")
        for m, c in a["missing"]:
            w(f"  - {m} {BUSINESSES[c]}（{c}）")
    else:
        w("- 月次データの欠け：なし")
    if a["missing_sga"]:
        w(f"- 販管費の欠け：{', '.join(a['missing_sga'])}")
    w(f"- {STALE_DAYS}日より古いデータ：" + ("、".join(a["stale"]) if a["stale"] else "なし"))
    if a["cash_gap"] is not None and a["cash_gap"] > 31:
        w(f"- 現預金残高の基準日が最新月より {a['cash_gap']}日以上古い可能性があります")
    w("")
    w("## 付録E 根拠（出典と更新日時）")
    w("")
    w("| データ | 出典 | 区分 | 更新日時 |")
    w("|---|---|---|---|")
    for k, r in a["targets"].items():
        w(f"| {k}（{r.values['値']}） | {r.source} | {r.kind} | {r.updated:%Y-%m-%d %H:%M} |")
    if a["cash"]:
        r = a["cash"]
        w(f"| 現預金残高 | {r.source} | {r.kind} | {r.updated:%Y-%m-%d %H:%M} |")
    w("| 月次売上・原価・販管費 | data/ 配下のCSV（各行に出典を記録） | 上記件数参照 | 上記の更新日時の範囲 |")
    w("")
    return "\n".join(L)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="AI経営管理担当：月次経営レポート（試作版）")
    p.add_argument("--data", required=True, help="CSVのフォルダ（例：data/sample）")
    p.add_argument("--as-of", default=dt.date.today().isoformat(), help="基準日 YYYY-MM-DD")
    p.add_argument("--out", help="出力先 .md（省略時は画面に表示）")
    args = p.parse_args(argv)
    try:
        ds = load_dataset(pathlib.Path(args.data))
        report = render(analyze(ds, dt.date.fromisoformat(args.as_of)), saved_to=args.out)
    except DataError as e:
        print(f"データエラー: {e}", file=sys.stderr)
        return 2
    if args.out:
        out = pathlib.Path(args.out)
        if out.exists():
            print(f"既存ファイルは上書きしません: {out}", file=sys.stderr)
            return 3
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report + "\n", encoding="utf-8")
        print(f"保存しました: {out}")
    else:
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
