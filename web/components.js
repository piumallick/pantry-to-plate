// The six screens from core/ui/catalog.json. Each writes the user's choices back
// into the data model; the buttons send them.
import { h, money } from "./dom.js";

const UNITS = { each: "items", g: "g", kg: "kg", oz: "oz", lb: "lb", ml: "ml", l: "litres", tsp: "tsp", tbsp: "tbsp", fl_oz: "fl oz", cup: "cups" };
const LABELS = { recommended: "Recommended", fastest: "Fastest", cheapest: "Cheapest", fewest_stops: "Fewest stops", pickup: "Pickup", delivery: "Delivery" };

let groups = 0;
const hue = (text) => [...text].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 7);

function art(title, image) {
  if (image) return h("img", { class: "art", src: image, alt: "", loading: "lazy" });
  const node = h("span", { class: "art", "aria-hidden": "true" }, title.slice(0, 1));
  node.style.setProperty("--hue", hue(title));
  return node;
}

function check(row, key, model, label) {
  return h("input", {
    type: "checkbox",
    checked: row[key],
    "aria-label": label,
    onchange: (e) => { row[key] = e.target.checked; model.changed(); },
  });
}

function PantryConfirm(node, model) {
  const items = model.get(node.items);
  const unknown = model.get(node.unknown) ?? [];
  return h("div", { class: "pantry" },
    items.map((row) => {
      const unit = h("select", { "aria-label": `Unit for ${row.name}`, onchange: (e) => { row.unit = e.target.value; } },
        Object.entries(UNITS).map(([value, label]) => h("option", { value, selected: value === (row.unit ?? "each") }, label)));
      return h("div", { class: "row" },
        h("label", { class: "pick" }, check(row, "include", model, `Keep ${row.name}`),
          h("span", {}, row.name, row.note && h("small", {}, row.note))),
        h("input", {
          type: "number", min: "0", step: "any", inputmode: "decimal", placeholder: "amount",
          value: row.amount ?? "", "aria-label": `Amount of ${row.name}`,
          oninput: (e) => {
            const amount = Number(e.target.value);
            row.amount = e.target.value && amount > 0 ? amount : null;
            row.unit = row.amount === null ? null : unit.value;
          },
        }),
        unit);
    }),
    unknown.length > 0 && h("p", { class: "note" }, `I didn't recognise: ${unknown.join(", ")}`));
}

function RecipeCardList(node, model) {
  const name = `recipe-${++groups}`;
  return h("div", { class: "cards", role: "radiogroup" }, model.get(node.recipes).map((recipe) => {
    const meter = h("span", { class: "meter" }, h("i"));
    meter.firstChild.style.width = `${Math.round(recipe.coverage * 100)}%`;
    return h("label", { class: "card" },
      h("input", { type: "radio", name, checked: model.get(node.selected) === recipe.id, onchange: () => model.set(node.selected, recipe.id) }),
      art(recipe.title, recipe.image),
      recipe.source === "generated" && h("span", { class: "badge ai" }, "AI-written"),
      h("strong", {}, recipe.title),
      h("span", { class: "meta" }, `${recipe.time_min} min`),
      meter,
      h("span", { class: recipe.to_buy ? "meta" : "meta good" },
        recipe.to_buy ? `${recipe.to_buy} to buy` : "You have everything"),
      recipe.ingredients && h("ul", { class: "ingredients" }, recipe.ingredients.map((i) => h("li", {}, i))));
  }));
}

function SidesCarousel(node, model) {
  return h("div", { class: "cards" }, model.get(node.sides).map((side) =>
    h("label", { class: "card" },
      h("input", {
        type: "checkbox",
        onchange: (e) => {
          const chosen = new Set(model.get(node.selected));
          e.target.checked ? chosen.add(side.id) : chosen.delete(side.id);
          model.set(node.selected, [...chosen]);
        },
      }),
      art(side.title, side.image),
      h("strong", {}, side.title),
      h("span", { class: "meta" }, `${side.time_min} min`))));
}

function ItemCheck(node, model) {
  const items = model.get(node.items);
  const swaps = model.get(node.swaps);
  return h("div", { class: "checks" },
    items.length > 0 && h("h3", {}, "Tick what you have enough of"),
    items.map((row) => h("label", { class: "row pick" },
      check(row, "have", model, `I have ${row.name}`),
      h("span", {}, h("strong", {}, row.name), h("small", {}, [row.needed && `needs ${row.needed}`, row.why].filter(Boolean).join(" · "))))),
    swaps.length > 0 && h("h3", {}, "Swaps from your kitchen"),
    swaps.map((row) => h("label", { class: "row pick" },
      check(row, "use", model, `Use ${row.use} instead of ${row.name}`),
      h("span", {}, `Use your ${row.use} instead of ${row.name}`))));
}

export function route(option) {
  const delivery = option.fulfillment === "delivery";
  const stops = delivery
    ? [option.store_names[0], "Your door"]
    : ["Home", ...option.store_names, "Home"];
  return h("ol", { class: delivery ? "route delivery" : "route" },
    stops.map((stop) => h("li", { class: stop === "Home" || stop === "Your door" ? "home" : "" }, stop)));
}

function PlanComparison(node, model) {
  const name = `plan-${++groups}`;
  return h("div", { class: "plans", role: "radiogroup" }, model.get(node.options).map((option) => {
    const total = Number(option.price) + Number(option.fee);
    const travel = option.fulfillment === "delivery"
      ? `in about ${Math.round(option.wait_hours)} h`
      : `${option.travel_min} min travel${option.travel_estimated ? " (estimated)" : ""}`;
    return h("label", { class: "plan" },
      h("input", { type: "radio", name, checked: model.get(node.selected) === option.id, onchange: () => model.set(node.selected, option.id) }),
      h("span", { class: "badges" }, option.labels.map((l) => h("span", { class: `badge ${l}` }, LABELS[l] ?? l))),
      h("span", { class: "figures" },
        h("strong", {}, money(total)),
        h("span", {}, travel),
        h("span", { class: option.p_essentials < 0.8 ? "warn" : "" }, `${Math.round(option.p_essentials * 100)}% likely in stock`)),
      route(option),
      option.skipped.length > 0 && h("span", { class: "warn" }, `Not included: ${option.skipped.join(", ")}`),
      h("details", {},
        h("summary", {}, `${option.items.length} item${option.items.length === 1 ? "" : "s"}`),
        h("ul", {}, option.items.map((item) => h("li", {},
          `${item.packs} × ${item.name} · ${money(item.unit_price)} · ${item.store_name}`,
          item.instead_of && h("em", {}, ` (instead of ${item.instead_of})`)))),
        Number(option.fee) > 0 && h("p", { class: "meta" }, `Includes ${money(option.fee)} fee`)));
  }));
}

function CartReview(node, model) {
  const name = `slot-${++groups}`;
  const notice = model.get(node.notice);
  return h("div", { class: "cart" },
    notice && h("p", { class: "notice", role: "alert" }, notice),
    h("table", {}, h("tbody", {}, model.get(node.lines).map((line) => h("tr", {},
      h("td", {}, `${line.packs} × ${line.name}`),
      h("td", {}, money(line.packs * line.unit_price))))),
      h("tfoot", {}, h("tr", {}, h("th", {}, "Total with fees"), h("th", {}, money(model.get(node.total)))))),
    h("h3", {}, "When"),
    h("div", { class: "slots" }, model.get(node.slots).map((slot) => h("label", { class: "slot" },
      h("input", { type: "radio", name, checked: model.get(node.selectedSlot) === slot.id, onchange: () => model.set(node.selectedSlot, slot.id) }),
      h("span", {}, slot.label),
      h("small", {}, Number(slot.fee) ? `${money(slot.fee)} fee` : "free")))));
}

export const COMPONENTS = { PantryConfirm, RecipeCardList, SidesCarousel, ItemCheck, PlanComparison, CartReview };
