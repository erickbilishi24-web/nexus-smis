import { useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { trpc } from "@/lib/trpc";

type PullState = "idle" | "pulling" | "ready" | "refreshing";

const PULL_THRESHOLD = 72;
const MAX_PULL_DISTANCE = 108;

function isTouchRefreshDevice() {
  return window.matchMedia("(pointer: coarse)").matches || "ontouchstart" in window;
}

function hasScrollableParent(target: EventTarget | null) {
  let node = target instanceof Element ? target : null;
  while (node && node !== document.body) {
    const style = window.getComputedStyle(node);
    const canScroll = /(auto|scroll|overlay)/.test(style.overflowY) && node.scrollHeight > node.clientHeight;
    if (canScroll) return node.scrollTop > 0;
    node = node.parentElement;
  }
  return false;
}

export default function PullToRefresh({ children }: { children: React.ReactNode }) {
  const utils = trpc.useUtils();
  const [state, setState] = useState<PullState>("idle");
  const [distance, setDistance] = useState(0);
  const startRef = useRef<{ x: number; y: number; active: boolean } | null>(null);
  const refreshingRef = useRef(false);

  useEffect(() => {
    const onTouchStart = (event: TouchEvent) => {
      if (!isTouchRefreshDevice() || refreshingRef.current || event.touches.length !== 1) return;
      const touch = event.touches[0];
      const target = event.target instanceof Element ? event.target : null;
      if (target?.closest("button, a, input, textarea, select, summary, [draggable=\"true\"]")) return;
      if (window.scrollY > 0 || hasScrollableParent(event.target)) return;
      startRef.current = { x: touch.clientX, y: touch.clientY, active: true };
      setState("pulling");
      setDistance(0);
    };

    const onTouchMove = (event: TouchEvent) => {
      const start = startRef.current;
      if (!start?.active || refreshingRef.current || event.touches.length !== 1) return;
      const touch = event.touches[0];
      const deltaX = touch.clientX - start.x;
      const deltaY = touch.clientY - start.y;
      if (deltaY <= 0 || Math.abs(deltaY) <= Math.abs(deltaX) || window.scrollY > 0) {
        if (Math.abs(deltaX) > 12 || deltaY < 0) {
          start.active = false;
          setState("idle");
          setDistance(0);
        }
        return;
      }
      if (hasScrollableParent(event.target)) {
        start.active = false;
        setState("idle");
        setDistance(0);
        return;
      }
      event.preventDefault();
      const nextDistance = Math.min(MAX_PULL_DISTANCE, deltaY * 0.55);
      setDistance(nextDistance);
      setState(nextDistance >= PULL_THRESHOLD ? "ready" : "pulling");
    };

    const onTouchEnd = () => {
      const start = startRef.current;
      startRef.current = null;
      if (!start?.active) return;
      const shouldRefresh = state === "ready" || distance >= PULL_THRESHOLD;
      if (!shouldRefresh || refreshingRef.current) {
        setState("idle");
        setDistance(0);
        return;
      }
      refreshingRef.current = true;
      setState("refreshing");
      setDistance(PULL_THRESHOLD);
      void utils.invalidate()
        .then(() => toast.success("NEXUS refreshed", { description: "Latest saved changes are now loaded." }))
        .catch(() => toast.error("Refresh could not complete", { description: "Please try again." }))
        .finally(() => {
          refreshingRef.current = false;
          setState("idle");
          setDistance(0);
        });
    };

    window.addEventListener("touchstart", onTouchStart, { passive: true });
    window.addEventListener("touchmove", onTouchMove, { passive: false });
    window.addEventListener("touchend", onTouchEnd, { passive: true });
    window.addEventListener("touchcancel", onTouchEnd, { passive: true });
    return () => {
      window.removeEventListener("touchstart", onTouchStart);
      window.removeEventListener("touchmove", onTouchMove);
      window.removeEventListener("touchend", onTouchEnd);
      window.removeEventListener("touchcancel", onTouchEnd);
    };
  }, [distance, state, utils]);

  const label = state === "refreshing" ? "Refreshing NEXUS…" : state === "ready" ? "Release to refresh" : "Pull down to refresh";
  const visible = state !== "idle" || distance > 0;

  return (
    <>
      <div
        className="pointer-events-none fixed left-1/2 top-2 z-[100] flex -translate-x-1/2 items-center gap-2 rounded-full border border-[#cfe0d3] bg-[#fffefa]/95 px-3 py-2 text-[.68rem] font-extrabold text-[#1d6a57] shadow-lg backdrop-blur transition-[opacity,transform] duration-200"
        style={{ opacity: visible ? 1 : 0, transform: `translate(-50%, ${visible ? Math.min(distance, PULL_THRESHOLD) / 2 : -12}px)` }}
        role="status"
        aria-live="polite"
      >
        <RefreshCw size={14} className={state === "refreshing" ? "animate-spin motion-reduce:animate-none" : state === "ready" ? "rotate-180 transition-transform" : ""} />
        <span>{label}</span>
      </div>
      {children}
    </>
  );
}
