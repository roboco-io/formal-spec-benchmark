const el = (id) => document.getElementById(id);
const theme = el("theme");
theme.value = document.documentElement.dataset.theme || "system";
theme.onchange = () => {
  document.documentElement.dataset.theme = theme.value;
  try {
    localStorage.setItem("roboco-spec-theme", theme.value);
  } catch {}
};
