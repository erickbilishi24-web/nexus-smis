"use strict";
/* Curriculum Management: Grade -> Learning area -> design, with UPDATE, TRAIN MODEL, versions, restore. */
const gradeLabel = g => (isNaN(g) ? g : "Grade " + g);
const fmtD = s => s ? String(s).replace("T", " ").slice(0, 16) : "-";
const STATUS_CLASS = s => /TRAINED|legacy|completed/i.test(s || "") ? "b-ok" : /fail|invalid|needs/i.test(s || "") ? "b-bad" : "b-draft";

function modal(title, ...kids) {
  const bg = h("div", { style: "position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:50;display:flex;align-items:flex-start;justify-content:center;overflow:auto;padding:24px" });
  const box = h("div", { class: "card", style: "max-width:900px;width:100%;background:#fff" }, h("div", { class: "row", style: "justify-content:space-between" }, h("h2", {}, title), h("button", { class: "ghost sm", onclick: () => bg.remove() }, "Close")), ...kids);
  bg.append(box); document.body.append(bg); return { close: () => bg.remove(), box };
}
async function pollJob(path, onTick, done) {
  for (;;) { const d = await api(path); onTick(d); if (done(d)) return d; await new Promise(r => setTimeout(r, 1200)); }
}

async function currView() {
  const T = await api("/api/curriculum/tree"), can = T.can_manage;
  const host = h("div", {});
  const refresh = (full) => async () => { try { const r = await api("/api/curriculum/refresh", { method: "POST", json: { full } }); toast(r.jobs.length ? `${r.jobs.length} design(s) being refreshed` : "Everything is already up to date"); setTimeout(currView, 1500); } catch (e) { toast(e.message, true); } };
  $app.replaceChildren(h("div", { class: "card" }, h("h2", {}, "Curriculum management"),
    h("p", { class: "mut" }, "Official KICD designs are the single source of truth. Replacing a design stores a new version; it only becomes active after TRAIN MODEL succeeds, and the previous version is kept."),
    can ? h("p", {}, h("button", { class: "ghost", onclick: () => openUpdate(null) }, "Upload designs (PDF or ZIP)"), " ", h("button", { class: "ghost", onclick: refresh(false) }, "Refresh knowledge base (changed only)"), " ", h("button", { class: "ghost", onclick: () => confirm("Re-validate and re-index every active design?") && refresh(true)() }, "Full re-index"))
        : h("p", { class: "mut" }, "You can view the curriculum. Uploading, training and restoring need curriculum-administrator rights.")),
    host);
  if (!T.tree.length) host.append(h("div", { class: "card" }, "No curriculum designs yet."));
  for (const g of T.tree) {
    const rows = g.areas.map(a => h("tr", {},
      h("td", {}, h("b", {}, a.learning_area), h("div", { class: "mut", style: "font-size:12px" }, a.file_name)),
      h("td", {}, "v" + a.version_no + (a.curriculum_version ? " · " + a.curriculum_version : "")), h("td", {}, fmtD(a.uploaded_at)), h("td", {}, fmtD(a.trained_at)),
      h("td", {}, h("span", { class: "badge " + STATUS_CLASS(a.status) }, a.status || "-"), a.pending && h("div", { class: "mut", style: "font-size:12px" }, `v${a.pending.version_no} waiting: ${a.pending.status}`)),
      h("td", {}, `${a.strands} strands · ${a.sub_strands} sub-strands · ${a.official_lessons || 0} official lessons · ${a.allocated_lessons || 0} allocated · ${a.units} units`, a.allocated_lessons ? h("div", { class: "mut", style: "font-size:12px" }, "Lessons allocated by the school (not stated in the KICD design)") : null),
      h("td", { style: "white-space:nowrap" },
        can && h("button", { class: "sm", onclick: () => openUpdate(a) }, "UPDATE"), " ",
        can && h("button", { class: "sm", onclick: () => openTrain(a.pending ? a.pending.id : a.id, a) }, "TRAIN MODEL"), " ",
        h("button", { class: "sm ghost", onclick: () => openVersions(a) }, "Versions"), " ", h("button", { class: "sm ghost", onclick: () => location.hash = "sub/" + a.id }, "Open"))));
    host.append(h("div", { class: "card" }, h("h3", {}, gradeLabel(g.grade)), h("div", { class: "scroll" }, h("table", {}, h("tr", {}, ...["Learning area", "Version", "Uploaded", "Last trained", "Status", "Content", ""].map(x => h("th", {}, x))), ...rows))));
  }

  /* ---------------- UPDATE */
  function openUpdate(target) {
    const m = modal(target ? `Update ${gradeLabel(target.grade)} ${target.learning_area}` : "Upload curriculum designs"); const body = h("div", {}); m.box.append(body);
    const file = h("input", { type: "file", accept: ".pdf,.zip" });
    const go = h("button", {}, "Upload and check");
    body.append(h("p", {}, target ? "Choose the replacement PDF for this design. It will be validated against this grade and learning area before anything is stored." : "Choose a PDF, or a ZIP of PDFs. Each file is matched to its grade and learning area."), file, h("p", {}, go));
    go.onclick = async () => {
      if (!file.files[0]) return toast("Choose a file first", true);
      go.disabled = true; go.textContent = "Checking…"; const fd = new FormData(); fd.append("file", file.files[0]); if (target) fd.append("target_doc_id", target.id);
      try { const j = await api("/api/curriculum/update/analyze", { method: "POST", form: fd }); const jd = await pollJob("/api/jobs/" + j.job, () => { }, d => d.status !== "running");
        if (jd.status === "failed") throw new Error(jd.result.error); review(jd.result); } catch (e) { toast(e.message, true); go.disabled = false; go.textContent = "Upload and check"; }
    };
    function review(A) {
      const sel = {}; const areas = [...new Set(T.tree.flatMap(g => g.areas.map(a => a.learning_area)))].sort();
      const rows = A.items.map(it => {
        const ok = ["new_version", "new_design", "unmapped"].includes(it.status), tgt = it.target || {}; if (ok && it.status !== "unmapped") sel[it.index] = { grade: tgt.grade, learning_area: tgt.learning_area, on: true };
        const g = h("input", { value: tgt.grade || "", placeholder: "Grade e.g. 7 or PP1", style: "width:90px" }), a = h("input", { value: tgt.learning_area || "", placeholder: "Learning area", list: "areas" });
        const on = h("input", { type: "checkbox", style: "width:auto", checked: !!sel[it.index], disabled: !ok });
        const upd = () => { sel[it.index] = { grade: g.value.trim(), learning_area: a.value.trim(), on: on.checked }; }; [g, a, on].forEach(x => x.onchange = upd); if (it.status === "unmapped") upd();
        const label = { new_version: "New version", new_design: "New design", identical: "Identical - nothing to do", mismatch: "Wrong file for this design", invalid: "Invalid", skipped: "Skipped", unmapped: "Choose grade and area" }[it.status];
        return h("tr", {}, h("td", {}, on), h("td", {}, it.member, h("div", { class: "mut", style: "font-size:12px" }, it.pages ? it.pages + " pages" : "")),
          h("td", {}, it.status === "unmapped" ? [g, a] : (tgt.grade ? `${gradeLabel(tgt.grade)} ${tgt.learning_area}` : "-")),
          h("td", {}, it.existing ? `v${it.existing.version_no} ${it.existing.curriculum_version || ""} (${fmtD(it.existing.uploaded_at)})` : "-"), h("td", {}, it.proposed ? `v${it.proposed.version_no} ${it.proposed.curriculum_version || ""}` : "-"),
          h("td", {}, h("span", { class: "badge " + (ok ? "b-info" : "b-bad") }, label), ...(it.warnings || []).map(w => h("div", { class: "err", style: "font-size:12px" }, w))));
      });
      const conf = h("button", {}, "Confirm and store as new version(s)");
      body.replaceChildren(h("datalist", { id: "areas" }, ...areas.map(x => h("option", { value: x }))), h("p", { class: "mut" }, "Nothing has been replaced yet. Stored files become inactive versions until you run TRAIN MODEL."),
        h("div", { class: "scroll" }, h("table", {}, h("tr", {}, ...["Store", "File", "Detected / target", "Current", "Proposed", "Result"].map(x => h("th", {}, x))), ...rows)), ...(A.extraction_problems || []).map(p => h("div", { class: "err" }, p)), h("p", {}, conf));
      conf.onclick = async () => {
        const chosen = Object.entries(sel).filter(([, v]) => v.on).map(([i, v]) => ({ index: +i, grade: v.grade, learning_area: v.learning_area }));
        if (!chosen.length) return toast("Nothing selected to store", true); conf.disabled = true;
        try { const r = await api("/api/curriculum/update/confirm", { method: "POST", json: { token: A.token, selections: chosen } }); const st = r.stored || [];
          body.replaceChildren(h("p", { class: "ok" }, `${st.length} design version(s) stored. The previous versions are untouched and still active.`), h("p", {}, "Run TRAIN MODEL to validate and activate the new version."),
            ...st.map(s => h("button", { class: "sm", style: "margin-right:6px", onclick: () => { m.close(); openTrain(s.doc_id, { grade: s.grade, learning_area: s.learning_area, version_no: s.version_no }); } }, `TRAIN MODEL - ${gradeLabel(s.grade)} ${s.learning_area} v${s.version_no}`)));
          currView(); } catch (e) { toast(e.message, true); conf.disabled = false; }
      };
    }
  }

  /* ---------------- TRAIN MODEL */
  async function openTrain(docId, a) {
    const m = modal(`Train model - ${gradeLabel(a.grade)} ${a.learning_area}${a.version_no ? " (v" + a.version_no + ")" : ""}`); const body = h("div", {}); m.box.append(body);
    let jid;
    try { jid = (await api(`/api/curriculum/${docId}/train`, { method: "POST" })).job; } catch (e) { body.append(h("p", { class: "err" }, e.message)); return; }
    const render = d => {
      const stages = d.stages || [], done = d.status === "completed";
      const list = stages.map((s, i) => { const state = (done || i < d.stage_no) ? "✓" : (i === d.stage_no ? (d.status === "failed" || d.status === "needs_input" ? "✗" : "…") : "·"); return h("div", { style: "padding:2px 0;" + (i === d.stage_no && !done ? "font-weight:700" : "") }, `${state}  ${s}`); });
      const stats = d.stats || {};
      const parts = [h("div", {}, ...list)];
      if (Object.keys(stats).length) parts.push(h("table", {}, ...Object.entries(stats).map(([k, v]) => h("tr", {}, h("td", {}, k.replace(/_/g, " ")), h("td", {}, typeof v === "object" ? JSON.stringify(v) : String(v))))));
      if (done) parts.unshift(h("p", { class: "ok", style: "font-size:18px;font-weight:700" }, "TRAINING COMPLETED - the new version is active."));
      else if (d.status === "failed") parts.unshift(h("p", { class: "err", style: "font-weight:700" }, "Training failed. The previous version is still active. " + (d.error || "")));
      else if (d.status === "needs_input") parts.unshift(h("p", { class: "err", style: "font-weight:700" }, d.error), lessonFix(d));
      else parts.unshift(h("p", {}, "Training in progress - " + (stages[d.stage_no] || "")));
      const lg = h("pre", { style: "max-height:220px;overflow:auto;background:#f6f6f6;padding:8px;font-size:12px;display:none" }, (d.log || []).join("\n"));
      parts.push(h("p", {}, h("button", { class: "ghost sm", onclick: () => lg.style.display = lg.style.display === "none" ? "block" : "none" }, "Detailed report"), done && " ", done && h("button", { class: "ghost sm", onclick: async () => { const r = await api(`/api/curriculum/${docId}/affected`); toast(r.length ? `${r.length} existing record(s) were made from an earlier version; they keep their original version reference` : "No existing records depend on an earlier version"); } }, "Records from earlier version?")), lg);
      body.replaceChildren(...parts);
    };
    const lessonFix = d => { const box = h("div", { class: "card" }); const total = h("input", { type: "number", min: 1, placeholder: "Total official lessons for the design" });
      box.append(h("p", {}, "Enter the official total number of lessons for this design (from the curriculum's suggested lessons). They will be shared across the sub-strands without a stated count; you can adjust each afterwards."), total,
        h("p", {}, h("button", { onclick: async () => { try { await api(`/api/curriculum/${docId}/lessons`, { method: "POST", json: { distribute_total: +total.value } }); toast("Lesson counts set - restarting training"); m.close(); openTrain(docId, a); } catch (e) { toast(e.message, true); } } }, "Save and retry training"))); return box; };
    render({ stages: [], stage_no: 0, status: "queued" });
    try { const fin = await pollJob("/api/train/" + jid, render, d => ["completed", "failed", "needs_input"].includes(d.status)); if (fin.status === "completed") currView(); }
    catch (e) { body.append(h("p", { class: "err" }, e.message)); }
  }

  /* ---------------- versions */
  async function openVersions(a) {
    const V = await api(`/api/curriculum/${a.id}/versions`); const m = modal(`Version history - ${gradeLabel(a.grade)} ${a.learning_area}`);
    const rows = V.map(v => h("tr", {}, h("td", {}, "v" + v.version_no), h("td", {}, v.file_name, h("div", { class: "mut", style: "font-size:12px" }, v.curriculum_version || "")), h("td", {}, fmtD(v.uploaded_at)), h("td", {}, fmtD(v.trained_at)),
      h("td", {}, h("span", { class: "badge " + (v.is_active ? "b-ok" : "b-draft") }, v.is_active ? "ACTIVE" : "inactive"), h("div", { class: "mut", style: "font-size:12px" }, v.train_status || "")),
      h("td", {}, can && !v.is_active && h("button", { class: "sm", onclick: async () => { if (!confirm(`Make version ${v.version_no} the active curriculum?`)) return; try { await api(`/api/curriculum/${v.id}/restore`, { method: "POST" }); toast("Version restored"); m.close(); currView(); } catch (e) { toast(e.message, true); } } }, "Restore"), " ",
        can && h("button", { class: "sm ghost", onclick: async () => { const r = await api(`/api/curriculum/${v.id}/affected`); toast(r.length ? `${r.length} record(s) were generated from other versions of this design` : "No records from other versions"); } }, "Affected records"))));
    m.box.append(h("div", { class: "scroll" }, h("table", {}, h("tr", {}, ...["Version", "File", "Uploaded", "Trained", "Status", ""].map(x => h("th", {}, x))), ...rows)),
      h("p", { class: "mut" }, "Records already approved keep the version they were generated from; they are never rewritten when the curriculum changes."));
  }
}
