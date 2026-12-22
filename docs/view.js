const source =
  "https://github.com/roboco-io/formal-spec-benchmark/blob/main/exp002/runs/";
const feedback = {
  "gpt-6-luna-high-tla": [
    "마지막 조건에서 논리곱과 논리합의 연산 순서를 괄호로 구분하지 않았습니다.",
  ],
  "gpt-6-sol-low-smt": [
    "닫는 괄호가 하나 빠졌습니다.",
    "문법은 맞았지만 6,912개 입력 중 42개에서 잘못된 결과를 냈습니다.",
  ],
  "claude-fable-5-2-low-smt": [
    "모든 입력의 결과는 맞았지만 과제에서 허용하지 않은 상수 false를 사용했습니다.",
  ],
};
const languages = { smt: "SMT-LIB", tla: "TLA+", all: "전체" };
const providers = { codex: "Codex", agy: "AGY", claude: "Claude Code" };
const slug = (r) => r.path.split("-" + r.effort + "-")[0];
const names = new Map(trials.map((r) => [slug(r), r.model]));
const columns = {
  model: (r) => r.model,
  language: (r) => r.language,
  effort: (r) => Number(r.effort === "high"),
  attempts: (r) => r.passes.length,
  seconds: (r) => r.seconds,
  tokens: (r) => r.tokens,
};
const params = new URLSearchParams(location.search);
const target = trials.find((r) => r.path === params.get("run"));
let language = params.get("lang");
if (target && language !== "all") language = target.path.split("-").at(-1);
if (!Object.hasOwn(languages, language)) language = "smt";
let chart = !target && params.get("view") === "chart";
let sort = Object.hasOwn(columns, params.get("sort")) ? params.get("sort") : "";
let direction = params.get("desc") === "1" ? -1 : 1;
const selected = new Set(
  (params.get("model") || "").split(",").filter((id) => names.has(id)),
);
if (target && selected.size) selected.add(slug(target));
if (
  (!target || target.effort === params.get("effort")) &&
  ["low", "high"].includes(params.get("effort"))
)
  el("effort").value = params.get("effort");
if ([...el("metric").options].some((o) => o.value === params.get("metric")))
  el("metric").value = params.get("metric");

function updateAddress() {
  if (location.protocol === "file:") return;
  const query = new URLSearchParams({ lang: language });
  if (selected.size) query.set("model", [...selected].join(","));
  if (el("effort").value) query.set("effort", el("effort").value);
  if (chart) {
    query.set("view", "chart");
    query.set("metric", el("metric").value);
  } else if (sort) {
    query.set("sort", sort);
    if (direction < 0) query.set("desc", "1");
  }
  const open = el("records").querySelector('[aria-expanded="true"]');
  if (open && !chart) query.set("run", open.dataset.id);
  history.replaceState(null, "", "?" + query);
}

function filtered() {
  const rows = trials.filter(
    (r) =>
      (language === "all" || r.language === languages[language]) &&
      (!selected.size || selected.has(slug(r))) &&
      (!el("effort").value || el("effort").value === r.effort),
  );
  const value = columns[sort];
  return rows.sort((a, b) => {
    if (value) {
      const left = value(a),
        right = value(b);
      if (left !== right) return (left < right ? -1 : 1) * direction;
    }
    return (
      a.model.localeCompare(b.model) ||
      a.language.localeCompare(b.language) ||
      columns.effort(a) - columns.effort(b)
    );
  });
}

function modelChoices() {
  el("choices").innerHTML = Object.entries(providers)
    .map(([cli, name]) => {
      const ids = [...new Set(trials.filter((r) => r.cli === cli).map(slug))];
      return `<fieldset><legend>${name}</legend>
      <button type="button" data-provider="${cli}">${name}만 보기</button>
      ${ids.map((id) => `<label><input type="checkbox" value="${id}"/>${names.get(id)}</label>`).join("")}
      </fieldset>`;
    })
    .join("");
}

function updatePicker() {
  el("picked").textContent =
    selected.size === 0
      ? "모델 전체"
      : selected.size === 1
        ? names.get([...selected][0])
        : "모델 " + selected.size + "개 선택";
  for (const input of el("choices").querySelectorAll("input"))
    input.checked = selected.has(input.value);
}

// On small screens the language moves into the model cell.
const compact = window.matchMedia("(max-width: 680px)");
function detailSpan() {
  return language === "all" && !compact.matches ? 6 : 5;
}
compact.addEventListener("change", () => {
  for (const cell of document.querySelectorAll("#records td[colspan]"))
    cell.colSpan = detailSpan();
});

function detailRow(row) {
  const feedbackRows = row.attempts
    .map((a, i) => {
      const msg = row.passes[i]
        ? "통과"
        : feedback[row.path]?.[i] || "검증 실패";
      return `<div><a href="${source}${row.path}/${i + 1}.json">${i + 1}차 원문 ↗</a><span>${seconds(a.seconds)} · ${tokens(a.tokens)}</span><span>${msg}</span></div>`;
    })
    .join("");
  return `<tr id="detail-${row.path}" class="details" hidden><td colspan="${detailSpan()}">${feedbackRows}</td></tr>`;
}

function renderTable(rows) {
  const all = language === "all";
  el("sheet").classList.toggle("all", all);
  for (const btn of el("sheet").querySelectorAll("th button")) {
    const active = sort === btn.dataset.sort;
    btn.parentElement.setAttribute(
      "aria-sort",
      active ? (direction > 0 ? "ascending" : "descending") : "none",
    );
  }
  el("records").innerHTML = rows
    .map((r, i) => {
      const group = i && rows[i - 1].model !== r.model;
      const tries = r.passes.length;
      const state = final(r) ? "통과" : "실패";
      return `<tr id="run-${r.path}" class="result${group ? " group" : ""}">
      <th scope="row">${r.model}${all ? `<small>${r.language}</small>` : ""}</th>
      ${all ? `<td class="lang">${r.language}</td>` : ""}
      <td><span class="effort ${r.effort}">${r.effort}</span></td>
      <td><button type="button" class="attempt ${!final(r) ? "fail" : tries === 1 ? "" : "retry"}" data-id="${r.path}" aria-expanded="false" aria-controls="detail-${r.path}" aria-label="${r.model} ${r.language} ${r.effort} ${tries}회 시도 후 ${state}, 검증 결과">${tries}회<span> 시도</span>${final(r) ? "" : " 실패"}</button></td>
      <td>${seconds(r.seconds)}</td><td>${r.tokens.toLocaleString("ko-KR")}</td>
     </tr>${detailRow(r)}`;
    })
    .join("");
}
function expand(button) {
  const show = button.getAttribute("aria-expanded") !== "true";
  button.setAttribute("aria-expanded", String(show));
  el(button.getAttribute("aria-controls")).hidden = !show;
  button.closest("tr").classList.toggle("expanded", show);
}

function render() {
  const data = filtered();
  el("count").textContent =
    data.length + "개 조합 · 최종 통과 " + data.filter(final).length + "개";
  updatePicker();
  for (const b of document.querySelectorAll("[data-lang]"))
    b.setAttribute("aria-pressed", b.dataset.lang === language);
  for (const b of document.querySelectorAll("[data-view]"))
    b.setAttribute(
      "aria-pressed",
      b.dataset.view === (chart ? "chart" : "table"),
    );
  el("chart-panel").hidden = !chart;
  el("table-panel").hidden = chart;
  if (chart) {
    const matrix = el("metric").value === "matrix";
    el("attempts").hidden = !matrix;
    el("costs").hidden = matrix;
    if (matrix) {
      el("compare-title").textContent = "통과까지 수정한 횟수";
      showAttempts(data);
    } else compareModels(data);
  } else renderTable(data);
  updateAddress();
}
function closePicker() {
  el("picker").open = false;
  el("picked").focus();
}
el("done").onclick = closePicker;
document.addEventListener("click", (event) => {
  if (!el("picker").contains(event.target)) el("picker").open = false;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && el("picker").open) closePicker();
});
el("choices").onchange = ({ target: input }) => {
  if (input.checked) selected.add(input.value);
  else selected.delete(input.value);
  render();
};
el("choices").onclick = ({ target: b }) => {
  if (!b.dataset.provider) return;
  selected.clear();
  for (const r of trials)
    if (r.cli === b.dataset.provider) selected.add(slug(r));
  closePicker();
  render();
};
el("clear").onclick = () => {
  selected.clear();
  render();
};
el("reset").onclick = () => {
  selected.clear();
  el("effort").value = "";
  sort = "";
  direction = 1;
  el("metric").value = "seconds";
  render();
};
el("language").onclick = ({ target: b }) => {
  if (!b.dataset.lang) return;
  language = b.dataset.lang;
  if (sort === "language") sort = "";
  render();
};
el("mode").onclick = ({ target: b }) => {
  if (!b.dataset.view) return;
  chart = b.dataset.view === "chart";
  render();
};
el("effort").onchange = render;
el("metric").onchange = render;
el("sheet").onclick = ({ target: elem }) => {
  const b = elem.closest("button");
  if (!b) return;
  if (b.dataset.sort) {
    direction = sort === b.dataset.sort ? -direction : 1;
    sort = b.dataset.sort;
    render();
  } else {
    expand(b);
    updateAddress();
  }
};
el("download").onclick = () => {
  const rows = filtered().map((r) => [
    r.language,
    r.model,
    r.effort,
    r.passes.length,
    final(r) ? "통과" : "실패",
    r.seconds.toFixed(2),
    r.tokens,
    providers[r.cli],
    r.firstSeconds.toFixed(2),
    r.firstTokens,
  ]);
  rows.unshift([
    "언어",
    "모델",
    "추론 강도",
    "시도",
    "최종 결과",
    "누적 시간(초)",
    "출력 토큰",
    "실행 도구",
    "첫 답변 시간(초)",
    "첫 출력 토큰",
  ]);
  const csv = rows
    .map((row) =>
      row
        .map((cell) => '"' + String(cell).replaceAll('"', '""') + '"')
        .join(","),
    )
    .join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }),
  );
  a.download = "formal-spec-exp002-" + language + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
modelChoices();
render();
if (target) {
  const row = el("run-" + target.path);
  expand(row.querySelector("button"));
  row.scrollIntoView({ block: "center" });
  updateAddress();
}
