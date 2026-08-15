const state = {
  all: [],
  matches: [],
  selected: null,
  askFilters: null,
  regs: { rs1: "0x7F7F7F7F", rs2: "0x01010101", rd: "0x00000000", xlen: "32" },
};

const $ = (id) => document.getElementById(id);

const EXAMPLES = [
  "saturating 16-bit adds that write vxsat",
  "RV32 widening multiply-accumulate",
  "unsigned narrowing clip with rounding",
  "instructions that use even-odd register pairs",
  "byte-element absolute difference",
];

function prettyOp(op) {
  return op.replaceAll("_", " ");
}

function badges(inst) {
  const items = [
    inst.xlen,
    inst.element_width_bits ? `${inst.element_width_bits}-bit` : "XLEN",
    prettyOp(inst.operation_type),
    inst.signedness,
  ];
  if (inst.saturating) items.push("saturating");
  if (inst.uses_vxsat) items.push("vxsat");
  if (inst.rounding) items.push("rounding");
  if (inst.widening) items.push("widening");
  if (inst.narrowing) items.push("narrowing");
  if (inst.accumulating) items.push("accumulating");
  if (inst.register_pair) items.push("reg pair");
  if (inst.q_format) items.push("Q-format");
  if (inst.averaging) items.push("averaging");
  if (inst.has_immediate) items.push("imm");
  return items;
}

function applyFiltersToForm(filters) {
  if (!filters) return;
  $("f-text").value = filters.text || "";
  $("f-op").value = filters.operation_type || "";
  $("f-width").value = filters.element_width_bits || "";
  $("f-xlen").value = filters.xlen || "";
  $("f-sign").value = filters.signedness || "";
  document.querySelectorAll("[data-bool]").forEach((el) => {
    el.checked = filters[el.dataset.bool] === true;
  });
}

function currentFilters() {
  const filters = {};
  const text = $("f-text").value.trim();
  const op = $("f-op").value;
  const width = $("f-width").value;
  const xlen = $("f-xlen").value;
  const sign = $("f-sign").value;
  if (text) filters.text = text;
  if (op) filters.operation_type = op;
  if (width) filters.element_width_bits = Number(width);
  if (xlen) filters.xlen = xlen;
  if (sign) filters.signedness = sign;
  document.querySelectorAll("[data-bool]").forEach((el) => {
    if (el.checked) filters[el.dataset.bool] = true;
  });
  return filters;
}

async function postJSON(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const detail = data && data.detail;
    throw new Error(typeof detail === "string" ? detail : text || res.statusText);
  }
  return data;
}

function renderList() {
  $("count").textContent = `${state.matches.length} shown`;
  $("list").innerHTML = state.matches
    .map((inst) => {
      const active = state.selected && state.selected.id === inst.id ? "active" : "";
      const width = inst.element_width_bits ? `${inst.element_width_bits}b` : "XLEN";
      return `<li class="${active}" data-id="${inst.id}">
        <span class="mnem">${inst.mnemonic}</span>
        <span class="sub">${inst.xlen} · ${prettyOp(inst.operation_type)} · ${width}</span>
      </li>`;
    })
    .join("");
  $("list").querySelectorAll("li").forEach((li) => {
    li.addEventListener("click", () => {
      state.selected = state.matches.find((i) => i.id === li.dataset.id);
      renderList();
      renderDetail();
    });
  });
}

function renderDetail() {
  const root = $("detail");
  const inst = state.selected;
  if (!inst) {
    root.innerHTML = `<p class="placeholder">Select an instruction to inspect its extracted architectural properties and Sail semantics.</p>
      <div class="examples">${EXAMPLES.map((q) => `<button type="button" data-q="${q}">${q}</button>`).join("")}</div>`;
    root.querySelectorAll("button[data-q]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("ask-input").value = btn.dataset.q;
        ask(btn.dataset.q);
      });
    });
    return;
  }
  const hot = new Set(["saturating", "vxsat", "Q-format"]);
  const xlenChoice = inst.xlen === "both"
    ? `<label class="xlen-pick">XLEN
        <select id="sim-xlen">
          <option value="32"${state.regs.xlen === "32" ? " selected" : ""}>32</option>
          <option value="64"${state.regs.xlen === "64" ? " selected" : ""}>64</option>
        </select>
      </label>`
    : "";
  const similar = compareCandidates(inst);
  const defaultCmp = similar[0];
  const cmpOptions = similar
    .slice(0, 12)
    .map((i) => `<option value="${escapeAttr(i.id)}">${escapeHtml(i.mnemonic)} · ${i.xlen}</option>`)
    .join("");
  const allOptions = state.all
    .filter((i) => i.id !== inst.id)
    .map((i) => `<option value="${escapeAttr(i.id)}">${escapeHtml(i.mnemonic)} · ${i.xlen}</option>`)
    .join("");
  root.innerHTML = `
    <h2>${inst.mnemonic}</h2>
    <p class="prose">${inst.description}</p>
    <div class="badges">${badges(inst)
      .map((b) => `<span class="badge${hot.has(b) ? " hot" : ""}">${b}</span>`)
      .join("")}</div>
    <dl class="kv">
      <dt>Privilege</dt><dd>${inst.privilege}</dd>
      <dt>Exceptions</dt><dd>${inst.exception_behavior}</dd>
      <dt>Side effects</dt><dd>${inst.side_effects.join(", ") || "none"}</dd>
      <dt>Operands</dt><dd>${inst.operands.join(", ")}</dd>
      <dt>Semantics</dt><dd>${inst.semantics_kind}</dd>
      <dt>Source</dt><dd>${inst.source_file}:${inst.source_line_start}–${inst.source_line_end}</dd>
    </dl>
    ${renderEncoding(inst.encoding)}
    <div class="try">
      <h3>Try this instruction</h3>
      <p class="meta">Type hex (0x…) or decimal. Perform runs it. Overflow example fills values that should saturate.</p>
      <div class="regs">
        <label>rs1 <input id="sim-rs1" spellcheck="false" value="${escapeAttr(state.regs.rs1)}" /></label>
        <label>rs2 <input id="sim-rs2" spellcheck="false" value="${escapeAttr(state.regs.rs2)}" /></label>
        <label>rd <input id="sim-rd" spellcheck="false" value="${escapeAttr(state.regs.rd)}" /></label>
      </div>
      <div class="try-actions">
        ${xlenChoice}
        <button type="button" id="sim-go">Perform</button>
        <button type="button" id="sim-overflow" class="ghost-inline">Load overflow example</button>
      </div>
      <div id="perform-out" class="perform-out"></div>
    </div>
    <div class="try">
      <h3>Compare with another instruction</h3>
      <p class="meta">Same rs1 / rs2 / rd on both. Similar instructions are listed first.</p>
      <div class="try-actions">
        <select id="cmp-id">
          <optgroup label="Similar">${cmpOptions || "<option disabled>None</option>"}</optgroup>
          <optgroup label="All">${allOptions}</optgroup>
        </select>
        <button type="button" id="cmp-go">Compare and run both</button>
      </div>
      <div id="cmp-out" class="perform-out"></div>
    </div>
    <h3>Sail / spec notes</h3>
    <pre class="sail">${escapeHtml(inst.sail || "(no Sail body in this subset)")}</pre>
  `;
  if (defaultCmp) $("cmp-id").value = defaultCmp.id;
  const saveRegs = () => {
    state.regs.rs1 = $("sim-rs1").value;
    state.regs.rs2 = $("sim-rs2").value;
    state.regs.rd = $("sim-rd").value;
    const xlenEl = $("sim-xlen");
    if (xlenEl) state.regs.xlen = xlenEl.value;
  };
  ["sim-rs1", "sim-rs2", "sim-rd", "sim-xlen"].forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener("change", saveRegs);
  });
  $("sim-go").addEventListener("click", () => runPerform(inst));
  $("sim-overflow").addEventListener("click", () => loadOverflow(inst));
  $("cmp-go").addEventListener("click", () => runCompare(inst));
}

function escapeHtml(s) {
  return s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

function escapeAttr(s) {
  return escapeHtml(s).replaceAll('"', "&quot;");
}

function renderEncoding(enc) {
  if (!enc || !enc.fields || !enc.fields.length) {
    return `<div class="enc-wrap"><h3>Encoding</h3><p class="meta">No LLVM Base P encoding found for this name yet.</p></div>`;
  }
  const fields = [...enc.fields].sort((a, b) => b.hi - a.hi);
  const cells = fields
    .map((f) => {
      const range = f.hi === f.lo ? `${f.hi}` : `${f.hi}:${f.lo}`;
      const bits = String(f.bits);
      const named = !/^[01]+$/.test(f.name);
      const val = named && bits !== f.name ? `<span class="enc-val">${escapeHtml(bits)}</span>` : "";
      const label = named ? f.name : bits;
      const kind = named ? "var" : "fixed";
      return `<div class="enc-field enc-${kind}" style="flex:${f.width} 1 0" title="${escapeAttr(f.name)} [${range}] = ${escapeAttr(bits)}">
        <span class="enc-range">${range}</span>
        <span class="enc-name">${escapeHtml(label)}</span>
        ${val}
      </div>`;
    })
    .join("");
  return `<div class="enc-wrap">
    <h3>Encoding</h3>
    <p class="meta">${escapeHtml(enc.format)} · ${escapeHtml(enc.opcode_name)} · example ${escapeHtml(enc.example_hex)} · ${escapeHtml(enc.source || "")}</p>
    <div class="enc-bar" aria-label="32-bit instruction encoding, bit 31 on the left">${cells}</div>
    <p class="enc-ends"><span>31</span><span>0</span></p>
  </div>`;
}

function laneCell(cell) {
  if (!cell) return "";
  if (cell.signedness === "unsigned" || cell.signedness === "shift") return cell.hex;
  return `${cell.hex} (${cell.signed})`;
}

function chosenXlen(inst) {
  const xlenEl = $("sim-xlen");
  if (xlenEl) return Number(xlenEl.value);
  if (inst.xlen === "RV64") return 64;
  return 32;
}

function compareCandidates(inst) {
  return state.all
    .filter((i) => i.id !== inst.id)
    .map((i) => {
      let score = 0;
      if (i.operation_type === inst.operation_type) score += 8;
      if (i.element_width_bits === inst.element_width_bits) score += 4;
      if (i.saturating !== inst.saturating) score += 3;
      if (i.xlen === inst.xlen) score += 2;
      if (i.signedness === inst.signedness) score += 1;
      return { i, score };
    })
    .sort((a, b) => b.score - a.score || a.i.mnemonic.localeCompare(b.i.mnemonic))
    .map((row) => row.i);
}

function compactCell(cell) {
  if (!cell) return "00";
  if (cell.compact) return cell.compact;
  const hex = (cell.hex || "0").replace(/^0x/i, "");
  return hex.slice(-Math.max(2, Math.ceil((cell.bits || 8) / 4)));
}

function renderLaneStrips(lanes) {
  if (!lanes || !lanes.length) return "";
  const row = (label, key, useSat) => {
    const chips = lanes
      .map((ln) => {
        const sat = useSat && ln.saturated;
        return `<span class="lane-chip${sat ? " sat" : ""}" title="lane ${ln.lane}${sat ? " saturated" : ""}">${compactCell(ln[key])}</span>`;
      })
      .join("");
    return `<div class="lane-row"><span class="lane-lab">${label}</span><div class="lane-strip">${chips}</div></div>`;
  };
  return `<div class="lane-panel">
    ${row("rs1", "rs1", false)}
    ${row("rs2", "rs2", false)}
    ${row("rd", "rd", true)}
    <p class="meta">Each box is one packed lane (low lane on the left). Red means that lane saturated.</p>
  </div>`;
}

function renderRunCard(data) {
  if (data.error) {
    return `<p class="perform-out error">${escapeHtml(data.error)}</p>`;
  }
  const regs = data.registers;
  const lanes = (data.lanes || [])
    .map(
      (ln) =>
        `<tr class="${ln.saturated ? "sat-row" : ""}"><td>${ln.lane}</td><td>${laneCell(ln.rs1)}</td><td>${laneCell(ln.rs2)}</td><td>${laneCell(ln.rd)}</td><td>${ln.saturated ? "yes" : ""}</td></tr>`
    )
    .join("");
  return `
    <p>${escapeHtml(data.note || "")} vxsat = <strong>${data.vxsat}</strong></p>
    <div class="reg-after">
      <div class="reg-box"><span class="k">rs1 (unchanged)</span><span class="v">${regs.rs1.hex}</span></div>
      <div class="reg-box"><span class="k">rs2 (unchanged)</span><span class="v">${regs.rs2.hex}</span></div>
      <div class="reg-box updated"><span class="k">rd (written)</span><span class="v">${regs.rd.hex}</span></div>
    </div>
    ${renderLaneStrips(data.lanes)}
    ${
      lanes
        ? `<table class="lanes"><thead><tr><th>lane</th><th>rs1</th><th>rs2</th><th>rd</th><th>sat</th></tr></thead><tbody>${lanes}</tbody></table>`
        : ""
    }
  `;
}

async function runPerform(inst) {
  const out = $("perform-out");
  state.regs.rs1 = $("sim-rs1").value;
  state.regs.rs2 = $("sim-rs2").value;
  state.regs.rd = $("sim-rd").value;
  const xlenEl = $("sim-xlen");
  if (xlenEl) state.regs.xlen = xlenEl.value;
  const body = {
    id: inst.id,
    rs1: state.regs.rs1,
    rs2: state.regs.rs2,
    rd: state.regs.rd,
    xlen: chosenXlen(inst),
  };
  out.classList.remove("error");
  out.textContent = "Running…";
  try {
    const data = await postJSON("/api/perform", body);
    $("sim-rd").value = data.registers.rd.hex;
    state.regs.rd = data.registers.rd.hex;
    out.innerHTML = renderRunCard(data);
  } catch (err) {
    out.classList.add("error");
    out.textContent = String(err).replace(/^Error:\s*/, "");
  }
}

async function loadOverflow(inst) {
  const out = $("perform-out");
  out.classList.remove("error");
  out.textContent = "Finding an overflow example…";
  try {
    const data = await postJSON("/api/example/overflow", { id: inst.id, xlen: chosenXlen(inst) });
    $("sim-rs1").value = data.rs1;
    $("sim-rs2").value = data.rs2;
    $("sim-rd").value = data.rd;
    state.regs.rs1 = data.rs1;
    state.regs.rs2 = data.rs2;
    state.regs.rd = data.rd;
    if (data.result && data.result.registers) {
      $("sim-rd").value = data.result.registers.rd.hex;
      state.regs.rd = data.result.registers.rd.hex;
      out.innerHTML = `<p>${escapeHtml(data.hint)}</p>${renderRunCard(data.result)}`;
    } else {
      out.textContent = data.hint;
    }
  } catch (err) {
    out.classList.add("error");
    out.textContent = String(err).replace(/^Error:\s*/, "");
  }
}

async function runCompare(inst) {
  const out = $("cmp-out");
  const other = $("cmp-id").value;
  if (!other) return;
  state.regs.rs1 = $("sim-rs1").value;
  state.regs.rs2 = $("sim-rs2").value;
  state.regs.rd = $("sim-rd").value;
  out.classList.remove("error");
  out.textContent = "Comparing…";
  try {
    const data = await postJSON("/api/compare", {
      a: inst.id,
      b: other,
      rs1: state.regs.rs1,
      rs2: state.regs.rs2,
      rd: state.regs.rd,
      xlen: chosenXlen(inst),
    });
    const rows = data.properties
      .map(
        (p) =>
          `<tr class="${p.same ? "" : "diff-row"}"><td>${escapeHtml(p.field)}</td><td>${escapeHtml(p.a)}</td><td>${escapeHtml(p.b)}</td></tr>`
      )
      .join("");
    const runA = data.runs[data.a.id];
    const runB = data.runs[data.b.id];
    out.innerHTML = `
      <table class="lanes cmp-table">
        <thead><tr><th>Property</th><th>${escapeHtml(data.a.mnemonic)}</th><th>${escapeHtml(data.b.mnemonic)}</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
      <div class="cmp-runs">
        <div>
          <h3>${escapeHtml(data.a.mnemonic)}</h3>
          ${renderRunCard(runA)}
        </div>
        <div>
          <h3>${escapeHtml(data.b.mnemonic)}</h3>
          ${renderRunCard(runB)}
        </div>
      </div>
    `;
  } catch (err) {
    out.classList.add("error");
    out.textContent = String(err).replace(/^Error:\s*/, "");
  }
}

function renderChips(filters) {
  const box = $("interpreted");
  const entries = Object.entries(filters || {});
  if (!entries.length) {
    box.hidden = true;
    box.innerHTML = "";
    return;
  }
  box.hidden = false;
  box.innerHTML = entries
    .map(([k, v]) => `<span class="chip">${k.replaceAll("_", " ")}: ${v}</span>`)
    .join("");
}

async function applySearch() {
  const data = await postJSON("/api/search", currentFilters());
  state.matches = data.matches;
  if (state.selected && !state.matches.some((i) => i.id === state.selected.id)) {
    state.selected = state.matches[0] || null;
  }
  renderList();
  renderDetail();
}

async function ask(query) {
  const data = await postJSON("/api/ask", { query });
  $("answer").hidden = false;
  $("answer").textContent = data.answer;
  state.askFilters = data.filters;
  applyFiltersToForm(data.filters);
  state.matches = data.matches;
  state.selected = data.matches[0] || null;
  renderChips(data.filters);
  renderList();
  renderDetail();
}

function clearFilters() {
  state.askFilters = null;
  $("ask-input").value = "";
  $("answer").hidden = true;
  $("f-text").value = "";
  $("f-op").value = "";
  $("f-width").value = "";
  $("f-xlen").value = "";
  $("f-sign").value = "";
  document.querySelectorAll("[data-bool]").forEach((el) => {
    el.checked = false;
  });
  renderChips(null);
  applySearch();
}

async function boot() {
  const [meta, catalog] = await Promise.all([
    (await fetch("/api/meta")).json(),
    (await fetch("/api/instructions")).json(),
  ]);
  state.all = catalog.instructions || [];
  const ops = Object.keys(meta.by_operation_type);
  $("f-op").innerHTML += ops
    .map((op) => `<option value="${op}">${prettyOp(op)}</option>`)
    .join("");
  const c = meta.counts;
  $("stats").textContent = `${c.instructions} instructions · ${c.saturating} saturating · ${c.uses_vxsat} vxsat · ${c.rv32_only} RV32-only · ${c.rv64_only} RV64-only`;
  document.querySelectorAll(".filters input, .filters select").forEach((el) => {
    el.addEventListener("input", () => {
      state.askFilters = null;
      applySearch();
    });
    el.addEventListener("change", () => {
      state.askFilters = null;
      applySearch();
    });
  });
  $("clear").addEventListener("click", clearFilters);
  $("ask-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const q = $("ask-input").value.trim();
    if (q) ask(q);
  });
  await applySearch();
}

boot().catch((err) => {
  $("stats").textContent = `Failed to load knowledge base: ${err}`;
});
