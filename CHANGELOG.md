# Changelog

本專案從 `0.1.0` 起採用 Semantic Versioning，格式為 `MAJOR.MINOR.PATCH`。

## 版本號規則

- PATCH：修 bug、不改使用方式，例如 `0.1.1`。
- MINOR：新增功能，但不破壞既有流程，例如 `0.2.0`。
- MAJOR：破壞性變更、資料庫 schema 或操作流程需要人工遷移，例如 `1.0.0`。

## Release 記錄格式

每次 release 建議記錄以下項目：

- 新增功能
- 修正問題
- 設定變更
- Migration 或人工操作注意事項
- 人工驗收結果

## 0.11.3 - 2026-09-24

### Changed

- 統一 application log 的例外紀錄格式，補上 component、stage、failure kind、error context 與清洗後的 error message。
- OCR、PP-Structure、Word、PDF、Batch、Worker、Startup warmup、Glossary classifier 與 Teams delivery 改用一致的安全診斷欄位。
- API 未預期例外改回傳安全的一般錯誤訊息；timeout、HTTP 與連線錯誤保留清洗後的可操作訊息。
- Glossary classification preview 的例外內容寫入資料庫前會先清洗，並移除 service 內未經 logging 管理的 debug print。
- 修正 OCR pipeline 接入統一診斷 logger 時遺漏 diagnostics import 的執行錯誤。

### Validation

- 安全診斷、Teams Alert、API timeout 回歸測試：40 passed。
- `compileall` 與 `git diff --check` 通過。
- 其他既有測試仍有 DB session、Glossary model contract 與 classifier model expectation 等基線問題，未歸因於本次 log 統一調整。

## 0.11.2 - 2026-09-24

### Changed

- 統一翻譯、OCR、PP Structure 與 Worker 的外部服務失敗診斷格式。
- 將 timeout、驗證失敗、權限不足、端點不存在、頻率限制、連線失敗與無效回應正規化為安全的 failure kind。
- 使用者錯誤訊息改為僅顯示一般化失敗訊息與 Job ID；System Error 與 Teams Alert 僅保留必要的白名單診斷資訊。
- 保留 Glossary classification fallback 的單筆彙總告警行為，避免單筆失敗產生大量通知。

### Validation

- 受影響測試與安全診斷測試：147 passed。
- 完整測試套件：724 passed、16 failed；失敗與既有 route/auth、editor、Glossary traceability、operations CLI 與 worker fixture 基線一致。
- `compileall` 與 `git diff --check` 通過。

## 0.11.1 - 2026-09-24

### Added

- Glossary Classification Preview 發生 classifier fallback 時，背景 job 會彙總為一筆安全的 System Error 與 Teams Alert，包含 Preview、部門詞彙庫與 fallback 筆數。

### Changed

- Teams Alert payload 白名單新增 `preview_id`、`library_id` 與 `fallback_count`；不會傳送 prompt、憑證或 provider 原始回應。
- 分類 fallback 後的 Preview 仍可人工審核與套用，單筆失敗不會逐列發送警報。

### Validation

- 已執行 Glossary classifier、Preview、typed validation、詞形變體與 Translation Memory 邊界回歸測試，結果為 23 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest -q tests`，結果為 713 passed、16 failed。失敗集中於既有 route/auth、OCR warning、Glossary traceability 與 CLI fixture，未涉及本次變更檔案。
- 直接執行 repository root 的 `pytest -q` 會誤收集 PaddleX 範例，受缺少 optional dependencies 影響，未作為本專案回歸結果。

## 0.11.0 - 2026-09-23

### Added

- 新增 SQL Server department_glossary_term_variants，將 Glossary 合法英文詞形變體改為可審核、可依部門詞彙庫與語言方向隔離管理的資料。
- Glossary Classification Preview 現在可由 AI 提出 inflection 與 derivation 候選，並逐筆顯示；候選必須經人工勾選與套用後才會寫入正式詞彙變體。
- 新增 Alembic migrations 0010_glossary_term_variants 與 0011_glossary_variant_suggestions。

### Changed

- strict_required 僅接受完全一致的指定譯詞；lexical_required 可接受完全一致譯詞與 SQL 中人工核准的合法變體。
- AI 詞形建議改為較高召回率的同詞根候選策略，可建議名詞、動詞、形容詞、分詞與抽象名詞形式，但仍排除 synonym、拼字修正與不同技術概念。
- 新流程不再產生 reference_only；既有 reference_only 於 migration 時轉為 lexical_required。

### Migration

- 正式部署前執行 alembic upgrade head，以套用 0010 與 0011。
- 0010 會將既有 reference_only Glossary entry 轉換為 lexical_required；請先備份正式資料庫。

### Validation

- Glossary classifier、Classification Preview、SQL term variants 相關回歸測試：12 passed。
- AI inflection / derivation 建議、逐筆人工核准與 SQL 寫入已完成人工驗收。

## 0.10.0 - 2026-09-23

### Added

- 新增單筆部門詞彙的 AI 分類流程，提供 `lexical_required` 與 `reference_only` 分類建議。
- 新增「必須固定使用此譯詞」選項；勾選後直接指定 `strict_required`，不呼叫 AI 分類器。
- 新增分類來源、分類狀態、分類理由、分類模型與分類時間等 metadata 及 audit 紀錄。
- 新增 glossary classification SQL Server schema 欄位與 Alembic migration `0008`。

### Safety

- AI 分類回應無效、逾時或連續失敗時，安全回退為 `lexical_required`。
- 分類器僅允許回傳 `lexical_required` 或 `reference_only`，不可由 AI 指定 `strict_required`。

### Validation

- Glossary classifier、管理 API 與 SQL migration 回歸測試通過。
- Python/JavaScript syntax check 與 `git diff --check` 通過。

## 0.9.2 - 2026-09-21

### Fixed

- 修正非 default 部門詞彙庫的 badge 因 `.glossary-library-badge` 的 `display` 規則覆蓋 HTML `hidden` 屬性而錯誤顯示。
- 新增 `.glossary-library-badge[hidden] { display: none !important; }`，確保切換詞彙庫後 default badge 正確隱藏。

### Validation

- 詞彙庫管理與版本回歸測試通過。
- JavaScript syntax check 與 `git diff --check` 通過。

## 0.9.1 - 2026-09-21

### Fixed

- 修正部門詞彙庫管理頁面切換非 default 詞彙庫時仍顯示 default badge 的前端狀態問題。
- 以 API 回傳的 `selected_library.is_default` 作為目前 badge 的唯一來源，避免舊列表狀態覆蓋正確值。
- 透過版本號更新 static asset cache busting，避免瀏覽器或 Nginx 使用舊版 `glossary_manager.js`。

### Validation

- 已通過詞彙庫管理、版本與 API regression tests。
- 已通過 JavaScript syntax check 與 `git diff --check`。

## 0.9.0 - 2026-09-21

### Added

- 新增 Local Translation Provider 的正式部署設定與 fail-closed 啟動驗收流程。
- Word 地端翻譯失敗會記錄安全的 provider、model、failure kind、job id 與 component，並可透過既有 Teams Alert 通知。
- 補充地端 Word provider 的 `.env`、離線 endpoint、Stage 2、併發、RPM、thinking mode 與人工驗收指引。

### Changed

- 地端 Word provider 啟用時，production startup 會檢查 `LOCAL_WORD_BASE_URL`、`LOCAL_WORD_API_KEY` 與 `LOCAL_WORD_MODEL`；停用時不要求這些設定。
- 擴充 Teams Alert 安全欄位，支援地端 provider 的 `provider`、`model` 與 `component`。

### Security

- 地端 job-level failure 的 System Error、Teams Alert 與 job error 不再保存 endpoint、API key、raw request、原文或譯文。
- 地端 endpoint 可在 startup 時離線；連線失敗由實際 job fail-closed 處理，且不會 fallback 到 Cloud Translation Provider。

### Validation

- 已通過 local Word fail-closed、單次 System Error、Teams Alert 安全欄位與禁止 cloud client 呼叫的回歸測試。
- 已通過 Python compile、`git diff --check` 與相關 Word、worker、alert 測試。
- 完整 pytest collection 仍受 repository 內 PaddleX 範例缺少 optional dependencies 影響，未納入本次功能失敗判定。

## 0.8.0 - 2026-09-16

### Added

- 發布 Department Glossary typed validation 文件，正式說明 `strict_required`、`lexical_required`、`reference_only` 的用途、runtime 行為與 artifact 判讀方式。
- 新增 validation review CSV 操作文件，涵蓋 `scripts/export_department_glossary_validation_review.py` 匯出、`scripts/apply_department_glossary_validation_review.py` dry-run 與 `--apply` 套用流程。
- 補齊 Typed Glossary Validation release guide 與文件索引測試，讓系統說明文件、ADR 與 domain vocabulary cross-reference 可被回歸測試鎖住。

### Changed

- Department Glossary regression acceptance 文件新增 typed validation 驗收項目，涵蓋 DB default、CSV export/import、Word、PDF batch/realtime、Markdown runtime behavior 與 `glossary_validation.json` artifact。

### Migration

- 正式部署前需確認 SQL Server 已套用 `0007_add_department_glossary_validation_type.py` migration，或 `department_glossary_entries.validation_type` 已存在且 default 為 `strict_required`。
- 若要分類既有詞彙，先匯出 review CSV，人工審核 `reviewed_validation_type` 後先 dry-run，再使用 `--apply` 寫回 SQL。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_typed_glossary_validation_docs.py -q`，結果為 2 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_department_glossary_regression_acceptance.py::test_department_glossary_sql_first_regression_acceptance_guide_is_complete tests/test_app_version.py::test_app_version_comes_from_project_metadata tests/test_app_version.py::test_version_management_docs_and_changelog_exist -q`，結果為 3 passed。
- 已執行 `git diff --check`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest -q tests`，結果為 673 passed、16 failed。16 個失敗集中於既有 `tests/test_app.py` route/auth/signature/warning baseline、`tests/test_operations_cli.py` sqlite roles table baseline，以及既有 glossary entry tuple expectation / traceability baseline；未出現在 #106 新增 documentation/version tests。

## 0.7.1 - 2026-09-15

### Changed

- Word 翻譯 debug artifact 文件改以 `word_translation_lifecycle.json` 作為人工除錯第一入口，並明確區分 Stage 1、Stage 2、final translation 與 writeback provenance。
- Stage 2 與 Word Local Batch Runner 操作文件補充 canonical artifact 位置：Word debug artifacts 以 job root 為準，`output/` 不再視為 debug artifact 鏡像位置。
- 新增 ADR-0011，記錄 Word translation lifecycle artifact 的人工除錯入口決策，以及 `word_stage_2_post_edit.json` 不是 final truth 的 trade-off。

### Fixed

- Word Local Batch Runner 建立的 runner-owned job 不再被 worker orphan recovery 重排後重複執行，避免 `output/translation_output` 與 `out/word_overlay/<job_id>` debug artifacts 來自不同執行輪次。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/pytest -q tests/test_job_store.py::test_recover_orphaned_active_jobs_requeues_running_rows tests/test_job_store.py::test_recover_orphaned_active_jobs_keeps_external_runner_owned_rows tests/test_word_translate.py::test_enqueue_word_job_from_upload_stores_creator_name tests/test_word_translate.py::test_enqueue_word_job_from_upload_can_create_non_queued_runner_job tests/test_word_batch_runner.py::test_synchronous_word_pipeline_executor_passes_expected_job_configuration`，結果為 5 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest -q tests/test_word_batch_runner.py`，結果為 25 passed。
- 已執行 #98 lifecycle 精準測試組，結果為 7 passed。

## 0.7.0 - 2026-09-08

### Added

- 新增 append-only `glossary_audit_events` SQL table/model/migration，用於記錄 Department Glossary library 與 entry lifecycle。
- 新增 glossary audit event service/query seam，可依 target、actor、action 查詢未來 UI 需要的審計事件。
- Department Glossary library create/update/disable/activate 與 entry create/update/disable 會寫入 before/after domain JSON snapshot。
- 詞彙庫管理 API 與匯入套用流程產生的 glossary 變更會記錄登入者 work_id；CLI/service 變更會使用傳入 work-id，否則記為 `system`。

### Changed

- Department Glossary schema control 與 SQL Server init script 納入 `glossary_audit_events`。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_audit_events.py tests/test_department_glossary_import_cli.py tests/test_department_glossary_sql.py tests/test_glossary_management.py -q`，結果為 60 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_api_route_registration.py tests/test_app_version.py -q`，結果為 5 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 564 passed / 8 failed；失敗項目為既有 baseline，未指向 glossary audit 變更。

## 0.6.9 - 2026-09-08

### Fixed

- 修正 Department Glossary library 停用後無法重新啟用的問題，新增 activate API 與管理頁啟用按鈕。
- 非管理員進入詞彙庫管理頁時改為唯讀模式，隱藏並停用寫入 controls，避免 403 後被誤認為操作成功。
- 更新系統版本號以刷新 glossary 管理頁靜態 JS cache，避免瀏覽器沿用舊狀態切換邏輯。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_management.py::test_department_glossary_library_lifecycle_api_create_update_disable -q`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_management.py::test_glossary_page_marks_non_admin_as_read_only_when_auth_enabled tests/test_glossary_management.py::test_glossary_page_allows_admin_write_controls_when_auth_enabled tests/test_glossary_management.py::test_glossary_write_paths_require_admin_when_auth_enabled tests/test_glossary_management.py::test_glossary_write_paths_allow_admin_when_auth_enabled -q`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_management.py tests/test_api_route_registration.py tests/test_app_version.py -q`，結果為 37 passed。
- 已執行 `node --check static/glossary_manager.js` 與 `PYTHONPATH=. .venv/bin/python -m py_compile app/blueprints/main/routes.py app/services/glossary.py app/blueprints/api/glossary_routes.py tests/test_glossary_management.py tests/test_api_route_registration.py`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 556 passed、8 failed；8 個失敗仍集中於既有 `tests/test_app.py` 與 `tests/test_operations_cli.py` baseline，未出現在 #80 新增 glossary non-admin UI tests。

## 0.6.8 - 2026-09-07

### Added

- 詞彙庫管理頁支援切換目前選取的 Department Glossary library，entry 搜尋與清單只顯示該 library 的詞彙。
- 新增 selected-library scoped entry upsert/update/disable API，管理員可在目前詞彙庫新增、更新與停用詞彙，且不暴露 hard delete。
- 詞彙庫管理頁新增顯示停用詞彙切換，預設只列出 active entries。
- 新增 selected-library JSON import/export API；Excel/JSON 匯入預覽、套用與匯出也可依 `library_id` 限定目前詞彙庫。

### Changed

- 詞彙庫管理 UI 的新增、儲存、停用、匯入與匯出流程改為使用目前選取的 Department Glossary library，不再固定寫入 default library。
- 保留 legacy `/api/glossary` 與未指定 `library_id` 的 Excel export default-library behavior，避免破壞既有呼叫。

### Fixed

- 修正 entry 編輯 source term 時不應新增另一筆 active entry 的問題，改為用 entry id 更新原 row。
- 修正停用 Department Glossary library 後無法從管理頁重新啟用的問題。
- 匯入預覽表格會 escape 上傳檔/資料庫內容，避免詞彙內容被當成 HTML 插入。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/python -m py_compile app/services/glossary.py app/blueprints/api/glossary_routes.py tests/test_glossary_management.py tests/test_api_route_registration.py`，結果通過。
- 已執行 `node --check static/glossary_manager.js`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_management.py tests/test_api_route_registration.py -q`，結果為 31 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_department_glossary_sql.py -q`，結果為 16 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 554 passed、8 failed；8 個失敗仍集中於既有 `tests/test_app.py` 與 `tests/test_operations_cli.py` baseline，未出現在 #77 新增 Department Glossary entries 多 library 管理 tests。

## 0.6.7 - 2026-09-07

### Added

- 詞彙庫管理頁新增 Department Glossary library lifecycle 管理區，可建立、更新與停用部門詞彙庫。
- 新增 Department Glossary library API，建立時由系統產生不可由 request 覆寫的穩定 code，更新時只允許修改顯示名稱與部門代碼。
- 停用 library 時會檢查 queued/running/cancel_requested jobs，若仍有任務引用會回傳清楚錯誤並阻擋停用。

### Changed

- 詞彙庫管理 payload 會列出 active 與 inactive libraries，讓歷史 trace 仍能顯示停用 library metadata；新任務上傳 selector 仍只列出 active libraries。
- 管理 UI 不提供 hard delete，停用後保留 SQL 記錄與歷史追溯能力。

### Fixed

- 修正 default 法規文管部 library 在管理 payload refresh 時被重設，保留管理員改名、部門代碼調整與停用結果。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/python -m py_compile app/services/glossary.py app/blueprints/api/glossary_routes.py tests/test_glossary_management.py`，結果通過。
- 已執行 `node --check static/glossary_manager.js`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_management.py -q`，結果為 21 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_app.py -k 'department_glossary_selector or upload_workspaces_show_blank_active_department_glossary_selector' -q`，結果為 1 passed、87 deselected。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_department_glossary_sql.py tests/test_api_route_registration.py -q`，結果為 17 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 545 passed、8 failed；8 個失敗仍集中於既有 `tests/test_app.py` 與 `tests/test_operations_cli.py` baseline，未出現在 #76 新增 Department Glossary library lifecycle tests。

## 0.6.6 - 2026-09-07

### Changed

- Editor 單框重翻、多框重翻與區域補翻改為沿用 job 的 Selected Department Glossary，在執行時從 job config/meta/SQL payload 解析 selected library 並載入目前 SQL active entries。
- Editor retranslation request 內即使帶入 `department_glossary_library_id`，也不會覆寫原 job 的 selected glossary，避免同一份文件術語來源不一致。
- Editor retranslation 會同步更新 job 的 Department Glossary trace metadata/context artifact，讓補翻後仍可追溯 glossary 來源。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/python -m py_compile app/services/job_glossary.py app/blueprints/api/shared.py app/services/__init__.py app/blueprints/api/editor_routes.py tests/test_editor_selected_department_glossary.py`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_editor_selected_department_glossary.py -q`，結果為 3 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_api_route_registration.py tests/test_api_timeout.py -q`，結果為 8 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_app.py -k 'retranslate_region or retranslate_box or retranslate_boxes or glossary_retranslate or region_ocr_preview' -q`，結果為 6 passed、63 deselected。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_job_traceability.py -q`，結果為 7 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 536 passed、8 failed；8 個失敗仍集中於既有 `tests/test_app.py` 與 `tests/test_operations_cli.py` baseline，未出現在 #75 新增 Editor Selected Department Glossary tests。

## 0.6.5 - 2026-09-07

### Changed

- PDF 原版面翻譯、PDF 翻譯重建與 Word 原版面翻譯 worker 改為在執行時依 job metadata/payload 載入 Selected Department Glossary 的 SQL active entries。
- Worker 遇到執行時已停用的 selected library 會讓 job 明確失敗，不再 fallback 到 `法規文管部`。
- Glossary 查詢在 `source_lang=auto` 時統一以 `zh` 查詢，並保留 Required Glossary Term validation、longest-match behavior 與 glossary priority over TM。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/python -m py_compile app/services/glossary.py app/services/batch.py app/services/realtime_translate.py app/services/word_translate.py app/services/doc_workspace.py app/services/markdown_translate.py tests/test_selected_department_glossary_workers.py`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_selected_department_glossary_workers.py -q`，結果為 8 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_glossary_job_traceability.py tests/test_department_glossary_sql.py tests/test_sql_glossary_translation_facade.py -q`，結果為 27 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_markdown_translate_html.py tests/test_translation_memory_regression.py -q`，結果為 18 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_word_translate.py tests/test_realtime_translate.py tests/test_batch_dedup.py -q`，結果為 148 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 533 passed、8 failed；8 個失敗仍集中於既有 `tests/test_app.py` 與 `tests/test_operations_cli.py` baseline，未出現在 #74 新增 Selected Department Glossary worker tests。

## 0.6.4 - 2026-09-07

### Added

- PDF 原版面翻譯、PDF 翻譯重建與 Word 原版面翻譯上傳表單新增空白預設的 Department Glossary selector，只列出 active libraries，顯示格式為 `name (department_code)`。
- 三個 user-facing job submission route 會使用 Selected Department Glossary contract 驗證 `department_glossary_library_id`，缺漏或不可用選擇會回傳 `請選擇部門詞彙庫` 等 400 validation message。
- 三種新 job 建立流程會把 selected Department Glossary metadata 寫入 job meta 與 SQL payload：library id、code、name、department code、creation-time active entry count。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/python -m py_compile app/blueprints/main/routes.py app/services/pipeline.py app/services/doc_workspace.py app/services/word_translate.py tests/test_app.py`，結果通過。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_app.py -k 'upload_workspaces or enqueue_user_facing_jobs_persist_department_glossary_metadata or upload_pdf_overlay or upload_word_workspace or upload_doc_workspace or upload_rejects_when_submit_quota' -q`，結果為 17 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_word_translate.py -q`，結果為 63 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_department_glossary_sql.py -q`，結果為 16 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 525 passed、8 failed；失敗集中於既有 `tests/test_app.py` 與 `tests/test_operations_cli.py` baseline，未出現在 #73 新增 Selected Department Glossary submission tests。

## 0.6.3 - 2026-09-07

### Added

- 新增 Selected Department Glossary request/validation contract，可解析 `department_glossary_library_id`、回傳 selected library metadata、允許 active empty library、拒絕 missing/invalid/unknown/inactive user-facing selections，並保留 legacy/internal fallback 到 `法規文管部`。
- Department Glossary context config 新增 `department_glossary_department_code`，讓後續 job submission、worker 與 editor selected glossary flow 可共用同一份 metadata contract。

### Validation

- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_department_glossary_sql.py -k selected_department_glossary -q`，結果為 4 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests/test_department_glossary_sql.py tests/test_glossary_job_traceability.py tests/test_sql_glossary_translation_facade.py -q`，結果為 27 passed。
- 已執行 `PYTHONPATH=. .venv/bin/pytest tests -q`，結果為 521 passed、8 failed；失敗集中於既有 `tests/test_app.py` 與 `tests/test_operations_cli.py` baseline，未出現在 #72 新增 Selected Department Glossary resolver 測試。

## 0.6.2 - 2026-09-07

### Added

- 新增 Department Glossary SQL-first 整體回歸測試與人工驗收案例，對應 SQL storage、JSON import、API compatibility、PDF/Word/Markdown 翻譯、TM priority、Stage 2 validation 與 job traceability。
- 新增 #70 可執行整合 regression 測試，涵蓋 SQL import/API/department isolation、PDF batch glossary/TM priority/glossary hits 與 Stage 2 Required Glossary validation。
- 新增文件回歸測試，鎖住 #70 acceptance checklist、建議 pytest 指令、人工驗收步驟與 known baseline failures 記錄要求。

### Validation

- 已執行 Department Glossary SQL-first targeted regression suite，結果為 65 passed。
- 已執行 full test suite：`PYTHONPATH=. .venv/bin/pytest -q`；collection 階段出現 27 個 known baseline errors，皆來自 `PaddleX/api_examples/pipelines/test_*` 範例測試缺少 PaddleX extra dependencies 或 `paddle` module，未進入本專案 `tests/` 回歸測試執行階段。
- 已補跑本專案測試目錄：`PYTHONPATH=. .venv/bin/pytest tests -q`；結果為 518 passed、7 failed。7 個 known baseline failures 為 `tests/test_app.py::test_upload_template_source_creates_draft`、`tests/test_app.py::test_editor_page_shows_template_entry`、`tests/test_app.py::test_ocr_retry_warning_is_visible_in_jobs_list`、`tests/test_app.py::test_doc_jobs_download_docx_returns_zip`、`tests/test_app.py::test_run_ocr_pipeline_job_skips_paragraph_align_for_general_force`、`tests/test_operations_cli.py::test_seed_bootstrap_populates_auth_defaults`、`tests/test_operations_cli.py::test_seed_bootstrap_uses_initial_admin_work_ids_config`；這些失敗不在 #70 新增 Department Glossary regression 測試範圍。

## 0.6.1 - 2026-09-07

### Added

- 新增 Department Glossary SQL transition 操作指引，涵蓋 SQL-first 模型、JSON dry-run/apply 匯入、API 與翻譯人工驗收、job trace、rollback/fallback 與版本更新提醒。

### Changed

- 補齊環境與 release 文件檢查，讓 `TRANSLATION_GLOSSARY_SOURCE`、`GLOSSARY_CONTEXT_ARTIFACT_ENABLED`、`glossary_hits.json` 與 `department_glossary_*` trace 的操作說明可被測試鎖住。

## 0.6.0 - 2026-09-07

### Added

- 新增 `GLOSSARY_CONTEXT_ARTIFACT_ENABLED` opt-in debug 開關；開啟後才會輸出 `glossary_context.json`，記錄 Department Glossary 來源、library id/code/name、entry count 與完整 entries snapshot。
- Job list payload 新增 `glossary_context_url`，讓已登記的 glossary context artifact 可被 job detail/API 取用。

### Changed

- PDF batch/realtime `batch_config.json` 與 Word/PDF rebuild job payload 會同步保存 `department_glossary_*` minimal trace 欄位；舊 job 沒有這些欄位仍可正常讀取。
- `glossary_context.json` 不再預設為每個 job 產生，日常人工查核以 `glossary_hits.json` 為主。

## 0.5.0 - 2026-09-04

### Changed

- 翻譯流程使用的 glossary facade 預設改讀 SQL-backed 預設 Department Glossary。
- 保留 legacy JSON glossary mode，可透過 `TRANSLATION_GLOSSARY_SOURCE=json` 明確切回舊來源；來源設定只允許 `sql` 或 `json`，避免拼字錯誤被靜默吞掉。
- Required Glossary Term wrapper、longest-match / overlap 處理、TM priority 與既有翻譯流程維持透過高階 facade 整合。

## 0.4.0 - 2026-09-04

### Changed

- Glossary 管理 API 改由預設「法規文管部」Department Glossary SQL 資料提供相容欄位。
- `/api/glossary/library` 保留 `system_glossary`、`user_glossary`、`effective_glossary`，並新增 `libraries`、`selected_library`、`entries` library-aware payload。
- 既有 `/api/glossary` 與 system glossary Excel import/apply/export endpoints 保留 request/response shape，但寫入與讀取預設 Department Glossary SQL 資料。
- AUTH_ENABLED 時，glossary 寫入路徑限定 admin 使用者。

## 0.3.0 - 2026-09-04

### Added

- 新增 Department Glossary JSON 匯入 CLI，支援 dry-run 與 apply 模式。
- 匯入既有 JSON glossary 到預設「法規文管部」詞彙庫，並回報新增、更新、未變更、無效項目與重複來源詞。
- 匯入流程可重複執行且不會建立重複 active entries；既有 JSON 檔不會被刪除或改寫。

### Migration

- 使用此 CLI 前需先具備 `0.2.0` 的 Department Glossary SQL schema。

## 0.2.0 - 2026-09-04

### Added

- 建立 Department Glossary SQL-first 基礎資料表與 Alembic migration，支援部門詞彙庫與詞彙 entries。
- 新增 Department Glossary service facade，可建立/取得預設「法規文管部」詞彙庫，並新增、更新、停用、列出詞彙。
- 保留既有 JSON-backed glossary 行為，尚未切換翻譯流程。

### Migration

- 新增 `department_glossary_libraries` 與 `department_glossary_entries` schema，正式部署前需套用 migration 或更新 SQL Server schema。

## 0.1.1 - 2026-09-04

### Fixed

- 改善 Teams Alert 警報內容，將清洗後的錯誤摘要附加到警報訊息，讓 OCR API timeout、資料庫連線等系統錯誤可直接從 Teams 判斷原因。
- 保留 Teams Alert 敏感資訊防護，避免 traceback、credential、raw request body、完整 URL query 等內容外洩。

## 0.1.0 - 2026-09-03

### Added

- 建立初始系統版本號管理規則。
- 以 `pyproject.toml` 的 `[project].version` 作為單一版本來源。
- 系統畫面顯示目前版本，例如 `v0.1.0`。
