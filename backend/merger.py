"""PDF merging, reordering, page-range extraction, rotation, and bookmark creation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz  # PyMuPDF

from .utils import get_pdf_info, parse_page_ranges, unique_output_path


def merge_pdfs(
    items: list[dict[str, Any]],
    output_dir: Path,
    output_name: str = "Kombiniertes_Dokument",
    add_bookmarks: bool = True,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """
    Combine multiple PDFs in the exact user-specified order.

    Each item dict supports:
      - path: str (path to PDF)
      - rotation: int (0, 90, 180, 270)
      - page_range: str (optional, e.g. '1-3, 5' or '' for all)
      - label: str (optional bookmark title)
    """
    if not items:
        raise ValueError("Keine PDF-Dateien zum Zusammenführen ausgewählt.")

    raw_name = (output_name or "").strip()
    stem = Path(raw_name).stem if raw_name.lower().endswith(".pdf") else raw_name
    out_path = unique_output_path(output_dir, stem or "Kombiniertes_Dokument", ".pdf")

    merged = fitz.open()
    toc: list[list[Any]] = []
    total_items = len(items)
    current_out_page = 1  # 1-based for PDF TOC

    try:
        for idx, item in enumerate(items, start=1):
            src_path = Path(item["path"])
            if not src_path.exists():
                raise FileNotFoundError(f"Datei nicht gefunden: {src_path.name}")

            if progress_cb:
                progress_cb(idx, total_items, f"Füge hinzu ({idx}/{total_items}): {src_path.name}")

            rotation = int(item.get("rotation", 0)) % 360
            page_range_str = str(item.get("page_range", "") or "").strip()
            label = str(item.get("label") or src_path.stem)

            with fitz.open(str(src_path)) as src_doc:
                if src_doc.is_encrypted and not src_doc.authenticate(""):
                    raise ValueError(f"'{src_path.name}' ist passwortgeschützt.")
                if len(src_doc) == 0:
                    continue

                selected_indices = parse_page_ranges(page_range_str, len(src_doc))
                if not selected_indices:
                    continue

                if add_bookmarks:
                    toc.append([1, label, current_out_page])

                # Group consecutive runs for fast insert_pdf while preserving arbitrary order
                run_start = selected_indices[0]
                run_prev = selected_indices[0]
                runs: list[tuple[int, int]] = []
                for p_idx in selected_indices[1:]:
                    if p_idx == run_prev + 1:
                        run_prev = p_idx
                    else:
                        runs.append((run_start, run_prev))
                        run_start = p_idx
                        run_prev = p_idx
                runs.append((run_start, run_prev))

                before_len = len(merged)
                for r_from, r_to in runs:
                    merged.insert_pdf(src_doc, from_page=r_from, to_page=r_to, rotate=-1)

                added_count = len(merged) - before_len
                if rotation != 0:
                    for out_i in range(before_len, len(merged)):
                        page = merged[out_i]
                        page.set_rotation((page.rotation + rotation) % 360)

                current_out_page += added_count

        if len(merged) == 0:
            raise ValueError("Es wurden keine Seiten zum Zusammenführen gefunden.")

        if add_bookmarks and toc:
            try:
                merged.set_toc(toc)
            except Exception:
                pass

        merged.save(str(out_path), garbage=3, deflate=True, clean=True, use_objstms=True)
    finally:
        merged.close()

    result = get_pdf_info(out_path, include_thumbnail=True)
    result["source_count"] = total_items
    return result
