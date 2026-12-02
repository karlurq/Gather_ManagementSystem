import { useEffect, useRef, useState } from "react";
import { ImageUp, KeyRound, ScanLine } from "lucide-react";
import { api, errText, type PublicEvent } from "./api";
import { readQrFromImage } from "./imageTools";
import { parseInviteQr } from "./qr";
import { Scanner } from "./Scanner";

/** The joiner's Scan tab: scan an exclusive event's invitation QR code, upload a picture of it, or type its code, to unlock the event. */
export function JoinWithCode({ onUnlocked }: { onUnlocked: (event: PublicEvent, code: string) => void }) {
  const [scanning, setScanning] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(false);
  const [over, setOver] = useState(false); // a file is being dragged over the box
  const file = useRef<HTMLInputElement>(null);

  const unlock = async (code: string): Promise<PublicEvent> => {
    const event = await api<PublicEvent>("/public/events/unlock", { method: "POST", body: JSON.stringify({ code }) });
    setScanning(false);
    onUnlocked(event, code);
    return event;
  };
  const submit = async () => {
    const code = parseInviteQr(typed);
    if (!code) return setError("An invitation code has 8 letters and numbers, like AB3D-9KQ2.");
    setError(""); setBusy(true);
    try { await unlock(code); setTyped(""); }
    catch (err) { setError(errText(err)); }
    finally { setBusy(false); }
  };

  /** A saved screenshot or photo of the invitation QR code. Read here in the browser; only the code is sent to the server. */
  const fromPicture = async (picture: File | undefined | null) => {
    if (!picture) return;
    if (!picture.type.startsWith("image/")) return setError("That isn't a picture. Choose a screenshot or photo of the QR code.");
    setError(""); setReading(true); setScanning(false);
    try {
      const text = await readQrFromImage(picture);
      if (!text) throw new Error("No QR code found in that picture. Try a sharper screenshot with the whole QR code showing, or type the code instead.");
      const code = parseInviteQr(text);
      if (!code) {
        const ticket = /^GATHER:/i.test(text.trim());
        throw new Error(ticket ? "That's a ticket QR code, not an invitation. Ask the organizer for the invitation QR code or code."
          : "That QR code isn't a Gather invitation.");
      }
      await unlock(code);
    } catch (err) { setError(errText(err)); }
    finally { setReading(false); if (file.current) file.current.value = ""; }
  };

  // Pasting a screenshot (Ctrl/Cmd+V) works on this page too.
  const latest = useRef(fromPicture);
  latest.current = fromPicture;
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const picture = Array.from(e.clipboardData?.files ?? []).find((f) => f.type.startsWith("image/"));
      if (picture) { e.preventDefault(); void latest.current(picture); }
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, []);

  return (
    <>
      <header className="page-head"><div><h1>Scan an invitation</h1><p className="sub">Some events are by invitation. Scan the QR code you were given, upload a picture of it, or type the code, to see the event and register.</p></div></header>
      <div className={`scan-box ${over ? "drop-over" : ""}`}
        onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setOver(true); } }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); }}
        onDrop={(e) => { e.preventDefault(); setOver(false); void fromPicture(e.dataTransfer.files[0]); }}>
        {scanning ? (
          <Scanner target="an invitation QR code" parse={parseInviteQr} fallback="the invitation code"
            hint="Point the camera at the event's invitation QR code."
            notOurs="That isn't a Gather invitation QR code."
            onClose={() => setScanning(false)}
            onScan={async (code) => {
              try { const e = await unlock(code); return { ok: true, text: `Found “${e.title}”.` }; }
              catch (err) { return { ok: false, text: errText(err) }; }
            }} />
        ) : (
          <div className="scan-actions">
            <button className="btn primary" onClick={() => { setError(""); setScanning(true); }} disabled={reading}><ScanLine size={16} /> Scan QR code</button>
            <input ref={file} type="file" accept="image/*" hidden aria-label="Upload a picture of the QR code" onChange={(e) => void fromPicture(e.target.files?.[0])} />
            <button className="btn" onClick={() => file.current?.click()} disabled={reading}><ImageUp size={16} /> {reading ? "Reading picture…" : "Upload QR image"}</button>
          </div>
        )}
        <p className="hint drop-hint">You can also drop or paste a screenshot of the QR code here.</p>
        <form className="code-entry" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <input aria-label="Invitation code" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="AB3D-9KQ2" maxLength={20}
            autoCapitalize="characters" autoComplete="off" spellCheck={false} />
          <button className="btn" type="submit" disabled={busy || !typed.trim()}><KeyRound size={15} /> {busy ? "Checking…" : "Use code"}</button>
        </form>
        {error && <p className="form-error" role="alert">{error}</p>}
      </div>
    </>
  );
}
