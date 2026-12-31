"""Presentación de resultados: Rich (terminal) y exportadores JSON/CSV/MD/HTML."""

from __future__ import annotations

import csv
import html as html_mod
import io
import json
from typing import Any

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

STATUS_COLORS = {"green": "green", "yellow": "yellow", "red": "red"}


def _status(analysis: dict[str, Any]) -> tuple[str, str]:
    """Devuelve (etiqueta, color) del estado de validez."""
    if analysis.get("valid"):
        return "Válido", "green"
    if analysis.get("possible"):
        return "Posible (no válido)", "yellow"
    return "No válido", "red"


def field_rows(analysis: dict[str, Any]) -> list[tuple[str, str]]:
    """Filas clave/valor comunes a terminal, Markdown y HTML."""
    fmt = analysis.get("formats") or {}
    label, _ = _status(analysis)
    validation_label = analysis.get("validation_label") or analysis.get("validation") or "—"
    carrier = analysis.get("carrier") or "No disponible"
    location = analysis.get("location") or "No disponible"
    tzs = ", ".join(analysis.get("timezones") or []) or "—"
    country = analysis.get("country") or "—"
    region_code = analysis.get("region_code") or analysis.get("country_code_region") or ""
    country_display = f"{country} ({region_code})" if region_code else country
    country_code = analysis.get("country_code")
    return [
        ("Número (E.164)", fmt.get("e164") or analysis.get("input") or "—"),
        ("Estado", f"{label} · {validation_label}"),
        ("Tipo de línea", analysis.get("line_type_label") or "—"),
        ("Operador (metadatos)", carrier),
        ("País", country_display),
        ("Ubicación (geocoder)", location),
        ("Zona horaria", tzs),
        ("Código de país", f"+{country_code}" if country_code else "—"),
        ("Formato internacional", fmt.get("international") or "—"),
        ("Formato nacional", fmt.get("national") or "—"),
        ("RFC 3966", fmt.get("rfc3966") or "—"),
    ]


_ONLINE_LABELS: list[tuple[str, str]] = [
    ("valid", "válido"),
    ("number", "número"),
    ("country", "país"),
    ("location", "ubicación"),
    ("carrier", "operador"),
    ("line_type", "tipo"),
]


def _online_summary_text(summary: dict[str, Any]) -> str:
    parts: list[str] = []
    for key, label in _ONLINE_LABELS:
        value = summary.get(key)
        if value not in (None, "", [], {}):
            parts.append(f"{label}: {value}")
    return " · ".join(parts)


def _safe_md(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def _format_radius(value: Any) -> str:
    try:
        radius = float(value)
    except (TypeError, ValueError):
        return "—"
    return f"{radius:.1f} km"


def _render_map(console: Console, map_data: dict[str, Any]) -> None:
    """Imprime la tabla del mapa aproximado en terminal."""
    if not map_data or not map_data.get("available"):
        return
    lat = map_data.get("latitude")
    lon = map_data.get("longitude")
    table = Table(
        title="Mapa aproximado (zona del número)",
        title_justify="left",
        title_style="bold",
        box=box.SIMPLE,
        header_style="bold cyan",
    )
    table.add_column("Dato", style="bold cyan", no_wrap=True)
    table.add_column("Valor", overflow="fold")
    table.add_row("Coordenadas", f"{lat}, {lon}")
    table.add_row("Zona aproximada", escape(str(map_data.get("label") or "—")))
    table.add_row(
        "Precisión",
        f"{escape(str(map_data.get('precision') or '—'))} · radio ~{_format_radius(map_data.get('radius_km'))}",
    )
    table.add_row("Fuente", escape(str(map_data.get("source") or "—")))
    link_parts: list[str] = []
    osm = str(map_data.get("openstreetmap_url") or "")
    google = str(map_data.get("google_maps_url") or "")
    if osm:
        link_parts.append(f"[link={osm}]Abrir en OpenStreetMap[/link]")
    if google:
        link_parts.append(f"[link={google}]Abrir en Google Maps[/link]")
    if link_parts:
        table.add_row("Mapa", "  ·  ".join(link_parts))
    table.add_row("Aviso", escape(str(map_data.get("note") or "")))
    console.print(table)


# ---------------------------------------------------------------------------
# Terminal (Rich)
# ---------------------------------------------------------------------------


def render_result(console: Console, result: dict[str, Any], show_links: bool = True) -> None:
    """Imprime en terminal el análisis completo de un número."""
    analysis = result.get("analysis") or {}
    raw = result.get("input") or analysis.get("input") or "(vacío)"

    if not analysis.get("parsed"):
        console.print(
            Panel(
                f"[bold red]No se pudo interpretar el número:[/] {escape(str(raw))}\n"
                f"[dim]{escape(str(analysis.get('error') or 'Formato no reconocido'))}[/]\n"
                "[dim]Sugerencia: usa el prefijo internacional (ej. +34...) o indica --region XX.[/]",
                title="[bold red]Entrada no válida[/]",
                border_style="red",
                expand=False,
            )
        )
        return

    fmt = analysis.get("formats") or {}
    status_label, color = _status(analysis)
    e164 = fmt.get("e164") or str(raw)

    subtitle_parts = [
        escape(analysis.get("country") or "País desconocido"),
        escape(analysis.get("line_type_label") or "Tipo desconocido"),
    ]
    if analysis.get("carrier"):
        subtitle_parts.append(escape(str(analysis["carrier"])))
    header = (
        f"[bold cyan]{escape(e164)}[/]   [{color}]● {escape(status_label.upper())}[/]\n"
        f"[white]{' · '.join(subtitle_parts)}[/]"
    )
    console.print(
        Panel(
            header,
            title="[bold]Número analizado[/]",
            border_style=color,
            expand=False,
            padding=(0, 2),
        )
    )

    info = Table(show_header=False, box=box.SIMPLE, padding=(0, 1), expand=False)
    info.add_column("Campo", style="bold cyan", no_wrap=True)
    info.add_column("Valor", overflow="fold")
    for key, value in field_rows(analysis):
        info.add_row(escape(key), escape(str(value)))
    console.print(info)

    _render_map(console, result.get("map") or {})

    variants = result.get("variants") or []
    if variants:
        vt = Table(
            title="Variantes para búsqueda",
            title_justify="left",
            title_style="bold",
            box=box.SIMPLE,
            header_style="bold cyan",
        )
        vt.add_column("Formato", no_wrap=True)
        vt.add_column("Valor", overflow="fold")
        for item in variants:
            vt.add_row(escape(str(item.get("label", ""))), escape(str(item.get("value", ""))))
        console.print(vt)

    links = result.get("links")
    if show_links and links:
        platforms = links.get("platforms") or []
        direct = [item for item in platforms if item.get("kind") == "direct"]
        searches = [item for item in platforms if item.get("kind") != "direct"]

        if direct:
            pt = Table(
                title="Enlaces directos al número (abren la app o el chat)",
                title_justify="left",
                title_style="bold",
                box=box.SIMPLE,
                header_style="bold cyan",
            )
            pt.add_column("Plataforma", no_wrap=True)
            pt.add_column("Enlace directo", overflow="fold")
            for item in direct:
                name = escape(str(item.get("name", "")))
                note = escape(str(item.get("note", "")))
                url = str(item.get("url", ""))
                label = f"[bold]{name}[/]\n[dim]{note}[/]" if note else f"[bold]{name}[/]"
                pt.add_row(label, f"[link={url}]{escape(url)}[/link]")
            console.print(pt)

        if searches:
            st = Table(
                title="Búsquedas en redes sociales vinculadas al número",
                title_justify="left",
                title_style="bold",
                box=box.SIMPLE,
                header_style="bold cyan",
            )
            st.add_column("Red / servicio", no_wrap=True, style="bold")
            st.add_column("Enlace de búsqueda", overflow="fold")
            for item in searches:
                url = str(item.get("url", ""))
                st.add_row(escape(str(item.get("name", ""))), f"[link={url}]{escape(url)}[/link]")
            console.print(st)

        dorks = links.get("dorks") or []
        if dorks:
            dt = Table(
                title="Dorks de búsqueda (búsqueda manual en fuentes públicas)",
                title_justify="left",
                title_style="bold",
                box=box.SIMPLE,
                header_style="bold cyan",
            )
            dt.add_column("Categoría", no_wrap=True)
            dt.add_column("Consulta", overflow="fold")
            dt.add_column("Abrir", no_wrap=True)
            for d in dorks:
                url = str(d.get("google") or (d.get("links") or {}).get("Google", ""))
                dt.add_row(
                    escape(str(d.get("category", ""))),
                    escape(str(d.get("query", ""))),
                    f"[link={url}][cyan]Google[/cyan][/link]",
                )
            console.print(dt)

    online = result.get("online") or []
    if online:
        ot = Table(
            title="Consultas online",
            title_justify="left",
            title_style="bold",
            box=box.SIMPLE,
            header_style="bold cyan",
        )
        ot.add_column("Proveedor", no_wrap=True, style="bold")
        ot.add_column("Estado", no_wrap=True)
        ot.add_column("Resumen", overflow="fold")
        for item in online:
            label = str(item.get("label") or item.get("provider") or "")
            if item.get("ok"):
                summary = _online_summary_text(item.get("summary") or {})
                ot.add_row(escape(label), "[green]OK[/]", escape(summary or "Sin datos"))
            else:
                ot.add_row(
                    escape(label),
                    "[red]Error[/]",
                    f"[red]{escape(str(item.get('error') or 'Error'))}[/]",
                )
        console.print(ot)


# ---------------------------------------------------------------------------
# Exportadores
# ---------------------------------------------------------------------------


def export(report: dict[str, Any], fmt: str) -> str:
    exporters = {
        "json": export_json,
        "csv": export_csv,
        "md": export_markdown,
        "html": export_html,
    }
    try:
        return exporters[fmt](report)
    except KeyError as exc:
        raise ValueError(f"Formato no soportado: {fmt}") from exc


def export_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, default=str)


CSV_FIELDS = [
    "input",
    "parsed",
    "valid",
    "possible",
    "validation",
    "e164",
    "international",
    "national",
    "rfc3966",
    "country_code",
    "national_number",
    "region_code",
    "country",
    "location",
    "carrier",
    "timezones",
    "line_type",
    "line_type_label",
    "map_available",
    "map_lat",
    "map_lon",
    "map_radius_km",
    "map_precision",
    "map_source",
    "map_openstreetmap_url",
    "online_ok",
    "online_resumen",
]


def _csv_row(result: dict[str, Any]) -> dict[str, Any]:
    analysis = result.get("analysis") or {}
    fmt = analysis.get("formats") or {}
    online = result.get("online") or []
    online_ok = ""
    online_text = ""
    if online:
        online_ok = str(all(bool(item.get("ok")) for item in online))
        parts = []
        for item in online:
            label = item.get("label") or item.get("provider") or ""
            if item.get("ok"):
                parts.append(f"{label}: {_online_summary_text(item.get('summary') or {})}")
            else:
                parts.append(f"{label}: ERROR {item.get('error') or ''}".strip())
        online_text = " | ".join(parts)
    map_data = result.get("map") or {}
    map_ok = bool(map_data.get("available"))
    return {
        "input": analysis.get("input") or result.get("input") or "",
        "parsed": analysis.get("parsed", False),
        "valid": analysis.get("valid", False),
        "possible": analysis.get("possible", False),
        "validation": analysis.get("validation_label") or analysis.get("validation") or "",
        "e164": fmt.get("e164") or "",
        "international": fmt.get("international") or "",
        "national": fmt.get("national") or "",
        "rfc3966": fmt.get("rfc3966") or "",
        "country_code": analysis.get("country_code") or "",
        "national_number": analysis.get("national_number") or "",
        "region_code": analysis.get("region_code") or analysis.get("country_code_region") or "",
        "country": analysis.get("country") or "",
        "location": analysis.get("location") or "",
        "carrier": analysis.get("carrier") or "",
        "timezones": "; ".join(analysis.get("timezones") or []),
        "line_type": analysis.get("line_type") or "",
        "line_type_label": analysis.get("line_type_label") or "",
        "map_available": map_ok,
        "map_lat": map_data.get("latitude", "") if map_ok else "",
        "map_lon": map_data.get("longitude", "") if map_ok else "",
        "map_radius_km": map_data.get("radius_km", "") if map_ok else "",
        "map_precision": map_data.get("precision", "") if map_ok else "",
        "map_source": (map_data.get("source", "") or "") if map_ok else "",
        "map_openstreetmap_url": (map_data.get("openstreetmap_url", "") or "") if map_ok else "",
        "online_ok": online_ok,
        "online_resumen": online_text,
    }


def export_csv(report: dict[str, Any]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_FIELDS, lineterminator="\n")
    writer.writeheader()
    for result in report.get("results") or []:
        writer.writerow(_csv_row(result))
    return buffer.getvalue()


def export_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Informe OSINT de números de teléfono")
    lines.append("")
    lines.append(f"- **Herramienta:** {report.get('tool')} v{report.get('version')}")
    lines.append(f"- **Generado:** {report.get('generated_at')}")
    lines.append(f"- **Números analizados:** {report.get('count', len(report.get('results') or []))}")
    lines.append("")
    lines.append(
        "> Datos de metadatos offline (phonenumbers) y enlaces de búsqueda pasiva. "
        "No se realizó ninguna interacción no autorizada."
    )

    for idx, result in enumerate(report.get("results") or [], 1):
        analysis = result.get("analysis") or {}
        raw = result.get("input") or analysis.get("input") or ""
        lines += ["", f"## {idx}. `{raw}`", ""]
        if not analysis.get("parsed"):
            lines.append(
                f"**No se pudo interpretar el número:** {analysis.get('error') or 'Formato no reconocido'}"
            )
            continue

        lines.append("| Campo | Valor |")
        lines.append("| --- | --- |")
        for key, value in field_rows(analysis):
            lines.append(f"| {_safe_md(key)} | {_safe_md(value)} |")

        map_data = result.get("map") or {}
        if map_data.get("available"):
            lines += ["", "### Mapa aproximado (zona del número)", ""]
            lines.append(
                f"- **Coordenadas:** `{map_data.get('latitude')}, {map_data.get('longitude')}`"
            )
            lines.append(
                f"- **Zona aproximada:** {_safe_md(map_data.get('label') or '—')}"
            )
            lines.append(
                f"- **Precisión:** {_safe_md(map_data.get('precision') or '—')} · "
                f"radio ~{_format_radius(map_data.get('radius_km'))}"
            )
            lines.append(f"- **Fuente:** {_safe_md(map_data.get('source') or '—')}")
            map_links: list[str] = []
            osm = str(map_data.get("openstreetmap_url") or "")
            google = str(map_data.get("google_maps_url") or "")
            if osm:
                map_links.append(f"[Abrir en OpenStreetMap]({osm})")
            if google:
                map_links.append(f"[Abrir en Google Maps]({google})")
            if map_links:
                lines.append(f"- **Mapa:** {' · '.join(map_links)}")
            lines.append(f"- **Aviso:** {_safe_md(map_data.get('note') or '')}")

        variants = result.get("variants") or []
        if variants:
            lines += ["", "### Variantes para búsqueda", ""]
            for item in variants:
                lines.append(f"- `{item.get('value', '')}` — {item.get('label', '')}")

        links = result.get("links") or {}
        platforms = links.get("platforms") or []
        if platforms:
            lines += [
                "",
                "### Enlaces OSINT (directos y búsquedas)",
                "",
                "| Plataforma | Tipo | Enlace |",
                "| --- | --- | --- |",
            ]
            for item in platforms:
                kind_label = "Directo" if item.get("kind") == "direct" else "Búsqueda"
                lines.append(
                    f"| {_safe_md(item.get('name', ''))} | {kind_label} | {_safe_md(item.get('url', ''))} |"
                )

        dorks = links.get("dorks") or []
        if dorks:
            lines += [
                "",
                "### Dorks de búsqueda",
                "",
                "| Categoría | Consulta | Google |",
                "| --- | --- | --- |",
            ]
            for d in dorks:
                url = d.get("google") or (d.get("links") or {}).get("Google", "")
                lines.append(
                    f"| {_safe_md(d.get('category', ''))} | {_safe_md(d.get('query', ''))} | {_safe_md(url)} |"
                )

        online = result.get("online") or []
        if online:
            lines += [
                "",
                "### Consultas online",
                "",
                "| Proveedor | Estado | Resumen |",
                "| --- | --- | --- |",
            ]
            for item in online:
                label = _safe_md(item.get("label") or item.get("provider") or "")
                if item.get("ok"):
                    summary = _safe_md(_online_summary_text(item.get("summary") or {}))
                    lines.append(f"| {label} | OK | {summary} |")
                else:
                    lines.append(f"| {label} | Error | {_safe_md(item.get('error') or '')} |")

    lines.append("")
    return "\n".join(lines)


_HTML_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; padding: 32px 20px 60px; font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; background: #0b0f17; color: #e6edf3; line-height: 1.5; }
header, main, footer.note { max-width: 1080px; margin-left: auto; margin-right: auto; }
header { margin-bottom: 28px; }
h1 { margin: 0 0 8px; font-size: 1.8rem; color: #7dd3fc; }
.meta { margin: 4px 0; color: #9aa7b8; font-size: .95rem; }
.meta.small { font-size: .82rem; color: #6b7a90; }
main { display: flex; flex-direction: column; gap: 24px; }
.card { background: #111827; border: 1px solid #1f2a3a; border-radius: 14px; padding: 22px 24px; box-shadow: 0 8px 24px rgba(0, 0, 0, .35); }
.card-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
.card-head h2 { margin: 0; font-size: 1.25rem; color: #f8fafc; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; overflow-wrap: anywhere; }
.idx { color: #64748b; font-weight: 700; }
.badge { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .78rem; font-weight: 700; letter-spacing: .04em; }
.badge.green { background: #052e16; color: #4ade80; border: 1px solid #166534; }
.badge.yellow { background: #3b2f05; color: #facc15; border: 1px solid #854d0e; }
.badge.red { background: #3b0a0a; color: #f87171; border: 1px solid #7f1d1d; }
.badge.small { font-size: .62rem; padding: 1px 6px; vertical-align: middle; }
dl.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 10px 20px; margin: 0 0 6px; }
.field { background: #0d1420; border: 1px solid #1c2637; border-radius: 10px; padding: 8px 12px; min-width: 0; }
dt { font-size: .72rem; text-transform: uppercase; letter-spacing: .06em; color: #7c8aa0; }
dd { margin: 2px 0 0; color: #e2e8f0; overflow-wrap: anywhere; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .9rem; }
h3 { margin: 20px 0 8px; font-size: .95rem; text-transform: uppercase; letter-spacing: .07em; color: #7dd3fc; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { background: #0d1420; border: 1px solid #1c2637; border-radius: 999px; padding: 4px 12px; font-size: .85rem; }
.chip small { color: #7c8aa0; margin-left: 4px; }
.links { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 8px; }
.links a { display: block; text-decoration: none; background: #0d1420; border: 1px solid #1c2637; border-radius: 10px; padding: 8px 12px; color: #93c5fd; overflow-wrap: anywhere; font-size: .85rem; }
.links a strong { display: block; color: #e2e8f0; font-size: .88rem; margin-bottom: 2px; }
.links a em { display: block; color: #7c8aa0; font-style: normal; font-size: .78rem; margin-top: 2px; }
.links a.direct { border-color: #14532d; }
.links a:hover { border-color: #38bdf8; }
.table-wrap { overflow-x: auto; border: 1px solid #1c2637; border-radius: 10px; }
table { width: 100%; border-collapse: collapse; font-size: .86rem; }
th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid #1c2637; vertical-align: top; }
th { background: #0d1420; color: #93c5fd; font-size: .75rem; text-transform: uppercase; letter-spacing: .06em; }
tr:last-child td { border-bottom: none; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: #fde68a; overflow-wrap: anywhere; }
.engine-links a { color: #93c5fd; margin-right: 8px; text-decoration: none; white-space: nowrap; }
.engine-links a:hover { text-decoration: underline; }
.map-grid { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(260px, 1fr); gap: 14px; align-items: stretch; }
.map-frame { border: 1px solid #1c2637; border-radius: 12px; overflow: hidden; height: 320px; background: #0d1420; }
.map-frame iframe { width: 100%; height: 100%; border: 0; display: block; background: #e5e7eb; }
.map-info { background: #0d1420; border: 1px solid #1c2637; border-radius: 12px; padding: 12px 14px; }
.map-facts { display: grid; grid-template-columns: auto 1fr; gap: 6px 12px; margin: 0 0 12px; }
.map-facts dt { font-size: .7rem; text-transform: uppercase; letter-spacing: .06em; color: #7c8aa0; padding-top: 2px; }
.map-facts dd { margin: 0; color: #e2e8f0; overflow-wrap: anywhere; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .86rem; }
.map-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.map-actions a { display: inline-block; padding: 6px 12px; border-radius: 8px; border: 1px solid #263244; background: #16233a; color: #7dd3fc; text-decoration: none; font-size: .82rem; font-weight: 600; }
.map-actions a:hover { border-color: #38bdf8; background: #1e3a5f; }
.map-note { margin: 0; color: #7c8aa0; font-size: .8rem; line-height: 1.45; }
@media (max-width: 760px) { .map-grid { grid-template-columns: 1fr; } }
.error { color: #f87171; }
footer.note { margin-top: 28px; color: #64748b; font-size: .8rem; text-align: center; }
""".strip()


def _e(value: Any) -> str:
    return html_mod.escape(str(value), quote=True)


def export_html(report: dict[str, Any]) -> str:
    cards: list[str] = []
    for idx, result in enumerate(report.get("results") or [], 1):
        analysis = result.get("analysis") or {}
        raw = result.get("input") or analysis.get("input") or ""
        parts: list[str] = ['<section class="card">']
        parts.append(
            f'<div class="card-head"><span class="idx">#{idx}</span>'
            f"<h2>{_e(raw)}</h2>"
        )
        if not analysis.get("parsed"):
            parts.append(
                f'<p class="error">No se pudo interpretar el número: '
                f'{_e(analysis.get("error") or "Formato no reconocido")}</p></section>'
            )
            cards.append("\n".join(parts))
            continue

        label, color = _status(analysis)
        parts.append(f'<span class="badge {color}">{_e(label)}</span></div>')

        parts.append('<dl class="grid">')
        for key, value in field_rows(analysis):
            parts.append(
                f'<div class="field"><dt>{_e(key)}</dt><dd>{_e(value)}</dd></div>'
            )
        parts.append("</dl>")

        map_data = result.get("map") or {}
        if map_data.get("available"):
            parts.append("<h3>Mapa aproximado (zona del número)</h3>")
            parts.append('<div class="map-grid">')
            embed_url = str(map_data.get("embed_url") or "")
            if embed_url:
                parts.append(
                    '<div class="map-frame">'
                    f'<iframe src="{_e(embed_url)}" title="Mapa aproximado de la zona del número" '
                    'allowfullscreen></iframe>'
                    "</div>"
                )
            parts.append('<div class="map-info"><dl class="map-facts">')
            map_rows = [
                (
                    "Coordenadas",
                    f"{map_data.get('latitude')}, {map_data.get('longitude')}",
                ),
                ("Zona aproximada", map_data.get("label") or "—"),
                (
                    "Precisión",
                    f"{map_data.get('precision') or '—'} · radio ~"
                    f"{_format_radius(map_data.get('radius_km'))}",
                ),
                ("Fuente", map_data.get("source") or "—"),
            ]
            for key, value in map_rows:
                parts.append(f"<dt>{_e(key)}</dt><dd>{_e(value)}</dd>")
            parts.append("</dl>")
            map_actions: list[str] = []
            osm = str(map_data.get("openstreetmap_url") or "")
            google = str(map_data.get("google_maps_url") or "")
            if osm:
                map_actions.append(
                    f'<a href="{_e(osm)}" target="_blank" rel="noopener noreferrer">'
                    "Abrir en OpenStreetMap</a>"
                )
            if google:
                map_actions.append(
                    f'<a href="{_e(google)}" target="_blank" rel="noopener noreferrer">'
                    "Abrir en Google Maps</a>"
                )
            if map_actions:
                parts.append(
                    '<div class="map-actions">' + "".join(map_actions) + "</div>"
                )
            parts.append(
                f'<p class="map-note">{_e(map_data.get("note") or "")}</p>'
            )
            parts.append("</div></div>")

        variants = result.get("variants") or []
        if variants:
            parts.append("<h3>Variantes para búsqueda</h3><div class=\"chips\">")
            for item in variants:
                parts.append(
                    f'<span class="chip"><code>{_e(item.get("value", ""))}</code> '
                    f'<small>{_e(item.get("label", ""))}</small></span>'
                )
            parts.append("</div>")

        links = result.get("links") or {}
        platforms = links.get("platforms") or []
        direct_links = [item for item in platforms if item.get("kind") == "direct"]
        search_links = [item for item in platforms if item.get("kind") != "direct"]
        if direct_links:
            parts.append("<h3>Enlaces directos al número</h3><div class=\"links\">")
            for item in direct_links:
                url = item.get("url", "")
                note = item.get("note", "")
                parts.append(
                    f'<a class="direct" href="{_e(url)}" target="_blank" rel="noopener noreferrer">'
                    f'<strong>{_e(item.get("name", ""))} '
                    f'<span class="badge green small">Directo</span></strong>'
                    f"<span>{_e(url)}</span>"
                    + (f"<em>{_e(note)}</em>" if note else "")
                    + "</a>"
                )
            parts.append("</div>")
        if search_links:
            parts.append(
                "<h3>Búsquedas en redes sociales vinculadas al número</h3><div class=\"links\">"
            )
            for item in search_links:
                url = item.get("url", "")
                note = item.get("note", "")
                parts.append(
                    f'<a class="search" href="{_e(url)}" target="_blank" rel="noopener noreferrer">'
                    f'<strong>{_e(item.get("name", ""))} '
                    f'<span class="badge yellow small">Búsqueda</span></strong>'
                    f"<span>{_e(url)}</span>"
                    + (f"<em>{_e(note)}</em>" if note else "")
                    + "</a>"
                )
            parts.append("</div>")

        dorks = links.get("dorks") or []
        if dorks:
            parts.append(
                "<h3>Dorks de búsqueda</h3><div class=\"table-wrap\"><table>"
                "<thead><tr><th>Categoría</th><th>Consulta</th><th>Motores</th></tr></thead><tbody>"
            )
            for d in dorks:
                dlinks = d.get("links") or {}
                anchors = " ".join(
                    f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">{_e(name)}</a>'
                    for name, url in dlinks.items()
                )
                parts.append(
                    f'<tr><td>{_e(d.get("category", ""))}</td>'
                    f'<td><code>{_e(d.get("query", ""))}</code></td>'
                    f'<td class="engine-links">{anchors}</td></tr>'
                )
            parts.append("</tbody></table></div>")

        online = result.get("online") or []
        if online:
            parts.append(
                "<h3>Consultas online</h3><div class=\"table-wrap\"><table>"
                "<thead><tr><th>Proveedor</th><th>Estado</th><th>Resumen</th></tr></thead><tbody>"
            )
            for item in online:
                prov = _e(item.get("label") or item.get("provider") or "")
                if item.get("ok"):
                    summary = _e(_online_summary_text(item.get("summary") or {}))
                    parts.append(
                        f'<tr><td>{prov}</td><td><span class="badge green">OK</span></td>'
                        f"<td>{summary}</td></tr>"
                    )
                else:
                    parts.append(
                        f'<tr><td>{prov}</td><td><span class="badge red">Error</span></td>'
                        f'<td>{_e(item.get("error") or "")}</td></tr>'
                    )
            parts.append("</tbody></table></div>")

        parts.append("</section>")
        cards.append("\n".join(parts))

    body = "\n".join(cards)
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Informe OSINT de números de teléfono</title>
<style>
{_HTML_STYLE}
</style>
</head>
<body>
<header>
  <h1>Informe OSINT de números de teléfono</h1>
  <p class="meta">Herramienta: {_e(report.get('tool'))} v{_e(report.get('version'))} · Generado: {_e(report.get('generated_at'))} · Números: {_e(report.get('count'))}</p>
  <p class="meta small">Datos de metadatos offline (phonenumbers) y enlaces de búsqueda pasiva. No se realizó ninguna interacción no autorizada.</p>
</header>
<main>
{body}
</main>
<footer class="note">Usa esta información solo con fines legítimos y respetando la privacidad y las leyes aplicables.</footer>
</body>
</html>
"""
