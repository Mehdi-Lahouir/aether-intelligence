import io

from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def samples():
    yield "txt", b"Approved policy"
    yield "csv", b"name,value\npolicy,approved"
    stream = io.BytesIO()
    doc = Document()
    doc.add_paragraph("Approved policy")
    doc.save(stream)
    yield "docx", stream.getvalue()
    stream = io.BytesIO()
    book = Workbook()
    book.active.append(["policy", "approved"])
    book.save(stream)
    yield "xlsx", stream.getvalue()
    writer = PdfWriter()
    page = writer.add_blank_page(220, 100)
    font = DictionaryObject({NameObject(k):NameObject(v) for k,v in
                             [("/Type","/Font"),("/Subtype","/Type1"),("/BaseFont","/Helvetica")]})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"):font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 10 50 Td (Approved policy) Tj ET")
    page[NameObject("/Contents")] = content
    stream = io.BytesIO()
    writer.write(stream)
    yield "pdf", stream.getvalue()
