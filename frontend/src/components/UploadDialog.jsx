import { useState, useRef } from "react";
import api, { BACKEND_URL } from "@/lib/api";
import { toast } from "sonner";
import { Loader2, UploadCloud, X, ShieldCheck } from "lucide-react";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

export default function UploadDialog({ open, onOpenChange, collectionId, onUpdated }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [title, setTitle] = useState("");
  const [caption, setCaption] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const inputRef = useRef(null);

  const reset = () => {
    setFile(null); setPreview(null); setTitle(""); setCaption(""); setConsent(false); setBusy(false);
  };

  const pick = (f) => {
    if (!f) return;
    if (!["image/jpeg", "image/png", "image/webp", "image/gif"].includes(f.type)) {
      toast.error("Please choose a JPG, PNG, WEBP or GIF image");
      return;
    }
    if (f.size > 15 * 1024 * 1024) {
      toast.error("Image is too large (max 15MB)");
      return;
    }
    setFile(f);
    setPreview(URL.createObjectURL(f));
    if (!title) setTitle(f.name.replace(/\.[^.]+$/, ""));
  };

  const submit = async () => {
    if (!file || !consent) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const up = await api.post("/uploads", fd, { headers: { "Content-Type": "multipart/form-data" } });
      const imageUrl = `${BACKEND_URL}${up.data.file_url}`;
      const res = await api.post(`/collections/${collectionId}/items`, {
        archive_id: `upload-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        title: title.trim() || "My photo",
        image_url: imageUrl,
        caption: caption.trim(),
        format: "User upload",
        is_upload: true,
        copyright_consent: true,
      });
      toast.success("Photo added to collection");
      onUpdated(res.data);
      reset();
      onOpenChange(false);
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Could not upload photo");
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v) reset(); onOpenChange(v); }}>
      <DialogContent data-testid="upload-dialog">
        <DialogHeader>
          <DialogTitle className="font-serif text-2xl">Upload your own photo</DialogTitle>
          <DialogDescription>Add an image you own to this collection. You'll confirm you hold the rights before it's added.</DialogDescription>
        </DialogHeader>

        {!preview ? (
          <button
            data-testid="upload-dropzone"
            onClick={() => inputRef.current?.click()}
            className="w-full border-2 border-dashed border-stoneline hover:border-brick rounded-xl py-12 flex flex-col items-center gap-3 text-muted-foreground hover:text-brick transition-colors"
          >
            <UploadCloud className="h-10 w-10" />
            <span className="text-sm font-medium">Click to choose an image</span>
            <span className="text-xs">JPG, PNG, WEBP or GIF · up to 15MB</span>
          </button>
        ) : (
          <div className="relative">
            <img src={preview} alt="preview" className="w-full max-h-64 object-contain rounded-lg border border-stoneline bg-stone-50" />
            <button
              onClick={() => { setFile(null); setPreview(null); }}
              className="absolute top-2 right-2 bg-ink/70 text-parchment p-1.5 rounded-full hover:bg-ink"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}
        <input ref={inputRef} type="file" accept="image/*" data-testid="upload-file-input" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />

        <div className="space-y-3">
          <div>
            <label className="text-sm font-medium">Title</label>
            <Input data-testid="upload-title-input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Give your photo a title" className="mt-1" />
          </div>
          <div>
            <label className="text-sm font-medium">Caption (optional)</label>
            <Textarea data-testid="upload-caption-input" value={caption} onChange={(e) => setCaption(e.target.value)} rows={2} placeholder="Describe this photo…" className="mt-1 resize-none" />
          </div>
        </div>

        <label className="flex items-start gap-3 bg-brick/5 border border-brick/20 rounded-lg p-3 cursor-pointer">
          <input
            type="checkbox"
            data-testid="copyright-consent-checkbox"
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-brick"
          />
          <span className="text-sm text-ink flex items-start gap-1.5">
            <ShieldCheck className="h-4 w-4 text-brick shrink-0 mt-0.5" />
            I confirm that I own the copyright to this image, or otherwise have the right to share it, and I grant Archive Nepal permission to display it in this collection.
          </span>
        </label>

        <button
          data-testid="upload-submit-btn"
          onClick={submit}
          disabled={!file || !consent || busy}
          className="inline-flex items-center justify-center gap-2 bg-brick hover:bg-brick-dark text-parchment px-5 py-2.5 rounded-full font-semibold transition-colors disabled:opacity-50"
        >
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <UploadCloud className="h-4 w-4" />} Upload & add
        </button>
      </DialogContent>
    </Dialog>
  );
}
