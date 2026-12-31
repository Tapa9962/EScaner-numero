"""Análisis offline de números de teléfono usando la librería `phonenumbers`.

Todo lo que hay aquí funciona sin conexión: validación, formatos, país,
región aproximada, operador original (metadatos), zona horaria y tipo de línea.
"""

from __future__ import annotations

import json
import re
from typing import Any

import phonenumbers
from phonenumbers import (
    NumberParseException,
    PhoneNumberFormat,
    PhoneNumberType,
    ValidationResult,
)
from phonenumbers import carrier as pn_carrier
from phonenumbers import geocoder as pn_geocoder
from phonenumbers import timezone as pn_timezone

# ---------------------------------------------------------------------------
# Tablas de traducción de enums de phonenumbers
# ---------------------------------------------------------------------------

VALIDATION_NAMES: dict[int, str] = {
    ValidationResult.IS_POSSIBLE: "is_possible",
    ValidationResult.INVALID_COUNTRY_CODE: "invalid_country_code",
    ValidationResult.TOO_SHORT: "too_short",
    ValidationResult.TOO_LONG: "too_long",
    ValidationResult.IS_POSSIBLE_LOCAL_ONLY: "is_possible_local_only",
    ValidationResult.INVALID_LENGTH: "invalid_length",
}

NUMBER_TYPE_KEYS: dict[int, str] = {
    PhoneNumberType.FIXED_LINE: "fixed_line",
    PhoneNumberType.MOBILE: "mobile",
    PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixed_or_mobile",
    PhoneNumberType.TOLL_FREE: "toll_free",
    PhoneNumberType.PREMIUM_RATE: "premium_rate",
    PhoneNumberType.SHARED_COST: "shared_cost",
    PhoneNumberType.VOIP: "voip",
    PhoneNumberType.PERSONAL_NUMBER: "personal_number",
    PhoneNumberType.PAGER: "pager",
    PhoneNumberType.UAN: "uan",
    PhoneNumberType.VOICEMAIL: "voicemail",
    PhoneNumberType.UNKNOWN: "unknown",
}

VALIDATION_LABELS: dict[str, dict[str, str]] = {
    "es": {
        "is_possible": "Posible",
        "invalid_country_code": "Código de país no válido",
        "too_short": "Demasiado corto",
        "too_long": "Demasiado largo",
        "is_possible_local_only": "Solo posible uso local",
        "invalid_length": "Longitud no válida",
    },
    "en": {
        "is_possible": "Possible",
        "invalid_country_code": "Invalid country code",
        "too_short": "Too short",
        "too_long": "Too long",
        "is_possible_local_only": "Possible local use only",
        "invalid_length": "Invalid length",
    },
}

TYPE_LABELS: dict[str, dict[str, str]] = {
    "es": {
        "fixed_line": "Teléfono fijo",
        "mobile": "Teléfono móvil",
        "fixed_or_mobile": "Fijo o móvil",
        "toll_free": "Número gratuito (toll-free)",
        "premium_rate": "Tarifa especial (premium)",
        "shared_cost": "Coste compartido",
        "voip": "VoIP",
        "personal_number": "Número personal",
        "pager": "Buscapersonas",
        "uan": "Número de acceso universal (UAN)",
        "voicemail": "Buzón de voz",
        "unknown": "Desconocido",
    },
    "en": {
        "fixed_line": "Landline",
        "mobile": "Mobile",
        "fixed_or_mobile": "Fixed line or mobile",
        "toll_free": "Toll free",
        "premium_rate": "Premium rate",
        "shared_cost": "Shared cost",
        "voip": "VoIP",
        "personal_number": "Personal number",
        "pager": "Pager",
        "uan": "Universal access number (UAN)",
        "voicemail": "Voicemail",
        "unknown": "Unknown",
    },
}

# ---------------------------------------------------------------------------
# Nombres de país localizados (Babel si está; si no, iso-codes del sistema)
# ---------------------------------------------------------------------------

_TERRITORIES_CACHE: dict[str, dict[str, str]] = {}
_ISOCODES_FALLBACK: dict[str, str] | None = None


def _load_isocodes() -> dict[str, str]:
    global _ISOCODES_FALLBACK
    if _ISOCODES_FALLBACK is not None:
        return _ISOCODES_FALLBACK
    _ISOCODES_FALLBACK = {}
    try:
        with open("/usr/share/iso-codes/json/iso_3166-1.json", encoding="utf-8") as fh:
            data = json.load(fh)
        for row in data.get("3166-1", []):
            code = row.get("alpha_2")
            if code:
                _ISOCODES_FALLBACK[code] = row.get("common_name") or row.get("name") or code
    except (OSError, ValueError):
        pass
    return _ISOCODES_FALLBACK


def country_name(region_code: str | None, lang: str = "es") -> str:
    """Devuelve el nombre del país/territorio para un código ISO alpha-2."""
    if not region_code:
        return ""
    try:
        from babel import Locale

        territories = _TERRITORIES_CACHE.get(lang)
        if territories is None:
            try:
                territories = Locale.parse(lang).territories
            except Exception:  # locale no soportado o Babel incompleto
                territories = {}
            _TERRITORIES_CACHE[lang] = territories
        name = territories.get(region_code)
        if name:
            return name
    except Exception:
        pass
    return _load_isocodes().get(region_code, region_code)


# ---------------------------------------------------------------------------
# Análisis principal
# ---------------------------------------------------------------------------


def analyze_number(
    raw: str,
    default_region: str | None = None,
    lang: str = "es",
) -> dict[str, Any]:
    """Analiza un número y devuelve un diccionario con todos los metadatos.

    No lanza excepciones por números mal formados: devuelve ``parsed=False``
    con el campo ``error`` explicando el motivo.
    """
    raw_clean = (raw or "").strip()
    region = default_region.strip().upper() if default_region else None
    if lang not in TYPE_LABELS:
        lang = "es"

    result: dict[str, Any] = {
        "input": raw_clean,
        "parsed": False,
        "valid": False,
        "possible": False,
        "error": None,
        "validation": None,
        "validation_label": None,
        "number_type": None,
        "line_type": None,
        "line_type_label": None,
        "formats": {},
    }

    if not raw_clean:
        result["error"] = "Número vacío."
        return result

    number: phonenumbers.PhoneNumber | None = None
    try:
        number = phonenumbers.parse(raw_clean, region)
    except NumberParseException as exc:
        # Reintento habitual: "0034..." → "+34..."
        compact = re.sub(r"[^\d+]", "", raw_clean)
        if compact.startswith("00") and len(compact) > 4:
            try:
                number = phonenumbers.parse("+" + compact[2:], None)
            except NumberParseException:
                number = None
        if number is None:
            result["error"] = str(exc)
            return result

    try:
        valid = bool(phonenumbers.is_valid_number(number))
        possible = bool(phonenumbers.is_possible_number(number))
        reason = phonenumbers.is_possible_number_with_reason(number)
        ntype = phonenumbers.number_type(number)
    except Exception as exc:  # pragma: no cover - salvaguarda defensiva
        result["error"] = f"Error analizando el número: {exc}"
        return result

    reason_key = VALIDATION_NAMES.get(reason, str(reason))
    type_key = NUMBER_TYPE_KEYS.get(ntype, "unknown")

    region_code = phonenumbers.region_code_for_number(number) or None
    cc_region = phonenumbers.region_code_for_country_code(number.country_code) or None
    country_region = region_code or cc_region

    try:
        location = pn_geocoder.description_for_number(number, lang) or ""
    except Exception:
        location = ""
    try:
        carrier_name = pn_carrier.name_for_number(number, lang) or ""
    except Exception:
        carrier_name = ""
    try:
        timezones = [
            tz
            for tz in pn_timezone.time_zones_for_number(number)
            if tz and tz != "Etc/Unknown"
        ]
    except Exception:
        timezones = []

    formats = {
        "e164": phonenumbers.format_number(number, PhoneNumberFormat.E164),
        "international": phonenumbers.format_number(number, PhoneNumberFormat.INTERNATIONAL),
        "national": phonenumbers.format_number(number, PhoneNumberFormat.NATIONAL),
        "rfc3966": phonenumbers.format_number(number, PhoneNumberFormat.RFC3966),
    }

    result.update(
        {
            "parsed": True,
            "valid": valid,
            "possible": possible,
            "validation": reason_key,
            "validation_label": VALIDATION_LABELS.get(lang, VALIDATION_LABELS["es"]).get(
                reason_key, reason_key
            ),
            "number_type": type_key,
            "line_type": type_key,
            "line_type_label": TYPE_LABELS.get(lang, TYPE_LABELS["es"]).get(type_key, type_key),
            "country_code": number.country_code,
            "national_number": str(number.national_number),
            "region_code": region_code,
            "country_code_region": cc_region,
            "country": country_name(country_region, lang),
            "location": location,
            "carrier": carrier_name,
            "timezones": timezones,
            "formats": formats,
        }
    )
    return result


# ---------------------------------------------------------------------------
# Variantes de formato útiles para buscar en fuentes públicas
# ---------------------------------------------------------------------------


def number_variants(analysis: dict[str, Any]) -> list[dict[str, str]]:
    """Genera representaciones alternativas del número para usarlas en búsquedas."""
    if not analysis.get("parsed"):
        return []
    fmt = analysis.get("formats") or {}
    e164 = fmt.get("e164") or ""
    international = fmt.get("international") or ""
    national = fmt.get("national") or ""
    if not e164:
        return []

    digits = re.sub(r"\D", "", e164)
    nat_digits = re.sub(r"\D", "", national)

    variants: list[dict[str, str]] = []

    def add(label: str, value: str) -> None:
        if value and all(item["value"] != value for item in variants):
            variants.append({"label": label, "value": value})

    add("E.164 (estándar internacional)", e164)
    add("Internacional legible", international)
    add("Nacional", national)
    add("Solo dígitos con prefijo de país", digits)
    add("Prefijo internacional 00", "00" + digits)
    add("Solo dígitos nacional", nat_digits)
    if nat_digits:
        blocks = " ".join(nat_digits[i : i + 3] for i in range(0, len(nat_digits), 3))
        add("Nacional en bloques de 3", blocks)
        dashed = "-".join(nat_digits[i : i + 3] for i in range(0, len(nat_digits), 3))
        add("Nacional con guiones", dashed)
    return variants
