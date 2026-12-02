import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { parseTicketQr } from "./qr";

export type ScanResult = { ok: boolean; text: string };

const SAME_CODE_PAUSE_MS = 4000; // one QR code held in front of the camera must not be processed again and again
const FRAME_MS = 200;

function cameraMessage(err: unknown, fallback: string): string {
  const name = err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return `Camera access was blocked. Allow the camera for this site in your browser, or type ${fallback} instead.`;
  if (name === "NotFoundError" || name === "OverconstrainedError") return `No camera was found on this device. Type ${fallback} instead.`;
  if (name === "NotReadableError") return "The camera is being used by another app. Close it and try again.";
  return `Couldn't start the camera. Type ${fallback} instead.`;
}

/** Live camera scanner for ticket QR codes. Keeps scanning so a whole queue can be checked in without pressing anything. */
export function Scanner({ target, onScan, onClose, parse = parseTicketQr, hint = "Hold a ticket's QR code in front of the camera.", notOurs = "That isn't a Gather ticket QR code.", fallback = "the ticket code" }: {
  target: string; onScan: (code: string) => Promise<ScanResult>; onClose: () => void;
  /** Reads a scanned value; null = not one of ours. Defaults to ticket codes (door check-in). */
  parse?: (text: string) => string | null; hint?: string; notOurs?: string; fallback?: string;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState<"starting" | "scanning" | "error">("starting");
  const [problem, setProblem] = useState("");
  const [last, setLast] = useState<ScanResult | null>(null);
  const handler = useRef(onScan);
  const parser = useRef(parse);
  parser.current = parse;
  handler.current = onScan; // always the latest, so the target (entrance or session) can change while scanning

  useEffect(() => {
    let stopped = false;
    let stream: MediaStream | null = null;
    let timer = 0;
    let busy = false;
    const handled = new Map<string, number>();
    const canvas = document.createElement("canvas");

    const fail = (message: string) => { if (!stopped) { setProblem(message); setState("error"); } };

    const handle = async (text: string) => {
      const now = Date.now();
      const code = parser.current(text);
      const key = code ?? text;
      if (now - (handled.get(key) ?? 0) < SAME_CODE_PAUSE_MS) return;
      handled.set(key, now);
      if (!code) { setLast({ ok: false, text: notOurs }); return; }
      busy = true;
      try {
        const result = await handler.current(code);
        if (!stopped) { setLast(result); navigator.vibrate?.(result.ok ? 60 : [80, 60, 80]); }
      } finally { busy = false; }
    };

    (async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        return fail(`The camera needs a secure connection (https) or localhost. Type ${fallback} instead.`);
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false,
        });
      } catch (err) { return fail(cameraMessage(err, fallback)); }
      const el = video.current;
      if (stopped || !el) { stream.getTracks().forEach((t) => t.stop()); return; }
      el.srcObject = stream;
      el.setAttribute("playsinline", "true");
      await el.play().catch(() => undefined);
      setState("scanning");

      // The browser's own detector is fastest where it exists; jsQR reads frames everywhere else.
      let detector: { detect: (source: CanvasImageSource) => Promise<{ rawValue: string }[]> } | null = null;
      try {
        const Native = (window as unknown as { BarcodeDetector?: new (o: { formats: string[] }) => typeof detector }).BarcodeDetector;
        if (Native) detector = new Native({ formats: ["qr_code"] });
      } catch { detector = null; }
      const decode = detector ? null : (await import("jsqr")).default;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });

      const tick = async () => {
        if (stopped) return;
        if (!busy && el.readyState >= 2 && el.videoWidth) {
          let text: string | null = null;
          try {
            if (detector) {
              text = (await detector.detect(el))[0]?.rawValue ?? null;
            } else if (decode && ctx) {
              const scale = Math.min(1, 640 / el.videoWidth);
              canvas.width = Math.round(el.videoWidth * scale);
              canvas.height = Math.round(el.videoHeight * scale);
              ctx.drawImage(el, 0, 0, canvas.width, canvas.height);
              const frame = ctx.getImageData(0, 0, canvas.width, canvas.height);
              text = decode(frame.data, frame.width, frame.height, { inversionAttempts: "dontInvert" })?.data ?? null;
            }
          } catch { /* one unreadable frame is not an error */ }
          if (text) void handle(text);
        }
        timer = window.setTimeout(tick, FRAME_MS);
      };
      void tick();
    })();

    return () => {
      stopped = true;
      window.clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
      if (video.current) video.current.srcObject = null;
    };
  }, []);

  return (
    <div className="scanner" role="region" aria-label="QR code scanner">
      <div className="scanner-head">
        <b>Scanning for {target}</b>
        <button className="icon-btn" onClick={onClose} aria-label="Stop scanning"><X size={18} /></button>
      </div>
      {state === "error" ? <p className="form-error" role="alert">{problem}</p> : (
        <div className="scanner-view">
          <video ref={video} muted playsInline aria-label="Camera view" />
          <span className="scanner-frame" aria-hidden="true" />
          {state === "starting" && <span className="scanner-wait">Starting camera…</span>}
        </div>
      )}
      <p className={`scanner-status ${last ? (last.ok ? "ok" : "bad") : ""}`} role="status" aria-live="polite">
        {last ? last.text : state === "scanning" ? hint : ""}
      </p>
    </div>
  );
}
