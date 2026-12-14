"""Task 3 tests: SSRF IP resolution checks and manual redirect hop limits."""

import socket
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import EnrichRequest, EnrichmentMode
from gtm_enrichment.tiers.tier1_deterministic import _fetch_page, resolve_and_check_host


def _fake_getaddrinfo(ip_addr: str):
    family = socket.AF_INET6 if ":" in ip_addr else socket.AF_INET
    def _resolver(host, port, *args, **kwargs):
        return [(family, socket.SOCK_STREAM, 6, "", (ip_addr, 0))]
    return _resolver


def test_blocks_private_loopback_linklocal_and_ipv6():
    for bad_ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1"):
        with patch("gtm_enrichment.tiers.tier1_deterministic.socket.getaddrinfo", side_effect=_fake_getaddrinfo(bad_ip)):
            assert resolve_and_check_host("evil.example.com") is False


async def test_orchestrator_reports_ssrf_blocked_in_telemetry(tmp_path):
    orch = EnrichmentOrchestrator(settings=Settings(cache_db_path=str(tmp_path / "ssrf.db")))
    with patch("gtm_enrichment.tiers.tier1_deterministic.socket.getaddrinfo", side_effect=_fake_getaddrinfo("169.254.169.254")):
        res = await orch.enrich(
            EnrichRequest(domain="rebind.example.com", mode=EnrichmentMode.FAST),
            task_id="task_ssrf",
        )
    assert res.telemetry.llm_error == "ssrf_blocked"
    assert res.record.domain_reachable is None


async def test_redirect_to_metadata_ip_blocked():
    def _hop_resolver(host, port, *args, **kwargs):
        if host == "public.example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))]

    redirect_resp = MagicMock(spec=httpx.Response)
    redirect_resp.status_code = 302
    redirect_resp.headers = {"location": "http://169.254.169.254/latest/meta-data/"}

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(return_value=redirect_resp)

    with patch("gtm_enrichment.tiers.tier1_deterministic.socket.getaddrinfo", side_effect=_hop_resolver):
        url, text, meta, blocked = await _fetch_page(client, "https://public.example.com")

    assert blocked is True
    assert text is None
    assert client.get.call_count == 1


async def test_normal_public_redirect_is_followed():
    def _public_resolver(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    r1 = MagicMock(spec=httpx.Response)
    r1.status_code = 301
    r1.headers = {"location": "https://www.public.example.com/home"}

    r2 = MagicMock(spec=httpx.Response)
    r2.status_code = 200
    r2.url = "https://www.public.example.com/home"
    r2.headers = {"content-type": "text/html"}
    r2.text = "<html><title>Public Co</title><body>Hello world</body></html>"

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(side_effect=[r1, r2])

    with patch("gtm_enrichment.tiers.tier1_deterministic.socket.getaddrinfo", side_effect=_public_resolver):
        url, text, meta, blocked = await _fetch_page(client, "https://public.example.com")

    assert blocked is False
    assert meta["title"] == "Public Co"
    assert client.get.call_count == 2


async def test_redirect_loop_and_fourth_hop_stopped():
    def _public_resolver(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    hop1 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://b.example.com"})
    hop2 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://c.example.com"})
    hop3 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://d.example.com"})
    hop4 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://e.example.com"})

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(side_effect=[hop1, hop2, hop3, hop4])

    with patch("gtm_enrichment.tiers.tier1_deterministic.socket.getaddrinfo", side_effect=_public_resolver):
        url, text, meta, blocked = await _fetch_page(client, "https://a.example.com")

    assert blocked is False
    assert text is None
    assert client.get.call_count == 4  # initial + 3 hops max; 4th hop target is not fetched


def test_nat64_unwrapping_allows_public_and_blocks_private():
    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.socket.getaddrinfo",
        side_effect=_fake_getaddrinfo("64:ff9b::40ef:6dc1"),  # 64.239.109.193 (public)
    ):
        assert resolve_and_check_host("public-nat64.example.com") is True

    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.socket.getaddrinfo",
        side_effect=_fake_getaddrinfo("64:ff9b::a9fe:a9fe"),  # 169.254.169.254 (link-local)
    ):
        assert resolve_and_check_host("evil-nat64.example.com") is False
