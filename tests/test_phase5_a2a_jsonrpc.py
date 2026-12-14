"""Phase 5 tests: A2A JSON-RPC 2.0 endpoint (tasks/send and tasks/get)."""

from fastapi.testclient import TestClient

from gtm_enrichment.app import _default_stub_handler, create_app


def test_a2a_tasks_send_and_get():
    client = TestClient(create_app(enrich_handler=_default_stub_handler))

    send_res = client.post(
        "/a2a",
        json={
            "jsonrpc": "2.0",
            "id": "req-1",
            "method": "tasks/send",
            "params": {
                "id": "a2a_task_1",
                "message": {
                    "role": "user",
                    "parts": [
                        {
                            "type": "data",
                            "data": {"email": "ops@baseten.co", "mode": "fast"},
                        }
                    ],
                },
            },
        },
    )
    assert send_res.status_code == 200
    body = send_res.json()
    assert body["id"] == "req-1"
    assert body["result"]["id"] == "a2a_task_1"
    assert body["result"]["status"]["state"] == "completed"
    artifact_data = body["result"]["artifacts"][0]["parts"][0]["data"]
    assert artifact_data["record"]["domain"] == "baseten.co"

    get_res = client.post(
        "/a2a",
        json={
            "jsonrpc": "2.0",
            "id": "req-2",
            "method": "tasks/get",
            "params": {"id": "a2a_task_1"},
        },
    )
    assert get_res.status_code == 200
    assert get_res.json()["result"]["id"] == "a2a_task_1"


def test_a2a_error_handling():
    client = TestClient(create_app(enrich_handler=_default_stub_handler))

    bad_method = client.post(
        "/a2a",
        json={"jsonrpc": "2.0", "id": "req-3", "method": "unknown/method", "params": {}},
    )
    assert bad_method.json()["error"]["code"] == -32601

    bad_ssrf = client.post(
        "/a2a",
        json={
            "jsonrpc": "2.0",
            "id": "req-4",
            "method": "tasks/send",
            "params": {"data": {"domain": "127.0.0.1"}},
        },
    )
    assert bad_ssrf.json()["error"]["code"] == -32602
