// An A2UI 1.0 renderer for what our server sends: components from the standard
// "basic" catalog, one function of our own, and in-place surface updates.
// Styling hooks onto component ids (class "id-<component id>").
import { h } from "./dom.js";

const OURS = "https://pantry-agent.example/a2ui/v1.0/catalog.json";
const BASIC = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json";
// The catalogs this renderer can draw, sent to the server with every message.
export const CATALOGS = [BASIC, OURS];

const keys = (path) => path.split("/").filter(Boolean).map((k) => k.replace(/~1/g, "/").replace(/~0/g, "~"));
// A path without a leading slash is relative to the list item being drawn.
const absolute = (path, scope) => (path.startsWith("/") ? path : `${scope}/${path}`);

// An error in the shape of an A2UI "error" message.
const failure = (code, message, path) => Object.assign(new Error(message), { code, path });

const filled = (v) => !(v === undefined || v === null || v === "" || v === false || (Array.isArray(v) && !v.length));
const inRange = (n, { min, max }) => (min === undefined || n >= min) && (max === undefined || n <= max);
const FUNCTIONS = {
  [BASIC]: {
    required: ({ value }) => filled(value),
    regex: ({ value, pattern }) => new RegExp(pattern, "u").test(String(value ?? "")),
    length: (args) => inRange(String(args.value ?? "").length, args),
    numeric: (args) => inRange(Number(args.value), args),
    and: ({ values }) => values.every(Boolean),
    or: ({ values }) => values.some(Boolean),
    not: ({ value }) => !value,
  },
  [OURS]: { sameChoice: ({ value, expected }) => value?.[0] === expected },
};

let groups = 0;

export function renderSurface(surface, onAction) {
  const components = new Map();
  let data = structuredClone(surface.dataModel);
  let watchers = [];
  let element;

  const get = (path) => keys(path).reduce((d, k) => d?.[k], data);

  function value(spec, scope) {
    if (Array.isArray(spec)) return spec.map((s) => value(s, scope));
    if (!spec || typeof spec !== "object") return spec;
    if ("@path" in spec) return structuredClone(get(absolute(spec["@path"], scope)));
    if ("@call" in spec) {
      const catalog = spec.catalogId ?? surface.catalogId;
      const run = CATALOGS.includes(catalog) && FUNCTIONS[catalog][spec["@call"]];
      if (!run) throw failure("VALIDATION_FAILED", `unknown function ${spec["@call"]}`, "/components");
      return run(value(spec.args, scope));
    }
    return Object.fromEntries(Object.entries(spec).map(([k, v]) => [k, value(v, scope)]));
  }

  function write(path, next) {
    const parts = keys(path);
    const last = parts.pop();
    if (last === undefined) data = next;
    else {
      const parent = parts.reduce((d, k) => (d[k] ??= {}), data);
      if (next === null) delete parent[last];
      else parent[last] = next;
    }
  }

  // Writes what the user typed or ticked, then re-runs the checks.
  function input(binding, scope, next) {
    write(absolute(binding["@path"], scope), next);
    refresh();
  }

  const refresh = () => watchers.forEach((check) => check());

  // Runs a component's @checks now and after every change.
  function checked(node, scope, show) {
    if (!node["@checks"]) return;
    watchers.push(() => {
      const failed = node["@checks"].find((rule) => !value(rule.condition, scope));
      show(failed ? failed.message ?? "Not valid" : "");
    });
  }

  const children = (list, scope) => {
    if (Array.isArray(list)) return list.map((id) => render(id, scope));
    const base = absolute(list.path, scope);
    return (get(base) ?? []).map((_, i) => render(list.componentId, `${base}/${i}`));
  };

  const DRAW = {
    Column: (node, scope) => h("div", {}, children(node.children, scope)),
    Row: (node, scope) => h("div", {}, children(node.children, scope)),
    List: (node, scope) => h("div", {}, children(node.children, scope)),
    Card: (node, scope) => h("div", {}, render(node.child, scope)),
    Divider: () => h("hr", {}),
    Text: (node, scope) => {
      const text = String(value(node.text, scope) ?? "");
      return h(node.id === "title" ? "h2" : "p", { hidden: !text }, text);
    },
    Image: (node, scope) =>
      h("img", { src: value(node.url, scope), alt: value(node.description, scope) ?? "", loading: "lazy" }),
    CheckBox: (node, scope) =>
      h("label", {},
        h("input", {
          type: "checkbox",
          checked: value(node.value, scope),
          onchange: (e) => input(node.value, scope, e.target.checked),
        }),
        h("span", {}, String(value(node.label, scope)))),
    TextField: (node, scope) => {
      const problem = h("small", { class: "problem", role: "alert" });
      const field = h("input", {
        type: "text",
        inputmode: node.variant === "number" ? "decimal" : "text",
        value: value(node.value, scope) ?? "",
        placeholder: value(node.label, scope),
        "aria-label": value(node.label, scope),
        oninput: (e) => input(node.value, scope, e.target.value),
      });
      checked(node, scope, (message) => {
        problem.textContent = message;
        field.setAttribute("aria-invalid", String(Boolean(message)));
      });
      return h("div", {}, field, problem);
    },
    ChoicePicker: (node, scope) => {
      const chosen = value(node.value, scope) ?? [];
      const single = node.variant !== "multipleSelection";
      const label = value(node.label, scope);
      // A long one-of-many list reads better as a drop-down.
      if (single && node.options.length > 5)
        return h("div", {}, h("select", { "aria-label": label, onchange: (e) => input(node.value, scope, [e.target.value]) },
          node.options.map((o) => h("option", { value: o.value, selected: chosen.includes(o.value) }, String(value(o.label, scope))))));
      const name = `choice-${++groups}`;
      return h("fieldset", {}, h("legend", {}, label), node.options.map((o) =>
        h("label", {},
          h("input", {
            type: single ? "radio" : "checkbox",
            name,
            checked: chosen.includes(o.value),
            onchange: (e) => {
              const now = value(node.value, scope) ?? [];
              const next = single ? [o.value] : e.target.checked ? [...now, o.value] : now.filter((v) => v !== o.value);
              input(node.value, scope, next);
            },
          }),
          h("span", {}, String(value(o.label, scope))))));
    },
    Button: (node, scope) => {
      const { name, context } = node.action.event;
      const style = node.variant === "primary" ? "primary" : node.variant === "borderless" ? "ghost" : "";
      const why = h("small", { class: "problem" });
      const button = h("button", {
        type: "button",
        class: `action ${style}`,
        onclick: () => onAction({
          name,
          surfaceId: surface.surfaceId,
          sourceComponentId: node.id,
          timestamp: new Date().toISOString(),
          context: value(context, scope),
        }),
      }, render(node.child, scope));
      checked(node, scope, (message) => {
        button.disabled = Boolean(message);
        button.dataset.locked = message ? "1" : "";
        button.title = message;
        why.textContent = style === "primary" ? message : "";
      });
      return node["@checks"] ? h("span", { class: "checked" }, button, why) : button;
    },
    Modal: (node, scope) => {
      const dialog = h("dialog", {},
        render(node.content, scope),
        h("form", { method: "dialog" }, h("button", {}, "Close")));
      const trigger = h("button", { type: "button", class: "link", onclick: () => dialog.showModal() },
        render(node.trigger, scope));
      return h("div", {}, trigger, dialog);
    },
  };

  function render(id, scope = "") {
    const node = components.get(id);
    if (!node) throw failure("VALIDATION_FAILED", `missing component ${id}`, "/components");
    const catalog = node["@catalogId"] ?? surface.catalogId;
    if (!CATALOGS.includes(catalog)) throw failure("CATALOG_NOT_FOUND", `unknown catalog ${catalog}`);
    const draw = catalog === BASIC && DRAW[node.component];
    if (!draw) throw failure("VALIDATION_FAILED", `unknown component ${node.component}`, `/components/${id}`);
    const drawn = draw(node, scope);
    drawn.classList.add(`id-${id}`, `a2-${node.component}`);
    return drawn;
  }

  function redraw() {
    watchers = [];
    const next = render("root");
    refresh();
    element?.replaceWith(next);
    element = next;
  }

  function add(list) {
    list.forEach((c) => components.set(c.id, c));
  }

  add(surface.components);
  redraw();

  return {
    id: surface.surfaceId,
    get element() { return element; },
    get data() { return data; },
    has: (id) => components.has(id),
    refresh,
    // Applies updateDataModel and updateComponents messages to the screen.
    update(messages) {
      for (const message of messages) {
        if (message.updateComponents) add(message.updateComponents.components);
        const change = message.updateDataModel;
        if (change) write(change.path ?? "/", structuredClone(change.value));
      }
      redraw();
    },
  };
}
