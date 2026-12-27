// The page draws what the server sends. It computes no date, colour or label.

const NAME_COLUMNS = 7; // columns an entry takes: its day and the name beside it
const RELOAD_MS = 60_000;
const UNITS = { days: "Tage", weeks: "Wochen", months: "Monate", years: "Jahre" };
const LEAD_DAYS = { maintenance: 7, inspection: 28, cancellation: 42 };
const UNREACHABLE = "Das Werkzeug ist nicht erreichbar.";

const byId = (id) => document.getElementById(id);
const panel = byId("panel");
const field = (name) => panel.elements.namedItem(name);

let opened = null; // the wall's item shown in the panel; null for a new entry
let loaded; // what the form of an opened entry held when it was filled in
let untouched = ""; // the inputs as last filled in, to tell whether anything was typed
let previewed = 0;
let sending = false;

const LOSES = "Nicht gespeicherte Eingaben gehen verloren.";
const inputs = () =>
  JSON.stringify(
    [...panel.querySelectorAll("input, select, textarea")].map((input) => [
      input.value,
      input.validity.badInput,
    ]),
  );
const typed = () => !panel.hidden && inputs() !== untouched;
const mayDiscard = () => !typed() || window.confirm(`${LOSES} Trotzdem fortfahren?`);
const confirmed = (question) => window.confirm(typed() ? `${question} ${LOSES}` : question);

function element(tag, className, text) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

async function send(method, path, body) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: method === "GET" ? {} : { "Content-Type": "application/json", "X-Haushalt": "1" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const answer = await response.json();
    return { ok: response.ok, answer };
  } catch {
    return { ok: false, answer: { message: UNREACHABLE } };
  }
}

function entryButton(item, mark) {
  const button = element("button", `entry kind-${item.kind} tone-${item.tone}`);
  button.type = "button";
  const label = item.label ? `${item.label}: ${item.title}` : item.title;
  button.title = `${label}, ${item.date_text}`;
  button.append(element("span", "mark", mark), element("span", "name", label));
  button.addEventListener("click", () => openEntry(item));
  return button;
}

// An older date stands in the first row under no day of its own; its mark is wider.
function place(button, day) {
  if (day === null) {
    button.classList.add("older");
    button.style.gridColumn = `1 / span ${NAME_COLUMNS + 1}`;
    return;
  }
  // Near the month's end the name stands left of the day.
  const before = day + NAME_COLUMNS - 1 > 31;
  button.classList.toggle("before", before);
  const start = before ? day - NAME_COLUMNS + 1 : day;
  button.style.gridColumn = `${start} / span ${NAME_COLUMNS}`;
}

function monthRow(month, today) {
  const row = element("div", "row month");
  const days = element("div", "days");
  for (const item of month.items) {
    const button = entryButton(item, item.mark);
    place(button, item.day);
    days.append(button);
  }
  if (today) {
    const line = element("div", "today");
    line.style.left = `${((today.day - 0.5) / 31) * 100}%`;
    days.append(line);
  }
  const count = element("span", "count", String(month.items.length));
  count.classList.toggle("many", month.items.length >= 3);
  row.append(element("span", "label", month.label), days, count);
  return row;
}

function tile(item) {
  const button = element("button", `tile kind-${item.kind} tone-${item.tone}`);
  button.type = "button";
  button.append(element("strong", "", item.countdown), element("span", "", item.title));
  button.addEventListener("click", () => openEntry(item));
  return button;
}

function render(wall) {
  byId("problems").replaceChildren(...wall.problems.map((p) => element("p", "", p.text)));
  const readable = wall.months.length > 0;
  byId("empty").hidden = !(readable && wall.empty);
  byId("content").hidden = !readable || wall.empty;
  byId("add").hidden = !readable || wall.empty;
  const items = [...wall.months.flatMap((month) => month.items), ...wall.beyond];
  byId("tiles").replaceChildren(...items.slice(0, 4).map(tile));
  byId("planner").replaceChildren(
    ...wall.months.map((month, index) => monthRow(month, index === 0 ? wall.today : null)),
  );
  byId("later").hidden = wall.beyond.length === 0;
  byId("later-entries").replaceChildren(
    ...wall.beyond.map((item) => entryButton(item, item.date_text)),
  );
}

async function load() {
  const { ok, answer } = await send("GET", "/api/wall");
  if (ok) render(answer);
  else byId("problems").replaceChildren(element("p", "", answer.message));
}

function showFields() {
  const contract = field("kind").value === "cancellation";
  for (const part of panel.querySelectorAll(".repeat")) part.hidden = contract;
  for (const part of panel.querySelectorAll(".contract")) part.hidden = !contract;
  field("lead_days").placeholder = String(LEAD_DAYS[field("kind").value]);
}

function show(item) {
  opened = item;
  panel.reset();
  byId("heading").textContent = item ? item.title : "Neuer Eintrag";
  byId("summary").textContent = item
    ? [item.kind_label, item.label, item.countdown, item.date_text].filter(Boolean).join(" · ")
    : "";
  byId("message").textContent = "";
  byId("preview").textContent = "";
  byId("tick").hidden = !item?.can.includes("tick");
  byId("cancel").hidden = !item?.can.includes("cancel");
  byId("delete").hidden = !item?.can.includes("delete");
  field("kind").disabled = Boolean(item);
  const colours = { soon: "#f2b33d", overdue: "#e5484d" };
  const frame = item ? (colours[item.tone] ?? `var(--${item.kind})`) : "#8f9bab";
  panel.style.setProperty("--frame", frame);
  panel.hidden = false;
}

function openNew() {
  if (!mayDiscard()) return;
  show(null);
  showFields();
  untouched = inputs();
  field("title").focus();
}

async function openEntry(item) {
  const { ok, answer } = await send("GET", `/api/entries/${item.ref.entry}`);
  if (!ok) {
    await load();
    return;
  }
  // Asked only now: something may have been typed while the answer was on its way.
  if (!mayDiscard()) return;
  show(item);
  for (const name of ["kind", "title", "note", "lead_days"]) field(name).value = answer[name];
  if (answer.kind === "cancellation") {
    field("contract_end").value = answer.contract_end;
    fillSpan("notice", answer.notice);
    fillSpan("renewal", answer.renewal ?? { n: 0, unit: "months" });
  } else {
    field("first_due").value = answer.first_due;
    fillSpan("every", answer.every);
    field("mode").value = answer.mode;
  }
  showFields();
  loaded = draft();
  untouched = inputs();
  preview();
}

function fillSpan(name, span) {
  field(`${name}_n`).value = span.n;
  field(`${name}_unit`).value = span.unit;
}

// What the browser cannot read is not left out: the server gets it and says that it is no number.
function number(name) {
  if (field(name).validity.badInput) return "?";
  return field(name).value === "" ? null : Number(field(name).value);
}
const span = (name) => ({ n: number(`${name}_n`), unit: field(`${name}_unit`).value });

function draft() {
  const kind = field("kind").value;
  const common = {
    kind,
    title: field("title").value,
    note: field("note").value,
    lead_days: number("lead_days"),
  };
  if (kind === "cancellation") {
    return {
      ...common,
      contract_end: field("contract_end").value,
      notice: span("notice"),
      // Only 0 means no renewal; an emptied field does not.
      renewal: number("renewal_n") === 0 ? null : span("renewal"),
    };
  }
  return {
    ...common,
    first_due: field("first_due").value,
    every: span("every"),
    mode: field("mode").value,
  };
}

async function preview() {
  previewed += 1;
  const asked = previewed;
  const body = opened ? { ...draft(), entry: opened.ref.entry, was: loaded } : draft();
  const { ok, answer } = await send("POST", "/api/preview", body);
  if (asked === previewed) byId("preview").textContent = ok ? answer.text : "";
}

function hide() {
  panel.hidden = true;
  opened = null;
}

function close() {
  if (mayDiscard()) hide();
}

// `allowed` may still ask before the write goes out.
async function act(method, path, body, allowed = () => true) {
  if (sending) return; // the second click of a double click
  sending = true;
  if (await allowed()) {
    const { ok, answer } = await send(method, path, body);
    if (ok) {
      hide();
      render(answer);
    } else {
      byId("message").textContent = answer.message;
    }
  }
  sending = false;
}

// Saving a change can end a contract: the server says so, and then the page asks first.
function save(entry) {
  const body = { ...draft(), was: loaded };
  act("PUT", `/api/entries/${entry}`, body, async () => {
    const { ok, answer } = await send("POST", "/api/preview", { ...body, entry });
    // What cannot be previewed, the save itself refuses and says why.
    if (!ok || !answer.ends) return true;
    return window.confirm(`${answer.text} Trotzdem speichern? Das lässt sich nicht zurücknehmen.`);
  });
}

for (let day = 1; day <= 31; day += 1) byId("days").append(element("span", "", String(day)));
for (const select of panel.querySelectorAll("select.unit")) {
  select.append(...Object.entries(UNITS).map(([value, text]) => new Option(text, value)));
}
const defaults = { every_unit: "years", notice_unit: "months", renewal_unit: "months" };
const numbers = { every_n: "1", notice_n: "3", renewal_n: "12" };
for (const [name, value] of Object.entries(defaults)) {
  for (const option of field(name).options) option.defaultSelected = option.value === value;
}
for (const [name, value] of Object.entries(numbers)) field(name).defaultValue = value;

byId("first").addEventListener("click", openNew);
byId("add").addEventListener("click", openNew);
byId("close").addEventListener("click", close);
byId("tick").addEventListener("click", () => {
  const question = `„${opened.title}“ abhaken? Der Vertrag verlängert sich nicht: Der Eintrag ist damit erledigt und verschwindet. Das lässt sich nicht zurücknehmen.`;
  if (opened.ends ? confirmed(question) : mayDiscard()) act("POST", "/api/tick", opened.ref);
});
byId("cancel").addEventListener("click", () => {
  const question = `„${opened.title}“ als gekündigt markieren? Das lässt sich nicht zurücknehmen.`;
  if (confirmed(question)) act("POST", `/api/entries/${opened.ref.entry}/cancel`);
});
byId("delete").addEventListener("click", () => {
  const question = `„${opened.title}“ wirklich löschen? Das lässt sich nicht zurücknehmen.`;
  if (confirmed(question)) act("DELETE", `/api/entries/${opened.ref.entry}`);
});
panel.addEventListener("submit", (event) => {
  event.preventDefault();
  if (opened) save(opened.ref.entry);
  else act("POST", "/api/entries", draft());
});
panel.addEventListener("input", () => {
  showFields();
  preview();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") close();
});
window.addEventListener("focus", load);
setInterval(load, RELOAD_MS);
load();
