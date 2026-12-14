"""Phase 1 tests: schemas, domain normalization, and A2A HTTP endpoints."""

from fastapi.testclient import TestClient

from gtm_enrichment.app import _default_stub_handler, create_app
from gtm_enrichment.schemas import EnrichRequest, ProvenanceField


def test_domain_normalization():
    req = EnrichRequest(domain="  https://www.Nebius.com/token-factory  ")
    assert req.domain == "nebius.com"


def test_provenance_default_abstention():
    field = ProvenanceField[str]()
    assert field.value is None
    assert field.confidence == 0.0
    assert field.tier.value == "abstained"


def test_agent_card_and_health():
    client = TestClient(create_app())

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    card = client.get("/.well-known/agent.json")
    assert card.status_code == 200
    body = card.json()
    assert body["name"] == "gtm-data-enrichment-agent"
    assert body["protocol"] == "a2a-jsonrpc/2.0"
    assert body["endpoints"]["a2a_jsonrpc"] == "/a2a"
    assert len(body["skills"]) == 1


def test_sync_and_async_task_endpoints():
    client = TestClient(create_app(enrich_handler=_default_stub_handler))

    sync_res = client.post("/enrich", json={"domain": "https://nebius.com"})
    assert sync_res.status_code == 200
    assert sync_res.json()["record"]["domain"] == "nebius.com"

    async_res = client.post("/tasks", json={"domain": "nebius.com"})
    assert async_res.status_code == 202
    task_id = async_res.json()["task_id"]

    poll = client.get(f"/tasks/{task_id}")
    assert poll.status_code == 200
    assert poll.json()["state"] == "completed"
    assert poll.json()["result"]["record"]["domain"] == "nebius.com"
