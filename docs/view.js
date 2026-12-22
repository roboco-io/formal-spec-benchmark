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
  showLanguages(data);
  showAttempts(data);
  const key = el("order").value;
  if (key) data.sort((a, b) => a[key] - b[key]);
  el("records").innerHTML = data
    .map(
      (r) =>
        `<tr tabindex="-1" id="run-${r.path}"><th>${r.model}</th><td>${r.effort}</td><td>${r.language}</td><td>${r.passes.map((ok, i) => `<a class="${ok ? (i ? "retry" : "") : "fail"}" href="${source}${r.path}/${i + 1}.json">${i + 1} ${ok ? "✓" : "×"}</a>`).join(" ")}</td><td>${r.seconds.toFixed(2)}초</td><td>${r.tokens.toLocaleString()}</td></tr>`,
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

const values = (rows, key) => [...new Set(rows.map((row) => row[key]))];
const selectedEfforts = (data) =>
  ["low", "high"].filter((e) => data.some((r) => r.effort === e));
const ratio = (rows, check) => rows.filter(check).length + " / " + rows.length;
const seconds = (n) =>
  n.toLocaleString("ko-KR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }) + "초";
const tokens = (n) => n.toLocaleString("ko-KR") + "개";
const runId = (r) => (first(r) ? "run-" : "note-") + r.path;

function differences(rows, efforts) {
  if (efforts.length === 1) {
    const missed = rows.filter((r) => !first(r)).map((r) => r.model);
    return missed.length
      ? "수정 필요 · " + missed.join(", ")
      : "모두 첫 답변으로 통과했습니다.";
  }
  const only = efforts.map((e) => {
    const models = rows
      .filter(
        (r) =>
          r.effort === e &&
          first(r) &&
          rows.some((t) => t.model === r.model && t.effort !== e && !first(t)),
      )
      .map((r) => r.model);
    return models.length
      ? e + "에서만 첫 답변 통과 · " + models.join(", ")
      : "";
  });
  return (
    only.filter(Boolean).join("<br>") ||
    "두 설정에서 각 모델의 결과가 같았습니다."
  );
}

function showLanguages(data) {
  const efforts = selectedEfforts(data);
  el("languages").innerHTML = values(data, "language")
    .map((language) => {
      const rows = data.filter((r) => r.language === language);
      const lines = efforts
        .map((effort) => {
          const batch = rows.filter((r) => r.effort === effort);
          return `<div class="grade"><span>${effort}</span><strong>${ratio(batch, first)}</strong>
        <div class="tiles">${batch
          .map((r) => {
            const label =
              r.model + " · " + (first(r) ? "첫 답변 통과" : "수정 필요");
            return `<a href="#${runId(r)}" class="${first(r) ? "passed" : "missed"}" data-label="${label}" aria-label="${language} ${effort} ${label}">${first(r) ? "✓" : "↻"}</a>`;
          })
          .join("")}</div></div>`;
        })
        .join("");
      return `<article><h3>${language}</h3>${lines}<p>${differences(rows, efforts)}</p></article>`;
    })
    .join("");
  const firstCounts = efforts.map((e) => [
    e + " 첫 시도",
    ratio(
      data.filter((r) => r.effort === e),
      first,
    ),
  ]);
  el("totals").innerHTML = [
    ...(efforts.length > 1 && values(data, "language").length > 1
      ? firstCounts
      : []),
    ["전체 첫 시도", ratio(data, first)],
    ["최종 통과", ratio(data, final)],
    ["총 답변 수", data.reduce((n, r) => n + r.passes.length, 0) + "개"],
  ]
    .map(([label, v]) => `<span>${label} <strong>${v}</strong></span>`)
    .join("");
}

const metrics = {
  seconds: {
    label: "평균 생성 시간",
    format: seconds,
    initial: "firstSeconds",
    note: "첫 답변과 수정 시간을 더하고 검증 시간은 제외했습니다.",
  },
  tokens: {
    label: "평균 출력 토큰",
    format: tokens,
    initial: "firstTokens",
    note: "수정 답변의 토큰도 포함합니다. 도구별 집계 방식이 달라 요금 비교에는 적합하지 않습니다.",
  },
  rate: {
    label: "첫 시도 통과율",
    format: (v) => v + "%",
    note: "전체 입력을 모두 맞히고 표현 규칙을 지킨 첫 답변의 비율입니다.",
  },
};

// Work in hundredths of a second until the final division.
function sum(rows, key) {
  const scale = key === "seconds" || key === "firstSeconds" ? 100 : 1;
  return (
    rows.reduce((total, r) => total + Math.round(r[key] * scale), 0) / scale
  );
}

function pairedResult(data, key) {
  // A pair differs only in requested effort. Do not mix repair work into this comparison.
  const pairs = data
    .filter((r) => r.effort === "low")
    .map((low) => ({
      low,
      high: data.find(
        (r) =>
          r.effort === "high" &&
          r.language === low.language &&
          r.model === low.model,
      ),
    }))
    .filter((pair) => pair.high);
  if (!pairs.length) return "";
  const clean = pairs.filter((p) => first(p.low) && first(p.high));
  if (key === "rate") {
    const only = (effort) =>
      pairs.filter((p) => first(p[effort]) && first(p.low) !== first(p.high))
        .length;
    return `같은 모델과 언어로 첫 답변을 비교한 ${pairs.length}쌍 중 두 설정에서 모두 통과한 경우는 ${clean.length}쌍, low에서만 통과한 경우는 ${only("low")}쌍, high에서만 통과한 경우는 ${only("high")}쌍입니다.`;
  }
  if (!clean.length) return "";
  const more = clean.filter(({ low, high }) => high[key] > low[key]).length;
  const point =
    key === "seconds"
      ? "high에서 생성 시간이 더 길었습니다."
      : "high에서 출력 토큰을 더 많이 썼습니다.";
  const condition =
    key === "seconds" ? "생성 시간이 더 긴" : "출력 토큰을 더 많이 쓴";
  if (!more)
    return `두 설정 모두 첫 시도에 통과한 ${clean.length}쌍 중 high에서 ${condition} 경우는 없었습니다.`;
  return `모델과 언어가 같은 ${pairs.length}쌍 중 ${clean.length}쌍은 두 설정 모두 첫 시도에 통과했습니다. 그중 ${more}쌍은 ${point}`;
}

function compareModels(data) {
  const key = el("metric").value;
  const { format, label, initial, note } = metrics[key];
  const rate = key === "rate";
  const efforts = selectedEfforts(data);
  const paired = efforts.length === 2;
  el("paired").textContent = pairedResult(data, key);
  el("compare-title").textContent = rate
    ? "모델별 첫 시도 통과율"
    : key === "seconds"
      ? "모델별 통과율과 생성 시간"
      : "모델별 통과율과 출력 토큰";
  const groups = values(data, "model").map((model) => {
    const rows = data.filter((r) => r.model === model);
    const series = efforts.map((effort) => {
      const batch = rows.filter((r) => r.effort === effort);
      const n = batch.length;
      const value = rate
        ? (100 * batch.filter(first).length) / n
        : sum(batch, key) / n;
      const base = rate ? value : sum(batch, initial) / n;
      return { effort, batch, value, base };
    });
    return { model, series };
  });
  const max = rate
    ? 100
    : Math.max(...groups.flatMap((g) => g.series.map((s) => s.value)));
  el("basis").textContent =
    (values(data, "language").length === 2
      ? "막대는 두 언어의 평균입니다. "
      : "막대는 선택한 언어에서 한 번 실행한 결과입니다. ") + note;
  const legend = rate
    ? ""
    : '<span class="bar-key"><i></i>첫 답변 <i class="overhead"></i>수정</span>';
  const head = `<div class="compare-head"><span>모델</span><span>강도</span><span>첫 시도 통과</span><span>${legend}</span><span>${label}</span>${paired ? "<span>high − low</span>" : ""}</div>`;
  const chart = el("compare");
  chart.classList.toggle("single", !paired);
  chart.innerHTML =
    head +
    groups
      .map(({ model, series }) => {
        const diff = paired
          ? +(series[1].value - series[0].value).toFixed(5)
          : 0;
        const sign = diff > 0 ? "+" : diff < 0 ? "−" : "";
        const delta = rate ? Math.abs(diff) + "%p" : format(Math.abs(diff));
        const change = paired
          ? `<strong class="delta"><span>high − low </span>${sign}${delta}</strong>`
          : "";
        const bars = series
          .map(({ effort, batch, value, base }) => {
            const extra = +(value - base).toFixed(5);
            const explain = rate
              ? format(value)
              : "첫 답변 " + format(base) + " · 수정 " + format(extra);
            const needsRepair = batch.find((r) => !first(r));
            const count = ratio(batch, first);
            return `<div class="measure ${effort}">
        <span>${effort}</span>
        ${needsRepair ? `<a href="#${runId(needsRepair)}" aria-label="${model} ${effort} 첫 시도 통과 ${count}, 수정 이유 보기">${count}</a>` : `<span>${count}</span>`}
        <div class="track" title="${explain}" role="img" aria-label="${explain}">
          <div style="width:${(100 * base) / max}%"></div>
          <div class="overhead" style="width:${(100 * extra) / max}%"></div>
        </div><strong>${format(value)}</strong>
      </div>`;
          })
          .join("");
        return `<div class="pair"><strong>${model}</strong>${change}${bars}</div>`;
      })
      .join("");
  el("mobile-key").innerHTML = "<span>강도 · 첫 시도 통과</span>" + legend;
  const retryCount = data.reduce((n, r) => n + r.passes.length - 1, 0);
  const extraTime = seconds(
    +(sum(data, "seconds") - sum(data, "firstSeconds")).toFixed(2),
  );
  const extraTokens = tokens(sum(data, "tokens") - sum(data, "firstTokens"));
  el("finding").textContent = retryCount
    ? `수정 답변 ${retryCount}개를 생성하는 데 ${extraTime}가 더 걸렸고 출력 토큰 ${extraTokens}를 추가로 사용했습니다.`
    : "선택한 모든 조합이 첫 답변으로 통과했습니다.";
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
  const languages = values(data, "language"),
    efforts = selectedEfforts(data);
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
 <tbody>${values(data, "model")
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
 <p>수정 시간 ${seconds(r.seconds - r.firstSeconds)} · 출력 토큰 ${tokens(r.tokens - r.firstTokens)}</p>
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
