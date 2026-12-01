const pulseSequences = new Set();
let nextPulse = 1;

function localStamp() {
  const now = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}

function field(id) {
  return document.querySelector(id).value;
}

function checked(id) {
  return document.querySelector(id).checked;
}

async function post(action, body) {
  const response = await fetch(`/api/v1/first-contact/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const payload = await response.json();
  render(payload);
  return payload;
}

function manual(role, sequence, value, instrument) {
  return {
    sequence,
    instrument_id: instrument,
    role,
    method: "manual",
    source: "human",
    local_timestamp: localStamp(),
    raw_file: null,
    quality: "recorded",
    value,
  };
}

function render(payload) {
  const status = document.querySelector("#status");
  if (!payload || payload.ok === false) {
    status.textContent = payload && payload.error ? payload.error : "The record was not accepted.";
    return;
  }
  if (!payload.record) {
    status.textContent = "No experiment is open.";
    return;
  }
  const record = payload.record;
  const label = record.synthetic ? "synthetic" : "field claim";
  status.textContent = [
    `status ${record.status}`,
    `record ${label}`,
    `internally consistent ${payload.internally_consistent}`,
    `verified physical execution ${payload.verified_physical_execution}`,
    `physical_execution_proved ${payload.physical_execution_proved}`,
    `hardware attested ${payload.hardware_attested}`,
    `human observations ${payload.human_observations}`,
    `instrument observations ${payload.instrument_observations}`,
    `criterion: ${record.criterion.statement}`,
  ].join("\n");
  const timeline = payload.timeline || { pulse: [], orientation: [], disagreements: [], unknown: [], missing: [] };
  drawLane("#pulse", timeline.pulse, timeline);
  drawLane("#orientation-lane", timeline.orientation, timeline);
  fill("#disagreements", timeline.disagreements, (item) => `sequence ${item.sequence}: expected ${item.expected}, observed ${item.observed}`);
  fill("#unknown", timeline.unknown, (item) => `sequence ${item.sequence}: ${item.reason}`);
  fill("#missing", timeline.missing, (item) => `sequence ${item.sequence}: ${item.reason}`);
  const reconciliation = document.querySelector("#reconciliation");
  reconciliation.textContent = timeline.reconciled
    ? "Reconciliation succeeded. Earlier disagreements stay on the record."
    : "No successful reconciliation is shown.";
}

function drawLane(selector, rows, timeline) {
  const list = document.querySelector(selector);
  list.replaceChildren();
  rows.forEach((row) => {
    const item = document.createElement("li");
    const disagreement = timeline.disagreements.some((entry) => entry.sequence === row.sequence);
    const unknown = timeline.unknown.some((entry) => entry.sequence === row.sequence);
    const missing = timeline.missing.some((entry) => entry.sequence === row.sequence);
    item.className = disagreement ? "disagreement" : unknown ? "unknown" : missing ? "missing" : "recorded";
    const who = document.createElement("span");
    who.className = row.source === "human" ? "human" : "instrument";
    who.textContent = row.source;
    item.textContent = `#${row.sequence} ${row.value} ${row.method} ${row.local_timestamp} `;
    item.append(who);
    list.append(item);
  });
}

function fill(selector, rows, text) {
  const list = document.querySelector(selector);
  list.replaceChildren();
  if (!rows.length) {
    const item = document.createElement("li");
    item.textContent = "None.";
    list.append(item);
    return;
  }
  rows.forEach((row) => {
    const item = document.createElement("li");
    item.textContent = text(row);
    list.append(item);
  });
}

document.querySelector("#start").addEventListener("click", () => {
  nextPulse = 1;
  pulseSequences.clear();
  post("start", {
    session_id: field("#session"),
    apparatus_id: "tipping-bucket",
    statement: field("#statement"),
    pulse_count: Number(field("#pulse-count")),
    orientation_must_agree: checked("#agree"),
    synthetic: checked("#synthetic"),
  });
});

document.querySelector("#initial").addEventListener("click", () => {
  post("orientation", {
    observation: manual("orientation", 0, field("#initial-side"), "independent-orientation"),
  });
});

document.querySelector("#tip").addEventListener("click", () => {
  const sequence = nextPulse;
  nextPulse += 1;
  pulseSequences.add(sequence);
  document.querySelector("#orientation-sequence").value = String(sequence);
  post("observation", { observation: manual("pulse", sequence, "tip", "dry-contact") });
});

document.querySelector("#orientation").addEventListener("click", () => {
  post("observation", {
    observation: manual(
      "orientation",
      Number(field("#orientation-sequence")),
      field("#orientation-side"),
      "independent-orientation",
    ),
  });
});

document.querySelector("#import-file").addEventListener("change", async (event) => {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const parsed = JSON.parse(await file.text());
  const observations = Array.isArray(parsed) ? parsed : parsed.observations;
  post("import", { observations });
});

document.querySelector("#gap").addEventListener("click", () => {
  post("gap", {
    sequence: Number(field("#gap-sequence")),
    instrument_id: "independent-orientation",
    note: field("#gap-note"),
  });
});

document.querySelector("#recovery").addEventListener("click", () => {
  post("recovery", {
    sequence: Number(field("#recovery-sequence")),
    action: field("#recovery-action"),
    result: field("#recovery-result"),
    source: "human",
  });
});

document.querySelector("#instrument").addEventListener("click", () => {
  const board = field("#board");
  post("instrument", {
    instrument: {
      instrument_id: board,
      role: "pulse",
      observation_method: "low_voltage_instrument",
      board,
      commissioned: false,
      port_opened: false,
      flashed: false,
    },
  });
});

document.querySelector("#interrupt").addEventListener("click", () => post("interrupt", {}));
document.querySelector("#evaluate").addEventListener("click", () => post("evaluate", {}));

document.querySelector("#export").addEventListener("click", async () => {
  const response = await fetch("/api/v1/first-contact/export");
  const payload = await response.json();
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "first-contact-record.json";
  link.click();
  URL.revokeObjectURL(link.href);
  render(payload.assessment ? { ok: true, record: payload.record, ...payload.assessment } : payload);
});
