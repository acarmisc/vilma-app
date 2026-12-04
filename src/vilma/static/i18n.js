const STRINGS = {
  en: {
    "brand.subtitle": "Meeting minutes \u2014 transcription \u00b7 review \u00b7 summary",
    "upload.title": "New recording",
    "upload.drop": "Drop a recording here or click to browse",
    "upload.hint": "or drag and drop \u00b7 max 2 GB",
    "upload.cta": "Upload & transcribe",
    "upload.language": "Language",
    "upload.meeting_date": "Meeting date",
    "upload.title_label": "Title",
    "upload.choose": "Drop a recording here or click to browse",
    "upload.empty": "No file selected.",
    "upload.creating": "Creating run\u2026",
    "upload.s3": "Uploading to storage\u2026",
    "upload.s3_progress": "Upload: {percent}%",
    "upload.done": "Upload complete. Starting transcription\u2026",
    "upload.started": "Transcription started. Track progress here.",
    "runs.title": "Runs",
    "runs.refresh": "Refresh",
    "runs.search": "Search runs\u2026",
    "runs.empty": "No runs yet.",
    "runs.no_match": "No matching runs.",
    "runs.delete.confirm": "Delete this run? This cannot be undone.",
    "runs.delete.done": "Run deleted.",
    "runs.delete.fail": "Could not delete run.",
    "status.VALIDATING": "Validating media",
    "status.TRANSCRIBING": "Transcribing",
    "status.UPLOADING": "Awaiting upload",
    "status.REVIEW_READY": "Ready for review",
    "status.SUMMARIZING": "Summarizing",
    "status.COMPLETED": "Completed",
    "status.FAILED": "Failed",
    "status.EXPIRED": "Expired",
    "status.IDLE": "Idle",
    "status.summarizing_suffix": " \u00b7 summarization in progress",
    "status.expired_msg": "The seven-day window has ended. Content is no longer accessible.",
    "status.upload_incomplete": "Upload incomplete. Re-upload the file from the left panel.",
    "status.validating_msg": "Validating media and preparing audio. This page updates automatically.",
    "status.transcribing_msg": "Transcription in progress. This may take a few minutes.",
    "status.retranscribe": "Retry transcription",
    "status.summary_running": "Summarization in progress. This page updates automatically.",
    "status.summary_failed": "Summarization failed. Check the message and try again.",
    "status.summary_ok": "Minutes up to date with current revision.",
    "status.summary_stale": "Minutes refer to an earlier revision.",
    "status.summary_started": "Summarization started.",
    "status.stale_banner": "These minutes refer to an earlier transcript revision. Save your edits and regenerate.",
    "transcript.eyebrow": "Partial result",
    "transcript.title": "Transcript & speakers",
    "transcript.speakers": "Speaker names",
    "transcript.speaker_placeholder": "display name",
    "transcript.segments": "Segments",
    "transcript.save": "Save revision",
    "transcript.hint": "Edits do not affect the original file.",
    "transcript.hint_dirty": "Unsaved changes \u2014 save a revision before generating minutes.",
    "transcript.saved": "Revision saved. Summarization will use this version.",
    "transcript.save_before": "Save your edits first.",
    "transcript.player_hint": "Click a timestamp or reference to jump to that point.",
    "transcript.segments_count": "{count} segments \u00b7 {speakers} speakers",
    "transcript.approve_title": "Ready for minutes?",
    "transcript.approve_hint": "Summarization uses the saved revision. Transcription will not be re-run.",
    "transcript.approve_cta": "Confirm & generate minutes",
    "transcript.goto": "Go to {time}",
    "transcript.no_segment": "No segment",
    "minutes.eyebrow": "Final result",
    "minutes.title": "Minutes",
    "minutes.download_md": "Download .md",
    "minutes.download_json": "Download .json",
    "minutes.summary": "Summary",
    "minutes.decisions": "Decisions",
    "minutes.actions": "Actions",
    "minutes.open_questions": "Open items",
    "minutes.action": "Action",
    "minutes.owner": "Owner",
    "minutes.due": "Due",
    "minutes.evidence": "Evidence",
    "minutes.no_decision": "No explicit decisions.",
    "minutes.no_action": "No explicit actions.",
    "minutes.no_question": "No open items.",
    "minutes.no_owner": "unspecified",
    "minutes.no_due": "unspecified",
    "minutes.note": "Draft automatically generated from a reviewed transcript. Verify before sharing.",
    "minutes.model": "model {model}",
    "minutes.revision": "revision {n}",
    "minutes.needs_update": "NEEDS UPDATE",
    "minutes.goto_segment": "Go to segment",
    "minutes.missing_evidence": "no evidence",
    "minutes.untitled": "Minutes",
    "empty.eyebrow": "Private archive",
    "empty.title": "Upload a recording.",
    "empty.body": "The transcript stays editable before summarization. Minutes are generated only after your confirmation.",
    "common.duration_unknown": "unknown duration",
    "common.created": "created {date}",
    "common.expires": "expires {date}",
    "common.demo": "DEMO",
    "error.budget_exceeded": "Budget exceeded \u2014 check /api/status",
    "error.revision_conflict": "Revision changed \u2014 please reload",
    "error.rate_limited": "Too many requests \u2014 try again shortly",
    "error.unauthorized": "Unauthorized \u2014 check your token",
    "error.forbidden": "Forbidden \u2014 check your token",
    "error.not_found": "Not found",
    "error.validation": "Invalid data",
    "error.generic": "Operation failed.",
    "error.s3_upload_failed": "Storage upload failed ({status}).",
    "error.s3_upload_interrupted": "Storage upload interrupted.",
  },
  it: {
    "brand.subtitle": "Verbali di riunione \u2014 trascrizione \u00b7 revisione \u00b7 sintesi",
    "upload.title": "Nuova registrazione",
    "upload.drop": "Trascina una registrazione qui o clicca per sfogliare",
    "upload.hint": "oppure trascina qui \u00b7 max 2 GB",
    "upload.cta": "Carica e trascrivi",
    "upload.language": "Lingua",
    "upload.meeting_date": "Data riunione",
    "upload.title_label": "Titolo",
    "upload.choose": "Trascina una registrazione qui o clicca per sfogliare",
    "upload.empty": "Nessun file selezionato.",
    "upload.creating": "Creazione dell\u2019esecuzione\u2026",
    "upload.s3": "Caricamento sullo storage\u2026",
    "upload.s3_progress": "Caricamento: {percent}%",
    "upload.done": "Caricamento completato. Avvio trascrizione\u2026",
    "upload.started": "Trascrizione avviata. Segui l\u2019avanzamento qui.",
    "runs.title": "Esecuzioni",
    "runs.refresh": "Aggiorna",
    "runs.search": "Cerca esecuzioni\u2026",
    "runs.empty": "Nessuna esecuzione.",
    "runs.no_match": "Nessun risultato.",
    "runs.delete.confirm": "Eliminare questa esecuzione? L\u2019operazione non si pu\u00f2 annullare.",
    "runs.delete.done": "Esecuzione eliminata.",
    "runs.delete.fail": "Impossibile eliminare l\u2019esecuzione.",
    "status.VALIDATING": "Verifica del media",
    "status.TRANSCRIBING": "Trascrizione in corso",
    "status.UPLOADING": "In attesa di upload",
    "status.REVIEW_READY": "Da revisionare",
    "status.SUMMARIZING": "Sintesi in corso",
    "status.COMPLETED": "Completato",
    "status.FAILED": "Non riuscito",
    "status.EXPIRED": "Scaduto",
    "status.IDLE": "In attesa",
    "status.summarizing_suffix": " \u00b7 sintesi in corso",
    "status.expired_msg": "La finestra di sette giorni \u00e8 terminata. I contenuti non sono pi\u00f9 accessibili.",
    "status.upload_incomplete": "Upload non completato. Ricarica il file dal pannello a sinistra.",
    "status.validating_msg": "Verifica del media e preparazione dell\u2019audio. La pagina si aggiorna da sola.",
    "status.transcribing_msg": "Trascrizione in corso. \u00c8 normale che richieda alcuni minuti.",
    "status.retranscribe": "Riprova trascrizione",
    "status.summary_running": "Sintesi in corso. La pagina si aggiorna da sola.",
    "status.summary_failed": "La sintesi non \u00e8 riuscita. Controlla il messaggio e riprova.",
    "status.summary_ok": "Minuta aggiornata alla revisione corrente.",
    "status.summary_stale": "La minuta \u00e8 riferita a una revisione precedente.",
    "status.summary_started": "Sintesi avviata.",
    "status.stale_banner": "Questa minuta \u00e8 riferita a una revisione precedente. Salva le correzioni e rigenera.",
    "transcript.eyebrow": "Risultato parziale",
    "transcript.title": "Trascrizione e attribuzioni",
    "transcript.speakers": "Nomi dei parlanti",
    "transcript.speaker_placeholder": "nome da associare",
    "transcript.segments": "Segmenti",
    "transcript.save": "Salva revisione",
    "transcript.hint": "Le correzioni non modificano il file originale.",
    "transcript.hint_dirty": "Modifiche non salvate: salva una revisione prima di generare la minuta.",
    "transcript.saved": "Revisione salvata. La sintesi user\u00e0 questa versione.",
    "transcript.save_before": "Salva prima le correzioni.",
    "transcript.player_hint": "Clicca un timestamp o un riferimento per raggiungere il punto.",
    "transcript.segments_count": "{count} segmenti \u00b7 {speakers} parlanti",
    "transcript.approve_title": "Pronto per la minuta?",
    "transcript.approve_hint": "La sintesi usa la revisione salvata. La trascrizione non viene rilanciata.",
    "transcript.approve_cta": "Conferma e genera minuta",
    "transcript.goto": "Vai a {time}",
    "transcript.no_segment": "Nessun segmento",
    "minutes.eyebrow": "Risultato finale",
    "minutes.title": "Minuta",
    "minutes.download_md": "Scarica .md",
    "minutes.download_json": "Scarica .json",
    "minutes.summary": "Sintesi",
    "minutes.decisions": "Decisioni",
    "minutes.actions": "Azioni",
    "minutes.open_questions": "Punti aperti",
    "minutes.action": "Azione",
    "minutes.owner": "Responsabile",
    "minutes.due": "Scadenza",
    "minutes.evidence": "Evidenze",
    "minutes.no_decision": "Nessuna decisione esplicita.",
    "minutes.no_action": "Nessuna azione esplicita.",
    "minutes.no_question": "Nessun punto aperto.",
    "minutes.no_owner": "non specificato",
    "minutes.no_due": "non specificata",
    "minutes.note": "Bozza generata automaticamente da una trascrizione revisionata. Verificare prima di condividere.",
    "minutes.model": "modello {model}",
    "minutes.revision": "revisione {n}",
    "minutes.needs_update": "DA AGGIORNARE",
    "minutes.goto_segment": "Vai al segmento",
    "minutes.missing_evidence": "senza evidenza",
    "minutes.untitled": "Minuta",
    "empty.eyebrow": "Archivio privato",
    "empty.title": "Carica una registrazione.",
    "empty.body": "La trascrizione resta modificabile prima della sintesi. La minuta viene generata solo dopo la tua conferma.",
    "common.duration_unknown": "durata non nota",
    "common.created": "creata {date}",
    "common.expires": "scade {date}",
    "common.demo": "DEMO",
    "error.budget_exceeded": "Budget esaurito \u2014 controlla /api/status",
    "error.revision_conflict": "Revisione cambiata \u2014 ricarica la pagina",
    "error.rate_limited": "Troppe richieste \u2014 riprova tra poco",
    "error.unauthorized": "Non autorizzato \u2014 verifica il token",
    "error.forbidden": "Accesso negato \u2014 verifica il token",
    "error.not_found": "Non trovato",
    "error.validation": "Dati non validi",
    "error.generic": "Operazione non riuscita.",
    "error.s3_upload_failed": "Upload storage non riuscito ({status}).",
    "error.s3_upload_interrupted": "Upload storage interrotto.",
  },
};

function detectLang() {
  const stored = typeof localStorage !== "undefined" ? localStorage.getItem("VILMA_UI_LANG") : null;
  if (stored && STRINGS[stored]) return stored;
  const nav = (typeof navigator !== "undefined" ? navigator.language : "en") || "en";
  const short = nav.slice(0, 2).toLowerCase();
  if (STRINGS[short]) return short;
  return "en";
}

const _lang = detectLang();

function t(key, params) {
  const dict = STRINGS[_lang] || STRINGS.en;
  const fallback = STRINGS.en;
  let str = dict[key] ?? fallback[key] ?? key;
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      str = str.replaceAll(`{${k}}`, String(v));
    }
  }
  return str;
}

function setLang(lang) {
  if (!STRINGS[lang]) return;
  try { localStorage.setItem("VILMA_UI_LANG", lang); } catch (_) {}
  location.reload();
}

// Apply data-i18n attributes on load
function applyI18n() {
  document.documentElement.lang = _lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = t(key);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.placeholder = t(key);
  });
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", applyI18n);
  } else {
    applyI18n();
  }
}
