import { useState } from "react";
import { ChevronRight, File, Folder, RefreshCw, Search, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { trpc } from "@/lib/trpc";

const card = "soft-card rounded-[1.15rem] p-5";
const heading = "mt-1 text-lg font-bold text-[#28483f]";
const muted = "text-xs leading-5 text-[#718077]";
const field = "w-full rounded-lg border border-[#d8ded7] bg-[#fbfaf5] px-3 py-2 text-sm";
const roots = [["root", "My Drive"], ["sharedWithMe", "Shared with me"], ["sharedDrives", "Shared drives"]] as const;

export function NexusDriveLibrary() {
  const utils = trpc.useUtils();
  const options = trpc.smis.ai.drive.options.useQuery();
  const configured = options.data?.missingSettings.length === 0;
  const status = trpc.smis.ai.drive.status.useQuery(undefined, { enabled: configured, refetchOnWindowFocus: true });

  if (options.isLoading) return <p className={muted}>Checking Google Drive…</p>;
  if (options.error) return <p className="rounded-lg bg-[#f8e8e5] p-3 text-sm text-[#9c4038]">{options.error.message}</p>;
  if (!configured) return <section className={card}><h2 className={heading}>Google Drive is not configured yet</h2><p className={`mt-2 ${muted}`}>A system administrator must set these on the NEXUS server and restart it: {options.data?.missingSettings.join(", ")}.</p></section>;
  if (status.isLoading) return <p className={muted}>Checking your connection…</p>;
  if (status.error) return <p className="rounded-lg bg-[#f8e8e5] p-3 text-sm text-[#9c4038]">{status.error.message}</p>;

  const connected = status.data?.connected;
  return <div className="space-y-6">
    <Connection email={status.data?.googleEmail ?? null} needsReconnect={Boolean(status.data?.needsReconnect)} onChanged={() => void utils.smis.ai.drive.invalidate()} />
    {connected && <section className="grid gap-6 xl:grid-cols-2"><Browser /><Sources sources={status.data?.sources ?? []} /></section>}
    <Documents grades={options.data!.grades} areas={options.data!.learningAreas} />
    <Retrieve grades={options.data!.grades} areas={options.data!.learningAreas} />
  </div>;
}

function Connection({ email, needsReconnect, onChanged }: { email: string | null; needsReconnect: boolean; onChanged: () => void }) {
  const disconnect = trpc.smis.ai.drive.disconnect.useMutation({
    onSuccess: result => { toast.success(result.revoked ? "Google Drive disconnected" : "Disconnected. Also remove NEXUS at myaccount.google.com/permissions."); onChanged(); },
    onError: error => toast.error(error.message),
  });
  return <section className={`${card} flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between`}>
    <div><p className="eyebrow">Google Drive</p><h2 className={heading}>{email ? `Connected: ${email}` : "Not connected"}</h2>
      <p className={muted}>{needsReconnect ? "Google access expired or was revoked. Connect again." : "Read-only access. NEXUS indexes only the folders and files you add, and they stay private to you unless you share them with your school."}</p></div>
    <div className="flex flex-wrap gap-2">
      {(!email || needsReconnect) && <a className="action-button" href="/api/drive/connect">Connect Google Drive</a>}
      {email && <button className="quiet-button" disabled={disconnect.isPending} onClick={() => { if (window.confirm("Disconnect and delete everything NEXUS indexed from this Drive account?")) disconnect.mutate(); }}>Disconnect</button>}
    </div>
  </section>;
}

function Browser() {
  const utils = trpc.useUtils();
  const [trail, setTrail] = useState<Array<{ id: string; name: string }>>([{ id: "root", name: "My Drive" }]);
  const here = trail[trail.length - 1];
  const listing = trpc.smis.ai.drive.browse.useQuery({ location: here.id }, { retry: false });
  const add = trpc.smis.ai.drive.addSource.useMutation({
    onSuccess: () => { toast.success("Added. Press Sync to read it."); void utils.smis.ai.drive.status.invalidate(); },
    onError: error => toast.error(error.message),
  });
  return <article className={card}>
    <p className="eyebrow">1 · Choose</p><h2 className={heading}>Browse Drive</h2>
    <div className="mt-3 flex flex-wrap gap-2">{roots.map(([id, name]) => <button key={id} className="quiet-button" aria-pressed={trail[0].id === id} onClick={() => setTrail([{ id, name }])}>{name}</button>)}</div>
    <div className="mt-3 flex flex-wrap items-center gap-1 text-xs text-[#53675d]">{trail.map((step, i) => <span key={step.id} className="flex items-center gap-1">{i > 0 && <ChevronRight size={12} />}<button className="font-bold underline-offset-2 hover:underline" onClick={() => setTrail(trail.slice(0, i + 1))}>{step.name}</button></span>)}</div>
    <div className="mt-3 max-h-80 divide-y divide-[#eee9df] overflow-y-auto">
      {listing.isLoading && <p className={muted}>Loading…</p>}
      {listing.error && <p className="text-sm text-[#9c4038]">{listing.error.message}</p>}
      {listing.data?.map(item => <div key={item.id} className="flex items-center gap-2 py-2 text-sm">
        {item.isFolder ? <Folder size={15} className="shrink-0 text-[#1d6a57]" /> : <File size={15} className="shrink-0 text-[#718077]" />}
        {item.isFolder ? <button className="min-w-0 flex-1 truncate text-left font-semibold text-[#28483f]" onClick={() => setTrail([...trail, { id: item.id, name: item.name }])}>{item.name}</button> : <span className="min-w-0 flex-1 truncate text-[#42584f]">{item.name}</span>}
        {/* A whole shared drive is not selectable; pick a folder inside it. */}
        {item.readable && here.id !== "sharedDrives" && <button className="quiet-button" disabled={add.isPending} onClick={() => add.mutate({ driveFileId: item.id })}>Add</button>}
        {!item.readable && <span className={muted}>unsupported</span>}
      </div>)}
      {listing.data && !listing.data.length && <p className={muted}>This location is empty.</p>}
    </div>
  </article>;
}

type SourceRow = { id: number; name: string; kind: "folder" | "file"; sharedWithSchool: boolean; lastSyncedAt: Date | null };

function Sources({ sources }: { sources: SourceRow[] }) {
  const utils = trpc.useUtils();
  const [busy, setBusy] = useState<number | null>(null);
  const refresh = () => void utils.smis.ai.drive.invalidate();
  const onError = (error: { message: string }) => toast.error(error.message);
  const sync = trpc.smis.ai.drive.sync.useMutation();
  const share = trpc.smis.ai.drive.setSharing.useMutation({ onSuccess: refresh, onError });
  const remove = trpc.smis.ai.drive.removeSource.useMutation({ onSuccess: refresh, onError });

  const run = async (sourceId: number) => {
    setBusy(sourceId);
    let indexed = 0;
    const skip: string[] = [];
    try {
      // The server reads a few files per request so large folders do not time out.
      for (let round = 0; round < 120; round++) {
        const result = await sync.mutateAsync({ sourceId, skip });
        indexed += result.indexed;
        skip.push(...result.errors.map(e => e.fileId));
        result.errors.forEach(e => toast.error(`${e.name}: ${e.message}`));
        if (result.truncated && round === 0) toast.warning("Only the first 500 files (8 folder levels) are read. Add subfolders separately.");
        if (!result.remaining) break;
      }
      toast.success(indexed ? `Read ${indexed} new or changed file(s)` : "Sync finished. No newly readable files.");
    } catch (error) {
      toast.error((error as Error).message);
    } finally {
      setBusy(null);
      refresh();
    }
  };

  return <article className={card}>
    <p className="eyebrow">2 · Read</p><h2 className={heading}>Selected folders and files</h2>
    <p className={`mt-1 ${muted}`}>Press Sync after changing documents in Drive. Unchanged files are not downloaded again.</p>
    <div className="mt-3 space-y-2">
      {sources.map(source => <div key={source.id} className="rounded-lg border border-[#e7e2d7] p-3 text-sm">
        <b className="text-[#28483f]">{source.name}</b>
        <p className={muted}>{source.kind} · {source.lastSyncedAt ? `last synced ${new Date(source.lastSyncedAt).toLocaleString("en-KE")}` : "not yet synced"}</p>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <button className="action-button" disabled={busy !== null} onClick={() => void run(source.id)}><RefreshCw size={14} className={busy === source.id ? "animate-spin" : ""} />{busy === source.id ? "Reading…" : "Sync"}</button>
          <label className="flex items-center gap-2 text-xs text-[#53675d]"><input type="checkbox" checked={source.sharedWithSchool} onChange={e => share.mutate({ sourceId: source.id, sharedWithSchool: e.target.checked })} />Share with my school's AI users</label>
          <button className="quiet-button" disabled={busy !== null} onClick={() => { if (window.confirm(`Remove "${source.name}" and its indexed text from NEXUS? Drive is not changed.`)) remove.mutate({ sourceId: source.id }); }}><Trash2 size={14} />Remove</button>
        </div>
      </div>)}
      {!sources.length && <p className={muted}>Nothing selected yet.</p>}
    </div>
  </article>;
}

function Documents({ grades, areas }: { grades: string[]; areas: string[] }) {
  const utils = trpc.useUtils();
  const documents = trpc.smis.ai.drive.documents.useQuery();
  const classify = trpc.smis.ai.drive.setClassification.useMutation({ onSuccess: () => void utils.smis.ai.drive.documents.invalidate(), onError: error => toast.error(error.message) });
  const [open, setOpen] = useState<{ id: number; from: number } | null>(null);
  const content = trpc.smis.ai.drive.readDocument.useQuery({ documentId: open?.id ?? 1, fromPage: open?.from ?? 1 }, { enabled: open !== null });
  const select = "rounded-md border border-[#d8ded7] bg-[#fbfaf5] px-2 py-1 text-xs";
  return <section className={card}>
    <p className="eyebrow">3 · Check</p><h2 className={heading}>Indexed documents</h2>
    <p className={`mt-1 ${muted}`}>Confirm the grade and learning area. NEXUS leaves them blank rather than guessing.</p>
    {documents.error && <p className="mt-2 text-sm text-[#9c4038]">{documents.error.message}</p>}
    <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[720px] text-left text-xs">
      <thead><tr className="border-y border-[#e7e2d7] uppercase tracking-wide text-[#718077]"><th className="py-2">Document</th><th>Status</th><th>Grade</th><th>Learning area</th><th /></tr></thead>
      <tbody>{documents.data?.map(doc => <tr key={doc.id} className="border-b border-[#eee9df] align-top">
        <td className="py-2 pr-3"><b className="text-[#28483f]">{doc.name}</b><span className="block text-[#718077]">{doc.folderPath}{doc.driveModifiedAt ? ` · modified ${new Date(doc.driveModifiedAt).toLocaleDateString("en-KE")}` : ""}{doc.mine ? "" : " · shared by a colleague"}</span></td>
        <td className="pr-3">{doc.status === "indexed" ? `Read (${doc.pageCount})` : doc.status.replace("_", " ")}{doc.statusDetail && <span className="block max-w-[16rem] text-[#9c4038]">{doc.statusDetail}</span>}</td>
        <td><select aria-label={`Grade of ${doc.name}`} className={select} disabled={!doc.mine} value={doc.grade ?? ""} onChange={e => classify.mutate({ documentId: doc.id, grade: e.target.value || null, learningArea: doc.learningArea })}><option value="">Not set</option>{grades.map(g => <option key={g}>{g}</option>)}</select></td>
        <td><select aria-label={`Learning area of ${doc.name}`} className={select} disabled={!doc.mine} value={doc.learningArea ?? ""} onChange={e => classify.mutate({ documentId: doc.id, grade: doc.grade, learningArea: e.target.value || null })}><option value="">Not set</option>{areas.map(a => <option key={a}>{a}</option>)}</select></td>
        <td>{doc.status === "indexed" && <button className="quiet-button" onClick={() => setOpen({ id: doc.id, from: 1 })}>View text</button>}</td>
      </tr>)}
      {documents.data && !documents.data.length && <tr><td colSpan={5} className="py-6 text-center text-[#718077]">No documents yet.</td></tr>}</tbody>
    </table></div>
    {open && <div className="mt-4 rounded-lg border border-[#d8ded7] bg-white p-4 text-[#17231f]">
      <div className="flex flex-wrap items-center justify-between gap-2"><b className="text-sm">{content.data?.name ?? "Loading…"}</b><div className="flex gap-2">
        <button className="quiet-button" disabled={open.from <= 1} onClick={() => setOpen({ ...open, from: Math.max(1, open.from - 5) })}>Previous</button>
        <button className="quiet-button" disabled={open.from + 5 > (content.data?.pageCount ?? 0)} onClick={() => setOpen({ ...open, from: open.from + 5 })}>Next</button>
        <button className="quiet-button" onClick={() => setOpen(null)}>Close</button></div></div>
      {content.error && <p className="text-sm text-[#9c4038]">{content.error.message}</p>}
      <div className="mt-3 max-h-96 overflow-y-auto">{content.data?.pages.map(p => <div key={p.number} className="mb-4"><p className="text-[.65rem] font-bold uppercase text-[#1d6a57]">{p.locator}</p><pre className="whitespace-pre-wrap font-sans text-xs leading-6">{p.content}</pre></div>)}</div>
    </div>}
  </section>;
}

function Retrieve({ grades, areas }: { grades: string[]; areas: string[] }) {
  const [form, setForm] = useState({ grade: "Grade 7", learningArea: "English", query: "" });
  const [sent, setSent] = useState<typeof form | null>(null);
  const result = trpc.smis.ai.drive.retrieve.useQuery(sent ?? form, { enabled: sent !== null });
  return <section className={card}>
    <p className="eyebrow">4 · Retrieve</p><h2 className={heading}>Find curriculum content</h2>
    <form className="mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_2fr_auto]" onSubmit={e => { e.preventDefault(); if (sent) void result.refetch(); setSent({ ...form }); }}>
      <select aria-label="Grade" className={field} value={form.grade} onChange={e => setForm({ ...form, grade: e.target.value })}>{grades.map(g => <option key={g}>{g}</option>)}</select>
      <select aria-label="Learning area" className={field} value={form.learningArea} onChange={e => setForm({ ...form, learningArea: e.target.value })}>{areas.map(a => <option key={a}>{a}</option>)}</select>
      <input aria-label="Words to find" className={field} placeholder="Optional words, e.g. listening and speaking" value={form.query} onChange={e => setForm({ ...form, query: e.target.value })} />
      <button className="action-button"><Search size={15} />Search</button>
    </form>
    {result.error && <p className="mt-3 text-sm text-[#9c4038]">{result.error.message}</p>}
    {result.data?.message && <p className="mt-3 rounded-lg bg-[#edf2ed] p-3 text-sm text-[#53675d]">{result.data.message}</p>}
    {result.data?.documents.map(d => <p key={d.id} className="mt-2 text-xs text-[#42584f]">Source: {d.webViewLink ? <a className="font-bold underline" href={d.webViewLink} target="_blank" rel="noopener noreferrer">{d.name}</a> : <b>{d.name}</b>} · {d.pageCount} page(s)/section(s) · version {d.revisionId}</p>)}
    {result.data?.passages.map(p => <article key={`${p.documentId}-${p.page}`} className="mt-3 rounded-lg border border-[#e7e2d7] bg-[#fbfaf5] p-3"><p className="text-[.65rem] font-bold uppercase text-[#1d6a57]">{p.documentName} · {p.locator}</p><pre className="mt-2 max-h-56 overflow-y-auto whitespace-pre-wrap font-sans text-xs leading-6 text-[#42584f]">{p.content}</pre></article>)}
  </section>;
}
