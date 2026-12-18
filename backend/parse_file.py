"""Run in a short-lived Linux process without service credentials."""
import csv
import io
import json
import resource
import sys
import unicodedata
import zipfile


def sections(kind, data):
    stream = io.BytesIO(data)
    if kind == "txt":
        for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            yield {"line": i}, line
    elif kind == "csv":
        reader = csv.reader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""), strict=True)
        for i, row in enumerate(reader, 1):
            yield {"row": i}, " | ".join(row)
    elif kind == "pdf":
        from pypdf import PdfReader
        pdf = PdfReader(stream)
        if pdf.is_encrypted or len(pdf.pages) > 500:
            raise ValueError()
        for i, page in enumerate(pdf.pages, 1):
            yield {"page": i}, page.extract_text()
    else:
        with zipfile.ZipFile(stream) as z:
            if len(z.filelist) > 3000 or sum(f.file_size for f in z.filelist) > 50_000_000:
                raise ValueError()
            if any("vbaproject" in name.lower() for name in z.namelist()):
                raise ValueError()
        stream.seek(0)
        if kind == "docx":
            from docx import Document
            doc = Document(stream)
            for i, p in enumerate(doc.paragraphs, 1):
                yield {"paragraph": i}, p.text
            for i, table in enumerate(doc.tables, 1):
                for j, row in enumerate(table.rows, 1):
                    yield {"table": i, "row": j}, " | ".join(c.text for c in row.cells)
        elif kind == "xlsx":
            from openpyxl import load_workbook
            book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            for sheet in book:
                for i, row in enumerate(sheet.values, 1):
                    yield {"sheet": sheet.title, "row": i}, " | ".join(
                        str(v) if v is not None else "" for v in row)
            book.close()


def extract(kind, data):
    chunks = []
    total = 0
    for locator, value in sections(kind, data):
        value = unicodedata.normalize("NFC", value).strip()
        if not value.strip(" |"):
            continue
        total += len(value)
        if total > 5_000_000 or "\x00" in value:
            raise ValueError()
        for start in range(0, len(value), 1080):
            if len(chunks) >= 20000:
                raise ValueError()
            chunks.append([dict(locator, offset=start), value[start:start+1200]])
            if start+1200 >= len(value):
                break
    if not chunks:
        raise ValueError()
    return chunks


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (15, 16))
    json.dump(extract(sys.argv[1], sys.stdin.buffer.read()), sys.stdout)
