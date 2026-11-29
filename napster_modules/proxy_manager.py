import os
import re
import time
import socket
import logging
import threading
import urllib.request
import urllib.error
from urllib.parse import urlparse
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

ALLOWED_SCHEMES = {"http", "https", "socks4", "socks5", "socks5h"}


def mask_proxy_url(proxy_url: str) -> str:
    """Masks embedded credentials (user:pass@) so secrets never appear in logs or Telegram UI."""
    if not proxy_url:
        return ""
    try:
        p = urlparse(proxy_url.strip())
        if not p.scheme or not p.hostname:
            return re.sub(r"://[^/@]+@", "://***:***@", proxy_url.strip())
        auth = "***:***@" if (p.username or p.password) else ""
        port = f":{p.port}" if p.port else ""
        return f"{p.scheme}://{auth}{p.hostname}{port}"
    except Exception:
        return "[proxy-masked]"


def is_valid_proxy_url(proxy_url: str) -> bool:
    try:
        cleaned = (proxy_url or "").strip()
        if not cleaned or any(ch.isspace() for ch in cleaned):
            return False
        p = urlparse(cleaned)
        return p.scheme.lower() in ALLOWED_SCHEMES and bool(p.hostname) and (p.port is None or 1 <= p.port <= 65535)
    except Exception:
        return False


class ProxyManager:
    """
    Production-grade authorized proxy pool manager for Napster Music Bot:
    - Loads ONLY user-authorized proxies from env/file:
        NAPSTER_PROXY_URL, NAPSTER_BACKUP_PROXY_URL, NAPSTER_PROXY_LIST, NAPSTER_PROXY_FILE
    - Supports HTTP, HTTPS, SOCKS4, SOCKS5, SOCKS5H (including authenticated proxies)
    - Masks credentials in all status outputs and logs
    - TTL-cached health checks with latency measurement (ms)
    - Circuit breaker with exponential quarantine (60s -> 180s -> 600s)
    - Selection modes (NAPSTER_PROXY_MODE): fastest (default), round_robin, priority, strict
    - Automatic failover with clean direct fallback unless strict mode is enabled
    """

    def __init__(self, health_ttl: Optional[int] = None):
        self._lock = threading.RLock()
        self.health_ttl = int(os.getenv("NAPSTER_PROXY_TTL", str(health_ttl or 120)))
        self.mode = (os.getenv("NAPSTER_PROXY_MODE", "fastest") or "fastest").strip().lower()
        if self.mode not in ("fastest", "round_robin", "priority", "strict", "auto"):
            self.mode = "fastest"
        if self.mode == "auto":
            self.mode = "fastest"

        self.primary_proxy = os.getenv("NAPSTER_PROXY_URL", "").strip()
        self.backup_proxy = os.getenv("NAPSTER_BACKUP_PROXY_URL", "").strip()
        self.proxy_file = os.getenv("NAPSTER_PROXY_FILE", "").strip()

        self._proxies: List[str] = []
        self._stats: Dict[str, Dict] = {}
        self._rr_index = 0
        self._total_requests = 0
        self._failovers = 0
        self.active_proxy: Optional[str] = None

        self.reload_pool()

    def reload_pool(self) -> int:
        """Reloads authorized proxies from env variables and optional proxy file."""
        candidates: List[str] = []
        for raw in (
            os.getenv("NAPSTER_PROXY_URL", ""),
            os.getenv("NAPSTER_BACKUP_PROXY_URL", ""),
        ):
            if raw.strip():
                candidates.append(raw.strip())

        raw_list = os.getenv("NAPSTER_PROXY_LIST", "")
        if raw_list.strip():
            for item in re.split(r"[\r\n,;]+", raw_list):
                if item.strip():
                    candidates.append(item.strip())

        pfile = os.getenv("NAPSTER_PROXY_FILE", "").strip() or self.proxy_file
        if pfile and os.path.exists(pfile):
            try:
                with open(pfile, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            candidates.append(line)
            except Exception as e:
                logger.warning(f"Failed reading NAPSTER_PROXY_FILE ({pfile}): {e}")

        seen = set()
        valid: List[str] = []
        for c in candidates:
            if c not in seen and is_valid_proxy_url(c):
                seen.add(c)
                valid.append(c)
            elif c not in seen:
                logger.warning(f"Ignoring invalid proxy URL: {mask_proxy_url(c)}")

        with self._lock:
            self._proxies = valid
            self.primary_proxy = valid[0] if len(valid) >= 1 else ""
            self.backup_proxy = valid[1] if len(valid) >= 2 else ""
            for p in valid:
                self._stats.setdefault(p, {
                    "healthy": None,
                    "last_check": 0.0,
                    "latency_ms": None,
                    "failures": 0,
                    "successes": 0,
                    "cooldown_until": 0.0,
                })
            self.active_proxy = valid[0] if valid else None
            return len(valid)

    def check_proxy_health(self, proxy_url: str, test_url: str = "https://www.youtube.com/generate_204", timeout: int = 5) -> bool:
        """Verifies proxy reachability and measures latency in ms."""
        if not is_valid_proxy_url(proxy_url):
            return False

        p = urlparse(proxy_url.strip())
        scheme = p.scheme.lower()
        t0 = time.monotonic()
        ok = False

        try:
            if scheme in ("socks4", "socks5", "socks5h"):
                # TCP reachability check to SOCKS proxy endpoint
                port = p.port or 1080
                with socket.create_connection((p.hostname, port), timeout=timeout):
                    ok = True
            else:
                proxy_handler = urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
                opener = urllib.request.build_opener(proxy_handler)
                req = urllib.request.Request(test_url, headers={"User-Agent": "Mozilla/5.0"})
                with opener.open(req, timeout=timeout) as resp:
                    ok = resp.status in (200, 204, 301, 302, 404)
        except Exception as e:
            logger.warning(f"Proxy health check failed for {mask_proxy_url(proxy_url)}: {e}")
            ok = False

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        now = time.time()
        with self._lock:
            st = self._stats.setdefault(proxy_url, {
                "healthy": None, "last_check": 0.0, "latency_ms": None,
                "failures": 0, "successes": 0, "cooldown_until": 0.0,
            })
            st["last_check"] = now
            st["healthy"] = ok
            if ok:
                st["latency_ms"] = elapsed_ms
                st["failures"] = 0
                st["cooldown_until"] = 0.0
            else:
                st["latency_ms"] = None
        return ok

    def _ensure_checked(self, proxy_url: str, force: bool = False) -> bool:
        now = time.time()
        with self._lock:
            st = self._stats.get(proxy_url)
            if st and not force:
                if st["cooldown_until"] > now:
                    return False
                if st["healthy"] is not None and (now - st["last_check"]) < self.health_ttl:
                    return bool(st["healthy"])
        return self.check_proxy_health(proxy_url)

    def force_health_check_all(self) -> Dict:
        """Runs fresh health checks across all configured proxies and returns summary."""
        self.reload_pool()
        with self._lock:
            pool = list(self._proxies)
        for p in pool:
            self.check_proxy_health(p)
        return self.get_status_summary()

    def report_success(self, proxy_url: Optional[str]) -> None:
        if not proxy_url:
            return
        with self._lock:
            st = self._stats.get(proxy_url)
            if st:
                st["healthy"] = True
                st["failures"] = 0
                st["cooldown_until"] = 0.0
                st["successes"] += 1
                st["last_check"] = time.time()
            self.active_proxy = proxy_url

    def report_failure(self, proxy_url: Optional[str]) -> None:
        if not proxy_url:
            return
        with self._lock:
            st = self._stats.get(proxy_url)
            if st:
                st["failures"] += 1
                st["healthy"] = False
                cooldown = min(600, 60 * (3 ** min(st["failures"] - 1, 2)))
                st["cooldown_until"] = time.time() + cooldown
                self._failovers += 1
                logger.warning(
                    f"Proxy quarantined for {cooldown}s after failure #{st['failures']}: {mask_proxy_url(proxy_url)}"
                )
            if self.active_proxy == proxy_url:
                self.active_proxy = None

    def get_candidate_proxies(self) -> List[Optional[str]]:
        """
        Returns ordered list of healthy proxy URLs to try in sequence.
        Appends None (direct connection fallback) at the end unless mode == 'strict' with configured proxies.
        """
        with self._lock:
            pool = list(self._proxies)
            mode = self.mode

        if not pool:
            self.active_proxy = None
            return [None]

        healthy: List[str] = []
        for p in pool:
            if self._ensure_checked(p):
                healthy.append(p)

        with self._lock:
            self._total_requests += 1
            if mode == "fastest":
                healthy.sort(key=lambda p: (self._stats[p]["latency_ms"] is None, self._stats[p]["latency_ms"] or 999999))
            elif mode == "round_robin" and healthy:
                shift = self._rr_index % len(healthy)
                self._rr_index += 1
                healthy = healthy[shift:] + healthy[:shift]
            # priority / strict keeps configured order

            self.active_proxy = healthy[0] if healthy else None

        candidates: List[Optional[str]] = list(healthy)
        if mode != "strict":
            candidates.append(None)
        return candidates

    def get_working_proxy(self) -> str:
        """Returns best currently healthy proxy URL, or empty string for direct connection."""
        candidates = self.get_candidate_proxies()
        for c in candidates:
            if c:
                return c
        return ""

    def get_ytdlp_proxy_args(self, proxy_url: Optional[str] = None) -> List[str]:
        """Returns yt-dlp CLI arguments for the specified or best working proxy."""
        chosen = proxy_url if proxy_url is not None else self.get_working_proxy()
        if chosen:
            return ["--proxy", chosen]
        return []

    def get_active_masked(self) -> str:
        return mask_proxy_url(self.active_proxy or "")

    def get_status_summary(self) -> Dict:
        now = time.time()
        with self._lock:
            entries = []
            healthy_cnt = 0
            quarantined_cnt = 0
            for p in self._proxies:
                st = self._stats.get(p, {})
                in_cd = (st.get("cooldown_until", 0.0) > now)
                is_ok = bool(st.get("healthy")) and not in_cd
                if is_ok:
                    healthy_cnt += 1
                if in_cd:
                    quarantined_cnt += 1
                entries.append({
                    "proxy": mask_proxy_url(p),
                    "healthy": is_ok,
                    "quarantined_sec": max(0, int(st.get("cooldown_until", 0.0) - now)),
                    "latency_ms": st.get("latency_ms"),
                    "successes": st.get("successes", 0),
                    "failures": st.get("failures", 0),
                })

            active_lat = None
            if self.active_proxy and self.active_proxy in self._stats:
                active_lat = self._stats[self.active_proxy].get("latency_ms")

            return {
                "configured_count": len(self._proxies),
                "healthy_count": healthy_cnt,
                "quarantined_count": quarantined_cnt,
                "mode": self.mode,
                "active_masked": mask_proxy_url(self.active_proxy or ""),
                "active_latency_ms": active_lat,
                "total_requests": self._total_requests,
                "failovers": self._failovers,
                "entries": entries,
            }
