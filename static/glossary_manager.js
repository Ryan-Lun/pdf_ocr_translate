const glossaryRootEl = document.getElementById("glossaryManagerRoot");
const glossaryCanWrite = glossaryRootEl?.dataset.glossaryCanWrite !== "false";
const glossarySearchEl = document.getElementById("glossarySearch");
const glossaryFilterEl = document.getElementById("glossaryFilter");
const glossaryRefreshBtn = document.getElementById("glossaryRefreshBtn");
const includeInactiveEntriesEl = document.getElementById("includeInactiveEntries");
const glossaryNewBtn = document.getElementById("glossaryNewBtn");
const glossaryStatusEl = document.getElementById("glossaryStatus");
const glossaryListEl = document.getElementById("glossaryList");
const glossaryEmptyEl = document.getElementById("glossaryEmpty");
const systemGlossaryFileEl = document.getElementById("systemGlossaryFile");
const exportSystemGlossaryBtn = document.getElementById("exportSystemGlossaryBtn");
const exportGlossaryJsonBtn = document.getElementById("exportGlossaryJsonBtn");
const glossaryExportMenuBtn = document.getElementById("glossaryExportMenuBtn");
const glossaryExportMenu = document.getElementById("glossaryExportMenu");
const selectedLibraryNameEl = document.getElementById("selectedLibraryName");
const selectedLibraryStatusEl = document.getElementById("selectedLibraryStatus");
const selectedLibraryDefaultEl = document.getElementById("selectedLibraryDefault");
const previewSystemGlossaryBtn = document.getElementById("previewSystemGlossaryBtn");
const applySystemGlossaryBtn = document.getElementById("applySystemGlossaryBtn");
const systemImportStatusEl = document.getElementById("systemImportStatus");
const systemImportSummaryEl = document.getElementById("systemImportSummary");
const systemImportPreviewEl = document.getElementById("systemImportPreview");
const systemImportPreviewContentEl = document.getElementById("systemImportPreviewContent");
const systemImportTargetEl = document.getElementById("systemImportTarget");
const classificationPreviewFileEl = document.getElementById("classificationPreviewFile");
const createClassificationPreviewBtn = document.getElementById("createClassificationPreviewBtn");
const classificationPreviewStatusEl = document.getElementById("classificationPreviewStatus");
const classificationPreviewPanelEl = document.getElementById("classificationPreviewPanel");
const classificationPreviewSummaryEl = document.getElementById("classificationPreviewSummary");
const classificationPreviewFilterEl = document.getElementById("classificationPreviewFilter");
const classificationPreviewRowsEl = document.getElementById("classificationPreviewRows");
const applyClassificationPreviewBtn = document.getElementById("applyClassificationPreviewBtn");
const discardClassificationPreviewBtn = document.getElementById("discardClassificationPreviewBtn");
const glossaryCurrentLibraryTitleEl = document.getElementById("glossaryCurrentLibraryTitle");
const effectiveCountEl = document.getElementById("effectiveCount");
const systemCountEl = document.getElementById("systemCount");
const userCountEl = document.getElementById("userCount");
const overrideCountEl = document.getElementById("overrideCount");
const detailTitleEl = document.getElementById("detailTitle");
const detailBadgeEl = document.getElementById("detailBadge");
const detailMetaEl = document.getElementById("detailMeta");
const detailCnEl = document.getElementById("detailCn");
const detailEnEl = document.getElementById("detailEn");
const detailStrictRequiredEl = document.getElementById("detailStrictRequired");
const detailClassificationEl = document.getElementById("detailClassification");
const saveGlossaryBtn = document.getElementById("saveGlossaryBtn");
const deleteGlossaryBtn = document.getElementById("deleteGlossaryBtn");
const overrideGlossaryBtn = document.getElementById("overrideGlossaryBtn");
const libraryNewBtn = document.getElementById("libraryNewBtn");
const libraryStatusEl = document.getElementById("libraryStatus");
const libraryListEl = document.getElementById("libraryList");
const libraryDetailTitleEl = document.getElementById("libraryDetailTitle");
const libraryDetailBadgeEl = document.getElementById("libraryDetailBadge");
const libraryCodeEl = document.getElementById("libraryCode");
const libraryNameEl = document.getElementById("libraryName");
const libraryDepartmentCodeEl = document.getElementById("libraryDepartmentCode");
const saveLibraryBtn = document.getElementById("saveLibraryBtn");
const activateLibraryBtn = document.getElementById("activateLibraryBtn");
const disableLibraryBtn = document.getElementById("disableLibraryBtn");
const glossaryTabEls = Array.from(document.querySelectorAll("[data-glossary-tab]"));
const glossaryTabPanelEls = Array.from(document.querySelectorAll("[data-glossary-panel]"));

const glossaryState = {
  systemGlossary: [],
  userGlossary: [],
  effectiveGlossary: [],
  selectedCn: null,
  selectedEntryId: null,
  mode: "new",
  pendingSystemImport: null,
  classificationPreview: null,
  classificationPreviewPollToken: 0,
  libraries: [],
  selectedLibraryId: null,
  selectedLibrarySnapshot: null,
  libraryMode: "new",
  includeInactiveEntries: false,
  importPreviewLimits: {
    preview: 30,
  },
  importPreviewStatusFilter: "all",
};

const importStatusLabelMap = {
  add: "新增",
  update: "更新",
  unchanged: "未變更",
  duplicate: "重複",
  invalid: "無效",
};

const importPreviewStatusPriority = {
  update: 0,
  add: 1,
  unchanged: 2,
  duplicate: 3,
  invalid: 4,
};

function activateGlossaryTab(tabName) {
  const activeTabName = ["entries", "import", "settings"].includes(tabName) ? tabName : "entries";
  glossaryTabEls.forEach((tab) => {
    const isActive = tab.dataset.glossaryTab === activeTabName;
    tab.classList.toggle("is-active", isActive);
    tab.setAttribute("aria-selected", String(isActive));
  });
  glossaryTabPanelEls.forEach((panel) => {
    panel.hidden = panel.dataset.glossaryPanel !== activeTabName;
  });
}

function sortImportPreviewRows(rows) {
  return rows
    .map((row, index) => ({ row, index }))
    .sort((left, right) => {
      const leftPriority = importPreviewStatusPriority[left.row?.status] ?? 99;
      const rightPriority = importPreviewStatusPriority[right.row?.status] ?? 99;
      return leftPriority - rightPriority || left.index - right.index;
    })
    .map((item) => item.row);
}

function getImportPreviewStatusCounts(rows) {
  return rows.reduce((counts, row) => {
    const status = row?.status || "unknown";
    counts.all += 1;
    counts[status] = (counts[status] || 0) + 1;
    return counts;
  }, { all: 0, add: 0, update: 0, unchanged: 0 });
}

function setGlossaryStatus(message, isError = false) {
  if (!glossaryStatusEl) return;
  glossaryStatusEl.textContent = message || "";
  glossaryStatusEl.classList.toggle("glossary-status--error", Boolean(isError));
  glossaryStatusEl.classList.toggle("glossary-status--success", Boolean(message) && !isError);
}

function setLibraryStatus(message, isError = false) {
  if (!libraryStatusEl) return;
  libraryStatusEl.textContent = message || "";
  libraryStatusEl.classList.toggle("glossary-status--error", Boolean(isError));
  libraryStatusEl.classList.toggle("glossary-status--success", Boolean(message) && !isError);
}

function normalizeText(value) {
  return String(value || "").trim();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function readonlyGlossaryMessage() {
  return "僅管理員可修改詞彙庫";
}

function requireGlossaryWrite(statusSetter = setGlossaryStatus) {
  if (glossaryCanWrite) return true;
  statusSetter(readonlyGlossaryMessage(), true);
  return false;
}

function setWriteControlState(button, { hidden = false, disabled = false } = {}) {
  if (!button) return;
  button.hidden = hidden || !glossaryCanWrite;
  button.disabled = disabled || !glossaryCanWrite;
  if (!glossaryCanWrite) {
    button.setAttribute("aria-disabled", "true");
  } else {
    button.removeAttribute("aria-disabled");
  }
}


function setSystemImportStatus(message, isError = false) {
  if (!systemImportStatusEl) return;
  systemImportStatusEl.textContent = message || "";
  systemImportStatusEl.classList.toggle("glossary-status--error", Boolean(isError));
}

function getEffectiveEntry(cn) {
  return glossaryState.effectiveGlossary.find((item) => item.cn === cn) || null;
}

function getSelectedEntry() {
  if (glossaryState.selectedEntryId != null) {
    return glossaryState.effectiveGlossary.find((item) => Number(item.entry_id || item.id) === Number(glossaryState.selectedEntryId)) || null;
  }
  return glossaryState.selectedCn ? getEffectiveEntry(glossaryState.selectedCn) : null;
}

function hasPendingGlossaryChanges() {
  const currentCn = normalizeText(detailCnEl?.value);
  const currentEn = normalizeText(detailEnEl?.value);
  const strictRequired = Boolean(detailStrictRequiredEl?.checked);
  const entry = getSelectedEntry();

  if (glossaryState.mode === "new") {
    return Boolean(currentCn || currentEn || strictRequired);
  }
  if (!entry || entry.status === "disabled") {
    return false;
  }
  return currentCn !== normalizeText(entry.cn)
    || currentEn !== normalizeText(entry.en)
    || strictRequired !== (entry.validation_type === "strict_required");
}


function renderClassification(entry) {
  if (!detailClassificationEl) return;
  if (!entry || !entry.classification_status || entry.classification_status === "not_classified") {
    detailClassificationEl.textContent = "尚未完成分類";
    return;
  }
  if (entry.classification_status === "manual") {
    detailClassificationEl.textContent = "分類：固定使用（人工指定）";
    return;
  }
  const source = entry.classification_source === "ai" ? "AI 建議" : "安全回退";
  const reason = normalizeText(entry.classification_reason);
  detailClassificationEl.textContent = reason ? `分類：${entry.validation_type}（${source}）：${reason}` : `分類：${entry.validation_type}（${source}）`;
}


function syncGlossaryActionState() {
  if (!saveGlossaryBtn || saveGlossaryBtn.hidden) return;
  if (!glossaryCanWrite) {
    saveGlossaryBtn.disabled = true;
    return;
  }
  const hasChanges = hasPendingGlossaryChanges();
  saveGlossaryBtn.disabled = !hasChanges;
}

function resetImportPreviewLimits() {
  glossaryState.importPreviewLimits = {
    preview: 30,
  };
  glossaryState.importPreviewStatusFilter = "all";
}

function rebuildEffectiveGlossary() {
  glossaryState.effectiveGlossary = glossaryState.systemGlossary.map((item) => ({
    entry_id: item.entry_id || item.id || null,
    cn: normalizeText(item.cn),
    en: normalizeText(item.en),
    source: "system",
    overridden: false,
    system_en: normalizeText(item.en),
    user_en: null,
    status: item.status || "active",
    validation_type: item.validation_type || "strict_required",
    classification_source: item.classification_source || "legacy",
    classification_status: item.classification_status || "not_classified",
    suggested_validation_type: item.suggested_validation_type || null,
    classification_reason: item.classification_reason || null,
    classifier_model: item.classifier_model || null,
    classified_at: item.classified_at || null,
  })).filter((item) => item.cn && item.en);
}


function renderSummary() {
  const activeCount = glossaryState.effectiveGlossary.filter((item) => item.status !== "disabled").length;
  const inactiveCount = glossaryState.effectiveGlossary.filter((item) => item.status === "disabled").length;
  if (effectiveCountEl) effectiveCountEl.textContent = String(activeCount);
  if (systemCountEl) systemCountEl.textContent = String(activeCount);
  if (userCountEl) userCountEl.textContent = String(inactiveCount);
  if (overrideCountEl) overrideCountEl.textContent = String(glossaryState.effectiveGlossary.length);
}


function renderSystemImportPreview() {
  if (!systemImportSummaryEl || !systemImportPreviewEl || !systemImportPreviewContentEl || !applySystemGlossaryBtn) return;
  const payload = glossaryState.pendingSystemImport;
  if (!payload) {
    setWriteControlState(applySystemGlossaryBtn, { hidden: true, disabled: true });
    systemImportSummaryEl.hidden = true;
    systemImportPreviewEl.hidden = true;
    systemImportSummaryEl.innerHTML = "";
    systemImportPreviewContentEl.innerHTML = "";
    setWriteControlState(applySystemGlossaryBtn, { hidden: true, disabled: true });
    return;
  }

  const summary = payload.summary || {};
  const duplicates = Array.isArray(payload.duplicates) ? payload.duplicates : [];
  const invalidRows = Array.isArray(payload.invalid_rows) ? payload.invalid_rows : [];
  const previewRows = Array.isArray(payload.preview_rows) ? payload.preview_rows : [];
  const activePreviewStatusFilter = glossaryState.importPreviewStatusFilter || "all";
  const hasBlockingIssues = duplicates.length > 0 || invalidRows.length > 0;
  const previewLimit = glossaryState.importPreviewLimits.preview;
  const unifiedRows = sortImportPreviewRows([
    ...previewRows.map((row) => ({
      status: row.status,
      rowLabel: "-",
      cn: row.cn,
      currentEn: row.current_en || "-",
      nextEn: row.next_en || "",
      note: "",
    })),
    ...duplicates.map((row) => ({
      status: "duplicate",
      rowLabel: row.row ? `row ${row.row}` : "-",
      cn: row.cn,
      currentEn: row.previous_en || "-",
      nextEn: row.en || "",
      note: "重複詞彙，僅匯入一筆",
    })),
    ...invalidRows.map((row) => ({
      status: "invalid",
      rowLabel: row.row ? `row ${row.row}` : "-",
      cn: row.cn || "-",
      currentEn: "-",
      nextEn: row.en || "-",
      note: row.reason || "invalid",
    })),
  ]);
  const previewStatusCounts = getImportPreviewStatusCounts(unifiedRows);
  const filteredPreviewRows = activePreviewStatusFilter === "all"
    ? unifiedRows
    : unifiedRows.filter((row) => row.status === activePreviewStatusFilter);
  const visibleRows = filteredPreviewRows.slice(0, previewLimit);

  setWriteControlState(applySystemGlossaryBtn, { hidden: false });
  systemImportSummaryEl.hidden = false;
  systemImportPreviewEl.hidden = false;
  setWriteControlState(applySystemGlossaryBtn, {
    hidden: false,
    disabled: !Array.isArray(payload.items) || payload.items.length === 0 || hasBlockingIssues,
  });

  const summaryBadges = [
    ["all", "匯入筆數", summary.incoming || previewStatusCounts.all, ""],
    ["add", "新增", summary.additions || 0, "job-badge--form"],
    ["update", "更新", summary.updates || 0, "job-badge--general_force"],
    ["unchanged", "未變更", summary.unchanged || 0, ""],
    ["duplicate", "重複", duplicates.length, ""],
    ["invalid", "無效", invalidRows.length, ""],
  ];
  systemImportSummaryEl.innerHTML = summaryBadges.map(([value, label, count, badgeClass]) => `
    <button class="job-badge glossary-import-summary-badge ${badgeClass}${activePreviewStatusFilter === value ? " is-active" : ""}" type="button" data-preview-status="${value}">${label} ${count}</button>
  `).join("");

  systemImportPreviewContentEl.innerHTML = visibleRows.length ? `
    <div class="glossary-import-table-wrap">
      <table class="glossary-import-table glossary-import-table--preview">
            <thead>
              <tr>
                <th class=''>列號</th>
                <th>中文詞彙</th>
                <th>目前系統英文詞彙</th>
                <th>匯入英文詞彙</th>
                <th>狀態</th>
                <th>說明</th>
              </tr>
            </thead>
            <tbody>
              ${visibleRows.map((row) => `
                <tr>
                  <td>${escapeHtml(row.rowLabel || "")}</td>
                  <td>${escapeHtml(row.cn || "")}</td>
                  <td>${escapeHtml(row.currentEn || "")}</td>
                  <td>${escapeHtml(row.nextEn || "")}</td>
                  <td>
                    <span class="job-badge ${
                      row.status === "update"
                        ? "job-badge--general_force"
                        : row.status === "add"
                          ? "job-badge--form"
                          : row.status === "duplicate" || row.status === "invalid"
                            ? "glossary-import-badge--warning"
                            : ""
                    }">${escapeHtml(importStatusLabelMap[row.status] || row.status)}</span>
                  </td>
                  <td>${escapeHtml(row.note || "")}</td>
                </tr>
              `).join("")}
            </tbody>
      </table>
    </div>
    ${filteredPreviewRows.length > visibleRows.length ? `
      <div class="glossary-import-more">
        <button class="ghost glossary-import-more__btn" type="button" data-more-target="preview">顯示更多 (${filteredPreviewRows.length - visibleRows.length})</button>
      </div>
    ` : ""}
  ` : `
    <div class="hint">目前沒有符合此篩選的匯入詞彙。</div>
  `;

  systemImportSummaryEl.querySelectorAll("[data-preview-status]").forEach((button) => {
    button.addEventListener("click", () => {
      const status = String(button.getAttribute("data-preview-status") || "all");
      glossaryState.importPreviewStatusFilter = ["all", "add", "update", "unchanged", "duplicate", "invalid"].includes(status) ? status : "all";
      glossaryState.importPreviewLimits.preview = 30;
      renderSystemImportPreview();
    });
  });
  systemImportPreviewEl.querySelectorAll("[data-more-target]").forEach((button) => {
    button.addEventListener("click", () => {
      const target = String(button.getAttribute("data-more-target") || "");
      if (target === "preview") {
        glossaryState.importPreviewLimits[target] += 30;
        renderSystemImportPreview();
      }
    });
  });
}


function getSelectedLibrary() {
  if (glossaryState.selectedLibrarySnapshot
      && Number(glossaryState.selectedLibrarySnapshot.id) === Number(glossaryState.selectedLibraryId)) {
    return glossaryState.selectedLibrarySnapshot;
  }
  return glossaryState.libraries.find((library) => Number(library.id) === Number(glossaryState.selectedLibraryId)) || null;
}

function isTrueFlag(value) {
  return value === true || value === 1 || value === "1" || value === "true";
}

function renderSelectedLibraryIdentity() {
  const library = getSelectedLibrary();
  if (!selectedLibraryNameEl || !selectedLibraryStatusEl || !selectedLibraryDefaultEl) return;
  if (!library) {
    selectedLibraryNameEl.textContent = "各部門詞彙庫";
    selectedLibraryStatusEl.textContent = "new";
    selectedLibraryStatusEl.className = "glossary-library-badge";
    selectedLibraryDefaultEl.hidden = true;
    return;
  }
  selectedLibraryNameEl.textContent = library.name || "未命名詞彙庫";
  selectedLibraryStatusEl.textContent = library.is_active ? "active" : "inactive";
  selectedLibraryStatusEl.className = `glossary-library-badge ${library.is_active ? "glossary-library-badge--active" : "glossary-library-badge--inactive"}`;
  selectedLibraryDefaultEl.hidden = !isTrueFlag(library.is_default);
}

function renderLibraryList() {
  renderSelectedLibraryIdentity();
  if (!libraryListEl) return;
  libraryListEl.innerHTML = "";
  const libraries = Array.isArray(glossaryState.libraries) ? glossaryState.libraries : [];
  libraryListEl.disabled = !libraries.length;

  if (!libraries.length) {
    const emptyOption = document.createElement("option");
    emptyOption.value = "";
    emptyOption.textContent = "目前沒有部門詞彙庫";
    libraryListEl.appendChild(emptyOption);
    return;
  }

  if (glossaryState.libraryMode === "new" || !glossaryState.selectedLibraryId) {
    const newOption = document.createElement("option");
    newOption.value = "";
    newOption.textContent = "新增詞彙庫";
    libraryListEl.appendChild(newOption);
  }

  libraries.forEach((library) => {
    const option = document.createElement("option");
    option.value = String(library.id);
    // const status = library.is_active ? "active" : "inactive";
    // const defaultLabel = isTrueFlag(library.is_default) ? " / default" : "";
    // option.textContent = (library.name || "未命名詞彙庫") + " - " + (library.department_code || "-") + " (" + status + defaultLabel + ")";
    option.textContent = (library.name || "未命名詞彙庫") + " - " + (library.department_code || "-");
    option.selected = Number(library.id) === Number(glossaryState.selectedLibraryId);
    libraryListEl.appendChild(option);
  });
}

function selectLibrary(libraryId) {
  if (!libraryId) {
    startNewLibrary();
    return;
  }
  glossaryState.selectedLibraryId = libraryId;
  glossaryState.libraryMode = "edit";
  glossaryState.selectedCn = null;
  glossaryState.selectedEntryId = null;
  glossaryState.mode = "new";
  glossaryState.pendingSystemImport = null;
  resetImportPreviewLimits();
  loadGlossaryLibrary(libraryId);
}

function renderLibraryPanel() {
  const library = getSelectedLibrary();
  const isNew = glossaryState.libraryMode === "new" || !library;
  if (!libraryDetailTitleEl || !libraryDetailBadgeEl || !libraryCodeEl || !libraryNameEl || !libraryDepartmentCodeEl || !saveLibraryBtn || !activateLibraryBtn || !disableLibraryBtn) return;

  if (isNew) {
    if (systemImportTargetEl) systemImportTargetEl.textContent = "尚未選取詞彙庫";
    if (glossaryCurrentLibraryTitleEl) glossaryCurrentLibraryTitleEl.textContent = "尚未選取詞彙庫";
    libraryDetailTitleEl.textContent = "新增詞彙庫";
    libraryDetailBadgeEl.textContent = "new";
    libraryDetailBadgeEl.className = "job-badge job-badge--general";
    libraryCodeEl.value = "";
    libraryNameEl.value = "";
    libraryDepartmentCodeEl.value = "";
    libraryNameEl.disabled = !glossaryCanWrite;
    libraryDepartmentCodeEl.disabled = !glossaryCanWrite;
    saveLibraryBtn.textContent = "新增詞彙庫";
    setWriteControlState(saveLibraryBtn, { disabled: false });
    setWriteControlState(activateLibraryBtn, { hidden: true, disabled: true });
    setWriteControlState(disableLibraryBtn, { hidden: true, disabled: true });
    return;
  }

  if (systemImportTargetEl) systemImportTargetEl.textContent = library.name || "目前選取的部門詞彙庫";
  if (glossaryCurrentLibraryTitleEl) glossaryCurrentLibraryTitleEl.textContent = library.name || "目前選取的部門詞彙庫";
  libraryDetailTitleEl.textContent = library.name || "詞彙庫";
  libraryDetailBadgeEl.textContent = library.is_active ? "active" : "inactive";
  libraryDetailBadgeEl.className = `job-badge ${library.is_active ? "job-badge--form" : ""}`;
  libraryCodeEl.value = library.code || "";
  libraryNameEl.value = library.name || "";
  libraryDepartmentCodeEl.value = library.department_code || "";
  libraryNameEl.disabled = !glossaryCanWrite || !library.is_active;
  libraryDepartmentCodeEl.disabled = !glossaryCanWrite || !library.is_active;
  saveLibraryBtn.textContent = "儲存修改";
  setWriteControlState(saveLibraryBtn, { disabled: !library.is_active });
  setWriteControlState(activateLibraryBtn, { hidden: library.is_active, disabled: library.is_active });
  setWriteControlState(disableLibraryBtn, { hidden: !library.is_active, disabled: !library.is_active });
}

function startNewLibrary() {
  if (!requireGlossaryWrite(setLibraryStatus)) return;
  activateGlossaryTab("settings");
  glossaryState.selectedLibraryId = null;
  glossaryState.selectedLibrarySnapshot = null;
  glossaryState.libraryMode = "new";
  renderLibraryList();
  renderLibraryPanel();
  libraryNameEl?.focus();
}

function applyLibraryPayload(payload) {
  glossaryState.libraries = Array.isArray(payload.libraries) ? payload.libraries : [];
  renderLibraryList();
  renderLibraryPanel();
}

async function saveCurrentLibrary() {
  if (!requireGlossaryWrite(setLibraryStatus)) return;
  const name = normalizeText(libraryNameEl?.value);
  const departmentCode = normalizeText(libraryDepartmentCodeEl?.value);
  if (!name || !departmentCode) {
    setLibraryStatus("請輸入詞彙庫名稱與部門代碼", true);
    return;
  }
  const library = getSelectedLibrary();
  const isNew = glossaryState.libraryMode === "new" || !library;
  const url = isNew ? "/api/glossary/libraries" : `/api/glossary/libraries/${library.id}`;
  const method = isNew ? "POST" : "PATCH";
  const originalText = saveLibraryBtn?.textContent || "儲存";
  if (saveLibraryBtn) {
    saveLibraryBtn.disabled = true;
    saveLibraryBtn.textContent = "儲存中...";
  }
  try {
    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, department_code: departmentCode }),
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) {
      throw new Error(payload.error || "儲存詞彙庫失敗");
    }
    glossaryState.selectedLibraryId = payload.library?.id || glossaryState.selectedLibraryId;
    glossaryState.libraryMode = "edit";
    applyGlossaryPayload(payload);
    renderLibraryList();
    renderLibraryPanel();
    renderSummary();
    renderGlossaryList();
    renderDetailPanel();
    setLibraryStatus(`已儲存詞彙庫「${payload.library?.name || name}」`);
  } catch (error) {
    setLibraryStatus(error.message || "儲存詞彙庫失敗", true);
  } finally {
    if (saveLibraryBtn) {
      saveLibraryBtn.textContent = originalText;
    }
    renderLibraryPanel();
  }
}

async function changeCurrentLibraryActiveState({ active }) {
  if (!requireGlossaryWrite(setLibraryStatus)) return;
  const library = getSelectedLibrary();
  if (!library || library.is_active === active) return;
  const actionLabel = active ? "啟用" : "停用";
  const button = active ? activateLibraryBtn : disableLibraryBtn;
  const progressLabel = active ? "啟用中..." : "停用中...";
  const failureLabel = active ? "啟用詞彙庫失敗" : "停用詞彙庫失敗";
  const successLabel = active ? "已啟用" : "已停用";
  const warning = active
    ? `確定啟用「${library.name}」？啟用後會出現在新任務選單。`
    : `確定停用「${library.name}」？停用後不會出現在新任務選單。`;
  if (!window.confirm(warning)) {
    return;
  }
  const originalText = button?.textContent || `${actionLabel}詞彙庫`;
  if (button) {
    button.disabled = true;
    button.textContent = progressLabel;
  }
  try {
    const endpoint = active ? "activate" : "disable";
    const res = await fetch(`/api/glossary/libraries/${library.id}/${endpoint}`, { method: "POST" });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) {
      throw new Error(payload.error || failureLabel);
    }
    glossaryState.selectedLibraryId = payload.library?.id || library.id;
    glossaryState.libraryMode = "edit";
    applyGlossaryPayload(payload);
    renderLibraryList();
    renderLibraryPanel();
    renderSummary();
    renderGlossaryList();
    renderDetailPanel();
    setLibraryStatus(`${successLabel}詞彙庫「${payload.library?.name || library.name}」`);
  } catch (error) {
    setLibraryStatus(error.message || failureLabel, true);
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = originalText;
    }
    renderLibraryPanel();
  }
}

async function disableCurrentLibrary() {
  await changeCurrentLibraryActiveState({ active: false });
}

async function activateCurrentLibrary() {
  await changeCurrentLibraryActiveState({ active: true });
}

function selectedLibraryQuery() {
  const library = getSelectedLibrary();
  const params = new URLSearchParams();
  if (library?.id) params.set("library_id", String(library.id));
  if (glossaryState.includeInactiveEntries) params.set("include_inactive", "1");
  const query = params.toString();
  return query ? `?${query}` : "";
}

function selectedLibraryEntryBaseUrl() {
  const library = getSelectedLibrary();
  if (!library?.id) return null;
  return `/api/glossary/libraries/${library.id}/entries`;
}

function filteredGlossaryItems() {
  const keyword = normalizeText(glossarySearchEl?.value).toLowerCase();
  const filter = glossaryFilterEl?.value || "all";
  return glossaryState.effectiveGlossary.filter((item) => {
    const isInactive = item.status === "disabled";
    if (!glossaryState.includeInactiveEntries && isInactive) return false;
    if (filter === "inactive" && !isInactive) return false;
    if (filter === "all" && isInactive && !glossaryState.includeInactiveEntries) return false;
    if (!keyword) return true;
    const haystacks = [item.cn, item.en, item.system_en, item.user_en, item.status]
      .map((value) => String(value || "").toLowerCase());
    return haystacks.some((value) => value.includes(keyword));
  });
}


function renderGlossaryList() {
  if (!glossaryListEl || !glossaryEmptyEl) return;
  glossaryListEl.innerHTML = "";
  const items = filteredGlossaryItems();
  glossaryEmptyEl.style.display = items.length ? "none" : "block";
  items.forEach((item) => {
    const entryId = item.entry_id || item.id || null;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "glossary-row";
    if (entryId != null && Number(entryId) === Number(glossaryState.selectedEntryId)) {
      button.classList.add("is-selected");
    }

    const header = document.createElement("div");
    header.className = "glossary-row__header";

    const title = document.createElement("div");
    title.className = "glossary-row__title";
    title.textContent = item.cn;

    const meta = document.createElement("div");
    meta.className = "glossary-row__meta";

    const statusBadge = document.createElement("span");
    statusBadge.className = `job-badge ${item.status === "disabled" ? "" : "job-badge--form"}`;
    statusBadge.textContent = item.status === "disabled" ? "inactive" : "active";
    meta.appendChild(statusBadge);

    header.appendChild(title);
    header.appendChild(meta);
    button.appendChild(header);

    const translation = document.createElement("div");
    translation.className = "glossary-row__translation";
    translation.textContent = item.en;
    button.appendChild(translation);
    button.addEventListener("click", () => {
      glossaryState.selectedEntryId = entryId;
      glossaryState.selectedCn = item.cn;
      glossaryState.mode = "edit";
      renderGlossaryList();
      renderDetailPanel();
    });
    glossaryListEl.appendChild(button);
  });
}


function renderDetailPanel() {
  const entry = getSelectedEntry();
  const isNew = !entry && glossaryState.mode === "new";
  const isInactive = entry?.status === "disabled";

  if (isNew) {
    detailTitleEl.textContent = "新增詞彙";
    detailBadgeEl.textContent = "active";
    detailBadgeEl.className = "job-badge job-badge--form";
    detailMetaEl.textContent = "新增詞彙會寫入目前選取的部門詞彙庫";
    detailCnEl.value = "";
    detailEnEl.value = "";
    detailCnEl.disabled = !glossaryCanWrite;
    detailEnEl.disabled = !glossaryCanWrite;
    detailStrictRequiredEl.checked = false;
    detailStrictRequiredEl.disabled = !glossaryCanWrite;
    renderClassification(null);
    setWriteControlState(saveGlossaryBtn, { hidden: false });
    setWriteControlState(deleteGlossaryBtn, { hidden: true, disabled: true });
    overrideGlossaryBtn.hidden = true;
    saveGlossaryBtn.textContent = "新增詞彙";
    syncGlossaryActionState();
    return;
  }

  if (!entry) {
    detailTitleEl.textContent = "詞彙詳情";
    detailBadgeEl.textContent = "view";
    detailBadgeEl.className = "job-badge";
    detailMetaEl.textContent = "從左側選擇詞彙，或新增詞彙";
    detailCnEl.value = "";
    detailEnEl.value = "";
    detailCnEl.disabled = !glossaryCanWrite;
    detailEnEl.disabled = !glossaryCanWrite;
    detailStrictRequiredEl.checked = false;
    detailStrictRequiredEl.disabled = !glossaryCanWrite;
    renderClassification(null);
    setWriteControlState(saveGlossaryBtn, { hidden: false });
    setWriteControlState(deleteGlossaryBtn, { hidden: true, disabled: true });
    overrideGlossaryBtn.hidden = true;
    saveGlossaryBtn.textContent = "儲存";
    syncGlossaryActionState();
    return;
  }

  detailTitleEl.textContent = entry.cn;
  detailCnEl.value = entry.cn;
  detailEnEl.value = entry.en;
  detailCnEl.disabled = isInactive || !glossaryCanWrite;
  detailEnEl.disabled = isInactive || !glossaryCanWrite;
  detailStrictRequiredEl.checked = entry.validation_type === "strict_required";
  detailStrictRequiredEl.disabled = isInactive || !glossaryCanWrite;
  renderClassification(entry);
  detailBadgeEl.textContent = isInactive ? "inactive" : "active";
  detailBadgeEl.className = `job-badge ${isInactive ? "" : "job-badge--form"}`;
  detailMetaEl.textContent = isInactive
    ? "這筆詞彙已停用，只保留作為歷史紀錄"
    : "這筆詞彙屬於目前選取的部門詞彙庫";
  setWriteControlState(saveGlossaryBtn, { hidden: isInactive, disabled: isInactive });
  setWriteControlState(deleteGlossaryBtn, { hidden: isInactive, disabled: isInactive });
  overrideGlossaryBtn.hidden = true;
  saveGlossaryBtn.textContent = "儲存修改";
  syncGlossaryActionState();
}


async function upsertSelectedGlossaryEntry(cn, en, strictRequired, entryId = null) {
  const baseUrl = selectedLibraryEntryBaseUrl();
  if (!baseUrl) {
    throw new Error("請先選擇部門詞彙庫");
  }
  const url = entryId ? `${baseUrl}/${entryId}` : baseUrl;
  const res = await fetch(url, {
    method: entryId ? "PATCH" : "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cn, en, strict_required: strictRequired }),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok || payload.ok === false) {
    throw new Error(payload.error || "儲存 glossary 失敗");
  }
  applyGlossaryPayload(payload);
  return payload.entry || null;
}

function applyGlossaryPayload(payload) {
  glossaryState.systemGlossary = Array.isArray(payload.entries)
    ? payload.entries.map((entry) => ({
        id: entry.id,
        entry_id: entry.id,
        cn: entry.cn,
        en: entry.en,
        status: entry.status || "active",
        validation_type: entry.validation_type || "strict_required",
        classification_source: entry.classification_source || "legacy",
        classification_status: entry.classification_status || "not_classified",
        suggested_validation_type: entry.suggested_validation_type || null,
        classification_reason: entry.classification_reason || null,
        classifier_model: entry.classifier_model || null,
        classified_at: entry.classified_at || null,
      }))
    : Array.isArray(payload.system_glossary)
      ? payload.system_glossary
      : [];
  glossaryState.userGlossary = [];
  rebuildEffectiveGlossary();
  glossaryState.libraries = Array.isArray(payload.libraries) ? payload.libraries : glossaryState.libraries;
  if (payload.selected_library?.id) {
    glossaryState.selectedLibraryId = payload.selected_library.id;
    glossaryState.selectedLibrarySnapshot = { ...payload.selected_library };
    glossaryState.libraryMode = "edit";
  }
}


async function loadGlossaryLibrary(libraryId = glossaryState.selectedLibraryId) {
  setGlossaryStatus("載入中...");
  try {
    const params = new URLSearchParams();
    if (libraryId) params.set("library_id", String(libraryId));
    if (glossaryState.includeInactiveEntries) params.set("include_inactive", "1");
    const query = params.toString();
    const res = await fetch(`/api/glossary/library${query ? `?${query}` : ""}`);
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) {
      throw new Error(payload.error || "載入 glossary 失敗");
    }
    applyGlossaryPayload(payload);
    const entryStillVisible = glossaryState.effectiveGlossary.some((entry) => Number(entry.entry_id || entry.id) === Number(glossaryState.selectedEntryId));
    if (!entryStillVisible) {
      glossaryState.selectedEntryId = null;
      glossaryState.selectedCn = null;
      glossaryState.mode = "new";
    }
    renderLibraryList();
    renderLibraryPanel();
    renderSummary();
    renderGlossaryList();
    renderDetailPanel();
    renderSystemImportPreview();
    const library = getSelectedLibrary();
    setGlossaryStatus(`已載入 ${library?.name || "目前詞彙庫"} ${glossaryState.effectiveGlossary.length} 筆詞彙`);
  } catch (error) {
    setGlossaryStatus(error.message || "載入 glossary 失敗", true);
  }
}


function startNewGlossaryEntry(options = {}) {
  const shouldFocus = options.focus !== false;
  if (!requireGlossaryWrite()) return;
  glossaryState.selectedCn = null;
  glossaryState.selectedEntryId = null;
  glossaryState.mode = "new";
  renderGlossaryList();
  renderDetailPanel();
  if (shouldFocus) detailCnEl?.focus();
}

function startOverrideEntry() {
  startNewGlossaryEntry();
}


async function saveCurrentGlossary() {
  if (!requireGlossaryWrite()) return;
  const cn = normalizeText(detailCnEl?.value);
  const en = normalizeText(detailEnEl?.value);
  const strictRequired = Boolean(detailStrictRequiredEl?.checked);
  if (!cn || !en) {
    setGlossaryStatus("請輸入完整的中文與英文詞彙", true);
    return;
  }
  const originalButtonText = saveGlossaryBtn?.textContent || "儲存";
  if (saveGlossaryBtn) {
    saveGlossaryBtn.disabled = true;
    saveGlossaryBtn.textContent = "儲存中...";
  }

  try {
    const selectedEntry = getSelectedEntry();
    const entryId = glossaryState.mode === "edit" ? (selectedEntry?.entry_id || selectedEntry?.id || null) : null;
    const entry = await upsertSelectedGlossaryEntry(cn, en, strictRequired, entryId);
    glossaryState.selectedEntryId = entry?.id || glossaryState.selectedEntryId;
    glossaryState.selectedCn = cn;
    glossaryState.mode = "edit";
    renderSummary();
    renderLibraryList();
    renderLibraryPanel();
    renderGlossaryList();
    renderDetailPanel();
    setGlossaryStatus(`已儲存詞彙「${cn}」`);
    if (saveGlossaryBtn) {
      saveGlossaryBtn.textContent = "已儲存";
      window.setTimeout(() => {
        if (saveGlossaryBtn.textContent === "已儲存") {
          renderDetailPanel();
        }
      }, 1200);
    }
  } catch (error) {
    setGlossaryStatus(error.message || "儲存 glossary 失敗", true);
    if (saveGlossaryBtn) {
      saveGlossaryBtn.textContent = originalButtonText;
      syncGlossaryActionState();
    }
  }
}


async function deleteCurrentGlossary() {
  if (!requireGlossaryWrite()) return;
  const entry = getSelectedEntry();
  const baseUrl = selectedLibraryEntryBaseUrl();
  const entryId = entry?.entry_id || entry?.id;
  if (!entry || !entryId || !baseUrl || entry.status === "disabled") return;
  if (!window.confirm(`確定停用「${entry.cn}」？`)) {
    return;
  }
  try {
    const res = await fetch(`${baseUrl}/${entryId}/disable`, { method: "POST" });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) {
      throw new Error(payload.error || "停用 glossary 失敗");
    }
    applyGlossaryPayload(payload);
    glossaryState.mode = "new";
    glossaryState.selectedCn = null;
    glossaryState.selectedEntryId = null;
    renderSummary();
    renderLibraryList();
    renderLibraryPanel();
    renderGlossaryList();
    renderDetailPanel();
    setGlossaryStatus(`已停用詞彙「${entry.cn}」`);
  } catch (error) {
    setGlossaryStatus(error.message || "停用 glossary 失敗", true);
  }
}
function setClassificationPreviewStatus(message, isError = false) {
  if (!classificationPreviewStatusEl) return;
  classificationPreviewStatusEl.textContent = message || "";
  classificationPreviewStatusEl.classList.toggle("glossary-status--error", Boolean(isError));
}
function renderVariantSuggestions(item, disabled) {
  const suggestions = Array.isArray(item.suggested_variants) ? item.suggested_variants : [];
  if (!suggestions.length) return "無";
  const approved = new Set((item.approved_variants || []).map((value) => normalizeText(value).toLowerCase()));
  return suggestions.map((raw) => {
    const term = normalizeText(typeof raw === "string" ? raw : raw?.term);
    const kind = raw?.kind === "derivation" ? "同詞根衍生" : "詞形";
    const checked = approved.has(term.toLowerCase()) ? " checked" : "";
    const isDisabled = disabled ? " disabled" : "";
    return `<label><input type="checkbox" data-approve-variant data-classification-item="${escapeHtml(item.id)}" data-variant-value="${escapeHtml(term)}"${checked}${isDisabled}> ${escapeHtml(term)} <small>(${kind})</small></label>`;
  }).join("<br>");
}

function renderClassificationPreview(preview) {
  if (!preview || !classificationPreviewPanelEl || !classificationPreviewRowsEl) return;
  glossaryState.classificationPreview = preview;
  classificationPreviewPanelEl.hidden = false;
  const counts = preview.counts || {};
  if (classificationPreviewSummaryEl) classificationPreviewSummaryEl.textContent = `進度 ${preview.completed_count}/${preview.total_count}｜人工/既有 ${counts.manual_strict || 0}｜AI lexical ${counts.ai_lexical || 0}｜reference-only ${counts.ai_reference_only || 0}｜fallback ${counts.fallback || 0}｜無效 ${counts.invalid || 0}｜重複 ${counts.duplicate || 0}`;
  const filter = classificationPreviewFilterEl?.value || "all"; const displayStatus = (item) => preview.status === "discarded" ? "discarded" : (item.status || ""); const rows = (preview.items || []).filter((item) => filter === "all" || displayStatus(item) === filter); classificationPreviewRowsEl.innerHTML = rows.length ? `<div class="glossary-import-table-wrap"><table class="glossary-import-table glossary-import-table--preview"><thead><tr><th>列</th><th>來源詞</th><th>指定譯詞</th><th>狀態</th><th>分類</th><th>AI 變體建議</th><th>覆寫</th></tr></thead><tbody>${rows.map((item) => `<tr><td>${item.row_number}</td><td>${escapeHtml(item.source_term || "")}</td><td>${escapeHtml(item.target_term || "")}</td><td>${escapeHtml(displayStatus(item))}</td><td>${escapeHtml(item.validation_type || item.suggested_validation_type || "待分類")}</td><td>${renderVariantSuggestions(item, preview.status === "discarded" || ["invalid", "duplicate"].includes(item.status))}</td><td><select data-classification-item="${escapeHtml(item.id)}" data-strict-required="${item.strict_required ? "true" : "false"}" ${preview.status === "discarded" || ["invalid", "duplicate"].includes(item.status) ? "disabled" : ""}><option value="">不覆寫</option><option value="lexical_required">lexical_required</option><option value="reference_only">reference_only</option><option value="strict_required">strict_required</option></select></td></tr>`).join("")}</tbody></table></div>` : "<p>沒有符合條件的項目。</p>";
  if (applyClassificationPreviewBtn) applyClassificationPreviewBtn.disabled = preview.status !== "completed" || !glossaryCanWrite;
  if (discardClassificationPreviewBtn) discardClassificationPreviewBtn.disabled = !["queued", "running", "completed"].includes(preview.status) || !glossaryCanWrite;
}
async function pollClassificationPreview(previewId) {
  const pollToken = glossaryState.classificationPreviewPollToken;
  const res = await fetch(`/api/glossary/classification-previews/${encodeURIComponent(previewId)}?t=${Date.now()}`, { cache: "no-store" });
  const payload = await res.json().catch(() => ({}));
  if (pollToken !== glossaryState.classificationPreviewPollToken) return;
  if (!res.ok || payload.ok === false) throw new Error(payload.error || "讀取分類預覽失敗");
  renderClassificationPreview(payload.preview);
  const status = payload.preview.status;
  if (!["completed", "failed", "applied", "discarded"].includes(status)) {
    setClassificationPreviewStatus(`分類處理中：${payload.preview.completed_count}/${payload.preview.total_count}`);
    window.setTimeout(() => pollClassificationPreview(previewId).catch((error) => setClassificationPreviewStatus(error.message, true)), 1500);
  } else setClassificationPreviewStatus(status === "completed" ? "分類完成，可檢查後套用。" : `分類預覽狀態：${status}`);
}
async function createClassificationPreview() {
  if (!requireGlossaryWrite(setClassificationPreviewStatus)) return;
  const file = classificationPreviewFileEl?.files?.[0];
  if (!file) return setClassificationPreviewStatus("請先選擇 .xlsx 或 .json 詞彙檔案。", true);
  glossaryState.classificationPreviewPollToken += 1;
  const formData = new FormData(); formData.append("file", file);
  setClassificationPreviewStatus(`正在建立 ${file.name} 的分類預覽...`);
  try {
    const res = await fetch(`/api/glossary/libraries/${getSelectedLibrary()?.id}/classification-preview`, { method: "POST", body: formData });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) throw new Error(payload.error || "建立分類預覽失敗");
    renderClassificationPreview(payload.preview); await pollClassificationPreview(payload.preview.id);
  } catch (error) { setClassificationPreviewStatus(error.message || "建立分類預覽失敗", true); }
}


async function previewSystemGlossaryImport() {
  const file = systemGlossaryFileEl?.files?.[0];
  if (!file) {
    setSystemImportStatus("請先選擇 .xlsx 檔案", true);
    return;
  }
  const formData = new FormData();
  formData.append("file", file);
  setSystemImportStatus(`正在解析 ${file.name} ...`);
  try {
    const res = await fetch(`/api/glossary/system-import-preview${selectedLibraryQuery()}`, {
      method: "POST",
      body: formData,
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) {
      throw new Error(payload.error || "預覽匯入失敗");
    }
    glossaryState.pendingSystemImport = payload;
    resetImportPreviewLimits();
    renderSystemImportPreview();
    if ((payload.duplicates || []).length || (payload.invalid_rows || []).length) {
      setSystemImportStatus(`已解析 ${file.name}，請先排除詞彙表重複詞彙列與無效列，排除後再重新上傳`, true);
    } else {
      setSystemImportStatus(`已解析 ${file.name}，可套用到目前詞彙庫`);
    }
  } catch (error) {
    glossaryState.pendingSystemImport = null;
    resetImportPreviewLimits();
    renderSystemImportPreview();
    setSystemImportStatus(error.message || "預覽匯入失敗", true);
  }
}

async function applySystemGlossaryImport() {
  if (!requireGlossaryWrite(setSystemImportStatus)) return;
  const payload = glossaryState.pendingSystemImport;
  if (!payload || !Array.isArray(payload.items) || !payload.items.length) {
    setSystemImportStatus("沒有可匯入的詞彙", true);
    return;
  }
  if ((payload.duplicates || []).length || (payload.invalid_rows || []).length) {
    setSystemImportStatus("請先排除重複詞彙列與無效列，才能套用到目前詞彙庫", true);
    return;
  }
  setSystemImportStatus("正在合併目前詞彙庫...");
  try {
    const res = await fetch("/api/glossary/system-import-apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        library_id: getSelectedLibrary()?.id || null,
        items: payload.items,
        duplicates: payload.duplicates || [],
        invalid_rows: payload.invalid_rows || [],
      }),
    });
    const applied = await res.json().catch(() => ({}));
    if (!res.ok || applied.ok === false) {
      throw new Error(applied.error || "詞彙匯入失敗");
    }
    applyGlossaryPayload(applied);
    renderLibraryList();
    renderLibraryPanel();
    glossaryState.pendingSystemImport = null;
    resetImportPreviewLimits();
    renderSummary();
    renderGlossaryList();
    renderDetailPanel();
    renderSystemImportPreview();
    setSystemImportStatus("已完成目前詞彙庫合併");
    setGlossaryStatus(`已更新目前詞彙庫，現在共有 ${glossaryState.systemGlossary.length} 筆 active 詞彙`);
  } catch (error) {
    setSystemImportStatus(error.message || "詞彙匯入失敗", true);
  }
}

function exportSystemGlossary() {
  window.location.href = `/api/glossary/system-export${selectedLibraryQuery()}`;
}

function exportGlossaryJson() {
  window.location.href = `/api/glossary/export-json${selectedLibraryQuery()}`;
}

glossarySearchEl?.addEventListener("input", renderGlossaryList);
glossaryFilterEl?.addEventListener("change", renderGlossaryList);
includeInactiveEntriesEl?.addEventListener("change", () => {
  glossaryState.includeInactiveEntries = Boolean(includeInactiveEntriesEl.checked);
  loadGlossaryLibrary();
});
glossaryRefreshBtn?.addEventListener("click", loadGlossaryLibrary);
glossaryNewBtn?.addEventListener("click", startNewGlossaryEntry);
exportSystemGlossaryBtn?.addEventListener("click", () => {
  exportSystemGlossary();
  closeGlossaryExportMenu();
});
exportGlossaryJsonBtn?.addEventListener("click", () => {
  exportGlossaryJson();
  closeGlossaryExportMenu();
});
function closeGlossaryExportMenu() {
  if (!glossaryExportMenu || !glossaryExportMenuBtn) return;
  glossaryExportMenu.hidden = true;
  glossaryExportMenuBtn.setAttribute("aria-expanded", "false");
}
glossaryExportMenuBtn?.addEventListener("click", (event) => {
  event.stopPropagation();
  const isOpen = !glossaryExportMenu.hidden;
  glossaryExportMenu.hidden = isOpen;
  glossaryExportMenuBtn.setAttribute("aria-expanded", String(!isOpen));
});
document.addEventListener("click", (event) => {
  if (!glossaryExportMenu?.hidden && !glossaryExportMenu.contains(event.target) && event.target !== glossaryExportMenuBtn) {
    closeGlossaryExportMenu();
  }
});
saveGlossaryBtn?.addEventListener("click", saveCurrentGlossary);
deleteGlossaryBtn?.addEventListener("click", deleteCurrentGlossary);
overrideGlossaryBtn?.addEventListener("click", startOverrideEntry);
libraryNewBtn?.addEventListener("click", startNewLibrary);
libraryListEl?.addEventListener("change", () => selectLibrary(libraryListEl.value));
saveLibraryBtn?.addEventListener("click", saveCurrentLibrary);
activateLibraryBtn?.addEventListener("click", activateCurrentLibrary);
disableLibraryBtn?.addEventListener("click", disableCurrentLibrary);
createClassificationPreviewBtn?.addEventListener("click", createClassificationPreview);
classificationPreviewFilterEl?.addEventListener("change", () => renderClassificationPreview(glossaryState.classificationPreview));
classificationPreviewRowsEl?.addEventListener("change", async (event) => {
  const control = event.target.closest("select[data-classification-item], input[data-approve-variant]");
  if (!control || !glossaryState.classificationPreview) return;
  const preview = glossaryState.classificationPreview;
  const item = (preview.items || []).find((candidate) => String(candidate.id) === String(control.dataset.classificationItem));
  const isVariantApproval = control.matches("input[data-approve-variant]");
  const nextValidation = isVariantApproval ? (item?.reviewed_validation_type || item?.validation_type || "") : control.value;
  if (!nextValidation) return;
  const currentValue = item?.reviewed_validation_type || item?.validation_type || "";
  const downgradingStrict = item?.strict_required && nextValidation !== "strict_required";
  if (downgradingStrict && !window.confirm("此詞彙原本標記為 strict_required，確定要降級為非 strict 嗎？")) {
    if (!isVariantApproval) control.value = currentValue;
    else control.checked = !control.checked;
    return;
  }
  const body = { validation_type: nextValidation, confirm_strict_downgrade: Boolean(downgradingStrict) };
  if (isVariantApproval) body.approved_variants = Array.from(classificationPreviewRowsEl.querySelectorAll("input[data-approve-variant][data-classification-item=\"" + control.dataset.classificationItem + "\"]:checked")).map((input) => input.dataset.variantValue);
  try {
    const res = await fetch("/api/glossary/classification-previews/" + encodeURIComponent(preview.id) + "/items/" + encodeURIComponent(control.dataset.classificationItem), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) throw new Error(payload.error || "儲存分類覆寫失敗");
    await pollClassificationPreview(preview.id);
  } catch (error) { setClassificationPreviewStatus(error.message || "儲存分類覆寫失敗", true); }
});
applyClassificationPreviewBtn?.addEventListener("click", async () => {
  const preview = glossaryState.classificationPreview;
  if (!preview) return;
  try {
    const res = await fetch("/api/glossary/classification-previews/" + encodeURIComponent(preview.id) + "/apply", { method: "POST" });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) throw new Error(payload.error || "套用分類預覽失敗");
    setClassificationPreviewStatus("已套用 " + payload.applied + " 筆詞彙。");
    await loadGlossaryLibrary();
  } catch (error) { setClassificationPreviewStatus(error.message || "套用分類預覽失敗", true); }
});
discardClassificationPreviewBtn?.addEventListener("click", async () => {
  const preview = glossaryState.classificationPreview;
  if (!preview || !window.confirm("確定捨棄這份分類預覽？捨棄後必須重新上傳檔案。")) return;
  try {
    const res = await fetch("/api/glossary/classification-previews/" + encodeURIComponent(preview.id) + "/discard", { method: "POST" });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok || payload.ok === false) throw new Error(payload.error || "捨棄分類預覽失敗");
    glossaryState.classificationPreview = null;
    glossaryState.classificationPreviewPollToken += 1;
    if (classificationPreviewPanelEl) classificationPreviewPanelEl.hidden = true;
    if (classificationPreviewRowsEl) classificationPreviewRowsEl.innerHTML = "";
    if (classificationPreviewSummaryEl) classificationPreviewSummaryEl.textContent = "";
    setClassificationPreviewStatus("已捨棄分類預覽。");
  } catch (error) { setClassificationPreviewStatus(error.message || "捨棄分類預覽失敗", true); }
});
previewSystemGlossaryBtn?.addEventListener("click", previewSystemGlossaryImport);
applySystemGlossaryBtn?.addEventListener("click", applySystemGlossaryImport);
detailCnEl?.addEventListener("input", syncGlossaryActionState);
detailEnEl?.addEventListener("input", syncGlossaryActionState);
detailStrictRequiredEl?.addEventListener("change", syncGlossaryActionState);
glossaryTabEls.forEach((tab) => {
  tab.addEventListener("click", () => activateGlossaryTab(tab.dataset.glossaryTab));
});

activateGlossaryTab("entries");
startNewGlossaryEntry({ focus: false });
loadGlossaryLibrary();
