"""Consultas opcionales a APIs públicas de validación de números.

Cada proveedor necesita su propia clave API (plan gratuito o de pago) y se
consulta únicamente si la persona usuaria la ha configurado. No hay scraping
ni evasión de límites: una petición por número y proveedor.
"""

from __future__ import annotations

from typing import Any, Callable

import requests

USER_AGENT = "numero-osint/1.0 (herramienta OSINT pasiva)"
DEFAULT_TIMEOUT = 12.0


class ProviderError(Exception):
    """Error devuelto por la API del proveedor o respuesta inesperada."""


def _get_json(url: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
    response = requests.get(
        url,
        params=params,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    if response.status_code >= 400:
        detail = ""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict):
                    detail = err.get("info") or err.get("type") or ""
                elif isinstance(err, str):
                    detail = err
                detail = detail or payload.get("message") or ""
        except ValueError:
            detail = response.text[:200]
        raise ProviderError(f"HTTP {response.status_code}" + (f": {detail}" if detail else ""))
    try:
        data = response.json()
    except ValueError as exc:
        raise ProviderError(f"Respuesta no JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ProviderError("Respuesta JSON inesperada (no es un objeto).")
    return data


# ---------------------------------------------------------------------------
# Proveedores
# ---------------------------------------------------------------------------


def lookup_numverify(number: str, key: str, timeout: float) -> dict[str, Any]:
    data = _get_json(
        "https://apilayer.net/api/validate",
        {"access_key": key, "number": number, "format": 1},
        timeout,
    )
    err = data.get("error")
    if err:
        if isinstance(err, dict):
            raise ProviderError(f"{err.get('type', 'error')}: {err.get('info', '')}".strip())
        raise ProviderError(str(err))
    if data.get("success") is False:
        raise ProviderError("La API respondió success=false.")
    summary = {
        "valid": data.get("valid"),
        "number": data.get("international_format") or data.get("number"),
        "country": data.get("country_name"),
        "location": data.get("location"),
        "carrier": data.get("carrier"),
        "line_type": data.get("line_type"),
    }
    return {"summary": {k: v for k, v in summary.items() if v not in (None, "")}, "raw": data}


def lookup_veriphone(number: str, key: str, timeout: float) -> dict[str, Any]:
    data = _get_json(
        "https://api.veriphone.io/v2/verify",
        {"phone": number, "key": key},
        timeout,
    )
    if data.get("status") not in (None, "success"):
        raise ProviderError(str(data.get("error") or f"status={data.get('status')}"))
    summary = {
        "valid": data.get("phone_valid"),
        "number": data.get("e164") or data.get("international_number"),
        "country": data.get("country"),
        "location": data.get("phone_region"),
        "carrier": data.get("carrier"),
        "line_type": data.get("phone_type"),
    }
    return {"summary": {k: v for k, v in summary.items() if v not in (None, "")}, "raw": data}


def lookup_abstractapi(number: str, key: str, timeout: float) -> dict[str, Any]:
    data = _get_json(
        "https://phonevalidation.abstractapi.com/v1/",
        {"api_key": key, "phone": number},
        timeout,
    )
    if data.get("error") or (data.get("message") and not data.get("phone")):
        raise ProviderError(str(data.get("message") or data.get("error")))
    country = data.get("country") if isinstance(data.get("country"), dict) else {}
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    summary = {
        "valid": data.get("valid"),
        "number": fmt.get("international") or data.get("phone"),
        "country": country.get("name") or data.get("country"),
        "location": data.get("location"),
        "carrier": data.get("carrier"),
        "line_type": data.get("type"),
    }
    return {"summary": {k: v for k, v in summary.items() if v not in (None, "")}, "raw": data}


# ---------------------------------------------------------------------------
# Registro de proveedores
# ---------------------------------------------------------------------------

PROVIDERS: dict[str, dict[str, Any]] = {
    "numverify": {
        "label": "Numverify",
        "env": "NUMVERIFY_API_KEY",
        "flag": "--numverify-key",
        "free": "Plan gratuito: ~100 consultas/mes",
        "docs": "https://numverify.com",
        "lookup": lookup_numverify,
    },
    "veriphone": {
        "label": "Veriphone",
        "env": "VERIPHONE_API_KEY",
        "flag": "--veriphone-key",
        "free": "Plan gratuito: ~1.000 consultas/mes",
        "docs": "https://veriphone.io",
        "lookup": lookup_veriphone,
    },
    "abstractapi": {
        "label": "AbstractAPI Phone Validation",
        "env": "ABSTRACTAPI_KEY",
        "flag": "--abstractapi-key",
        "free": "Plan gratuito: ~100-250 consultas/mes",
        "docs": "https://www.abstractapi.com/api/phone-validation-api",
        "lookup": lookup_abstractapi,
    },
}


def run_online(
    number_e164: str,
    keys: dict[str, str],
    timeout: float = DEFAULT_TIMEOUT,
) -> list[dict[str, Any]]:
    """Consulta todos los proveedores con clave configurada.

    Devuelve una lista de resultados normalizados; los errores se capturan y
    se devuelven en el campo ``error`` sin interrumpir el resto de consultas.
    """
    results: list[dict[str, Any]] = []
    for name, meta in PROVIDERS.items():
        key = (keys or {}).get(name)
        if not key:
            continue
        base = {"provider": name, "label": meta["label"]}
        lookup: Callable[[str, str, float], dict[str, Any]] = meta["lookup"]
        try:
            payload = lookup(number_e164, key, timeout)
            results.append(
                {
                    **base,
                    "ok": True,
                    "summary": payload.get("summary") or {},
                    "raw": payload.get("raw") or {},
                }
            )
        except ProviderError as exc:
            results.append({**base, "ok": False, "error": str(exc)})
        except requests.Timeout:
            results.append(
                {**base, "ok": False, "error": f"Tiempo de espera agotado ({timeout:g}s)."}
            )
        except requests.RequestException as exc:
            results.append({**base, "ok": False, "error": f"Error de red: {exc}"})
        except Exception as exc:  # salvaguarda defensiva
            results.append({**base, "ok": False, "error": f"Error inesperado: {exc}"})
    return results
