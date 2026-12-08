"""Informe visual adicional generado desde la última simulación en Qt."""

from io import BytesIO
from xml.sax.saxutils import escape

from PySide6.QtCore import QBuffer, QIODevice, QRectF, QSaveFile
from PySide6.QtGui import QColor, QImage, QPainter

from bicentenario.controller.app_controller import _balance_steps
from bicentenario.errors import InvalidStateError
from bicentenario.model.algorithms.mass_balance import mass_balance
from bicentenario.qt_view import palette
from bicentenario.view.color_scale import LEVELS


def _network_image(canvas):
    domain = canvas.DOMAIN
    image = QImage(1680, round(1680 * domain.height() / domain.width()), QImage.Format.Format_RGB32)
    image.fill(QColor(palette.SHEET))
    painter = QPainter(image)
    try:
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        canvas.render_map(painter, QRectF(image.rect()))
    finally:
        painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise InvalidStateError("No se pudo preparar la imagen de la red para el PDF.")
    return BytesIO(bytes(buffer.data())), image.height() / image.width()


def save_pdf(path, *, run, graph, peaks, canvas, frame, selected_pipe=None):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ModuleNotFoundError as exc:
        raise InvalidStateError("Instala las dependencias del proyecto para exportar el PDF.") from exc

    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=letter, title="Informe de simulación - Ciudad Bicentenario",
        leftMargin=42, rightMargin=42, topMargin=38, bottomMargin=40,
    )
    width = document.width - 12
    ink, muted = map(colors.HexColor, (palette.INK, palette.MUTED))
    accent, accent_ink = map(colors.HexColor, (palette.ELECTRIC_BLUE, palette.ACCENT_INK))
    sand, sheet, rule = map(colors.HexColor, (palette.SAND, palette.SHEET, palette.BORDER))
    title = ParagraphStyle("Title", fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=ink)
    heading = ParagraphStyle("Section", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=ink)
    body = ParagraphStyle("Body", fontSize=10, leading=14, textColor=ink)
    meta = ParagraphStyle("Meta", fontSize=9, leading=12, textColor=muted)
    kicker = ParagraphStyle("Kicker", parent=meta, fontName="Helvetica-Bold", textColor=accent_ink)

    scenario = run.scenario
    scenario_label = f"Escenario {scenario.id}"
    if scenario.condition:
        scenario_label += f" · {scenario.condition}"
    params = run.params
    overload_count = sum(peak.overloaded for peak in peaks)
    stats = Table([
        ["Lluvia", "Duración", "Intervalo", "Tuberías con sobrecarga"],
        [f"{scenario.intensity_mm_h:g} mm/h", f"{params.duration_min:g} min",
         f"{params.step_min:g} min", f"{overload_count} de {len(peaks)}"],
    ], colWidths=[width / 4] * 4)
    stats.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), sheet),
        ("LINEABOVE", (0, 0), (-1, 0), 1.4, accent),
        ("FONT", (0, 0), (-1, 0), "Helvetica", 9),
        ("FONT", (0, 1), (-1, 1), "Helvetica-Bold", 12),
        ("TEXTCOLOR", (0, 0), (-1, 0), muted),
        ("TEXTCOLOR", (0, 1), (-1, 1), ink),
        ("TOPPADDING", (0, 0), (-1, 0), 7),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
    ]))

    map_image, aspect = _network_image(canvas)
    legend = Table(
        [[level.range_text.replace("–", "-") for level in LEVELS]],
        colWidths=[width / len(LEVELS)] * len(LEVELS),
    )
    legend.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("FONTSIZE", (0, 0), (-1, 0), 9),
        ("TEXTCOLOR", (0, 0), (-1, 0), muted),
        *[("LINEABOVE", (i, 0), (i, 0), 2, colors.HexColor(level.color)) for i, level in enumerate(LEVELS)],
    ]))

    top = peaks[:10]
    data = [["Tubería", "Demanda (%)", "Uso transp. (%)", "Min. del pico", "Estado"]]
    for peak in top:
        snapshot = run.history.get_at(peak.peak_step)
        pipe = graph.get_pipe(peak.pipe_id)
        use = snapshot.pipes[peak.pipe_id].transported_utilization_pct(pipe.qmax)
        data.append([Paragraph(escape(peak.pipe_id), body), f"{peak.max_utilization_pct:.2f}",
                     f"{use:.2f}", f"{snapshot.time_min:g}", peak.label])
    ranking = Table(data, colWidths=[width * fraction for fraction in (0.14, 0.17, 0.19, 0.18, 0.32)], repeatRows=1)
    ranking.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), sand),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, sheet]),
        ("ALIGN", (1, 0), (3, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TEXTCOLOR", (0, 0), (-1, -1), ink),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
    ]))

    balance = mass_balance(run.history, graph, steps=_balance_steps(len(run.history)))
    story = [
        Paragraph("CIUDAD BICENTENARIO", kicker),
        Paragraph("Informe de simulación", title),
        Paragraph(escape(scenario_label), meta),
        Spacer(1, 10),
        stats,
        Spacer(1, 12),
        Paragraph(f"Utilización transportada en el minuto {frame.time_min:g}", heading),
        Spacer(1, 4),
        Image(map_image, width=width, height=width * aspect),
        legend,
    ]
    if selected_pipe in frame.pipes:
        state = frame.pipes[selected_pipe]
        pipe = graph.get_pipe(selected_pipe)
        use = state.transported_utilization_pct(pipe.qmax)
        story += [
            Spacer(1, 4),
            Paragraph(escape(f"{pipe.id} · Demanda {state.demand_pct:.2f} % · Uso transportado {use:.2f} %"), meta),
        ]
    story += [
        Spacer(1, 11),
        Paragraph(f"{len(top)} mayores picos de demanda", heading),
        Spacer(1, 4),
        ranking,
        Spacer(1, 10),
        Paragraph(escape(balance.summary()), body),
    ]

    def footer(page, doc):
        page.setStrokeColor(rule)
        page.line(48, 34, letter[0] - 48, 34)
        page.setFont("Helvetica", 8)
        page.setFillColor(muted)
        page.drawString(48, 22, "Ciudad Bicentenario · Red de alcantarillado")
        page.drawRightString(letter[0] - 48, 22, f"Página {doc.page}")

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    data = output.getvalue()
    target = QSaveFile(str(path))
    if not target.open(QIODevice.OpenModeFlag.WriteOnly):
        raise InvalidStateError(f"No se pudo guardar el PDF. {target.errorString()}")
    if target.write(data) != len(data) or not target.commit():
        raise InvalidStateError(f"No se pudo guardar el PDF. {target.errorString()}")
