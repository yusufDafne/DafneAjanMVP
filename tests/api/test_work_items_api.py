import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import nora.api.routes.work_items as work_items_api
import nora.api.app as api
from nora.platform.queue.work_queue import WorkQueue


class WorkItemsApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.queue = WorkQueue(Path(self.temporary.name) / "queue.sqlite3")
        self.queue_patch = patch.object(work_items_api, "queue", self.queue)
        self.queue_patch.start()

    def tearDown(self):
        self.queue_patch.stop()
        self.temporary.cleanup()

    def test_work_item_routes_require_admin_transport_ip(self):
        client = TestClient(api.app, client=("192.168.1.55", 50000))

        response = client.post(
            "/api/v1/admin/work-items/development-review",
            json={"run_date": "2026-11-30"},
            headers={"X-Forwarded-For": "192.168.1.54"},
        )

        self.assertEqual(response.status_code, 403)

    def test_development_review_is_queued_idempotently_and_can_be_cancelled(self):
        client = TestClient(api.app, client=("192.168.1.54", 50000))
        payload = {"run_date": "2026-11-30"}

        first = client.post(
            "/api/v1/admin/work-items/development-review",
            json=payload,
        )
        duplicate = client.post(
            "/api/v1/admin/work-items/development-review",
            json=payload,
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.json()["status"], "queued")
        self.assertEqual(first.json()["id"], duplicate.json()["id"])
        self.assertEqual(
            client.get(f"/api/v1/admin/work-items/{first.json()['id']}").status_code,
            200,
        )
        cancelled = client.delete(
            f"/api/v1/admin/work-items/{first.json()['id']}"
        )
        self.assertEqual(cancelled.status_code, 204)
        self.assertEqual(
            client.get(
                f"/api/v1/admin/work-items/{first.json()['id']}"
            ).json()["status"],
            "cancelled",
        )

    def test_sheet_template_index_is_queued_for_worker_and_status_is_exposed(self):
        client = TestClient(api.app, client=("192.168.1.54", 50000))
        services = api.app.state.services
        original_queue = services.work_queue
        services.work_queue = self.queue
        try:
            response = client.post("/api/v1/sheet-discovery/run")
            without_ai = client.post(
                "/api/v1/sheet-discovery/run?ai_review=false"
            )
        finally:
            services.work_queue = original_queue

        self.assertEqual(response.status_code, 202)
        body = response.json()
        self.assertEqual(body["status"], "queued")
        self.assertEqual(
            body["statusUrl"],
            f"/api/v1/admin/work-items/{body['jobId']}",
        )
        item = self.queue.get(body["jobId"])
        self.assertEqual(item.kind, "sheet_template_index")
        self.assertTrue(item.payload["aiReview"])
        self.assertEqual(without_ai.status_code, 202)
        without_ai_item = self.queue.get(without_ai.json()["jobId"])
        self.assertFalse(without_ai_item.payload["aiReview"])
        claimed = self.queue.claim_next("test-worker")
        self.queue.complete(
            claimed.id,
            "test-worker",
            {"status": "completed", "indexedSources": 2},
        )
        status = client.get(body["statusUrl"])
        self.assertEqual(status.json()["result"]["indexedSources"], 2)


if __name__ == "__main__":
    unittest.main()
