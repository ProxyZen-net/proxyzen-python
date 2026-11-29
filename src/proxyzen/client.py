"""ProxyZen API client. Standard library only, no dependencies.

Docs: https://proxyzen.net/en/api
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, List, Optional

DEFAULT_BASE_URL = "https://proxyzen.net/api/v1"


class ProxyZenError(Exception):
    """API error: HTTP status, machine-readable code and human-readable message."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message


class ProxyZen:
    """Client for https://proxyzen.net/api/v1.

    >>> pz = ProxyZen("pz_...")          # or set PROXYZEN_KEY
    >>> pz.balance()
    """

    def __init__(self, api_key: Optional[str] = None, base_url: str = DEFAULT_BASE_URL,
                 timeout: float = 60, lang: Optional[str] = None):
        self.api_key = api_key or os.environ.get("PROXYZEN_KEY")
        if not self.api_key:
            raise ValueError("API key required: pass api_key or set PROXYZEN_KEY "
                             "(create one at https://proxyzen.net/cabinet/api)")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.lang = lang

    # --- low level -------------------------------------------------------

    def request(self, method: str, path: str, params: Optional[Dict[str, Any]] = None,
                body: Optional[Dict[str, Any]] = None) -> Any:
        url = self.base_url + path
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if self.lang:
            params.setdefault("lang", self.lang)
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "proxyzen-python/0.1.0",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode() or "null")
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            try:
                err = json.loads(raw).get("error", {})
            except ValueError:
                err = {}
            raise ProxyZenError(e.code, err.get("code", "http_error"), err.get("message", raw[:200])) from None

    # --- account ---------------------------------------------------------

    def balance(self) -> Dict[str, Any]:
        """Account balance."""
        return self.request("GET", "/balance")

    # --- IPv4 / IPv6 -----------------------------------------------------

    def countries(self) -> List[Dict[str, Any]]:
        """Countries with the number of available IPv4/IPv6 addresses."""
        return self.request("GET", "/countries")["data"]

    def prices(self, country: str, type: str = "ipv4") -> Any:
        """Prices per IP for each rental period. type: 'ipv4' or 'ipv6'."""
        return self.request("GET", "/prices", {"country": country.upper(), "type": type})["data"]

    def buy(self, country: str, quantity: int, days: int, type: str = "ipv4",
            auto_renew: Optional[bool] = None) -> Dict[str, Any]:
        """Buy private proxies. Spends money from the balance. Returns the order with its proxies."""
        body: Dict[str, Any] = {"country": country.upper(), "type": type, "quantity": quantity, "days": days}
        if auto_renew is not None:
            body["auto_renew"] = auto_renew
        return self.request("POST", "/orders", body=body)

    def order(self, order_id: int) -> Dict[str, Any]:
        """Order details."""
        return self.request("GET", f"/orders/{int(order_id)}")

    def proxies(self, status: Optional[str] = None, type: Optional[str] = None,
                country: Optional[str] = None, order_id: Optional[int] = None,
                per_page: int = 100, page: int = 1) -> Dict[str, Any]:
        """One page of your proxies: {'data': [...], 'meta': {...}}.
        status: 'active', 'grace', 'expired' or 'all' (default: renewable ones)."""
        return self.request("GET", "/proxies", {
            "status": status, "type": type, "country": country.upper() if country else None,
            "order_id": order_id, "per_page": per_page, "page": page,
        })

    def iter_proxies(self, **filters: Any) -> Iterable[Dict[str, Any]]:
        """All your proxies across pages."""
        page = 1
        while True:
            res = self.proxies(page=page, **filters)
            yield from res["data"]
            if page >= res["meta"]["last_page"]:
                break
            page += 1

    def renew(self, ids: List[int], days: int) -> Dict[str, Any]:
        """Renew proxies by id. Spends money from the balance."""
        return self.request("POST", "/proxies/renew", body={"ids": list(ids), "days": days})

    def set_auto_renew(self, proxy_id: int, enabled: bool) -> Dict[str, Any]:
        """Turn auto-renewal on or off for a proxy."""
        return self.request("POST", f"/proxies/{int(proxy_id)}/auto-renew", body={"enabled": enabled})

    # --- residential / mobile (per GB) -----------------------------------

    def traffic_products(self) -> Any:
        """Residential and mobile traffic prices."""
        return self.request("GET", "/traffic/products")["data"]

    def traffic_countries(self, type: str = "residential") -> Any:
        """Countries available for 'residential' or 'mobile' traffic."""
        return self.request("GET", "/traffic/countries", {"type": type})["data"]

    def traffic_country(self, code: str, type: str = "residential") -> Dict[str, Any]:
        """Regions and cities of a country for residential or mobile traffic."""
        return self.request("GET", f"/traffic/countries/{code.upper()}", {"type": type})

    def buy_traffic(self, gb: int, type: str = "residential") -> Dict[str, Any]:
        """Buy residential or mobile traffic in GB. Spends money. Traffic never expires."""
        return self.request("POST", "/traffic/orders", body={"type": type, "gb": gb})

    def traffic_plans(self) -> List[Dict[str, Any]]:
        """Your traffic plans with username, password, host, ports and remaining GB."""
        return self.request("GET", "/traffic/plans")["data"]

    def reset_traffic_password(self, type: str = "residential") -> Dict[str, Any]:
        """Generate a new password for the residential or mobile plan."""
        return self.request("POST", f"/traffic/plans/{type}/reset-password")

    # --- helpers ---------------------------------------------------------

    @staticmethod
    def proxy_url(proxy: Dict[str, Any], scheme: str = "http") -> str:
        """Build 'http://login:password@host:port' (or socks5://) from a proxy returned by the API."""
        port = proxy.get("socks5_port") if scheme.startswith("socks") else proxy.get("http_port")
        user = urllib.parse.quote(str(proxy["login"]), safe="")
        pwd = urllib.parse.quote(str(proxy["password"]), safe="")
        return f"{scheme}://{user}:{pwd}@{proxy['host']}:{port}"
