import { useEffect, useRef, useState } from "react";
import { ImagePlus, RefreshCw, X } from "lucide-react";
import { api, errText, sendImage, type EventImage, type EventItem } from "./api";
import { forBanner, forPhoto, IMAGE_TYPES } from "./imageTools";

export const MAX_PHOTOS = 6; // keep in step with media.MAX_GALLERY on the server

type Pending = { key: string; blob: Blob; preview: string };
/** What the organizer has chosen in the form. Nothing is uploaded until the event itself is saved. */
export type MediaDraft = { banner: Pending | null; dropBanner: boolean; photos: Pending[]; dropPhotos: string[] };
export const emptyDraft = (): MediaDraft => ({ banner: null, dropBanner: false, photos: [], dropPhotos: [] });
export const draftChanged = (d: MediaDraft) => !!d.banner || d.dropBanner || d.photos.length > 0 || d.dropPhotos.length > 0;

/**
 * Upload what the draft says, after the event is saved. One failed picture never undoes the event or the other pictures:
 * the problems come back as sentences for the caller to show.
 */
export async function applyDraft(eventId: number, draft: MediaDraft): Promise<{ event: EventItem | null; problems: string[] }> {
  let event: EventItem | null = null;
  const problems: string[] = [];
  const run = async (what: string, job: () => Promise<EventItem>) => {
    try { event = await job(); } catch (err) { problems.push(`${what}: ${errText(err)}`); }
  };
  if (draft.banner) await run("The banner", () => sendImage<EventItem>(`/events/${eventId}/banner`, draft.banner!.blob, "PUT"));
  else if (draft.dropBanner) await run("Removing the banner", () => api<EventItem>(`/events/${eventId}/banner`, { method: "DELETE" }));
  for (const id of draft.dropPhotos) await run("Removing a photo", () => api<EventItem>(`/events/${eventId}/images/${id}`, { method: "DELETE" }));
  for (const [i, p] of draft.photos.entries()) await run(`Photo ${i + 1}`, () => sendImage<EventItem>(`/events/${eventId}/images`, p.blob, "POST"));
  return { event, problems };
}

let counter = 0;
const pending = (blob: Blob): Pending => ({ key: `p${++counter}`, blob, preview: URL.createObjectURL(blob) });

/** The banner and photos part of the event form. */
export function EventMediaEditor({ event, draft, onChange }: { event: EventItem | null; draft: MediaDraft; onChange: (d: MediaDraft) => void }) {
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const bannerInput = useRef<HTMLInputElement>(null);
  const photoInput = useRef<HTMLInputElement>(null);
  const latest = useRef(draft);
  latest.current = draft;
  // Free the browser's copies of the previews when the form closes.
  useEffect(() => () => {
    const d = latest.current;
    [d.banner, ...d.photos].forEach((p) => p && URL.revokeObjectURL(p.preview));
  }, []);

  const savedBanner = event?.banner_url && !draft.dropBanner ? event.banner_url : null;
  const banner = draft.banner?.preview ?? savedBanner;
  const savedPhotos: EventImage[] = (event?.gallery ?? []).filter((g) => !draft.dropPhotos.includes(g.id));
  const total = savedPhotos.length + draft.photos.length;

  const chooseBanner = async (file?: File) => {
    if (!file) return;
    setError(""); setWorking(true);
    try {
      const blob = await forBanner(file);
      if (draft.banner) URL.revokeObjectURL(draft.banner.preview);
      onChange({ ...draft, banner: pending(blob), dropBanner: false });
    } catch (err) { setError(errText(err)); }
    finally { setWorking(false); if (bannerInput.current) bannerInput.current.value = ""; }
  };
  const removeBanner = () => {
    if (draft.banner) URL.revokeObjectURL(draft.banner.preview);
    onChange({ ...draft, banner: null, dropBanner: !!event?.banner_url });
  };
  const addPhotos = async (files: FileList | null) => {
    if (!files?.length) return;
    setError(""); setWorking(true);
    const room = MAX_PHOTOS - total;
    const added: Pending[] = [];
    try {
      for (const file of Array.from(files).slice(0, Math.max(room, 0))) added.push(pending(await forPhoto(file)));
      if (files.length > room) setError(`Only ${MAX_PHOTOS} photos fit besides the banner, so ${files.length - room} weren't added.`);
    } catch (err) { setError(errText(err)); }
    finally {
      if (added.length) onChange({ ...draft, photos: [...draft.photos, ...added] });
      setWorking(false); if (photoInput.current) photoInput.current.value = "";
    }
  };
  const dropSaved = (id: string) => onChange({ ...draft, dropPhotos: [...draft.dropPhotos, id] });
  const dropPending = (key: string) => {
    const gone = draft.photos.find((p) => p.key === key);
    if (gone) URL.revokeObjectURL(gone.preview);
    onChange({ ...draft, photos: draft.photos.filter((p) => p.key !== key) });
  };

  return (
    <fieldset className="span2 media-editor">
      <legend>Banner and photos</legend>
      <input ref={bannerInput} type="file" accept={IMAGE_TYPES} hidden onChange={(e) => void chooseBanner(e.target.files?.[0])} />
      <input ref={photoInput} type="file" accept={IMAGE_TYPES} multiple hidden onChange={(e) => void addPhotos(e.target.files)} />
      {banner ? (
        <div className="banner-edit">
          <img src={banner} alt="Event banner preview" />
          <div className="banner-tools">
            <button type="button" className="btn small" disabled={working} onClick={() => bannerInput.current?.click()}><RefreshCw size={14} /> Replace</button>
            <button type="button" className="btn small" disabled={working} onClick={removeBanner}><X size={14} /> Remove</button>
          </div>
        </div>
      ) : (
        <button type="button" className="banner-add" disabled={working} onClick={() => bannerInput.current?.click()}>
          <ImagePlus size={22} aria-hidden="true" />
          <b>{working ? "Preparing picture…" : "Add a banner"}</b>
          <span>A wide picture for the top of your event. Landscape works best, around 1600 × 900.</span>
        </button>
      )}
      <div className="photo-grid" aria-label="Event photos">
        {savedPhotos.map((g) => (
          <figure key={g.id}><img src={g.url} alt="" loading="lazy" /><button type="button" aria-label="Remove this photo" onClick={() => dropSaved(g.id)}><X size={13} /></button></figure>
        ))}
        {draft.photos.map((p) => (
          <figure key={p.key} className="new"><img src={p.preview} alt="" /><button type="button" aria-label="Remove this photo" onClick={() => dropPending(p.key)}><X size={13} /></button></figure>
        ))}
        {total < MAX_PHOTOS && (
          <button type="button" className="photo-add" disabled={working} onClick={() => photoInput.current?.click()}>
            <ImagePlus size={18} aria-hidden="true" /><span>Add photos</span>
          </button>
        )}
      </div>
      <span className="hint">{total} of {MAX_PHOTOS} photos. Pictures are saved when you save the event, and are shrunk to a web-friendly size first.</span>
      {error && <p className="form-error" role="alert">{error}</p>}
    </fieldset>
  );
}

/** The banner across the top of an event, for anyone looking at it. Draws nothing when there is none. */
export function EventBanner({ url, title }: { url: string | null | undefined; title: string }) {
  return url ? <img className="event-banner" src={url} alt={`Banner for ${title}`} loading="lazy" /> : null;
}

/** The event's extra photos as a row of thumbnails that open full size. */
export function EventGallery({ images }: { images: EventImage[] }) {
  if (!images.length) return null;
  return (
    <div className="gallery" role="list" aria-label="Event photos">
      {images.map((g, i) => (
        <a key={g.id} href={g.url} target="_blank" rel="noreferrer" role="listitem" aria-label={`Open photo ${i + 1} in a new tab`}>
          <img src={g.url} alt="" loading="lazy" />
        </a>
      ))}
    </div>
  );
}
