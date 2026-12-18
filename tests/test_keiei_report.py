"""AI経営管理担当 レポートツールの動作確認テスト（仮データ使用）。"""
import csv
import datetime as dt
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "keiei"))
import report  # noqa: E402

SAMPLE = ROOT / "data" / "sample"
AS_OF = dt.date(2026, 12, 18)


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(SAMPLE, d)
    return d


def rewrite(path, fn):
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        fields = list(rows[0].keys())
    rows = fn(rows)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def test_sample_totals_are_separated():
    a = report.analyze(report.load_dataset(SAMPLE), AS_OF)
    t = a["ttm"]
    assert a["latest"] == "2026-11"
    assert t["粗利益"] == t["売上高"] - sum(b["売上原価"] for b in a["per_biz"].values())
    assert t["営業利益"] == t["粗利益"] - t["販管費"]
    assert a["cash"].values["現預金残高"] == 4_300_000  # 現預金は利益と別に取得
    assert a["has_sample"] is True


def test_missing_month_is_not_filled_with_zero():
    a = report.analyze(report.load_dataset(SAMPLE), AS_OF)
    assert ("2026-11", "CAFE") in a["missing"]
    assert a["per_biz"]["CAFE"]["月数"] == 11
    assert a["per_biz"]["CAFE"]["最新月売上"] is None
    nov = a["monthly"][-1]
    assert nov["営業利益"] is None  # 欠けのある月は営業利益を出さない


def test_report_marks_sample_data_and_has_seven_sections():
    text = report.render(report.analyze(report.load_dataset(SAMPLE), AS_OF))
    assert "仮データを含みます" in text.splitlines()[6] or "仮データを含みます" in text[:600]
    for i, h in enumerate(["本日の最重要事項", "売上・資金繰りに関する懸念", "完了した業務", "進行中の業務",
                           "代表の判断が必要な事項", "次に実施する業務", "成果物の保存先"], start=1):
        assert f"## {i}. {h}" in text


def test_cash_warning_below_safety_line():
    a = report.analyze(report.load_dataset(SAMPLE), AS_OF)
    assert a["cash_months"] < a["safety"]
    assert any("安全ライン" in c for c in report.concerns(a))


def test_required_growth_rate():
    a = report.analyze(report.load_dataset(SAMPLE), AS_OF)
    assert a["remain"] == 37  # 2026-11 → 2029-12
    expected = (100_000_000 / a["ttm"]["売上高"]) ** (12 / 37) - 1
    assert a["req_cagr"] == pytest.approx(expected)


def test_no_sample_flag_for_actual_data(data):
    for name in ["monthly_business.csv", "monthly_sga.csv", "cash.csv", "targets.csv"]:
        rewrite(data / name, lambda rows: [{**r, "データ区分": "実績", "出典": "テスト"} for r in rows])
    text = report.render(report.analyze(report.load_dataset(data), AS_OF))
    assert "仮データを含みます" not in text


def test_missing_source_is_rejected(data):
    rewrite(data / "cash.csv", lambda rows: [{**rows[0], "出典": ""}] + rows[1:])
    with pytest.raises(report.DataError, match="出典"):
        report.load_dataset(data)


def test_blank_amount_is_rejected(data):
    rewrite(data / "monthly_sga.csv", lambda rows: [{**rows[0], "販管費": ""}] + rows[1:])
    with pytest.raises(report.DataError, match="金額が空"):
        report.load_dataset(data)


def test_duplicate_row_is_rejected(data):
    rewrite(data / "monthly_business.csv", lambda rows: rows + [rows[0]])
    with pytest.raises(report.DataError, match="重複"):
        report.load_dataset(data)


def test_missing_sga_disables_operating_profit(data):
    rewrite(data / "monthly_sga.csv", lambda rows: rows[:-1])
    a = report.analyze(report.load_dataset(data), AS_OF)
    assert a["ttm"]["営業利益"] is None
    assert "★データなし" in report.render(a)


def test_cli_does_not_overwrite(tmp_path):
    out = tmp_path / "r.md"
    assert report.main(["--data", str(SAMPLE), "--as-of", "2026-12-18", "--out", str(out)]) == 0
    first = out.read_text(encoding="utf-8")
    assert str(out) in first
    assert report.main(["--data", str(SAMPLE), "--as-of", "2026-12-18", "--out", str(out)]) == 3
    assert out.read_text(encoding="utf-8") == first



def test_cash_vs_profit_skipped_when_month_incomplete():
    # 2026-11 は CAFE が欠けており営業利益が出せないため、比較しない
    a = report.analyze(report.load_dataset(SAMPLE), AS_OF)
    assert a["cash_vs_profit"] is None


def test_cash_decline_with_profit_is_flagged(data):
    def add_cafe(rows):
        r = next(x for x in rows if x["年月"] == "2026-10" and x["事業コード"] == "CAFE")
        return rows + [{**r, "年月": "2026-11"}]
    rewrite(data / "monthly_business.csv", add_cafe)
    a = report.analyze(report.load_dataset(data), AS_OF)
    cvp = a["cash_vs_profit"]
    assert cvp["現預金増減"] == -900_000  # 2026-09-30 → 2026-11-30
    assert cvp["営業利益合計"] > 0
    assert any("現預金は" in c and "黒字" in c for c in report.concerns(a))


def test_fiscal_year_from_january_close():
    a = report.analyze(report.load_dataset(SAMPLE), AS_OF)
    f = a["fy"]
    assert (f["期首"], f["期末"], f["経過月数"]) == ("2026-02", "2027-01", 10)
    biz = report.load_dataset(SAMPLE).business
    assert f["累計売上"] == sum(r.values["売上高"] for r in biz if "2026-02" <= r.key[0] <= "2026-11")
    assert a["safety"] == 6
