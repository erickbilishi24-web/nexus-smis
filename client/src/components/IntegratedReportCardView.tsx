import { useEffect, useMemo, useState } from "react";
import { Download, Printer, RefreshCw, Sparkles } from "lucide-react";
import { PDFDocument, StandardFonts, rgb } from "pdf-lib";
import { toast } from "sonner";
import { trpc } from "@/lib/trpc";

import { toUserError } from "@/lib/errorText";
type AssessmentType = "mid_term" | "end_term";
type GradeOption = { id: number; name: string; stream?: string | null };
type GradingRow = { code: string; label: string; min: number; max: number };
const MAGENTA = "#d000b9";
type ReportCardStyle = { showLogo?: boolean; showAddress?: boolean; showPhone?: boolean; showEmail?: boolean; showMotto?: boolean; layoutStyle?: "classic" | "compact" | "modern" | "executive" | "minimal"; colorTheme?: "emerald" | "navy" | "gold" | "magenta" };
const reportTheme = (name?: ReportCardStyle["colorTheme"]) => ({
  emerald: { primary: "#1d6a57", accent: "#d99b3d", border: "#245447", surface: "#edf6ef" },
  navy: { primary: "#173b67", accent: "#4e86c7", border: "#173b67", surface: "#eef3fa" },
  gold: { primary: "#805b16", accent: "#d99b3d", border: "#805b16", surface: "#fff8e6" },
  magenta: { primary: "#8d147d", accent: "#d000b9", border: "#242477", surface: "#fff0fb" },
}[name ?? "emerald"] ?? { primary: "#1d6a57", accent: "#d99b3d", border: "#245447", surface: "#edf6ef" });
const gradeLabels = ["Grade 7", "Grade 8", "Grade 9"];

const levelLabel = (level: string | null, gradingScale?: GradingRow[]) => {
  if (!level) return "-";
  const configured = gradingScale?.find(row => row.code === level)?.label;
  if (configured) return configured;
  if (level.startsWith("EE")) return `Exceeding Expectations ${level.slice(2)}`;
  if (level.startsWith("ME")) return `Meeting Expectations ${level.slice(2)}`;
  if (level.startsWith("AE")) return `Approaching Expectations ${level.slice(2)}`;
  return `Below Expectations ${level.slice(2)}`;
};

const numeric = (value: number | null | undefined) => value == null ? "-" : Math.round(value);

export function IntegratedReportCardView({ canReview = false }: { canReview?: boolean }) {
  const settings = trpc.smis.settings.get.useQuery();
  const commentAccess = trpc.smis.assessments.commentAccess.useQuery();
  const mayComment = canReview || commentAccess.data === true;
  const learners = trpc.smis.reports.learners.useQuery();
  const catalog = trpc.smis.people.catalog.useQuery();
  const [learnerId, setLearnerId] = useState<number | null>(null);
  const [gradeId, setGradeId] = useState<number | null>(null);
  const [academicYear, setAcademicYear] = useState(new Date().getFullYear());
  const [term, setTerm] = useState("Term 1");
  const [assessmentType, setAssessmentType] = useState<AssessmentType>("mid_term");
  const [classTeacherComment, setClassTeacherComment] = useState("");
  const [headTeacherComment, setHeadTeacherComment] = useState("");
  const [selectedLearnerIds, setSelectedLearnerIds] = useState<number[]>([]);
  const [generatedReports, setGeneratedReports] = useState<any[]>([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [generationError, setGenerationError] = useState<string | null>(null);
  const [generationProgress, setGenerationProgress] = useState({ completed: 0, total: 0 });
  const [isDownloadingPdf, setIsDownloadingPdf] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const utils = trpc.useUtils();

  useEffect(() => {
    if (!settings.data) return;
    setAcademicYear(settings.data.academicYear);
    setTerm(settings.data.currentTerm);
  }, [settings.data?.academicYear, settings.data?.currentTerm]);
  useEffect(() => {
    if (gradeId || !catalog.data?.grades.length) return;
    setGradeId(catalog.data.grades[0].id);
  }, [catalog.data?.grades, gradeId]);
  const gradeLearners = useMemo(() => (learners.data ?? []).filter(row => !gradeId || row.gradeId === gradeId), [learners.data, gradeId]);
  useEffect(() => {
    if (!gradeLearners.length) { setLearnerId(null); setSelectedLearnerIds([]); setGeneratedReports([]); return; }
    if (!learnerId || !gradeLearners.some(row => row.id === learnerId)) setLearnerId(gradeLearners[0].id);
    setSelectedLearnerIds(current => current.filter(id => gradeLearners.some(row => row.id === id)));
    setGeneratedReports([]);
  }, [gradeLearners, learnerId]);
  const report = trpc.smis.reports.reportCard.useQuery({ learnerId: learnerId ?? 0, academicYear, term, assessmentType }, { enabled: learnerId !== null });
  useEffect(() => {
    if (!report.data) return;
    setClassTeacherComment(report.data.report?.classTeacherComment ?? "");
    setHeadTeacherComment(report.data.report?.headTeacherComment ?? "");
  }, [report.data?.learner.id, report.data?.academicYear, report.data?.term, report.data?.assessmentType, report.data?.report?.updatedAt]);
  useEffect(() => {
    setGeneratedReports([]);
  }, [academicYear, term, assessmentType]);
  const commentCategory = (report.data?.overall ?? "ME") as "BE" | "AE" | "ME" | "EE";
  const classCommentBank = trpc.smis.reports.commentBank.useQuery({ category: commentCategory, role: "class_teacher" }, { enabled: mayComment });
  const principalCommentBank = trpc.smis.reports.commentBank.useQuery({ category: commentCategory, role: "principal" }, { enabled: mayComment && canReview });
  const saveComments = trpc.smis.reports.saveReportCardComments.useMutation({
    onSuccess: async () => { toast.success("Report-card comments saved"); await utils.smis.reports.reportCard.invalidate(); },
    onError: error => toast.error(toUserError(error)),
  });
  const generateRemark = trpc.smis.reports.generateAcademicRemark.useMutation({
    onSuccess: result => { setClassTeacherComment(result.remark); toast.success("AI remark generated — review it before saving"); },
    onError: error => toast.error(toUserError(error)),
  });
  const result = report.data;
  const status = result?.assessmentStatus ?? "draft";
  const selectedGrade = catalog.data?.grades.find((row: GradeOption) => row.id === gradeId);
  const allLearnersSelected = gradeLearners.length > 0 && gradeLearners.every(row => selectedLearnerIds.includes(row.id));
  const toggleLearner = (id: number) => setSelectedLearnerIds(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id]);
  const generateSelectedReports = async () => {
    if (!selectedLearnerIds.length) { setGenerationError("Select at least one learner before generating report cards."); return; }
    setIsGenerating(true); setGenerationError(null); setGeneratedReports([]); setGenerationProgress({ completed: 0, total: selectedLearnerIds.length });
    try {
      const reports: any[] = [];
      for (const id of selectedLearnerIds) {
        const next = await utils.smis.reports.reportCard.fetch({ learnerId: id, academicYear, term, assessmentType });
        reports.push(next);
        setGeneratedReports([...reports]);
        setGenerationProgress({ completed: reports.length, total: selectedLearnerIds.length });
      }
      toast.success(`${reports.length} report card${reports.length === 1 ? "" : "s"} generated from saved teacher marks`);
    } catch (error) {
      // Preserve any cards already fetched so one failed learner does not
      // make successful cards disappear from a multi-learner generation.
      setGenerationError(toUserError(error));
    }
    finally { setIsGenerating(false); }
  };
  const refreshReportCards = async () => {
    setIsRefreshing(true);
    try {
      await report.refetch();
      if (generatedReports.length) {
        const refreshed = await Promise.all(selectedLearnerIds.map(id => utils.smis.reports.reportCard.fetch({ learnerId: id, academicYear, term, assessmentType })));
        setGeneratedReports(refreshed);
      }
      toast.success("Report cards refreshed with the latest saved marks");
    } catch (error) { toast.error(toUserError(error)); }
    finally { setIsRefreshing(false); }
  };
  const downloadReportsPdf = async () => {
    if (!generatedReports.length) return;
    setIsDownloadingPdf(true);
    try {
      const pdf = await PDFDocument.create();
      const regular = await pdf.embedFont(StandardFonts.Helvetica);
      const bold = await pdf.embedFont(StandardFonts.HelveticaBold);
      for (const report of generatedReports) {
        const page = pdf.addPage([595.28, 841.89]);
        const { height } = page.getSize();
        const documentSettings = (report.settings?.reportCardSettings ?? {}) as ReportCardStyle;
        const pdfTheme = reportTheme(documentSettings.colorTheme);
        const pdfRgb = (hex: string) => rgb(parseInt(hex.slice(1, 3), 16) / 255, parseInt(hex.slice(3, 5), 16) / 255, parseInt(hex.slice(5, 7), 16) / 255);
        let y = height - 42;
        const line = (text: string, size = 10, font = regular, color = rgb(0.08, 0.18, 0.15)) => { page.drawText(text.slice(0, 105), { x: 36, y, size, font, color }); y -= size + 7; };
        page.drawRectangle({ x: 28, y: 28, width: 539, height: height - 56, borderColor: pdfRgb(pdfTheme.border), borderWidth: documentSettings.layoutStyle === "compact" ? 2 : 3, color: pdfRgb(pdfTheme.surface), opacity: 0.18 });
        line(report.settings?.schoolName || "NEXUS-SMIS", documentSettings.layoutStyle === "compact" ? 16 : 18, bold, pdfRgb(pdfTheme.primary));
        if (documentSettings.showAddress !== false && report.settings?.address) line(report.settings.address, 9);
        if (documentSettings.showEmail !== false && report.settings?.email) line(report.settings.email, 9);
        if (documentSettings.showPhone !== false && report.settings?.phone) line(report.settings.phone, 9);
        if (documentSettings.showMotto !== false && report.settings?.motto) line(report.settings.motto, 9);
        line("LEARNER ASSESSMENT REPORT CARD", documentSettings.layoutStyle === "compact" ? 11 : 13, bold, pdfRgb(pdfTheme.accent));
        line(`Learner: ${report.learner.fullName} · ${report.learner.admissionNumber}`, 11, bold);
        line(`Grade: ${report.grade?.name ?? "-"}${report.grade?.stream ? ` · ${report.grade.stream}` : ""}`);
        line(`Term: ${term} · ${academicYear} · ${assessmentType === "mid_term" ? "Mid-Term" : "End-Term"}`);
        y -= 6;
        page.drawLine({ start: { x: 36, y }, end: { x: 559, y }, thickness: 1, color: pdfRgb(pdfTheme.border) }); y -= 18;
        line("Learning Area                                      Mark     Level     Facilitator", 9, bold);
        for (const row of report.marksheet ?? []) {
          const selectedMark = assessmentType === "mid_term" ? (row.midTerm ?? row.score) : (row.endTerm ?? row.score);
          const mark = selectedMark == null ? "-" : String(Math.round(selectedMark));
          line(`${String(row.subject?.name ?? "-").slice(0, 38).padEnd(40)} ${mark.padStart(5)}     ${String(row.cbcLevel ?? "-").padEnd(7)} ${String(row.teacherName ?? "-").slice(0, 28)}`, 9);
          if (y < 80) { line("Additional subjects continue on the next page.", 9, bold); break; }
        }
        y -= 5; line(`Report status: ${report.assessmentStatus ?? "draft"}`, 9, bold); line(`School motto: ${report.settings?.motto ?? "Better Schools · Brighter Futures"}`, 9);
      }
      const bytes = await pdf.save();
      const url = URL.createObjectURL(new Blob([bytes.buffer as ArrayBuffer], { type: "application/pdf" }));
      const anchor = document.createElement("a"); anchor.href = url; anchor.download = `nexus-report-cards-${academicYear}-${term.replace(/\s+/g, "-").toLowerCase()}.pdf`; anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast.success(`${generatedReports.length} report cards downloaded as PDF`);
    } catch (error) { toast.error(toUserError(error)); }
    finally { setIsDownloadingPdf(false); }
  };

  return <div className="page-enter space-y-5">
    <header className="flex flex-col gap-4 border-b border-[#dfdbd1] pb-5"><div><p className="eyebrow">Reports · learner assessment output</p><h1 className="mt-1 font-editorial text-3xl text-[#193d32]">Learner assessment report card</h1><p className="mt-2 text-sm text-[#69796f]">Select a Grade and learner to view the print-ready report-card template.</p></div></header>
    <section className="grid gap-3 rounded-xl border border-[#e7e2d7] bg-[#fffefa] p-4 sm:grid-cols-2 lg:grid-cols-5">
      <label className="text-xs font-bold text-[#53675d]">Grade<select value={gradeId ?? ""} onChange={event => setGradeId(Number(event.target.value))} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2.5 text-sm"><option value="" disabled>Select Grade</option>{gradeLabels.map((label, index) => { const grade = catalog.data?.grades.find((row: GradeOption) => row.name.replace(/\s+/g, " ").trim() === label); return <option key={label} value={grade?.id ?? `grade-${index + 7}`} disabled={!grade}>{label}{grade?.stream ? ` ${grade.stream}` : ""}</option>; })}</select></label>
      <label className="text-xs font-bold text-[#53675d]">Learner<select value={learnerId ?? ""} onChange={event => { const id = Number(event.target.value); setLearnerId(id); setSelectedLearnerIds([id]); setGeneratedReports([]); }} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2.5 text-sm"><option value="" disabled>Select learner</option>{gradeLearners.map(row => <option key={row.id} value={row.id}>{row.admissionNumber} · {row.fullName}</option>)}</select></label>
      <label className="text-xs font-bold text-[#53675d]">Academic year<input type="number" min="2000" max="2100" value={academicYear} onChange={event => setAcademicYear(Number(event.target.value))} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2.5 text-sm" /></label>
      <label className="text-xs font-bold text-[#53675d]">Term<select value={term} onChange={event => setTerm(event.target.value)} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2.5 text-sm"><option value="Term 1">Term 1</option><option value="Term 2">Term 2</option><option value="Term 3">Term 3</option></select></label>
      <label className="text-xs font-bold text-[#53675d]">Assessment type<select value={assessmentType} onChange={event => setAssessmentType(event.target.value as AssessmentType)} className="mt-2 w-full rounded-lg border border-[#d8ded7] bg-white px-3 py-2.5 text-sm"><option value="mid_term">Mid-Term</option><option value="end_term">End-Term</option></select></label>
    </section>
    <section className="rounded-xl border border-[#d8ded7] bg-[#fffefa] p-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div><h2 className="font-bold text-[#28483f]">Learners to process</h2><p className="mt-1 text-xs text-[#718077]">Select one learner, several learners, or the whole class. Generated cards use marks saved by each subject teacher.</p></div>
        <button type="button" onClick={() => setSelectedLearnerIds(allLearnersSelected ? [] : gradeLearners.map(row => row.id))} className="quiet-button">{allLearnersSelected ? "Clear all" : "Select whole class"}</button>
      </div>
      <div className="mt-3 grid max-h-56 gap-2 overflow-y-auto sm:grid-cols-2 lg:grid-cols-3">{gradeLearners.map(row => <label key={row.id} className="flex items-center gap-2 rounded-lg border border-[#e1e6df] bg-white px-3 py-2 text-sm text-[#39554a] hover:border-[#9fc5ad]"><input type="checkbox" checked={selectedLearnerIds.includes(row.id)} onChange={() => toggleLearner(row.id)} className="h-4 w-4 accent-[#1d6a57]" /><span className="min-w-0 truncate">{row.admissionNumber} · {row.fullName}</span></label>)}</div>
      <div className="mt-4 flex flex-wrap items-center gap-3"><button type="button" onClick={() => void generateSelectedReports()} disabled={isGenerating || selectedLearnerIds.length === 0} className="action-button disabled:opacity-60">{isGenerating ? `Generating ${generationProgress.completed}/${generationProgress.total}…` : `Generate report card${selectedLearnerIds.length === 1 ? "" : "s"}`} </button><span className="text-xs font-semibold text-[#718077]">{selectedLearnerIds.length} selected</span></div>
      {isGenerating && <div className="mt-3" aria-live="polite"><div className="mb-1 flex justify-between text-xs font-semibold text-[#53675d]"><span>Preparing report cards from saved teacher marks</span><span>{generationProgress.total ? Math.round((generationProgress.completed / generationProgress.total) * 100) : 0}%</span></div><div className="h-2 overflow-hidden rounded-full bg-[#e4ece5]"><div className="h-full rounded-full bg-[#1d6a57] transition-[width] duration-300" style={{ width: `${generationProgress.total ? (generationProgress.completed / generationProgress.total) * 100 : 0}%` }} /></div></div>}
      {generationError && <p className="mt-3 rounded-lg bg-[#fff1ee] p-3 text-sm text-[#a54032]">{generationError}</p>}
    </section>
    {generatedReports.length > 0 && <section className="space-y-4"><div className="print:hidden flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#d8ded7] bg-[#fffefa] p-3"><p className="text-sm font-bold text-[#28483f]">{generatedReports.length} generated report card{generatedReports.length === 1 ? "" : "s"}</p><div className="flex flex-wrap gap-2"><button type="button" onClick={() => void refreshReportCards()} disabled={isRefreshing} className="quiet-button disabled:opacity-60"><RefreshCw size={15} className={isRefreshing ? "animate-spin" : ""} />{isRefreshing ? "Refreshing…" : "Refresh"}</button><button type="button" onClick={() => window.print()} className="action-button"><Printer size={15} />Print all</button><button type="button" onClick={() => void downloadReportsPdf()} disabled={isDownloadingPdf} className="quiet-button disabled:opacity-60"><Download size={15} />{isDownloadingPdf ? "Preparing PDF…" : "Download PDF"}</button></div></div><div className="space-y-5">{generatedReports.map((item, index) => <VisionReportCard key={item.learner.id ?? index} result={item} assessmentType={assessmentType} term={term} academicYear={academicYear} status={item.assessmentStatus ?? "draft"} mayComment={false} classTeacherBank={undefined} principalBank={undefined} classTeacherComment={item.report?.classTeacherComment ?? ""} headTeacherComment={item.report?.headTeacherComment ?? ""} setClassTeacherComment={() => undefined} setHeadTeacherComment={() => undefined} saveComments={{ mutate: () => undefined }} />)}</div></section>}
    {generatedReports.length === 0 && report.isLoading && <p className="text-sm text-[#718077]">Loading the report from current assessment records…</p>}
    {!result && !report.isLoading && <VisionSampleCard schoolName={settings.data?.schoolName ?? "VISION PRIMARY AND JUNIOR SCHOOLS"} gradeName={selectedGrade?.name ?? "Grade 7"} />}
    {generatedReports.length === 0 && result && <><div className="mb-3 flex justify-end print:hidden"><button type="button" onClick={() => void refreshReportCards()} disabled={isRefreshing} className="quiet-button disabled:opacity-60"><RefreshCw size={15} className={isRefreshing ? "animate-spin" : ""} />{isRefreshing ? "Refreshing…" : "Refresh"}</button></div><VisionReportCard result={result} assessmentType={assessmentType} term={term} academicYear={academicYear} status={status} mayComment={mayComment} classTeacherBank={classCommentBank.data} principalBank={principalCommentBank.data} classTeacherComment={classTeacherComment} headTeacherComment={headTeacherComment} setClassTeacherComment={setClassTeacherComment} setHeadTeacherComment={setHeadTeacherComment} saveComments={saveComments} generateRemark={() => generateRemark.mutate({ learnerId: result.learner.id, academicYear, term, assessmentType })} generatingRemark={generateRemark.isPending} /></>}
    {generatedReports.length === 0 && report.error && <p className="rounded-lg bg-[#fbf5e5] p-3 text-sm text-[#76591d]">{toUserError(report.error)}</p>}
  </div>;
}

function VisionReportCard({ result, assessmentType, term, academicYear, status, mayComment, classTeacherBank, principalBank, classTeacherComment, headTeacherComment, setClassTeacherComment, setHeadTeacherComment, saveComments, generateRemark, generatingRemark }: { result: any; assessmentType: AssessmentType; term: string; academicYear: number; status: string; mayComment: boolean; classTeacherBank?: { categoryLabel: string; comments: Array<{ id: number; text: string }> }; principalBank?: { categoryLabel: string; comments: Array<{ id: number; text: string }> }; classTeacherComment: string; headTeacherComment: string; setClassTeacherComment: (value: string) => void; setHeadTeacherComment: (value: string) => void; saveComments: { mutate: (input: any) => void }; generateRemark?: () => void; generatingRemark?: boolean; }) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const rows = result.marksheet ?? [];
  const values = rows.map((row: any) => ({ mid: row.midTerm ?? (assessmentType === "mid_term" ? row.score : null), end: row.endTerm ?? (assessmentType === "end_term" ? row.score : null), avg: row.average ?? row.score }));
  const totalMid = values.reduce((sum: number, row: any) => sum + (row.mid ?? 0), 0);
  const totalEnd = values.reduce((sum: number, row: any) => sum + (row.end ?? 0), 0);
  const average = values.filter((row: any) => row.avg != null).length ? Math.round(values.reduce((sum: number, row: any) => sum + (row.avg ?? 0), 0) / values.filter((row: any) => row.avg != null).length) : null;
  const documentSettings = (result.settings.reportCardSettings ?? {}) as ReportCardStyle;
  const theme = reportTheme(documentSettings.colorTheme);
  const layoutClass = documentSettings.layoutStyle === "compact" ? "p-1 sm:p-2" : documentSettings.layoutStyle === "modern" ? "rounded-2xl p-2 sm:p-4" : "p-2 sm:p-4";
  return <article className={`report-card-print mx-auto max-w-5xl bg-white text-[#101052] shadow-sm ${layoutClass}`} style={{ border: `${documentSettings.layoutStyle === "compact" ? 2 : 4}px solid ${theme.border}` }}>
    <VisionHeader schoolName={result.settings.schoolName} motto={result.settings.motto} address={result.settings.address} phone={result.settings.phone} email={result.settings.email} logoPath={result.settings.logoPath} display={documentSettings} theme={theme} layoutStyle={documentSettings.layoutStyle} />
    <div className="grid grid-cols-6 border-2 border-[#242477] text-[11px] font-bold sm:text-sm"><div className="col-span-3 border-b border-r border-[#242477] p-1">NAME <span className="ml-2 uppercase">{result.learner.fullName}</span></div><div className="col-span-3 border-b border-[#242477] p-1">GRADE <span className="ml-2">{result.grade?.name ?? "-"}</span></div><div className="col-span-3 border-r border-[#242477] p-1">STREAM <span className="ml-2">{result.grade?.stream ?? "-"}</span></div><div className="col-span-1 border-r border-[#242477] p-1">TERM</div><div className="col-span-2 p-1">{term.toUpperCase()} · {academicYear}</div></div>
    <table className="mt-2 w-full border-collapse text-[9px] font-semibold sm:text-xs"><thead><tr className="text-white" style={{ backgroundColor: reportTheme("emerald").primary }}><th className="border border-[#242477] p-1 text-left">Learning Area</th><th className="border border-[#242477] p-1">M-Term</th><th className="border border-[#242477] p-1">E-Term</th><th className="border border-[#242477] p-1">AVG</th><th className="border border-[#242477] p-1">Performance Level</th><th className="border border-[#242477] p-1">Facilitator</th></tr></thead><tbody>{rows.map((row: any, index: number) => <tr key={row.subject.id}><td className="border border-[#242477] p-1">{row.subject.name}</td><td className="border border-[#242477] p-1 text-center">{numeric(values[index].mid)}</td><td className="border border-[#242477] p-1 text-center">{numeric(values[index].end)}</td><td className="border border-[#242477] p-1 text-center">{numeric(values[index].avg)}</td><td className="border border-[#242477] p-1 text-center">{levelLabel(row.cbcLevel, result.settings.gradingScale as GradingRow[] | undefined)}</td><td className="border border-[#242477] p-1 text-center">{row.teacherName ?? "-"}</td></tr>)}</tbody></table>
    <div className="grid grid-cols-4 border-2 border-t-0 border-[#242477] text-[9px] font-bold sm:text-xs"><div className="border-r border-[#242477] p-1">Total Scores</div><div className="border-r border-[#242477] p-1">{totalMid}/{rows.length * 100}</div><div className="border-r border-[#242477] p-1">{totalEnd}/{rows.length * 100}</div><div className="p-1">Termly Average: {average ?? "-"}/100</div></div>
    <PerformanceChart rows={rows} values={values} />
    <div className="mt-2 border-2 border-[#242477] text-[10px] sm:text-xs"><p className="border-b border-[#242477] p-1"><b>Class Teacher’s Comment:</b> {classTeacherComment || result.report?.classTeacherComment || "-"}</p><p className="p-1"><b>Head of Institution (PRINCIPAL) Comment:</b> {headTeacherComment || result.report?.headTeacherComment || "-"}</p></div>
    <div className="mt-2 border-t-2 border-[#242477] pt-1 text-center text-[9px] font-semibold sm:text-xs">This term closed on 01/08/{academicYear} · Next term opens on 25/08/{academicYear}</div>
    <div className="mt-3 grid grid-cols-2 gap-6 border-t border-[#242477] pt-2 text-center text-[9px] font-semibold"><div>{result.settings?.classTeacherSignaturePath && <img src={result.settings.classTeacherSignaturePath} alt="Class teacher signature" className="mx-auto h-8 object-contain" />}Class Teacher</div><div>{result.settings?.principalSignaturePath && <img src={result.settings.principalSignaturePath} alt="Principal signature" className="mx-auto h-8 object-contain" />}Principal / Head of Institution</div></div><div className="mt-2 flex items-center justify-between gap-2 print:hidden"><span className={`rounded px-2 py-1 text-xs font-bold ${status === "approved" || status === "locked" ? "bg-[#e7f0e7] text-[#1d6a57]" : "bg-[#f9efd8] text-[#966615]"}`}>{status}</span><div className="flex gap-2"><button type="button" onClick={() => window.print()} className="quiet-button"><Printer size={15} />Print / PDF</button>{mayComment && <button type="button" onClick={() => setPreviewOpen(true)} className="action-button">Preview & save</button>}</div></div>
    {mayComment && <div className="mt-3 rounded-lg border border-[#d8ddd4] bg-[#fbfaf5] p-3 print:hidden"><div className="flex flex-wrap items-center justify-between gap-2"><p className="text-xs font-bold uppercase tracking-wide text-[#53675d]">Report-card comments</p>{generateRemark && <button type="button" onClick={generateRemark} disabled={generatingRemark} className="quiet-button disabled:opacity-60"><Sparkles size={14} />{generatingRemark ? "Generating remark…" : "Generate AI remark"}</button>}</div><p className="mt-1 text-[.68rem] text-[#718077]">AI remarks use the learner’s saved marks and attendance; review them before saving.</p><div className="mt-2 grid gap-3 md:grid-cols-2"><label className="text-xs font-bold text-[#53675d]">Class Teacher Comment<select aria-label="Select class teacher comment" value={classTeacherComment} onChange={event => setClassTeacherComment(event.target.value)} className="mt-1 w-full rounded-lg border border-[#d8ddd4] bg-white p-2 text-xs"><option value="">Select a class teacher comment</option>{classTeacherBank?.comments.map(comment => <option key={comment.id} value={comment.text}>{comment.text}</option>)}</select></label><label className="text-xs font-bold text-[#53675d]">Principal Comment<select aria-label="Select Principal comment" value={headTeacherComment} onChange={event => setHeadTeacherComment(event.target.value)} className="mt-1 w-full rounded-lg border border-[#d8ddd4] bg-white p-2 text-xs"><option value="">Select a Principal comment</option>{principalBank?.comments.map(comment => <option key={comment.id} value={comment.text}>{comment.text}</option>)}</select></label></div>{previewOpen && <div role="dialog" aria-label="Preview report-card comments" className="mt-3 rounded-lg border border-[#b8d3c6] bg-[#e7f4ea] p-3"><p className="text-xs font-bold uppercase tracking-wide text-[#1d6a57]">Preview before saving</p><p className="mt-2 text-xs leading-5 text-[#28483f]"><b>Class Teacher:</b> {classTeacherComment || "No comment selected"}</p><p className="mt-2 text-xs leading-5 text-[#28483f]"><b>Principal:</b> {headTeacherComment || "No comment selected"}</p><div className="mt-3 flex flex-wrap gap-2"><button type="button" onClick={() => setPreviewOpen(false)} className="quiet-button">Continue editing</button><button type="button" onClick={() => { saveComments.mutate({ learnerId: result.learner.id, academicYear, term, assessmentType, classTeacherComment: classTeacherComment || null, headTeacherComment: headTeacherComment || null }); setPreviewOpen(false); }} className="action-button">Confirm and save</button></div></div>}<button type="button" onClick={() => setPreviewOpen(true)} className="action-button mt-3">Preview selected comments</button></div>}
  </article>;
}

function VisionHeader({ schoolName, motto, address, phone, email, logoPath, display, theme, layoutStyle }: { schoolName: string; motto?: string | null; address?: string | null; phone?: string | null; email?: string | null; logoPath?: string | null; display?: ReportCardStyle | null; theme?: ReturnType<typeof reportTheme>; layoutStyle?: ReportCardStyle["layoutStyle"] }) {
  const show = { showLogo: true, showAddress: true, showPhone: true, showEmail: true, showMotto: true, ...(display ?? {}) };
  const colors = theme ?? reportTheme("emerald");
  const compact = layoutStyle === "compact";
  return <header className="text-center" style={{ borderBottom: `${compact ? 2 : 4}px solid ${colors.border}` }}><h2 className="text-lg font-black uppercase tracking-wide sm:text-2xl" style={{ color: colors.primary }}>{schoolName || "Nexus-smis"}</h2><div className="grid grid-cols-3 items-center py-1 text-[9px] sm:text-xs"><div className="text-left text-[#242477]">{show.showAddress && <>{address || "Address not configured"}<br /></>}{show.showEmail && <>{email || "Email not configured"}<br /></>}{show.showPhone && (phone || "Phone not configured")}</div>{show.showLogo ? <img src={logoPath || "/manus-storage/nexus-smis-logo_37d2287e.png"} alt={`${schoolName || "Nexus-smis"} logo`} className="mx-auto h-16 w-16 object-contain sm:h-20 sm:w-20" /> : <span /> }<div className="text-right text-[#242477]">{show.showMotto ? (motto || "Better Schools · Brighter Futures") : ""}</div></div><h1 className="py-1 text-base font-black text-white sm:text-2xl" style={{ backgroundColor: colors.accent }}>LEARNER ASSESSMENT REPORT CARD</h1></header>;
}

function PerformanceChart({ rows, values }: { rows: any[]; values: any[] }) {
  return <section className="mt-2 border-2 border-[#242477] p-2"><h3 className="text-center text-base font-black text-[#242477] sm:text-xl">Performance Trend</h3><div className="flex h-36 items-end gap-2 border-b border-l border-[#242477] px-2 pb-1 sm:h-48 sm:gap-4">{rows.map((row, index) => { const mid = values[index]?.mid ?? 0; const end = values[index]?.end ?? 0; return <div key={row.subject.id} className="flex min-w-0 flex-1 items-end justify-center gap-0.5"><div className="w-2 bg-[#142ea5] sm:w-4" style={{ height: `${Math.max(3, Math.min(100, mid))}%` }} title={`M-Term ${mid}`} /><div className="w-2 bg-[#ed1c24] sm:w-4" style={{ height: `${Math.max(3, Math.min(100, end))}%` }} title={`E-Term ${end}`} /></div>; })}</div><div className="mt-1 flex justify-around text-[7px] font-semibold sm:text-[10px]">{rows.map(row => <span key={row.subject.id} className="max-w-14 rotate-[-35deg] truncate">{row.subject.name}</span>)}</div><div className="mt-4 flex justify-center gap-4 text-[9px] font-bold sm:text-xs"><span><i className="mr-1 inline-block h-2 w-2 bg-[#142ea5]" />M-Term</span><span><i className="mr-1 inline-block h-2 w-2 bg-[#ed1c24]" />E-Term</span></div></section>;
}

function VisionSampleCard({ schoolName, gradeName }: { schoolName: string; gradeName: string }) {
  const rows = ["Agriculture", "Creative Arts", "English", "Integrated Science", "Kiswahili", "Mathematics", "Pretechnical Studies", "Religious Education", "Social Studies"];
  const scores = [54, 58, 68, 70, 64, 50, 80, 78, 76];
  const values = scores.map((avg, index) => ({ mid: Math.max(33, avg - 8 + index), end: Math.max(34, avg - 3), avg }));
  return <article className="report-card-print mx-auto max-w-5xl bg-white p-2 text-[#101052] shadow-sm sm:p-4" style={{ border: `4px solid ${MAGENTA}` }}><VisionHeader schoolName={schoolName} motto="Education for Excellence" theme={reportTheme("emerald")} layoutStyle="classic" /><div className="grid grid-cols-6 border-2 border-[#242477] text-[11px] font-bold sm:text-sm"><div className="col-span-3 border-b border-r border-[#242477] p-1">NAME <span className="ml-2">MARYANN WANGECI</span></div><div className="col-span-3 border-b border-[#242477] p-1">GRADE <span className="ml-2">{gradeName}</span></div><div className="col-span-3 border-r border-[#242477] p-1">STREAM <span className="ml-2">G9A</span></div><div className="col-span-1 border-r border-[#242477] p-1">TERM</div><div className="col-span-2 p-1">TWO · 2025</div></div><table className="mt-2 w-full border-collapse text-[9px] font-semibold sm:text-xs"><thead><tr className="text-white" style={{ backgroundColor: reportTheme("emerald").primary }}><th className="border border-[#242477] p-1 text-left">Learning Area</th><th className="border border-[#242477] p-1">M-Term</th><th className="border border-[#242477] p-1">E-Term</th><th className="border border-[#242477] p-1">AVG</th><th className="border border-[#242477] p-1">Performance Level</th><th className="border border-[#242477] p-1">Facilitator</th></tr></thead><tbody>{rows.map((name, index) => <tr key={name}><td className="border border-[#242477] p-1">{name}</td><td className="border border-[#242477] p-1 text-center">{values[index].mid}</td><td className="border border-[#242477] p-1 text-center">{values[index].end}</td><td className="border border-[#242477] p-1 text-center">{values[index].avg}</td><td className="border border-[#242477] p-1 text-center">{index < 5 ? "Meeting Expectations 1" : "Exceeding Expectations 1"}</td><td className="border border-[#242477] p-1 text-center">Mr. Matenge</td></tr>)}</tbody></table><div className="grid grid-cols-4 border-2 border-t-0 border-[#242477] text-[9px] font-bold sm:text-xs"><div className="border-r border-[#242477] p-1">Total Scores</div><div className="border-r border-[#242477] p-1">628/900</div><div className="border-r border-[#242477] p-1">571/900</div><div className="p-1">Termly Average: 67/100</div></div><PerformanceChart rows={rows.map((name, id) => ({ subject: { id, name } }))} values={values} /><div className="mt-2 border-2 border-[#242477] text-[10px] sm:text-xs"><p className="border-b border-[#242477] p-1"><b>Class Teacher’s Comment:</b> Very good work. Meeting expectations, well done</p><p className="p-1"><b>Head Teacher’s Comment:</b> This performance has met expectations. Continue working.</p></div><p className="mt-2 bg-[#fbf5e5] p-2 text-center text-[10px] font-bold text-[#76591d]">Sample report-card layout preview. Select a Grade 7, Grade 8, or Grade 9 learner to load live marks.</p></article>;
}
