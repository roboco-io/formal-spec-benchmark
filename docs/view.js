const el = (id) => document.getElementById(id);
const source =
  "https://github.com/roboco-io/formal-spec-benchmark/blob/main/exp002/runs/";
const first = (r) => r.passes[0];
const final = (r) => r.passes.at(-1);
function render() {
  const data = trials.filter((r) =>
    ["cli", "language", "effort"].every(
      (k) => !el(k).value || el(k).value === r[k],
    ),
  );
  const score = (fn) => data.filter(fn).length + " / " + data.length;
  el("summary").innerHTML = [
    ["첫 시도 통과", score(first)],
    ["최대 3회 통과", score(final)],
    ["총 시도", data.reduce((n, r) => n + r.passes.length, 0) + "회"],
  ]
    .map(([label, v]) => `<div>${label}<b>${v}</b></div>`)
    .join("");
  el("plot").innerHTML = [...new Set(data.map((r) => r.model))]
    .map((model) => {
      const rows = data.filter((r) => r.model === model);
      const counts = [
        rows.filter(first).length,
        rows.filter((r) => !first(r) && final(r)).length,
      ];
      return `<div class="line"><strong>${model}</strong><div class="bar">${[...counts, rows.length - counts[0] - counts[1]].map((n, j) => (n ? `<span class="${["", "retry", "fail"][j]}" style="flex:${n}">${n}</span>` : "")).join("")}</div></div>`;
    })
    .join("");
  const key = el("order").value;
  if (key) data.sort((a, b) => a[key] - b[key]);
  el("records").innerHTML = data
    .map(
      (r) =>
        `<tr><th>${r.model}</th><td>${r.effort}</td><td>${r.language}</td><td>${r.passes.map((ok, i) => `<a class="${ok ? (i ? "retry" : "") : "fail"}" href="${source}${r.path}/${i + 1}.json">${i + 1} ${ok ? "✓" : "×"}</a>`).join(" ")}</td><td>${r.seconds.toFixed(2)}초</td><td>${r.tokens.toLocaleString()}</td></tr>`,
    )
    .join("");
}
const theme = el("theme");
theme.value = document.documentElement.dataset.theme || "system";
theme.onchange = () => {
  document.documentElement.dataset.theme = theme.value;
  try {
    localStorage.setItem("roboco-spec-theme", theme.value);
  } catch {}
};
el("filters").onchange = render;
el("order").onchange = render;
el("filters").onreset = () => {
  el("order").value = "";
  requestAnimationFrame(render);
};
render();
