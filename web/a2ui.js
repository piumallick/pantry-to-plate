// A small A2UI 1.0 renderer for the parts our server sends: createSurface with the
// basic Column, Text and Button components plus our six (components.js).
import { h } from "./dom.js";
import { COMPONENTS } from "./components.js";

const keys = (path) => path.slice(1).split("/").map((k) => k.replace(/~1/g, "/").replace(/~0/g, "~"));

// The catalogs this renderer can draw, sent to the server with every message.
export const CATALOGS = [
  "https://pantry-agent.example/a2ui/v1.0/catalog.json",
  "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json",
];

// An error in the shape of an A2UI "error" message.
const failure = (code, message, path) => Object.assign(new Error(message), { code, path });

function makeModel(data) {
  const listeners = [];
  const model = {
    data,
    get: (value) => (value?.["@path"] ? keys(value["@path"]).reduce((d, k) => d?.[k], data) : value),
    // Replace every binding inside a button's context with the current values.
    resolve(value) {
      if (value?.["@path"]) return structuredClone(model.get(value));
      if (Array.isArray(value)) return value.map(model.resolve);
      if (value && typeof value === "object")
        return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, model.resolve(v)]));
      return value;
    },
    set(binding, value) {
      const path = keys(binding["@path"]);
      const last = path.pop();
      path.reduce((d, k) => d[k], data)[last] = value;
      model.changed();
    },
    changed: () => listeners.forEach((fn) => fn()),
    subscribe: (fn) => listeners.push(fn),
  };
  return model;
}

export function renderSurface(surface, onAction) {
  const byId = new Map(surface.components.map((c) => [c.id, c]));
  const model = makeModel(structuredClone(surface.dataModel));

  function render(id) {
    const node = byId.get(id);
    if (!node) throw failure("VALIDATION_FAILED", `missing component ${id}`, "/components");
    const catalog = node["@catalogId"] ?? surface.catalogId;
    if (!CATALOGS.includes(catalog)) throw failure("CATALOG_NOT_FOUND", `unknown catalog ${catalog}`);
    if (node.component === "Column")
      return h("div", { class: id === "root" ? "surface" : "column" }, node.children.map(render));
    if (node.component === "Text") {
      const tag = id === "title" ? "h2" : "p";
      return h(tag, { class: id === "why" ? "why" : "" }, String(model.get(node.text) ?? ""));
    }
    if (node.component === "Button") return button(node);
    const draw = COMPONENTS[node.component];
    if (!draw) {
      const path = `/components/${surface.components.indexOf(node)}/component`;
      throw failure("VALIDATION_FAILED", `unknown component ${node.component}`, path);
    }
    return draw(node, model);
  }

  function button(node) {
    const { name, context } = node.action.event;
    const style = name === "cancel_order" || name === "skip_sides" ? "ghost" : name === "change_slot" ? "" : "primary";
    const element = h(
      "button",
      {
        type: "button",
        class: `action ${style}`,
        onclick: () => onAction({
          name,
          surfaceId: surface.surfaceId,
          sourceComponentId: node.id,
          timestamp: new Date().toISOString(),
          context: model.resolve(context),
        }),
      },
      String(model.get(byId.get(node.child).text)),
    );
    // A confirmation is for the time shown on the cart: a different pick must be applied first.
    if (name === "confirm_order" || name === "change_slot") {
      const original = model.data.slot_id;
      const sync = () => {
        const changed = model.data.slot_id !== original;
        element.disabled = name === "confirm_order" ? changed : !changed;
        element.dataset.locked = element.disabled ? "1" : "";
      };
      model.subscribe(sync);
      sync();
    }
    return element;
  }

  return { element: render("root"), main: byId.get("main")?.component, data: model.data };
}
