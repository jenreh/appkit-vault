// Confirm dialogs, clearing the search, hiding revealed values and copying
// without showing them.
(() => {
  const HIDE_AFTER_MS = 30000;
  const MASK = "••••••••";

  const hide = (slot) => {
    clearTimeout(slot.hideTimer);
    slot.textContent = MASK;
  };
  const hideAll = () => document.querySelectorAll("[data-slot]").forEach(hide);

  window.addEventListener("pagehide", hideAll);

  document.addEventListener("htmx:afterSwap", (event) => {
    const slot = event.target.closest("[data-slot]");
    if (!slot) return;
    clearTimeout(slot.hideTimer);
    slot.hideTimer = setTimeout(() => hide(slot), HIDE_AFTER_MS);
  });

  document.addEventListener("submit", (event) => {
    const message = event.target.dataset.confirm;
    if (message && !window.confirm(message)) event.preventDefault();
  });

  const fetchValue = async (url) => {
    const headers = JSON.parse(document.body.getAttribute("hx-headers") || "{}");
    const response = await fetch(url, { method: "POST", headers });
    if (!response.ok || response.redirected) throw new Error("not available");
    const data = await response.json();
    return new Blob([data.value], { type: "text/plain" });
  };

  document.addEventListener("click", (event) => {
    const clear = event.target.closest("[data-clear]");
    const input = clear?.parentElement.querySelector("input");
    if (!input) return;
    input.value = "";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
  });

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy]");
    if (!button) return;
    const label = button.textContent;
    try {
      // The promise form keeps the user gesture while the value is fetched.
      const item = new ClipboardItem({ "text/plain": fetchValue(button.dataset.copy) });
      await navigator.clipboard.write([item]);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy failed";
    }
    setTimeout(() => (button.textContent = label), 2000);
  });
})();
