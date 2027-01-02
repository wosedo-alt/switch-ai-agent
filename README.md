# switch-ai-agent
Switch AI Agent / Codex Skills

---

## 株式会社Switch AI事業部

株式会社SwitchのAI社員（00 AI統括責任者 〜 08 AI補助金担当）の業務ルール・手順・ツールです。

| まず読む | 内容 |
|---|---|
| [CLAUDE.md](CLAUDE.md) | 会社共通の業務ルール（Claude Code） |
| [AGENTS.md](AGENTS.md) | Codex 向け共通ルール |
| [docs/00_構築計画.md](docs/00_構築計画.md) | 構築計画と代表確認事項 |
| [docs/01_組織と指示系統.md](docs/01_組織と指示系統.md) | 組織図・業務の流れ |
| [docs/02_朝の確認ボード.md](docs/02_朝の確認ボード.md) | 代表の毎朝の確認ボード |
| [docs/04_毎朝の割り振り.md](docs/04_毎朝の割り振り.md) | 毎朝の割り振りの手順と担当表（`/asa`） |
| [docs/05_プロジェクト管理.md](docs/05_プロジェクト管理.md) | 経緯・未決事項・主要リンク |
| [docs/07_秘書くん連携.md](docs/07_秘書くん連携.md) | ChatGPT「秘書くん」からの依頼の受け取りと返し方 |
| [docs/08_6担当の業務フロー.md](docs/08_6担当の業務フロー.md) | 6担当（統括・営業・情報収集・経理・反対意見／監査・秘書）の毎日の流れ |
| [docs/jd/](docs/jd/) | AI社員の職務記述書 |
| [.claude/agents/](.claude/agents/) | AI専門担当者（サブエージェント）定義 |
| [templates/](templates/) | 代表指示・タスク・承認待ち・日報・代表報告 |
| [workspace/](workspace/) | 日々の業務記録 |

```bash
# 月次経営レポート（仮データ）
python3 tools/keiei/report.py --data data/sample --as-of 2026-12-18
# テスト
python3 -m pytest -q
```

`data/sample/` は動作確認用の**仮データ**で、実際の会社の数値ではありません。
