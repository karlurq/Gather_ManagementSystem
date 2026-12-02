import { useEffect, useState } from "react";
import { toDataURL } from "qrcode";
import { ticketLabel } from "./api";
import { invitePayload, ticketPayload } from "./qr";

/** A ticket's QR code, drawn in the browser. Black on white with a quiet zone so cameras read it easily. */
export function TicketQr({ code, size = 240 }: { code: string; size?: number }) {
  return <QrImage payload={ticketPayload(code)} label={`ticket ${ticketLabel(code)}`} size={size} />;
}

/** An exclusive event's invitation QR code: joiners scan it from their Scan tab. */
export function InviteQr({ code, size = 200, label = "invitation" }: { code: string; size?: number; label?: string }) {
  return <QrImage payload={invitePayload(code)} label={label} size={size} />;
}

function QrImage({ payload, label, size }: { payload: string; label: string; size: number }) {
  const [src, setSrc] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let current = true;
    setSrc(""); setFailed(false);
    toDataURL(payload, { width: size * 2, margin: 2, errorCorrectionLevel: "M", color: { dark: "#000000", light: "#ffffff" } })
      .then((url) => { if (current) setSrc(url); })
      .catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [payload, size]);
  if (failed) return <p className="form-error">Couldn&rsquo;t draw the QR code. Use the code instead.</p>;
  return (
    <div className="qr" style={{ width: size, height: size }}>
      {src && <img src={src} width={size} height={size} alt={`QR code for ${label}`} />}
    </div>
  );
}
