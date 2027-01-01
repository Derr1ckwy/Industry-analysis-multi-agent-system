"""Render a DOCX through the installed Word-compatible application and PyMuPDF."""

import argparse
import subprocess
from pathlib import Path

import pymupdf as fitz

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def export_pdf(document: Path, pdf: Path) -> None:
    pdf.unlink(missing_ok=True)
    document_ps = document.relative_to(PROJECT_ROOT).as_posix()
    pdf_ps = pdf.relative_to(PROJECT_ROOT).as_posix()
    command = (
        "$ErrorActionPreference = 'Stop'; "
        f"$docx = (Resolve-Path '{document_ps}').Path; "
        f"$pdf = [IO.Path]::GetFullPath('{pdf_ps}'); "
        "$word = New-Object -ComObject Word.Application; "
        "$word.Visible = $false; "
        "try { "
        "$document = $word.Documents.Open($docx, $false, $true); "
        "$document.ExportAsFixedFormat($pdf, 17) "
        "} finally { "
        "try { $document.Close($false) } catch {}; "
        "try { $word.Quit() } catch {} "
        "}"
    )
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            command,
        ],
        check=False,
        timeout=120,
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode and not pdf.exists():
        raise subprocess.CalledProcessError(
            result.returncode,
            result.args,
            output=result.stdout,
            stderr=result.stderr,
        )


def render_pages(pdf: Path, output_dir: Path) -> list[Path]:
    pages = []
    with fitz.open(pdf) as document:
        for index, page in enumerate(document, start=1):
            target = output_dir / f"page-{index:02d}.png"
            page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).save(target)
            pages.append(target)
    return pages


def main() -> None:
    parser = argparse.ArgumentParser(description="Render DOCX pages for visual export QA")
    parser.add_argument("document", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    document = args.document.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    pdf = output / f"{document.stem}.pdf"
    export_pdf(document, pdf)
    pages = render_pages(pdf, output)
    print(f"PDF: {pdf}")
    print(f"Rendered {len(pages)} pages to {output}")


if __name__ == "__main__":
    main()
