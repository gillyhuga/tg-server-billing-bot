"""Host security monitoring (SSH auth.log), IP source lookup, and iptables auto-blocking."""

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
import ipaddress
import json
import logging
import os
import re
import subprocess
import time
import urllib.request

logger = logging.getLogger(__name__)

# Patterns for Ubuntu/Debian /var/log/auth.log
RE_FAILED_PASSWORD = re.compile(
    r"Failed (?:password|publickey) for (?:invalid user )?(?P<user>\S+) from (?P<ip>[0-9a-fA-F:.]+)"
)
RE_INVALID_USER = re.compile(
    r"Invalid user (?P<user>\S+) from (?P<ip>[0-9a-fA-F:.]+)"
)
RE_AUTH_FAILURE = re.compile(
    r"authentication failure;.*rhost=(?P<ip>[0-9a-fA-F:.]+)(?:.*user=(?P<user>\S+))?"
)
RE_CONN_CLOSED_PREAUTH = re.compile(
    r"Connection closed by (?:authenticating|invalid) user (?P<user>\S+) (?P<ip>[0-9a-fA-F:.]+)"
)
RE_MAX_AUTH = re.compile(
    r"maximum authentication attempts exceeded for (?:invalid user )?(?P<user>\S+) from (?P<ip>[0-9a-fA-F:.]+)"
)
RE_ACCEPTED_LOGIN = re.compile(
    r"Accepted (?P<method>\S+) for (?P<user>\S+) from (?P<ip>[0-9a-fA-F:.]+) port (?P<port>\d+)"
)


@dataclass
class SecurityEvent:
    kind: str  # "blocked", "ssh_login"
    ip: str
    source_service: str
    target_user: str
    details: str
    ip_origin: str
    blocked_ok: bool = False
    block_error: str = ""
    attempts: int = 0


def is_valid_ip(ip_str: str) -> bool:
    try:
        ipaddress.ip_address(ip_str)
        return True
    except ValueError:
        return False


def is_private_or_loopback(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        return ip_obj.is_loopback or ip_obj.is_private or ip_obj.is_link_local
    except ValueError:
        return False


_KNOWN_CLOUD_HINTS = (
    ("google", "Google Cloud (GCP)"),
    ("oracle", "Oracle Cloud (OCI)"),
    ("amazon", "AWS"),
    ("aws", "AWS"),
    ("microsoft", "Microsoft Azure"),
    ("azure", "Microsoft Azure"),
    ("digitalocean", "DigitalOcean"),
    ("hetzner", "Hetzner"),
    ("vultr", "Vultr"),
    ("choopa", "Vultr / Choopa"),
    ("linode", "Linode / Akamai"),
    ("akamai", "Akamai / Linode"),
    ("ovh", "OVHcloud"),
    ("alibaba", "Alibaba Cloud"),
    ("aliyun", "Alibaba Cloud"),
    ("tencent", "Tencent Cloud"),
    ("contabo", "Contabo"),
    ("cloudflare", "Cloudflare"),
    ("scaleway", "Scaleway"),
    ("upcloud", "UpCloud"),
)


def _detect_attacker_cloud(isp: str, org: str, asn: str, reverse: str) -> str:
    combined = f"{isp} {org} {asn} {reverse}".lower()
    for needle, label in _KNOWN_CLOUD_HINTS:
        if needle in combined:
            return label
    return ""


def lookup_ip_source(ip_str: str) -> str:
    """Lookup attacker geolocation, cloud/VPS provider, ASN, and network type."""
    if is_private_or_loopback(ip_str):
        return "Local / Private Network"
    url = f"http://ip-api.com/json/{ip_str}?fields=status,country,city,isp,org,as,hosting,proxy,reverse"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "tg-monitor-bot/1.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if data.get("status") == "success":
            loc_parts = [p for p in [data.get("city"), data.get("country")] if p]
            loc = ", ".join(loc_parts) if loc_parts else "Unknown"
            isp = (data.get("isp") or "").strip()
            org = (data.get("org") or "").strip()
            asn = (data.get("as") or "").strip()
            reverse = (data.get("reverse") or "").strip()

            provider = org or isp or "Unknown ISP"
            cloud_tag = _detect_attacker_cloud(isp, org, asn, reverse)

            net_flags = []
            if data.get("hosting"):
                net_flags.append("VPS/Datacenter")
            if data.get("proxy"):
                net_flags.append("VPN/Proxy")
            if not net_flags:
                net_flags.append("ISP/Residential")
            flags_str = ", ".join(net_flags)

            source_label = f"{cloud_tag} — {provider}" if cloud_tag and cloud_tag.lower() not in provider.lower() else provider
            asn_short = asn.split()[0] if asn else ""
            if asn_short:
                source_label = f"{source_label} ({asn_short})"

            result = f"{loc} | {source_label} [{flags_str}]"
            if reverse:
                result += f" | rDNS: {reverse}"
            return result
    except Exception:
        pass
    return "Unknown (lookup failed)"


class FirewallManager:
    """Manages blocked IPs (with automatic TTL expiry) and whitelist via iptables + JSON state."""

    def __init__(
        self,
        state_path: str,
        initial_whitelist: tuple[str, ...] = (),
        ban_duration_sec: int = 86400,
    ) -> None:
        self._state_path = state_path
        self._ban_duration_sec = max(0, int(ban_duration_sec))
        self._blocked: dict[str, dict] = {}
        self._whitelist: set[str] = {"127.0.0.1", "::1"} | set(initial_whitelist)
        self._load_state()
        self.cleanup_expired_blocks()
        self._reapply_saved_blocks()

    @property
    def ban_duration_sec(self) -> int:
        return self._ban_duration_sec

    def _load_state(self) -> None:
        if not os.path.isfile(self._state_path):
            return
        try:
            with open(self._state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._blocked = data.get("blocked", {})
            self._whitelist |= set(data.get("whitelist", []))
            # Backfill expires_ts for legacy entries created before TTL was added
            if self._ban_duration_sec > 0:
                now = int(time.time())
                updated = False
                for info in self._blocked.values():
                    if "expires_ts" not in info:
                        info["expires_ts"] = now + self._ban_duration_sec
                        updated = True
                if updated:
                    self._save_state()
        except Exception as exc:
            logger.warning("Failed to load security state %s: %s", self._state_path, exc)

    def _save_state(self) -> None:
        parent = os.path.dirname(self._state_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload = {
            "blocked": self._blocked,
            "whitelist": sorted(self._whitelist),
        }
        try:
            with open(self._state_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
        except Exception as exc:
            logger.warning("Failed to save security state %s: %s", self._state_path, exc)

    def _ipt_cmd(self, ip_str: str) -> str:
        ip_obj = ipaddress.ip_address(ip_str)
        return "ip6tables" if ip_obj.version == 6 else "iptables"

    def _run_iptables(self, args: list[str]) -> tuple[bool, str]:
        try:
            res = subprocess.run(args, capture_output=True, text=True, timeout=5)
            if res.returncode == 0:
                return True, ""
            return False, (res.stderr or res.stdout or "iptables error").strip()
        except FileNotFoundError:
            return False, "iptables not found"
        except Exception as exc:
            return False, str(exc)

    def _is_rule_present(self, ip_str: str) -> bool:
        cmd = self._ipt_cmd(ip_str)
        ok, _ = self._run_iptables([cmd, "-C", "INPUT", "-s", ip_str, "-j", "DROP"])
        return ok

    def _reapply_saved_blocks(self) -> None:
        for ip_str in list(self._blocked.keys()):
            if is_valid_ip(ip_str) and not self._is_rule_present(ip_str):
                cmd = self._ipt_cmd(ip_str)
                self._run_iptables([cmd, "-I", "INPUT", "1", "-s", ip_str, "-j", "DROP"])

    def cleanup_expired_blocks(self) -> list[str]:
        """Remove iptables DROP rules for IPs whose ban duration has elapsed."""
        now = int(time.time())
        expired: list[str] = []
        for ip_str, info in list(self._blocked.items()):
            exp = int(info.get("expires_ts") or 0)
            if exp > 0 and now >= exp:
                expired.append(ip_str)

        removed: list[str] = []
        for ip_str in expired:
            ok, _ = self.unblock_ip(ip_str)
            if ok:
                removed.append(ip_str)
        if removed:
            logger.info("Auto-unblocked %d expired IP(s): %s", len(removed), ", ".join(removed))
        return removed

    def is_whitelisted(self, ip_str: str) -> bool:
        return ip_str in self._whitelist or is_private_or_loopback(ip_str)

    def is_blocked(self, ip_str: str) -> bool:
        return ip_str in self._blocked

    def add_whitelist(self, ip_str: str) -> tuple[bool, str]:
        if not is_valid_ip(ip_str):
            return False, "Invalid IP address format."
        self._whitelist.add(ip_str)
        if ip_str in self._blocked:
            self.unblock_ip(ip_str)
        self._save_state()
        return True, f"Added {ip_str} to whitelist."

    def block_ip(self, ip_str: str, reason: str, source: str = "manual", ip_origin: str = "") -> tuple[bool, str]:
        if not is_valid_ip(ip_str):
            return False, "Invalid IP address format."
        if self.is_whitelisted(ip_str):
            return False, f"IP {ip_str} is whitelisted or private; skipped."

        if not self._is_rule_present(ip_str):
            cmd = self._ipt_cmd(ip_str)
            ok, err = self._run_iptables([cmd, "-I", "INPUT", "1", "-s", ip_str, "-j", "DROP"])
            if not ok:
                return False, err

        now_ts = int(time.time())
        expires_ts = (now_ts + self._ban_duration_sec) if self._ban_duration_sec > 0 else 0
        self._blocked[ip_str] = {
            "reason": reason,
            "source": source,
            "origin": ip_origin or lookup_ip_source(ip_str),
            "blocked_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "blocked_ts": now_ts,
            "expires_ts": expires_ts,
        }
        self._save_state()
        ttl_note = f" ({format_duration(self._ban_duration_sec)})" if self._ban_duration_sec > 0 else " (permanent)"
        return True, f"Blocked {ip_str} via iptables{ttl_note}."

    def unblock_ip(self, ip_str: str) -> tuple[bool, str]:
        if not is_valid_ip(ip_str):
            return False, "Invalid IP address format."

        cmd = self._ipt_cmd(ip_str)
        removed_any = False
        while self._is_rule_present(ip_str):
            ok, err = self._run_iptables([cmd, "-D", "INPUT", "-s", ip_str, "-j", "DROP"])
            if not ok:
                return False, err
            removed_any = True

        was_tracked = self._blocked.pop(ip_str, None) is not None
        self._save_state()
        if removed_any or was_tracked:
            return True, f"Unblocked {ip_str}."
        return False, f"IP {ip_str} is not currently blocked."

    def list_blocked(self) -> dict[str, dict]:
        self.cleanup_expired_blocks()
        return dict(self._blocked)

    def list_whitelist(self) -> list[str]:
        return sorted(self._whitelist)


def format_duration(seconds: int) -> str:
    if seconds <= 0:
        return "Permanent"
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    if hours and minutes:
        return f"{hours}h {minutes}m"
    if hours:
        return f"{hours}h"
    return f"{max(1, minutes)}m"


def format_remaining_ban(info: dict) -> str:
    exp = int(info.get("expires_ts") or 0)
    if exp <= 0:
        return "permanent"
    rem = max(0, exp - int(time.time()))
    return f"{format_duration(rem)} left"


class AuthLogMonitor:
    """Incrementally tails Linux auth.log for SSH brute-force spam and successful logins."""

    def __init__(
        self,
        log_path: str,
        firewall: FirewallManager,
        max_attempts: int = 5,
        window_sec: int = 300,
        alert_ssh_login: bool = True,
    ) -> None:
        self._log_path = log_path
        self._firewall = firewall
        self._max_attempts = max_attempts
        self._window_sec = window_sec
        self._alert_ssh_login = alert_ssh_login

        self._inode: int | None = None
        self._offset: int = 0
        self._failed_hits: dict[str, deque[float]] = defaultdict(deque)
        self._initialized = False

    def set_alert_ssh_login(self, enabled: bool) -> None:
        self._alert_ssh_login = enabled

    def _init_position(self) -> None:
        """Start at EOF so historical log lines do not trigger false alerts on startup."""
        if not os.path.isfile(self._log_path):
            return
        try:
            st = os.stat(self._log_path)
            self._inode = st.st_ino
            self._offset = st.st_size
            self._initialized = True
        except OSError as exc:
            logger.warning("Cannot stat auth log %s: %s", self._log_path, exc)

    def poll_events(self) -> list[SecurityEvent]:
        if not os.path.isfile(self._log_path):
            return []

        if not self._initialized:
            self._init_position()
            return []

        events: list[SecurityEvent] = []
        try:
            st = os.stat(self._log_path)
            if self._inode != st.st_ino or st.st_size < self._offset:
                # Log rotated or truncated
                self._inode = st.st_ino
                self._offset = 0

            with open(self._log_path, "r", encoding="utf-8", errors="ignore") as f:
                f.seek(self._offset)
                lines = f.readlines()
                self._offset = f.tell()
        except OSError as exc:
            logger.warning("Error reading %s: %s", self._log_path, exc)
            return []

        now = time.time()
        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                continue

            # 1. Check successful SSH login (intrusion visibility)
            if self._alert_ssh_login:
                m_login = RE_ACCEPTED_LOGIN.search(line)
                if m_login:
                    ip = m_login.group("ip")
                    user = m_login.group("user")
                    method = m_login.group("method")
                    events.append(
                        SecurityEvent(
                            kind="ssh_login",
                            ip=ip,
                            source_service=f"SSH ({os.path.basename(self._log_path)})",
                            target_user=user,
                            details=f"Authenticated via {method}",
                            ip_origin=lookup_ip_source(ip),
                        )
                    )
                    continue

            # 2. Check failed SSH auth / brute-force / scanner spam
            matched = None
            reason_label = ""
            for regex, label in (
                (RE_FAILED_PASSWORD, "SSH Failed Password"),
                (RE_INVALID_USER, "SSH Invalid User"),
                (RE_MAX_AUTH, "SSH Max Auth Exceeded"),
                (RE_CONN_CLOSED_PREAUTH, "SSH Pre-Auth Spam"),
                (RE_AUTH_FAILURE, "PAM Auth Failure"),
            ):
                m = regex.search(line)
                if m:
                    matched = m
                    reason_label = label
                    break

            if not matched:
                continue

            ip = matched.group("ip")
            user = matched.groupdict().get("user") or "unknown"
            if not is_valid_ip(ip) or self._firewall.is_whitelisted(ip) or self._firewall.is_blocked(ip):
                continue

            hits = self._failed_hits[ip]
            hits.append(now)
            while hits and (now - hits[0] > self._window_sec):
                hits.popleft()

            if len(hits) >= self._max_attempts:
                count = len(hits)
                hits.clear()
                origin = lookup_ip_source(ip)
                ok, err = self._firewall.block_ip(
                    ip,
                    reason=f"{reason_label} ({count}x/{self._window_sec}s, user={user})",
                    source=f"SSH ({os.path.basename(self._log_path)})",
                    ip_origin=origin,
                )
                events.append(
                    SecurityEvent(
                        kind="blocked",
                        ip=ip,
                        source_service=f"SSH ({os.path.basename(self._log_path)})",
                        target_user=user,
                        details=reason_label,
                        ip_origin=origin,
                        blocked_ok=ok,
                        block_error="" if ok else err,
                        attempts=count,
                    )
                )

        return events
