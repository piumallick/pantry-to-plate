import { h } from "./dom.js";
import { CATALOGS, renderSurface } from "./a2ui.js";

// A host app overrides these: its own API address, login token and user location.
const config = {
  apiBase: "/api/v1",
  getToken: async () => null,
  locations: [
    { name: "Sample: downtown Chicago", lat: 41.88, lon: -87.64 },
    { name: "Sample: north of downtown", lat: 41.92, lon: -87.65 },
    { name: "Sample: south of downtown", lat: 41.84, lon: -87.63 },
    // Read from the device when picked. The sample stores only cover one area.
    { name: "My current location", device: true, maxMiles: 30 },
  ],
  ...window.PANTRY_CONFIG,
};

const STEPS = ["Pantry", "Recipe", "Sides", "Check", "Stores", "Order"];
// Which step a screen belongs to, by a list component it contains.
const STEP_OF = { pantry: 0, recipes: 1, meals: 1, sides: 2, items: 3, options: 4, lines: 5 };
const CHIPS = [
  "I have 2 lb chicken thighs, some rice and garlic",
  "What can I cook in 30 minutes?",
  "Cook something with rice",
  "Plan my dinners for the week",
  "Add from my recent purchases",
  "Show my saved pantry",
];

const $ = (id) => document.getElementById(id);
let thread, plan, busy = false, latest = null;

function reset() {
  if (busy) return;
  thread = crypto.randomUUID();
  plan = { pantry: [], recipe: null, sides: [], methods: [], option: null, order: null };
  latest = null;
  $("log").replaceChildren(bubble("agent", "Hi! Tell me what's in your kitchen, send a photo, or ask what to cook."));
  steps(-1);
  panel();
  chips();
}

// Suggestions start something new, so they are dimmed and switched off while a screen awaits
// an answer. The left pane keeps its place, so the chat doesn't jump sideways.
function chips() {
  const off = latest !== null;
  $("suggestions").classList.toggle("off", off);
  $("chips").querySelectorAll("button").forEach((b) => { b.disabled = off; });
}

function bubble(who, ...content) {
  return h("div", { class: `msg ${who}` }, ...content);
}

function add(node) {
  $("log").append(node);
  node.scrollIntoView({ behavior: "smooth", block: node.offsetHeight > $("log").clientHeight ? "start" : "nearest" });
  return node;
}

function steps(current) {
  $("steps").replaceChildren(...STEPS.map((name, i) =>
    h("li", { class: i < current ? "done" : i === current ? "now" : "", "aria-current": i === current ? "step" : null }, name)));
}

function route(option) {
  const delivery = option.fulfillment === "delivery";
  const stops = delivery
    ? [option.store_names[0], "Your door"]
    : ["Home", ...option.store_names, "Home"];
  return h("ol", { class: delivery ? "route delivery" : "route" },
    stops.map((stop) => h("li", { class: stop === "Home" || stop === "Your door" ? "home" : "" }, stop)));
}

function method({ title, steps, servings }) {
  return h("details", {}, h("summary", {}, `How to make ${title}`),
    steps.length ? h("ol", {}, steps.map((s) => h("li", {}, s))) : h("p", { class: "meta" }, "No method yet."),
    steps.length > 0 && h("p", { class: "meta" }, `Written for ${servings ?? 4} servings.`));
}

// Lets a shopper say an item wasn't on the shelf, so the store can restock and we guess better.
function shelf(option) {
  return h("details", {}, h("summary", {}, "Couldn't find something?"),
    option.store_names.map((store) => {
      const here = option.items.filter((item) => item.store_name === store);
      const bought = [...new Map(here.map((item) => [item.sku, item])).values()];
      return bought.length > 0 && h("div", {}, h("p", { class: "meta" }, store),
        h("ul", { class: "shelf" }, bought.map((item) => {
      const button = h("button", { type: "button", onclick: async () => {
        button.disabled = true;
        const ok = await api("feedback/not-found", "POST", { store_id: item.store_id, sku: item.sku });
        button.textContent = ok ? "Reported, thanks" : "Try again";
        button.disabled = Boolean(ok);
      } }, "Not on shelf");
      return h("li", {}, h("span", {}, item.name), button);
        })));
    }));
}

// Calls outside the conversation. Returns the response, or null if it failed.
async function api(path, method = "GET", body) {
  try {
    const token = await config.getToken();
    const response = await fetch(`${config.apiBase}/${path}`, {
      method,
      headers: { "Content-Type": "application/json", ...(token && { Authorization: `Bearer ${token}` }) },
      body: body && JSON.stringify(body),
    });
    return response.ok ? response : null;
  } catch {
    return null;
  }
}

function panel() {
  const section = (title, body) => h("section", {}, h("h3", {}, title), body);
  const parts = [
    plan.pantry.length > 0 && section("In your kitchen", h("ul", { class: "tags" }, plan.pantry.map((p) => h("li", {}, p)))),
    plan.recipe && section("Cooking", h("div", {},
      plan.image && h("img", { class: "art", src: plan.image, alt: "" }),
      h("p", {}, [plan.recipe, ...plan.sides].join(" + ")),
      plan.methods.map(method))),
    plan.option && section(plan.option.fulfillment === "in_store" ? "Your trip" : "Your order", h("div", {},
      route(plan.option),
      plan.option.fulfillment === "in_store" && shelf(plan.option),
      plan.option.map_url && h("img", { class: "art", src: plan.option.map_url, alt: "Map of your route" }))),
    plan.order && section("Confirmed", h("p", { class: "good" }, plan.order)),
  ].filter(Boolean);
  $("panel").replaceChildren(h("h2", {}, "Your plan"),
    ...(parts.length ? parts : [h("p", { class: "meta" }, "It fills in as we go.")]));
}

function setActive(screen, active) {
  if (!screen) return;
  screen.element.classList.toggle("stale", !active);
  screen.element.querySelectorAll("input, select, button").forEach((el) => {
    el.disabled = !active || el.dataset.locked === "1";
  });
  if (active) screen.refresh();
}

function remember(action, data, reply) {
  if (action.name === "confirm_pantry") {
    const added = action.context.items.filter((i) => i.include).map((i) => i.name);
    plan.pantry = data.mode === "saved" ? added : [...new Set([...plan.pantry, ...added])];
  } else if (action.name === "pick_recipe") {
    const found = data.recipes.find((r) => r.id === action.context.recipe_id);
    const chosen = found && { ...found, method_steps: found.steps ?? [] };
    const methods = chosen ? [{ title: chosen.title, steps: chosen.method_steps, servings: chosen.servings }] : [];
    plan = { ...plan, recipe: chosen?.title, image: chosen?.image, sides: [], methods, option: null, order: null };
  } else if (action.name === "plan_meals") {
    const chosen = action.context.meals.filter((m) => m.chosen);
    const methods = chosen.map((m) => ({ title: m.title, steps: m.steps, servings: m.servings }));
    plan = { ...plan, recipe: chosen.map((m) => m.title).join(", "), image: null, sides: [], methods, option: null, order: null };
  } else if (action.name === "choose_sides") {
    const chosen = action.context.sides.filter((s) => s.chosen);
    plan.sides = chosen.map((s) => s.title);
    plan.methods = [...plan.methods, ...chosen.map((s) => ({ title: s.title, steps: s.steps }))];
  } else if (action.name === "choose_plan") {
    plan.option = data.options.find((o) => o.id === action.context.option_id);
  } else if (action.name === "confirm_order" && /^Order .+ placed/.test(reply)) {
    plan.order = reply;
  }
  panel();
}

// What an answered screen shrinks to. Empty: nothing was chosen, so it just goes.
function summarize({ name, context }, data) {
  if (name === "confirm_pantry") {
    const kept = context.items.filter((i) => i.include).map((i) => i.name);
    return `In your kitchen: ${kept.join(", ") || "nothing ticked"}`;
  }
  if (name === "pick_recipe") return `Cooking: ${data.recipes.find((r) => r.id === context.recipe_id)?.title}`;
  if (name === "override_allergy") return "";  // the confirmation screen follows
  if (name === "confirm_override") return "Allergy ignored for this recipe, as you chose";
  if (name === "cancel_override") return "Kept your allergy rules";
  if (name === "choose_sides" || name === "skip_sides") {
    const sides = (context.sides ?? []).filter((s) => s.chosen).map((s) => s.title);
    return sides.length ? `On the side: ${sides.join(", ")}` : "No side dish";
  }
  if (name === "plan_meals") {
    const count = context.meals.filter((m) => m.chosen).length;
    return `Planning ${count} dinner${count === 1 ? "" : "s"}`;
  }
  if (name === "check_items") return "Ingredients checked";
  if (name === "choose_plan") {
    const option = data.options.find((o) => o.id === context.option_id);
    const how = { in_store: "Shop in store", pickup: "Pickup", delivery: "Delivery" };
    return `${how[option.fulfillment] ?? option.fulfillment}, $${option.price}`;
  }
  if (name === "confirm_order") return "Order confirmed";
  if (name === "cancel_order") return "Order cancelled";
  return "";  // e.g. a new time: the updated cart replaces this one
}

// Takes an answered screen's options off the chat.
function retire(screen, summary) {
  if (!screen) return;
  if (!summary) return screen.bubble.remove();
  screen.bubble.className = "msg agent chosen";
  screen.bubble.replaceChildren(`\u2713 ${summary}`);
}

async function* events(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();
    for (const block of blocks)
      if (block.startsWith("data: ")) yield JSON.parse(block.slice(6));
  }
}

async function post(path, body) {
  const token = await config.getToken();
  return fetch(`${config.apiBase}/conversations/${thread}/${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "A2UI-Renderer-Capabilities": JSON.stringify({ "1.0": { supportedCatalogIds: CATALOGS } }),
      ...(token && { Authorization: `Bearer ${token}` }),
    },
    body: JSON.stringify(body),
  });
}

// Tells the server a screen couldn't be drawn. The user already has the text version.
function report(surfaceId, error) {
  const { code = "VALIDATION_FAILED", path = "/components", message } = error;
  const detail = { code, surfaceId, message: String(message).slice(0, 200) };
  if (code === "VALIDATION_FAILED") detail.path = path;
  post("actions", { version: "1.0", error: detail }).catch(() => {});
}

// Sends one turn and draws the answer. Returns what happened, or null if it failed.
async function turn(path, body, summary = "") {
  busy = true;
  document.body.classList.add("busy");
  setActive(latest, false);
  const waiting = add(bubble("agent waiting", h("span", { class: "dots" }, h("i"), h("i"), h("i")), h("span", {}, "Sending...")));
  const result = { messages: [], text: "" };
  try {
    const response = await post(path, body);
    if (!response.ok) {
      const why = { 429: "Too many messages. Wait a minute.", 409: "Still working on your last message. Try again in a moment." };
      throw new Error(why[response.status] ?? `The server refused that (${response.status}).`);
    }
    let finished = false;
    for await (const event of events(response)) {
      if (event.type === "progress") waiting.lastChild.textContent = event.text;
      else if (event.type === "a2ui") result.messages.push(event.message);
      else if (event.type === "text") result.text = event.text;
      else if (event.type === "note") result.note = event.text;
      else if (event.type === "error") throw new Error(event.text);
      else if (event.type === "done") finished = true;
    }
    if (!finished) throw new Error("The connection dropped before the answer finished.");
  } catch (error) {
    setActive(latest, true);
    add(bubble("agent error", error.message || "I couldn't reach the server."));
    return null;
  } finally {
    waiting.remove();
    document.body.classList.remove("busy");
    busy = false;
  }
  show(result, summary);
  chips();
  return result;
}

function show({ messages, text, note }, summary) {
  // Only say "confirmed" if it was: a changed cart or a refusal comes back instead.
  if (summary === "Order confirmed" && !/^Order .+ placed/.test(text)) summary = "";
  const updates = [];
  let created = null;
  for (const message of messages) {
    if (message.deleteSurface && message.deleteSurface.surfaceId === latest?.id) {
      retire(latest, summary);
      latest = null;
    } else if (message.createSurface) created = message.createSurface;
    else if ((message.updateDataModel ?? message.updateComponents)?.surfaceId === latest?.id) updates.push(message);
  }
  // With no new screen the text is shown, and it already includes the note.
  if (note && (created || updates.length)) add(bubble("agent", note));
  try {
    if (created) {
      const drawn = renderSurface(created, press);
      latest = Object.assign(drawn, { bubble: add(bubble("agent wide", drawn.element)) });
      const step = Object.keys(STEP_OF).find((id) => drawn.has(id));
      steps(step ? STEP_OF[step] : -1);
      return;
    }
    if (updates.length && latest) {
      latest.update(updates);  // same screen, new contents
      latest.bubble.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
  } catch (error) {
    console.error(error);
    add(bubble("agent", text));  // the server's plain-text version of the screen
    report(created?.surfaceId ?? latest.id, error);
    return;
  }
  setActive(latest, true);  // nothing changed on screen
  add(bubble("agent", text || "Done."));
}

async function press(action) {
  if (busy) return;
  const data = latest.data;
  const result = await turn("actions", { version: "1.0", action }, summarize(action, data));
  if (result) remember(action, data, result.text);
}

let chosenPlace = 0;

// Asks the browser for the position; goes back to the previous choice if it can't be used.
function pickLocation() {
  const index = Number($("location").value);
  const place = config.locations[index];
  const keep = () => { chosenPlace = index; };
  if (!place.device) return keep();
  const refuse = (why) => {
    $("location").value = chosenPlace;
    add(bubble("agent error", why));
  };
  if (!navigator.geolocation) return refuse("This browser can't share a location.");
  navigator.geolocation.getCurrentPosition(
    ({ coords }) => {
      const sample = config.locations[0];
      const east = (coords.longitude - sample.lon) * Math.cos((sample.lat * Math.PI) / 180);
      const away = Math.hypot(coords.latitude - sample.lat, east) * 69;  // miles, roughly
      if (away > place.maxMiles)
        return refuse(`You're about ${Math.round(away)} miles from the sample stores, which are made up and only around Chicago. Using the sample location instead.`);
      Object.assign(place, { lat: coords.latitude, lon: coords.longitude });
      keep();
    },
    () => refuse("I couldn't read your location, so I kept the previous one."),
    { timeout: 10000 },
  );
}

const here = () => {
  const { lat, lon } = config.locations[chosenPlace];
  return { lat, lon };
};

async function say(text) {
  if (busy || !text.trim()) return;
  add(bubble("user", text));
  await turn("messages", { text, location: here() });
}

// Shrinks to a JPEG in the browser. Redrawing also drops hidden details and fixes rotation.
async function toJpeg(file) {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  const canvas = new OffscreenCanvas(bitmap.width * scale, bitmap.height * scale);
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.convertToBlob({ type: "image/jpeg", quality: 0.85 });
}

async function sendPhoto(file) {
  if (busy || !file) return;
  let jpeg;
  try {
    jpeg = await toJpeg(file);
  } catch {
    add(bubble("agent error", "I couldn't open that picture. Try a JPEG or PNG."));
    return;
  }
  const url = URL.createObjectURL(jpeg);
  add(bubble("user", h("img", { src: url, alt: "Your photo", class: "thumb" })));
  const image = await new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.readAsDataURL(jpeg);
  });
  await turn("photos", { image, location: here() });
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  if (busy) return;
  const text = $("text").value;
  $("text").value = "";
  say(text);
});
$("text").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); }
});
$("photo").addEventListener("change", (e) => { sendPhoto(e.target.files[0]); e.target.value = ""; });
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => { e.preventDefault(); sendPhoto(e.dataTransfer.files[0]); });
$("reset").addEventListener("click", reset);
$("erase").addEventListener("click", () => {
  if (busy) return;
  $("confirm-erase").returnValue = "no";  // Escape keeps the data
  $("confirm-erase").showModal();
});
$("confirm-erase").addEventListener("close", async () => {
  if ($("confirm-erase").returnValue !== "yes") return;
  busy = true;
  let done = false;
  try {
    const token = await config.getToken();
    const response = await fetch(`${config.apiBase}/customer`, {
      method: "DELETE",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    done = response.ok;
  } catch {
    // reported below
  }
  busy = false;
  if (done) {
    reset();
    add(bubble("agent", "Your saved data has been deleted."));
  } else {
    add(bubble("agent error", "I couldn't delete your data. Please try again in a moment."));
  }
});
$("settings").addEventListener("click", async () => {
  if (busy) return;
  const response = await api("profile");
  // Never show an empty form for settings we couldn't read: saving it would erase allergies.
  if (!response) return add(bubble("agent error", "I couldn't load your settings. Please try again."));
  const current = await response.json();
  const form = $("preferences-form").elements;
  for (const box of form.avoid) box.checked = current.avoid.includes(box.value);
  form.diet.value = current.diet;
  form.household_size.value = current.household_size ?? "";
  $("preferences").returnValue = "no";  // Escape changes nothing
  $("preferences").showModal();
});
$("preferences").addEventListener("close", async () => {
  if ($("preferences").returnValue !== "save") return;
  const form = $("preferences-form").elements;
  const saved = await api("profile", "PUT", {
    avoid: [...form.avoid].filter((box) => box.checked).map((box) => box.value),
    diet: form.diet.value,
    household_size: Number(form.household_size.value) || null,
  });
  if (!saved) return add(bubble("agent error", "Your settings were NOT saved. Please try again."));
  reset();  // screens already shown were built with the old settings
  add(bubble("agent", "Saved. I'll only suggest food that fits."));
});
$("import").addEventListener("click", () => {
  if (busy) return;
  $("import-recipe").returnValue = "no";
  $("import-recipe").showModal();
});
$("import-recipe").addEventListener("close", async () => {
  if ($("import-recipe").returnValue !== "add") return;
  const form = $("import-form").elements;
  const waiting = add(bubble("agent", "Reading your recipe..."));
  const response = await api("recipes/import", "POST", { text: form.text.value, source_url: form.source_url.value.trim() });
  waiting.remove();
  if (!response) return add(bubble("agent error", "I couldn't add that. Your text is still in the form."));
  const { status, message } = await response.json();
  add(bubble("agent", message));
  if (status === "queued") $("import-form").reset();  // otherwise keep it, to fix and retry
});
$("theme").addEventListener("click", () => {
  const dark = getComputedStyle(document.documentElement).colorScheme === "dark";
  document.documentElement.dataset.theme = dark ? "light" : "dark";
});
$("location").replaceChildren(...config.locations.map((l, i) => h("option", { value: i }, l.name)));
$("location").addEventListener("change", pickLocation);
$("chips").replaceChildren(...CHIPS.map((text) => h("button", { type: "button", class: "chip", onclick: () => say(text) }, text)));
fetch("/dev-info").then((r) => (r.ok ? r.json() : null)).then((info) => {
  if (!info) return;
  $("banner").hidden = false;
  $("banner").textContent = "Local demo: made-up stores, prices and orders." +
    (info.scripted_model ? " A simple stand-in replaces the AI model, so use phrases like the suggestions; it can't see photos." : "");
}).catch(() => {});
reset();
