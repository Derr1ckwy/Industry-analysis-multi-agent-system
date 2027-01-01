from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO

from pypdf import PdfReader

from app.core.config import Settings
from app.core.errors import SourceValidationError

ALLOWED_CONTENT_TYPES = {
    ".pdf": {"application/pdf", "application/octet-stream"},
    ".txt": {"text/plain", "application/octet-stream"},
}


@dataclass(frozen=True)
class ParsedChunk:
    ordinal: int
    content: str
    page_no: int | None


@dataclass(frozen=True)
class IngestedDocument:
    relative_path: str
    content_hash: str
    size_bytes: int
    mime_type: str
    original_filename: str
    chunks: list[ParsedChunk]


class DocumentIngestionService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.upload_root = settings.storage_dir / "uploads"

    def ingest(
        self,
        *,
        task_id: str,
        source_id: str,
        filename: str,
        content_type: str | None,
        stream: BinaryIO,
    ) -> IngestedDocument:
        original_filename = self._clean_filename(filename)
        extension = Path(original_filename).suffix.lower()
        mime_type = (content_type or "application/octet-stream").split(";", 1)[0].strip().lower()
        self._validate_file_type(extension, mime_type)

        task_dir = self.upload_root / task_id
        task_dir.mkdir(parents=True, exist_ok=True)
        temporary_path = task_dir / f".{source_id}.uploading"
        final_path = task_dir / f"{source_id}{extension}"

        digest = sha256()
        size_bytes = 0
        try:
            stream.seek(0)
            with temporary_path.open("wb") as output:
                while data := stream.read(1024 * 1024):
                    size_bytes += len(data)
                    if size_bytes > self.settings.max_upload_bytes:
                        raise SourceValidationError(
                            "file_too_large",
                            "Uploaded file exceeds the configured size limit",
                            status_code=413,
                        )
                    digest.update(data)
                    output.write(data)

            if size_bytes == 0:
                raise SourceValidationError("empty_file", "Uploaded file is empty")

            chunks = self._parse(temporary_path, extension)
            if not chunks:
                raise SourceValidationError(
                    "empty_document", "No readable text was found in the uploaded file"
                )
            temporary_path.replace(final_path)
        except Exception:
            temporary_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            raise

        relative_path = final_path.relative_to(self.settings.storage_dir).as_posix()
        return IngestedDocument(
            relative_path=relative_path,
            content_hash=digest.hexdigest(),
            size_bytes=size_bytes,
            mime_type=mime_type,
            original_filename=original_filename,
            chunks=chunks,
        )

    def delete(self, relative_path: str) -> None:
        candidate = (self.settings.storage_dir / relative_path).resolve()
        upload_root = self.upload_root.resolve()
        if candidate.is_relative_to(upload_root):
            candidate.unlink(missing_ok=True)

    def split_text(self, text: str) -> list[ParsedChunk]:
        return self._split_text(text, page_no=None, starting_ordinal=0)

    @staticmethod
    def _clean_filename(filename: str) -> str:
        cleaned = Path(filename or "upload").name.strip()[:255]
        if not cleaned or cleaned in {".", ".."}:
            raise SourceValidationError("invalid_filename", "Uploaded filename is invalid")
        return cleaned

    @staticmethod
    def _validate_file_type(extension: str, mime_type: str) -> None:
        allowed_mimes = ALLOWED_CONTENT_TYPES.get(extension)
        if allowed_mimes is None:
            raise SourceValidationError(
                "unsupported_file_type",
                "Only PDF and TXT files are supported",
                status_code=415,
            )
        if mime_type not in allowed_mimes:
            raise SourceValidationError(
                "unsupported_media_type",
                f"Content type '{mime_type}' does not match a supported {extension} file",
                status_code=415,
            )

    def _parse(self, path: Path, extension: str) -> list[ParsedChunk]:
        if extension == ".txt":
            return self._parse_text(path)
        return self._parse_pdf(path)

    def _parse_text(self, path: Path) -> list[ParsedChunk]:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SourceValidationError(
                "invalid_text_encoding", "TXT files must use UTF-8 encoding"
            ) from exc
        if "\x00" in text:
            raise SourceValidationError("invalid_text_file", "TXT file contains binary data")
        return self._split_text(text, page_no=None, starting_ordinal=0)

    def _parse_pdf(self, path: Path) -> list[ParsedChunk]:
        try:
            reader = PdfReader(str(path))
            if reader.is_encrypted and reader.decrypt("") == 0:
                raise SourceValidationError(
                    "encrypted_pdf", "Password-protected PDF files are not supported"
                )
            chunks: list[ParsedChunk] = []
            for page_number, page in enumerate(reader.pages, start=1):
                page_text = page.extract_text() or ""
                chunks.extend(
                    self._split_text(
                        page_text,
                        page_no=page_number,
                        starting_ordinal=len(chunks),
                    )
                )
            return chunks
        except SourceValidationError:
            raise
        except Exception as exc:
            raise SourceValidationError("invalid_pdf", "PDF file could not be parsed") from exc

    def _split_text(
        self,
        text: str,
        *,
        page_no: int | None,
        starting_ordinal: int,
    ) -> list[ParsedChunk]:
        normalized = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n"))
        normalized = normalized.strip()
        if not normalized:
            return []

        size = self.settings.text_chunk_size
        overlap = self.settings.text_chunk_overlap
        chunks: list[ParsedChunk] = []
        start = 0
        ordinal = starting_ordinal

        while start < len(normalized):
            end = min(start + size, len(normalized))
            if end < len(normalized):
                boundary = max(
                    normalized.rfind("\n", start + size // 2, end),
                    normalized.rfind("。", start + size // 2, end),
                    normalized.rfind(" ", start + size // 2, end),
                )
                if boundary > start:
                    end = boundary + 1

            content = normalized[start:end].strip()
            if content:
                chunks.append(
                    ParsedChunk(ordinal=ordinal, content=content, page_no=page_no)
                )
                ordinal += 1
            if end >= len(normalized):
                break
            start = max(end - overlap, start + 1)

        return chunks
