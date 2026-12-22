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
  compareModels(data);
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
el("metric").onchange = render;
el("order").onchange = render;
el("filters").onreset = () => {
  el("order").value = "";
  el("metric").value = "seconds";
  requestAnimationFrame(render);
};
render();

function compareModels(data) {
  const metric = el("metric").value;
  const rate = metric === "rate";
  const format = (v) =>
    rate
      ? v + "%"
      : metric === "seconds"
        ? v.toLocaleString("ko-KR", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          }) + "초"
        : v.toLocaleString("ko-KR") + "개";
  const groups = [...new Set(data.map((r) => r.model))].map((model) => {
    const series = ["low", "high"]
      .filter((e) => !el("effort").value || e === el("effort").value)
      .map((e) => {
        const rows = data.filter((r) => r.model === model && r.effort === e);
        const value =
          rows.reduce(
            (sum, r) => sum + (rate ? 100 * Number(first(r)) : r[metric]),
            0,
          ) / rows.length;
        return { e, value, n: rows.length };
      });
    return { model, series };
  });
  const max = rate
    ? 100
    : Math.max(...groups.flatMap((g) => g.series.map((s) => s.value)));
  const n = groups[0].series[0].n;
  el("basis").textContent =
    `막대마다 ${n}개 조합을 집계했습니다. ` +
    {
      seconds:
        "수정 시간을 포함한 조합당 평균입니다. 검증 시간은 제외했습니다.",
      tokens:
        "수정 시도까지 포함한 조합당 평균입니다. 도구마다 토큰 집계 방식이 다릅니다.",
      rate: "수정 없이 전체 입력을 통과한 조합의 비율입니다.",
    }[metric];
  el("compare").innerHTML = groups
    .map(
      ({ model, series }) =>
        `<div class="pair"><strong>${model}</strong><div>${series
          .map(
            ({ e, value }) =>
              `<div class="measure ${e}"><span>${e}</span><div class="track"><div style="width:${(100 * value) / max}%"></div></div><strong>${format(value)}</strong></div>`,
          )
          .join("")}</div></div>`,
    )
    .join("");
  el("finding").textContent = "";
  if (!el("effort").value && !rate) {
    const changes = groups.map(({ model, series: [low, high] }) => ({
      model,
      ratio: high.value / low.value,
    }));
    const top = changes.sort((a, b) => b.ratio - a.ratio)[0];
    el("finding").textContent =
      `${top.model}의 high ${metric === "seconds" ? "생성 시간은" : "출력 토큰 수는"} low의 ${top.ratio.toFixed(2)}배였습니다.`;
  }
}
