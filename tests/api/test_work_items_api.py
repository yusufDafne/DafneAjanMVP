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

        for endpoint in (
            "/api/v1/admin/work-items/development-review",
            "/api/v1/admin/work-items/idea-generation",
        ):
            with self.subTest(endpoint=endpoint):
                response = client.post(
                    endpoint,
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

    def test_manual_development_review_reuses_active_job_and_can_force_a_new_run(self):
        client = TestClient(api.app, client=("192.168.1.54", 50000))

        first = client.post(
            "/api/v1/admin/work-items/development-review",
            json={"run_date": "2026-11-30", "force": True},
        )
        second = client.post(
            "/api/v1/admin/work-items/development-review",
            json={"run_date": "2026-11-30", "force": True},
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(first.json()["id"], second.json()["id"])

        running = self.queue.claim_next("test-worker")
        self.assertEqual(running.id, first.json()["id"])
        self.queue.complete(
            running.id,
            "test-worker",
            {"status": "failed", "error_type": "RuntimeError"},
        )
        retry = client.post(
            "/api/v1/admin/work-items/development-review",
            json={"run_date": "2026-11-30", "force": True},
        )
        self.assertEqual(retry.status_code, 202)
        self.assertNotEqual(retry.json()["id"], first.json()["id"])

    def test_latest_development_review_is_persisted_and_admin_only(self):
        queued = self.queue.enqueue(
            "development_review",
            {"run_date": "2026-11-30", "force": True},
            max_attempts=2,
        )
        admin = TestClient(api.app, client=("192.168.1.54", 50000))
        public = TestClient(api.app, client=("192.168.1.55", 50000))

        response = admin.get(
            "/api/v1/admin/work-items/development-review/latest"
        )
        denied = public.get(
            "/api/v1/admin/work-items/development-review/latest"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], queued.id)
        self.assertEqual(response.json()["status"], "queued")
        self.assertEqual(response.json()["attempts"], 0)
        self.assertEqual(response.json()["maxAttempts"], 2)
        self.assertEqual(denied.status_code, 403)

    def test_idea_generation_reuses_active_job_and_allows_next_daily_idea(self):
        client = TestClient(api.app, client=("192.168.1.54", 50000))
        payload = {"run_date": "2026-12-03"}

        first = client.post(
            "/api/v1/admin/work-items/idea-generation",
            json=payload,
        )
        duplicate_active = client.post(
            "/api/v1/admin/work-items/idea-generation",
            json=payload,
        )

        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.json()["kind"], "idea_generation")
        self.assertEqual(first.json()["id"], duplicate_active.json()["id"])
        running = self.queue.claim_next("test-worker")
        self.assertEqual(running.id, first.json()["id"])
        self.queue.complete(
            running.id,
            "test-worker",
            {
                "status": "generated",
                "filename": "2026-12-03-00-review.md",
            },
        )
        second = client.post(
            "/api/v1/admin/work-items/idea-generation",
            json=payload,
        )
        latest = client.get(
            "/api/v1/admin/work-items/idea-generation/latest"
        )

        self.assertEqual(second.status_code, 202)
        self.assertNotEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(latest.json()["id"], second.json()["id"])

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
