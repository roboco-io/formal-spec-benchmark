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
    ["최종 통과", score(final)],
    ["총 답변 수", data.reduce((n, r) => n + r.passes.length, 0) + "개"],
  ]
    .map(([label, v]) => `<div>${label}<b>${v}</b></div>`)
    .join("");
  showAttempts(data);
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
function showAttempts(data) {
  const unique = (key) => [...new Set(data.map((r) => r[key]))];
  const languages = unique("language"),
    efforts = unique("effort");
  const revised = data.filter((r) => !first(r));
  const counts = [0, 1, 2].map(
    (i) => data.filter((r) => r.passes.indexOf(true) === i).length,
  );
  const failed = data.filter((r) => !final(r)).length;
  const parts = [
    counts[0] + "개는 첫 답변으로",
    ...[1, 2]
      .filter((i) => counts[i])
      .map((i) => counts[i] + "개는 " + i + "회 수정 후"),
  ];
  el("outcome").textContent =
    counts[0] === data.length
      ? `선택한 ${data.length}개 조합 모두 첫 답변으로 통과했습니다.`
      : `선택한 ${data.length}개 조합 중 ${parts.join(", ")} 통과했습니다.` +
        (failed ? ` ${failed}개는 끝까지 통과하지 못했습니다.` : "");
  const columns = languages.flatMap((language) =>
    efforts.map((effort) => ({ language, effort })),
  );
  el("matrix").innerHTML =
    `<thead><tr><th scope="col" rowspan="2">모델</th>${languages.map((l) => `<th scope="colgroup" colspan="${efforts.length}">${l}</th>`).join("")}</tr>
 <tr>${columns.map((c) => `<th scope="col">${c.effort}</th>`).join("")}</tr></thead>
 <tbody>${unique("model")
   .map(
     (model) =>
       `<tr><th scope="row">${model}</th>${columns
         .map((c) => {
           const r = data.find(
             (t) =>
               t.model === model &&
               t.effort === c.effort &&
               t.language === c.language,
           );
           if (!r) return "<td>미측정</td>";
           const n = r.passes.indexOf(true);
           return n === 0
             ? "<td>첫 답변</td>"
             : `<td><a class="${n < 0 ? "fail" : "retry"}" href="#note-${r.path}" aria-label="${model} ${c.language} ${c.effort} 수정 이유 보기">${n < 0 ? "미통과" : n + "회 수정"}</a></td>`;
         })
         .join("")}</tr>`,
   )
   .join("")}</tbody>`;
  el("reasons").innerHTML = revised.length
    ? "<h3>어떤 부분을 수정했나요?</h3>" +
      revised
        .map(
          (r) =>
            `<article tabindex="-1" id="note-${r.path}"><strong>${r.model} · ${r.language} · ${r.effort}</strong>
 ${r.passes.map((ok, i) => `<div><a href="${source}${r.path}/${i + 1}.json">${i + 1}차 답변 ↗</a> ${ok ? "통과했습니다." : feedback[r.path]?.[i] || "검증에 실패했습니다."}</div>`).join("")}</article>`,
        )
        .join("")
    : "";
}
render();

function exampleDecision() {
  el("decision").textContent = el("duplicate").checked
    ? "정답 1 · 계좌 중복"
    : el("noid").checked
      ? "정답 2 · 본인 확인 번호 누락"
      : "정답 0 · 승인";
}
for (const id of ["duplicate", "noid"]) el(id).onchange = exampleDecision;
exampleDecision();
