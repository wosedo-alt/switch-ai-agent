"""朝の確認ボード用データ作成の動作確認（仮データ使用）。"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "asa"))
import build_board  # noqa: E402


def test_build_outputs_all_datasets(tmp_path):
    md = tmp_path / "asa.md"
    assert build_board.main(["--data", str(ROOT / "data" / "sample"), "--as-of", "2026-12-18",
                             "--out-dir", str(tmp_path), "--md", str(md)]) == 0
    for name in ["kpi", "concerns", "tasks", "approvals", "staff"]:
        doc = json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8"))
        assert isinstance(doc["rows"], list) and doc["rows"]
        assert doc["meta"][0]["type"] == "code"
    kpi = json.loads((tmp_path / "kpi.json").read_text(encoding="utf-8"))["rows"][0]
    assert kpi["データ区分"] == "仮データ"
    assert "仮データ" in md.read_text(encoding="utf-8").splitlines()[0]


def test_staff_has_all_nine():
    staff = build_board.read_staff(ROOT / "docs" / "jd")
    assert [s["No"] for s in staff] == [f"{i:02d}" for i in range(9)]


def test_overdue_and_approval_state(tmp_path):
    import datetime as dt
    tasks = build_board.read_tasks(ROOT / "workspace" / "tasks" / "tasks.csv", dt.date(2026, 12, 25))
    over = {t["タスクID"]: t["期限超過"] for t in tasks}
    assert over["T-20261218-01"] == "はい"      # 期限 2026-12-18、未完了
    assert over["T-20261218-03"] == "いいえ"    # 期限なし
    p = tmp_path / "A-20261218-09_x.md"
    p.write_text("## お願いしたいこと（1行）\nテスト\n\n## 代表の判断（代表が記入）\n- [x] 承認　- [ ] 却下\n", encoding="utf-8")
    assert build_board.read_approvals(tmp_path)[0]["状態"] == "承認済"
