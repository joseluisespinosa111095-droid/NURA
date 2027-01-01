"""Bounded media normalization and local, text-only Office previews for the pilot."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tempfile
from threading import BoundedSemaphore
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from fastapi import HTTPException
from imageio_ffmpeg import get_ffmpeg_exe
import olefile
from PIL import Image, ImageOps
import pillow_heif
import xlrd

MB = 1024 * 1024
LIMIT = 16 * MB
TYPES = {
    "image/jpeg": ("image", "jpg"), "image/png": ("image", "png"),
    "video/mp4": ("video", "mp4"), "video/3gpp": ("video", "3gp"),
    "audio/aac": ("audio", "aac"), "audio/ogg": ("audio", "ogg"),
    "audio/mpeg": ("audio", "mp3"), "audio/mp4": ("audio", "m4a"),
    "audio/amr": ("audio", "amr"),
    "application/pdf": ("document", "pdf"),
    "application/msword": ("document", "doc"),
    "application/vnd.ms-excel": ("document", "xls"),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ("document", "docx"),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ("document", "xlsx"),
}
MIMES = {suffix: mime for mime, (_, suffix) in TYPES.items()}
DEMUX = {"mp4":"mov", "mov":"mov", "3gp":"mov", "m4a":"mov", "webm":"matroska",
         "mp3":"mp3", "aac":"aac", "ogg":"ogg", "amr":"amr", "wav":"wav"}
SLOTS = BoundedSemaphore(1)


@dataclass(frozen=True)
class File:
    kind: str
    name: str
    mime: str
    data: bytes
    voice: bool = False


def filename(name, ext):
    stem = re.sub(r"[^\w -]", "_", Path(name or "WhatsApp").stem)[:95].strip()
    return (stem or "WhatsApp") + "." + ext


def size(data, limit=LIMIT):
    if not data or len(data) > limit:
        raise HTTPException(413, "Invalid media size")


def office(data, ext):
    """Never execute macros, follow relationships or send documents to an online viewer."""
    if ext in ("doc", "xls"):
        with olefile.OleFileIO(BytesIO(data)) as doc:
            if any("vba" in part.lower() for path in doc.listdir() for part in path):
                raise ValueError()
            if ext == "doc":
                stream = doc.openstream("WordDocument").read()
                if stream[:2] != b"\xec\xa5":
                    raise ValueError()
                start = int.from_bytes(stream[24:28], "little")
                end = int.from_bytes(stream[28:32], "little")
                part = stream[start:min(end, start + 6400)]
                return part.decode("utf-16le" if part[1::2].count(0) > len(part)//5 else "cp1252",
                                   errors="replace")[:3000]
            if not (doc.exists("Workbook") or doc.exists("Book")):
                raise ValueError()
        book = xlrd.open_workbook(file_contents=data, on_demand=True, ragged_rows=True)
        try:
            sheet = book.sheet_by_index(0)
            return "\n".join(" | ".join(map(str, sheet.row_values(i, 0, 8)))
                             for i in range(min(sheet.nrows, 15)))[:3000]
        finally:
            book.release_resources()
    with ZipFile(BytesIO(data)) as z:
        if (len(z.filelist) > 2000 or sum(i.file_size for i in z.filelist) > 32*MB or
                any("vbaproject" in n.lower() for n in z.namelist())):
            raise ValueError()
        def xml(name):
            if z.getinfo(name).file_size > 6*MB:
                raise ValueError()
            return fromstring(z.read(name))
        xml("[Content_Types].xml")
        if ext == "docx":
            root = xml("word/document.xml")
            return "\n".join("".join(x.text or "" for x in p.iterfind(".//{*}t"))
                             for p in root.iterfind(".//{*}p"))[:3000]
        xml("xl/workbook.xml")
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            strings = ["".join(si.itertext())[:300] for si in xml("xl/sharedStrings.xml")]
        sheet = xml(next(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)))
        lines = []
        for row in sheet.iterfind(".//{*}row"):
            values = []
            for cell in row.findall("{*}c")[:8]:
                value = cell.findtext("{*}v") or ""
                if cell.get("t") == "s" and value.isdigit():
                    value = strings[int(value)]
                if cell.get("t") == "inlineStr":
                    value = "".join(cell.itertext())
                values.append(value[:300])
            lines.append(" | ".join(values))
            if len(lines) == 15:
                break
        return "\n".join(lines)[:3000]


def convert(data, ext, target):
    # Force demuxer, disable network inputs, use a private seekable file for iPhone MOV.
    with tempfile.TemporaryDirectory() as folder:
        src, dst = Path(folder)/"source", Path(folder)/("output." + target)
        src.write_bytes(data)
        args = [get_ffmpeg_exe(), "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                "-threads", "1", "-filter_threads", "1", "-max_alloc", "67108864",
                "-f", DEMUX[ext], "-i", str(src), "-map_metadata", "-1", "-map_chapters", "-1"]
        if target == "mp4":
            args += ["-map", "0:v:0", "-map", "0:a:0?", "-vf",
                     "scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                     "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                     "-threads", "1", "-c:a", "aac", "-movflags", "+faststart"]
        else:
            args += ["-map", "0:a:0", "-vn", "-ac", "1" if target == "ogg" else "2",
                     "-ar", "48000", "-c:a", "libopus" if target == "ogg" else "aac",
                     "-b:a", "32k" if target == "ogg" else "112k"]
        subprocess.run(args + ["-fs", str(LIMIT+MB), str(dst)], timeout=35, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=folder)
        result = dst.read_bytes()
        size(result)
        return result


def normalize(name, data, voice=False, *, expected=None):
    size(data)
    ext = name.rsplit(".", 1)[-1].lower()
    if not SLOTS.acquire(timeout=4):
        raise HTTPException(503, "Media processor busy")
    try:
        if voice or ext in DEMUX:
            kind = "video" if not voice and ext in ("mp4", "mov", "3gp") else "audio"
            target = "mp4" if kind == "video" else "ogg" if voice else "m4a"
            data = convert(data, ext, target)
            ext = target
        elif ext in ("jpg", "jpeg", "png", "heif", "heic", "webp"):
            kind = "image"
            if ext in ("heic", "heif"):
                pillow_heif.register_heif_opener()
            with Image.open(BytesIO(data), formats=["JPEG","PNG","WEBP","HEIF"] if ext in
                            ("heic","heif") else ["JPEG","PNG","WEBP"]) as im:
                if im.width * im.height > 25000000:
                    raise ValueError()
                im.thumbnail((2560, 2560))
                clean = ImageOps.exif_transpose(im)
                out = BytesIO()
                if im.format == "PNG":
                    clean.save(out, "PNG")
                if 0 < out.tell() <= 5*MB:
                    ext = "png"
                else:
                    out = BytesIO()
                    clean.convert("RGB").save(out, "JPEG", quality=85)
                    ext = "jpg"
                data = out.getvalue()
                size(data, 5*MB)
        elif ext in ("doc", "docx", "xls", "xlsx"):
            kind = "document"
            office(data, ext)
        elif ext == "pdf" and data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]:
            kind = "document"
        else:
            raise ValueError()
        if expected and kind != expected:
            raise ValueError()
        return File(kind, filename(name, ext), MIMES[ext], data, voice)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Unsupported or damaged file") from None
    finally:
        SLOTS.release()


def thumbnail(data):
    """Use only the normalized private copy. Limit concurrent decoding on small instances."""
    if not SLOTS.acquire(timeout=4):
        raise HTTPException(503)
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as im:
            im.thumbnail((480, 480))
            out = BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=80)
            return out.getvalue()
    except (OSError, ValueError):
        raise HTTPException(422) from None
    finally:
        SLOTS.release()
