/** Picking and shrinking pictures in the browser before they are uploaded, and reading a QR code out of a picture. */

export const IMAGE_TYPES = "image/png,image/jpeg,image/webp,image/gif";
const READABLE = /^image\/(png|jpe?g|webp|gif)$/;

/** Load a picture file into something that can be drawn on a canvas. */
async function decode(file: Blob): Promise<{ source: CanvasImageSource; width: number; height: number; done: () => void }> {
  if (typeof createImageBitmap === "function") {
    try {
      const bmp = await createImageBitmap(file);
      return { source: bmp, width: bmp.width, height: bmp.height, done: () => bmp.close() };
    } catch { /* fall back to an <img> below */ }
  }
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    return { source: img, width: img.naturalWidth, height: img.naturalHeight, done: () => URL.revokeObjectURL(url) };
  } catch {
    URL.revokeObjectURL(url);
    throw new Error("That file couldn't be opened as a picture. Use a JPG, PNG, WebP or GIF.");
  }
}

const toBlob = (canvas: HTMLCanvasElement, type: string, quality: number) =>
  new Promise<Blob>((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Couldn't prepare that picture."))), type, quality));

export type ShrinkOptions = {
  maxWidth: number; maxHeight: number;
  /** Crop to a centred square of maxWidth x maxWidth (profile pictures). */
  square?: boolean;
  quality?: number;
};

/**
 * Make a picture small enough to upload quickly: scaled down to fit, flattened onto white, saved as JPEG.
 * A picture that already fits and is a small JPEG/PNG/WebP is sent as it is. (Animated GIFs lose their animation.)
 */
export async function shrinkImage(file: File, { maxWidth, maxHeight, square = false, quality = 0.86 }: ShrinkOptions): Promise<Blob> {
  if (!READABLE.test(file.type)) throw new Error("Choose a JPG, PNG, WebP or GIF picture.");
  const pic = await decode(file);
  try {
    const fits = pic.width <= maxWidth && pic.height <= maxHeight;
    if (!square && fits && file.size <= 1_500_000 && file.type !== "image/gif") return file;
    let sx = 0, sy = 0, sw = pic.width, sh = pic.height, dw: number, dh: number;
    if (square) {
      const side = Math.min(pic.width, pic.height);
      sx = Math.round((pic.width - side) / 2); sy = Math.round((pic.height - side) / 2); sw = sh = side;
      dw = dh = Math.min(maxWidth, side);
    } else {
      const k = Math.min(1, maxWidth / pic.width, maxHeight / pic.height);
      dw = Math.max(1, Math.round(pic.width * k)); dh = Math.max(1, Math.round(pic.height * k));
    }
    const canvas = document.createElement("canvas");
    canvas.width = dw; canvas.height = dh;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("This browser can't prepare pictures. Try another browser.");
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, dw, dh);  // transparent areas become white, not black
    ctx.drawImage(pic.source, sx, sy, sw, sh, 0, 0, dw, dh);
    return await toBlob(canvas, "image/jpeg", quality);
  } finally { pic.done(); }
}

/** The tidy sizes the app uses. */
export const forBanner = (file: File) => shrinkImage(file, { maxWidth: 1600, maxHeight: 900 });
export const forPhoto = (file: File) => shrinkImage(file, { maxWidth: 1600, maxHeight: 1600 });
export const forAvatar = (file: File) => shrinkImage(file, { maxWidth: 256, maxHeight: 256, square: true });

/* ---------- reading a QR code out of a picture ---------- */

type Detector = { detect: (source: ImageBitmap) => Promise<{ rawValue: string }[]> };

/**
 * The text of the first QR code found in a picture (a saved screenshot or a photo), or null when there is none.
 * Uses the browser's own detector where it exists and jsQR everywhere else, trying a few sizes because a QR code
 * in a big photo reads better when the photo is scaled down, and a small screenshot reads better as it is.
 */
export async function readQrFromImage(file: Blob): Promise<string | null> {
  let bitmap: ImageBitmap;
  try { bitmap = await createImageBitmap(file); }
  catch { throw new Error("That file couldn't be opened as a picture. Use a JPG, PNG or WebP screenshot or photo."); }
  try {
    const Native = (window as unknown as { BarcodeDetector?: new (o: { formats: string[] }) => Detector }).BarcodeDetector;
    if (Native) {
      try {
        const found = (await new Native({ formats: ["qr_code"] }).detect(bitmap))[0]?.rawValue;
        if (found) return found;
      } catch { /* fall through to jsQR */ }
    }
    const decode = (await import("jsqr")).default;
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return null;
    const longest = Math.max(bitmap.width, bitmap.height);
    const sizes = Array.from(new Set([Math.min(longest, 1400), Math.min(longest, 900), Math.min(longest, 600)])); // never scales up
    for (const target of sizes) {
      const k = target / longest;
      canvas.width = Math.max(1, Math.round(bitmap.width * k)); canvas.height = Math.max(1, Math.round(bitmap.height * k));
      ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, canvas.width, canvas.height); // a transparent PNG would read as black
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const frame = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const hit = decode(frame.data, frame.width, frame.height, { inversionAttempts: "attemptBoth" });
      if (hit?.data) return hit.data;
    }
    return null;
  } finally { bitmap.close(); }
}
