{
  // Light, Auto or Dark, kept under the console's own key; theme.js applies it before the page paints.
  const root = document.documentElement;
  const systemDark = matchMedia("(prefers-color-scheme: dark)");
  const applyTheme = () => {
    const chosen = root.getAttribute("data-theme");
    const dark = chosen ? chosen === "dark" : systemDark.matches;
    for (const img of document.querySelectorAll("img[data-light]")) {
      const src = dark ? img.dataset.dark : img.dataset.light;
      img.src = src;
      if (img.parentElement.matches("a")) img.parentElement.href = src;
    }
    for (const b of document.querySelectorAll("[data-theme-value]")) {
      b.setAttribute("aria-pressed", b.dataset.themeValue === (chosen || "system"));
    }
  };
  for (const b of document.querySelectorAll("[data-theme-value]")) {
    b.addEventListener("click", () => {
      const value = b.dataset.themeValue;
      if (value === "system") root.removeAttribute("data-theme");
      else root.setAttribute("data-theme", value);
      try {
        if (value === "system") localStorage.removeItem("ahc.theme");
        else localStorage.setItem("ahc.theme", value);
      } catch { /* private browsing: the choice lasts until the page closes */ }
      applyTheme();
    });
  }
  systemDark.addEventListener("change", applyTheme);
  applyTheme();

  // A screenshot opens full size over the page; Close, Esc or a click anywhere brings the page back.
  const viewer = document.getElementById("viewer");
  const viewerImg = document.getElementById("viewer-img");
  for (const a of document.querySelectorAll(".shot a")) {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      viewerImg.src = a.href;
      viewerImg.alt = a.querySelector("img").alt;
      viewer.showModal();
    });
  }
  viewer.addEventListener("click", () => viewer.close());

  const tabs = [...document.querySelectorAll('[role="tab"]')];
  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      for (const t of tabs) {
        const on = t === tab;
        t.setAttribute("aria-selected", on);
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      }
    });
  }
  if (/Windows/i.test(navigator.userAgent)) document.getElementById("tab-win").click();

  for (const button of document.querySelectorAll(".copy")) {
    button.addEventListener("click", async () => {
      const text = button.parentElement.querySelector("code").textContent;
      try {
        await navigator.clipboard.writeText(text);
        button.textContent = "Copied";
      } catch {
        button.textContent = "Select and copy";
      }
      setTimeout(() => { button.textContent = "Copy"; }, 2000);
    });
  }
}
