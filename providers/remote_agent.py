"""HTTP client for Master bot to communicate with remote Agent servers."""

import json
import urllib.error
import urllib.request
from storage.state import RemoteServer


class RemoteAgentError(Exception):
    pass


def _request(server: RemoteServer, method: str, path: str, body: dict | None = None, timeout: int = 8) -> dict:
    url = f"{server.url}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "X-Agent-Secret": server.secret,
        "Content-Type": "application/json",
        "User-Agent": "tg-monitor-master/1.0",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore").strip()
        raise RemoteAgentError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
    except Exception as exc:
        raise RemoteAgentError(str(exc)) from exc


def ping_agent(server: RemoteServer) -> tuple[bool, str]:
    try:
        data = _request(server, "GET", "/health", timeout=5)
        return True, data.get("server_name", server.name)
    except RemoteAgentError as exc:
        return False, str(exc)


def fetch_remote_status(server: RemoteServer) -> str:
    data = _request(server, "GET", "/status")
    return data.get("html", "Data status kosong.")


def fetch_remote_metrics(server: RemoteServer) -> dict:
    return _request(server, "GET", "/metrics", timeout=8)


def fetch_remote_top(server: RemoteServer) -> str:
    data = _request(server, "GET", "/top")
    return data.get("html", "Data top kosong.")


def fetch_remote_security(server: RemoteServer) -> str:
    data = _request(server, "GET", "/security")
    return data.get("html", "Data security kosong.")


def remote_block_ip(server: RemoteServer, ip: str, reason: str) -> tuple[bool, str]:
    data = _request(server, "POST", "/block", {"ip": ip, "reason": reason})
    return bool(data.get("ok")), str(data.get("message", ""))


def remote_unblock_ip(server: RemoteServer, ip: str) -> tuple[bool, str]:
    data = _request(server, "POST", "/unblock", {"ip": ip})
    return bool(data.get("ok")), str(data.get("message", ""))


def get_agent_info(server: RemoteServer) -> dict:
    return _request(server, "GET", "/health", timeout=5)


def remote_whitelist_ip(server: RemoteServer, ip: str) -> tuple[bool, str]:
    data = _request(server, "POST", "/whitelist", {"ip": ip})
    return bool(data.get("ok")), str(data.get("message", ""))


def remote_shutdown(server: RemoteServer, reason: str = "Billing Guard") -> tuple[bool, str]:
    data = _request(server, "POST", "/shutdown", {"reason": reason}, timeout=8)
    return bool(data.get("ok")), str(data.get("message", ""))


def remote_reboot(server: RemoteServer, reason: str = "Manual Telegram Reboot") -> tuple[bool, str]:
    data = _request(server, "POST", "/reboot", {"reason": reason}, timeout=8)
    return bool(data.get("ok")), str(data.get("message", ""))
