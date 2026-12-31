"""Generador de enlaces OSINT y dorks de búsqueda pasiva.

No se realiza ninguna petición automática a estas plataformas: solo se
construyen URLs para que la persona investigadora las abra manualmente y
respete los términos de servicio de cada sitio.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote_plus

# Motores de búsqueda generalistas: (nombre, plantilla con {q})
SEARCH_ENGINES: list[tuple[str, str]] = [
    ("Google", "https://www.google.com/search?q={q}"),
    ("Bing", "https://www.bing.com/search?q={q}"),
    ("DuckDuckGo", "https://duckduckgo.com/?q={q}"),
    ("Brave", "https://search.brave.com/search?q={q}"),
    ("Startpage", "https://www.startpage.com/sp/search?query={q}"),
    ("Yandex", "https://yandex.com/search/?text={q}"),
]


def engine_links(query: str) -> list[dict[str, str]]:
    """Devuelve la URL de búsqueda de ``query`` en cada motor soportado."""
    encoded = quote_plus(query)
    return [{"name": name, "url": template.format(q=encoded)} for name, template in SEARCH_ENGINES]


def _dork(category: str, query: str) -> dict[str, Any]:
    links = {item["name"]: item["url"] for item in engine_links(query)}
    return {
        "category": category,
        "query": query,
        "google": links.get("Google", ""),
        "links": links,
    }


# Dorks adicionales por país/región (se usan con el número en formato nacional).
COUNTRY_DORKS: dict[str, list[str]] = {
    "ES": [
        "site:boe.es",
        "site:contrataciondelestado.es",
        "site:paginasamarillas.es",
        "site:milanuncios.com",
        "site:idealista.com",
        "site:infojobs.net",
        "site:forocoches.com",
    ],
    "MX": [
        "site:gob.mx",
        "site:diariooficial.gob.mx",
        "site:mercadolibre.com.mx",
        "site:segundamano.mx",
        "site:olx.com.mx",
    ],
    "AR": [
        "site:gob.ar",
        "site:boletinoficial.gob.ar",
        "site:mercadolibre.com.ar",
        "site:olx.com.ar",
        "site:zonaprop.com.ar",
    ],
    "CO": [
        "site:gov.co",
        "site:mercadolibre.com.co",
        "site:olx.com.co",
        "site:computrabajo.com.co",
    ],
    "CL": [
        "site:gob.cl",
        "site:diariooficial.interior.gob.cl",
        "site:mercadolibre.cl",
        "site:yapo.cl",
        "site:portalinmobiliario.com",
    ],
    "PE": [
        "site:gob.pe",
        "site:elperuano.pe",
        "site:mercadolibre.com.pe",
        "site:olx.com.pe",
    ],
    "VE": ["site:gob.ve", "site:mercadolibre.com.ve", "site:tucarro.com.ve"],
    "EC": ["site:gob.ec", "site:mercadolibre.com.ec", "site:plusvalia.com"],
    "UY": ["site:gub.uy", "site:mercadolibre.com.uy"],
    "US": [
        "site:gov",
        "site:yellowpages.com",
        "site:whitepages.com",
        "site:yelp.com",
        "site:craigslist.org",
    ],
    "GB": ["site:gov.uk", "site:yell.com", "site:192.com", "site:gumtree.com"],
    "BR": ["site:gov.br", "site:mercadolivre.com.br", "site:olx.com.br"],
    "FR": ["site:gov.fr", "site:pagesjaunes.fr", "site:leboncoin.fr"],
    "DE": [
        "site:bund.de",
        "site:dasoertliche.de",
        "site:gelbeseiten.de",
        "site:kleinanzeigen.de",
    ],
    "IT": ["site:gov.it", "site:paginebianche.it", "site:subito.it"],
    "PT": ["site:gov.pt", "site:olx.pt"],
    "MA": ["site:gov.ma", "site:avito.ma"],
}


def build_dorks(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """Genera consultas (dorks) para localizar menciones públicas del número."""
    fmt = analysis.get("formats") or {}
    e164 = fmt.get("e164") or ""
    if not e164:
        return []

    international = fmt.get("international") or e164
    national = fmt.get("national") or ""
    digits = e164.lstrip("+")
    nat_digits = re.sub(r"\D", "", national)

    forms: list[str] = []
    for value in (e164, international, national, digits, nat_digits):
        if value and value not in forms:
            forms.append(value)
    main_forms = forms[:4]

    dorks: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(category: str, query: str) -> None:
        if query in seen:
            return
        seen.add(query)
        dorks.append(_dork(category, query))

    # 1) Coincidencia exacta en los formatos más habituales
    for value in main_forms:
        add("Básico", f'"{value}"')

    # 2) Redes sociales y plataformas
    for suffix in (
        "site:facebook.com",
        "site:instagram.com",
        "site:x.com OR site:twitter.com",
        "site:tiktok.com",
        "site:linkedin.com",
        "site:telegram.me OR site:t.me",
        "site:wa.me",
        "site:youtube.com",
    ):
        add("Redes sociales", f'"{e164}" {suffix}')

    # 3) Documentos públicos indexados
    for suffix in (
        "filetype:pdf",
        "filetype:docx",
        "filetype:xlsx",
        "filetype:txt",
        "filetype:csv",
    ):
        add("Documentos", f'"{e164}" {suffix}')

    # 4) Documentos alojados en la nube
    for suffix in (
        "site:docs.google.com",
        "site:drive.google.com",
        "site:scribd.com",
        "site:issuu.com",
        "site:calameo.com",
        "site:slideshare.net",
        "site:notion.site",
        "site:trello.com",
    ):
        add("Documentos en la nube", f'"{e164}" {suffix}')

    # 5) Código, repositorios y pastes
    for suffix in (
        "site:github.com",
        "site:gist.github.com",
        "site:gitlab.com",
        "site:bitbucket.org",
        "site:pastebin.com",
    ):
        add("Código y repositorios", f'"{e164}" {suffix}')

    # 6) Boletines y webs oficiales / gubernamentales
    for suffix in (
        "site:boe.es",
        "site:gob.es",
        "site:gob.mx OR site:gob.ar OR site:gob.cl OR site:gob.pe OR site:gob.co",
        "site:gov OR site:gov.uk OR site:europa.eu",
    ):
        add("Boletines y webs oficiales", f'"{e164}" {suffix}')

    # 7) Directorios, anuncios clasificados y reseñas
    for suffix in (
        "site:paginasamarillas.es",
        "site:yellowpages.com",
        "site:yelp.com",
        "site:tripadvisor.com",
        "site:milanuncios.com",
        "site:wallapop.com",
        "site:idealista.com",
        "site:infojobs.net",
        "site:mercadolibre.com OR site:mercadolibre.com.ar OR site:mercadolibre.com.mx",
        "site:olx.com OR site:olx.com.ar OR site:olx.com.mx OR site:olx.com.co",
    ):
        add("Directorios, anuncios y reseñas", f'"{e164}" {suffix}')

    # 8) Filtraciones y volcados públicos
    for suffix in (
        "site:pastebin.com",
        "site:rentry.co",
        "site:telegra.ph",
        "(leak OR leaked OR filtracion OR brecha OR dump)",
    ):
        add("Filtraciones y pastebins", f'"{e164}" {suffix}')

    # 9) Contexto (contactos, empresas, anuncios)
    for suffix in (
        "(contacto OR teléfono OR whatsapp OR llamar)",
        "(email OR correo OR contacto)",
        "(empresa OR negocio OR tienda OR profesional)",
        '(anuncio OR "se vende" OR alquiler OR inmobiliaria)',
    ):
        add("Contexto", f'"{e164}" {suffix}')

    # 10) Reputación y reportes públicos de spam
    for suffix in (
        "(spam OR estafa OR fraude OR molesto)",
        "(who called OR unknown caller OR número desconocido)",
        "site:tellows.com OR site:tellows.es",
        "site:who-called.co.uk OR site:shouldianswer.com",
        "site:800notes.com OR site:spamcalls.net OR site:whocalledme.com",
    ):
        add("Reportes de spam", f'"{e164}" {suffix}')

    # 11) Búsqueda del número nacional sin prefijo internacional
    if nat_digits and nat_digits != digits:
        add("Nacional", f'"{nat_digits}"')
        add("Nacional", f'"{nat_digits}" (contacto OR teléfono OR whatsapp)')

    # 12) Dorks específicos del país (con el número en formato nacional)
    region = str(analysis.get("region_code") or "").upper()
    country_suffixes = COUNTRY_DORKS.get(region)
    if country_suffixes:
        local_form = nat_digits or digits
        for suffix in country_suffixes:
            add(f"País ({region})", f'"{local_form}" {suffix}')

    return dorks


def build_platform_links(analysis: dict[str, Any]) -> list[dict[str, str]]:
    """Enlaces vinculados al número para redes sociales, mensajería y reputación.

    Cada entrada incluye:
      - ``kind``: ``"direct"`` (abre una app/chat con ese número concreto) o
        ``"search"`` (búsqueda en la plataforma usando el número como consulta).
      - ``category``: agrupación temática (Mensajería, Redes sociales, etc.).
      - ``note``: explicación breve de qué hace el enlace.
    """
    fmt = analysis.get("formats") or {}
    e164 = fmt.get("e164") or ""
    if not e164:
        return []

    digits = e164.lstrip("+")
    region = (analysis.get("region_code") or analysis.get("country_code_region") or "").lower()
    encoded = quote_plus(e164)
    links: list[dict[str, str]] = []

    def add(name: str, url: str, kind: str, category: str, note: str) -> None:
        links.append(
            {
                "name": name,
                "url": url,
                "kind": kind,
                "category": category,
                "note": note,
            }
        )

    # ------------------------------------------------------------------
    # Enlaces directos: abren la app/chat con este número exacto
    # ------------------------------------------------------------------
    add(
        "WhatsApp",
        f"https://wa.me/{digits}",
        "direct",
        "Mensajería",
        "Abre un chat de WhatsApp con este número (si tiene cuenta).",
    )
    add(
        "Telegram",
        f"https://t.me/+{digits}",
        "direct",
        "Mensajería",
        "Abre el perfil/chat de Telegram vinculado al número.",
    )
    add(
        "Signal",
        f"https://signal.me/#p/+{digits}",
        "direct",
        "Mensajería",
        "Enlace de contacto de Signal para este número.",
    )
    add(
        "Viber",
        f"viber://chat?number=%2B{digits}",
        "direct",
        "Mensajería",
        "Abre un chat de Viber con el número (requiere la app).",
    )
    add(
        "FaceTime",
        f"facetime://+{digits}",
        "direct",
        "Videollamada",
        "Abre FaceTime con este número (requiere dispositivo Apple).",
    )
    add(
        "Skype",
        f"skype:+{digits}?chat",
        "direct",
        "Videollamada",
        "Abre un chat de Skype con el número (requiere la app).",
    )
    add(
        "Llamar",
        f"tel:+{digits}",
        "direct",
        "Teléfono",
        "Abre el marcador con el número.",
    )
    add(
        "SMS",
        f"sms:+{digits}",
        "direct",
        "Teléfono",
        "Abre la app de mensajes con el número.",
    )

    # ------------------------------------------------------------------
    # Búsquedas vinculadas al número en redes sociales
    # ------------------------------------------------------------------
    add(
        "Facebook",
        f"https://www.facebook.com/search/top?q={encoded}",
        "search",
        "Redes sociales",
        "Busca el número en publicaciones y perfiles de Facebook.",
    )
    add(
        "Instagram",
        f"https://www.instagram.com/explore/search/keyword/?q={encoded}",
        "search",
        "Redes sociales",
        "Busca el número en Instagram.",
    )
    add(
        "X / Twitter",
        f"https://x.com/search?q={encoded}&f=user",
        "search",
        "Redes sociales",
        "Busca cuentas de X que mencionen el número.",
    )
    add(
        "TikTok",
        f"https://www.tiktok.com/search/user?q={encoded}",
        "search",
        "Redes sociales",
        "Busca usuarios de TikTok relacionados con el número.",
    )
    add(
        "LinkedIn",
        f"https://www.linkedin.com/search/results/all/?keywords={encoded}",
        "search",
        "Redes sociales",
        "Busca el número en perfiles y publicaciones de LinkedIn.",
    )
    add(
        "Threads",
        f"https://www.threads.net/search?q={encoded}",
        "search",
        "Redes sociales",
        "Busca el número en Threads.",
    )
    add(
        "Reddit",
        f"https://www.reddit.com/search/?q={encoded}",
        "search",
        "Redes sociales",
        "Busca el número en publicaciones de Reddit.",
    )
    add(
        "YouTube",
        f"https://www.youtube.com/results?search_query={encoded}",
        "search",
        "Redes sociales",
        "Busca el número en vídeos y canales de YouTube.",
    )
    add(
        "Pinterest",
        f"https://www.pinterest.com/search/pins/?q={encoded}",
        "search",
        "Redes sociales",
        "Busca el número en Pinterest.",
    )

    # ------------------------------------------------------------------
    # Identificadores públicos y reputación
    # ------------------------------------------------------------------
    if region:
        truecaller_url = f"https://www.truecaller.com/search/{region}/{digits}"
    else:
        truecaller_url = f"https://www.truecaller.com/search?q=%2B{digits}"
    add(
        "Truecaller",
        truecaller_url,
        "search",
        "Identificador y reputación",
        "Nombre público asociado al número (identificador colaborativo).",
    )
    add(
        "Sync.me",
        f"https://sync.me/search/?number=%2B{digits}",
        "search",
        "Identificador y reputación",
        "Identificador público colaborativo de Sync.me.",
    )
    add(
        "Tellows",
        f"https://www.tellows.com/num/+{digits}",
        "search",
        "Identificador y reputación",
        "Reputación y reportes públicos de spam.",
    )
    return links


def build_links(analysis: dict[str, Any]) -> dict[str, Any] | None:
    """Construye el bloque completo de enlaces OSINT para un número analizado."""
    if not analysis.get("parsed"):
        return None
    e164 = (analysis.get("formats") or {}).get("e164") or ""
    if not e164:
        return None
    return {
        "search": engine_links(f'"{e164}"'),
        "platforms": build_platform_links(analysis),
        "dorks": build_dorks(analysis),
    }
