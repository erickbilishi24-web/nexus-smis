"use strict";
const $app = document.getElementById("app"), $nav = document.getElementById("nav"), $who = document.getElementById("who");
const qs = new URLSearchParams(location.search);
if (qs.get("embed")) document.body.classList.add("embed");
const BASE = window.NEXUS_BASE || "";
let ME = null;
/* Identity is injected server-side by the NEXUS host proxy. The browser never
   stores or sends CBC credentials, tokens, or user/school identity headers. */
function captureIdentity() {}
function identHeaders() { return {}; }


function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
}
const val = (e) => e.value;
function toast(m, bad) { const t = h("div", { class: "toast", style: bad ? "background:#b42318" : "" }, m); document.body.append(t); setTimeout(() => t.remove(), 3500); }
async function api(path, opt = {}) {
  const o = { method: opt.method || "GET", headers: { ...identHeaders() } };
  if (opt.json !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opt.json); }
  if (opt.form) o.body = opt.form;
  const r = await fetch(BASE + path, o);
  if (r.status === 401) { throw new Error("NEXUS session required"); }
  if (opt.raw) { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText); return r; }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(d.error || r.statusText); e.status = r.status; e.data = d; if (d.coverage) e.coverage = d.coverage; throw e; }
  return d;
}
async function download(did, fmt, part) {
  try {
    toast("Preparing " + fmt.toUpperCase() + "…");
    const r = await api(`/api/documents/${did}/export?format=${fmt}${part ? "&part=" + part : ""}`, { raw: true });
    const b = await r.blob(), cd = r.headers.get("Content-Disposition") || "", m = /filename\*?=(?:UTF-8'')?"?([^";]+)/.exec(cd);
    const a = h("a", { href: URL.createObjectURL(b), download: m ? decodeURIComponent(m[1]) : `document.${fmt}` }); document.body.append(a); a.click(); a.remove();
  } catch (e) { toast(e.message, true); }
}
async function pollJob(id, onDone, label) {
  const box = h("div", { class: "card" }, h("b", {}, label || "Working…"), h("div", { class: "mut", id: "jobmsg" }, "Please wait – large files can take a few minutes."));
  $app.prepend(box);
  const t = setInterval(async () => {
    try {
      const j = await api("/api/jobs/" + id);
      if (j.status !== "running") { clearInterval(t); box.remove(); j.status === "done" ? onDone(j.result) : toast("Failed: " + (j.result?.error || "unknown"), true); }
    } catch (e) { clearInterval(t); toast(e.message, true); }
  }, 1500);
}
function badge(s) { s = s || ""; return h("span", { class: "badge " + (s.startsWith("APPROVED") ? "b-ok" : s.startsWith("DRAFT") ? "b-draft" : "b-info") }, s); }

/* ------------------------------------------------------------- host session */
async function start() {
  route();
}
async function route() {
  try { ME = await api("/api/me"); } catch (e) { return; }
  $who.textContent = `${ME.name} · ${ME.school}`;
  const tabs = [["create", "Professional records"], ["docs", "My documents"], ["curr", "Curriculum management"]];
  if (ME.role !== "teacher") tabs.push(["time", "Timetable & calendar"], ["settings", "School settings"], ["users", "Users"]);
  $nav.replaceChildren(...tabs.map(([k, t]) => h("a", { class: (location.hash.slice(1).split("/")[0] || "create") === k ? "on" : "", onclick: () => { location.hash = k; } }, t)));
  const [page, arg] = (location.hash.slice(1) || "create").split("/");
  ({ time: timetableView, week: () => weekView(+arg), create: createView, docs: docsView, doc: () => docView(+arg), curr: () => currView(), sub: () => subView(+arg), settings: settingsView, users: usersView }[page] || createView)();
}
window.addEventListener("hashchange", route);

function accessView() {
  $nav.replaceChildren(); $who.textContent = "";
  $app.replaceChildren(h("div", { class: "card" }, h("h2", {}, "Open this module from NEXUS AI"), h("p", { class: "mut" }, "There is no separate sign-in here. This page uses the account you are signed in with on NEXUS AI. Please open CBC Professional Records from the NEXUS menu.")));
}

/* ------------------------------------------------------------- create */
/* ------------------------------------------------------------- documents list */
async function docsView() {
  const ds = await api("/api/documents"); const kinds = { lesson_plan_week: "Weekly Lesson Plans", scheme: "Scheme of Work", lesson_plan: "Lesson Plan", notes: "Lesson Notes", records: "Records of Work", assessment: "Assessment", progress: "Learner Progress", assignment: "Assignment", journal: "Professional Journal" };
  $app.replaceChildren(h("div", { class: "card" }, h("h2", {}, "My documents"), ds.length ? h("div", { class: "scroll" }, h("table", {}, h("tr", {}, ...["Type", "Title", "Status", "Version", "Updated"].map(x => h("th", {}, x))),
    ...ds.map(d => h("tr", { class: "item", onclick: () => location.hash = "doc/" + d.id }, h("td", {}, kinds[d.kind] || d.kind), h("td", {}, d.title), h("td", {}, badge(d.status)), h("td", {}, "v" + d.version), h("td", {}, (d.updated_at || "").slice(0, 16).replace("T", " ")))))) : h("p", { class: "mut" }, "Nothing yet. Use “New documents”.")));
}

/* ------------------------------------------------------------- document editor */
async function docView(id) {
  const d = await api("/api/documents/" + id); const c = d.content; const locked = d.status.startsWith("APPROVED");
  const save = async (note) => { try { const r = await api("/api/documents/" + id, { method: "PUT", json: { content: c, note: note || "edited" } }); toast("Saved as version " + r.version); route(); } catch (e) { toast(e.message, true); } };
  const bar = h("div", { class: "sticky" }, h("b", {}, d.title), badge(d.status), h("span", { class: "mut" }, "v" + d.version),
    h("span", { style: "flex:1" }),
    !locked && h("button", { onclick: () => save() }, "Save"),
    !locked && h("button", { class: "ok", onclick: async () => { if (confirm("Approve this document? You can still export it afterwards; further edits need a new version.")) { try { await api(`/api/documents/${id}/approve`, { method: "POST" }); toast("Approved"); route(); } catch (e) { toast(e.message, true); } } } }, "Approve"),
    ...(c.scope === "paper" ? [h("button", { class: "ghost", onclick: () => download(id, "docx", "learner") }, "Learner copy (Word)"), h("button", { class: "ghost", onclick: () => download(id, "pdf", "learner") }, "Learner copy (PDF)"),
      h("button", { class: "ghost", onclick: () => download(id, "docx", "teacher") }, "Teacher guide (Word)"), h("button", { class: "ghost", onclick: () => download(id, "pdf", "teacher") }, "Teacher guide (PDF)")]
      : d.kind === "lesson_plan_week" ? [h("button", { class: "ghost", onclick: () => download(id, "docx") }, "Download all (ZIP, Word)"), h("button", { class: "ghost", onclick: () => download(id, "pdf") }, "Download all (ZIP, PDF)")]
      : [h("button", { class: "ghost", onclick: () => download(id, "docx") }, "Download Word"), h("button", { class: "ghost", onclick: () => download(id, "pdf") }, "Download PDF")]),
    h("button", { class: "ghost", onclick: async () => { const hs = await api(`/api/documents/${id}/history`); alert(hs.map(x => `v${x.version}  ${x.action}  (${x.actor}, ${x.ts.slice(0, 16).replace("T", " ")})`).join("\n")); } }, "History"));
  const body = h("div", {});
  if (!locked && !c.status.startsWith("APPROVED")) body.append(h("div", { class: "draftbar" }, "DRAFT – AWAITING TEACHER REVIEW · review, edit, then approve. Nothing is approved or exported automatically."));
  if (d.kind === "scheme") schemeEditor(body, c, id, locked);
  else if (d.kind === "lesson_plan") lessonEditor(body, c, id, locked, save);
  else if (d.kind === "lesson_plan_week") weekEditor(body, c, id);
  else if (c.scope === "paper") paperEditor(body, c, id, locked);
  else if (c.scope === "entry") journalEntryEditor(body, c, id, locked);
  else genericEditor(body, c, locked);
  $app.replaceChildren(bar, body);
}
function ta(obj, key, locked, rows) { const t = h("textarea", { rows: rows || 3 }); t.value = obj[key] || ""; t.disabled = locked; t.addEventListener("input", () => obj[key] = t.value); return t; }
function lines(obj, key, locked, rows) { const t = h("textarea", { rows: rows || 3 }); t.value = (obj[key] || []).join("\n"); t.disabled = locked; t.addEventListener("input", () => obj[key] = t.value.split("\n").filter(x => x.trim())); return t; }

function schemeEditor(body, c, id, locked) {
  const m = c.meta; const cols = [["wk", "Wk"], ["lsn", "LSN"], ["strand", "Strand"], ["substrand", "Sub-strand"], ["outcome", "Specific Learning Outcomes"], ["kiq", "Key Inquiry Question(s)"], ["experience", "Learning Experiences"], ["resources", "Learning Resources"], ["assessment", "Assessment Methods"], ["refl", "Refl"]];
  const gen = async (kind, row) => { try { const d = await api("/api/" + kind, { method: "POST", json: { scheme: id, row } }); location.hash = "doc/" + d.id; } catch (e) { toast(e.message, true); } };
  body.append(h("div", { class: "card" }, h("h2", {}, `${m.learning_area} Scheme of Work – Grade ${m.grade}, Term ${m.term} ${m.year}`), h("div", { class: "mut" }, `${m.school_name} · ${m.teacher} · Curriculum: ${m.curriculum_document} (${m.curriculum_version})`),
    h("p", {}, h("button", { class: "ghost", onclick: async () => { try { const d = await api("/api/records", { method: "POST", json: { scheme: id } }); location.hash = "doc/" + d.id; } catch (e) { toast(e.message, true); } } }, "Generate Records of Work"), " ",
      h("button", { class: "ghost", onclick: async () => { if (!confirm("Generate lesson plan, notes and assessment for EVERY lesson? This can take a while.")) return; try { const d = await api("/api/full-set", { method: "POST", json: { scheme: id } }); pollJob(d.job, () => { toast("Full set ready – see My documents"); location.hash = "docs"; }, "Generating the complete set…"); } catch (e) { toast(e.message, true); } } }, "Generate complete set"))));
  const tbl = h("table", {}, h("tr", {}, ...cols.map(([, t]) => h("th", {}, t)), h("th", {}, "Generate")));
  c.rows.forEach((r, i) => tbl.append(h("tr", {}, ...cols.map(([k]) => h("td", { style: ["wk", "lsn"].includes(k) ? "width:48px" : (["strand", "substrand"].includes(k) ? "width:100px" : "min-width:150px") }, ["strand", "substrand", "kiq"].includes(k) ? h("div", { style: "font-size:13px;white-space:pre-wrap" }, r[k]) : ta(r, k, locked || ["wk", "lsn"].includes(k), k === "outcome" ? 7 : 4))),
    h("td", { style: "min-width:120px" }, ...[["lesson-plan", "Lesson plan"], ["notes", "Notes"], ["assessment", "Assessment"], ["progress", "Progress"]].map(([k, t]) => h("div", {}, h("button", { class: "sm ghost", style: "margin:2px 0;width:100%", onclick: () => gen(k, i) }, t)))))));
  body.append(h("div", { class: "card scroll" }, tbl), h("p", { class: "mut" }, "Strand, sub-strand and inquiry questions come from the KICD design and are locked. The Refl column is left blank for you to complete after teaching."));
}

function lessonEditor(body, c, id, locked, save) {
  const L = c.lesson, m = c.meta;
  const regen = async (sec) => { if (!confirm("Regenerate this section? Your edits in it will be replaced.")) return; try { await api(`/api/documents/${id}/regenerate`, { method: "POST", json: { section: sec } }); toast("Section regenerated"); route(); } catch (e) { toast(e.message, true); } };
  const mf = (k, lab, type) => h("div", {}, h("label", {}, lab), (() => { const i = h("input", { type: type || "text", value: m[k] ?? "" }); i.disabled = locked; i.addEventListener("input", () => m[k] = i.value); return i; })());
  const sec = (title, node, regenKey) => h("div", { class: "card" }, h("div", { class: "row" }, h("h3", { style: "margin:0;flex:1" }, title), regenKey && !locked && h("button", { class: "sm ghost", onclick: () => regen(regenKey) }, "Regenerate")), node);
  body.append(h("div", { class: "card" }, h("h2", {}, "Lesson plan: " + L.title), h("div", { class: "mut" }, `Grade ${m.grade} ${m.learning_area} · ${m.strand} › ${m.substrand} · Lesson ${m.unit_seq} of ${m.unit_total} · Term ${m.term}, Week ${m.week}`),
    h("div", { class: "row" }, mf("date", "Date (e.g. 14/01/2027)"), mf("time", "Time"), mf("roll", "Roll"), mf("venue", "Venue"), mf("week", "Week"), mf("textbook_ref", "Textbook / page reference"))),
    sec("Specific learning outcomes (by the end of the lesson, the learner should be able to:)", lines(L, "outcomes", locked, 4)),
    sec("Key inquiry question(s) – official KICD, locked", h("div", {}, (L.kiq.length ? L.kiq : ["[none available – flagged for review]"]).map(q => h("div", { class: "pill" }, q)))),
    sec("Learning resources", lines(L, "resources", locked, 2), "resources"), sec("Organisation of learning", ta(L, "organisation", locked, 2), "organisation"),
    sec("Introduction", lines(L, "introduction", locked, 3), "introduction"));
  const stepsBox = h("div", { class: "card" }, h("div", { class: "row" }, h("h3", { style: "margin:0;flex:1" }, "Lesson development"), !locked && h("button", { class: "sm ghost", onclick: () => regen("steps") }, "Regenerate all steps")));
  L.steps.forEach((s) => { const o = { v: s[1] }; const t = h("textarea", { rows: 6 }); t.value = s[1].join("\n"); t.disabled = locked; t.addEventListener("input", () => s[1] = t.value.split("\n").filter(x => x.trim())); stepsBox.append(h("label", {}, h("b", {}, s[0])), t); });
  body.append(stepsBox, ...((L.integration || []).length ? [sec("Integration of competencies, values and PCIs", lines(L, "integration", locked, 3), "integration")] : []), sec("Conclusion", lines(L, "conclusion", locked, 3), "conclusion"), sec("Extended activities", lines(L, "extended", locked, 3), "extended"),
    h("div", { class: "card" }, h("h3", {}, "Reflection on the lesson"), h("p", { class: "mut" }, "Left blank by design – you complete it after teaching, in the downloaded Word document.")));
}

function genericEditor(body, c, locked) {
  const card = h("div", { class: "card" }, h("h2", {}, c.kind.replace("_", " ").toUpperCase()));
  const walk = (obj, host, depth) => {
    for (const [k, v] of Object.entries(obj)) {
      if (k.startsWith("_") || ["status", "version", "kind", "generator", "learners", "rubric"].includes(k)) continue;
      if (k === "meta") continue;
      if (typeof v === "string") host.append(h("label", {}, k), ta(obj, k, locked, 3));
      else if (Array.isArray(v) && v.every(x => typeof x === "string")) host.append(h("label", {}, k), lines(obj, k, locked, Math.min(8, v.length + 1)));
      else if (Array.isArray(v) && k === "rows") host.append(h("label", {}, "Rows"), rowTable(v, locked));
      else if (v && typeof v === "object" && !Array.isArray(v) && depth < 2) { host.append(h("h3", {}, k)); walk(v, host, depth + 1); }
    }
  };
  walk(c, card, 0); body.append(card);
  if (c.kind === "records") body.append(h("p", { class: "mut" }, "Date taught and Remarks are completed in the downloaded document as you teach. Lessons are never marked as taught automatically."));
}
function rowTable(rows, locked) {
  const keys = Object.keys(rows[0] || {}).filter(k => !k.startsWith("_")); const t = h("table", {}, h("tr", {}, ...keys.map(k => h("th", {}, k))));
  rows.forEach(r => t.append(h("tr", {}, ...keys.map(k => h("td", {}, ta(r, k, locked, 2)))))); return h("div", { class: "scroll" }, t);
}

/* ------------------------------------------------------------- curriculum */
async function subView(docId) {
  const subs = await api(`/api/curriculum/${docId}/substrands`), admin = ME.role === "curriculum_admin";
  const detail = h("div", {});
  const open = async (id) => {
    const c = await api("/api/substrand/" + id); let cov = null; try { cov = await api(`/api/substrand/${id}/coverage`); } catch (e) {}
    const U = c.units_list;
    const edit = U.map(u => ({ seq: u.seq, title: u.title, focus: u.detail.focus, slo_letters: u.links.slo_rows.map(s => s.letter), exp_idx: u.links.exp.map(e => e.idx), kiq_idx: u.links.kiq.map(k => k.idx), outcomes: u.detail.outcomes, assessment_kind: u.detail.assessment_kind, resources: u.detail.resources }));
    detail.replaceChildren(h("div", { class: "card" }, h("h2", {}, `${c.code} ${c.name}`), h("div", { class: "mut" }, `Strand: ${c.strand_name} · ${c.lessons} official lessons · PDF p.${c.pdf_page_start} (printed ${c.printed_page_start})`),
      cov && h("p", {}, h("span", { class: "badge " + (cov.validation === "PASS" ? "b-ok" : "b-bad") }, cov.validation), ` ${cov.generated_units}/${cov.official_lessons} units · outcomes ${cov.slo_covered}/${cov.slo_total} · experiences ${cov.experience_covered}/${cov.experience_total}`),
      h("div", { class: "grid2" }, h("div", {}, h("h3", {}, "Official outcomes"), ...c.slos.map(s => h("div", { class: "pill" }, `${s.letter}) ${s.text}`)), h("h3", {}, "Official learning experiences"), ...c.exps.map(e => h("div", { class: "pill" }, `${e.idx}. ${e.text}`)), h("h3", {}, "Inquiry questions"), ...c.kiqs.map(k => h("div", { class: "pill" }, `${k.idx}. ${k.text}`))),
        h("div", {}, h("h3", {}, "Teachable units (AI-derived) " , U[0] ? badge(U[0].status) : ""), U[0] && h("div", { class: "mut" }, "Generator: " + U[0].generator),
          ...edit.map((u, i) => h("div", { class: "pill" }, h("b", {}, u.seq + ". "), admin ? (() => { const t = h("input", { value: u.title }); t.addEventListener("input", () => u.title = t.value); return t; })() : u.title,
            h("div", { class: "mut" }, `Outcomes ${u.slo_letters.join(",")} · experiences ${u.exp_idx.join(",") || "–"} · question ${u.kiq_idx.join(",") || "–"}`), h("div", { class: "mut" }, "Skill: " + u.outcomes.skill))),
          admin && U[0] && h("div", { class: "row" }, h("button", { onclick: async () => { try { await api(`/api/substrand/${id}/units`, { method: "PUT", json: { units: edit } }); toast("Saved (back to DRAFT)"); open(id); } catch (e) { toast(e.message, true); } } }, "Save edits"),
            h("button", { class: "ok", onclick: async () => { await api(`/api/substrand/${id}/approve-units`, { method: "POST" }); toast("Approved"); open(id); } }, "Approve units"),
            h("button", { class: "warn", onclick: async () => { if (confirm("Regenerate units for this sub-strand?")) { try { await api(`/api/substrand/${id}/regenerate`, { method: "POST" }); open(id); } catch (e) { toast(e.message, true); } } } }, "Regenerate"))))));
  };
  $app.replaceChildren(h("div", { class: "card" }, h("p", {}, h("a", { href: "#curr" }, "← Curriculum library")), h("h2", {}, "Sub-strands"),
    admin && h("p", {}, h("button", { class: "ok", onclick: async () => { if (confirm("Approve ALL teachable units in this curriculum?")) { await api(`/api/curriculum/${docId}/approve-units`, { method: "POST" }); toast("Approved"); route(); } } }, "Approve all units")),
    h("div", { class: "scroll", style: "max-height:260px" }, h("table", {}, h("tr", {}, ...["Code", "Sub-strand", "Strand", "Lessons", "Units", "Status"].map(x => h("th", {}, x))),
      ...subs.map(s => h("tr", { class: "item", onclick: () => open(s.id) }, h("td", {}, s.code), h("td", {}, s.name), h("td", {}, s.strand), h("td", {}, s.lessons), h("td", {}, s.units), h("td", {}, badge(s.status))))))), detail);
}

/* ------------------------------------------------------------- settings & users */
async function settingsView() {
  const s = await api("/api/school"), st = s.settings; st.classes = st.classes || [];
  const name = h("input", { value: s.name }), year = h("input", { type: "number", value: st.year || new Date().getFullYear() }), lpw = h("input", { type: "number", value: st.lessons_per_week || 5 });
  const wk = {}; const wkBox = h("div", { class: "row" }, ...[1, 2, 3].map(t => { const i = h("input", { value: (st.term_teaching_weeks?.[t] || []).join(",") || "1,2,3,4,5,6,7,8,9,10,11" }); wk[t] = i; return h("div", {}, h("label", {}, `Term ${t} teaching weeks (numbers, comma-separated)`), i); }));
  const clsBox = h("div", {});
  const draw = () => clsBox.replaceChildren(...st.classes.map((c, i) => { const f = (k, lab) => h("div", {}, h("label", {}, lab), (() => { const x = h("input", { value: c[k] ?? "" }); x.addEventListener("input", () => c[k] = x.value); return x; })());
    const L = h("textarea", { rows: 3, placeholder: "adm no, name (one per line)" }); L.value = (c.learners || []).map(l => l.adm + "," + l.name).join("\n"); L.addEventListener("input", () => c.learners = L.value.split("\n").filter(Boolean).map(x => { const [a, ...n] = x.split(","); return { adm: a.trim(), name: n.join(",").trim() }; }));
    return h("div", { class: "pill" }, h("div", { class: "row" }, f("name", "Class"), f("grade", "Grade (e.g. PP1, 7)"), f("roll", "Roll"), f("venue", "Venue"), f("lesson_time", "Lesson time"), h("button", { class: "sm warn", onclick: () => { st.classes.splice(i, 1); draw(); } }, "Remove")), h("label", {}, "Learners (optional, for progress records)"), L); }));
  draw();
  const logo = h("input", { type: "file", accept: "image/png,image/jpeg" });
  $app.replaceChildren(h("div", { class: "card" }, h("h2", {}, "School settings"), h("label", {}, "School name"), name, h("div", { class: "row" }, h("div", {}, h("label", {}, "Academic year"), year), h("div", {}, h("label", {}, "Lessons per week per learning area"), lpw)),
    h("h3", {}, "Term calendar"), wkBox, h("h3", {}, "Classes"), clsBox, h("p", {}, h("button", { class: "ghost", onclick: () => { st.classes.push({ name: "", roll: "", venue: "", lesson_time: "", learners: [] }); draw(); } }, "+ Add class")),
    h("h3", {}, "Logo (appears in document headers)"), h("div", { class: "row" }, logo, h("button", { class: "ghost", onclick: async () => { if (!logo.files[0]) return; const f = new FormData(); f.append("file", logo.files[0]); try { await api("/api/school/logo", { method: "POST", form: f }); toast("Logo saved"); } catch (e) { toast(e.message, true); } } }, "Upload logo")),
    h("p", {}, h("button", { onclick: async () => { st.year = +year.value; st.lessons_per_week = +lpw.value; st.term_teaching_weeks = {}; for (const t of [1, 2, 3]) st.term_teaching_weeks[t] = wk[t].value.split(",").map(x => +x.trim()).filter(Boolean); try { await api("/api/school", { method: "PUT", json: { name: name.value, settings: st } }); toast("Saved"); } catch (e) { toast(e.message, true); } } }, "Save settings"))));
}
async function usersView() {
  const us = await api("/api/users"), id = h("input"), nm = h("input"), role = h("select", {}, h("option", { value: "teacher" }, "Teacher"), h("option", { value: "admin" }, "School administrator")), pw = h("input", { type: "password" });
  $app.replaceChildren(h("div", { class: "card" }, h("h2", {}, "Users"), h("div", { class: "scroll" }, h("table", {}, h("tr", {}, ...["ID", "Name", "Role"].map(x => h("th", {}, x))), ...us.map(u => h("tr", {}, h("td", {}, u.id), h("td", {}, u.name), h("td", {}, u.role))))),
    h("h3", {}, "Add a user (not needed when signing in from NEXUS – users are created automatically)"), h("div", { class: "row" }, h("div", {}, h("label", {}, "User ID"), id), h("div", {}, h("label", {}, "Full name"), nm), h("div", {}, h("label", {}, "Role"), role), h("div", {}, h("label", {}, "Password"), pw),
      h("button", { onclick: async () => { try { await api("/api/users", { method: "POST", json: { id: id.value, name: nm.value, role: role.value, password: pw.value } }); toast("User added"); route(); } catch (e) { toast(e.message, true); } } }, "Add"))));
}
start();
