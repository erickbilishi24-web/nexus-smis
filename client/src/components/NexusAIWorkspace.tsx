import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ArrowLeft,
  Copy,
  Download,
  ExternalLink,
  FileText,
  FolderOpen,
  History,
  Image as ImageIcon,
  Loader2,
  MessageCircle,
  Mic2,
  Music2,
  Printer,
  QrCode,
  Save,
  Settings2,
  ShieldCheck,
  Sparkles,
  Upload,
  Video,
  WandSparkles,
} from "lucide-react";
import { toast } from "sonner";
import { trpc } from "@/lib/trpc";
import { WorkspaceBreadcrumbs } from "@/components/WorkspaceBreadcrumbs";
import { NexusDriveLibrary } from "@/components/NexusDriveLibrary";

type Tab =
  | "studio"
  | "professional-documents"
  | "media"
  | "drive"
  | "assistant"
  | "documents"
  | "activity"
  | "settings";
type Doc = {
  id: number | string;
  title: string;
  documentType?: string;
  type?: string;
  grade: string;
  subject: string;
  term: string;
  topic: string;
  body: string;
  createdAt: string | Date;
};
const tabs: Array<[Tab, string, typeof WandSparkles]> = [
  ["studio", "AMAL AI", WandSparkles],
  ["professional-documents", "PROFESSIONAL DOCUMENTS", FileText],
  ["media", "MEDIA STUDIO", Sparkles],
  ["drive", "Drive Library", FolderOpen],
  ["assistant", "AI School Assistant", Sparkles],
  ["documents", "My AI Documents", FileText],
  ["activity", "AI Activity", ShieldCheck],
  ["settings", "AI Settings", Settings2],
];
export function NexusAIWorkspace({ onHome }: { onHome?: () => void }) {
  const [tab, setTab] = useState<Tab>("studio");
  const [language, setLanguage] = useState("English");
  const [difficulty, setDifficulty] = useState("Medium");
  const [format, setFormat] = useState("Word");
  const [dailyLimit, setDailyLimit] = useState("20");
  const [question, setQuestion] = useState(
    "Which learners have attendance below 75%?"
  );
  const [submitted, setSubmitted] = useState("");
  const [activity, setActivity] = useState<
    Array<{ question: string; at: string }>
  >([]);
  const answer = trpc.smis.ai.ask.useQuery(
    { question: submitted },
    { enabled: Boolean(submitted) }
  );
  const transactions = trpc.smis.ai.transactions.useQuery();
  const documents = trpc.smis.ai.documents.useQuery();
  const generateImage = trpc.smis.ai.generateImage.useMutation({
    onSuccess: result => {
      const url = result.url;
      if (url)
        setMediaImages(items =>
          [
            {
              id: `${Date.now()}-${url}`,
              url,
              prompt: mediaPrompt.trim(),
              createdAt: new Date().toISOString(),
            },
            ...items,
          ].slice(0, 60)
        );
      toast.success("Image generated successfully");
    },
    onError: error => toast.error(error.message.replaceAll("_", " ")),
  });
  const [mediaType, setMediaType] = useState<
    "image" | "song" | "audio" | "video"
  >("image");
  const [mediaPrompt, setMediaPrompt] = useState("");
  const [mediaImages, setMediaImages] = useState<
    Array<{ id: string; url: string; prompt: string; createdAt: string }>
  >([]);
  const [mediaRequests, setMediaRequests] = useState<
    Array<{ type: string; prompt: string; at: string }>
  >([]);
  const ask = () => {
    if (!question.trim()) return toast.error("Enter a question first");
    setActivity(entries =>
      [
        { question: question.trim(), at: new Date().toLocaleString("en-KE") },
        ...entries,
      ].slice(0, 100)
    );
    setSubmitted(question.trim());
  };
  const copy = () => {
    void navigator.clipboard?.writeText(
      answer.data?.facts.map(f => `${f.type}: ${f.text}`).join("\n\n") ?? ""
    );
    toast.success("AI answer copied");
  };
  return (
    <div className="page-enter space-y-6">
      <WorkspaceBreadcrumbs
        items={[
          { label: "NEXUS AI" },
          {
            label:
              tabs.find(([key]) => key === tab)?.[1] ??
              "Professional Document Studio",
          },
        ]}
      />
      <section className="flex flex-col gap-4 border-b border-[#dfdbd1] pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p className="eyebrow">
            NEXUS intelligence · secure school workspace
          </p>
          <h1 className="mt-1 font-editorial text-[2rem] leading-none text-[#193d32]">
            AI that works from authorized school facts.
          </h1>
          <p className="mt-2 text-sm text-[#69796f]">
            Create CBC documents, ask school questions, review activity, and
            keep generated work organized without exposing secrets or learner
            data.
          </p>
        </div>
        <div className="flex gap-2">
          <button onClick={copy} className="quiet-button">
            <Copy size={15} />
            Copy answer
          </button>
          <button onClick={() => window.print()} className="action-button">
            <Printer size={15} />
            Print / PDF
          </button>
        </div>
      </section>
      <nav
        className="grid grid-cols-2 gap-2 rounded-xl border border-[#d8ded7] bg-[#fffefa] p-2 sm:grid-cols-3 lg:grid-cols-7"
        aria-label="NEXUS AI sections"
      >
        {tabs.map(([key, label, Icon]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`flex items-center justify-center gap-2 rounded-lg px-2 py-3 text-xs font-bold ${tab === key ? "bg-[#1d6a57] text-white shadow-sm" : "text-[#53675d] hover:bg-[#edf2ed]"}`}
          >
            <Icon size={15} />
            {label}
          </button>
        ))}
      </nav>
      {tab === "studio" && (
        <ProfessionalDocumentStudio onHome={onHome} />
      )}{" "}
      {tab === "professional-documents" && <CbcProfessionalDocuments />}{" "}
      {tab === "media" && (
        <MediaStudio
          mediaType={mediaType}
          setMediaType={setMediaType}
          prompt={mediaPrompt}
          setPrompt={setMediaPrompt}
          images={mediaImages}
          imagePending={generateImage.isPending}
          onGenerateImage={() => {
            if (!mediaPrompt.trim())
              return toast.error("Describe what you want to create first");
            generateImage.mutate({ prompt: mediaPrompt.trim() });
          }}
          onQueueRequest={() => {
            if (!mediaPrompt.trim())
              return toast.error("Describe what you want to create first");
            setMediaRequests(items =>
              [
                {
                  type: mediaType,
                  prompt: mediaPrompt.trim(),
                  at: new Date().toLocaleString("en-KE"),
                },
                ...items,
              ].slice(0, 20)
            );
            toast.success(
              `${mediaType === "song" ? "Song" : mediaType === "audio" ? "Audio" : "Video"} generation request saved`
            );
          }}
          requests={mediaRequests}
        />
      )}{" "}
      {tab === "drive" && <NexusDriveLibrary />}{" "}
      {tab === "assistant" && (
        <Assistant {...{ question, setQuestion, ask, answer }} />
      )}{" "}
      {tab === "documents" && <Documents docs={documents.data ?? []} />}{" "}
      {tab === "activity" && <ActivityPanel entries={activity} />}{" "}
      {tab === "settings" && (
        <SettingsPanel
          {...{
            language,
            setLanguage,
            difficulty,
            setDifficulty,
            format,
            setFormat,
            dailyLimit,
            setDailyLimit,
          }}
        />
      )}
      <section className="soft-card rounded-[1.15rem] p-5">
        <div className="flex items-center gap-2">
          <History size={17} className="text-[#1d6a57]" />
          <div>
            <p className="eyebrow">M-Pesa ledger</p>
            <h2 className="mt-1 text-lg font-bold text-[#28483f]">
              Document payment history
            </h2>
          </div>
        </div>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-xs">
            <thead>
              <tr className="border-y border-[#e7e2d7] uppercase tracking-wide text-[#718077]">
                <th className="px-3 py-3">Date</th>
                <th>Document</th>
                <th>Phone</th>
                <th>Amount</th>
                <th>Receipt</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {transactions.data?.map(row => (
                <tr key={row.id} className="border-b border-[#eee9df]">
                  <td className="px-3 py-3">
                    {new Date(row.createdAt).toLocaleString("en-KE")}
                  </td>
                  <td className="font-semibold text-[#28483f]">
                    {row.documentTitle}
                    <span className="block font-normal text-[#718077]">
                      {row.documentType}
                    </span>
                  </td>
                  <td>{row.phoneNumber ?? "—"}</td>
                  <td>
                    KES{" "}
                    {Number(row.amount).toLocaleString("en-KE", {
                      minimumFractionDigits: 2,
                    })}
                  </td>
                  <td>{row.mpesaReceipt ?? "—"}</td>
                  <td>
                    <span className="rounded-full bg-[#edf2ed] px-2 py-1 font-bold capitalize text-[#1d6a57]">
                      {row.status}
                    </span>
                  </td>
                </tr>
              ))}
              {!transactions.isLoading && !transactions.data?.length && (
                <tr>
                  <td
                    colSpan={6}
                    className="px-3 py-8 text-center text-[#718077]"
                  >
                    No M-Pesa document transactions recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[.68rem] text-[#718077]">
          This ledger is ready for authorized M-Pesa callback records; it does
          not mark a payment as paid without a verified transaction receipt.
        </p>
      </section>
    </div>
  );
}
function ProfessionalDocumentStudio({ onHome }: { onHome?: () => void }) {
  return <AmalStudio onHome={onHome} />;
}
function CbcProfessionalDocuments() {
  return (
    <section className="overflow-hidden rounded-[1.15rem] border border-[#cfdcd1] bg-[#173f35] shadow-[0_16px_40px_rgb(38_63_49_/_10%)]">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-white/15 bg-[#1d5144] px-4 py-3 text-white sm:px-5">
        <div>
          <p className="text-sm font-bold tracking-tight">Professional Documents</p>
          <p className="text-[.65rem] uppercase tracking-[.14em] text-[#c6dfd1]">
            CBC Professional Records · host-authenticated
          </p>
        </div>
        <a href="/cbc-records" target="_blank" rel="noreferrer" className="quiet-button border-white/20 bg-white/10 text-white hover:bg-white/20">
          <ExternalLink size={15} /> Open full screen
        </a>
      </header>
      <iframe
        title="NEXUS CBC Professional Documents"
        src="/cbc-records"
        className="h-[calc(100svh-15rem)] min-h-[48rem] w-full border-0 bg-white"
      />
    </section>
  );
}
function AmalStudio({ onHome }: { onHome?: () => void }) {
  const openAmal = () =>
    window.open(
      "https://platform.amal.education/",
      "_blank",
      "noopener,noreferrer"
    );
  const amalChatUrl =
    "https://wa.me/254116835557?text=Hello%20Amal%20Chatbot%2C%20I%20would%20like%20help%20creating%20a%20professional%20school%20document.";
  const [showQr, setShowQr] = useState(false);
  const qrCodeUrl = `https://api.qrserver.com/v1/create-qr-code/?size=240x240&margin=12&data=${encodeURIComponent(amalChatUrl)}`;
  return (
    <section className="amal-studio overflow-hidden rounded-[1.15rem] border border-[#cfdcd1] bg-[#173f35] shadow-[0_16px_40px_rgb(38_63_49_/_10%)]">
      <header className="flex min-h-16 items-center gap-3 border-b border-white/15 bg-[#1d5144] px-4 py-3 text-white sm:px-5">
        <span className="flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl bg-[#fffefa] p-1">
          <img
            src="/manus-storage/nexus-smis-logo_37d2287e.png"
            alt="Nexus-smis logo"
            className="h-full w-full object-contain"
          />
        </span>
        <div>
          <p className="text-sm font-bold tracking-tight">Nexus-smis</p>
          <p className="text-[.65rem] uppercase tracking-[.14em] text-[#c6dfd1]">
            Amal AI service
          </p>
        </div>
      </header>
      <div className="flex h-[calc(100svh-15rem)] min-h-[34rem] items-center justify-center bg-[#f7f4ed] p-6">
        <div className="flex w-full max-w-md flex-col items-center rounded-[1.25rem] border border-[#cfdcd1] bg-[#fffefa] p-8 text-center shadow-[0_16px_35px_rgb(38_63_49_/_10%)] sm:p-10">
          <span className="flex h-16 w-16 items-center justify-center rounded-2xl bg-[#e7f0e7] text-[#1d6a57]">
            <WandSparkles size={30} />
          </span>
          <h2 className="mt-5 font-editorial text-3xl text-[#193d32]">
            NEXUS AI Document Generation
          </h2>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-2">
            <button type="button" onClick={openAmal} className="action-button">
              <ExternalLink size={15} />
              Open Amal
            </button>
            <a
              href={amalChatUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="action-button bg-[#25D366] text-white hover:bg-[#1fba59]"
              aria-label="Chat with Amal Chatbot on WhatsApp"
            >
              <MessageCircle size={15} />
              Amal Chatbot
            </a>
            <button
              type="button"
              onClick={() => setShowQr(value => !value)}
              className="quiet-button"
              aria-expanded={showQr}
              aria-controls="amal-whatsapp-qr"
            >
              <QrCode size={15} />
              {showQr ? "Hide QR Code" : "View QR Code"}
            </button>
          </div>
          {showQr && (
            <div
              id="amal-whatsapp-qr"
              className="mt-5 rounded-xl border border-[#d8ded7] bg-white p-4"
            >
              <p className="text-sm font-bold text-[#28483f]">
                Scan to chat with Amal on WhatsApp
              </p>
              <img
                src={qrCodeUrl}
                alt="QR code linking to the Amal WhatsApp Chatbot"
                className="mx-auto mt-3 h-60 w-60 rounded-lg border border-[#e7e2d7] p-2"
                loading="lazy"
              />
              <p className="mt-3 text-xs text-[#62736a]">
                WhatsApp: +254 116 835557
              </p>
              <a
                href={amalChatUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-3 inline-flex text-xs font-bold text-[#1d6a57] underline underline-offset-2"
              >
                Open WhatsApp directly
              </a>
            </div>
          )}
          <p className="mt-4 max-w-sm text-sm leading-6 text-[#62736a]">
            Amal supports AI-assisted lesson planning, educational content
            creation, curriculum-aligned resources, and professional school
            document generation.
          </p>
        </div>
      </div>
      <button
        type="button"
        onClick={onHome}
        className="fixed bottom-[calc(1rem+env(safe-area-inset-bottom))] right-4 z-50 inline-flex items-center gap-2 rounded-full bg-[#fffefa] px-4 py-3 text-sm font-extrabold text-[#17483b] shadow-[0_10px_25px_rgb(0_0_0_/_22%)] ring-2 ring-[#d9b15f] transition hover:-translate-y-0.5 hover:bg-[#f4f8f2] sm:right-7"
      >
        <ArrowLeft size={16} />
        Nexus HomeTab
      </button>
    </section>
  );
}
function Assistant(p: any) {
  return (
    <section className="grid gap-6 xl:grid-cols-[.9fr_1.1fr]">
      <article className="soft-card rounded-[1.15rem] p-5">
        <p className="eyebrow">Ask about your school</p>
        <h2 className="mt-1 text-lg font-bold text-[#28483f]">
          Authorized school assistant
        </h2>
        <p className="mt-2 text-xs leading-5 text-[#718077]">
          Answers use only data allowed by your signed-in NEXUS role. Every
          question is audited.
        </p>
        <textarea
          value={p.question}
          onChange={e => p.setQuestion(e.target.value)}
          className="mt-5 min-h-32 w-full rounded-lg border border-[#d8ded7] bg-[#fbfaf5] p-3 text-sm"
        />
        <button onClick={p.ask} className="action-button mt-4">
          <Activity size={15} />
          Ask NEXUS AI
        </button>
        <div className="mt-5 flex flex-wrap gap-2">
          {[
            "How many Grade 7 learners are enrolled?",
            "Show today's attendance",
            "Which learners have outstanding fees?",
            "Which items are below minimum stock?",
            "Explain how to generate a report card",
          ].map(x => (
            <button
              key={x}
              onClick={() => p.setQuestion(x)}
              className="rounded-full border border-[#d8ded7] px-3 py-2 text-xs text-[#53675d] hover:border-[#1d6a57]"
            >
              {x}
            </button>
          ))}
        </div>
      </article>
      <article className="soft-card rounded-[1.15rem] p-5">
        <div className="flex items-center justify-between">
          <div>
            <p className="eyebrow">Live answer</p>
            <h2 className="mt-1 text-lg font-bold text-[#28483f]">
              Verified response
            </h2>
          </div>
          {p.answer.data && (
            <ShieldCheck className="text-[#1d6a57]" size={20} />
          )}
        </div>
        {p.answer.isLoading && (
          <p className="mt-5 text-sm text-[#718077]">
            Checking authorized school records…
          </p>
        )}
        {p.answer.error && (
          <p className="mt-5 rounded-lg bg-[#f8e8e5] p-3 text-sm text-[#9c4038]">
            AI access is restricted or the database is unavailable.
          </p>
        )}
        {!p.answer.data && !p.answer.isLoading && (
          <p className="mt-5 rounded-lg bg-[#edf2ed] p-4 text-sm text-[#53675d]">
            Ask a question to begin. NEXUS refuses secrets, cross-school data,
            and unauthorized records.
          </p>
        )}
        {p.answer.data?.facts.map(
          (fact: { type: string; text: string }, index: number) => (
            <div
              key={`${fact.type}-${index}`}
              className="mt-4 rounded-lg border border-[#e7e2d7] bg-[#fbfaf5] p-4"
            >
              <p className="text-[.65rem] font-bold uppercase tracking-wider text-[#1d6a57]">
                {fact.type}
              </p>
              <p className="mt-1 text-sm leading-6 text-[#42584f]">
                {fact.text}
              </p>
            </div>
          )
        )}
        {p.answer.data && (
          <p className="mt-5 text-[.65rem] text-[#87938b]">
            Permissions checked: {p.answer.data.permissionsChecked.length}.
            Based on persisted NEXUS records.
          </p>
        )}
      </article>
    </section>
  );
}
function Documents({ docs }: { docs: Doc[] }) {
  const doc = docs[0];
  return (
    <section className="grid gap-6 xl:grid-cols-[.8fr_1.2fr]">
      <article className="soft-card rounded-[1.15rem] p-5">
        <p className="eyebrow">My AI documents</p>
        <h2 className="mt-1 text-lg font-bold text-[#28483f]">Saved drafts</h2>
        <div className="mt-4 space-y-2">
          {docs.map(item => (
            <div
              key={item.id}
              className="rounded-lg border border-[#e7e2d7] p-3 text-xs"
            >
              <b className="text-[#28483f]">{item.title}</b>
              <p className="mt-1 text-[#718077]">
                {item.documentType ?? item.type ?? "Document"} ·{" "}
                {new Date(item.createdAt).toLocaleString("en-KE")}
              </p>
            </div>
          ))}
          {!docs.length && (
            <p className="text-sm text-[#718077]">
              No documents yet. Open Document Studio to create one.
            </p>
          )}
        </div>
      </article>
      <article className="soft-card rounded-[1.15rem] p-5">
        <p className="eyebrow">Document preview</p>
        {doc ? (
          <div className="rounded-lg border border-[#d8ded7] bg-white p-5 text-[#17231f]">
            <h2 className="font-editorial text-2xl">{doc.title}</h2>
            <p className="mt-2 text-xs text-[#65736d]">
              {doc.grade} · {doc.term} · {doc.subject}
            </p>
            <pre className="mt-5 whitespace-pre-wrap font-sans text-sm leading-7">
              {doc.body}
            </pre>
            <button
              onClick={() => window.print()}
              className="quiet-button mt-5"
            >
              <Printer size={15} />
              Print document
            </button>
          </div>
        ) : (
          <p className="rounded-lg bg-[#edf2ed] p-4 text-sm text-[#53675d]">
            Create a document to preview it.
          </p>
        )}
      </article>
    </section>
  );
}
function ActivityPanel({
  entries,
}: {
  entries: Array<{ question: string; at: string }>;
}) {
  return (
    <section className="grid gap-6 xl:grid-cols-[.8fr_1.2fr]">
      <article className="soft-card rounded-[1.15rem] p-5">
        <p className="eyebrow">Usage today</p>
        <h2 className="mt-1 text-lg font-bold text-[#28483f]">AI activity</h2>
        <p className="mt-4 text-sm text-[#53675d]">
          Questions submitted in this session: <b>{entries.length}</b>
        </p>
        <div className="mt-4 rounded-lg bg-[#edf2ed] p-4 text-xs leading-5 text-[#53675d]">
          The backend records authorized AI queries in the NEXUS audit log. This
          panel keeps a local session summary for visibility.
        </div>
      </article>
      <article className="soft-card rounded-[1.15rem] p-5">
        <p className="eyebrow">Session audit trail</p>
        <div className="mt-4 divide-y divide-[#eee9df]">
          {entries.map((entry, index) => (
            <div key={`${entry.at}-${index}`} className="py-3 text-xs">
              <div className="flex justify-between gap-3">
                <b className="text-[#28483f]">{entry.question}</b>
                <span className="text-[#87938b]">{entry.at}</span>
              </div>
              <p className="mt-1 text-[#1d6a57]">
                Submitted to authorized NEXUS gateway
              </p>
            </div>
          ))}
          {!entries.length && (
            <p className="text-sm text-[#718077]">
              No AI questions submitted in this session.
            </p>
          )}
        </div>
      </article>
    </section>
  );
}
function SettingsPanel(p: any) {
  return (
    <section className="grid gap-6 xl:grid-cols-[1fr_.8fr]">
      <article className="soft-card rounded-[1.15rem] p-5">
        <p className="eyebrow">AI settings</p>
        <h2 className="mt-1 text-lg font-bold text-[#28483f]">
          Personal generation preferences
        </h2>
        <div className="mt-5 grid gap-3 sm:grid-cols-2">
          <Field label="Default language">
            <select
              value={p.language}
              onChange={e => p.setLanguage(e.target.value)}
            >
              <option>English</option>
              <option>Kiswahili</option>
            </select>
          </Field>
          <Field label="Default difficulty">
            <select
              value={p.difficulty}
              onChange={e => p.setDifficulty(e.target.value)}
            >
              <option>Easy</option>
              <option>Medium</option>
              <option>Hard</option>
            </select>
          </Field>
          <Field label="Export format">
            <select
              value={p.format}
              onChange={e => p.setFormat(e.target.value)}
            >
              <option>Word</option>
              <option>PDF</option>
            </select>
          </Field>
          <Field label="Daily request reminder">
            <input
              type="number"
              min="1"
              max="100"
              value={p.dailyLimit}
              onChange={e => p.setDailyLimit(e.target.value)}
            />
          </Field>
        </div>
        <button
          onClick={() => toast.success("AI preferences saved for this session")}
          className="action-button mt-5"
        >
          <Save size={15} />
          Save preferences
        </button>
      </article>
      <article className="soft-card rounded-[1.15rem] p-5">
        <p className="eyebrow">Security</p>
        <h2 className="mt-1 text-lg font-bold text-[#28483f]">
          Protected by NEXUS IAM
        </h2>
        <p className="mt-3 text-sm leading-6 text-[#53675d]">
          AI access is permission-checked on the server. Provider secrets never
          appear in this browser, and the assistant does not reveal passwords,
          tokens, private keys, or cross-school records.
        </p>
      </article>
    </section>
  );
}
function Field({
  label,
  children,
  className = "",
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  const required = !label.includes("optional");
  return (
    <label className={`text-xs font-bold text-[#53675d] ${className}`}>
      <span>
        {label}
        {required && (
          <span className="ml-1 text-[#b0443b]" aria-label="Required">
            *
          </span>
        )}
      </span>
      <div className="mt-2">{children}</div>
    </label>
  );
}

function MediaStudio({
  mediaType,
  setMediaType,
  prompt,
  setPrompt,
  images,
  imagePending,
  onGenerateImage,
  onQueueRequest,
  requests,
}: {
  mediaType: "image" | "song" | "audio" | "video";
  setMediaType: (value: "image" | "song" | "audio" | "video") => void;
  prompt: string;
  setPrompt: (value: string) => void;
  images: Array<{ id: string; url: string; prompt: string; createdAt: string }>;
  imagePending: boolean;
  onGenerateImage: () => void;
  onQueueRequest: () => void;
  requests: Array<{ type: string; prompt: string; at: string }>;
}) {
  const modes = [
    {
      key: "image" as const,
      label: "Images",
      icon: ImageIcon,
      hint: "Illustrations, posters, lesson visuals, and school artwork",
    },
    {
      key: "song" as const,
      label: "Songs",
      icon: Music2,
      hint: "Original songs, jingles, background music, and school anthems",
    },
    {
      key: "audio" as const,
      label: "Voice & audio",
      icon: Mic2,
      hint: "Narration, announcements, voice-overs, and spoken learning content",
    },
    {
      key: "video" as const,
      label: "Video",
      icon: Video,
      hint: "Short explainers, lesson clips, promos, and visual stories",
    },
  ];
  const mode = modes.find(item => item.key === mediaType)!;
  const [galleryFilter, setGalleryFilter] = useState<"all" | "recent">("all");
  const [gallerySearch, setGallerySearch] = useState("");
  const visibleImages = useMemo(
    () =>
      images
        .filter(item =>
          item.prompt.toLowerCase().includes(gallerySearch.toLowerCase().trim())
        )
        .filter((_, index) => galleryFilter === "all" || index < 12),
    [images, galleryFilter, gallerySearch]
  );
  return (
    <section className="space-y-5">
      <div className="overflow-hidden rounded-[1.2rem] bg-[#173f35] p-5 text-white shadow-[0_18px_45px_rgb(38_63_49_/_14%)] sm:p-7">
        <div className="max-w-3xl">
          <p className="eyebrow text-[#e7bd6d]">NEXUS creative intelligence</p>
          <h2 className="mt-2 font-editorial text-3xl sm:text-4xl">
            Create images, music, voice and video in one school-safe studio.
          </h2>
          <p className="mt-3 max-w-2xl text-sm leading-6 text-[#d1e2d8]">
            Describe the outcome in plain language. NEXUS keeps your requests
            inside the signed-in school workspace and separates creative
            generation from learner records.
          </p>
        </div>
        <div className="mt-6 grid gap-2 sm:grid-cols-4">
          {modes.map(item => {
            const Icon = item.icon;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => setMediaType(item.key)}
                className={`rounded-xl border p-3 text-left transition ${mediaType === item.key ? "border-[#e7bd6d] bg-white/15" : "border-white/15 bg-white/5 hover:bg-white/10"}`}
              >
                <Icon size={18} className="text-[#e7bd6d]" />
                <p className="mt-2 text-xs font-extrabold">{item.label}</p>
                <p className="mt-1 text-[.64rem] leading-4 text-[#c4d8cc]">
                  {item.hint}
                </p>
              </button>
            );
          })}
        </div>
      </div>
      <div className="grid gap-5 xl:grid-cols-[1fr_.85fr]">
        <article className="soft-card rounded-[1.15rem] p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="eyebrow">{mode.label} generator</p>
              <h2 className="mt-1 text-xl font-bold text-[#28483f]">
                Tell NEXUS what to make
              </h2>
            </div>
            <span className="rounded-full bg-[#e7f0e7] px-3 py-1 text-[.65rem] font-bold text-[#1d6a57]">
              School-safe workspace
            </span>
          </div>
          <label className="mt-5 block text-xs font-bold text-[#53675d]">
            Creative brief
            <textarea
              value={prompt}
              onChange={event => setPrompt(event.target.value)}
              placeholder={
                mediaType === "image"
                  ? "A bright CBC science poster about the water cycle for Grade 7..."
                  : mediaType === "song"
                    ? "An uplifting school anthem with original lyrics about learning and service..."
                    : mediaType === "audio"
                      ? "A calm one-minute welcome message for parents joining the school portal..."
                      : "A 20-second cinematic explainer showing how a teacher records marks in NEXUS..."
              }
              className="mt-2 min-h-36 w-full rounded-xl border border-[#d8ded7] bg-[#fbfaf5] p-3 text-sm leading-6 outline-none focus:border-[#1d6a57]"
            />
          </label>
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() =>
                setPrompt(
                  mediaType === "image"
                    ? "A polished educational illustration for Grade 7 showing the water cycle, clear Kenyan CBC classroom style, no learner names"
                    : mediaType === "song"
                      ? "An original upbeat school song about learning, leadership, kindness and serving the community, warm choir and acoustic instruments"
                      : mediaType === "audio"
                        ? "A warm, professional school announcement welcoming families to NEXUS SMIS and explaining that support is available"
                        : "A short professional product video showing a teacher moving from attendance to marks to a clear school dashboard"
                )
              }
              className="rounded-full border border-[#d8ded7] px-3 py-2 text-xs text-[#53675d] hover:border-[#1d6a57]"
            >
              Use example brief
            </button>
            <span className="self-center text-[.68rem] text-[#87938b]">
              {prompt.length}/4000
            </span>
          </div>
          <div className="mt-5 flex flex-wrap gap-2">
            {mediaType === "image" ? (
              <button
                type="button"
                onClick={onGenerateImage}
                disabled={imagePending}
                className="action-button disabled:opacity-60"
              >
                {imagePending ? (
                  <Loader2 size={15} className="animate-spin" />
                ) : (
                  <ImageIcon size={15} />
                )}{" "}
                {imagePending ? "Generating image…" : "Generate image"}
              </button>
            ) : (
              <button
                type="button"
                onClick={onQueueRequest}
                className="action-button"
              >
                <Sparkles size={15} />
                Save generation request
              </button>
            )}
            <button
              type="button"
              onClick={() => setPrompt("")}
              className="quiet-button"
            >
              Clear
            </button>
          </div>
          {mediaType !== "image" && (
            <p className="mt-4 rounded-lg bg-[#fff7df] p-3 text-xs leading-5 text-[#76591d]">
              This workspace captures your structured brief and keeps it ready
              for the selected media provider. Image generation is connected to
              the current NEXUS server provider; song, voice/audio, and video
              adapters can be enabled without changing this workflow.
            </p>
          )}
        </article>
        <article className="soft-card rounded-[1.15rem] p-5">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="eyebrow">Generated image gallery</p>
              <h2 className="mt-1 text-xl font-bold text-[#28483f]">
                Browse creative history
              </h2>
            </div>
            {mediaType === "image" && (
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setGalleryFilter("all")}
                  className={`rounded-full px-3 py-1.5 text-xs font-bold ${galleryFilter === "all" ? "bg-[#1d6a57] text-white" : "border border-[#d8ded7] text-[#53675d]"}`}
                >
                  All
                </button>
                <button
                  type="button"
                  onClick={() => setGalleryFilter("recent")}
                  className={`rounded-full px-3 py-1.5 text-xs font-bold ${galleryFilter === "recent" ? "bg-[#1d6a57] text-white" : "border border-[#d8ded7] text-[#53675d]"}`}
                >
                  Recent
                </button>
              </div>
            )}
          </div>
          {mediaType === "image" ? (
            <>
              <input
                value={gallerySearch}
                onChange={event => setGallerySearch(event.target.value)}
                placeholder="Filter by prompt..."
                className="mt-4 w-full rounded-lg border border-[#d8ded7] bg-[#fbfaf5] px-3 py-2 text-xs outline-none focus:border-[#1d6a57]"
              />
              {visibleImages.length ? (
                <div className="mt-4 columns-1 gap-3 sm:columns-2">
                  {visibleImages.map(item => (
                    <figure
                      key={item.id}
                      className="mb-3 break-inside-avoid overflow-hidden rounded-xl border border-[#d8ded7] bg-[#fbfaf5]"
                    >
                      <img
                        src={item.url}
                        alt={item.prompt}
                        className="w-full object-cover"
                        loading="lazy"
                      />
                      <figcaption className="p-3">
                        <p className="line-clamp-3 text-xs leading-5 text-[#53675d]">
                          {item.prompt}
                        </p>
                        <div className="mt-2 flex items-center justify-between gap-2">
                          <span className="text-[.62rem] text-[#87938b]">
                            {new Date(item.createdAt).toLocaleString("en-KE")}
                          </span>
                          <a
                            href={item.url}
                            download
                            target="_blank"
                            rel="noreferrer"
                            className="text-[.68rem] font-bold text-[#1d6a57]"
                          >
                            Download
                          </a>
                        </div>
                      </figcaption>
                    </figure>
                  ))}
                </div>
              ) : (
                <div className="mt-4 rounded-xl border border-dashed border-[#b8d3c6] bg-[#edf6ef] p-8 text-center">
                  <ImageIcon className="mx-auto text-[#1d6a57]" size={27} />
                  <p className="mt-4 text-sm font-bold text-[#28483f]">
                    No generated images yet
                  </p>
                  <p className="mt-2 text-xs leading-5 text-[#718077]">
                    Your generated images will appear here as a masonry gallery.
                  </p>
                </div>
              )}
            </>
          ) : (
            <div className="mt-4 rounded-xl border border-dashed border-[#b8d3c6] bg-[#edf6ef] p-8 text-center">
              <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-white text-[#1d6a57]">
                {(() => {
                  const Icon = mode.icon;
                  return <Icon size={25} />;
                })()}
              </span>
              <p className="mt-4 text-sm font-bold text-[#28483f]">
                No output yet
              </p>
              <p className="mt-2 text-xs leading-5 text-[#718077]">
                Choose a media type, write a brief, and start creating.
              </p>
            </div>
          )}
        </article>
      </div>
      {requests.length > 0 && (
        <article className="soft-card rounded-[1.15rem] p-5">
          <div className="flex items-center justify-between">
            <div>
              <p className="eyebrow">Generation queue</p>
              <h2 className="mt-1 text-xl font-bold text-[#28483f]">
                Saved creative requests
              </h2>
            </div>
            <span className="rounded-full bg-[#edf2ed] px-3 py-1 text-xs font-bold text-[#1d6a57]">
              {requests.length}
            </span>
          </div>
          <div className="mt-4 grid gap-2">
            {requests.map((request, index) => (
              <div
                key={`${request.at}-${index}`}
                className="flex flex-col gap-2 rounded-lg border border-[#e7e2d7] bg-[#fbfaf5] p-3 sm:flex-row sm:items-center sm:justify-between"
              >
                <div>
                  <p className="text-xs font-extrabold capitalize text-[#28483f]">
                    {request.type} generation
                  </p>
                  <p className="mt-1 text-xs text-[#5f7068]">
                    {request.prompt}
                  </p>
                </div>
                <span className="shrink-0 text-[.65rem] text-[#87938b]">
                  {request.at}
                </span>
              </div>
            ))}
          </div>
        </article>
      )}
    </section>
  );
}
