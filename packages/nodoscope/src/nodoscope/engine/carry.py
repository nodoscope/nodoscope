"""Files that hold a workflow: its own file, and results that carry the workflow that made them.

Each kind of file has its own place for it, where other programs expect a description. docs/spec/workflow.md lists them.
A file that is built in another way than expected is copied as it is. Reading never trusts a file.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import struct
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import closing, suppress
from pathlib import Path
from typing import BinaryIO, NamedTuple
from urllib.parse import quote

from nodoscope.contracts import BadFile, Workflow, read_workflow
from nodoscope.contracts.workflow import plain_workflow

KEYWORD = b"nodoscope"
STANDARD = "https://github.com/nodoscope/nodoscope/blob/main/docs/spec/workflow.md"  # what the text in there follows
LARGEST = 100 * 2**20  # bytes of a workflow, so that a small file can't fill the memory
LARGEST_TEXT = 2**29  # of a file with outlines that carries one

#: How files begin
PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8"
PDF = b"%PDF-"
SQLITE = b"SQLite format 3\0"  # a GeoPackage
ZIP = b"PK\3\4"  # an Excel file is one

#: A file ends too early, or something in it is at an impossible place, or is made in a way that nobody here knows
DAMAGED = (struct.error, ValueError, zipfile.BadZipFile, NotImplementedError, RuntimeError, zlib.error, EOFError)


def copy_with_workflow(source: Path, target: Path, workflow: Workflow) -> None:
    """Copy a result. Most kinds of files have a place for the workflow. The result itself stays as it is."""
    text = json.dumps(plain_workflow(workflow), ensure_ascii=False).encode()
    ending = source.suffix.lower()
    with source.open("rb") as old, target.open("x+b") as new:
        if ending in BEGIN:
            BEGIN[ending](old, new, text)
        shutil.copyfileobj(old, new, 2**20)
        if ending in END:
            with suppress(*DAMAGED):
                END[ending](new, text)
        new.seek(0)
        packed = ending == ".gpkg" and new.read(len(SQLITE)) == SQLITE
    if packed:
        _add_to_geopackage(target, text.decode())


def open_workflow(path: Path, name: str = "") -> Workflow:
    """From a workflow file, a run record, or a result that carries its workflow. `name` is what the user calls it."""
    nothing, content = BadFile(f"{name or path.name} holds no workflow.", _where_else(path)), None
    with path.open("rb") as file:
        start = file.read(100)
        plain = start.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
        if plain == b"{":
            file.seek(0)
            content = file.read(LARGEST_TEXT + 1)
            if len(content) > LARGEST_TEXT:
                raise BadFile(f"{name or path.name} is too large for a workflow.", "Open the workflow file instead.")
        elif start.startswith(SQLITE):
            content = _from_geopackage(path)
        else:
            read = next((read for begin, read in READ.items() if start.startswith(begin)), None)
            read = _from_page if plain == b"<" else read
            with suppress(*DAMAGED):
                content = read(file) if read else None
    if content is None:
        raise nothing
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        return read_workflow(content)  # says what is wrong
    if "features" in data:
        data = data.get("nodoscope")
        if not isinstance(data, dict):
            raise nothing
    return read_workflow(json.dumps(data.get("workflow", data)))


def _where_else(path: Path) -> str:
    for folder in list(path.absolute().parents)[:2]:
        if (folder / "run.json").is_file():
            return f"Open run.json in the folder {folder.name} instead."
    return ""


def _smaller(data: bytes) -> bytes | None:
    """The text that was compressed, but never more than the memory can hold."""
    try:
        return zlib.decompressobj().decompress(data, LARGEST)
    except zlib.error:
        return None


# --- PNG: a text with a keyword ---


def _begin_png(old: BinaryIO, new: BinaryIO, text: bytes) -> None:
    new.write(start := old.read(33))  # signature and header
    if start.startswith(PNG):
        data = KEYWORD + b"\0\1\0\0\0" + zlib.compress(text)
        new.write(struct.pack(">I", len(data)) + b"iTXt" + data + struct.pack(">I", zlib.crc32(b"iTXt" + data)))


def _from_png(file: BinaryIO) -> bytes | None:
    file.seek(len(PNG))
    while len(head := file.read(8)) == 8:
        size, kind = struct.unpack(">I4s", head)
        if kind != b"iTXt" or size > LARGEST:
            file.seek(size + 4, os.SEEK_CUR)
            continue
        keyword, _, rest = file.read(size).partition(b"\0")
        file.seek(4, os.SEEK_CUR)
        parts = rest[2:].split(b"\0", 2)  # language, translated keyword, text
        if keyword == KEYWORD and len(parts) == 3:
            return _smaller(parts[2]) if rest[:1] == b"\1" else parts[2]
    return None


# --- TIFF and JPEG: XMP, a small text about a picture that programs know, so none complains about it ---

XMP = f"""<?xpacket begin="\N{ZERO WIDTH NO-BREAK SPACE}" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:nodoscope="{STANDARD}#">
<nodoscope:workflow>%s</nodoscope:workflow>
</rdf:Description></rdf:RDF></x:xmpmeta>
<?xpacket end="r"?>""".encode()
IN_XMP = re.compile(rb"<nodoscope:workflow>([^<]*)</nodoscope:workflow>")


def _xmp(text: bytes) -> bytes:
    return XMP % html.escape(text.decode(), quote=False).encode()


def _from_xmp(packet: bytes) -> bytes | None:
    found = IN_XMP.search(packet)
    return html.unescape(found[1].decode(errors="replace")).encode() if found else None


JPEG_XMP = b"http://ns.adobe.com/xap/1.0/\0"
MOST_IN_JPEG = 0xFFFF - 2  # bytes in one part


def _begin_jpeg(old: BinaryIO, new: BinaryIO, text: bytes) -> None:
    """After what a camera or a program has written there, if there is room."""
    data, parts = JPEG_XMP + _xmp(text), [*_parts_of_jpeg(old)]
    end, goes_on = old.tell(), old.read(1) == b"\xff"
    old.seek(0)
    new.write(start := old.read(end))
    taken = any(part.startswith(JPEG_XMP) for part in parts)
    if start.startswith(JPEG) and goes_on and not taken and len(data) <= MOST_IN_JPEG:
        new.write(b"\xff\xe1" + struct.pack(">H", len(data) + 2) + data)


def _parts_of_jpeg(file: BinaryIO) -> Iterator[bytes]:
    """What is written before the picture itself: JFIF, EXIF, XMP and so on. Afterwards, the file is at its end."""
    file.seek(0)
    if file.read(2) != JPEG:
        return
    while len(head := file.read(4)) == 4 and head[0] == 0xFF and 0xE0 <= head[1] <= 0xEF:
        yield file.read(max(0, struct.unpack(">H", head[2:])[0] - 2))
    file.seek(-len(head), os.SEEK_CUR)


def _from_jpeg(file: BinaryIO) -> bytes | None:
    return next((_from_xmp(part) for part in _parts_of_jpeg(file) if part.startswith(JPEG_XMP)), None)


class _Page(NamedTuple):
    """The first page of a TIFF file."""

    order: str  # of the bytes of a number
    count: str  # kind of the number that says how many tags there are
    word: str  # kind of the numbers that say where something is
    where: int  # the file says there where the page is
    tags: list[tuple[int, int, int, bytes]]  # number, kind, how many values, and the value itself or its place
    following: bytes  # where the next page is

    @property
    def wide(self) -> int:
        return struct.calcsize(self.word)


#: By the beginning of the file: the order, the kinds of numbers, and where it says where the first page is
TIFFS = {
    b"II*\0": ("<", "H", "I", 4), b"MM\0*": (">", "H", "I", 4),
    b"II+\0": ("<", "Q", "Q", 8), b"MM\0+": (">", "Q", "Q", 8),
}  # fmt: skip
XMP_TAG, BYTES = 700, 1  # numbers in the TIFF standard
MOST_TAGS = 4096
FOR_THE_WEB = b"GDAL_STRUCTURAL_METADATA"  # such a file has everything in a certain order


def _first_page(file: BinaryIO) -> _Page | None:
    file.seek(0)
    if (kind := TIFFS.get(file.read(4))) is None:
        return None
    order, count, word, where = kind
    wide = struct.calcsize(word)
    file.seek(where)
    file.seek(*struct.unpack(order + word, file.read(wide)))
    (tags,) = struct.unpack(order + count, file.read(struct.calcsize(count)))
    if tags > MOST_TAGS:
        return None
    entry = struct.Struct(f"{order}HH{word}{wide}s")
    return _Page(*kind, [entry.unpack(file.read(entry.size)) for _ in range(tags)], file.read(wide))


def _add_to_tiff(file: BinaryIO, text: bytes) -> None:
    """At the end, with a new list of tags for the first page. The pixels stay where they are."""
    page = _first_page(file)
    if page is None or any(number == XMP_TAG for number, *_ in page.tags):  # somebody else has written there
        return
    file.seek(0)
    if FOR_THE_WEB in file.read(100):
        return
    data, end = _xmp(text), file.seek(0, os.SEEK_END)
    data += bytes(-len(data) % 16)
    place = end + -end % 16
    if place + len(data) + 2**20 > 256**page.wide:  # an ordinary TIFF file has at most 4 GB
        return
    tags = sorted([*page.tags, (XMP_TAG, BYTES, len(data), struct.pack(page.order + page.word, place))])
    entry = struct.Struct(f"{page.order}HH{page.word}{page.wide}s")
    file.write(bytes(place - end) + data + struct.pack(page.order + page.count, len(tags)))
    file.write(b"".join(entry.pack(*tag) for tag in tags) + page.following)
    file.seek(page.where)
    file.write(struct.pack(page.order + page.word, place + len(data)))


def _from_tiff(file: BinaryIO) -> bytes | None:
    page = _first_page(file)
    for number, _, size, value in page.tags if page else ():
        if number == XMP_TAG and size <= LARGEST:
            file.seek(*struct.unpack(page.order + page.word, value))
            return _from_xmp(file.read(size))
    return None


# --- web pages: data that no browser shows or runs ---

SCRIPT = b'<script type="application/json" id="nodoscope-workflow">'
SCRIPT_END = b"</script>"


def _add_to_page(file: BinaryIO, text: bytes) -> None:
    start = max(0, file.seek(0, os.SEEK_END) - 2**16)
    file.seek(start)
    end = file.read()
    if (at := end.lower().rfind(b"</body>")) < 0:
        return
    # Nothing in it looks like a tag, and only letters that are the same in all usual encodings.
    data = json.dumps(json.loads(text)).replace("<", "\\u003c").encode()
    file.seek(start + at)
    file.write(SCRIPT + data + SCRIPT_END + b"\n" + end[at:])


def _from_page(file: BinaryIO) -> bytes | None:
    _, found, rest = _last_part(file).rpartition(SCRIPT)
    return rest.partition(SCRIPT_END)[0] if found else None


def _last_part(file: BinaryIO) -> bytes:
    file.seek(max(0, file.seek(0, os.SEEK_END) - LARGEST))
    return file.read()


# --- PDF: an attachment that every program for PDF files can save ---

ATTACHED = b"/Type/EmbeddedFile/Subtype/application#2Fjson/NodoscopeWorkflow 1"
ATTACHMENT = b"(workflow.nodoscope.json)"
MOST_PLACES = 50 * 2**20  # bytes at the end of the file that say where everything is
LONGEST_LIST = 2**16  # bytes


def _add_to_pdf(file: BinaryIO, text: bytes) -> None:
    """With an update at the end, as the standard has it. It keeps all of what is there, also that it is a PDF/A.

    This understands files as typst and matplotlib write them: numbered objects, and a table with their places.
    """
    end = file.seek(0, os.SEEK_END)
    file.seek(max(0, end - 100))
    found = re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$", file.read())
    if not found or end - int(found[1]) > MOST_PLACES:
        return
    file.seek(int(found[1]))
    places, trailer = _places_in_pdf(file.read())
    size, root = re.search(rb"/Size\s+(\d+)", trailer), re.search(rb"/Root\s+(\d+)\s+0\s+R", trailer)
    if not size or not root or re.search(rb"/(Prev|XRefStm|Encrypt)\b", trailer):
        return
    main = _list_in_pdf(file, places, int(root[1]))
    if not main or re.search(rb"/(Names|AF)\b", main):  # it has attachments already
        return
    about = re.search(rb"/Info\s+(\d+)\s+0\s+R", trailer)
    dates = _list_in_pdf(file, places, int(about[1])) if about else b""
    day = re.search(rb"/(?:Mod|Creation)Date\s*(\(D:[0-9]{4,14}[Z0-9'+-]*\))", dates)
    data, attached = zlib.compress(text), int(size[1])
    objects = {
        int(root[1]): b"<<%s/Names<</EmbeddedFiles<</Names[%s %d 0 R]>>>>/AF[%d 0 R]>>"
        % (main, ATTACHMENT, attached + 1, attached + 1),
        attached: b"<<%s/Params<</Size %d%s>>/Filter/FlateDecode/Length %d>>\nstream\n%s\nendstream"
        % (ATTACHED, len(text), b"/ModDate" + day[1] if day else b"", len(data), data),
        attached + 1: b"<</Type/Filespec/F%s/UF%s/Desc(The workflow that made this file)/AFRelationship/Source"
        b"/EF<</F %d 0 R/UF %d 0 R>>>>" % (ATTACHMENT, ATTACHMENT, attached, attached),
    }
    file.seek(0, os.SEEK_END)
    file.write(b"\n")
    table = b"xref\n"
    for number, content in objects.items():
        table += b"%d 1\n%010d 00000 n \n" % (number, file.tell())
        file.write(b"%d 0 obj\n%s\nendobj\n" % (number, content))
    more = b"/Info %s 0 R" % about[1] if about else b""
    if known := re.search(rb"/ID\s*\[\s*(\((?:[^()\\]|\\.)*\)|<[0-9A-Fa-f]*>)", trailer, re.DOTALL):
        more += b"/ID[%s<%s>]" % (known[1], hashlib.sha256(known[1] + text).hexdigest()[:32].encode())
    begin = file.tell()
    file.write(table + b"trailer\n<</Size %d/Root %s 0 R%s/Prev %s>>\n" % (attached + 2, root[1], more, found[1]))
    file.write(b"startxref\n%d\n%%%%EOF\n" % begin)


def _places_in_pdf(text: bytes) -> tuple[dict[int, int], bytes]:
    """Where each object is, and the list behind this table. Both are empty if it is something else."""
    places: dict[int, int] = {}
    begin = at.end() if (at := re.match(rb"xref\s+", text)) else len(text)
    while head := re.compile(rb"(\d+) (\d+)\s*?\n").match(text, begin):
        begin = head.end() + 20 * int(head[2])
        for number, line in enumerate(re.findall(rb"(\d{10}) (\d{5}) ([nf])..", text[head.end() : begin], re.DOTALL)):
            if line[2] == b"n" and not int(line[1]):
                places[int(head[1]) + number] = int(line[0])
    trailer = re.compile(rb"\s*trailer\s*<<(.*)>>\s*startxref", re.DOTALL).match(text, begin)
    return places, trailer[1] if trailer else b""


def _list_in_pdf(file: BinaryIO, places: dict[int, int], number: int) -> bytes:
    if number not in places:
        return b""
    file.seek(places[number])
    found = re.match(rb"\s*%d 0 obj\s*<<(.*?)>>\s*endobj" % number, file.read(LONGEST_LIST), re.DOTALL)
    return found[1].strip() if found else b""


def _from_pdf(file: BinaryIO) -> bytes | None:
    """Only what `_add_to_pdf` has written. Nothing else in the file is looked at."""
    text = _last_part(file)
    if (at := text.rfind(ATTACHED)) < 0:
        return None
    found = re.compile(rb"[^\n]{,200}/Length (\d{1,9})>>\nstream\n").match(text, at)
    return _smaller(text[found.end() : found.end() + int(found[1])]) if found else None


# --- Excel: data of others, which Excel keeps when somebody changes the file and saves it ---

EXCEL_PART = "customXml/item1.xml"  # core_nodes/_excel.py leaves it empty, as the last one in the file
EXCEL_PARTS = re.compile(r"customXml/item\d{1,4}\.xml")
EMPTY = re.compile(rb"(<workflow [^<>]*>)(</workflow>)\s*$")
#: Without the limits, somebody could write a text in which the search never ends
IN_EXCEL = re.compile(
    rb"<(?:\w{1,40}:)?workflow\b[^<>]{0,999}" + re.escape(STANDARD.encode()) + rb"[^<>]{0,999}>([^<]*)</"
)
PACKED = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)  # Excel knows no other ways


def _add_to_excel(file: BinaryIO, text: bytes) -> None:
    with zipfile.ZipFile(file) as parts:  # finds out whether the file is whole. "a" doesn't, and writes behind any file
        last = max(parts.infolist(), key=lambda part: part.header_offset, default=None)
        if last is None or last.filename != EXCEL_PART or last.file_size > LONGEST_LIST:
            return
        old = parts.read(last)
    if not (empty := EMPTY.search(old)):  # it has a workflow already
        return
    with zipfile.ZipFile(file, "a") as parts:
        last = parts.NameToInfo.pop(EXCEL_PART)
        parts.filelist.remove(last)
        parts.start_dir = last.header_offset  # the new one takes its place
        new = zipfile.ZipInfo(EXCEL_PART)
        new.compress_type = zipfile.ZIP_DEFLATED
        parts.writestr(new, old[: empty.end(1)] + html.escape(text.decode(), quote=False).encode() + empty[2])


def _from_excel(file: BinaryIO) -> bytes | None:
    left = LARGEST  # bytes of all parts together
    with zipfile.ZipFile(file) as parts:
        for part in parts.infolist():
            if left > 0 and EXCEL_PARTS.fullmatch(part.filename) and part.compress_type in PACKED:
                with parts.open(part) as content:
                    text = content.read(left)
                if found := IN_EXCEL.search(text):
                    return html.unescape(found[1].decode(errors="replace")).encode()
                left -= len(text) + 1000
    return None


# --- GeoJSON: one more field ---


def _add_to_geojson(file: BinaryIO, text: bytes) -> None:
    """At the end, because some programs look only at the beginning to see what a file is."""
    file.seek(0)
    if not re.match(rb'(?:\xef\xbb\xbf)?\s*\{\s*"type"\s*:\s*"FeatureCollection"', file.read(200)):
        return
    start = max(0, file.seek(0, os.SEEK_END) - 100)
    file.seek(start)
    end = file.read().rstrip()
    if end.endswith(b"}"):
        file.seek(start + len(end) - 1)
        file.truncate()
        file.write(b', "nodoscope": ' + text + b"}\n")


# --- GeoPackage: the tables for descriptions, as the standard wants it ---

EXTENSION = "http://www.geopackage.org/spec120/#extension_metadata"
TABLES = (
    """CREATE TABLE IF NOT EXISTS gpkg_extensions (
        table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL, definition TEXT NOT NULL, scope TEXT NOT NULL,
        CONSTRAINT ge_tce UNIQUE (table_name, column_name, extension_name))""",
    """CREATE TABLE IF NOT EXISTS gpkg_metadata (
        id INTEGER CONSTRAINT m_pk PRIMARY KEY ASC NOT NULL, md_scope TEXT NOT NULL DEFAULT 'dataset',
        md_standard_uri TEXT NOT NULL, mime_type TEXT NOT NULL DEFAULT 'text/xml',
        metadata TEXT NOT NULL DEFAULT '')""",
    """CREATE TABLE IF NOT EXISTS gpkg_metadata_reference (
        reference_scope TEXT NOT NULL, table_name TEXT, column_name TEXT, row_id_value INTEGER,
        timestamp DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), md_file_id INTEGER NOT NULL,
        md_parent_id INTEGER, CONSTRAINT crmr_mfi_fk FOREIGN KEY (md_file_id) REFERENCES gpkg_metadata(id),
        CONSTRAINT crmr_mpi_fk FOREIGN KEY (md_parent_id) REFERENCES gpkg_metadata(id))""",
)
STEPS = 10_000_000  # of SQLite's work, about a second. A stranger's file could keep it busy forever


def _add_to_geopackage(path: Path, text: str) -> None:
    with closing(sqlite3.connect(path, isolation_level=None)) as base:
        try:
            base.execute("PRAGMA journal_mode = MEMORY")  # no file beside it
            base.execute("BEGIN")
            (time,) = base.execute("SELECT max(last_change) FROM gpkg_contents").fetchone()
            for table in TABLES:
                base.execute(table)
            base.executemany(
                "INSERT OR IGNORE INTO gpkg_extensions VALUES (?, NULL, 'gpkg_metadata', ?, 'read-write')",
                [("gpkg_metadata", EXTENSION), ("gpkg_metadata_reference", EXTENSION)],
            )
            added = base.execute(
                "INSERT INTO gpkg_metadata (md_scope, md_standard_uri, mime_type, metadata) "
                "VALUES ('dataset', ?, 'application/json', ?)",
                (STANDARD, text),
            )
            base.execute(
                "INSERT INTO gpkg_metadata_reference (reference_scope, timestamp, md_file_id) "
                "VALUES ('geopackage', ?, ?)",
                (time, added.lastrowid),
            )
            base.execute("COMMIT")
        except sqlite3.DatabaseError:  # another kind of file with this ending. It stays as it is
            pass


def _from_geopackage(path: Path) -> str | None:
    """Without changing the file or writing anything beside it, and without trusting what is in there."""
    place = path.absolute().as_posix()
    place = quote(place if place.startswith("/") else f"/{place}", safe="/:")
    left = STEPS // 1000

    def tired() -> bool:
        nonlocal left
        left -= 1
        return left < 0

    try:
        with closing(sqlite3.connect(f"file://{place}?mode=ro&immutable=1", uri=True)) as base:
            base.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, LARGEST)
            base.set_progress_handler(tired, 1000)
            base.execute("PRAGMA trusted_schema = OFF")
            found = base.execute(
                "SELECT metadata FROM gpkg_metadata WHERE md_standard_uri = ? ORDER BY id DESC LIMIT 1", (STANDARD,)
            ).fetchone()
    except (sqlite3.Error, UnicodeDecodeError):
        return None
    return found[0] if found and isinstance(found[0], str) else None


#: Who writes the workflow into which files: before the copy, or after it
BEGIN = {".png": _begin_png, ".jpg": _begin_jpeg, ".jpeg": _begin_jpeg}
END = {
    ".tif": _add_to_tiff, ".tiff": _add_to_tiff, ".html": _add_to_page, ".htm": _add_to_page, ".pdf": _add_to_pdf,
    ".geojson": _add_to_geojson, ".xlsx": _add_to_excel,
}  # fmt: skip
READ = {PNG: _from_png, JPEG: _from_jpeg, PDF: _from_pdf, ZIP: _from_excel, **dict.fromkeys(TIFFS, _from_tiff)}
