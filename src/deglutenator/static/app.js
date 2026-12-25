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

// Times are written in UTC on the server, so show them in the reader's own time zone.
const localTimes = (root) =>
  root.querySelectorAll("time").forEach((item) => {
    const day = new Date(item.dateTime);
    const today = day.toDateString() === new Date().toDateString();
    item.textContent = day.toLocaleString([], today ? { timeStyle: "short" } : { dateStyle: "medium", timeStyle: "short" });
  });
localTimes(document);

// The menu's "running" label. It's hidden whenever the page can't tell, so it never claims something untrue.
const label = document.querySelector("nav .on");
const showLabel = (on) => label && (label.hidden = !on);

// Recipe tests: keep the page current while a run is going, and say so if that stops working.
const tests = byId("tests");
if (tests) {
  const says = byId("t-says");
  const running = byId("t-state").textContent;
  // `title` is for when the page can't tell what is happening, so it doesn't go on saying "Running now".
  const fresh = (title, ...news) => {
    tests.classList.toggle("lost", Boolean(title));
    showLabel(!title);
    byId("t-state").textContent = title || running;
    byId("t-fresh").replaceChildren(...news);
    if (title && says.textContent !== title) says.textContent = title;
    if (!title) says.textContent = "";
  };
  const live = ["t-now", "t-stats", "t-left"];
  const update = async () => {
    const answer = await fetch("/tests", { signal: AbortSignal.timeout(10000) });
    if (!answer.ok) throw new Error(answer.status);
    const page = new DOMParser().parseFromString(await answer.text(), "text/html");
    const next = page.getElementById("tests");
    if (!next) {
      const door = Object.assign(document.createElement("a"), { href: "/", textContent: "Sign in again" });
      fresh("You're signed out", "The tests may have stopped. What finished is saved. ", door, " to check.");
      return false;
    }
    localTimes(next);
    if (next.dataset.state !== tests.dataset.state) {
      tests.replaceChildren(...next.childNodes);
      tests.dataset.state = next.dataset.state;
      showLabel(false);
      says.textContent = byId("t-state").textContent;
      return false;
    }
    live.forEach((id) => byId(id).replaceChildren(...next.querySelector(`#${id}`).childNodes));
    byId("t-bar").value = next.querySelector("#t-bar").value;
    const open = byId("t-good")?.open;
    if (byId("t-results").textContent !== next.querySelector("#t-results").textContent) {
      byId("t-results").replaceChildren(...next.querySelector("#t-results").childNodes);
      if (byId("t-good")) byId("t-good").open = Boolean(open);
    }
    fresh("", `Updates by itself. Last checked at ${new Date().toLocaleTimeString()}.`);
    return true;
  };
  const watch = async () => {
    let again = true;
    try {
      again = await update();
    } catch {
      fresh("Can't reach the app", "The count below may be old. The tests may still be going. Trying again every 5 seconds.");
    }
    if (again) setTimeout(watch, 5000);
  };
  if (tests.dataset.state === "running") {
    fresh("", "Updates by itself.");
    setTimeout(watch, 2000);
  }
  tests.addEventListener("submit", (event) => {
    const button = event.submitter;
    setTimeout(() => {
      button.disabled = true;
      button.textContent = button.dataset.wait;
    });
  });
} else if (label) {
  // Any other page: check now and then that the tests are still running.
  const check = async () => {
    let on = false;
    let again = true;
    try {
      const answer = await fetch("/tests", { signal: AbortSignal.timeout(10000) });
      const page = new DOMParser().parseFromString(await answer.text(), "text/html");
      on = Boolean(answer.ok && page.querySelector("nav .on"));
      again = on || !answer.ok;
    } catch {
      // No answer, so the label stays hidden until there is one.
    }
    showLabel(on);
    if (again) setTimeout(check, 15000);
  };
  setTimeout(check, 15000);
}
