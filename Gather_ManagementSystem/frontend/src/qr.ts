/** What a ticket's QR code carries, and how to read one back. Kept in step with services.normalize_ticket_code. */
export const QR_PREFIX = "GATHER:";

export const ticketPayload = (code: string) => `${QR_PREFIX}${code.toUpperCase()}`;

/** The 8-character ticket code from a scanned or typed value, or null when it isn't a Gather ticket
 *  (so a stranger's QR code, like a website link, is ignored instead of sent to the server). */
export function parseTicketQr(text: string): string | null {
  let value = text.trim().toUpperCase();
  if (value.startsWith(QR_PREFIX)) value = value.slice(QR_PREFIX.length);
  value = value.replace(/[-\s]/g, "");
  return /^[A-HJ-NP-Z2-9]{8}$/.test(value) ? value : null; // same alphabet as the server (no I, O, 0, 1)
}

/** What an exclusive event's invitation QR code carries. Differs from a ticket's, so the two are never confused. */
export const INVITE_PREFIX = "GATHER-INVITE:";
export const invitePayload = (code: string) => `${INVITE_PREFIX}${code.toUpperCase()}`;

/** The 8-character invitation code from a scanned or typed value, or null. A bare code is accepted so people can type it;
 *  a ticket QR ("GATHER:...") or a stranger's QR code is refused here instead of being sent to the server. */
export function parseInviteQr(text: string): string | null {
  let value = text.trim().toUpperCase();
  if (value.startsWith(INVITE_PREFIX)) value = value.slice(INVITE_PREFIX.length);
  else if (value.startsWith(QR_PREFIX.toUpperCase())) return null;
  value = value.replace(/[-\s]/g, "");
  return /^[A-HJ-NP-Z2-9]{8}$/.test(value) ? value : null;
}
