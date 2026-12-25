// The pages work without this file. It adds a busy message, one-step photo upload, copy, print and screen-on.
const byId = (id) => document.getElementById(id);
const form = byId("recipe");
if (form) {
  const read = byId("read");
  const busy = byId("busy");
  const says = byId("busy-text");
  const lines = [
    "This can take a minute or two.",
    "Working out what every ingredient does.",
    "Checking your pan and batch size.",
    "Picking the right method for this dish.",
    "Adding up the amounts in every step.",
  ];
  let timer;
  read.hidden = true;
  byId("photo").addEventListener("change", (event) => event.target.files.length && form.requestSubmit(read));
  const count = form.elements.count;
  const askCount = () => (count.required = ["servings", "pieces"].includes(form.elements.size.value));
  form.addEventListener("change", askCount);
  askCount();
  form.addEventListener("submit", (event) => {
    const button = event.submitter || byId("go");
    let turn = 0;
    const next = () => (says.textContent = `${button.dataset.busy}. ${lines[turn++ % lines.length]}`);
    busy.hidden = false;
    next();
    if (button.id === "go") timer = setInterval(next, 9000);
    form.classList.add("working");
    // Disabled after the form data is collected, so the browser still sends it.
    setTimeout(() => form.querySelectorAll("button").forEach((item) => (item.disabled = true)));
  });
  // Coming back with the browser's Back button restores the page as it was, so undo the busy state.
  addEventListener("pageshow", () => {
    clearInterval(timer);
    busy.hidden = true;
    says.textContent = "";
    form.classList.remove("working");
    form.querySelectorAll("button").forEach((item) => (item.disabled = false));
    askCount();
  });
}
const result = byId("result");
if (result) result.focus();
byId("print")?.addEventListener("click", () => print());
byId("copy")?.addEventListener("click", async () => {
  const stats = [...result.querySelectorAll(".stats div")].map(
    (item) => `${item.querySelector("dt").textContent}: ${item.querySelector("dd").textContent}`,
  );
  const rest = [...result.querySelectorAll(".cook h3, .cook li")].map((node) => {
    const copy = node.cloneNode(true);
    copy.querySelectorAll("small").forEach((note) => note.remove());
    const text = copy.textContent.trim();
    if (node.tagName === "H3") return `\n${text}`;
    return node.closest(".steps") ? `${[...node.parentNode.children].indexOf(node) + 1}. ${text}` : text;
  });
  const text = [result.querySelector("h2").textContent, ...stats, ...rest].join("\n");
  try {
    await navigator.clipboard.writeText(text);
    byId("copied").textContent = "Copied";
  } catch {
    byId("copied").textContent = "Your browser blocked copying. Select the text instead.";
  }
});
const awake = byId("awake");
if (awake && "wakeLock" in navigator) {
  let lock;
  awake.hidden = false;
  const show = (on) => {
    awake.setAttribute("aria-pressed", on);
    awake.textContent = on ? "Screen stays on" : "Keep the screen on";
  };
  const hold = async () => {
    lock = await navigator.wakeLock.request("screen").catch(() => undefined);
    show(Boolean(lock));
  };
  awake.addEventListener("click", async () => {
    if (!lock) return hold();
    await lock.release();
    lock = undefined;
    show(false);
  });
  // The browser drops the lock when the page is hidden, so take it again on return.
  document.addEventListener("visibilitychange", () => lock && document.visibilityState === "visible" && hold());
}
