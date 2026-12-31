"""Interfaz de línea de comandos de Numero OSINT."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from . import __tool_name__, __version__
from . import report as report_mod
from .core import analyze_number, number_variants
from .geo import approx_location
from .links import build_links
from .online import PROVIDERS, run_online

CONFIG_PATH = Path.home() / ".config" / "numero-osint" / "config.json"

# Para modo batch: extrae candidatos a número de líneas tipo CSV o con texto.
CANDIDATE_RE = re.compile(r"\+?\d[\d\s().-]{5,}\d")

REPL_HELP = """[bold cyan]Comandos disponibles[/]
  [bold]:help[/]              Mostrar esta ayuda
  [bold]:region XX[/]         Región por defecto (ej. :region ES). [dim]:region none[/] para quitarla
  [bold]:lang es|en[/]        Idioma de los metadatos (geocoder, operador, país)
  [bold]:links on|off[/]      Activar/desactivar enlaces OSINT y dorks
  [bold]:online on|off[/]     Activar/desactivar consultas a APIs (requiere claves)
  [bold]:geo on|off[/]        Afinar el mapa con OpenStreetMap (online) o solo centroide offline
  [bold]:providers[/]         Ver proveedores online y estado de configuración
  [bold]:quit[/]              Salir"""


# ---------------------------------------------------------------------------
# Configuración y claves API
# ---------------------------------------------------------------------------


def load_config() -> dict[str, Any]:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _config_key(config: dict[str, Any], name: str, env: str) -> str | None:
    if not isinstance(config, dict):
        return None
    nested = config.get("keys")
    if isinstance(nested, dict) and nested.get(name):
        return str(nested[name])
    for candidate in (name, env):
        if config.get(candidate):
            return str(config[candidate])
    return None


def resolve_keys(args: argparse.Namespace) -> dict[str, str]:
    """Prioridad: flag CLI > variable de entorno > config.json."""
    config = load_config()
    keys: dict[str, str] = {}
    for name, meta in PROVIDERS.items():
        env = meta["env"]
        key = getattr(args, f"{name}_key", None)
        if not key:
            key = os.environ.get(env)
        if not key:
            key = _config_key(config, name, env)
        if key and str(key).strip():
            keys[name] = str(key).strip()
    return keys


# ---------------------------------------------------------------------------
# Construcción de resultados e informes
# ---------------------------------------------------------------------------


def build_result(
    raw: str,
    *,
    region: str | None = None,
    lang: str = "es",
    links_enabled: bool = True,
    online_enabled: bool = False,
    geo_enabled: bool = False,
    keys: dict[str, str] | None = None,
    online_timeout: float = 12.0,
) -> dict[str, Any]:
    analysis = analyze_number(raw, default_region=region, lang=lang)
    parsed = bool(analysis.get("parsed"))
    if parsed:
        map_data = approx_location(
            analysis,
            online=geo_enabled,
            lang=lang,
            timeout=min(online_timeout, 8.0),
        )
    else:
        map_data = {
            "available": False,
            "reason": "El número no se pudo interpretar; no hay coordenadas aproximadas.",
        }
    result: dict[str, Any] = {
        "input": raw,
        "analysis": analysis,
        "map": map_data,
        "variants": number_variants(analysis) if parsed else [],
        "links": build_links(analysis) if (links_enabled and parsed) else None,
        "online": [],
    }
    if online_enabled and keys and parsed:
        result["online"] = run_online(
            analysis["formats"]["e164"], keys, timeout=online_timeout
        )
    return result


def build_report(results: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "tool": __tool_name__,
        "version": __version__,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(results),
        "results": results,
    }


def read_batch(path: str) -> list[str]:
    """Lee un archivo de números (uno por línea o CSV) y extrae candidatos."""
    numbers: list[str] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            found = [m.group(0).strip() for m in CANDIDATE_RE.finditer(stripped)]
            if found:
                numbers.extend(found)
            else:
                numbers.append(stripped)
    return numbers


# ---------------------------------------------------------------------------
# Salida
# ---------------------------------------------------------------------------


def print_providers(console: Console, keys: dict[str, str]) -> None:
    table = Table(
        title="Proveedores de consulta online",
        box=box.ROUNDED,
        header_style="bold cyan",
        title_justify="left",
    )
    table.add_column("Proveedor", style="bold")
    table.add_column("Estado", no_wrap=True)
    table.add_column("Variable de entorno")
    table.add_column("Plan gratuito")
    table.add_column("Web")
    for name, meta in PROVIDERS.items():
        if keys.get(name):
            status = "[green]Configurado[/]"
        else:
            status = "[dim]Sin clave[/]"
        table.add_row(
            meta["label"],
            status,
            meta["env"],
            meta.get("free", ""),
            meta.get("docs", ""),
        )
    console.print(table)
    console.print(
        "[dim]Configura las claves con variables de entorno, con los flags "
        "--<proveedor>-key o en ~/.config/numero-osint/config.json "
        '(ej. {"numverify": "TU_CLAVE"}).[/]'
    )


def render_table_report(
    console: Console,
    results: list[dict[str, Any]],
    show_links: bool,
) -> None:
    for idx, result in enumerate(results):
        if idx:
            console.print()
        report_mod.render_result(console, result, show_links=show_links)


def render_links_only(console: Console, results: list[dict[str, Any]]) -> None:
    """Imprime solo los enlaces de cada número (directos primero, luego búsquedas)."""
    for idx, result in enumerate(results):
        if idx:
            console.print()
        analysis = result.get("analysis") or {}
        raw = result.get("input") or analysis.get("input") or "(vacío)"
        if not analysis.get("parsed"):
            console.print(
                f"[bold red]Entrada no válida:[/] {escape(str(raw))} "
                f"[dim]({escape(str(analysis.get('error') or 'Formato no reconocido'))})[/]"
            )
            continue
        links = result.get("links")
        e164 = (analysis.get("formats") or {}).get("e164") or str(raw)
        console.print(f"[bold cyan]{escape(e164)}[/]", soft_wrap=True)
        if not links:
            console.print("  [yellow]Sin enlaces (--no-links está activo).[/]")
            continue
        for item in links.get("platforms") or []:
            kind = "directo" if item.get("kind") == "direct" else "búsqueda"
            url = str(item.get("url", ""))
            name = escape(str(item.get("name", "")))
            console.print(
                f"  [bold]{name}[/] [dim]({kind})[/]: [link={url}]{escape(url)}[/link]",
                soft_wrap=True,
            )


# ---------------------------------------------------------------------------
# Modo interactivo
# ---------------------------------------------------------------------------


def run_repl(args: argparse.Namespace, keys: dict[str, str], console: Console) -> int:
    state: dict[str, Any] = {
        "region": args.region,
        "lang": args.lang,
        "links": not args.no_links,
        "online": bool(args.online and keys),
        "geo": bool(getattr(args, "geo", False)),
    }
    console.print(
        Panel(
            "[bold cyan]Numero OSINT[/] — modo interactivo\n"
            "Escribe un número para analizarlo, o un comando que empiece por [bold]:[/].\n"
            f"Región: [bold]{escape(str(state['region'] or 'ninguna'))}[/] · "
            f"Idioma: [bold]{state['lang']}[/] · "
            f"Enlaces: [bold]{'sí' if state['links'] else 'no'}[/] · "
            f"Online: [bold]{'sí' if state['online'] else 'no'}[/] · "
            f"Mapa OSM: [bold]{'sí' if state['geo'] else 'no'}[/]\n"
            "Usa [bold]:help[/] para ver los comandos y [bold]:quit[/] para salir.",
            border_style="cyan",
            expand=False,
        )
    )

    while True:
        try:
            line = input("numero-osint> ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print()
            break
        if not line:
            continue

        if line.startswith(":"):
            cmd, _, arg = line[1:].partition(" ")
            cmd = cmd.strip().lower()
            arg = arg.strip()
            if cmd in ("q", "quit", "exit", "salir"):
                break
            if cmd in ("help", "h", "?"):
                console.print(REPL_HELP)
            elif cmd == "region":
                if arg.lower() in ("", "none", "ninguna", "-"):
                    state["region"] = None
                else:
                    state["region"] = arg.upper()
                console.print(
                    f"[green]Región por defecto:[/] {escape(str(state['region'] or 'ninguna'))}"
                )
            elif cmd == "lang":
                if arg in ("es", "en"):
                    state["lang"] = arg
                    console.print(f"[green]Idioma de metadatos:[/] {arg}")
                else:
                    console.print("[yellow]Uso:[/] :lang es|en")
            elif cmd == "links":
                state["links"] = arg.lower() not in ("off", "no", "0", "false")
                console.print(
                    f"[green]Enlaces OSINT:[/] {'activados' if state['links'] else 'desactivados'}"
                )
            elif cmd == "online":
                want = arg.lower() in ("on", "si", "sí", "1", "true")
                if want and not keys:
                    state["online"] = False
                    console.print(
                        "[yellow]No hay claves API configuradas.[/] "
                        "Usa :providers para ver cómo configurarlas."
                    )
                else:
                    state["online"] = want
                    console.print(
                        f"[green]Consultas online:[/] {'activadas' if state['online'] else 'desactivadas'}"
                    )
            elif cmd == "geo":
                state["geo"] = arg.lower() in ("on", "si", "sí", "1", "true")
                console.print(
                    f"[green]Geocodificación OSM (mapa):[/] "
                    f"{'activada' if state['geo'] else 'desactivada'}"
                )
            elif cmd == "providers":
                print_providers(console, keys)
            else:
                console.print(
                    f"[yellow]Comando desconocido:[/] :{escape(cmd)} · usa [bold]:help[/]"
                )
            continue

        result = build_result(
            line,
            region=state["region"],
            lang=state["lang"],
            links_enabled=state["links"],
            online_enabled=state["online"],
            geo_enabled=state["geo"],
            keys=keys,
            online_timeout=args.timeout,
        )
        report_mod.render_result(console, result, show_links=state["links"])
        console.print()

    return 0


# ---------------------------------------------------------------------------
# Parser y main
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="numero-osint",
        description=(
            "Herramienta OSINT pasiva para investigar números de teléfono: "
            "validación, formatos, país, región aproximada, mapa con coordenadas "
            "aproximadas, operador en metadatos, tipo de línea, zona horaria, "
            "variantes, enlaces a plataformas, dorks ampliados de búsqueda y "
            "consultas opcionales a APIs con tu propia clave."
        ),
        epilog=(
            "Ejemplos:\n"
            "  numero-osint +34600111222\n"
            "  numero-osint +14155552671 --geo --format html -o informe.html\n"
            "  numero-osint 600111222 --region ES --format json -o informe.json\n"
            "  numero-osint --batch numeros.txt --format html -o informe.html\n"
            "  numero-osint +14155552671 --online --format md\n"
            "  numero-osint --interactive\n"
            "  numero-osint --providers\n\n"
            "Uso legítimo: OSINT pasivo sobre información pública. Respeta la "
            "privacidad y las leyes aplicables; no lo uses para acoso, doxxing "
            "ni acceso no autorizado."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "numbers",
        nargs="*",
        metavar="NUMERO",
        help="Uno o más números de teléfono (con o sin prefijo internacional).",
    )
    parser.add_argument(
        "-r",
        "--region",
        metavar="XX",
        help="Región ISO 3166-1 alpha-2 para números sin prefijo (ej. ES, MX, AR, US).",
    )
    parser.add_argument(
        "--lang",
        choices=["es", "en"],
        default="es",
        help="Idioma de los metadatos: geocoder, operador y país (por defecto: es).",
    )
    parser.add_argument(
        "--no-links",
        action="store_true",
        help="No generar enlaces OSINT ni dorks de búsqueda.",
    )
    parser.add_argument(
        "--links-only",
        action="store_true",
        help=(
            "Mostrar solo los enlaces vinculados al número: primero los directos "
            "(WhatsApp, Telegram, Signal, Viber, FaceTime, Skype, llamar, SMS) y "
            "después las búsquedas en redes sociales."
        ),
    )
    parser.add_argument(
        "--online",
        action="store_true",
        help="Consultar las APIs online configuradas (requiere claves API).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=12.0,
        metavar="SEG",
        help="Tiempo máximo de espera por consulta online en segundos (por defecto: 12).",
    )
    parser.add_argument(
        "--geo",
        action="store_true",
        help=(
            "Afinar las coordenadas aproximadas del mapa con OpenStreetMap Nominatim "
            "(online; 1 petición por ubicación distinta, máximo 1 req/s). "
            "Sin --geo se usa el centroide offline del país."
        ),
    )
    parser.add_argument(
        "--format",
        choices=["table", "json", "csv", "md", "html"],
        default="table",
        help="Formato de salida (por defecto: table).",
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="ARCHIVO",
        help="Guardar la salida en un archivo en lugar de mostrarla en pantalla.",
    )
    parser.add_argument(
        "--batch",
        metavar="ARCHIVO",
        help="Leer números desde un archivo (uno por línea o CSV con números).",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Abrir el modo interactivo (REPL).",
    )
    parser.add_argument(
        "--providers",
        action="store_true",
        help="Mostrar proveedores online disponibles y su estado de configuración.",
    )
    parser.add_argument(
        "--numverify-key",
        metavar="KEY",
        help="Clave API de Numverify (o variable NUMVERIFY_API_KEY).",
    )
    parser.add_argument(
        "--veriphone-key",
        metavar="KEY",
        help="Clave API de Veriphone (o variable VERIPHONE_API_KEY).",
    )
    parser.add_argument(
        "--abstractapi-key",
        metavar="KEY",
        help="Clave API de AbstractAPI (o variable ABSTRACTAPI_KEY).",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Desactivar colores en la salida de terminal.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    no_color = bool(args.no_color or os.environ.get("NO_COLOR"))
    console = Console(no_color=no_color)
    keys = resolve_keys(args)

    if args.providers:
        print_providers(console, keys)
        return 0

    if args.interactive:
        return run_repl(args, keys, console)

    raw_numbers: list[str] = list(args.numbers)
    if args.batch:
        try:
            raw_numbers.extend(read_batch(args.batch))
        except OSError as exc:
            console.print(
                f"[bold red]No se pudo leer el archivo de lote:[/] {escape(str(exc))}"
            )
            return 1

    cleaned = [n.strip() for n in raw_numbers if n and n.strip()]
    # Deduplicar preservando el orden
    raw_numbers = list(dict.fromkeys(cleaned))
    if not raw_numbers:
        parser.print_help()
        return 2

    if args.online and not keys:
        console.print(
            "[yellow]Aviso:[/] --online está activo, pero no hay claves API configuradas; "
            "se omite la consulta online. Usa --providers para ver cómo configurarlas."
        )
    online_enabled = bool(args.online and keys)
    links_enabled = not args.no_links

    results = [
        build_result(
            raw,
            region=args.region,
            lang=args.lang,
            links_enabled=links_enabled,
            online_enabled=online_enabled,
            geo_enabled=bool(args.geo),
            keys=keys,
            online_timeout=args.timeout,
        )
        for raw in raw_numbers
    ]
    report = build_report(results)

    if args.links_only:
        if args.output:
            try:
                with open(args.output, "w", encoding="utf-8") as fh:
                    file_console = Console(
                        file=fh, no_color=True, width=200, force_terminal=False
                    )
                    render_links_only(file_console, results)
            except OSError as exc:
                console.print(
                    f"[bold red]No se pudo escribir el archivo:[/] {escape(str(exc))}"
                )
                return 1
            console.print(f"[green]Enlaces guardados en:[/] {escape(args.output)}")
        else:
            render_links_only(console, results)
        return 0

    if args.format == "table":
        if args.output:
            try:
                with open(args.output, "w", encoding="utf-8") as fh:
                    file_console = Console(
                        file=fh, no_color=True, width=120, force_terminal=False
                    )
                    render_table_report(file_console, results, links_enabled)
            except OSError as exc:
                console.print(
                    f"[bold red]No se pudo escribir el archivo:[/] {escape(str(exc))}"
                )
                return 1
            console.print(
                f"[green]Informe guardado en:[/] {escape(args.output)}"
            )
        else:
            render_table_report(console, results, links_enabled)
        return 0

    text = report_mod.export(report, args.format)
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError as exc:
            console.print(
                f"[bold red]No se pudo escribir el archivo:[/] {escape(str(exc))}"
            )
            return 1
        console.print(f"[green]Informe guardado en:[/] {escape(args.output)}")
    else:
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")
    return 0
