const $ = (id) => document.getElementById(id);
const state = {
  runs: [],
  currentId: null,
  run: null,
  transcript: null,
  minutes: null,
  dirty: false,
  poll: null,
  file: null,
};

const ACTIVE = new Set(["VALIDATING", "TRANSCRIBING", "SUMMARIZING"]);

// ---------------------------------------------------------------------------
// Auth — VILMA_TOKEN via sessionStorage + prompt
// ---------------------------------------------------------------------------
function getToken() {
  return sessionStorage.getItem("VILMA_TOKEN") || "";
}

function ensureToken() {
  if (getToken()) return true;
  // Probe: if server requires auth, 401 will trigger prompt on first api() call.
  // Also allow manual entry: if user previously dismissed, don't loop.
  return true;
}

function promptToken() {
  const input = window.prompt("This Vilma instance requires a token. Paste your VILMA_TOKEN:");
  if (input && input.trim()) {
    sessionStorage.setItem("VILMA_TOKEN", input.trim());
    return true;
  }
  return false;
}

// ---------------------------------------------------------------------------
// i18n helpers — STRINGS/t() come from i18n.js (loaded before this file).
// Fallback if i18n.js not loaded (e.g. direct test).
// ---------------------------------------------------------------------------
/* global STRINGS, t, _lang */
function _t(key, params) {
  if (typeof t === "function") return t(key, params);
  if (params) {
    let s = key;
    for (const [k, v] of Object.entries(params)) s = s.replaceAll(`{${k}}`, String(v));
    return s;
  }
  return key;
}

function statusLabel(status) {
  const key = `status.${status}`;
  const translated = _t(key);
  // If t() returned the key itself (missing), fall back to raw status
  if (translated === key) return status;
  return translated;
}

function errorMessage(body) {
  if (typeof body === "string" && body) return body;
  if (Array.isArray(body?.detail)) {
    return body.detail.map((item) => item.msg || _t("error.validation")).join("; ");
  }
  // New format: detail is {code, message}
  if (body?.detail && typeof body.detail === "object" && body.detail.code) {
    const codeKey = `error.${body.detail.code}`;
    const translated = _t(codeKey);
    if (translated !== codeKey) return translated;
    return body.detail.message || body.detail.code || _t("error.generic");
  }
  return body?.detail || body?.message || _t("error.generic");
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (options.body) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    if (promptToken()) {
      // Retry once with new token
      headers["Authorization"] = `Bearer ${getToken()}`;
      const retry = await fetch(path, { ...options, headers });
      const rType = retry.headers.get("content-type") || "";
      const rBody = rType.includes("json") ? await retry.json() : await retry.text();
      if (!retry.ok) throw new Error(errorMessage(rBody));
      return rBody;
    }
    throw new Error(_t("error.unauthorized"));
  }
  const type = response.headers.get("content-type") || "";
  const body = type.includes("json") ? await response.json() : await response.text();
  if (!response.ok) throw new Error(errorMessage(body));
  return body;
}

function fmtDate(value) {
  if (!value) return "\u2014";
  const date = new Date(value);
  const locale = (typeof _lang !== "undefined" ? _lang : "en") === "it" ? "it-IT" : "en-GB";
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
}

function fmtDuration(seconds) {
  if (seconds === null || seconds === undefined) return _t("common.duration_unknown");
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  return hours ? `${hours}h ${String(minutes).padStart(2, "0")}m` : `${minutes}m`;
}

function fmtTime(seconds) {
  const total = Math.max(0, Math.floor(seconds || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return hours
    ? `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`
    : `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function toast(message) {
  const element = $("toast");
  element.textContent = message;
  element.hidden = false;
  window.clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => { element.hidden = true; }, 4200);
}

function statusClass(run) {
  if (run.status === "FAILED") return "fail";
  if (run.status === "EXPIRED") return "expired";
  if (ACTIVE.has(String(run.status)) || run.summary_status === "SUMMARIZING") return "live";
  if (run.status === "REVIEW_READY" || run.status === "COMPLETED") return "ready";
  return "";
}

// ---------------------------------------------------------------------------
// Runs: render + filter + delete
// ---------------------------------------------------------------------------
let _filterQuery = "";

function filteredRuns() {
  if (!_filterQuery) return state.runs;
  const q = _filterQuery.toLowerCase();
  return state.runs.filter((r) => {
    const hay = `${r.title || ""} ${r.original_filename || ""} ${r.id || ""}`.toLowerCase();
    return hay.includes(q);
  });
}

function filterRuns(query) {
  _filterQuery = (query || "").trim();
  renderRuns();
}

async function deleteRun(id) {
  if (!window.confirm(_t("runs.delete.confirm"))) return;
  try {
    await api(`/api/runs/${id}`, { method: "DELETE" });
    state.runs = state.runs.filter((r) => r.id !== id);
    if (state.currentId === id) {
      state.currentId = null;
      state.run = null;
      state.transcript = null;
      state.minutes = null;
      $("run-view").hidden = true;
      $("empty-state").hidden = false;
      window.clearTimeout(state.poll);
    }
    renderRuns();
    toast(_t("runs.delete.done"));
  } catch (error) {
    toast(error.message || _t("runs.delete.fail"));
  }
}

function renderRuns() {
  const container = $("runs");
  container.replaceChildren();
  const list = filteredRuns();
  if (!state.runs.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = _t("runs.empty");
    container.append(empty);
    return;
  }
  if (!list.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = _t("runs.no_match");
    container.append(empty);
    return;
  }
  for (const run of list) {
    const row = document.createElement("div");
    row.className = `run-row${run.id === state.currentId ? " active-row" : ""}`;

    const button = document.createElement("button");
    button.type = "button";
    button.className = `run-item${run.id === state.currentId ? " active" : ""}`;
    button.addEventListener("click", () => selectRun(run.id));
    const dot = document.createElement("span");
    dot.className = `run-dot ${statusClass(run)}`;
    const text = document.createElement("span");
    const name = document.createElement("strong");
    name.textContent = run.title || run.original_filename || run.id;
    const detail = document.createElement("small");
    detail.textContent = `${statusLabel(run.status)} \u00b7 ${fmtDate(run.created_at)}`;
    text.append(name, detail);
    const badge = document.createElement("small");
    badge.textContent = run.is_demo ? "demo" : "";
    button.append(dot, text, badge);

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "delete-btn";
    delBtn.setAttribute("aria-label", "Delete run");
    delBtn.textContent = "\u00d7";
    delBtn.title = "Delete";
    delBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      deleteRun(run.id);
    });

    row.append(button, delBtn);
    container.append(row);
  }
}

async function loadRuns() {
  const data = await api("/api/runs");
  state.runs = data.runs;
  renderRuns();
}

async function loadStatus() {
  try {
    const data = await api("/api/status");
    renderStatus([
      {
        name: "Budget",
        ok: data.budget.remaining_usd > 0,
        detail: `${data.budget.used_usd.toFixed(2)} / ${data.budget.limit_usd.toFixed(2)} USD`,
      },
      {
        name: "Retention",
        ok: true,
        detail: `${data.retention_days} days \u00b7 ${data.s3_encryption}`,
      },
      {
        name: "Temporal",
        ok: data.temporal.state === "running",
        detail: `${data.temporal.state} \u00b7 ${data.temporal.task_queue}`,
      },
    ]);
  } catch (error) {
    renderStatus([{ name: "Status", ok: false, detail: error.message }]);
  }
}

function renderStatus(checks) {
  const strip = $("global-status");
  strip.replaceChildren();
  for (const check of checks) {
    const pill = document.createElement("span");
    pill.className = `pill ${check.ok ? "ok" : "bad"}`;
    pill.textContent = check.name;
    pill.title = check.detail || "";
    strip.append(pill);
  }
}

async function loadPreflight(force = false) {
  renderStatus([{ name: "Preflight", ok: true, detail: "checking\u2026" }]);
  try {
    const data = await api(`/api/preflight${force ? "?force=true" : ""}`);
    renderStatus(data.checks);
    const failures = data.checks.filter((item) => !item.ok);
    if (failures.length) {
      toast(failures.map((item) => `${item.name}: ${item.detail}`).join(" \u00b7 "));
    }
  } catch (error) {
    renderStatus([{ name: "Preflight", ok: false, detail: error.message }]);
  }
}

async function selectRun(id) {
  window.clearTimeout(state.poll);
  state.currentId = id;
  try {
    const data = await api(`/api/runs/${id}`);
    state.run = data.run;
    state.transcript = null;
    state.minutes = null;
    state.dirty = false;
    $("empty-state").hidden = true;
    $("run-view").hidden = false;
    renderRun();
    renderRuns();
    if (state.run.status === "REVIEW_READY" || state.run.status === "COMPLETED") {
      await loadTranscript(id);
    }
    if (state.run.summary_status === "COMPLETED") {
      await loadMinutes(id);
    }
    schedulePoll();
  } catch (error) {
    toast(error.message);
  }
}

function renderRun() {
  const run = state.run;
  if (!run) return;
  $("run-status").textContent = `${statusLabel(run.status)}${
    run.summary_status === "SUMMARIZING" ? _t("status.summarizing_suffix") : ""
  }`;
  $("run-title").textContent = run.title || run.original_filename || run.id;
  $("run-meta").textContent = [
    run.duration_seconds ? fmtDuration(run.duration_seconds) : _t("common.duration_unknown"),
    _t("common.created", { date: fmtDate(run.created_at) }),
    _t("common.expires", { date: fmtDate(run.expires_at) }),
    run.is_demo ? _t("common.demo") : null,
  ].filter(Boolean).join(" \u00b7 ");

  const alert = $("run-alert");
  alert.replaceChildren();
  alert.className = "alert";
  const message = run.error || run.summary_error;
  if (message) {
    alert.hidden = false;
    alert.textContent = message;
    if (run.status === "FAILED" && !state.transcript) {
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "ghost";
      retry.textContent = _t("status.retranscribe");
      retry.style.marginLeft = "10px";
      retry.addEventListener("click", async () => {
        retry.disabled = true;
        try {
          await api(`/api/runs/${run.id}/transcribe`, { method: "POST" });
          await refreshCurrent();
        } catch (error) {
          toast(error.message);
        } finally {
          retry.disabled = false;
        }
      });
      alert.append(retry);
    }
  } else if (ACTIVE.has(run.status)) {
    alert.hidden = false;
    alert.className = "alert warn";
    alert.textContent = run.status === "VALIDATING"
      ? _t("status.validating_msg")
      : _t("status.transcribing_msg");
  } else if (run.status === "UPLOADING") {
    alert.hidden = false;
    alert.className = "alert warn";
    alert.textContent = _t("status.upload_incomplete");
  } else if (run.status === "EXPIRED") {
    alert.hidden = false;
    alert.className = "alert warn";
    alert.textContent = _t("status.expired_msg");
  } else {
    alert.hidden = true;
    alert.className = "alert";
  }

  const progress = $("run-progress");
  if (ACTIVE.has(run.status)) {
    progress.hidden = false;
    progress.removeAttribute("value");
  } else {
    progress.hidden = true;
    progress.value = 0;
  }

  const transcriptStage = $("transcript-stage");
  transcriptStage.hidden = !state.transcript;
  const minutesStage = $("minutes-stage");
  minutesStage.hidden = !state.minutes;

  if (run.summary_status === "SUMMARIZING") {
    $("summary-status").textContent = _t("status.summary_running");
  } else if (run.summary_status === "FAILED") {
    $("summary-status").textContent = _t("status.summary_failed");
  } else if (run.summary_status === "COMPLETED") {
    $("summary-status").textContent = run.summary_stale
      ? _t("status.summary_stale")
      : _t("status.summary_ok");
  } else {
    $("summary-status").textContent = "";
  }
}

async function loadTranscript(id) {
  try {
    state.transcript = await api(`/api/runs/${id}/transcript`);
  } catch (error) {
    if (String(error.message).includes("non ancora") || String(error.message).toLowerCase().includes("not yet")) return;
    throw error;
  }
  renderTranscript();
  $("transcript-stage").hidden = false;
}

function renderTranscript() {
  const data = state.transcript;
  if (!data) return;

  // Media: handle video vs audio-only
  const isAudio = data.run && data.run.content_type && String(data.run.content_type).startsWith("audio/");
  const videoEl = $("player");
  const audioEl = $("audio-player");
  if (data.media_url) {
    if (isAudio && audioEl) {
      audioEl.src = data.media_url;
      audioEl.hidden = false;
      videoEl.hidden = true;
      videoEl.removeAttribute("src");
    } else {
      videoEl.src = data.media_url;
      videoEl.hidden = false;
      if (audioEl) { audioEl.hidden = true; audioEl.removeAttribute("src"); }
    }
  } else {
    videoEl.removeAttribute("src");
    videoEl.hidden = true;
    if (audioEl) { audioEl.removeAttribute("src"); audioEl.hidden = true; }
  }

  $("review-badge").textContent = _t("minutes.revision", { n: data.review_number });

  // Download chips — 4 formats
  const runId = data.run.id;
  const dlJson = $("dl-transcript-json");
  const dlTxt = $("dl-transcript-txt");
  const dlSrt = $("dl-transcript-srt");
  const dlVtt = $("dl-transcript-vtt");
  if (dlJson) dlJson.href = `/api/runs/${runId}/transcript.json`;
  if (dlTxt) dlTxt.href = `/api/runs/${runId}/transcript.txt`;
  if (dlSrt) dlSrt.href = `/api/runs/${runId}/transcript.srt`;
  if (dlVtt) dlVtt.href = `/api/runs/${runId}/transcript.vtt`;

  const speakers = data.speakers || [];
  const attributions = data.attributions || {};
  const names = attributions.speakers || {};
  const map = $("speaker-map");
  map.replaceChildren();
  for (const speaker of speakers) {
    const row = document.createElement("div");
    row.className = "speaker-row";
    const code = document.createElement("code");
    code.textContent = speaker;
    const input = document.createElement("input");
    input.type = "text";
    input.maxLength = 40;
    input.placeholder = _t("transcript.speaker_placeholder");
    input.value = names[speaker] || "";
    input.dataset.speaker = speaker;
    input.addEventListener("input", markDirty);
    row.append(code, input);
    map.append(row);
  }

  const container = $("segments");
  container.replaceChildren();
  for (const segment of data.segments || []) {
    const row = document.createElement("div");
    row.className = "segment";
    row.id = `seg-${segment.id}`;

    const time = document.createElement("button");
    time.type = "button";
    time.className = "time";
    time.textContent = fmtTime(segment.start);
    time.title = _t("transcript.goto", { time: fmtTime(segment.start) });
    time.addEventListener("click", () => seek(segment));

    const select = document.createElement("select");
    select.dataset.segment = segment.id;
    for (const speaker of speakers) {
      const option = document.createElement("option");
      option.value = speaker;
      option.textContent = names[speaker] ? `${names[speaker]} (${speaker})` : speaker;
      select.append(option);
    }
    select.value = segment.speaker_id;
    select.addEventListener("change", markDirty);

    const text = document.createElement("p");
    text.textContent = segment.text;

    row.append(time, select, text);
    container.append(row);
  }
  $("segment-count").textContent = _t("transcript.segments_count", { count: (data.segments || []).length, speakers: speakers.length });
  setDirty(state.dirty);
}

function markDirty() {
  setDirty(true);
}

function setDirty(value) {
  state.dirty = value;
  const save = $("save-review");
  save.disabled = !value;
  const summarize = $("summarize");
  summarize.disabled = value || !state.transcript;
  $("review-hint").textContent = value
    ? _t("transcript.hint_dirty")
    : _t("transcript.hint");
}

async function saveReview() {
  if (!state.transcript || !state.transcript.run) return;
  const speakers = {};
  document.querySelectorAll("#speaker-map input[data-speaker]").forEach((input) => {
    const value = input.value.trim();
    if (value) speakers[input.dataset.speaker] = value;
  });
  const corrections = {};
  document.querySelectorAll("#segments select[data-segment]").forEach((select) => {
    corrections[select.dataset.segment] = select.value;
  });
  try {
    const data = await api(`/api/runs/${state.currentId}/attributions`, {
      method: "PUT",
      body: JSON.stringify({
        expected_revision: state.transcript.review_number,
        speakers,
        corrections,
      }),
    });
    state.transcript = data;
    state.dirty = false;
    renderTranscript();
    await loadRuns();
    if (state.run?.summary_status === "COMPLETED") {
      await loadMinutes(state.currentId);
    }
    toast(_t("transcript.saved"));
  } catch (error) {
    toast(error.message);
  }
}

async function summarize() {
  if (!state.transcript) return;
  if (state.dirty) {
    toast(_t("transcript.save_before"));
    return;
  }
  const button = $("summarize");
  button.disabled = true;
  try {
    await api(`/api/runs/${state.currentId}/summarize`, {
      method: "POST",
      body: JSON.stringify({ expected_revision: state.transcript.review_number }),
    });
    $("summary-status").textContent = _t("status.summary_started");
    await refreshCurrent();
  } catch (error) {
    toast(error.message);
    button.disabled = false;
  }
}

async function loadMinutes(id) {
  try {
    state.minutes = await api(`/api/runs/${id}/minutes`);
  } catch (error) {
    if (String(error.message).includes("non ancora") || String(error.message).toLowerCase().includes("not yet")) return;
    throw error;
  }
  renderMinutes();
  $("minutes-stage").hidden = false;
}

function renderMinutes() {
  const data = state.minutes;
  if (!data) return;
  const minutes = data.minutes;
  $("download-md").href = `/api/runs/${data.run.id}/minutes.md`;
  $("download-json").href = `/api/runs/${data.run.id}/minutes`;
  const stale = $("stale-banner");
  stale.hidden = !data.stale;
  stale.className = "alert warn";
  if (data.stale) {
    stale.textContent = _t("status.stale_banner");
  }

  const body = $("minutes-body");
  body.replaceChildren();
  const title = document.createElement("h2");
  title.textContent = data.run.title || data.run.original_filename || _t("minutes.untitled");
  body.append(title);

  const meta = document.createElement("p");
  meta.className = "meta";
  meta.textContent = [
    data.run.meeting_date ? `date ${data.run.meeting_date}` : null,
    data.run.duration_seconds ? fmtDuration(data.run.duration_seconds) : null,
    _t("minutes.model", { model: data.model || "unspecified" }),
    _t("minutes.revision", { n: data.review_number }),
    data.stale ? _t("minutes.needs_update") : null,
  ].filter(Boolean).join(" \u00b7 ");
  body.append(meta);

  body.append(sectionTitle(_t("minutes.summary")));
  const summary = document.createElement("p");
  summary.className = "summary";
  summary.textContent = minutes.summary;
  body.append(summary);

  body.append(sectionTitle(_t("minutes.decisions")));
  body.append(listWithEvidence(minutes.decisions || [], "decision", _t("minutes.no_decision")));
  body.append(sectionTitle(_t("minutes.actions")));
  body.append(actionsTable(minutes.actions || []));
  body.append(sectionTitle(_t("minutes.open_questions")));
  body.append(listWithEvidence(minutes.open_questions || [], "question", _t("minutes.no_question")));

  const note = document.createElement("blockquote");
  note.textContent = _t("minutes.note");
  body.append(note);
}

function sectionTitle(text) {
  const title = document.createElement("h3");
  title.textContent = text;
  return title;
}

function evidence(ids) {
  const fragment = document.createDocumentFragment();
  for (const id of ids || []) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "evidence";
    button.textContent = id;
    button.title = _t("minutes.goto_segment");
    button.addEventListener("click", () => seek({ id }));
    fragment.append(button);
  }
  return fragment;
}

function listWithEvidence(items, kind, emptyLabel) {
  if (!items.length) {
    const paragraph = document.createElement("p");
    paragraph.className = "hint";
    paragraph.textContent = emptyLabel;
    return paragraph;
  }
  const list = document.createElement(kind === "decision" ? "ol" : "ul");
  for (const item of items) {
    const li = document.createElement("li");
    li.append(document.createTextNode(item.text));
    if (item.segment_ids?.length) {
      li.append(evidence(item.segment_ids));
    } else {
      const missing = document.createElement("span");
      missing.className = "missing-evidence";
      missing.textContent = _t("minutes.missing_evidence");
      li.append(missing);
    }
    list.append(li);
  }
  return list;
}

function actionsTable(items) {
  if (!items.length) {
    const paragraph = document.createElement("p");
    paragraph.className = "hint";
    paragraph.textContent = _t("minutes.no_action");
    return paragraph;
  }
  const table = document.createElement("table");
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const label of [_t("minutes.action"), _t("minutes.owner"), _t("minutes.due"), _t("minutes.evidence")]) {
    const th = document.createElement("th");
    th.textContent = label;
    headRow.append(th);
  }
  head.append(headRow);
  const body = document.createElement("tbody");
  for (const item of items) {
    const tr = document.createElement("tr");
    for (const value of [
      item.task,
      item.owner || _t("minutes.no_owner"),
      item.due || _t("minutes.no_due"),
    ]) {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    }
    const evidenceCell = document.createElement("td");
    if (item.segment_ids?.length) evidenceCell.append(evidence(item.segment_ids));
    else {
      const missing = document.createElement("span");
      missing.className = "missing-evidence";
      missing.textContent = _t("minutes.missing_evidence");
      evidenceCell.append(missing);
    }
    tr.append(evidenceCell);
    body.append(tr);
  }
  table.append(head, body);
  return table;
}

function activeMedia() {
  const video = $("player");
  const audio = $("audio-player");
  if (audio && !audio.hidden && audio.src) return audio;
  return video;
}

function seek(segment) {
  if (!segment) return;
  const row = document.getElementById(`seg-${segment.id}`);
  if (row) {
    row.scrollIntoView({ behavior: "smooth", block: "center" });
    row.classList.add("highlight");
    window.setTimeout(() => row.classList.remove("highlight"), 2200);
  }
  const player = activeMedia();
  if (player && player.src && Number.isFinite(segment.start)) {
    player.currentTime = Math.max(0, segment.start);
    if (player.paused) player.play().catch(() => {});
  }
}

function schedulePoll() {
  window.clearTimeout(state.poll);
  if (!state.run) return;
  if (!ACTIVE.has(state.run.status) && state.run.summary_status !== "SUMMARIZING") return;
  state.poll = window.setTimeout(refreshCurrent, 3000);
}

async function refreshCurrent() {
  if (!state.currentId) return;
  const previousStatus = state.run?.status;
  const previousSummary = state.run?.summary_status;
  try {
    const data = await api(`/api/runs/${state.currentId}`);
    state.run = data.run;
    renderRun();
    if (
      (state.run.status === "REVIEW_READY" || state.run.status === "COMPLETED") &&
      !state.transcript
    ) {
      await loadTranscript(state.currentId);
    }
    if (state.run.summary_status === "COMPLETED" && !state.minutes) {
      await loadMinutes(state.currentId);
    }
    if (
      state.run.summary_status === "COMPLETED" &&
      (previousSummary !== "COMPLETED" || state.run.summary_stale)
    ) {
      await loadMinutes(state.currentId);
    }
    if (previousStatus !== state.run.status) {
      await loadRuns();
    }
    schedulePoll();
  } catch (error) {
    toast(error.message);
  }
}

function fileChanged(file) {
  state.file = file || null;
  $("file-label").textContent = file ? file.name : _t("upload.choose");
  $("upload-button").disabled = !file;
  $("upload-status").textContent = file
    ? `${fmtDuration(0)} \u00b7 ${(file.size / 1024 / 1024).toFixed(1)} MB`
    : "";
}

// Upload: handle both local (PUT direct) and S3 (POST multipart)
function uploadToStorage(upload, file, progress, status) {
  // Local storage: upload.fields absent/empty, url is /api/runs/{id}/upload
  if (!upload.fields || Object.keys(upload.fields).length === 0) {
    return uploadDirect(upload.url, file, progress, status);
  }
  return uploadToS3(upload, file, progress, status);
}

function uploadDirect(url, file, progress, status) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const token = getToken();
    xhr.open("PUT", url, true);
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    // Content-Type from file or fallback
    xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) {
        const percent = Math.round((event.loaded / event.total) * 100);
        progress.value = percent;
        status.textContent = _t("upload.s3_progress", { percent });
      }
    });
    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new Error(_t("error.s3_upload_failed", { status: xhr.status })));
    });
    xhr.addEventListener("error", () => reject(new Error(_t("error.s3_upload_interrupted"))));
    xhr.send(file);
  });
}

function uploadToS3(upload, file, progress, status) {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    for (const [name, value] of Object.entries(upload.fields || {})) {
      form.append(name, value);
    }
    form.append("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", upload.url, true);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) {
        const percent = Math.round((event.loaded / event.total) * 100);
        progress.value = percent;
        status.textContent = _t("upload.s3_progress", { percent });
      }
    });
    xhr.addEventListener("load", () => {
      if (xhr.status === 201 || xhr.status === 204) resolve();
      else reject(new Error(_t("error.s3_upload_failed", { status: xhr.status })));
    });
    xhr.addEventListener("error", () => reject(new Error(_t("error.s3_upload_interrupted"))));
    xhr.send(form);
  });
}

async function upload(event) {
  event.preventDefault();
  const file = state.file;
  if (!file) return;
  const button = $("upload-button");
  const status = $("upload-status");
  const progress = $("upload-progress");
  button.disabled = true;
  status.textContent = _t("upload.creating");
  progress.hidden = false;
  progress.value = 0;
  try {
    const created = await api("/api/runs", {
      method: "POST",
      body: JSON.stringify({
        filename: file.name,
        content_type: file.type || "video/mp4",
        size_bytes: file.size,
        language: $("language").value,
        meeting_date: $("meeting-date").value || null,
        title: $("title").value.trim() || null,
      }),
    });
    state.currentId = created.run.id;
    await loadRuns();
    await selectRun(created.run.id);
    status.textContent = _t("upload.s3");
    await uploadToStorage(created.upload, file, progress, status);
    status.textContent = _t("upload.done");
    await api(`/api/runs/${created.run.id}/transcribe`, { method: "POST" });
    await selectRun(created.run.id);
    toast(_t("upload.started"));
  } catch (error) {
    status.textContent = error.message;
    toast(error.message);
  } finally {
    button.disabled = false;
    state.file = null;
    $("file").value = "";
    $("file-label").textContent = _t("upload.choose");
  }
}

function bind() {
  $("file").addEventListener("change", (event) => fileChanged(event.target.files[0]));
  const drop = $("dropzone");
  for (const eventName of ["dragenter", "dragover"]) {
    drop.addEventListener(eventName, (event) => {
      event.preventDefault();
      drop.classList.add("over");
    });
  }
  for (const eventName of ["dragleave", "drop"]) {
    drop.addEventListener(eventName, (event) => {
      event.preventDefault();
      drop.classList.remove("over");
    });
  }
  drop.addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    if (file) fileChanged(file);
  });
  $("upload-form").addEventListener("submit", upload);
  $("save-review").addEventListener("click", saveReview);
  $("summarize").addEventListener("click", summarize);
  $("refresh-run").addEventListener("click", refreshCurrent);
  $("refresh-runs").addEventListener("click", async () => {
    try {
      await loadRuns();
      await loadStatus();
    } catch (error) {
      toast(error.message);
    }
  });
  const searchInput = $("run-search");
  if (searchInput) {
    searchInput.addEventListener("input", (e) => filterRuns(e.target.value));
  }
}

async function init() {
  ensureToken();
  bind();
  setDirty(false);
  await loadStatus();
  try {
    await loadRuns();
  } catch (error) {
    toast(error.message);
  }
  loadPreflight();
}

init();
