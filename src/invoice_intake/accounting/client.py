
from __future__ import annotations

from typing import Any

import requests

from invoice_intake.config import get_settings


class AccountingAPIError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        response: Any = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.response = response


class AccountingClient:
    """HTTP client for the original assessment accounting API."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 10.0,
    ):
        settings = get_settings()
        self.base_url = (
            base_url or str(settings.accounting_api_base_url)
        ).rstrip("/")
        self.api_key = api_key or settings.accounting_api_key
        self.timeout = timeout

    @property
    def headers(self) -> dict[str, str]:
        return {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        try:
            response = requests.request(
                method,
                f"{self.base_url}{path}",
                headers=self.headers,
                json=json_body,
                timeout=self.timeout,
            )

            try:
                payload = response.json()
            except ValueError:
                payload = response.text

            if not response.ok:
                detail = payload

                if isinstance(payload, dict):
                    error = payload.get("error")

                    if isinstance(error, dict):
                        code = error.get("code", "API_ERROR")
                        message = error.get("message", "Unknown API error")
                        details = error.get("details")

                        detail = f"{code}: {message}"
                        if details is not None:
                            detail += f" (details: {details})"

                raise AccountingAPIError(
                    (
                        f"Accounting API {method} {path} failed "
                        f"(HTTP {response.status_code}): {detail}"
                    ),
                    status_code=response.status_code,
                    response=payload,
                )

            if not isinstance(payload, dict):
                raise AccountingAPIError(
                    "Accounting API returned a response that was not a JSON object.",
                    status_code=response.status_code,
                    response=payload,
                )

            if payload.get("success") is not True:
                error = payload.get("error")
                if isinstance(error, dict):
                    code = error.get("code", "API_ERROR")
                    message = error.get("message", "Unknown API error")
                    details = error.get("details")

                    detail = f"{code}: {message}"
                    if details is not None:
                        detail += f" (details: {details})"
                else:
                    detail = error or "The API did not report success."

                raise AccountingAPIError(
                    f"Accounting API {method} {path} failed: {detail}",
                    status_code=response.status_code,
                    response=payload,
                )

            if "data" not in payload:
                raise AccountingAPIError(
                    "Accounting API success response did not contain a data field.",
                    status_code=response.status_code,
                    response=payload,
                )

            return payload["data"]

        except AccountingAPIError:
            raise
        except requests.RequestException as exc:
            raise AccountingAPIError(
                f"Could not {method} {path} on accounting API: {exc}"
            ) from exc

    def _get(self, path: str) -> Any:
        return self._request("GET", path)

    def get_partners(self) -> list[dict[str, Any]]:
        data = self._get("/partners")
        return _as_records(data, ("partners",))

    def get_invoices(self) -> list[dict[str, Any]]:
        data = self._get("/invoices")
        return _as_records(data, ("invoices",))

    def create_invoice(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = self._request(
            "POST",
            "/invoices",
            json_body=payload,
        )

        if isinstance(data, dict):
            return data

        raise AccountingAPIError(
            "Accounting API returned an unexpected invoice response shape.",
            response=data,
        )


def _as_records(
    payload: Any,
    keys: tuple[str, ...],
) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [
            item for item in payload
            if isinstance(item, dict)
        ]

    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)

            if isinstance(value, list):
                return [
                    item for item in value
                    if isinstance(item, dict)
                ]

    raise AccountingAPIError(
        "Accounting API returned an unexpected list response shape.",
        response=payload,
    )
