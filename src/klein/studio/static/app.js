const state = { contract: null, history: [] };

const status = document.querySelector("#status");
const result = document.querySelector("#result");
const summary = document.querySelector("#summary");
const budgets = document.querySelector("#budgets");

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
      remember();
      contract.budget[name] = Number(input.value);
    });
    label.appendChild(input);
    budgets.appendChild(label);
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
document.querySelector("#undo").addEventListener("click", () => {
  const previous = state.history.pop();
  if (!previous) return;
  state.contract = JSON.parse(previous);
  showContract();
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
    body: JSON.stringify({ contract: state.contract, operator_ack: true, realization: "simulated" }),
  });
  const payload = await response.json();
  status.textContent = `Session ${payload.session_state || "failed"} · divergence ${payload.divergence} · quality modeled`;
  result.textContent = JSON.stringify({
    session_state: payload.session_state,
    divergence: payload.divergence,
    observations: (payload.evidence || {}).observations,
    error: payload.error,
  }, null, 2);
});

fetch("/api/v1/examples").then((response) => response.json()).then((payload) => {
  const select = document.querySelector("#example");
  for (const name of payload.examples) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    select.appendChild(option);
  }
});
