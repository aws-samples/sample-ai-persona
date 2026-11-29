# ローカル開発ガイド

コードのカスタマイズやローカルでの動作確認を行う場合の手順です。

## 前提条件

- Python 3.13+、[uv](https://docs.astral.sh/uv/)
- バックエンドリソース（DynamoDB、S3、AgentCore Memory）がAWS CDKで構築済み
- AWS認証情報（Bedrock、DynamoDB、S3へのアクセス）

## セットアップ

```bash
# 1. 依存関係のインストール
uv sync

# 2. DuckDB httpfs 拡張の事前インストール（S3 上のデータを扱う場合のみ必須）
#    アプリは実行時に拡張をダウンロードしない（閉域対応の前提）。コンテナは
#    ビルド時に組込済みだが、ローカルでは以下を一度だけ実行して事前導入する。
uv run python -c "import duckdb; c=duckdb.connect(); c.execute('INSTALL httpfs'); c.close()"

# 3. 環境変数を設定（.env.exampleを参考に実際の値を記入）
cp .env.example .env
# .env を編集してAWSリソース名等を設定
# AUTH_MODE=local は必須（未設定だと起動しない）

# 4. Tailwind CSSビルド（Tailwind のクラスを足したときだけ。下の注記を参照）
./scripts/build-css.sh --minify

# 5. アプリケーション起動
uv run python run_htmx.py
```

ブラウザで http://localhost:8000 にアクセス

> **Tailwind CSS のビルド:** ビルド済みの `web/static/css/tailwind.css` はリポジトリに入っているため、テンプレートに Tailwind のクラスを足したときだけビルドが要ります。`build-css.sh` はリポジトリ直下の `tailwindcss`（スタンドアロン版の実行ファイル。`.gitignore` で除外）を使います。ないと `Error: tailwindcss binary not found` で止まるので、[Tailwind CSS のリリース](https://github.com/tailwindlabs/tailwindcss/releases) から v3 系（設定は `tailwind.config.js`）の手元の OS 用のファイルを取得し、`tailwindcss` という名前でリポジトリ直下に置いて実行権限を付けます（例: `chmod +x tailwindcss`）。ビルドした CSS はコミットします。

> **ログイン:** `AUTH_MODE=local` では、画面を開くと開発用の利用者（既定はロール `member`）で自動的にログインします。名前・ロール・グループは `.env` の `LOCAL_DEV_USER_*` で変えられます（`.env.example` 参照）。
>
> **テーブル名:** CDK でデプロイしたテーブルを手元から使う場合は、`PERSONAS_TABLE_NAME` などテーブルごとの名前を `.env` に書きます（`.env.example` 参照）。

> **マスアンケートの実行:** アンケートはデプロイした Step Functions のステートマシンで実行します。手元では `SURVEY_STATE_MACHINE_ARN` を空のままにするのが既定で、テンプレートの作成やデータセットの登録はできますが、アンケートの作成は「この環境ではアンケートを実行できません」で止まります（`.env.example` 参照）。

> **httpfs について:** マスアンケート（S3 上の Parquet）や S3 データセットの
> `analyze_dataset` は DuckDB の httpfs 拡張を使います。手順 2 を実行していないと
> 起動後の S3 アクセス時に `LOAD httpfs` が失敗します。ローカルの CSV 分析だけを
> 試す場合は httpfs は不要です（S3 パスのときだけ LOAD します）。拡張は
> `~/.duckdb/extensions/` に保存され、一度導入すれば再実行は不要です。

## テスト

```bash
uv sync --extra dev
uv run pytest                          # 全テスト
uv run pytest -m unit                  # 単体テスト（マーカー指定）
uv run pytest -m integration           # 統合テスト（マーカー指定）
uv run pytest -m api                   # APIテスト（マーカー指定）
uv run pytest -m ui                    # 画面の部品のテスト（Playwright + axe-core）
uv run pytest -m infra                 # デプロイのスクリプト・起動設定のテスト（tests/infra/）
uv run pytest --cov=src --cov-report=html  # カバレッジ付き
```

画面の部品のテスト（`ui`）は、ヘッドレスの Chromium で部品の画面を読み込み、キー操作・フォーカス・
読み上げ領域と axe-core（WCAG 2.1 AA）の違反を確かめます。アプリの起動や AWS は使いません。
初回だけ Chromium を入れてください（E2E と同じ手順です）。

```bash
uv run playwright install chromium
```

Chromium が入っていない手元では `ui` のテストは skip されます（理由に上のコマンドが出ます）。
CI（環境変数 `CI` がある）では skip せずに失敗します。

## リント・型チェック

```bash
uv run ruff check .          # リント
uv run ruff check --fix .    # 自動修正
uv run mypy src/ web/        # 型チェック
```

## プロジェクト構造

```
ai-persona-system/
├── run_htmx.py             # 起動スクリプト
├── web/                    # フロントエンド
│   ├── main.py            # FastAPIアプリケーション
│   ├── routers/           # APIルーター（persona, persona_advanced, discussion, interview, survey, settings, sharing, auth, api）
│   ├── templates/         # Jinja2テンプレート
│   └── static/            # 静的ファイル（CSS/JS）
├── src/
│   ├── managers/          # ビジネスロジック層
│   │   ├── advanced_generation/  # 高度な生成（ベータ）のワークフロー
│   │   ├── components/   # 複数Managerが共有するビジネスワークフローの部品（権限・共有・モデル選択等）
│   │   ├── shared/       # 複数Managerが共有するユーティリティ（file_utils, document_loader等）
│   │   ├── auth_manager.py              # ログイン・セッション
│   │   ├── sharing_manager.py           # グループへの共有
│   │   ├── source_upload_manager.py     # 高度な生成の元ファイルのアップロード
│   │   ├── persona_manager.py           # ペルソナCRUD・検索
│   │   ├── persona_generation_manager.py # ペルソナ生成ワークフロー
│   │   ├── persona_memory_manager.py    # 長期記憶（AgentCore Memory）管理
│   │   ├── discussion_manager.py        # 簡易議論の実行・インサイト抽出
│   │   ├── agent_discussion_manager.py  # エージェント駆動議論（しっかり議論）
│   │   ├── interview_manager.py         # リアルタイムインタビュー
│   │   ├── survey_template_manager.py   # テンプレートCRUD + AI設問生成
│   │   ├── survey_dataset_manager.py    # データセット管理 + DWH連携
│   │   ├── survey_execution_manager.py  # アンケートの作成（待ちに入れる）・削除
│   │   ├── survey_run_manager.py        # 進行役（待ちのアンケートを Step Functions で実行）
│   │   ├── survey_analysis_manager.py   # ビジュアル分析 + インサイトレポート
│   │   ├── report_manager.py            # レポート生成（議論・インタビュー）
│   │   ├── dataset_manager.py           # 行動データ管理
│   │   └── file_manager.py, settings_manager.py, job_manager.py
│   ├── services/          # 外部サービス連携層
│   │   ├── ai_service.py              # Bedrock Converse/Invoke API
│   │   ├── agent_service.py           # Strands Agent SDK操作
│   │   ├── stores/                    # DynamoDB のテーブルごとの読み書き（persona_store.py など）
│   │   ├── cognito/                   # Cognito のログイン（OIDC・閉域のログイン）
│   │   ├── memory/                    # AgentCore Memory（長期記憶）
│   │   ├── dataset_analysis/          # データセット分析ツール（analyze_dataset）
│   │   ├── knowledge_base/            # ナレッジベースのツール
│   │   ├── sandbox_service.py         # 分析の実行環境（AgentCore Code Interpreter）
│   │   ├── s3_service.py              # S3操作
│   │   ├── survey_batch_service.py    # DuckDB/Parquet（ペルソナの抽出・CSV）
│   │   ├── survey_runner_service.py   # Step Functions の実行と survey-runs/ の読み書き
│   │   ├── data_agent_service.py      # DWHエージェントツール
│   │   └── service_factory.py         # DI用シングルトンファクトリー
│   ├── prompts/           # プロンプトテンプレート定数・ヘルパー関数
│   ├── models/            # データモデル（イミュータブル、標準ライブラリのみ依存）
│   └── config.py          # 設定管理
├── cdk/                   # AWS CDKインフラストラクチャコード
├── tests/                 # テストコード（unit, integration, api, ui, infra, e2e）
├── docs/                  # ドキュメント
├── scripts/               # ユーティリティスクリプト
└── sample_data/           # サンプルデータセット
```

## テスト構成

```
tests/
├── conftest.py        # 共通フィクスチャ（DB、モデル、モック）
├── unit/              # 単体テスト（外部依存をモック）
├── integration/       # 統合テスト（モックDB、AIモック）
├── api/               # APIエンドポイントテスト
├── ui/                # 画面の部品のテスト（Playwright + axe-core、マーカー ui）
├── infra/             # デプロイのスクリプト・起動設定・WAF の検査（偽の aws・npx、マーカー infra）
└── e2e/               # 実画面の回帰テスト（起動中のアプリと実 AWS、手動で -m e2e）
```
