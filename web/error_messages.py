"""
User-facing error wording catalog (presentation layer).

Routers must resolve wording through :func:`user_message_for` and must never
write ``str(e)`` into a response. That keeps diagnostic detail in the logs and
makes ``py/stack-trace-exposure`` structurally impossible; the rule is enforced
mechanically by ``tests/api/test_error_exposure.py``.

The catalog is module-private on purpose: keeping every lookup behind
:func:`user_message_for` means adding a locale dimension later stays confined to
this file, with no change at the call sites.

:func:`toast_response` renders ``ErrorKind.TRANSIENT`` errors as a toast instead
of a body swap, so that the user's input survives a retryable failure
(Issue #117).
"""

import json
import logging
from typing import Any, Callable, TypeVar

from fastapi import Response
from fastapi.responses import JSONResponse

from src.models.errors import CodedError, ErrorCode, ErrorKind
from src.models.password_policy import (
    MAX_PASSWORD_LENGTH,
    PasswordPolicy,
    PasswordRule,
)

logger = logging.getLogger(__name__)

#: ``mark_renderable`` returns the response type it was given as is (so a caller that
#: passed a TemplateResponse is not narrowed to Response).
_ResponseT = TypeVar("_ResponseT", bound=Response)

# Field key -> display label. Managers put the stable key in
# ``context["field"]`` so that only this file holds Japanese labels.
_FIELD_LABELS: dict[str, str] = {
    "name": "ペルソナ名",
    "occupation": "職業",
    "background": "背景",
    "city": "居住都市",
    "values": "価値観",
    "pain_points": "課題・悩み",
    "goals": "目標・願望",
    "tags": "タグ",
    "topic_name": "トピック名",
    "topic_content": "内容",
}

# ErrorCode -> user-facing wording. Values are ``str.format`` templates whose
# placeholders are filled from ``CodedError.context``.
_CATALOG: dict[ErrorCode, str] = {
    ErrorCode.NETWORK_ERROR: (
        "ネットワーク接続エラーが発生しました。接続を確認してください。"
    ),
    ErrorCode.JOB_NOT_FOUND: "ジョブが見つかりません",
    # --- Login ---
    ErrorCode.AUTH_REQUIRED: "ログインしてください",
    ErrorCode.SESSION_EXPIRED: (
        "ログインの有効期限が切れました。再度ログインしてください"
    ),
    ErrorCode.CSRF_FAILED: (
        "要求を確認できなかったため処理できませんでした。"
        "画面を再読み込みしてからやり直してください"
    ),
    ErrorCode.LOOKUP_UNAVAILABLE: (
        "ログイン情報を確認できませんでした。時間をおいて再度お試しください。"
    ),
    ErrorCode.AUTH_CONFIG_INVALID: (
        "ログインの設定が正しくありません。管理者に連絡してください"
    ),
    # --- Closed-network login ---
    ErrorCode.LOGIN_FAILED: "メールアドレスまたはパスワードが違います",
    ErrorCode.LOGIN_RATE_LIMITED: (
        "試行回数が上限に達しました。しばらくしてから再度お試しください"
    ),
    ErrorCode.LOGIN_UNAVAILABLE: (
        "現在ログインできません。時間をおいて再度お試しください"
    ),
    ErrorCode.PASSWORD_POLICY_NOT_MET: "パスワードが条件を満たしていません",
    ErrorCode.PASSWORD_CONFIRMATION_MISMATCH: "確認用のパスワードが一致しません",
    ErrorCode.LOGIN_CHALLENGE_EXPIRED: (
        "時間が経過したため、もう一度ログインしてください"
    ),
    # --- Authorization ---
    ErrorCode.ROLE_REQUIRED: "利用権限がまだありません。管理者に連絡してください",
    ErrorCode.ACCESS_DENIED: "この操作の権限がありません",
    ErrorCode.REQUEST_INVALID: "入力内容を確認してください",
    ErrorCode.HTTP_ERROR: "お探しのページまたは操作が見つかりません",
    # During a reply in the same interview (both sending and saving)
    ErrorCode.CONCURRENT_UPDATE: (
        "応答の途中です。応答が終わってからもう一度操作してください"
    ),
    # --- Sharing with departments ---
    ErrorCode.SHARE_SCOPE_INVALID: "選べないグループが含まれています",
    ErrorCode.SHARE_NO_DEPARTMENT: "所属グループがないため共有できません",
    ErrorCode.SHARE_OWNER_MISSING: "所有者が分からないため共有できません",
    ErrorCode.SHARE_NO_TARGET: "共有先を設定する対象を1件以上選択してください",
    ErrorCode.SHARE_TOO_MANY_TARGETS: (
        "一度に共有先を設定できるのは{max_targets}件までです。選ぶ件数を減らしてください"
    ),
    ErrorCode.SHARE_TOO_MANY_GROUPS: (
        "1つのリソースを共有できるグループは{max_groups}グループまでです"
    ),
    ErrorCode.SHARE_UPDATE_FAILED: (
        "共有先を更新できませんでした。時間をおいて再度お試しください"
    ),
    ErrorCode.GENERATION_CAPACITY_EXCEEDED: (
        "生成するデータ量が大きすぎて処理しきれませんでした。"
        "ペルソナ生成数を減らすか、アップロードするファイルを小さくして再度お試しください。"
    ),
    ErrorCode.REPORT_CAPACITY_EXCEEDED: (
        "分析対象のデータ量が大きすぎてレポートを生成しきれませんでした。"
        "対象を絞るか、議論ログを短くして再度お試しください。"
    ),
    ErrorCode.GENERATION_PERSONA_COUNT_INVALID: (
        "生成するペルソナ数は1〜10の範囲で指定してください"
    ),
    ErrorCode.GENERATION_DATA_DESCRIPTION_REQUIRED: "分析の切り口を入力してください",
    ErrorCode.GENERATION_FILES_REQUIRED: "ファイルが選択されていません",
    ErrorCode.GENERATION_PERSONA_CACHE_EXPIRED: (
        "生成されたペルソナの一時データが期限切れです。お手数ですが再度生成してください。"
    ),
    ErrorCode.GENERATION_RESULT_TOO_LARGE: (
        "生成結果が大きすぎるため保存できません。"
        "人数を減らすか、条件を変えて生成し直してください。"
    ),
    ErrorCode.GENERATION_OPERATION_FAILED: (
        "ペルソナ生成の処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    # --- Advanced generation (beta) ---
    ErrorCode.ADVANCED_GENERATION_UNAVAILABLE: "高度な生成（ベータ）は今は使えません",
    ErrorCode.ADVANCED_GENERATION_BUSY: (
        "高度な生成が混み合っています。しばらく待ってから再度お試しください"
    ),
    # The router shows the running generation's progress with it
    ErrorCode.ADVANCED_GENERATION_ALREADY_RUNNING: (
        "実行中の生成があります。進み具合を表示しました"
    ),
    ErrorCode.UPLOAD_SOURCE_INVALID: (
        "このファイルは使えません。CSV・TSV か、PDF・Word（.docx）・テキスト"
        "（.txt・.md）の文書を上げてください"
    ),
    ErrorCode.UPLOAD_TOO_LARGE: (
        "上げられません: 1 ファイル {max_size_mb}MB までです。分けて上げてください"
    ),
    ErrorCode.UPLOAD_TOO_MANY_FILES: (
        "上げられません: 上げたまま持てるのは {max_files} ファイルまでです"
    ),
    ErrorCode.UPLOAD_NOT_FOUND: (
        "アップロードが見つかりません。もう一度ファイルを上げてください"
    ),
    ErrorCode.GENERATION_SOURCE_NOT_FOUND: (
        "選んだファイルが見つからないか、まだ準備OK になっていません"
    ),
    # --- Advanced generation (beta): deletion and refresh ---
    ErrorCode.SOURCE_FILE_IN_USE: (
        "このファイルは生成に使われています。生成が終わってから消してください"
    ),
    ErrorCode.SOURCE_EMPTY_COLUMN_NAME: (
        "1 行目に空の列名があります。列名を入れて保存し直してください"
    ),
    ErrorCode.SOURCE_DUPLICATE_COLUMN_NAME: (
        "1 行目に同じ列名が 2 つ以上あります。列名を別々にして保存し直してください"
    ),
    ErrorCode.SOURCE_ENCODING_UNKNOWN: (
        "文字コードを判定できませんでした。UTF-8 で保存し直してください"
    ),
    ErrorCode.SOURCE_NOT_A_TABLE: (
        "CSV として読めませんでした。CSV か TSV（1 行目が列名）を上げてください"
    ),
    # --- Advanced generation (beta): analysis ---
    ErrorCode.SOURCE_NOT_A_DOCUMENT: (
        "ファイルの中身が拡張子と合いません。PDF・Word（.docx）・テキストとして"
        "保存し直して上げてください"
    ),
    ErrorCode.DOCUMENT_ENCRYPTED: (
        "パスワード付きのファイルか、古い Word の形式のため読めません。"
        "パスワードを外すか、.docx で保存し直して上げてください"
    ),
    ErrorCode.DOCUMENT_NO_TEXT: (
        "文字を取り出せない文書がありました。そのファイルを外して生成し直してください"
    ),
    ErrorCode.GENERATION_SOURCE_TOO_LARGE: (
        "文書の文字数が上限を超えたため止めました。文書を減らして生成し直してください"
    ),
    ErrorCode.GENERATION_NOT_FOUND: "生成が見つかりません",
    ErrorCode.GENERATION_EXPIRED: (
        "生成の結果は完了から 24 時間で見られなくなりました。もう一度生成してください"
    ),
    ErrorCode.GENERATION_SOURCE_UNREADABLE: (
        "ファイルを読み込めませんでした。中身と文字コードを確かめて上げ直してください"
    ),
    ErrorCode.GENERATION_CAPACITY: (
        "ファイルが大きすぎて準備しきれませんでした。ファイルを小さくして再度お試しください"
    ),
    ErrorCode.GENERATION_INSUFFICIENT_DATA: (
        "データの行数が少なく、ペルソナを分けられません。"
        "指示で対象を絞る、人数を減らす、行数の多いファイルを使う、"
        "のどれかを試してください"
    ),
    ErrorCode.GENERATION_ANALYSIS_FAILED: (
        "データから層を見つけられませんでした。指示を変えるか、ペルソナの数を減らしてください"
    ),
    ErrorCode.GENERATION_VERIFICATION_FAILED: (
        "分析の結果を確かめられませんでした。指示を変えてもう一度生成してください"
    ),
    ErrorCode.GENERATION_TIMEOUT: (
        "生成に時間がかかりすぎたため止めました。時間をおいて再度お試しください"
    ),
    ErrorCode.GENERATION_SANDBOX_UNAVAILABLE: (
        "分析の処理に一時的に失敗しました。時間をおいて再度お試しください"
    ),
    ErrorCode.GENERATION_PURPOSE_TOO_LONG: (
        "指示は {max_chars} 文字までです。短くしてください"
    ),
    # --- Advanced generation (beta): control requests ---
    ErrorCode.GENERATION_STALLED: (
        "生成の処理が途中で止まりました。もう一度始めてください"
    ),
    ErrorCode.GENERATION_NOT_AWAITING_PLAN: (
        "計画の確認を待っていないか、中止の手続き中です。進み具合を確かめてください"
    ),
    ErrorCode.GENERATION_ALREADY_FINISHED: "生成はもう終わっています",
    ErrorCode.GENERATION_SOURCE_NOT_READY: (
        "検査が終わっていないファイルがあります。"
        "準備OK になるまで待ってから始めてください"
    ),
    ErrorCode.FILE_TOO_LARGE: (
        "ファイルサイズが制限を超えています。最大サイズ: {max_size_mb:.1f}MB"
    ),
    ErrorCode.FILE_FORMAT_NOT_ALLOWED: (
        "許可されていないファイル形式です。対応形式: {allowed_formats}"
    ),
    ErrorCode.FILE_MIME_UNSUPPORTED: "サポートされていないファイル種別です。",
    ErrorCode.FILE_EMPTY: "ファイルが空です。",
    ErrorCode.FILE_CSV_HEADER_INVALID: (
        "CSVのヘッダー行に問題があります。列名が空、または重複しています。"
        "各列に一意で空でない名前を付けてください。"
    ),
    ErrorCode.INTERVIEW_FILE_CONTENT_TOO_SHORT: (
        "ファイル内容が短すぎます。"
        "インタビューなどの内容を含むテキストファイルをアップロードしてください。"
    ),
    ErrorCode.FILE_NAME_INVALID: "ファイル名に不正な文字が含まれています。",
    ErrorCode.FILE_NAME_TOO_LONG: "ファイル名が長すぎます。",
    ErrorCode.FILE_HIDDEN_NOT_ALLOWED: "隠しファイルはアップロードできません。",
    ErrorCode.FILE_BINARY_NOT_ALLOWED: "バイナリファイルはアップロードできません。",
    ErrorCode.FILE_OPERATION_FAILED: (
        "ファイルの処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.FILE_NOT_FOUND: "ファイルが見つかりません",
    ErrorCode.FILE_ATTACH_LIMIT_EXCEEDED: (
        "一度に添付できるファイルは{max_files}件までです。ファイルの数を減らしてください"
    ),
    ErrorCode.ASSET_TOO_LARGE: (
        "ファイルが大きすぎるため表示できません。管理者に連絡してください"
    ),
    # --- Surveys ---
    # IDs are kept in the log only, not shown on screen (keeps diagnostics apart from user-facing guidance).
    ErrorCode.SURVEY_NOT_FOUND: "アンケートが見つかりません",
    ErrorCode.SURVEY_RESULT_NOT_READY: "アンケート結果がまだ生成されていません",
    ErrorCode.SURVEY_TEMPLATE_NOT_FOUND: "テンプレートが見つかりません",
    ErrorCode.SURVEY_TEMPLATE_NAME_BLANK: (
        "テンプレート名は空白のみでは登録できません"
    ),
    ErrorCode.SURVEY_TEMPLATE_NO_QUESTIONS: "質問が1つも含まれていません",
    ErrorCode.SURVEY_TEMPLATE_QUESTIONS_INVALID: "質問データの形式が不正です",
    ErrorCode.SURVEY_TEMPLATE_TOO_FEW_OPTIONS: (
        "選択式質問「{question_text}」には2つ以上の選択肢が必要です"
    ),
    ErrorCode.SURVEY_TEMPLATE_TOO_MANY_IMAGES: "画像は{max_images}枚まで添付できます",
    ErrorCode.SURVEY_TEMPLATE_TOO_LARGE: (
        "テンプレートの内容が大きすぎます。質問や選択肢の数・長さを減らしてください"
    ),
    ErrorCode.SURVEY_REPORT_TOO_LARGE: (
        "レポートが大きすぎて保存できません。時間をおいて再度生成してください"
    ),
    ErrorCode.SURVEY_TEMPLATE_IMAGE_UNAVAILABLE: (
        "テンプレートの画像を読み込めなかったため、アンケートを中止しました。"
        "画像を付け直したテンプレートで、もう一度実行してください"
    ),
    ErrorCode.CUSTOM_PERSONA_DATA_NOT_FOUND: "ペルソナ元データが見つかりません",
    ErrorCode.CUSTOM_PERSONA_DATA_NAME_INVALID: (
        "名前は1〜{max_length}文字で入力してください"
    ),
    ErrorCode.CUSTOM_PERSONA_DATA_NAME_TAKEN: (
        "同じ名前のペルソナ元データがあります。別の名前を入力してください"
    ),
    ErrorCode.SETTINGS_NOT_FOUND: "お探しのページが見つかりません",
    ErrorCode.SETTINGS_VERSION_CONFLICT: (
        "ほかの人が先に変えました。内容を確かめて、もう一度保存してください"
    ),
    ErrorCode.SURVEY_TEMPLATE_IMAGE_NAME_MISSING: "画像には名前を設定してください",
    ErrorCode.SURVEY_TEMPLATE_IMAGE_NAME_INVALID: (
        "画像の名前に改行などの制御文字は使えません"
    ),
    ErrorCode.SURVEY_TEMPLATE_IMAGE_NAME_DUPLICATED: (
        "画像の名前が重複しています。画像ごとに違う名前を付けてください"
    ),
    ErrorCode.SURVEY_PERSONA_COUNT_INVALID: "ペルソナ数は整数で入力してください",
    ErrorCode.SURVEY_TARGET_COUNT_TOO_LOW: (
        "対象ペルソナ数は{min_count}以上で指定してください"
    ),
    ErrorCode.SURVEY_TARGET_COUNT_TOO_HIGH: "対象ペルソナ数は{max_count}人までです",
    ErrorCode.SURVEY_TARGET_COUNT_TOO_HIGH_WITH_IMAGES: (
        "画像付きアンケートの場合、対象ペルソナ数は{max_count}人までです"
    ),
    ErrorCode.SURVEY_AVAILABLE_PERSONAS_TOO_FEW: (
        "条件に合致するペルソナが{available_count}人しかいません。"
        "アンケートの実行には{min_count}人以上が必要です。フィルタ条件を緩めてください。"
    ),
    ErrorCode.SURVEY_DATASET_TOO_FEW_ROWS: (
        "データ件数が{row_count}件しかありません。"
        "アンケートの実行には{min_rows}件以上のデータが必要です。"
        "{min_rows}件以上のデータセットを選択するか、データを追加してください。"
    ),
    ErrorCode.SURVEY_DATASET_NOT_DOWNLOADED: (
        "Nemotronデータセットがまだダウンロードされていません。"
        "アンケート調査 > ペルソナデータ設定からデータセットをダウンロードしてください。"
    ),
    ErrorCode.NEMOTRON_DATASET_NOT_PLACED: (
        "Nemotronデータセットのファイルが配置されていません。"
        "閉域構成では事前に配置したファイルを使います。"
        "管理者にファイルの配置を依頼してください。"
    ),
    ErrorCode.NEMOTRON_DOWNLOAD_NOT_ALLOWED: (
        "閉域構成ではNemotronデータセットを取得できません。"
        "事前に配置したファイルを使います。"
    ),
    ErrorCode.SURVEY_DATASET_CSV_UNREADABLE: (
        "CSVファイルを読み取れませんでした。"
        "UTF-8のカンマ区切り、ヘッダー行ありの形式で保存してください。"
    ),
    ErrorCode.SURVEY_DATASET_CSV_EMPTY: "CSVにデータ行がありません。",
    ErrorCode.SURVEY_DATASET_NO_TEXT_COLUMN: (
        "テキスト型のカラムが見つかりません。"
        "「ペルソナ概要」にマッピングするカラムを指定してください。"
    ),
    ErrorCode.SURVEY_BATCH_ROLE_NOT_CONFIGURED: (
        "バッチ推論の実行設定が完了していません。管理者に連絡してください。"
    ),
    ErrorCode.SURVEY_BATCH_JOB_FAILED: (
        "バッチ推論の実行に失敗しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.SURVEY_BATCH_JOB_TIMED_OUT: (
        "バッチ推論が制限時間内に完了しませんでした。"
        "対象ペルソナ数を減らして再度お試しください。"
    ),
    ErrorCode.SURVEY_RUNNER_NOT_CONFIGURED: (
        "この環境ではアンケートを実行できません。"
        "アンケートの実行基盤が設定されていません。管理者に連絡してください。"
    ),
    ErrorCode.SURVEY_RUNNER_UNAVAILABLE: (
        "アンケートの実行基盤を利用できないため、アンケートを開始できませんでした。"
        "管理者に連絡してください。"
    ),
    ErrorCode.SURVEY_INFERENCE_FAILED: (
        "回答の生成に失敗しました。時間をおいてアンケートを作り直してください。"
    ),
    ErrorCode.SURVEY_EXECUTION_TIMED_OUT: (
        "回答の生成が制限時間内に終わりませんでした。"
        "対象ペルソナ数を減らすか、時間をおいてアンケートを作り直してください。"
    ),
    ErrorCode.SURVEY_TOO_MANY_FAILED_ANSWERS: (
        "{total}件中{failed_count}件の回答を取得できなかったため、"
        "アンケートを完了できませんでした。時間をおいてアンケートを作り直してください。"
    ),
    ErrorCode.SURVEY_EXECUTION_INTERRUPTED: (
        "システムの切り替えでアンケートの実行が中断されました。"
        "お手数ですが、アンケートを作り直してください。"
    ),
    ErrorCode.SURVEY_AI_UNAVAILABLE: (
        "AIによる生成機能が利用できません。設定を確認してください。"
    ),
    ErrorCode.SURVEY_AI_NO_QUESTIONS: "AIが有効な設問を生成できませんでした",
    ErrorCode.SURVEY_AI_CONVERSATION_INVALID: "会話履歴の形式が正しくありません",
    ErrorCode.SURVEY_AI_CONVERSATION_TOO_LONG: (
        "会話履歴が長すぎます（最大 {max_messages} 件）"
    ),
    ErrorCode.SURVEY_AI_MESSAGE_TOO_LONG: (
        "1メッセージは{max_length}文字以内にしてください"
    ),
    ErrorCode.SURVEY_OPERATION_FAILED: (
        "アンケートの処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.SURVEY_EXECUTION_FAILED: (
        "アンケートの実行中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    # --- Discussions ---
    ErrorCode.DISCUSSION_INTERVIEW_MODE_UNSUPPORTED: (
        "インタビューモードは別のエンドポイントで処理されます"
    ),
    ErrorCode.DISCUSSION_PERSONAS_REQUIRED: "議論参加ペルソナが指定されていません",
    ErrorCode.DISCUSSION_TOO_FEW_PERSONAS: (
        "議論には最低{min_personas}つのペルソナが必要です"
    ),
    ErrorCode.DISCUSSION_TOO_MANY_PERSONAS: (
        "議論参加ペルソナは最大{max_personas}つまでです"
    ),
    ErrorCode.DISCUSSION_PERSONA_INVALID: "選択したペルソナの情報が正しくありません",
    ErrorCode.DISCUSSION_PERSONA_DUPLICATED: "重複したペルソナが含まれています",
    ErrorCode.DISCUSSION_TOPIC_REQUIRED: "議論トピックが空です",
    ErrorCode.DISCUSSION_TOPIC_TOO_SHORT: (
        "議論トピックが短すぎます。{min_length}文字以上で入力してください"
    ),
    ErrorCode.DISCUSSION_TOPIC_TOO_LONG: (
        "議論トピックが長すぎます。{max_length}文字以内で入力してください"
    ),
    ErrorCode.DISCUSSION_DOCUMENTS_TOO_LARGE: (
        "ドキュメントの合計サイズが制限を超えています（最大{max_size_mb:.0f}MB）"
    ),
    ErrorCode.DISCUSSION_NOT_FOUND: "議論が見つかりません",
    ErrorCode.DISCUSSION_TOO_LARGE: (
        "議論が大きすぎるため保存できません。資料やインサイトを減らしてください"
    ),
    ErrorCode.DISCUSSION_ROUNDS_TOO_FEW: (
        "ラウンド数は{min_rounds}以上で指定してください"
    ),
    ErrorCode.DISCUSSION_ROUNDS_TOO_MANY: (
        "ラウンド数は{max_rounds}以下で指定してください"
    ),
    ErrorCode.DISCUSSION_AGENT_SETUP_FAILED: (
        "議論エージェントの準備に失敗しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.DISCUSSION_OPERATION_FAILED: (
        "議論の処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.DISCUSSION_INVALID: "議論の内容が正しくありません",
    ErrorCode.DISCUSSION_ID_INVALID: "議論IDが無効です",
    ErrorCode.DISCUSSION_DOCUMENT_NOT_FOUND: "ドキュメントが見つかりません",
    ErrorCode.DISCUSSION_RESULT_INVALID: (
        "議論結果の生成に失敗しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.DISCUSSION_INSIGHT_GENERATION_FAILED: (
        "インサイトの生成に失敗しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.DISCUSSION_MEMORY_MODE_INVALID: (
        "無効な記憶モードです。議論の設定を確認してください"
    ),
    ErrorCode.DISCUSSION_MODEL_UNSUPPORTED: (
        "選択されたモデルは利用できません。設定を確認してください"
    ),
    ErrorCode.DISCUSSION_MODEL_ADDITIONAL_MODELS_DISABLED: (
        "選択された GPT モデルは、いまは使えないように設定されています。"
        "別のモデルを選ぶか、管理者にシステム設定で GPT モデルを使えるようにするよう依頼してください"
    ),
    ErrorCode.DISCUSSION_MODEL_INPUT_TOO_LARGE: (
        "選択したモデルの入力サイズ上限（最大{max_size_mb:.1f}MB）を超えています。"
        "モデルを変更するか、添付ドキュメントを減らしてください"
    ),
    # --- Discussion reports ---
    ErrorCode.REPORT_NOT_FOUND: "レポートが見つかりません",
    ErrorCode.REPORT_LIMIT_REACHED: (
        "レポートは最大{max_reports}件まで保存できます。"
        "不要なレポートを削除してください。"
    ),
    ErrorCode.REPORT_OPERATION_FAILED: (
        "レポートの処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    # --- Segment extraction from persona data (DWH) ---
    ErrorCode.SEGMENT_CONDITION_REQUIRED: "抽出条件を入力してください",
    ErrorCode.SEGMENT_ROW_COUNT_TOO_LOW: (
        "抽出件数が少なすぎます（{row_count}件）。最低{min_rows}件のデータが必要です。"
    ),
    ErrorCode.SEGMENT_ROW_COUNT_TOO_HIGH: (
        "抽出件数が多すぎます（{row_count}件）。最大{max_rows}件までです。"
    ),
    ErrorCode.SEGMENT_CSV_URL_MISSING: "CSVエクスポートURLを取得できませんでした。",
    ErrorCode.DATA_AGENT_NOT_CONFIGURED: (
        "データ分析エージェントの接続設定がされていません。"
        "設定画面から Runtime ARN を設定してください"
    ),
    ErrorCode.DATA_AGENT_NOT_ALLOWED: (
        "この環境ではデータ分析エージェントを使えません。"
    ),
    ErrorCode.DATA_AGENT_CONNECTION_FAILED: (
        "データ分析エージェントへの接続テストに失敗しました。"
        "時間をおいて再度お試しください。"
    ),
    ErrorCode.DATA_AGENT_DOWNLOAD_URL_REJECTED: (
        "データのダウンロードに失敗しました。時間をおいて再度お試しください。"
    ),
    # --- Interviews ---
    ErrorCode.INTERVIEW_PERSONAS_REQUIRED: (
        "インタビューには最低1つのペルソナが必要です"
    ),
    ErrorCode.INTERVIEW_TOO_MANY_PERSONAS: (
        "インタビューには最大{max_personas}つのペルソナまで参加できます"
    ),
    ErrorCode.INTERVIEW_PERSONA_INVALID: (
        "選択したペルソナの情報が不完全です。ペルソナを選び直してください"
    ),
    ErrorCode.INTERVIEW_USER_ID_INVALID: "有効なユーザーIDが必要です",
    ErrorCode.INTERVIEW_MEMORY_MODE_INVALID: (
        "無効な記憶モードです。設定を確認してください"
    ),
    ErrorCode.INTERVIEW_MESSAGE_REQUIRED: "メッセージを入力してください",
    ErrorCode.INTERVIEW_MESSAGE_TOO_LONG: (
        "メッセージが長すぎます（最大{max_length}文字）"
    ),
    ErrorCode.INTERVIEW_SESSION_NAME_REQUIRED: "セッション名を入力してください",
    ErrorCode.INTERVIEW_SESSION_NAME_TOO_LONG: (
        "セッション名が長すぎます（最大{max_length}文字）"
    ),
    ErrorCode.INTERVIEW_SESSION_NOT_FOUND: "インタビューセッションが見つかりません",
    ErrorCode.INTERVIEW_SESSION_ALREADY_SAVED: ("このセッションは既に保存されています"),
    ErrorCode.INTERVIEW_SESSION_AGENTS_MISSING: (
        "セッションが見つかりません。ページを再読み込みしてください"
    ),
    ErrorCode.INTERVIEW_SAVE_PRECONDITION_NOT_MET: (
        "保存するにはユーザーとペルソナ双方のメッセージが必要です"
    ),
    ErrorCode.INTERVIEW_NO_MESSAGES: "保存するメッセージがありません",
    ErrorCode.INTERVIEW_NO_USER_MESSAGES: "ユーザーメッセージが含まれていません",
    ErrorCode.INTERVIEW_NO_PERSONA_RESPONSES: "ペルソナの応答が含まれていません",
    ErrorCode.INTERVIEW_SESSION_OPERATION_FAILED: (
        "インタビューの処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.INTERVIEW_AGENT_SETUP_FAILED: (
        "AIエージェントの初期化に失敗しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.INTERVIEW_AGENT_UNAVAILABLE: (
        "AIエージェントとの通信に失敗しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.INTERVIEW_SAVE_FAILED: (
        "セッションの保存に失敗しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.INTERVIEW_MODEL_UNSUPPORTED: (
        "選択されたモデルはインタビューで利用できません。設定を確認してください"
    ),
    ErrorCode.INTERVIEW_MODEL_ADDITIONAL_MODELS_DISABLED: (
        "インタビューで選択された GPT モデルは、いまは使えないように設定されています。"
        "別のモデルを選ぶか、管理者にシステム設定で GPT モデルを使えるようにするよう依頼してください"
    ),
    ErrorCode.INTERVIEW_MODEL_INPUT_TOO_LARGE: (
        "選択したモデルのインタビューでの入力サイズ上限（最大{max_size_mb:.1f}MB）を"
        "超えています。モデルを変更するか、添付ドキュメントを減らしてください"
    ),
    # --- Personas ---
    # {field} is resolved to a display name via _FIELD_LABELS.
    ErrorCode.PERSONA_FIELD_REQUIRED: "{field}が設定されていません",
    ErrorCode.PERSONA_FIELD_TOO_LONG: "{field}は{max_length}文字以内で設定してください",
    ErrorCode.PERSONA_LIST_EMPTY: "{field}が1つも設定されていません",
    ErrorCode.PERSONA_SELECTION_REQUIRED: "保存するペルソナを選択してください",
    ErrorCode.PERSONA_LIST_HAS_EMPTY_ITEM: "{field}に空の項目があります",
    ErrorCode.PERSONA_LIST_TOO_MANY_ITEMS: "{field}は{max_items}項目以内で設定してください",
    ErrorCode.PERSONA_LIST_ITEM_TOO_LONG: (
        "{field}は1個あたり{max_length}文字以内で設定してください"
    ),
    ErrorCode.PERSONA_AGE_OUT_OF_RANGE: (
        "年齢は{min_age}から{max_age}の範囲で設定してください"
    ),
    ErrorCode.PERSONA_GENDER_INVALID: (
        "性別は {allowed_genders} のいずれかで設定してください"
    ),
    ErrorCode.PERSONA_COUNTRY_INVALID: (
        "国はISO 3166-1 alpha-2の実在する国コードで設定してください"
    ),
    ErrorCode.PERSONA_TAG_COMMA_NOT_ALLOWED: "タグにカンマ（,）は使用できません",
    ErrorCode.PERSONA_INVALID: "ペルソナの内容が正しくありません",
    ErrorCode.PERSONA_ID_INVALID: "ペルソナIDが無効です",
    ErrorCode.PERSONA_NOT_FOUND: "ペルソナが見つかりません",
    ErrorCode.PERSONA_UPDATE_FAILED: "ペルソナの更新に失敗しました",
    ErrorCode.PERSONA_OPERATION_FAILED: (
        "ペルソナの処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    ErrorCode.PERSONA_AVATAR_INVALID_IMAGE: (
        "画像を読み込めませんでした。PNG・JPEG・WebP形式の画像を選択してください"
    ),
    ErrorCode.PERSONA_AVATAR_TOO_MANY_PIXELS: (
        "画像のサイズが大きすぎます。{max_pixels_10k}万画素以下の画像を選択してください"
    ),
    ErrorCode.PERSONA_AVATAR_NOT_FOUND: "アイコン画像が設定されていません",
    ErrorCode.PERSONA_AVATAR_CONFLICT: (
        "他の操作と重なったため、アイコン画像を更新できませんでした。もう一度お試しください"
    ),
    ErrorCode.PERSONA_AVATAR_UNAVAILABLE: (
        "アイコン画像の保存先（S3）が設定されていないため、この機能は利用できません"
    ),
    ErrorCode.DATASET_COLUMN_NOT_FOUND: (
        "カラム「{column}」はデータセットに存在しません"
    ),
    ErrorCode.DATASET_NOT_FOUND: "データセットが見つかりません",
    ErrorCode.DATASET_BINDING_NOT_FOUND: "紐付け情報が見つかりません",
    ErrorCode.KB_BINDING_NOT_FOUND: "ナレッジベースの紐付けが見つかりません",
    ErrorCode.DATASET_OPERATION_FAILED: (
        "データセットの処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    # --- Long-term memory ---
    ErrorCode.MEMORY_TOPIC_NAME_REQUIRED: "トピック名を入力してください",
    ErrorCode.MEMORY_CONTENT_REQUIRED: "内容を入力してください",
    ErrorCode.MEMORY_TOPIC_NAME_TOO_LONG: (
        "トピック名は{max_length}文字以内で設定してください"
    ),
    ErrorCode.MEMORY_CONTENT_TOO_LONG: "内容は{max_length}文字以内で設定してください",
    ErrorCode.KNOWLEDGE_FILE_CONTENT_TOO_LONG: (
        "変換後の内容が長すぎます（{content_length}文字）。"
        "1つの知識の内容は{max_length}文字以内である必要があります。"
        "より小さいファイルを使用するか、ファイルを分割してアップロードしてください。"
    ),
    ErrorCode.MEMORY_FEATURE_DISABLED: "長期記憶機能が無効です",
    ErrorCode.MEMORY_STRATEGY_NOT_CONFIGURED: (
        "Semantic記憶戦略が設定されていません。"
        "SEMANTIC_MEMORY_STRATEGY_IDを設定してください。"
    ),
    ErrorCode.MEMORY_ALREADY_DELETED: (
        "記憶が見つかりません。既に削除されている可能性があります。"
    ),
    ErrorCode.MEMORY_SERVICE_UNAVAILABLE: "記憶サービスへの接続に失敗しました。",
    ErrorCode.MEMORY_OPERATION_FAILED: (
        "記憶の処理中にエラーが発生しました。時間をおいて再度お試しください。"
    ),
    # --- Service layer (never reached because the Manager layer always converts to its own domain exception) ---
    ErrorCode.AGENT_SDK_UNAVAILABLE: "エージェントSDKが利用できません",
    ErrorCode.AGENT_MODEL_ADDITIONAL_MODELS_DISABLED: "選択されたモデルはいまは使えません",
    ErrorCode.AGENT_INITIALIZATION_FAILED: "エージェントの初期化に失敗しました",
    ErrorCode.AGENT_COMMUNICATION_FAILED: "エージェントとの通信に失敗しました",
    ErrorCode.AI_BEDROCK_UNAVAILABLE: "Bedrockサービスが利用できません",
    ErrorCode.AI_BEDROCK_CONNECTION_FAILED: "Bedrockへの接続に失敗しました",
    ErrorCode.AI_BEDROCK_API_FAILED: "Bedrock APIの呼び出しに失敗しました",
    ErrorCode.AI_OPERATION_FAILED: "AI処理中にエラーが発生しました",
    ErrorCode.DATABASE_OPERATION_FAILED: "データベース処理中にエラーが発生しました",
    ErrorCode.S3_OPERATION_FAILED: "S3処理中にエラーが発生しました",
    ErrorCode.S3_OBJECT_NOT_FOUND: "S3オブジェクトが見つかりません",
    ErrorCode.SESSION_STORE_UNAVAILABLE: "ログインセッションの保存先に接続できません",
    ErrorCode.OIDC_UNAVAILABLE: "認証サービスに接続できません",
    ErrorCode.OIDC_GRANT_INVALID: "認証情報が無効になりました",
    ErrorCode.OIDC_TOKEN_INVALID: "認証情報を検証できませんでした",
}

FALLBACK_MESSAGE = "エラーが発生しました。時間をおいて再度お試しください。"

#: Toast wording shared by every "resource not found" error on htmx requests
#: The kind of resource is not named, so the toast does not
#: tell whether something exists but is unreadable or does not exist.
#: Only the toast changes: ``user_message_for()`` keeps the
#: resource-specific catalog wording for JSON API bodies and error banners.
NOT_FOUND_TOAST_MESSAGE = "ページが見つかりません"

#: ``ErrorKind.NOT_FOUND`` codes whose toast uses :data:`NOT_FOUND_TOAST_MESSAGE`:
#: looking up one resource by its id found nothing.
UNIFIED_NOT_FOUND_TOAST_CODES: frozenset[ErrorCode] = frozenset(
    {
        ErrorCode.PERSONA_NOT_FOUND,
        ErrorCode.DISCUSSION_NOT_FOUND,
        ErrorCode.DISCUSSION_DOCUMENT_NOT_FOUND,
        ErrorCode.REPORT_NOT_FOUND,
        ErrorCode.INTERVIEW_SESSION_NOT_FOUND,
        ErrorCode.SURVEY_NOT_FOUND,
        ErrorCode.SURVEY_TEMPLATE_NOT_FOUND,
        ErrorCode.DATASET_NOT_FOUND,
        ErrorCode.JOB_NOT_FOUND,
        # Files of others, expired or already bound, and KB bindings
        ErrorCode.FILE_NOT_FOUND,
        ErrorCode.KB_BINDING_NOT_FOUND,
        # Custom persona data outside the usage scope, and admin-only settings
        ErrorCode.CUSTOM_PERSONA_DATA_NOT_FOUND,
        ErrorCode.SETTINGS_NOT_FOUND,
        # Advanced generation: do not distinguish someone else's from nonexistent
        ErrorCode.UPLOAD_NOT_FOUND,
        ErrorCode.GENERATION_SOURCE_NOT_FOUND,
        ErrorCode.GENERATION_NOT_FOUND,
    }
)

#: ``ErrorKind.NOT_FOUND`` codes that keep their own toast wording, because the
#: user's next action differs (not generated yet, nothing configured, already
#: done, an internal failure, or a JSON API error). Every NOT_FOUND code must be
#: in exactly one of the two sets (``tests/unit/test_error_messages.py``).
DISTINCT_NOT_FOUND_TOAST_CODES: frozenset[ErrorCode] = frozenset(
    {
        ErrorCode.SURVEY_RESULT_NOT_READY,
        ErrorCode.GENERATION_PERSONA_CACHE_EXPIRED,
        ErrorCode.PERSONA_AVATAR_NOT_FOUND,
        ErrorCode.DATASET_BINDING_NOT_FOUND,
        ErrorCode.MEMORY_ALREADY_DELETED,
        ErrorCode.INTERVIEW_SESSION_ALREADY_SAVED,
        ErrorCode.INTERVIEW_SESSION_AGENTS_MISSING,
        ErrorCode.S3_OBJECT_NOT_FOUND,
        ErrorCode.HTTP_ERROR,
        # Advanced generation: an expired one can only be regenerated
        ErrorCode.GENERATION_EXPIRED,
    }
)


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _unreadable_detail(base: str, context: dict[str, Any]) -> str:
    """Line numbers of the bad rows; the plain wording without them."""
    examples = context.get("row_examples")
    if (
        not isinstance(examples, list)
        or not 1 <= len(examples) <= 5
        or any(_positive_int(n) is None for n in examples)
    ):
        return base
    lines = "、".join(str(n) for n in examples)
    message = f"{lines} 行目などに問題があります。ファイルを直して上げ直してください"
    read, excluded = (
        _positive_int(context.get("rows_read")),
        _positive_int(context.get("rows_excluded")),
    )
    if read is not None and excluded is not None:
        message += f"（読み込めた行 {read:,}、除外した行 {excluded:,}）"
    return message


def _capacity_detail(base: str, context: dict[str, Any]) -> str:
    """The size reached when memory ran out; only what is known."""
    rows = _positive_int(context.get("rows_read"))
    columns = _positive_int(context.get("columns_count"))
    if rows is None and columns is None:
        return base
    if rows is not None and columns is not None:
        size = f"おおよそ {rows:,} 行・{columns:,} 列"
    elif rows is not None:
        size = f"おおよそ {rows:,} 行"
    else:
        size = f"{columns:,} 列"
    return f"ファイルが大きすぎて準備しきれませんでした（{size}）。ファイルを小さくして再度お試しください"


def _insufficient_detail(base: str, context: dict[str, Any]) -> str:
    """How many personas cannot be split from the rows read."""
    count = _positive_int(context.get("persona_count"))
    if count is None:
        return base
    message = (
        f"データの行数が少なく、{count} 人には分けられません。"
        "指示で対象を絞る、人数を減らす、行数の多いファイルを使う、"
        "のどれかを試してください"
    )
    read, required = (
        _positive_int(context.get("rows_read")),
        _positive_int(context.get("required_rows")),
    )
    if read is not None and required is not None:
        message += f"（読めた行 {read:,}、必要な行 {required:,}）"
    return message


def _non_negative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _filename(context: dict[str, Any]) -> str | None:
    """The user's own file name the router looked up, if any."""
    name = context.get("filename")
    return name if isinstance(name, str) and name.strip() else None


def _source_invalid_detail(base: str, context: dict[str, Any]) -> str:
    """An old Word file is told to be saved as .docx."""
    if context.get("reason") == "legacy_word":
        return (
            "古い Word の形式（.doc）は使えません。.docx で保存し直して上げてください"
        )
    if context.get("reason") == "tables":
        # Up to three tables (the limit comes from the context)
        limit = _positive_int(context.get("max")) or 3
        return f"CSV は {limit} つまで選べます。文書はいくつでも一緒に選べます"
    return base


def _request_invalid_detail(base: str, context: dict[str, Any]) -> str:
    """A department gone since the settings screen opened."""
    if context.get("reason") == "vanished_departments":
        count = _positive_int(context.get("count"))
        counted = f"（{count:,} 件）" if count is not None else ""
        return (
            f"見つからないグループが選ばれています{counted}。外してから保存してください"
        )
    return base


def _no_text_detail(base: str, context: dict[str, Any]) -> str:
    """Names the file without text; the plain wording without it."""
    name = _filename(context)
    if name is None:
        return base
    return (
        f"{name} から文字を取り出せませんでした。"
        "このファイルを外して生成し直してください"
    )


def _encrypted_detail(base: str, context: dict[str, Any]) -> str:
    """Names the protected file when the router knows it."""
    name = _filename(context)
    if name is None:
        return base
    return (
        f"{name} はパスワード付きのため読めません。パスワードを外して上げ直してください"
    )


def _too_large_detail(base: str, context: dict[str, Any]) -> str:
    """The settled characters and the limit, integers only."""
    if context.get("limit") == "tables_total":
        # The chosen tables add up to more than 1GB
        return (
            "選んだ CSV の合計が 1GB を超えています。CSV を減らして生成し直してください"
        )
    total = _non_negative_int(context.get("total_chars"))
    limit = _positive_int(context.get("max_chars"))
    if total is None or limit is None:
        return base
    return (
        f"文書の文字数が上限を超えたため止めました（文書の合計 {total:,} 字、"
        f"上限 {limit:,} 字）。文書を減らして生成し直してください"
    )


def _timeout_detail(base: str, context: dict[str, Any]) -> str:
    """Which limit ran out: one plan card, all the waits, or the 60 minutes."""
    minutes = _positive_int(context.get("value"))
    limit = context.get("limit")
    if minutes is None:
        return base
    if limit == "plan_wait_minutes":
        return f"計画の確認を {minutes} 分待ちましたが、承認がなかったため止めました"
    if limit == "plan_wait_total_minutes":
        return f"計画の確認を待てる時間（合計 {minutes} 分）を超えたため止めました"
    return base


#: Codes whose wording takes numbers from the stored context (values are shown
#: only when they are usable integers; otherwise the plain catalog wording).
_DETAIL_WORDING: dict[ErrorCode, Callable[[str, dict[str, Any]], str]] = {
    ErrorCode.GENERATION_SOURCE_UNREADABLE: _unreadable_detail,
    ErrorCode.GENERATION_CAPACITY: _capacity_detail,
    ErrorCode.GENERATION_INSUFFICIENT_DATA: _insufficient_detail,
    ErrorCode.REQUEST_INVALID: _request_invalid_detail,
    ErrorCode.UPLOAD_SOURCE_INVALID: _source_invalid_detail,
    ErrorCode.DOCUMENT_NO_TEXT: _no_text_detail,
    ErrorCode.DOCUMENT_ENCRYPTED: _encrypted_detail,
    ErrorCode.GENERATION_SOURCE_TOO_LARGE: _too_large_detail,
    ErrorCode.GENERATION_TIMEOUT: _timeout_detail,
}


def user_message_for(exc: BaseException | None, *, default: str | None = None) -> str:
    """Resolve user-facing wording from an exception's error code.

    Args:
        exc: The caught exception. Its ``code`` and ``context`` attributes are
            read defensively, so plain exceptions are handled too.
        default: Wording for exceptions that carry no usable code. Use it to
            keep context-specific phrasing at ``except Exception`` sites (e.g.
            "レポートの生成に失敗しました").

    Returns:
        The catalog wording, or ``default`` (or :data:`FALLBACK_MESSAGE`) when
        the code is missing, uncatalogued, or its template cannot be filled.
        The exception's own message is never returned.
    """
    fallback = default or FALLBACK_MESSAGE
    code = getattr(exc, "code", None)
    if not isinstance(code, ErrorCode) or code is ErrorCode.UNKNOWN:
        # Builtin transport failures carry no code but are worth distinguishing,
        # since the user can act on them (check the connection and retry).
        if isinstance(exc, (ConnectionError, TimeoutError)):
            code = ErrorCode.NETWORK_ERROR
    template = _CATALOG.get(code) if isinstance(code, ErrorCode) else None
    if template is None:
        return fallback

    context = getattr(exc, "context", None)
    if not isinstance(context, dict):
        context = {}
    if "field" in context:
        # Managers pass a stable field key; the display label lives here.
        context = {**context, "field": _FIELD_LABELS.get(context["field"], "入力値")}
    detail = _DETAIL_WORDING.get(code) if isinstance(code, ErrorCode) else None
    if detail is not None:
        return detail(template, context)
    try:
        return template.format(**context)
    except (KeyError, IndexError, ValueError, TypeError):
        # A wording bug must not become a 500, and must not leak the message.
        logger.warning("エラー文言の補間に失敗しました (code=%s)", code, exc_info=True)
        return fallback


def user_message_for_code(
    code: str | None,
    context: dict[str, object] | None = None,
    *,
    default: str | None = None,
) -> str:
    """Resolve wording from a *stored* error code rather than a live exception.

    Failures that happen in a background thread cannot be turned into wording by
    the router that started them: nothing is returned to that request. Those
    failures persist an ``ErrorCode`` value (see ``Survey.error_code``) which a
    later GET resolves here. Storing the exception message instead would put S3
    paths, role ARNs and SDK text on the screen (Issue #118).

    Unknown or unparsable codes fall back like :func:`user_message_for`, so a
    record written by an older version can never surface raw text.
    """
    parsed = ErrorCode.parse(code)
    if parsed is None:
        if code:
            # A code written by another revision. A generic message is still
            # better than showing nothing (and far better than raw text).
            logger.warning("未知のエラーコードです (code=%r)", code)
        return default or FALLBACK_MESSAGE
    return user_message_for(CodedError(code=parsed, context=context), default=default)


#: HTTP status per kind for the global exception handler.
_STATUS_BY_KIND: dict[ErrorKind, int] = {
    ErrorKind.UNAUTHORIZED: 401,
    ErrorKind.FORBIDDEN: 403,
    ErrorKind.NOT_FOUND: 404,
    ErrorKind.VALIDATION: 400,
    ErrorKind.CAPACITY: 413,
    ErrorKind.CONFIG: 500,
    ErrorKind.TRANSIENT: 503,
}


def http_status_for(code: ErrorCode) -> int:
    """HTTP status for a coded error.

    ``UNKNOWN`` is looked at before its kind: its kind is TRANSIENT (so it is
    never shown as fixable), but an unclassified failure answers 500.
    """
    if code is ErrorCode.UNKNOWN:
        return 500
    return _STATUS_BY_KIND[code.kind]


def error_kind_of(exc: BaseException | None) -> ErrorKind:
    """Resolve the presentation kind of an exception.

    Uncoded exceptions resolve to :attr:`ErrorKind.TRANSIENT` so that an
    unclassified failure is never presented as something the user can fix by
    editing input. ``ConnectionError`` / ``TimeoutError`` are mapped the same way
    as in :func:`user_message_for`.
    """
    code = getattr(exc, "code", None)
    if isinstance(code, ErrorCode) and code is not ErrorCode.UNKNOWN:
        return code.kind
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return ErrorCode.NETWORK_ERROR.kind
    return ErrorCode.UNKNOWN.kind


def toast_response(
    exc: BaseException | None,
    *,
    default: str | None = None,
    status_code: int = 400,
) -> Response:
    """Return an empty response that shows the error as a toast.

    For ``ErrorKind.TRANSIENT`` errors there is nothing for the user to correct,
    so replacing the page region with an error panel only destroys the form they
    already filled in. Instead this returns no body and asks the client to raise
    a toast via ``HX-Trigger``.

    htmx processes ``HX-Trigger`` in ``htmx:beforeOnLoad``, before it decides
    whether to swap, so this works on 4xx responses even on htmx 1.9.10 (which
    refuses to swap non-2xx bodies). That is why TRANSIENT errors are unaffected
    by the swap limitation described in Issue #117.

    A missing resource (:data:`UNIFIED_NOT_FOUND_TOAST_CODES`) is announced
    with :data:`NOT_FOUND_TOAST_MESSAGE` instead of the resource-specific
    wording, so the toast reads the same whether the resource is unreadable
    or does not exist.

    Args:
        exc: The caught exception. Only its code/context are used.
        default: Wording for exceptions carrying no usable code.
        status_code: HTTP status. Kept in the 4xx range so that
            ``htmx:responseError`` semantics and server logs stay accurate.
    """
    if getattr(exc, "code", None) in UNIFIED_NOT_FOUND_TOAST_CODES:
        message = NOT_FOUND_TOAST_MESSAGE
    else:
        message = user_message_for(exc, default=default)
    # HTTP headers can only be encoded as latin-1, so Japanese wording is escaped to \uXXXX
    # with ensure_ascii=True (the default). JSON.parse on the client turns it back
    # into the original string.
    return Response(
        status_code=status_code,
        headers={
            "HX-Trigger": json.dumps(
                {"showToast": {"message": message, "type": "error"}}
            )
        },
    )


def json_error_response(
    exc: BaseException | None, *, status_code: int | None = None
) -> JSONResponse:
    """A JSON error body for page scripts that read JSON.

    The body is ``{detail, error_code, kind}``: the catalog wording, the code
    value and the presentation kind. The exception's own message and context
    never go in. Uncoded exceptions answer ``UNKNOWN`` (TRANSIENT, 500).

    Args:
        exc: The caught exception. Only its code/context are used.
        status_code: HTTP status; by default the one of the code's kind.
    """
    payload = error_payload(exc)
    code = ErrorCode.parse(payload["error_code"]) or ErrorCode.UNKNOWN
    response = JSONResponse(
        status_code=status_code or http_status_for(code),
        content={
            "detail": payload["message"],
            "error_code": payload["error_code"],
            "kind": payload["kind"],
        },
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def error_payload(exc: BaseException | None) -> dict[str, str]:
    """``{error_code, kind, message}`` of an exception (the SSE ``error`` payload).

    Only the code value, the presentation kind and the catalog wording; the
    exception's message and context values never go in. Uncoded exceptions
    read as ``UNKNOWN``.
    """
    code = getattr(exc, "code", None)
    if not isinstance(code, ErrorCode):
        code = ErrorCode.UNKNOWN
    return {
        "error_code": code.value,
        "kind": error_kind_of(exc).value,
        "message": user_message_for(exc),
    }


def is_transient(exc: BaseException | None) -> bool:
    """Whether the error can be resolved by retrying (should be shown as a toast without rewriting the screen).

    Manager-layer exception types raise both VALIDATION and TRANSIENT, so the Router's
    ``except`` clause cannot tell them apart by type. The display decision is centralized in this function
    (so kind-branching logic is not scattered across Routers).
    """
    return error_kind_of(exc) is ErrorKind.TRANSIENT


def is_correctable(exc: BaseException | None) -> bool:
    """Whether the error can be resolved if the user fixes the input (the form should be re-rendered).

    Both ``VALIDATION`` (bad input) and ``CAPACITY`` (input too large)
    are correctly shown by re-rendering the form with the submitted values kept. Conversely,
    ``NOT_FOUND`` / ``CONFIG`` are not included because re-rendering the form does not resolve them.
    """
    return error_kind_of(exc) in (ErrorKind.VALIDATION, ErrorKind.CAPACITY)


def field_of(exc: BaseException | None) -> str | None:
    """Return the field key under validation (``None`` if absent).

    Available only when the Manager puts a stable key in ``context["field"]``.
    Templates use it to show the error next to the matching field. The mapping from key to
    display name lives in the catalog (:data:`_FIELD_LABELS`), so Routers and
    templates do not need to know Japanese field names.
    """
    context = getattr(exc, "context", None)
    if not isinstance(context, dict):
        return None
    field = context.get("field")
    return field if isinstance(field, str) else None


#: Header that lets a non-2xx response body be swapped in.
#:
#: htmx 1.9.10 does not swap bodies other than ``status>=200 && status<400 && status!==204``,
#: so an error partial returned with 4xx/5xx would not reach the screen.
#: Only responses carrying this header are allowed on the client
#: (see ``htmx:beforeSwap`` in ``web/static/js/app.js``).
#:
#: Statuses are not allowed wholesale because a generic error partial can flow into ``hx-target``
#: (main content or a list) and wipe the whole form.
#: The decision "may be shown" belongs to the server (Issue #117).
RENDER_RESPONSE_HEADER = {"X-Render-Response": "true"}


def mark_renderable(response: _ResponseT) -> _ResponseT:
    """Mark a non-2xx response as one the client may reflect into the DOM.

    Routers hold screen-specific templates and contexts, so assembling the response
    stays in the Router; this function only adds the "may be shown" mark.

    Examples:
        >>> return mark_renderable(
        ...     templates.TemplateResponse(
        ...         request, "partials/error.html",
        ...         {"request": request, "error": user_message_for(e)},
        ...         status_code=400,
        ...     )
        ... )
    """
    response.headers.update(RENDER_RESPONSE_HEADER)
    return response


# --- Password rules (first password change screen) ---
# Rule key (PasswordRule) -> display wording. The context of PASSWORD_POLICY_NOT_MET and
# the rule list on that screen use the same keys, and only this module holds the wording.
_PASSWORD_RULE_LABELS: dict[PasswordRule, str] = {
    PasswordRule.MIN_LENGTH: "{min_length} 文字以上",
    PasswordRule.UPPERCASE: "英大文字（A〜Z）を含む",
    PasswordRule.LOWERCASE: "英小文字（a〜z）を含む",
    PasswordRule.DIGITS: "数字（0〜9）を含む",
    PasswordRule.SYMBOLS: "記号を含む",
    PasswordRule.MAX_LENGTH: "{max_length} 文字以下",
    PasswordRule.NO_SURROUNDING_SPACE: "先頭と末尾に空白を入れない",
}


def password_rule_label(rule: PasswordRule, policy: PasswordPolicy) -> str:
    """The wording of one password rule under ``policy``."""
    return _PASSWORD_RULE_LABELS[rule].format(
        min_length=policy.min_length, max_length=MAX_PASSWORD_LENGTH
    )


def missed_password_rules(exc: BaseException | None) -> frozenset[PasswordRule]:
    """The rule keys a ``PASSWORD_POLICY_NOT_MET`` error names (others: none).

    Like :func:`field_of`, this keeps Routers from reading exception
    attributes; unknown keys are ignored.
    """
    if getattr(exc, "code", None) is not ErrorCode.PASSWORD_POLICY_NOT_MET:
        return frozenset()
    context = getattr(exc, "context", None)
    keys = context.get("rules") if isinstance(context, dict) else None
    if not isinstance(keys, list):
        return frozenset()
    known = {rule.value: rule for rule in PasswordRule}
    return frozenset(known[key] for key in keys if key in known)
