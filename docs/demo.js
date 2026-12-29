const scenarios = document.querySelector("[data-scenarios]");
const report = document.querySelector("#report");
const verdict = report.querySelector("[data-verdict]");
const description = report.querySelector("[data-outcome-description]");
const runtime = report.querySelector("[data-runtime]");
const rawLink = report.querySelector("[data-raw-report]");
const reportStatus = document.querySelector("[data-report-status]");
const reportError = document.querySelector("[data-report-error]");

const recordPaths = {
  verified: "./evidence/verified.json",
  unobserved: "./evidence/unobserved.json",
};
const outcomes = {
  verified: {
    state: "passed",
    title: "Check passed",
    description: "The fixture received the expected tool call in both sessions.",
  },
  unobserved: {
    state: "incomplete",
    title: "Check incomplete",
    description: "The resumed turn completed without a matching tool call in the fixture log.",
  },
};
const labels = {
  configured: ["Not configured", "Configured"],
  initialized: ["Not initialized", "Initialized"],
  listed: ["Not listed", "Listed"],
  observed: ["Unobserved", "Observed"],
  execution: { completed: "Completed", failed: "Failed", "timed out": "Timed out", "not run": "Not run" },
};

let currentScenario = "verified";
let requestNumber = 0;

function readPhases(data, scenario) {
  if (
    data.mode !== "codex" ||
    data.ok !== (scenario === "verified") ||
    typeof data.runtime !== "string" ||
    !data.runtime.trim() ||
    !Array.isArray(data.phases) ||
    data.phases.length !== 2
  ) {
    throw new Error("Unexpected report format");
  }

  const phases = {};
  for (const phase of data.phases) {
    if (
      !["fresh", "resumed"].includes(phase.name) ||
      !Object.hasOwn(labels.execution, phase.execution) ||
      !["configured", "initialized", "listed", "observed"].every(
        (field) => typeof phase[field] === "boolean"
      )
    ) {
      throw new Error("Unexpected phase format");
    }
    phases[phase.name] = phase;
  }

  if (
    !phases.fresh?.observed ||
    phases.resumed?.observed !== (scenario === "verified") ||
    phases.fresh.execution !== "completed" ||
    phases.resumed.execution !== "completed"
  ) {
    throw new Error("Unexpected scenario result");
  }
  return phases;
}

function displayReport(data, phases, scenario) {
  const outcome = outcomes[scenario];
  report.dataset.outcome = outcome.state;
  verdict.textContent = outcome.title;
  description.textContent = outcome.description;
  runtime.textContent = data.runtime;
  rawLink.href = recordPaths[scenario];

  for (const cell of report.querySelectorAll("[data-phase][data-field]")) {
    const { phase, field } = cell.dataset;
    const value = phases[phase][field];
    cell.textContent = labels[field][field === "execution" ? value : Number(value)];
    if (field === "observed") cell.dataset.observed = value;
  }
  reportStatus.textContent = outcome.title + ". " + outcome.description;
}

scenarios.addEventListener("change", async (event) => {
  const scenario = event.target.value;
  if (!Object.hasOwn(recordPaths, scenario)) return;

  const activeRequest = ++requestNumber;
  reportError.hidden = true;
  reportStatus.textContent = "";
  if (scenario === currentScenario) {
    report.removeAttribute("aria-busy");
    return;
  }
  report.setAttribute("aria-busy", "true");
  try {
    const response = await fetch(recordPaths[scenario]);
    if (!response.ok) throw new Error("Report unavailable");
    const data = await response.json();
    const phases = readPhases(data, scenario);
    if (activeRequest !== requestNumber) return;

    displayReport(data, phases, scenario);
    currentScenario = scenario;
  } catch {
    if (activeRequest !== requestNumber) return;

    scenarios.querySelector(`[value="${currentScenario}"]`).checked = true;
    reportError.textContent = "Could not load this report. Choose the scenario again to retry.";
    reportError.hidden = false;
  } finally {
    if (activeRequest === requestNumber) report.removeAttribute("aria-busy");
  }
});
scenarios.hidden = false;

const copyButton = document.querySelector("[data-copy]");
const command = document.querySelector("#demo-command");
const copyStatus = document.querySelector("[data-copy-status]");
let copyTimer;

copyButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(command.textContent);
    copyButton.textContent = "Copied";
    copyStatus.textContent = "Command copied to clipboard.";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(command);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copyButton.textContent = "Command selected";
    copyStatus.textContent = "Command selected. Use your keyboard to copy it.";
  }
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => {
    copyButton.textContent = "Copy command";
    copyStatus.textContent = "";
  }, 2500);
});
copyButton.hidden = false;
