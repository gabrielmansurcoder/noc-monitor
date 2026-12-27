"""Teste de Conectividade em HTML e PDF.

Todo texto vindo do config é escapado. Varredura parcial/cancelada é
declarada no topo do relatório, nunca disfarçada de auditoria completa.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Mapping, Optional, Sequence

from .models import (
    Host,
    HostStatus,
    format_datetime,
    format_latency,
    summarize,
)
from .scanner import ScanResult

_SEVERITY = {HostStatus.OFFLINE: 0, HostStatus.UNKNOWN: 1}
_REPORT_NAME_RE = re.compile(
    r"^(Teste_de_Conectividade|Relatorio_NOC)_\d{4}_\d{2}_\d{2}_\d{6}(_\d+)?\.pdf$"
)


def report_filename(now: Optional[datetime] = None) -> str:
    now = now or datetime.now()
    return now.strftime("Teste_de_Conectividade_%Y_%m_%d_%H%M%S.pdf")


def unique_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    counter = 2
    while True:
        candidate = directory / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def cleanup_old_reports(
    directory: Path, retention_days: int, now: Optional[datetime] = None
) -> int:
    """Apaga só PDFs de relatório antigos, e só se a retenção estiver ativa."""
    if retention_days <= 0 or not directory.is_dir():
        return 0
    cutoff = (now or datetime.now()) - timedelta(days=retention_days)
    removed = 0
    for path in list(directory.glob("Teste_de_Conectividade_*.pdf")) + list(directory.glob("Relatorio_NOC_*.pdf")):
        if not _REPORT_NAME_RE.match(path.name):
            continue
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime)
            if modified < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def _pct(value: Optional[float]) -> str:
    return "—" if value is None else f"{value:.1f}%"


def _host_rows(hosts: Sequence[Host], now: datetime, *, incident: bool) -> str:
    rows = []
    for host in hosts:
        cells = [
            html.escape(host.status.label),
            html.escape(host.name),
            html.escape(host.category),
        ]
        if incident:
            cells += [html.escape(format_datetime(host.last_checked))]
        else:
            cells += [
                html.escape(format_latency(host.latency_ms)),
                html.escape(format_datetime(host.last_checked)),
            ]
        rows.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
    return "\n".join(rows)


def build_report_html(
    hosts: Iterable[Host],
    *,
    result: Optional[ScanResult] = None,
    generated_at: Optional[datetime] = None,
    category_weights: Optional[Mapping[str, float]] = None,
    warnings: Sequence[str] = (),
) -> str:
    hosts = list(hosts)
    now = generated_at or datetime.now()
    metrics = summarize(hosts, category_weights)

    incidents = sorted(
        [h for h in hosts if h.status is HostStatus.OFFLINE],
        key=lambda h: (_SEVERITY[h.status], h.category.casefold(), h.name.casefold()),
    )
    unknown = [h for h in hosts if h.status is HostStatus.UNKNOWN]
    healthy = sorted(
        [h for h in hosts if h.is_online],
        key=lambda h: (h.category.casefold(), h.name.casefold()),
    )

    if result is None:
        completeness = (
            "Relatório gerado a partir do estado atual da tela, sem uma "
            "varredura recém-concluída associada."
        )
        banner_class = "warn"
    elif result.is_complete:
        completeness = (
            f"Varredura completa: {result.completed}/{result.total} hosts "
            f"verificados em {result.duration_seconds:.0f}s "
            f"({format_datetime(result.started_at)} → "
            f"{format_datetime(result.finished_at)})."
        )
        banner_class = "ok"
    else:
        completeness = (
            f"ATENÇÃO — varredura parcial/cancelada: apenas "
            f"{result.completed}/{result.total} hosts foram verificados. "
            "Os números abaixo NÃO representam a rede inteira."
        )
        banner_class = "alert"

    categories = sorted({h.category for h in hosts}, key=str.casefold)
    category_rows = []
    for category in categories:
        group = [h for h in hosts if h.category == category]
        group_metrics = summarize(group, category_weights)
        category_rows.append(
            "<tr>"
            f"<td>{html.escape(category)}</td>"
            f"<td>{group_metrics.total}</td>"
            f"<td>{group_metrics.online}</td>"
            f"<td>{group_metrics.offline}</td>"
            f"<td>{group_metrics.unknown}</td>"
            f"<td>{_pct(group_metrics.availability_pct)}</td>"
            "</tr>"
        )

    warnings_html = ""
    if warnings:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
        warnings_html = (
            "<h2 class='warn-title'>Avisos de configuração</h2>"
            f"<ul>{items}</ul>"
        )

    incidents_html = (
        "<table><tr><th>Status</th><th>Dispositivo</th><th>Categoria</th>"
        "<th>Última verificação</th></tr>"
        + _host_rows(incidents, now, incident=True)
        + "</table>"
        if incidents
        else "<p class='ok-text'><b>Nenhum dispositivo offline.</b></p>"
    )
    unknown_html = (
        "<h2>Não verificados</h2><table><tr><th>Status</th><th>Dispositivo</th>"
        "<th>Categoria</th><th>Tempo de resposta</th><th>Última verificação</th></tr>"
        + _host_rows(unknown, now, incident=False)
        + "</table>"
        if unknown
        else ""
    )
    healthy_html = (
        "<table><tr><th>Status</th><th>Dispositivo</th><th>Categoria</th>"
        "<th>Latência</th><th>Última verificação</th></tr>"
        + _host_rows(healthy, now, incident=False)
        + "</table>"
        if healthy
        else "<p>Nenhum dispositivo online no momento do relatório.</p>"
    )

    return f"""<html><head><meta charset="utf-8"><style>
        body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #1e293b;
               font-size: 11pt; line-height: 1.4; }}
        h1 {{ font-size: 20pt; margin-bottom: 4pt;
              border-bottom: 2px solid #2563eb; padding-bottom: 5px; }}
        h2 {{ font-size: 14pt; margin-top: 18pt; }}
        h2.offline {{ color: #dc2626; }} h2.online {{ color: #059669; }}
        h2.warn-title {{ color: #d97706; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
        th, td {{ font-size: 9.5pt; padding: 5pt; border: 1px solid #e2e8f0;
                  text-align: left; }}
        th {{ background-color: #f1f5f9; }}
        .banner {{ padding: 10pt; border-radius: 6px; margin: 12pt 0; }}
        .banner.ok {{ background-color: #ecfdf5; border: 1px solid #10b981; }}
        .banner.warn {{ background-color: #fffbeb; border: 1px solid #f59e0b; }}
        .banner.alert {{ background-color: #fef2f2; border: 1px solid #ef4444; }}
        .kpi {{ border: 1px solid #e2e8f0; padding: 10pt; text-align: center;
                background-color: #f8fafc; }}
        .kpi b {{ font-size: 16pt; }}
        .ok-text {{ color: #059669; }}
    </style></head><body>
    <h1>Teste de Conectividade</h1>
    <p><b>Gerado em:</b> {html.escape(format_datetime(now))}</p>
    <div class="banner {banner_class}">{html.escape(completeness)}</div>
    <table><tr>
        <td class="kpi">Disponibilidade (verificados)<br>
            <b>{_pct(metrics.availability_pct)}</b><br>
            {metrics.online} online de {metrics.checked} verificados
            ({metrics.total} cadastrados)</td>
        <td class="kpi">Online / Offline / Não verificados<br>
            <b>{metrics.online} / {metrics.offline} / {metrics.unknown}</b></td>
        <td class="kpi">Tempo de resposta médio / maior tempo<br>
            <b>{html.escape(format_latency(metrics.latency_avg_ms))} /
            {html.escape(format_latency(metrics.latency_max_ms))}</b></td>
    </tr></table>
    {warnings_html}
    <h2>Resumo por categoria</h2>
    <table><tr><th>Categoria</th><th>Total</th><th>Online</th>
    <th>Offline</th><th>Não verificados</th><th>Disponibilidade</th></tr>
    {''.join(category_rows)}</table>
    <h2 class="offline">Offline ({len(incidents)})</h2>
    {incidents_html}
    {unknown_html}
    <h2 class="online">Online ({len(healthy)})</h2>
    {healthy_html}
    </body></html>"""



def _completeness(result: Optional[ScanResult]) -> tuple[str, str]:
    """Texto e severidade (ok/warn/alert) da completude da varredura."""
    if result is None:
        return (
            "Relatório gerado a partir do estado atual da tela, sem uma "
            "varredura recém-concluída associada.",
            "warn",
        )
    if result.is_complete:
        return (
            f"Varredura completa: {result.completed}/{result.total} hosts "
            f"verificados em {result.duration_seconds:.0f}s "
            f"({format_datetime(result.started_at)} a "
            f"{format_datetime(result.finished_at)}).",
            "ok",
        )
    return (
        f"ATENÇÃO — varredura parcial/cancelada: apenas "
        f"{result.completed}/{result.total} hosts foram verificados. "
        "Os números abaixo NÃO representam a rede inteira.",
        "alert",
    )


def build_pdf(
    path: Path,
    hosts: Iterable[Host],
    *,
    result: Optional[ScanResult] = None,
    generated_at: Optional[datetime] = None,
    category_weights: Optional[Mapping[str, float]] = None,
    warnings: Sequence[str] = (),
) -> Path:
    """Gera o PDF com ReportLab (sem depender do subsistema de impressão
    do Qt, que era a fonte do erro de geração). Devolve o caminho criado.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    hosts = list(hosts)
    now = generated_at or datetime.now()
    metrics = summarize(hosts, category_weights)
    completeness, severity = _completeness(result)

    incidents = sorted(
        [h for h in hosts if h.status is HostStatus.OFFLINE],
        key=lambda h: (_SEVERITY[h.status], h.category.casefold(), h.name.casefold()),
    )
    unknown = [h for h in hosts if h.status is HostStatus.UNKNOWN]
    healthy = sorted(
        [h for h in hosts if h.is_online],
        key=lambda h: (h.category.casefold(), h.name.casefold()),
    )

    ink = colors.HexColor("#1e293b")
    muted = colors.HexColor("#64748b")
    line = colors.HexColor("#e2e8f0")
    header_bg = colors.HexColor("#f1f5f9")
    banner_bg = {
        "ok": colors.HexColor("#ecfdf5"),
        "warn": colors.HexColor("#fffbeb"),
        "alert": colors.HexColor("#fef2f2"),
    }[severity]
    banner_line = {
        "ok": colors.HexColor("#10b981"),
        "warn": colors.HexColor("#f59e0b"),
        "alert": colors.HexColor("#ef4444"),
    }[severity]
    status_color = {
        HostStatus.ONLINE: "#059669",
        HostStatus.OFFLINE: "#dc2626",
        HostStatus.UNKNOWN: "#64748b",
    }

    title_style = ParagraphStyle(
        "title", fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=ink
    )
    h2_style = ParagraphStyle(
        "h2", fontName="Helvetica-Bold", fontSize=13, leading=16,
        textColor=ink, spaceBefore=14, spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "body", fontName="Helvetica", fontSize=10, leading=13, textColor=ink
    )
    cell_style = ParagraphStyle(
        "cell", fontName="Helvetica", fontSize=8, leading=10, textColor=ink
    )
    header_style = ParagraphStyle(
        "header", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=ink
    )
    kpi_style = ParagraphStyle(
        "kpi", fontName="Helvetica", fontSize=9, leading=13,
        textColor=ink, alignment=1,
    )

    def p(text: object, style=cell_style) -> Paragraph:
        return Paragraph(html.escape(str(text)), style)

    def status_p(host: Host) -> Paragraph:
        return Paragraph(
            f'<font color="{status_color[host.status]}"><b>'
            f"{html.escape(host.status.label)}</b></font>",
            cell_style,
        )

    def styled_table(data: list, widths: list[float]) -> Table:
        table = Table(data, colWidths=widths, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), header_bg),
                    ("GRID", (0, 0), (-1, -1), 0.5, line),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                     [colors.white, colors.HexColor("#f8fafc")]),
                ]
            )
        )
        return table

    story: list = [
        Paragraph("Teste de Conectividade", title_style),
        Spacer(1, 4),
        Paragraph(
            f"<b>Gerado em:</b> {html.escape(format_datetime(now))}", body_style
        ),
        Spacer(1, 8),
    ]

    banner = Table([[p(completeness, body_style)]], colWidths=[523])
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), banner_bg),
                ("BOX", (0, 0), (-1, -1), 1, banner_line),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story += [banner, Spacer(1, 10)]

    kpi_data = [[
        Paragraph(
            "Disponibilidade (verificados)<br/>"
            f"<b><font size=15>{_pct(metrics.availability_pct)}</font></b><br/>"
            f"{metrics.online} online de {metrics.checked} verificados "
            f"({metrics.total} cadastrados)",
            kpi_style,
        ),
        Paragraph(
            "Online / Offline / Não verificados<br/>"
            f"<b><font size=15>{metrics.online} / {metrics.offline} / "
            f"{metrics.unknown}</font></b>",
            kpi_style,
        ),
        Paragraph(
            "Tempo de resposta médio / maior tempo<br/>"
            f"<b><font size=13>{html.escape(format_latency(metrics.latency_avg_ms))} / "
            f"{html.escape(format_latency(metrics.latency_max_ms))}</font></b>",
            kpi_style,
        ),
    ]]
    kpi_table = Table(kpi_data, colWidths=[174, 174, 175])
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
                ("GRID", (0, 0), (-1, -1), 0.5, line),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(kpi_table)

    if warnings:
        story.append(Paragraph("Avisos de configuração", h2_style))
        for warning in warnings:
            story.append(Paragraph(f"• {html.escape(warning)}", body_style))

    categories = sorted({h.category for h in hosts}, key=str.casefold)
    category_data = [[
        p("Categoria", header_style), p("Total", header_style),
        p("Online", header_style), p("Offline", header_style),
        p("Não verificados", header_style),
        p("Disponibilidade", header_style),
    ]]
    for category in categories:
        group_metrics = summarize(
            [h for h in hosts if h.category == category], category_weights
        )
        category_data.append([
            p(category), p(group_metrics.total), p(group_metrics.online),
            p(group_metrics.offline),
            p(group_metrics.unknown), p(_pct(group_metrics.availability_pct)),
        ])
    story.append(Paragraph("Resumo por categoria", h2_style))
    story.append(styled_table(category_data, [205, 45, 55, 55, 80, 83]))

    story.append(Paragraph(f"Offline ({len(incidents)})", h2_style))
    if incidents:
        incident_data = [[
            p("Status", header_style), p("Dispositivo", header_style),
            p("Categoria", header_style), p("Verificado em", header_style),
        ]]
        for host in incidents:
            incident_data.append([
                status_p(host), p(host.name), p(host.category),
                p(format_datetime(host.last_checked)),
            ])
        story.append(
            styled_table(incident_data, [80, 190, 150, 103])
        )
    else:
        story.append(
            Paragraph(
                "<b>Nenhum dispositivo offline.</b>", body_style
            )
        )

    if unknown:
        story.append(Paragraph(f"Não verificados ({len(unknown)})", h2_style))
        unknown_data = [[
            p("Status", header_style), p("Dispositivo", header_style),
            p("Categoria", header_style), p("Verificado em", header_style),
        ]]
        for host in unknown:
            unknown_data.append([
                status_p(host), p(host.name), p(host.category),
                p(format_datetime(host.last_checked)),
            ])
        story.append(styled_table(unknown_data, [90, 180, 160, 93]))

    story.append(Paragraph(f"Online ({len(healthy)})", h2_style))
    if healthy:
        healthy_data = [[
            p("Status", header_style), p("Dispositivo", header_style),
            p("Categoria", header_style), p("Tempo de resposta", header_style),
            p("Verificado em", header_style),
        ]]
        for host in healthy:
            healthy_data.append([
                status_p(host), p(host.name), p(host.category),
                p(format_latency(host.latency_ms)),
                p(format_datetime(host.last_checked)),
            ])
        story.append(styled_table(healthy_data, [70, 160, 130, 80, 83]))
    else:
        story.append(
            Paragraph("Nenhum dispositivo online no momento.", body_style)
        )

    path.parent.mkdir(parents=True, exist_ok=True)

    def footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(muted)
        canvas.drawString(
            14 * mm, 10 * mm,
            f"NOC Monitor — Teste de Conectividade — "
            f"{now.strftime('%d/%m/%Y %H:%M')}",
        )
        canvas.drawRightString(
            A4[0] - 14 * mm, 10 * mm, f"Página {doc.page}"
        )
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title="Teste de Conectividade — NOC Monitor",
        author="NOC Monitor",
    )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    if not path.is_file() or path.stat().st_size == 0:
        raise OSError(f"O PDF não foi criado em {path}")
    return path
