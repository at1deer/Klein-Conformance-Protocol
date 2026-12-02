const state = { contract: null, history: [], positions: {}, selected: null, zoom: 1 };

const status = document.querySelector("#status");
const result = document.querySelector("#result");
const summary = document.querySelector("#summary");
const budgets = document.querySelector("#budgets");
const topology = document.querySelector("#topology");
const notes = document.querySelector("#notes");

function remember() {
  if (state.contract) state.history.push(JSON.stringify(state.contract));
  if (state.history.length > 20) state.history.shift();
}

function showContract() {
  const contract = state.contract;
  if (!contract) return;
  summary.innerHTML = "";
  const rows = [
    ["Profile", contract.profile],
    ["States", contract.states.map((item) => item.id).join(", ")],
    ["Actions", contract.actions.map((item) => item.name).join(", ")],
    ["Initial", contract.initial.join(", ")],
    ["Deadline", String(contract.deadline)],
  ];
  for (const [key, value] of rows) {
    const row = document.createElement("tr");
    row.innerHTML = `<th>${key}</th><td>${value}</td>`;
    summary.appendChild(row);
  }
  budgets.innerHTML = "";
  for (const [name, amount] of Object.entries(contract.budget)) {
    const label = document.createElement("label");
    label.textContent = name + " ";
    const input = document.createElement("input");
    input.type = "number";
    input.min = "0";
    input.value = String(amount);
    input.addEventListener("change", () => {
      const next = Number(input.value);
      commit(() => {
        contract.budget[name] = next;
      });
    });
    label.appendChild(input);
    budgets.appendChild(label);
  }
  notes.textContent = contract.notes || "No declared notes.";
  drawCanvas();
  showInspector();
  topology.innerHTML = "";
  for (const action of contract.actions) {
    for (const edge of action.transitions) {
      for (const [index, outcome] of edge.outcomes.entries()) {
        const item = document.createElement("li");
        item.textContent = `${action.name}: ${edge.source} → ${outcome.to} (${outcome.observation}) `;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "Declare edge absent";
        remove.addEventListener("click", () => {
          commit(() => {
            edge.outcomes.splice(index, 1);
            if (edge.outcomes.length === 0) {
              action.transitions = action.transitions.filter((candidate) => candidate !== edge);
            }
            if (action.transitions.length === 0) {
              contract.actions = contract.actions.filter((candidate) => candidate !== action);
            }
          }).then((accepted) => {
            if (accepted) status.textContent = "Edge removed from the planning model. Plan again to see the effect.";
          });
        });
        item.appendChild(remove);
        topology.appendChild(item);
      }
    }
  }
}

async function loadExample(name) {
  const response = await fetch("/api/v1/examples/" + name);
  const payload = await response.json();
  remember();
  state.contract = payload.contract;
  showContract();
  status.textContent = "Loaded " + name + ". This is a planning model.";
}

document.querySelector("#load").addEventListener("click", () => loadExample(document.querySelector("#example").value));
document.querySelector("#save").addEventListener("click", async () => {
  const name = window.prompt("Project name");
  if (!name || !state.contract) return;
  const response = await fetch("/api/v1/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, contract: state.contract }),
  });
  const payload = await response.json();
  status.textContent = payload.ok ? "Saved " + payload.path : payload.error;
});
document.querySelector("#undo").addEventListener("click", () => {
  const previous = state.history.pop();
  if (!previous) return;
  state.contract = JSON.parse(previous);
  showContract();
});
document.querySelector("#design").addEventListener("click", async () => {
  if (!state.contract) return;
  status.textContent = "Searching admissible edits…";
  const response = await fetch("/api/v1/design", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ contract: state.contract }),
  });
  const payload = await response.json();
  if (!payload.ok || !payload.contract) {
    status.textContent = payload.reason || payload.error || "No admissible edit preserved repeated recovery.";
    result.textContent = JSON.stringify({ attempts: payload.attempts, physical_execution_proved: false }, null, 2);
    return;
  }
  remember();
  state.contract = payload.contract;
  showContract();
  status.textContent = `Selected edits ${payload.selected.edits.join(", ")}. This is still a planning model.`;
});
document.querySelector("#table").addEventListener("change", async (event) => {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const csv = await file.text();
  const response = await fetch("/api/v1/import-table", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ csv, contract_id: file.name.replace(/[^A-Za-z0-9_.:-]/g, "-").slice(0, 64) }),
  });
  const payload = await response.json();
  if (!payload.ok) {
    status.textContent = payload.error || "The table was not a declared transition model.";
    return;
  }
  remember();
  state.contract = payload.contract;
  showContract();
  status.textContent = "Imported a declared table. It is not a measurement.";
});
document.querySelector("#plan").addEventListener("click", async () => {
  status.textContent = "Planning…";
  const response = await fetch("/api/v1/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ contract: state.contract }),
  });
  const payload = await response.json();
  status.textContent = `Plan ${payload.status || "failed"} · replay ${payload.replay || ""} · physical_execution_proved=false`;
  result.textContent = JSON.stringify({
    status: payload.status,
    termination_reason: payload.termination_reason,
    examiner_status: payload.examiner_status,
    second_recovery_status: payload.second_recovery_status,
    reserve: payload.reserve,
    error: payload.error,
  }, null, 2);
});
document.querySelector("#run").addEventListener("click", async () => {
  if (!document.querySelector("#ack").checked) {
    status.textContent = "Simulation stays disarmed until the operator acknowledgement is checked.";
    return;
  }
  status.textContent = "Simulating…";
  const response = await fetch("/api/v1/simulate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contract: state.contract,
      operator_ack: true,
      realization: "simulated",
      recover: document.querySelector("#recover").checked,
      disturb: document.querySelector("#disturb").checked,
    }),
  });
  const payload = await response.json();
  status.textContent = `Session ${payload.session_state || "failed"} · divergence ${payload.divergence} · quality modeled`;
  showExecution(payload);
});

function presentation() {
  const choice = document.querySelector("#view-mode").value;
  if (choice !== "auto") return choice;
  const profile = (state.contract && state.contract.profile) || "";
  if (profile.includes("dmf")) return "electrodes";
  if (profile.includes("mechanical")) return "modules";
  return "graph";
}

function place(id, index) {
  if (!state.positions[id]) {
    state.positions[id] = { x: 90 + (index % 4) * 150, y: 80 + Math.floor(index / 4) * 120 };
  }
  return state.positions[id];
}

function drawCanvas() {
  const svg = document.querySelector("#canvas");
  const ns = "http://www.w3.org/2000/svg";
  svg.replaceChildren();
  if (!state.contract) return;
  const group = document.createElementNS(ns, "g");
  group.setAttribute("transform", `scale(${state.zoom})`);
  svg.appendChild(group);
  const mode = presentation();
  const points = new Map(state.contract.states.map((item, index) => [item.id, place(item.id, index)]));
  for (const action of state.contract.actions) {
    for (const edge of action.transitions) {
      for (const outcome of edge.outcomes) {
        const source = points.get(edge.source);
        const destination = points.get(outcome.to);
        if (!source || !destination) continue;
        const line = document.createElementNS(ns, "line");
        line.setAttribute("x1", String(source.x));
        line.setAttribute("y1", String(source.y));
        line.setAttribute("x2", String(destination.x));
        line.setAttribute("y2", String(destination.y));
        line.setAttribute("stroke", "#8a8175");
        line.setAttribute("stroke-width", "2");
        group.appendChild(line);
      }
    }
  }
  for (const [index, item] of state.contract.states.entries()) {
    const point = place(item.id, index);
    const selected = item.id === state.selected;
    const shape = document.createElementNS(ns, mode === "graph" ? "circle" : "rect");
    if (mode === "graph") {
      shape.setAttribute("cx", String(point.x));
      shape.setAttribute("cy", String(point.y));
      shape.setAttribute("r", "28");
    } else {
      shape.setAttribute("x", String(point.x - 36));
      shape.setAttribute("y", String(point.y - 22));
      shape.setAttribute("width", "72");
      shape.setAttribute("height", "44");
      shape.setAttribute("rx", mode === "electrodes" ? "16" : "2");
    }
    shape.setAttribute("fill", selected ? "#d9e4d4" : "#fff");
    shape.setAttribute("stroke", "#243024");
    shape.setAttribute("stroke-width", selected ? "3" : "1.5");
    shape.addEventListener("pointerdown", (event) => beginDrag(event, item.id));
    group.appendChild(shape);
    if (mode === "modules") {
      const bar = document.createElementNS(ns, "line");
      bar.setAttribute("x1", String(point.x - 20));
      bar.setAttribute("x2", String(point.x + 20));
      bar.setAttribute("y1", String(point.y - 8));
      bar.setAttribute("y2", String(point.y - 8));
      bar.setAttribute("stroke", "#243024");
      group.appendChild(bar);
    }
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", String(point.x));
    label.setAttribute("y", String(point.y + 4));
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("font-size", "12");
    label.textContent = item.id;
    group.appendChild(label);
  }
}

function beginDrag(event, id) {
  state.selected = id;
  const point = state.positions[id];
  const origin = { x: event.clientX, y: event.clientY, px: point.x, py: point.y };
  function move(ev) {
    point.x = origin.px + (ev.clientX - origin.x) / state.zoom;
    point.y = origin.py + (ev.clientY - origin.y) / state.zoom;
    drawCanvas();
    showInspector();
  }
  function finish() {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", finish);
  }
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", finish);
  showInspector();
}

function showInspector() {
  const box = document.querySelector("#inspector");
  const contract = state.contract;
  const selected = contract && contract.states.find((item) => item.id === state.selected);
  if (!selected) {
    box.textContent = "Select a state.";
    return;
  }
  const outgoing = [];
  for (const action of contract.actions) {
    for (const edge of action.transitions) {
      if (edge.source !== selected.id) continue;
      for (const outcome of edge.outcomes) outgoing.push(`${action.name} → ${outcome.to}`);
    }
  }
  box.textContent = [
    selected.id,
    `view ${presentation()}`,
    `controller ${selected.controller_observation}`,
    `examiner ${selected.examiner_observation}`,
    `tags ${(selected.tags || []).join(", ") || "none"}`,
    `outgoing ${outgoing.join(", ") || "none"}`,
  ].join("\n");
}

function showExecution(payload) {
  const observations = ((payload.evidence || {}).observations) || [];
  const timeline = document.querySelector("#timeline");
  const examiner = document.querySelector("#examiner");
  timeline.replaceChildren();
  examiner.replaceChildren();
  observations.forEach((item, index) => {
    const signals = item.signals || {};
    const controller = document.createElement("li");
    controller.textContent = `${index + 1}. ${signals.observation || "none"} · ${item.quality || "unknown"}`;
    timeline.appendChild(controller);
    const disclosed = document.createElement("li");
    disclosed.textContent = `${index + 1}. ${signals.examiner_observation || "none"} · ${item.quality || "unknown"}`;
    examiner.appendChild(disclosed);
  });
  const recovery = payload.recovery || null;
  result.textContent = JSON.stringify({
    session_state: payload.session_state,
    divergence: payload.divergence,
    resources_consumed: (payload.evidence || {}).resources_consumed || null,
    correction_executed: recovery ? recovery.executed : null,
    correction_consumed: recovery ? recovery.consumed : null,
    correction_depleted: recovery ? recovery.depleted : null,
    physical_execution_proved: false,
    error: payload.error || null,
  }, null, 2);
}

function setZoom(next) {
  state.zoom = Math.min(2.5, Math.max(0.5, Math.round(next * 100) / 100));
  document.querySelector("#zoom-label").textContent = `${Math.round(state.zoom * 100)}%`;
  if (state.contract) drawCanvas();
}

async function commit(mutator) {
  if (!state.contract) return false;
  remember();
  mutator();
  const response = await fetch("/api/v1/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ contract: state.contract }),
  });
  const payload = await response.json();
  if (!payload.ok) {
    const previous = state.history.pop();
    if (previous) state.contract = JSON.parse(previous);
    status.textContent = payload.error || "The contract was rejected.";
    showContract();
    return false;
  }
  showContract();
  return true;
}

document.querySelector("#import-evidence").addEventListener("change", async (event) => {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const payload = JSON.parse(await file.text());
  showExecution({
    evidence: payload.evidence || payload,
    recovery: payload.recovery || null,
    session_state: payload.session_state,
    divergence: payload.divergence,
  });
  status.textContent = "Imported evidence is displayed. It was not executed again.";
});
document.querySelector("#view-mode").addEventListener("change", () => {
  drawCanvas();
  showInspector();
});
document.querySelector("#zoom-in").addEventListener("click", () => setZoom(state.zoom + 0.25));
document.querySelector("#zoom-out").addEventListener("click", () => setZoom(state.zoom - 0.25));
document.querySelector("#canvas-wrap").addEventListener("wheel", (event) => {
  event.preventDefault();
  setZoom(state.zoom + (event.deltaY < 0 ? 0.1 : -0.1));
}, { passive: false });

fetch("/api/v1/examples").then((response) => response.json()).then((payload) => {
  const select = document.querySelector("#example");
  for (const name of payload.examples) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    select.appendChild(option);
  }
});
