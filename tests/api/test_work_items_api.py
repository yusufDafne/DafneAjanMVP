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


if __name__ == "__main__":
    unittest.main()
