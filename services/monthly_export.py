"""Owner-only commercial exports. Both formats consume the same aggregate snapshot."""
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.platypus import LongTable, PageBreak, SimpleDocTemplate, Spacer, TableStyle

from services.sales_pdf import BLUE, INK, METHODS, para

FORMATS = {"$": '"$"#,##0.00', "%": "0.00%", "p": '0.00" pp"', "n": "#,##0", "u": "#,##0.00"}
TEAL = "#008578"


def clean(value):
    return ILLEGAL_CHARACTERS_RE.sub("", str(value))


def sections(data):
    s, prev, year = (data[k] for k in ("selected", "previous", "annual"))
    metrics = [("sold", "Ventas", "$"), ("sales", "N.º ventas", "n"), ("ticket", "Ticket medio", "$"),
               ("collected", "Cobros", "$"), ("payments", "N.º pagos", "n"), ("quotes", "Cotizaciones", "n"),
               ("converted", "Con venta", "n"), ("conversion_bp", "Conversión", "%")]
    comparisons = []
    for key, name, kind in metrics:
        diff = "p" if key == "conversion_bp" else "%"
        comparisons.append(((name, s[key], prev[key], data["changes"]["previous"][key],
                             year[key], data["changes"]["annual"][key]), "t"+kind*2+diff+kind+diff))
    yield "Resultados", ("Indicador", s["month"], prev["month"], "Var. mes", year["month"], "Var. año"), comparisons
    history = data["history"]
    yield "Evolución", ("Mes", "Ventas", "Cobros", "Cotizaciones", "Con venta", "Conversión"), [
        ((r["month"], r["sold"], r["collected"], r["quotes"], r["converted"], r["conversion_bp"]), "t$$nn%")
        for r in history]
    yield "Metas", ("Mes", "Meta ventas", "Avance ventas", "Meta cobros", "Avance cobros"), [
        ((r["month"], g["sold"], g["sold_bp"], g["collected"], g["collected_bp"]), "t$%$%")
        for r in reversed(history) for g in [r["goals"]]]
    b = data["balances"]
    yield "Cobranza", ("Concepto", "Importe"), [
        ((label, amount), "t$") for label, amount in [
            ("Cobros de ventas del mes", s["collected"] - s["earlier_sales"]),
            ("Cobros de ventas anteriores", s["earlier_sales"]),
            *((label, data["methods"].get(key, 0)) for key, label in METHODS.items()),
            ("Saldo por cobrar", b["balance"]), ("Saldo de ventas del mes", b["new_balance"]),
            ("Saldo vencido", b["overdue"])]]
    yield "Vendedores", ("Registrado por", "Cotiz.", "N.º ventas", "Ventas", "Ticket", "Cobros"), [
        ((r["name"] or "Sin atribuir", r["quotes"], r["sales"], r["sold"], r["ticket"], r["collected"]),
         "tnn$$$") for r in data["sellers"]]
    yield "Productos y servicios", ("Descripción", "Unidades", "Ventas"), [
        ((r["name"], r["quantity100"], r["amount"]), "tu$") for r in data["products"]]


def notes(data):
    return {
        "Resultados": ("Comparables al " + " y ".join(data[k]["through"].strftime("%d/%m/%Y %H:%M")
                         for k in ("previous", "annual")) + ". Sin base se muestra —. Conversión en puntos porcentuales."),
        "Evolución": "Cotizaciones creadas en cada mes con venta al cierre." +
                     (" El último mes es parcial." if data["current"] else ""),
        "Metas": "Avance sobre la meta completa del mes. — indica una meta sin definir.",
        "Cobranza": f'Clientes con atraso: {data["balances"]["overdue_customers"]}. El saldo vencido forma parte del saldo total.',
        "Vendedores": "Cada operación se atribuye a quien la registró. Los cobros pueden corresponder a otras ventas.",
        "Productos y servicios": f'Ventas sin desglose verificable: {data["excluded_sales"]}. Se incluyen en el total de ventas.',
    }


def excel(buf, business, stamp, data):
    book = Workbook()
    book.remove(book.active)
    comments = notes(data)
    for title, headers, rows in sections(data):
        sheet = book.create_sheet(title)
        width = len(headers)
        for i, heading in enumerate((f"NURA   /   {title}   ·   {business}", stamp, comments[title]), 1):
            sheet.merge_cells(start_row=i, start_column=1, end_row=i, end_column=width)
            cell = sheet.cell(i, 1, heading)
            cell.font = Font(name="Calibri", size=14 if i == 1 else 10, bold=i == 1,
                             color="FFFFFF" if i == 1 else INK[1:])
            cell.fill = PatternFill("solid", fgColor=INK[1:] if i == 1 else "EFF6FF")
            cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
            sheet.row_dimensions[i].height = 48 if i == 1 else 32
        for j, label in enumerate(headers, 1):
            cell = sheet.cell(5, j, label)
            cell.fill = PatternFill("solid", fgColor=BLUE[1:])
            cell.font = Font(bold=True, color="FFFFFF")
            sheet.column_dimensions[get_column_letter(j)].width = (65 if width < 4 else 30) if j == 1 else 22
        sheet.row_dimensions[5].height = 21
        for i, (values, kinds) in enumerate(rows, 6):
            for j, (value, kind) in enumerate(zip(values, kinds), 1):
                cell = sheet.cell(i, j)
                if value is None:
                    cell.value = "—"
                elif kind == "t":
                    cell.value = clean(value)
                    cell.data_type = "s"  # Never interpret names or descriptions as formulas.
                    cell.alignment = Alignment(wrap_text=True)
                else:
                    cell.value = value / {"$": 100, "%": 10000, "p": 100, "u": 100}.get(kind, 1)
                    cell.number_format = FORMATS[kind]
                if i % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="EFF6FF")
        if not rows:
            sheet["A6"] = "Sin actividad"
        sheet.freeze_panes = "B6"
        sheet.auto_filter.ref = f"A5:{get_column_letter(width)}{5+len(rows)}"
        sheet.sheet_view.showGridLines = False
        sheet.print_title_rows = "1:5"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToHeight = 0
        sheet.page_setup.fitToWidth = 1
        if title == "Evolución":
            chart = BarChart()
            chart.type = "col"
            chart.title = "Ventas y cobros · MXN"
            chart.add_data(Reference(sheet, min_row=5, max_row=17, min_col=2, max_col=3), titles_from_data=True)
            chart.set_categories(Reference(sheet, min_col=1, min_row=6, max_row=17))
            for series, color in zip(chart.series, (BLUE, TEAL)):
                series.graphicalProperties.solidFill = color[1:]
            chart.width, chart.height = 24, 9
            sheet.add_chart(chart, "A20")
    book.save(buf)


def chart_pdf(history):
    chart = Drawing(528, 128)
    peak = max(1, *(max(r["sold"], r["collected"]) for r in history))
    chart.add(String(0, 113, "Ventas", fillColor=colors.HexColor(BLUE), fontSize=10))
    chart.add(String(55, 113, "Cobros", fillColor=colors.HexColor(TEAL), fontSize=10))
    chart.add(String(525, 113, f"Máximo   ${peak/100:,.2f}", textAnchor="end", fontSize=9))
    for i, row in enumerate(history):
        x = 22 + i * 44
        for offset, key, color in ((-12, "sold", BLUE), (1, "collected", TEAL)):
            chart.add(Rect(x + offset, 20, 11, 82 * row[key] / peak, strokeColor=None,
                           fillColor=colors.HexColor(color)))
        chart.add(String(x, 7, row["month"][2:], textAnchor="middle", fontSize=8))
    return chart


def display(value, kind):
    if value is None:
        return "—"
    if kind in ("n", "t"):
        return clean(value)
    return ("$" if kind == "$" else "") + f"{value/100:,.2f}" + {"%": "%", "p": " pp"}.get(kind, "")


def pdf(buf, business, stamp, data):
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=36, rightMargin=36, topMargin=54,
                            bottomMargin=43, title="Reporte comercial", author=business)

    def frame(canvas, doc):
        canvas.setFillColor(colors.HexColor(INK))
        canvas.setFont("Helvetica-Bold", 10)
        canvas.drawString(42, 757, "NURA    /    REPORTE COMERCIAL")
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(570, 757, stamp)
        canvas.drawString(42, 26, "Uso interno   ·   MXN")
        canvas.drawRightString(570, 26, f"Página {doc.page}")

    parts = [para(business, 14, True)]
    comments = notes(data)
    widths = [[91, 95, 95, 75, 95, 77], [68, 102, 102, 88, 76, 92], [76, 120, 106, 120, 106],
              [350, 178], [138, 50, 60, 96, 88, 96], [300, 106, 122]]
    for (title, headers, rows), sizes in zip(sections(data), widths):
        if title in ("Metas", "Vendedores"):
            parts.append(PageBreak())
        heading = para(title, 12, True, BLUE)
        heading.keepWithNext = True
        note = para(comments[title], 8)
        note.keepWithNext = True
        parts.extend([Spacer(1, 9), heading, note])
        if title == "Evolución":
            parts.append(chart_pdf(data["history"]))
        if not rows:
            parts.append(para("Sin actividad", 9))
            continue
        table = [[para(h, 8, True, "#FFFFFF") for h in headers]]
        for values, kinds in rows:
            cells = []
            for value, kind in zip(values, kinds):
                cell = para(display(value, kind), 8)
                cell.style.alignment = 0 if kind == "t" else 2
                cells.append(cell)
            table.append(cells)
        parts.append(LongTable(table, colWidths=sizes, repeatRows=1, spaceBefore=5, style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(INK)),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#EFF6FF"), colors.white]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ])))
    doc.build(parts, onFirstPage=frame, onLaterPages=frame)


def export_report(data, business, fmt):
    stamp = f'{data["selected"]["through"]:%d/%m/%Y %H:%M}   ·   {data["timezone"]}   ·   MXN'
    buf = BytesIO()
    if fmt == "xlsx":
        excel(buf, clean(business), stamp, data)
        return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    pdf(buf, clean(business), stamp, data)
    return buf.getvalue(), "application/pdf"
