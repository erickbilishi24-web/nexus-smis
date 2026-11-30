import { useEffect, useRef, useState } from "react";
import { Link } from "wouter";
import { ArrowRight, CheckCircle2, Copy, Download, ExternalLink, Mail, MessageCircle, PlayCircle, Volume2, VolumeX } from "lucide-react";
import { toast } from "sonner";

const videoSrc = "/manus-storage/NEXUS_SMIS_ADVERTISEMENT_FINAL_CORRECTED_V9_f8f54cbb.mp4";
const posterSrc = "/manus-storage/NEXUS_SMIS_ADVERTISEMENT_POSTER_1b6de013.jpg";
const logoSrc = "/manus-storage/NEXUS-official-logo_e914a58f.png";
const shareMessage = "Watch the NEXUS SMIS story — one platform for every school operation.";
const shareUrl = typeof window === "undefined" ? "/advertise" : `${window.location.origin}/advertise`;
const whatsappUrl = `https://wa.me/?text=${encodeURIComponent(`${shareMessage} ${shareUrl}`)}`;
const emailUrl = `mailto:?subject=${encodeURIComponent("Discover NEXUS SMIS")}&body=${encodeURIComponent(`${shareMessage}\n\n${shareUrl}`)}`;

function incrementMetric(key: "nexus-ad-views" | "nexus-ad-shares") {
  try { const next = Number(window.localStorage.getItem(key) || "0") + 1; window.localStorage.setItem(key, String(next)); return next; } catch { return 0; }
}

const highlights = ["Admissions, learner profiles and CBC academics", "Attendance, people, payroll and school finance", "Transport, boarding, clinic and leave-out workflows", "Reports, analytics, communication and school settings"];

export default function Advertisement() {
  const [copied, setCopied] = useState(false);
  const [muted, setMuted] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  useEffect(() => { incrementMetric("nexus-ad-views"); }, []);
  const copyLink = async () => { try { await navigator.clipboard.writeText(shareUrl); setCopied(true); toast.success("Advertisement link copied"); window.setTimeout(() => setCopied(false), 1800); } catch { toast.error("Unable to copy the link"); } };
  const trackAndOpen = (url: string) => { incrementMetric("nexus-ad-shares"); window.open(url, "_blank", "noopener,noreferrer"); };
  const downloadAdvertisement = async () => {
    if (isDownloading) return;
    setIsDownloading(true);
    try {
      const response = await fetch(videoSrc, { credentials: "same-origin" });
      if (!response.ok) throw new Error(`Download failed (${response.status})`);
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = "NEXUS-SMIS-advertisement.mp4";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
      toast.success("Advertisement download started");
    } catch {
      toast.error("Unable to download the advertisement. Please try again.");
    } finally {
      setIsDownloading(false);
    }
  };
  return <main className="min-h-screen bg-[#f7f4ed] text-[#193d32]">
    <section className="relative overflow-hidden bg-[#123f35] px-4 py-5 text-white sm:px-8"><div className="mx-auto flex max-w-6xl items-center justify-between gap-4"><Link href="/" className="flex items-center gap-3 font-bold tracking-[.16em]"><img src={logoSrc} alt="NEXUS-smis" className="h-10 w-10 rounded-lg object-contain" /><span>NEXUS<span className="text-[#e7bd6d]">·</span>SMIS</span></Link><Link href="/apply" className="hidden items-center gap-2 rounded-full bg-[#f3cc78] px-4 py-2 text-xs font-extrabold text-[#173f35] transition hover:-translate-y-0.5 hover:bg-[#ffe09b] sm:inline-flex">Apply for your school <ArrowRight size={14} /></Link></div></section>
    <section className="mx-auto max-w-6xl px-4 pb-12 pt-8 sm:px-8 sm:pt-12"><div className="grid items-center gap-8 lg:grid-cols-[.62fr_1.38fr]"><div><p className="text-xs font-extrabold uppercase tracking-[.18em] text-[#b17b2d]">NEXUS school management system</p><h1 className="mt-3 max-w-xl text-3xl font-black leading-tight tracking-tight sm:text-5xl">Running a school is complex. Managing it shouldn&apos;t be.</h1><p className="mt-4 max-w-lg text-sm leading-6 text-[#5f7068] sm:text-base">One connected platform for school leaders, teachers and administrators — built around the realities of Kenyan schools.</p><div className="mt-5 flex flex-wrap gap-3"><Link href="/apply" className="inline-flex items-center gap-2 rounded-xl bg-[#1d6a57] px-5 py-3.5 text-sm font-extrabold text-white shadow-lg shadow-[#1d6a57]/20 transition hover:-translate-y-0.5 hover:bg-[#155443]">Apply Now <ArrowRight size={16} /></Link><Link href="/" className="inline-flex items-center gap-2 rounded-xl border border-[#cfe0d3] bg-white px-5 py-3.5 text-sm font-bold text-[#28483f] transition hover:-translate-y-0.5 hover:border-[#1d6a57]">Sign in to NEXUS <ExternalLink size={15} /></Link></div></div>
      <div className="rounded-[1.25rem] border border-[#d8e6dc] bg-white p-3 shadow-[0_18px_60px_rgba(37,64,53,.14)]"><div className="group relative"><video ref={videoRef} onPlay={() => setIsPlaying(true)} onPause={() => setIsPlaying(false)} onEnded={() => setIsPlaying(false)} className="aspect-video w-full rounded-[.85rem] bg-[#0f2d27] transition duration-300 ease-out group-hover:scale-[1.01] group-hover:shadow-[0_12px_30px_rgba(29,106,87,.18)]" controls preload="metadata" poster={posterSrc} playsInline muted={muted}><source src={videoSrc} type="video/mp4" /><track kind="captions" src="/nexus-ad-captions.vtt" srcLang="en" label="English captions" default />Your browser does not support embedded video.</video>{!isPlaying && <button type="button" onClick={() => { void videoRef.current?.play(); }} className="absolute left-1/2 top-1/2 inline-flex -translate-x-1/2 -translate-y-1/2 items-center gap-2 rounded-full bg-[#f3cc78]/95 px-5 py-3 text-sm font-black text-[#173f35] shadow-[0_10px_28px_rgba(18,63,53,.28)] transition duration-200 hover:scale-105 hover:bg-[#ffe09b] focus-visible:outline focus-visible:outline-4 focus-visible:outline-[#f3cc78]/60 motion-safe:animate-pulse" aria-label="Play NEXUS advertisement"><PlayCircle size={20} /> Watch the story</button>}<Link href="/apply" className="absolute bottom-3 left-3 inline-flex items-center gap-1.5 rounded-full bg-[#f3cc78] px-3 py-2 text-xs font-black text-[#173f35] shadow-lg transition hover:-translate-y-0.5 hover:scale-105 hover:bg-[#ffe09b] sm:hidden" aria-label="Apply now for your school">Apply Now <ArrowRight size={14} /></Link><button type="button" onClick={() => { const next = !muted; setMuted(next); if (videoRef.current) videoRef.current.muted = next; }} className="absolute bottom-2 right-2 inline-flex h-8 w-8 items-center justify-center rounded-full bg-[#123f35]/85 p-1.5 text-white shadow-md backdrop-blur-sm transition hover:bg-[#1d6a57]" aria-label={muted ? "Unmute advertisement" : "Mute advertisement"} title={muted ? "Unmute advertisement" : "Mute advertisement"}>{muted ? <VolumeX size={15} /> : <Volume2 size={15} />}<span className="sr-only">{muted ? "Unmute" : "Mute"}</span></button></div><div className="flex items-center gap-2 px-2 pb-1 pt-3 text-xs font-bold text-[#5f7068]"><PlayCircle size={15} className="text-[#1d6a57]" /> NEXUS product advertisement · 58 seconds</div><div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[#edf1eb] px-2 pt-3"><span className="mr-1 text-xs font-bold text-[#718077]">Share this story:</span><button type="button" onClick={() => trackAndOpen(whatsappUrl)} className="inline-flex items-center gap-1.5 rounded-lg bg-[#25D366] px-3 py-2 text-xs font-extrabold text-white transition hover:-translate-y-0.5 hover:bg-[#1fad54]"><MessageCircle size={14} /> WhatsApp</button><button type="button" onClick={() => { incrementMetric("nexus-ad-shares"); window.location.href = emailUrl; }} className="inline-flex items-center gap-1.5 rounded-lg border border-[#bfd0c1] bg-white px-3 py-2 text-xs font-extrabold text-[#28483f] transition hover:-translate-y-0.5 hover:border-[#1d6a57]"><Mail size={14} /> Email</button><button type="button" onClick={() => { copyLink(); incrementMetric("nexus-ad-shares"); }} className="inline-flex items-center gap-1.5 rounded-lg border border-[#bfd0c1] bg-white px-3 py-2 text-xs font-extrabold text-[#28483f] transition hover:-translate-y-0.5 hover:border-[#1d6a57]"><Copy size={14} /> {copied ? "Copied" : "Copy Link"}</button><button type="button" onClick={() => void downloadAdvertisement()} disabled={isDownloading} className="inline-flex items-center gap-1.5 rounded-lg bg-[#1d6a57] px-3 py-2 text-xs font-extrabold text-white transition hover:-translate-y-0.5 hover:bg-[#155443] disabled:cursor-wait disabled:opacity-60"><Download size={14} /> {isDownloading ? "Preparing download…" : "Download video"}</button></div></div></div></section>
    <section className="border-y border-[#e0e7df] bg-[#fffefa] px-4 py-10 sm:px-8"><div className="mx-auto max-w-6xl"><div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{highlights.map(item => <div key={item} className="rounded-xl border border-[#dfe8df] bg-[#f8fbf7] p-4 text-sm font-bold leading-6 text-[#28483f]"><CheckCircle2 size={18} className="mb-3 text-[#1d6a57]" />{item}</div>)}</div></div></section>
    <section className="bg-[#173f35] px-4 py-12 text-center text-white sm:px-8"><p className="text-xs font-extrabold uppercase tracking-[.18em] text-[#e7bd6d]">Ready to transform your school?</p><h2 className="mx-auto mt-3 max-w-2xl text-3xl font-black sm:text-4xl">NEXUS — one platform. Every school operation. Total control.</h2><Link href="/apply" className="mt-7 inline-flex items-center gap-2 rounded-xl bg-[#f3cc78] px-6 py-3.5 text-sm font-extrabold text-[#173f35] transition hover:-translate-y-0.5 hover:bg-[#ffe09b]">Apply Now and join the NEXUS family <ArrowRight size={16} /></Link></section>
  </main>;
}
