"""Task 3 tests: SSRF IP resolution checks (asyncresolver) and manual redirect hop limits."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import dns.exception
import httpx

from gtm_enrichment.config import Settings
from gtm_enrichment.orchestrator import EnrichmentOrchestrator
from gtm_enrichment.schemas import EnrichRequest, EnrichmentMode
from gtm_enrichment.tiers.tier1_deterministic import _fetch_page, check_host_safety_async


def _fake_async_resolve(ip_map: dict[str, list[str]] | list[str]):
    async def _resolve(self, hostname: str, rdtype: str):
        ips = ip_map.get(hostname, []) if isinstance(ip_map, dict) else ip_map
        if rdtype == "A":
            v4 = [ip for ip in ips if ":" not in ip]
            if not v4:
                raise dns.resolver.NoAnswer()
            return [SimpleNamespace(address=ip) for ip in v4]
        v6 = [ip for ip in ips if ":" in ip]
        if not v6:
            raise dns.resolver.NoAnswer()
        return [SimpleNamespace(address=ip) for ip in v6]

    return _resolve


async def test_blocks_private_loopback_linklocal_and_ipv6():
    for bad_ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1"):
        with patch(
            "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
            new=_fake_async_resolve([bad_ip]),
        ):
            safe, blocked, timed_out = await check_host_safety_async("evil.example.com")
            assert safe is False
            assert blocked is True
            assert timed_out is False


async def test_dns_timeout_yields_unknown_reachability(tmp_path):
    async def _timeout_resolve(self, hostname: str, rdtype: str):
        raise dns.exception.Timeout()

    orch = EnrichmentOrchestrator(settings=Settings(cache_db_path=str(tmp_path / "dnsto.db")))
    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
        new=_timeout_resolve,
    ):
        res = await orch.enrich(
            EnrichRequest(domain="stalled-dns.example.com", mode=EnrichmentMode.FAST),
            task_id="task_dnsto",
        )
    assert res.record.domain_reachable is None
    assert res.telemetry.llm_error is None


async def test_orchestrator_reports_ssrf_blocked_in_telemetry(tmp_path):
    orch = EnrichmentOrchestrator(settings=Settings(cache_db_path=str(tmp_path / "ssrf.db")))
    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
        new=_fake_async_resolve(["169.254.169.254"]),
    ):
        res = await orch.enrich(
            EnrichRequest(domain="rebind.example.com", mode=EnrichmentMode.FAST),
            task_id="task_ssrf",
        )
    assert res.telemetry.llm_error == "ssrf_blocked"
    assert res.record.domain_reachable is None


async def test_redirect_to_metadata_ip_blocked():
    ip_map = {
        "public.example.com": ["93.184.216.34"],
        "169.254.169.254": ["169.254.169.254"],
    }
    redirect_resp = MagicMock(spec=httpx.Response)
    redirect_resp.status_code = 302
    redirect_resp.headers = {"location": "http://169.254.169.254/latest/meta-data/"}

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(return_value=redirect_resp)

    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
        new=_fake_async_resolve(ip_map),
    ):
        url, text, meta, blocked = await _fetch_page(client, "https://public.example.com")

    assert blocked is True
    assert text is None
    assert client.get.call_count == 1


async def test_normal_public_redirect_is_followed():
    redirect_resp = MagicMock(spec=httpx.Response)
    redirect_resp.status_code = 301
    redirect_resp.headers = {"location": "https://www.public.example.com/home"}

    ok_resp = MagicMock(spec=httpx.Response)
    ok_resp.status_code = 200
    ok_resp.url = "https://www.public.example.com/home"
    ok_resp.headers = {"content-type": "text/html"}
    ok_resp.text = "<html><title>Public Co</title><body>Hello world</body></html>"

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(side_effect=[redirect_resp, ok_resp])

    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
        new=_fake_async_resolve(["93.184.216.34"]),
    ):
        url, text, meta, blocked = await _fetch_page(client, "https://public.example.com")

    assert blocked is False
    assert meta["title"] == "Public Co"
    assert client.get.call_count == 2


async def test_redirect_loop_and_fourth_hop_stopped():
    hop1 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://b.example.com"})
    hop2 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://c.example.com"})
    hop3 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://d.example.com"})
    hop4 = MagicMock(spec=httpx.Response, status_code=302, headers={"location": "https://e.example.com"})

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(side_effect=[hop1, hop2, hop3, hop4])

    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
        new=_fake_async_resolve(["93.184.216.34"]),
    ):
        url, text, meta, blocked = await _fetch_page(client, "https://a.example.com")

    assert blocked is False
    assert text is None
    assert client.get.call_count == 4


async def test_nat64_unwrapping_allows_public_and_blocks_private():
    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
        new=_fake_async_resolve(["64:ff9b::40ef:6dc1"]),
    ):
        safe, blocked, _ = await check_host_safety_async("public-nat64.example.com")
        assert safe is True
        assert blocked is False

    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.dns.asyncresolver.Resolver.resolve",
        new=_fake_async_resolve(["64:ff9b::a9fe:a9fe"]),
    ):
        safe, blocked, _ = await check_host_safety_async("evil-nat64.example.com")
        assert safe is False
        assert blocked is True


async def test_same_host_redirect_reuses_prechecked_dns():
    redirect_resp = MagicMock(spec=httpx.Response)
    redirect_resp.status_code = 301
    redirect_resp.headers = {"location": "https://public.example.com/en-us"}

    ok_resp = MagicMock(spec=httpx.Response)
    ok_resp.status_code = 200
    ok_resp.url = "https://public.example.com/en-us"
    ok_resp.headers = {"content-type": "text/html"}
    ok_resp.text = "<html><title>Public Co</title><body>Hello world</body></html>"

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(side_effect=[redirect_resp, ok_resp])

    with patch(
        "gtm_enrichment.tiers.tier1_deterministic.check_host_safety_async",
        new=AsyncMock(return_value=(True, False, False)),
    ) as mock_dns:
        url, text, meta, blocked = await _fetch_page(
            client, "https://public.example.com", prechecked_host="public.example.com"
        )

    assert blocked is False
    assert meta["title"] == "Public Co"
    assert mock_dns.call_count == 0
