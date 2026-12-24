// The pages work without this file. It adds a busy message, one-step photo upload, copy and print.
const byId = (id) => document.getElementById(id);
const form = byId("recipe");
if (form) {
  const read = byId("read");
  read.hidden = true;
  byId("photo").addEventListener("change", (event) => event.target.files.length && form.requestSubmit(read));
  form.addEventListener("submit", (event) => {
    const button = event.submitter || byId("go");
    byId("busy").textContent = `${button.dataset.busy}. This can take a minute or two.`;
    form.classList.add("working");
    // Disabled after the form data is collected, so the browser still sends it.
    setTimeout(() => form.querySelectorAll("button").forEach((item) => (item.disabled = true)));
  });
  // Coming back with the browser's Back button restores the page as it was, so undo the busy state.
  addEventListener("pageshow", () => {
    byId("busy").textContent = "";
    form.classList.remove("working");
    form.querySelectorAll("button").forEach((item) => (item.disabled = false));
  });
}
const result = byId("result");
if (result) result.focus({ preventScroll: matchMedia("(min-width: 761px)").matches });
byId("print")?.addEventListener("click", () => print());
byId("copy")?.addEventListener("click", async () => {
  const lines = [result.querySelector("h2"), ...result.querySelectorAll(".meta:first-of-type, h3, li")]
    .filter((node) => !node.closest("details"))
    .map((node) => {
      const copy = node.cloneNode(true);
      copy.querySelectorAll("small").forEach((note) => note.remove());
      const text = copy.textContent.trim();
      return node.tagName === "H3" ? `\n${text}` : text;
    });
  try {
    await navigator.clipboard.writeText(lines.join("\n"));
    byId("copied").textContent = "Copied";
  } catch {
    byId("copied").textContent = "Your browser blocked copying. Select the text instead.";
  }
});
