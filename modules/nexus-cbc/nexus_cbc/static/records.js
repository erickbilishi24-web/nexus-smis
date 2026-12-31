"use strict";
/* Unified Professional Records dashboard: SELECT DOCUMENT TO GENERATE -> only the fields of the chosen document are shown. */
const DOC_OPTIONS = [["scheme", "Scheme of Work"], ["lesson_plan", "Lesson Plan"], ["assignment", "Assignment"], ["assessment", "Assessment"], ["journal", "Professional Journal"]];
const opt = (v, t, sel) => h("option", { value: v, selected: sel ? true : null }, t == null ? v : t);
const field = (label, node, hint) => h("div", {}, h("label", {}, label), node, hint && h("div", { class: "mut", style: "font-size:12px" }, hint));
const sel = (items, onchange) => h("select", { onchange }, ...items.map(x => Array.isArray(x) ? opt(x[0], x[1]) : opt(x)));
const nums = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
const canonicalGrade = value => { const m = String(value ?? "").trim().match(/^grade\s*(\d{1,2})$/i); return m ? m[1] : String(value ?? "").trim(); };
const canonicalArea = (value, grade) => { const text = String(value ?? "").trim().replace(/\s+/g, " "), key = text.toLowerCase(), g = canonicalGrade(grade);
  if (key === "ict skills" || key === "information and communication technology") return "Information and Communication Technology";
  if (key === "kiswahili" && ["10", "11", "12"].includes(g)) return "Kiswahili Lugha";
  if (key === "german (optional)") return "German";
  if (key.includes("metal technology") && key.includes("metalwork")) return "Metal Technology";
  if (key.includes("wood technology") && key.includes("woodwork")) return "Wood Technology";
  if (key.includes("electrical technology") && key.includes("electricity")) return "Electrical Technology";
  return text;
};

async function createView() {
  const [rawAv, sch, cat, cals] = await Promise.all([api("/api/availability"), api("/api/school"), api("/api/catalogue").catch(() => ({})), api("/api/calendar?year=0").catch(() => ({}))]);
  const av = (Array.isArray(rawAv) ? rawAv : []).map(a => ({ ...a, grade: canonicalGrade(a.grade), learning_area: canonicalArea(a.learning_area, a.grade) }));
  const st = sch.settings || {}, thisYear = +st.year || new Date().getFullYear();
  const typeSel = h("select", { id: "doctype" }, ...DOC_OPTIONS.map(([v, t]) => opt(v, t)));
  const form = h("div", {}), out = h("div", {});
  typeSel.onchange = () => draw();
  $app.replaceChildren(h("div", { class: "card" }, h("h2", {}, "Professional records"),
    av.length ? h("div", { class: "row" }, h("div", { style: "flex:2" }, h("label", { style: "font-size:15px;font-weight:700" }, "SELECT DOCUMENT TO GENERATE"), typeSel)) :
      h("p", { class: "err" }, "No curriculum is available yet. A curriculum administrator must upload the KICD designs and train them (Curriculum management)."),
    h("p", { class: "mut" }, "Content comes only from the active KICD curriculum design of the grade and learning area you select. Documents start as drafts for your review.")), form, out);
  if (!av.length) return;

  /* ---------- shared selectors (never typed when the system already knows them) */
  function common(opts = {}) {
    const year = h("select", {}, ...nums(thisYear - 2, thisYear + 3).map(y => opt(y, y, y === thisYear)));
    const term = sel([[1, "Term 1"], [2, "Term 2"], [3, "Term 3"]], () => opts.onchange && opts.onchange());
    const gradeSel = h("select"), areaSel = h("select");
    const ALLG = ["PP1", "PP2", ...nums(1, 12).map(String)];
    const grades = ALLG;
    const LEVELS = Object.entries(cat).map(([lab, v]) => [lab, v.grades]);      // school levels and the learning areas in force from 2024
    const levelOf = g => (LEVELS.find(l => l[1].includes(String(g))) || [null, [String(g)]])[1];
    const levelName = g => (LEVELS.find(l => l[1].includes(String(g))) || [null])[0];
    const areasOfLevel = g => { const c = (cat[levelName(g)] || { areas: [] }).areas.map(a => a.name + (a.optional ? "" : ""));
      const extra = av.filter(a => levelOf(g).includes(String(a.grade))).map(a => a.learning_area);    // designs the module holds that are not retired
      return [...new Set([...c, ...extra])]; };
    const hasG = g => av.some(a => a.grade === g);
    gradeSel.replaceChildren(...LEVELS.map(([lab, gs]) => h("optgroup", { label: lab }, ...gs.map(g => opt(g, (isNaN(g) ? g : "Grade " + g) + (hasG(g) ? "" : " (no design uploaded)"))))));
    gradeSel.value = (grades.find(hasG)) || grades[0];
    const info = h("div", { class: "mut", style: "font-size:12px" });
    const fill = () => { const mine = new Set(av.filter(a => a.grade === gradeSel.value).map(a => a.learning_area)); const lv = areasOfLevel(gradeSel.value); areaSel.replaceChildren(...(lv.length ? lv : []).map(n => { const o = opt(n, n + (((cat[levelName(gradeSel.value)] || { areas: [] }).areas.find(x => x.name === n) || {}).optional ? " (optional language)" : "") + (mine.has(n) ? "" : " (no design uploaded for this grade)")); if (!mine.has(n)) o.disabled = true; return o; })); if (!lv.length) areaSel.replaceChildren(opt("", "(no learning areas uploaded for this level)")); const first = [...mine].sort()[0]; if (first) areaSel.value = first; ver(); };
    const ver = () => { const a = av.find(x => x.grade === gradeSel.value && x.learning_area === areaSel.value); info.textContent = a ? `Curriculum: ${a.version || ""} (record v${a.version_no})${a.provisional ? " · AI provisional — teacher review required; not official KICD" : ""}` : ""; };
    gradeSel.onchange = () => { fill(); fillCls(); opts.onchange && opts.onchange(); }; areaSel.onchange = () => { ver(); opts.onchange && opts.onchange(); }; fill();
    const cls = h("select");
    const fillCls = () => cls.replaceChildren(opt("", "(default)"), ...(st.classes || []).filter(c => c.name && (!c.grade || c.grade === gradeSel.value)).map(c => opt(c.name)));
    fillCls();
    cls.onchange = () => opts.onchange && opts.onchange();
    year.onchange = () => opts.onchange && opts.onchange();
    const teacher = h("input", { value: ME.name || ME.id, disabled: true, title: "Taken from your login" });
    return { year, term, gradeSel, areaSel, cls, info, teacher,
      nodes: [field("Academic year", year), field("Term", term), field("Grade", gradeSel), field("Learning area", areaSel, ""), field("Class", cls), field("Teacher (from your login)", teacher), field("Curriculum version", info)],
      base: () => ({ year: +year.value, term: +term.value, grade: gradeSel.value, learning_area: areaSel.value, class_name: cls.value }) };
  }
  const go = async (btn, fn) => { btn.disabled = true; try { await fn(); } catch (e) { toast(e.message, true); } btn.disabled = false; };
  const open = (id) => { location.hash = "doc/" + id; };

  /* ---------- SCHEME OF WORK */
  function schemeForm() {
    const C = common({ onchange: () => { alloc(); cal(); } });
    const weeks = sel(nums(1, 20).map(n => [n, n + (n === 1 ? " week" : " weeks")]), () => { halfFill(); });
    weeks.value = 13;
    const half = h("select"), lpw = h("select", { disabled: ME.role === "teacher" }, opt("", "(not set)"), ...nums(1, 15).map(n => opt(n, n))), allocNote = h("div", { class: "mut", style: "font-size:12px" });
    const teachHalf = h("input", { type: "checkbox", style: "width:auto" });
    const halfFill = () => { const keep = half.value; half.replaceChildren(opt("", "No half-term in this term"), ...nums(1, +weeks.value).map(n => opt(n, "Week " + n))); half.value = keep && +keep <= +weeks.value ? keep : ""; };
    const alloc = async () => {
      const b = C.base(); const r = await api(`/api/allocation?grade=${encodeURIComponent(b.grade)}&learning_area=${encodeURIComponent(b.learning_area)}`);
      if (r.missing) { lpw.value = ""; lpw.disabled = ME.role === "teacher"; allocNote.className = "err"; allocNote.textContent = ME.role === "teacher" ? "The weekly lesson allocation for this learning area is not configured. Ask your administrator to enter it (Timetable & calendar)." : "Not configured: enter it here, or save it under Timetable & calendar."; }
      else { lpw.value = r.lessons_per_week; allocNote.className = "mut"; allocNote.textContent = `${r.lessons_per_week} lesson${r.lessons_per_week === 1 ? "" : "s"} per week from the ` + ({ timetable: "school timetable", config: "authorised configuration", admin: "administrator adjustment" }[r.source] || r.source) + (ME.role === "teacher" ? "" : " - you may adjust it as an administrator."); }
    };
    const calNote = h("div", { class: "mut" }, "");
    const cal = async () => { const c = await api("/api/calendar?year=" + C.base().year); const t = c[C.base().term]; if (t) { weeks.value = t.weeks; halfFill(); half.value = t.half_term_week || ""; calNote.textContent = "Term dates: " + (t.source || t.origin || "") + (t.opens ? ` (${t.opens} to ${t.closes})` : ""); } };
    const calAdmin = () => { if (!["admin", "curriculum_admin"].includes(ME.role)) return null; const ta = h("textarea", { rows: 4, placeholder: "Paste the Ministry term-dates circular here (works offline)" });
      return h("details", {}, h("summary", {}, "Update term dates"), h("p", {}, h("button", { class: "ghost", onclick: async () => { try { const r = await api("/api/calendar/sync", { method: "POST", json: ta.value.trim() ? { text: ta.value } : {} }); toast(r.found && r.found.length ? "Term dates updated for " + r.found.map(f => f.year).join(", ") : (r.errors && r.errors.length ? "Could not reach the Ministry site: " + r.errors[0] : "No newer calendar found")); cal(); } catch (e) { toast(e.message, true); } } }, "Check for updated term dates"), ta)); };
    halfFill(); alloc(); cal();
    const cov = h("div", {});
    const body = () => ({ ...C.base(), weeks: +weeks.value, half_term_week: half.value || null, lessons_per_week: lpw.value ? +lpw.value : null, teach_in_half_term: teachHalf.checked });
    const showCov = (c, extra) => {
      const rows = [["Instructional weeks", c.instructional_weeks], ["Lessons per week", c.lessons_per_week], ["Teaching lessons available in this term", c.term_capacity], ["Official suggested lessons (whole design)", c.official_lessons_total], ["Teachable units", c.teachable_units_total],
        ["Units scheduled in this term", c.units_in_term], ["Units shared over Terms 1 / 2 / 3", (c.units_per_term || []).join(" / ")], ["Teaching lessons Terms 1 / 2 / 3", (c.term_capacities || []).join(" / ")], ["Spare lessons in this term", c.surplus_lessons_in_term], ["Units left for later terms", c.units_after_term], ["Teaching lessons available this year", c.year_capacity]];
      cov.replaceChildren(h("div", { class: "card" }, h("h3", {}, "Curriculum coverage and scheduling check"), h("table", {}, ...rows.map(([a, b]) => h("tr", {}, h("td", {}, a), h("td", {}, b)))),
        ...Object.entries(c.calendar_sources || {}).map(([t, v]) => h("div", { class: "mut" }, `Term ${t}: ${v.weeks} weeks - ${v.source}`)), ...c.assumptions.map(a => h("div", { class: "mut" }, "Note: " + a)), ...c.warnings.map(w => h("div", { class: "err" }, "Warning: " + w)), extra));
    };
    const doPreview = async () => { try { const r = await api("/api/scheme/preview", { method: "POST", json: body() }); showCov(r.coverage); } catch (e) { toast(e.message, true); } };
    const gen = async (confirm) => {
      try { const d = await api("/api/scheme", { method: "POST", json: { ...body(), confirm_shortfall: !!confirm } }); toast("Scheme of work ready for your review"); open(d.id); }
      catch (e) { if (e.coverage) showCov(e.coverage, h("p", {}, h("button", { class: "warn", onclick: () => gen(true) }, "Review accepted - generate anyway"))); else toast(e.message, true); }
    };
    const btn = h("button", { onclick: () => go(btn, () => gen(false)) }, "GENERATE SCHEME OF WORK");
    return h("div", { class: "card" }, h("h3", {}, "Scheme of Work"), h("div", { class: "row" }, ...C.nodes.slice(0, 5), C.nodes[5], C.nodes[6]),
      h("div", { class: "row" }, field("Number of weeks in the term", weeks), field("Half-term week", half), field("Lessons per week", lpw, ""), h("div", {}, allocNote), calNote, field("Teach in the half-term week", teachHalf, "Only if you or the administrator decide to teach that week")),
      calAdmin(), h("p", {}, h("button", { class: "ghost", onclick: doPreview }, "Check coverage"), " ", btn), cov);
  }
  /* ---------- LESSON PLAN */
  function lessonForm() {
    const typeBox = h("select", {}, opt("single", "Single Lesson Plan"), opt("weekly", "Weekly Lesson Plan")); const host = h("div", {});
    const reminder = h("p", { class: "mut", style: "border-left:4px solid #1f5f8b;padding:9px 12px;background:#eef6fb;margin:10px 0" }, h("strong", {}, "Reminder: "), "Generate and review the Scheme of Work first. Every Lesson Plan must originate from a saved Scheme of Work so that its strand, sub-strand, teachable unit, lesson sequence and timetable allocation remain consistent.");
    const wrap = h("div", { class: "card" }, h("h3", {}, "Lesson Plan"), reminder, h("div", { class: "row" }, field("SELECT LESSON PLAN TYPE", typeBox)), host);
    let reload = () => {};
    const C = common({ onchange: () => reload() });
    const draw2 = () => { const schemeSel = h("select", { onchange: loadWeeks }), weekSel = h("select", { onchange: fillLessons }), lessonSel = h("select");
      const date = h("input", { type: "date" }), date2 = h("input", { type: "date" }), t1 = h("input", { type: "time" }), t2 = h("input", { type: "time" }), venue = h("input", { placeholder: "Venue" });
      const note = h("div", { class: "mut" }); let weeks = [], schemes = [];
      async function loadSchemes() { const b = C.base(); schemes = await api(`/api/schemes?grade=${encodeURIComponent(b.grade)}&learning_area=${encodeURIComponent(b.learning_area)}&term=${b.term}&year=${b.year}`);
        schemeSel.replaceChildren(...schemes.map(s => opt(s.id, `${s.class_name || "default class"} - ${s.status.split(" ")[0]} (v${s.curriculum_version || "?"})`)));
        note.replaceChildren(schemes.length ? "" : h("span", { class: "err" }, "No saved Scheme of Work for this term. "), schemes.length ? "" : h("a", { href: "#create", onclick: () => { typeSel.value = "scheme"; draw(); } }, "Generate the Scheme of Work first"));
        await loadWeeks(); }
      async function loadWeeks() { weeks = schemeSel.value ? await api(`/api/scheme/${schemeSel.value}/weeks`) : []; weekSel.replaceChildren(...weeks.map(w => opt(w.week, "Week " + w.week + (w.break ? " (half-term break)" : ` (${w.lessons.length} lessons)`)))); fillLessons(); }
      function fillLessons() { const w = weeks.find(x => x.week === weekSel.value); lessonSel.replaceChildren(...(w ? w.lessons.filter(l => l.taught_slot) : []).map(l => opt(l.row, `Lesson ${l.lsn}: ${l.title || l.substrand}`))); }
      const single = typeBox.value === "single";
      const btn = h("button", { onclick: () => go(btn, async () => {
        if (!schemeSel.value) throw new Error("Choose a saved Scheme of Work first");
        if (single) { const d = await api("/api/lesson-plan", { method: "POST", json: { scheme: +schemeSel.value, row: +lessonSel.value, date: date.value, start_time: t1.value, end_time: t2.value, venue: venue.value } }); open(d.id); }
        else { const d = await api("/api/lesson-plan/weekly", { method: "POST", json: { scheme: +schemeSel.value, week: weekSel.value, start_date: date.value, end_date: date2.value, start_time: t1.value, end_time: t2.value, venue: venue.value } }); location.hash = "week/" + d.package; }
      }) }, single ? "GENERATE LESSON PLAN" : "GENERATE WEEKLY LESSON PLANS");
      host.replaceChildren(h("div", { class: "row" }, ...C.nodes), h("div", { class: "row" }, field("Saved Scheme of Work", schemeSel), field("Week", weekSel), single && field("Lesson number", lessonSel)), note,
        h("div", { class: "row" }, field("Venue", venue)), h("p", { class: "mut" }, "Date and time are left blank on the lesson plan for you to write in by hand."),
        !single && h("p", { class: "mut" }, "One separate lesson plan is generated for every lesson the scheme schedules in the chosen week - the number comes from the approved timetable allocation."), h("p", {}, btn));
      reload = loadSchemes; loadSchemes(); };
    typeBox.onchange = draw2; draw2(); return wrap;
  }

  /* ---------- selectors for topic-based documents */
  function topicPicker(C, opts = {}) {
    const strandSel = h("select"), subBox = h("div", { class: "pill", style: "max-height:160px;overflow:auto" }), unitBox = h("div", { class: "pill", style: "max-height:160px;overflow:auto" });
    let topics = [];
    const checks = () => [...subBox.querySelectorAll("input:checked")].map(i => +i.value);
    const drawUnits = () => { const ids = checks(); unitBox.replaceChildren(...topics.filter(t => ids.includes(t.id)).flatMap(t => [h("div", { class: "mut" }, t.name), ...t.units.map(u => h("label", { style: "display:block;font-weight:400" }, h("input", { type: "checkbox", value: u.id, style: "width:auto", checked: true }), ` ${u.seq}. ${u.title}`))])); };
    const drawSubs = () => { const strand = strandSel.value; const list = topics.filter(t => !strand || (t.strand || "") === strand);
      subBox.replaceChildren(...list.map(t => h("label", { style: "display:block;font-weight:400" }, h("input", { type: opts.single ? "radio" : "checkbox", name: "sub", value: t.id, style: "width:auto", onchange: drawUnits }), " " + t.name))); drawUnits(); };
    strandSel.onchange = drawSubs;
    const load = async () => { const b = C.base(); topics = await api(`/api/topics?grade=${encodeURIComponent(b.grade)}&learning_area=${encodeURIComponent(b.learning_area)}`);
      strandSel.replaceChildren(opt("", "All strands / choose below"), ...[...new Set(topics.map(t => t.strand || ""))].map(s => opt(s, s || "(no strand)"))); drawSubs(); };
    return { load, strandSel, subBox, unitBox, ids: () => checks(), unitIds: () => [...unitBox.querySelectorAll("input:checked")].map(i => +i.value),
      allSubs: () => topics.map(t => t.id), strandSubs: () => topics.filter(t => !strandSel.value || (t.strand || "") === strandSel.value).map(t => t.id),
      nodes: [field("Strand", strandSel), field("Sub-strand", subBox), field("Teachable unit(s) / topic", unitBox)] };
  }

  /* ---------- ASSIGNMENT / ASSESSMENT */
  function paperForm(kind) {
    const O = window.__paperOpts || (window.__paperOpts = null);
    const C = common({ onchange: () => T.load() }); const T = topicPicker(C);
    const typeSel = h("select"), n = h("input", { type: "number", min: 1, max: 40, value: 6 }), marks = h("input", { type: "number", min: 1, max: 500, value: 20 }), diff = h("select", {}, ...["Mixed", "Easy", "Medium", "Hard"].map(x => opt(x))),
      date = h("input", { type: "date" }), dur = h("input", { placeholder: "e.g. 40 minutes" }), extra = h("textarea", { rows: 3, placeholder: "Additional instructions (optional)" });
    const dist = h("div", { class: "row" }, ...["easy", "medium", "hard"].map((k, i) => field(k[0].toUpperCase() + k.slice(1) + " %", h("input", { type: "number", id: "d_" + k, value: [40, 40, 20][i], min: 0, max: 100 }))));
    const range = h("select", {}, opt("units", "Selected teachable units"), opt("subs", "Whole selected sub-strand(s)"), opt("strand", "Whole strand (all its sub-strands)"));
    api("/api/paper/options").then(o => typeSel.replaceChildren(...(kind === "assignment" ? o.assignment_types : o.assessment_types).map(x => opt(x))));
    T.load();
    const btn = h("button", { onclick: () => go(btn, async () => {
      let ids = T.ids(), units = T.unitIds();
      if (kind === "assessment" && range.value === "strand") { ids = T.strandSubs(); units = null; } else if (range.value === "subs") units = null;
      if (!ids.length) throw new Error("Choose a sub-strand");
      const distribution = kind === "assessment" && diff.value === "Mixed" ? Object.fromEntries(["easy", "medium", "hard"].map(k => [k, +(dist.querySelector("#d_" + k) || {}).value || 0])) : null;
      const d = await api("/api/paper", { method: "POST", json: { ...C.base(), kind, sub_strand_ids: ids, unit_ids: units, type: typeSel.value, n_questions: +n.value, total_marks: +marks.value, difficulty: diff.value, distribution, date: date.value, duration: dur.value, instructions: extra.value } });
      toast((kind === "assignment" ? "Assignment" : "Assessment") + " draft ready"); open(d.id); }) }, kind === "assignment" ? "GENERATE ASSIGNMENT" : "GENERATE ASSESSMENT");
    return h("div", { class: "card" }, h("h3", {}, kind === "assignment" ? "Assignment" : "Assessment"), h("div", { class: "row" }, ...C.nodes), h("div", { class: "row" }, ...T.nodes),
      kind === "assessment" && h("div", { class: "row" }, field("Curriculum coverage range", range)),
      h("div", { class: "row" }, field(kind === "assignment" ? "Assignment type" : "Assessment type", typeSel), field(kind === "assignment" ? "Number of questions or tasks" : "Number of questions", n), field("Total marks", marks), field("Difficulty level", diff),
        field(kind === "assignment" ? "Submission date" : "Assessment date", date), kind === "assessment" && field("Duration", dur)), diff.value === "Mixed" && kind === "assessment" && h("div", {}, h("label", {}, "Difficulty distribution (percent)"), dist),
      field("Additional instructions", extra), h("p", { class: "mut" }, "Marks always add up to the total. The learner paper and the teacher-only marking guide are separate downloads."), h("p", {}, btn));
  }

  /* ---------- PROFESSIONAL JOURNAL */
  function journalForm() {
    const C = common({ onchange: loadSchemes }); const typeSel = h("select"), schemeSel = h("select", { onchange: loadWeeks }), weekSel = h("select", { onchange: fillL }), lessonSel = h("select"), d1 = h("input", { type: "date" }), d2 = h("input", { type: "date" });
    let weeks = []; api("/api/paper/options").then(o => typeSel.replaceChildren(...o.journal_types.map(x => opt(x))));
    const notes = {}; const nb = [["approaches", "Teaching approaches used"], ["participation", "Learner participation"], ["evidence", "Evidence of learning"], ["challenges", "Challenges encountered"], ["support", "Learners requiring additional support"], ["interventions", "Interventions undertaken or proposed"], ["reflection", "Reflection and improvement strategies"], ["next", "Next steps"]]
      .map(([k, l]) => { notes[k] = h("textarea", { rows: 2, placeholder: "Your own words - leave empty if nothing to record" }); return field(l, notes[k]); });
    async function loadSchemes() { const b = C.base(); const s = await api(`/api/schemes?grade=${encodeURIComponent(b.grade)}&learning_area=${encodeURIComponent(b.learning_area)}&term=${b.term}&year=${b.year}`); schemeSel.replaceChildren(opt("", "(no scheme - write without one)"), ...s.map(x => opt(x.id, `${x.class_name || "default"} - ${x.title}`))); await loadWeeks(); }
    async function loadWeeks() { weeks = schemeSel.value ? await api(`/api/scheme/${schemeSel.value}/weeks`) : []; weekSel.replaceChildren(...weeks.filter(w => !w.break).map(w => opt(w.week, "Week " + w.week))); fillL(); }
    function fillL() { const w = weeks.find(x => x.week === weekSel.value); lessonSel.replaceChildren(opt("", "(whole week)"), ...(w ? w.lessons.filter(l => l.taught_slot) : []).map(l => opt(l.row, `Lesson ${l.lsn}: ${l.title || l.substrand}`))); }
    loadSchemes();
    const btn = h("button", { onclick: () => go(btn, async () => { const nt = {}; for (const k in notes) nt[k] = notes[k].value;
      const d = await api("/api/journal/entry", { method: "POST", json: { ...C.base(), entry_type: typeSel.value, scheme: schemeSel.value ? +schemeSel.value : null, week: weekSel.value || null, row: lessonSel.value ? +lessonSel.value : null, date: d1.value, date_to: d2.value, notes: nt } }); open(d.id); }) }, "GENERATE JOURNAL ENTRY");
    return h("div", { class: "card" }, h("h3", {}, "Professional Journal"), h("div", { class: "row" }, ...C.nodes), h("div", { class: "row" }, field("Type of journal entry", typeSel), field("Date or start of range", d1), field("End date (optional)", d2)),
      h("div", { class: "row" }, field("Scheme of Work", schemeSel), field("Week", weekSel), field("Lesson / teaching period", lessonSel)),
      h("h4", {}, "Your notes and observations (optional)"), h("div", { class: "grid2" }, ...nb),
      h("p", { class: "mut" }, "The system does not write classroom events, learner results or challenges. Your notes are kept exactly as you wrote them and labelled as teacher-provided; AI suggestions are labelled separately and are prompts only."), h("p", {}, btn));
  }
  function draw() { out.replaceChildren(); form.replaceChildren({ scheme: schemeForm, lesson_plan: lessonForm, assignment: () => paperForm("assignment"), assessment: () => paperForm("assessment"), journal: journalForm }[typeSel.value]()); }
  draw();
}

/* ------------------------------------------------------------- editors for the new document kinds */
function paperEditor(body, c, id, locked) {
  const m = c.meta, P = c.paper, T = c.teacher;
  body.append(h("div", { class: "card" }, h("h2", {}, P.title), h("div", { class: "mut" }, `Teacher: ${m.teacher} · Grade ${m.grade} ${m.learning_area} · Term ${m.term} ${m.year} · Total ${m.total_marks} marks · Curriculum ${m.curriculum_version || ""}`),
    h("label", {}, "Instructions to the learner"), lines(P, "instructions", locked, 4)));
  const qs = h("div", { class: "card" }, h("h3", {}, "Learner paper"));
  P.questions.forEach(q => qs.append(h("div", { class: "pill" }, h("div", { class: "mut" }, `Q${q.no} · ${q.marks} mark${q.marks === 1 ? "" : "s"} (locked) · ${q.level} · ${q.difficulty} · ${q.unit_title}`), ta(q, "text", locked, 3))));
  qs.append(h("p", { class: "mut" }, `Marks add up to ${P.questions.reduce((a, q) => a + q.marks, 0)} of ${m.total_marks}.`)); body.append(qs);
  const tc = h("div", { class: "card" }, h("h3", {}, "Teacher only - marking scheme"), h("p", { class: "mut" }, "Not part of the learner copy. Marking-point wording can be edited; marks cannot."));
  T.marking_scheme.forEach(q => tc.append(h("div", { class: "pill" }, h("b", {}, `Q${q.no} (${q.marks})`), ...q.criteria.map(cr => h("div", { class: "row" }, h("div", { style: "flex:5" }, ta(cr, "point", locked, 2)), h("div", { class: "mut", style: "flex:1" }, cr.marks + " mark(s)"))))));
  tc.append(h("h4", {}, "Marking guidance"), h("ul", {}, ...T.guidance.map(x => h("li", {}, x))));
  if (T.feedback_guide) tc.append(h("h4", {}, "Teacher feedback guide"), h("ul", {}, ...T.feedback_guide.map(x => h("li", {}, x))));
  body.append(tc);
}
function journalEntryEditor(body, c, id, locked) {
  const m = c.meta, LAB = { scheme: "From the scheme of work (planned)", teacher: "Teacher-provided", "scheme+teacher": "Scheme and teacher", ai_suggestion: "AI suggestion - not a fact", blank: "To be completed by you" };
  const card = h("div", { class: "card" }, h("h2", {}, m.entry_type), h("div", { class: "mut" }, `Teacher: ${m.teacher} · ${m.learning_area ? "Grade " + m.grade + " " + m.learning_area : ""}`),
    h("p", { class: "mut" }, "Nothing here claims a lesson was taught or describes learner performance unless you wrote it."));
  c.sections.forEach(s => { const ro = locked || ["scheme", "scheme+teacher", "ai_suggestion"].includes(s.source);
    const t = h("textarea", { rows: Math.max(2, s.lines.length + 1) }); t.value = s.lines.filter(x => !(s.source === "blank" && x.startsWith("[Teacher to complete"))).join("\n"); t.disabled = ro;
    t.addEventListener("input", () => { s.lines = t.value.split("\n").filter(x => x.trim()); if (s.source === "blank" || s.source === "teacher") s.source = s.lines.length ? "teacher" : "blank"; });
    card.append(h("label", {}, h("b", {}, s.heading), " ", h("span", { class: "badge " + (s.source === "ai_suggestion" ? "b-info" : s.source === "teacher" ? "b-ok" : "b-draft") }, LAB[s.source] || s.source)), t); });
  body.append(card);
}
async function weekView(pid) {
  const d = await api("/api/lesson-plan/weekly/" + pid), m = d.package;
  const rows = d.plans.map((p, i) => h("tr", {}, h("td", {}, i + 1), h("td", {}, p.title), h("td", {}, badge(p.status)), h("td", {}, "v" + p.version),
    h("td", {}, h("button", { class: "sm ghost", onclick: () => location.hash = "doc/" + p.id }, "Preview / edit"), " ", h("button", { class: "sm ghost", onclick: async () => { if (!confirm("Regenerate this lesson plan from its own teachable unit?")) return; try { await api(`/api/documents/${p.id}/regenerate-lesson`, { method: "POST" }); toast("Regenerated"); route(); } catch (e) { toast(e.message, true); } } }, "Regenerate"),
      " ", h("button", { class: "sm ghost", onclick: () => download(p.id, "docx") }, "Word"), " ", h("button", { class: "sm ghost", onclick: () => download(p.id, "pdf") }, "PDF"))));
  $app.replaceChildren(h("div", { class: "card" }, h("p", {}, h("a", { href: "#create" }, "← Professional records")), h("h2", {}, `Weekly lesson plans - Grade ${m.grade} ${m.learning_area}, Term ${m.term}, Week ${m.week}`),
    h("div", { class: "mut" }, `Teacher: ${m.teacher} · ${d.plans.length} lessons from the approved scheme (${m.start_date || "dates not set"} to ${m.end_date || ""})`),
    h("p", {}, h("button", { onclick: () => download(pid, "docx") }, "Export all (Word, ZIP)"), " ", h("button", { class: "ghost", onclick: () => download(pid, "pdf") }, "Export all (PDF, ZIP)")),
    h("div", { class: "scroll" }, h("table", {}, h("tr", {}, ...["#", "Lesson plan", "Status", "Version", ""].map(x => h("th", {}, x))), ...rows))));
}

/* ------------------------------------------------------------- Timetable & calendar (administrators) */
async function timetableView() {
  const [av, rows, sch] = await Promise.all([api("/api/availability"), api("/api/allocations"), api("/api/school")]);
  const year = +((sch.settings || {}).year) || new Date().getFullYear();
  const cal = await api("/api/calendar?year=" + year);
  const isCfg = ME.role === "curriculum_admin";
  const have = {}; rows.forEach(r => { const k = r.grade + "|" + r.learning_area; (have[k] = have[k] || {})[r.source] = r; });
  const trs = av.map(a => { const k = a.grade + "|" + a.learning_area, cur = have[k] || {}; const inp = h("input", { type: "number", min: 1, max: 15, style: "width:80px", value: (cur.timetable || cur.config || cur.admin || {}).lessons_per_week || "" });
    const src = h("select", {}, h("option", { value: "timetable" }, "School timetable"), isCfg && h("option", { value: "config" }, "Authorised configuration"));
    return h("tr", {}, h("td", {}, (isNaN(a.grade) ? a.grade : "Grade " + a.grade)), h("td", {}, a.learning_area),
      h("td", {}, ["timetable", "config", "admin"].filter(s => cur[s]).map(s => `${s}: ${cur[s].lessons_per_week}`).join(" · ") || h("span", { class: "err" }, "not set")), h("td", {}, inp), h("td", {}, src),
      h("td", {}, h("button", { class: "sm", onclick: async () => { try { await api("/api/allocations", { method: "PUT", json: { grade: a.grade, learning_area: a.learning_area, lessons_per_week: +inp.value, source: src.value } }); toast("Saved"); timetableView(); } catch (e) { toast(e.message, true); } } }, "Save"))); });
  const calRows = [1, 2, 3].map(t => { const c = cal[t] || {}; const w = h("input", { type: "number", min: 1, max: 20, value: c.weeks || 13, style: "width:80px" }), hw = h("input", { type: "number", min: 1, max: 20, value: c.half_term_week || "", style: "width:80px", placeholder: "none" });
    return h("tr", {}, h("td", {}, "Term " + t), h("td", {}, w), h("td", {}, hw), h("td", {}, h("button", { class: "sm", onclick: async () => { try { await api("/api/calendar", { method: "PUT", json: { year, term: t, weeks: +w.value, half_term_week: hw.value ? +hw.value : null } }); toast("Saved"); } catch (e) { toast(e.message, true); } } }, "Save"))); });
  $app.replaceChildren(h("div", { class: "card" }, h("h2", {}, "Timetable allocation"), h("p", { class: "mut" }, "Lessons per week for each learning area. Teachers cannot change these; schemes of work use them. Priority: school timetable, then authorised configuration, then administrator adjustment."),
    h("div", { class: "scroll" }, h("table", {}, h("tr", {}, ...["Grade", "Learning area", "Current", "Lessons per week", "Source", ""].map(x => h("th", {}, x))), ...trs))),
    h("div", { class: "card" }, h("h2", {}, `Term calendar ${year}`), h("table", {}, h("tr", {}, ...["Term", "Weeks", "Half-term week", ""].map(x => h("th", {}, x))), ...calRows)));
}
