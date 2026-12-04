"""PDF tools built on PyMuPDF (fitz) and pikepdf. CPU-bound work runs in a worker thread."""
from __future__ import annotations

import asyncio
import logging
import os
import re
from collections import Counter
from typing import Callable

from bot.db.models import PDF_SPLIT_PAGES
from bot.utils.filename import parse_pages, split_ext

log = logging.getLogger(__name__)
Report = Callable[[float, float], None]


def parse_watermark(spec: str) -> tuple[str, float, str]:
    """'My Channel | 30 | center' -> ('My Channel', 0.3, 'center')."""
    parts = [p.strip() for p in spec.split("|")]
    text = parts[0]
    opacity = 0.3
    position = "center"
    for p in parts[1:]:
        m = re.fullmatch(r"(\d{1,3})\s*%?", p)
        if m:
            opacity = max(0.05, min(1.0, int(m.group(1)) / 100))
        elif p.lower() in {"center", "top", "bottom"}:
            position = p.lower()
    return text, opacity, position


def _remove_pages(doc, pages_spec: str | None) -> None:
    pages = parse_pages(pages_spec or "")
    if not pages:
        return
    drop = sorted({p - 1 for p in pages if 0 < p <= doc.page_count}, reverse=True)
    if len(drop) >= doc.page_count:
        raise ValueError("Remove Pages would delete every page of this PDF")
    for idx in drop:
        doc.delete_page(idx)


def _remove_keywords(doc, keywords: str | None) -> None:
    words = [w.strip() for w in (keywords or "").split(",") if w.strip()]
    if not words:
        return
    for page in doc:
        hit = False
        for word in words:
            for rect in page.search_for(word):
                page.add_redact_annot(rect, fill=False)
                hit = True
        if hit:
            page.apply_redactions(images=0, graphics=0)


def _remove_watermark(doc) -> None:
    # 1) watermark / stamp annotations
    for page in doc:
        annot = page.first_annot
        while annot:
            nxt = annot.next
            if annot.type[1] in {"Watermark", "Stamp"}:
                page.delete_annot(annot)
            annot = nxt
    # 2) optional-content layers named like a watermark
    try:
        ocgs = doc.get_ocgs() or {}
        hidden = [xref for xref, info in ocgs.items() if "watermark" in (info.get("name") or "").lower()]
        if hidden:
            doc.set_layer(-1, off=hidden)
    except Exception:  # noqa: BLE001
        log.debug("ocg watermark removal failed", exc_info=True)
    # 3) images repeated on (almost) every page
    if doc.page_count >= 2:
        counts: Counter[int] = Counter()
        for page in doc:
            for xref in {img[0] for img in page.get_images(full=True)}:
                counts[xref] += 1
        repeated = {x for x, c in counts.items() if c >= max(2, int(doc.page_count * 0.8))}
        for page in doc:
            for img in page.get_images(full=True):
                if img[0] in repeated and hasattr(page, "delete_image"):
                    try:
                        page.delete_image(img[0])
                    except Exception:  # noqa: BLE001
                        log.debug("delete_image failed", exc_info=True)
    # 4) text lines that start with "watermark"-style markers
    for page in doc:
        for rect in page.search_for("watermark"):
            page.add_redact_annot(rect, fill=False)
        page.apply_redactions(images=0, graphics=0)


def _add_watermark(doc, spec: str | None) -> None:
    import pymupdf as fitz

    if not spec:
        return
    text, opacity, position = parse_watermark(spec)
    if not text:
        return
    font = fitz.Font("helv")
    for page in doc:
        rect = page.rect
        size = max(12, min(rect.width, rect.height) / 12)
        width = font.text_length(text, fontsize=size)
        if width > rect.width * 0.9:
            size = size * rect.width * 0.9 / width
            width = font.text_length(text, fontsize=size)
        tw = fitz.TextWriter(rect, opacity=opacity, color=(0.5, 0.5, 0.5))
        if position == "top":
            point = fitz.Point((rect.width - width) / 2, size * 1.5)
            tw.append(point, text, font=font, fontsize=size)
            tw.write_text(page)
        elif position == "bottom":
            point = fitz.Point((rect.width - width) / 2, rect.height - size)
            tw.append(point, text, font=font, fontsize=size)
            tw.write_text(page)
        else:
            center = fitz.Point(rect.width / 2, rect.height / 2)
            point = fitz.Point(center.x - width / 2, center.y + size / 3)
            tw.append(point, text, font=font, fontsize=size)
            tw.write_text(page, morph=(center, fitz.Matrix(-45)))


def _strip_metadata(doc) -> None:
    doc.set_metadata({})
    try:
        doc.del_xml_metadata()
    except Exception:  # noqa: BLE001
        pass


def _compress_images(doc) -> None:
    if hasattr(doc, "rewrite_images"):
        try:
            doc.rewrite_images(dpi_threshold=150, dpi_target=110, quality=70)
        except Exception:  # noqa: BLE001
            log.debug("rewrite_images failed", exc_info=True)


def _pikepdf_optimize(path: str, strip: bool) -> None:
    import pikepdf

    tmp = path + ".opt.pdf"
    with pikepdf.open(path) as pdf:
        if strip:
            try:
                with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
                    for key in list(meta.keys()):
                        del meta[key]
            except Exception:  # noqa: BLE001
                pass
            if "/Info" in pdf.trailer:
                del pdf.trailer["/Info"]
        pdf.remove_unreferenced_resources()
        pdf.save(tmp, compress_streams=True, recompress_flate=True,
                 object_stream_mode=pikepdf.ObjectStreamMode.generate)
    if os.path.getsize(tmp) < os.path.getsize(path) or strip:
        os.replace(tmp, path)
    else:
        os.remove(tmp)


def _process_sync(src: str, out_dir: str, name: str, p: dict, report: Report | None) -> list[str]:
    import pymupdf as fitz

    tools = set(p.get("tools") or [])
    steps = 6
    done = 0

    def step() -> None:
        nonlocal done
        done += 1
        if report:
            report(done, steps)

    doc = fitz.open(src)
    if doc.needs_pass:
        raise ValueError("This PDF is password protected")
    _remove_pages(doc, p.get("pages")); step()
    _remove_keywords(doc, p.get("keywords")); step()
    if "rmwm" in tools:
        _remove_watermark(doc)
    step()
    _add_watermark(doc, p.get("watermark")); step()
    if "strip" in tools:
        _strip_metadata(doc)
    if "compress" in tools:
        _compress_images(doc)
    dst = os.path.join(out_dir, name)
    doc.save(dst, garbage=4 if "compress" in tools else 1, deflate=True, clean="compress" in tools)
    doc.close()
    step()
    if "compress" in tools or "strip" in tools:
        _pikepdf_optimize(dst, "strip" in tools)
    outputs = [dst]
    if "split" in tools:
        outputs = _split(dst, out_dir, name)
    step()
    return outputs


def _split(path: str, out_dir: str, name: str, per_part: int = PDF_SPLIT_PAGES) -> list[str]:
    import pymupdf as fitz

    stem, ext = split_ext(name)
    src = fitz.open(path)
    if src.page_count <= per_part:
        src.close()
        return [path]
    outputs = []
    for part, start in enumerate(range(0, src.page_count, per_part), 1):
        out = fitz.open()
        out.insert_pdf(src, from_page=start, to_page=min(start + per_part, src.page_count) - 1)
        dst = os.path.join(out_dir, f"{stem}.part{part}.{ext or 'pdf'}")
        out.save(dst, garbage=3, deflate=True)
        out.close()
        outputs.append(dst)
    src.close()
    os.remove(path)
    return outputs


def _merge_sync(paths: list[str], dst: str) -> str:
    import pymupdf as fitz

    out = fitz.open()
    for path in paths:
        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise ValueError(f"{os.path.basename(path)} is password protected")
            out.insert_pdf(doc)
    out.save(dst, garbage=3, deflate=True)
    out.close()
    return dst


def needs_processing(p: dict) -> bool:
    return bool(p.get("enabled")) and bool(
        set(p.get("tools") or []) - {"merge"} or p.get("pages") or p.get("keywords") or p.get("watermark")
    )


async def process_pdf(src: str, out_dir: str, name: str, p: dict, report: Report | None) -> list[str]:
    return await asyncio.to_thread(_process_sync, src, out_dir, name, p, report)


async def merge_pdfs(paths: list[str], dst: str) -> str:
    return await asyncio.to_thread(_merge_sync, paths, dst)
