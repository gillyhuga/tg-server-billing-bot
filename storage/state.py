"""JSON-backed persistence for remote agent servers and runtime settings."""

from dataclasses import asdict, dataclass
import json
import logging
import os

logger = logging.getLogger(__name__)


@dataclass
class RemoteServer:
    name: str
    url: str  # e.g. http://100.x.x.x:9100
    secret: str


class ServerRegistry:
    """Stores remote agent servers added via Telegram or config."""

    def __init__(self, file_path: str) -> None:
        self._file_path = file_path
        self._servers: dict[str, RemoteServer] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self._file_path):
            return
        try:
            with open(self._file_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            for item in raw.get("servers", []):
                srv = RemoteServer(
                    name=item["name"],
                    url=item["url"].rstrip("/"),
                    secret=item["secret"],
                )
                self._servers[srv.name.lower()] = srv
        except Exception as exc:
            logger.warning("Failed to load servers from %s: %s", self._file_path, exc)

    def _save(self) -> None:
        parent = os.path.dirname(self._file_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload = {"servers": [asdict(s) for s in self._servers.values()]}
        with open(self._file_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

    def list_servers(self) -> list[RemoteServer]:
        return list(self._servers.values())

    def get(self, name: str) -> RemoteServer | None:
        return self._servers.get(name.strip().lower())

    def add(self, name: str, url: str, secret: str) -> RemoteServer:
        clean_name = name.strip()
        clean_url = url.strip().rstrip("/")
        if not clean_url.startswith(("http://", "https://")):
            clean_url = f"http://{clean_url}"
        srv = RemoteServer(name=clean_name, url=clean_url, secret=secret.strip())
        self._servers[clean_name.lower()] = srv
        self._save()
        return srv

    def remove(self, name: str) -> bool:
        removed = self._servers.pop(name.strip().lower(), None)
        if removed is not None:
            self._save()
            return True
        return False


class RuntimeSettings:
    """Mutable runtime settings editable directly from Telegram menu."""

    def __init__(self, file_path: str, defaults: dict) -> None:
        self._file_path = file_path
        self._data: dict = dict(defaults)
        self._load()

    def _load(self) -> None:
        if not os.path.isfile(self._file_path):
            return
        try:
            with open(self._file_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                self._data.update(saved)
        except Exception as exc:
            logger.warning("Failed to load runtime settings %s: %s", self._file_path, exc)

    def _save(self) -> None:
        parent = os.path.dirname(self._file_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self._file_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2)

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value) -> None:
        self._data[key] = value
        self._save()

    def toggle(self, key: str) -> bool:
        new_val = not bool(self._data.get(key, False))
        self.set(key, new_val)
        return new_val
