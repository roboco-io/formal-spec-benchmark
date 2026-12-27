// Each mark represents one of the nine models, in the same order for both efforts.
el("languages").innerHTML = ["SMT-LIB", "TLA+"]
  .map((language) => {
    const link = "../results.html?lang=" + (language === "TLA+" ? "tla" : "smt");
    return `<div><a href="${link}">${language} 데이터 →</a>${["low", "high"]
      .map((e) => {
        const rows = trials
          .filter((r) => r.language === language && r.effort === e)
          .sort((a, b) => a.model.localeCompare(b.model));
        return `<div class="grade"><span>${e}</span><strong>${rows.filter((r) => r.passes[0]).length} / ${rows.length}</strong><div class="tiles">${rows.map((r) => `<a href="${link}&run=${r.path}" class="${r.passes[0] ? "pass" : "retry"}" aria-label="${language} ${e} ${r.model} ${r.passes.length}회 시도" title="${r.model}">${r.passes[0] ? "✓" : "↻"}</a>`).join("")}</div></div>`;
      })
      .join("")}</div>`;
  })
  .join("");
function showMethod() {
  if (location.hash === "#method") el("method").open = true;
}
showMethod();
window.addEventListener("hashchange", showMethod);
// Keep shared links from the earlier dashboard working.
const legacy = location.hash.match(/^#(?:run|note)-(.+)$/);
if (legacy && trials.some((r) => r.path === legacy[1]))
  location.replace("../results.html?run=" + encodeURIComponent(legacy[1]));
function exampleDecision() {
  el("decision").textContent = el("duplicate").checked
    ? "정답 1 · 계좌 중복"
    : el("noid").checked
      ? "정답 2 · 본인 확인 번호 누락"
      : "정답 0 · 승인";
}
for (const id of ["duplicate", "noid"]) el(id).onchange = exampleDecision;
exampleDecision();
