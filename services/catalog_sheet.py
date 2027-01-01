"""Bounded, data-only catalog workbooks. No network or database access."""
import csv
import io
import re
import zipfile
from datetime import datetime, timezone
from decimal import Decimal

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell

LIMIT = 3 * 1024 * 1024
ROWS = 5000
LABELS = dict(id="ID NURA", sku="SKU", barcode="Código de barras", name="Nombre",
              item_type="Tipo", unit_price="Precio", brand="Marca", category="Categoría",
              attributes="Atributos", description="Descripción", observed="Fecha UTC")
LENGTHS = dict(sku=80, barcode=80, name=180, brand=100, category=100, attributes=500, description=2000)
ALIASES = {v.casefold(): k for k, v in LABELS.items()}
ALIASES.update({k:k for k in LABELS})
ALIASES.update({"precio unitario":"unit_price", "precio mxn":"unit_price", "price":"unit_price",
                "producto":"name", "descripcion":"description", "codigo de barras":"barcode",
                "categoria":"category", "código":"sku"})


def matrix(raw, filename):
    if not raw or len(raw) > LIMIT:
        raise ValueError("Sube un archivo de hasta 3 MB con datos.")
    if filename.lower().endswith(".csv"):
        try:
            text = raw.decode("utf-8-sig")
            dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")
            return bounded(csv.reader(io.StringIO(text), dialect, strict=True))
        except (UnicodeError, csv.Error, IndexError) as exc:
            raise ValueError("Revisa el separador y guarda el CSV en UTF-8.") from exc
    if not filename.lower().endswith(".xlsx"):
        raise ValueError("Usa .xlsx o .csv.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > 128 or sum(x.file_size for x in archive.infolist()) > 12*1024**2:
                raise ValueError()
        book = load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
        try:
            if len(book.worksheets) != 1:
                raise ValueError()
            sheet = book.worksheets[0]
            if (sheet.max_row or 0)>ROWS+1 or (sheet.max_column or 0)>40:
                raise ValueError()
            sheet.reset_dimensions()
            return bounded(([cell.value if cell.data_type not in ("f","e") else "\x00"
                             for cell in row] for row in sheet.iter_rows()))
        finally:
            book.close()
    except Exception as exc:
        raise ValueError("Revisa el Excel. Usa una hoja sin fórmulas, hasta 5,000 filas y 40 columnas.") from exc


def bounded(rows):
    result = []
    for i, row in enumerate(rows):
        if i > ROWS or len(row) > 40 or any(len(str(v)) > 2200 or "\x00" in str(v) for v in row):
            raise ValueError("Máximo 5,000 filas y 40 columnas sin fórmulas ni errores.")
        result.append(["" if v is None else str(v).strip() for v in row])
    if not result or not any(result[0]) or any(len(x)>100 for x in result[0]):
        raise ValueError("Revisa los encabezados.")
    return result


def mapping(header, chosen):
    fields = chosen if chosen is not None else [
        ("stock:"+h[6:].strip() if h.casefold().startswith("stock:") else "date:"+h[6:].strip() if h.casefold().startswith("fecha:") else ALIASES.get(h.casefold(),""))
        for h in header]
    if not isinstance(fields,list) or len(fields)!=len(header) or not all(isinstance(x,str) for x in fields):
        raise ValueError("Revisa la correspondencia de columnas.")
    used = set()
    for field in fields:
        if not field:
            continue
        if field not in LABELS and not (field.startswith(("stock:","date:"))
                and field.split(":",1)[1].strip() and field.split(":",1)[1].strip()==field.split(":",1)[1]
                and field.isprintable() and len(field)<=65):
            raise ValueError("Asigna un nombre de sucursal válido.")
        if field.casefold() in used:
            raise ValueError("Cada campo o sucursal debe aparecer una sola vez.")
        used.add(field.casefold())
    return fields


def number(value):
    if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d{1,10})(?:\.\d{1,2})?", value):
        raise ValueError("Usa cantidades positivas o cero con punto decimal.")
    result = Decimal(value.replace(",",""))
    if result >= 10**10:
        raise ValueError("Cantidad fuera de rango.")
    return result.quantize(Decimal("0.01"))


def normalize(data, existing, now):
    changes = {}
    for field, limit in LENGTHS.items():
        value = data.get(field)
        if not value:
            continue
        if len(value)>limit or any(ord(c)<32 and c not in "\n\t\r" for c in value):
            raise ValueError("Revisa " + LABELS[field])
        if field in ("sku","barcode"):
            if not value.isascii() or not value.isprintable():
                raise ValueError("Usa códigos sin acentos.")
            value = value.upper()
        changes[field] = value
    if not changes.get("name") or not data.get("unit_price"):
        raise ValueError("Falta nombre o precio.")
    changes["unit_price"] = number(data["unit_price"].removeprefix("$").strip())
    kind = data.get("item_type","").lower()
    if kind or not existing:
        types = {"":"product","producto":"product","product":"product","servicio":"service","service":"service"}
        if kind not in types:
            raise ValueError("Tipo debe ser producto o servicio.")
        changes["item_type"] = types[kind]
    product = changes.get("item_type",getattr(existing,"item_type",None))=="product"
    amounts = {k[6:]:str(number(v)) for k,v in data.items() if k.startswith("stock:") and v}
    if amounts:
        if not product:
            raise ValueError("Los servicios no llevan existencias.")
        stock = dict(getattr(existing,"stock_snapshot",None) or {})
        for branch, qty in amounts.items():
            try:
                at = datetime.fromisoformat((data.get("date:"+branch) or data.get("observed","")).replace("Z","+00:00"))
                at = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
            except (ValueError, OverflowError):
                raise ValueError("Falta Fecha UTC válida para las existencias.")
            if at>now:
                raise ValueError("La fecha de existencias está en el futuro.")
            old = stock.get(branch)
            if old:
                previous = datetime.fromisoformat(old["at"])
                if previous > at:
                    raise ValueError("Ya hay existencias más recientes en "+branch)
                if previous == at:
                    if Decimal(str(old["qty"])) != Decimal(qty):
                        raise ValueError(f"{branch} ya tiene otra cantidad a esa hora. Verifica la fecha y las existencias.")
                    continue  # Same observation, preserve its original source.
            if any(key.casefold()==branch.casefold() and key!=branch for key in stock):
                raise ValueError("Usa la misma escritura de la sucursal en todas las filas.")
            stock[branch] = dict(qty=qty, at=at.isoformat(), source="file")
        changes["stock_snapshot"] = stock
    elif not product and getattr(existing,"stock_snapshot",None):
        raise ValueError("Revisa el cambio a servicio en la ficha del producto.")
    return changes


def workbook(items, kind):
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Catálogo")
    branches = sorted({b for item in items for b in (item.stock_snapshot or {})})
    if kind != "export":
        branches = ["Centro","Norte"]
    # Each location carries its own date for a lossless round trip.
    columns = {k:v for k,v in LABELS.items() if k!="observed"}
    for branch in branches:
        columns["stock:"+branch] = "Stock:"+branch
        columns["date:"+branch] = "Fecha:"+branch
    from openpyxl.utils import get_column_letter
    sheet.freeze_panes = "A2"
    for pos in range(1,len(columns)+1):
        sheet.column_dimensions[get_column_letter(pos)].width = 26
    sheet.append(list(columns.values()))

    def append(values):
        cells = [WriteOnlyCell(sheet,value=values.get(k)) for k in columns]
        for cell in cells:
            if isinstance(cell.value,str):
                cell.data_type = "s"
                cell.number_format = "@"
        sheet.append(cells)
    if kind=="example":
        append(dict(sku="00125",name="Llanta 205/55 R16",item_type="producto",unit_price=1450,
                    brand="Ejemplo",category="Llantas", **{"stock:Centro":0,"stock:Norte":4,
                    "date:Centro":"2026-01-01T12:00:00Z","date:Norte":"2026-01-01T12:00:00Z"}))
        append(dict(sku="D-01",name="Limpieza dental",item_type="servicio",unit_price=850))
    for item in items:
        values = {key:getattr(item,key) for key in columns if ":" not in key}
        for branch, entry in (item.stock_snapshot or {}).items():
            values["stock:"+branch] = entry["qty"]
            values["date:"+branch] = entry["at"]
        append(values)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()
