"use client";

import { Download, ExternalLink, FileText, Loader2, Minus, Plus, X } from "lucide-react";
import * as React from "react";
import { createPortal } from "react-dom";

import { cn } from "@/lib/utils";

/**
 * The resume file itself, in a sheet over the page: the PDF as it was
 * uploaded, with its page count, zoom, fit to width or page, a new tab, and
 * Save. The file is fetched once and its pages are drawn here (pdf.js), each
 * as a sheet on the grey ground. A Word file cannot be shown, so it offers
 * the download instead.
 */
type Doc = import("pdfjs-dist").PDFDocumentProxy;
type Loaded = { url: string; pdf: boolean; doc: Doc | null };

const ZOOMS = [50, 67, 75, 90, 100, 125, 150, 200];
/** A PDF point at 100%, in CSS pixels. */
const PT = 96 / 72;

/** One page, drawn at the given size and kept sharp on dense screens. */
function PageSheet({ doc, number, scale }: { doc: Doc; number: number; scale: number }) {
  const canvas = React.useRef<HTMLCanvasElement>(null);
  React.useEffect(() => {
    let task: { cancel: () => void; promise: Promise<unknown> } | null = null;
    let stop = false;
    void doc.getPage(number).then((page) => {
      const el = canvas.current;
      if (stop || !el) return;
      const ratio = window.devicePixelRatio || 1;
      const view = page.getViewport({ scale: scale * ratio });
      el.width = Math.floor(view.width);
      el.height = Math.floor(view.height);
      el.style.width = `${Math.floor(view.width / ratio)}px`;
      el.style.height = `${Math.floor(view.height / ratio)}px`;
      task = page.render({ canvasContext: el.getContext("2d")!, viewport: view });
      task.promise.catch(() => {});
    });
    return () => {
      stop = true;
      task?.cancel();
    };
  }, [doc, number, scale]);
  return <canvas ref={canvas} role="img" aria-label={`Page ${number}`} className="bg-white shadow-[0_18px_44px_-22px_rgb(0_0_0/0.45)]" />;
}

export function ResumeViewer({ resumeId, name, created, onClose }: { resumeId: string; name: string; created?: string | null; onClose: () => void }) {
  const [file, setFile] = React.useState<Loaded | null>(null);
  const [failed, setFailed] = React.useState(false);
  const [fit, setFit] = React.useState<"page" | "width" | null>("page");
  const [zoom, setZoom] = React.useState(76);
  const close = React.useRef<HTMLButtonElement>(null);
  // The first page's size in points, and the room there is to show it.
  const [page, setPage] = React.useState<{ w: number; h: number } | null>(null);
  const [room, setRoom] = React.useState<{ w: number; h: number } | null>(null);
  const ground = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    const el = ground.current;
    if (!el) return;
    const measure = () => setRoom({ w: el.clientWidth - 48, h: el.clientHeight - 48 });
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  React.useEffect(() => {
    let url: string | null = null;
    let stop = false;
    void (async () => {
      try {
        const res = await fetch(`/api/people/resumes/${resumeId}/file`, { credentials: "same-origin" });
        if (!res.ok) throw new Error(String(res.status));
        const bytes = await res.arrayBuffer();
        if (stop) return;
        const pdf = (res.headers.get("content-type") ?? "").includes("pdf");
        url = URL.createObjectURL(new Blob([bytes], { type: pdf ? "application/pdf" : "application/octet-stream" }));
        let doc: Doc | null = null;
        if (pdf) {
          const pdfjs = await import("pdfjs-dist");
          pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();
          // A copy: the reader takes the bytes it is given.
          doc = await pdfjs.getDocument({ data: bytes.slice(0) }).promise;
          const first = await doc.getPage(1);
          const v = first.getViewport({ scale: 1 });
          if (!stop) setPage({ w: v.width, h: v.height });
        }
        if (stop) return;
        setFile({ url, pdf, doc });
      } catch {
        if (!stop) setFailed(true);
      }
    })();
    return () => {
      stop = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [resumeId]);

  React.useEffect(() => {
    close.current?.focus();
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    const before = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", key);
      document.body.style.overflow = before;
    };
  }, [onClose]);

  const step = (dir: 1 | -1) => {
    // From wherever the fit left it, to the next stop up or down.
    const next = dir > 0 ? (ZOOMS.find((z) => z > percent) ?? ZOOMS.at(-1)!) : ([...ZOOMS].reverse().find((z) => z < percent) ?? ZOOMS[0]!);
    setFit(null);
    setZoom(next);
  };
  // Points to pixels: fit the whole page, fit the width, or the chosen zoom.
  const scale = !page || !room ? PT : fit === "page" ? Math.min(room.h / page.h, room.w / page.w) : fit === "width" ? room.w / page.w : (zoom / 100) * PT;
  const percent = Math.round((scale / PT) * 100);
  const pages = file?.doc?.numPages ?? null;
  const date = created ? new Date(created).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : null;
  const icon = "hover:bg-secondary grid size-9 shrink-0 place-items-center rounded-full transition-colors disabled:opacity-40";

  return createPortal(
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-label={name}>
      <button type="button" aria-label="Close" tabIndex={-1} onClick={onClose} className="panel-fade bg-foreground/45 absolute inset-0 cursor-default" />
      <div className="note-rise bg-secondary absolute inset-y-2 left-1/2 flex w-[min(72rem,calc(100%-1rem))] -translate-x-1/2 flex-col overflow-hidden rounded-3xl shadow-[0_40px_90px_-30px_rgb(0_0_0/0.6)] sm:inset-y-4 sm:w-[min(72rem,calc(100%-2rem))]" data-testid="resume-viewer">
        <div className="bg-card flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-4 py-2.5 sm:px-6">
          <h2 className="font-display max-w-[40%] truncate text-2xl tracking-[-0.01em]">{name}</h2>
          <p className="text-muted-foreground mr-auto truncate text-xs tracking-wide uppercase max-lg:hidden">
            Resume{date && ` · ${date}`} · Original
          </p>
          {file?.pdf && (
            <>
              {pages && (
                <p className="text-muted-foreground text-sm tabular-nums max-md:hidden">
                  {pages === 1 ? "Page 1 of 1" : `${pages} pages`}
                </p>
              )}
              <div className="flex items-center gap-1 max-sm:hidden">
                <button type="button" onClick={() => step(-1)} disabled={percent <= ZOOMS[0]!} aria-label="Zoom out" className={icon}>
                  <Minus className="size-4" aria-hidden />
                </button>
                <span className="w-12 text-center text-sm tabular-nums" aria-live="polite">
                  {percent}%
                </span>
                <button type="button" onClick={() => step(1)} disabled={percent >= ZOOMS.at(-1)!} aria-label="Zoom in" className={icon}>
                  <Plus className="size-4" aria-hidden />
                </button>
              </div>
              <div role="group" aria-label="Fit" className="bg-secondary inline-flex gap-1 rounded-xl border p-1 max-sm:hidden">
                {(["width", "page"] as const).map((f) => (
                  <button key={f} type="button" aria-pressed={fit === f} onClick={() => setFit(f)} className={cn("min-h-8 rounded-lg px-3 text-sm font-medium transition-colors", fit === f ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground")}>
                    Fit {f}
                  </button>
                ))}
              </div>
              <a href={file.url} target="_blank" rel="noreferrer" aria-label="Open in a new tab" title="Open in a new tab" className={icon}>
                <ExternalLink className="size-4" aria-hidden />
              </a>
            </>
          )}
          {file && (
            <a href={file.url} download={name} className="bg-foreground text-background hover:bg-foreground/85 inline-flex h-10 items-center gap-2 rounded-xl px-4 text-sm font-medium transition-[background-color,scale] active:scale-[0.97]">
              <Download className="size-4" aria-hidden /> {file.pdf ? "Save PDF" : "Download"}
            </a>
          )}
          <button ref={close} type="button" onClick={onClose} aria-label="Close" className={icon}>
            <X className="size-4" aria-hidden />
          </button>
        </div>

        <div ref={ground} className="grid min-h-0 flex-1 place-items-center overflow-auto">
          {failed ? (
            <p role="alert" className="text-muted-foreground max-w-sm text-center">
              The file could not be opened. Close this and try again.
            </p>
          ) : !file ? (
            <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
              <Loader2 className="size-4 animate-spin" aria-hidden /> Opening your resume…
            </p>
          ) : file.doc ? (
            <div className="flex flex-col items-center gap-6 p-6" data-testid="resume-pages">
              {Array.from({ length: file.doc.numPages }, (_, i) => (
                <PageSheet key={i} doc={file.doc!} number={i + 1} scale={scale} />
              ))}
            </div>
          ) : (
            <div className="flex max-w-sm flex-col items-center gap-4 text-center">
              <span aria-hidden className="bg-card grid h-20 w-16 place-items-center rounded-xl border">
                <FileText className="size-7" />
              </span>
              <p className="font-display text-2xl tracking-[-0.01em]">A Word file cannot be shown here.</p>
              <p className="text-muted-foreground">Download it to open it, or upload a PDF to read it in place.</p>
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
