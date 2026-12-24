import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from nora.modules.conversations import mind_feed


def exchange(last_parts, response_parts):
    request = json.dumps([{"role": "user", "parts": [{"text": "eski geçmiş"}]}, {"role": "user", "parts": last_parts}])
    response = json.dumps({"candidates": [{"content": {"parts": response_parts}}]})
    return request, response


class MindFeedTests(unittest.TestCase):
    def test_roles_are_classified_and_only_last_request_content_is_used(self):
        steps = mind_feed.exchange_steps(*exchange(
            [{"text": "en son hakediş ne zaman? TC 10000000146"}],
            [{"text": "Önce kaynağı bulayım."}, {"function_call": {"name": "find_registered_sources", "args": {"query": "hakediş"}}}],
        ))
        self.assertEqual([s["role"] for s in steps], ["user", "thought", "tool_call"])
        self.assertNotIn("eski geçmiş", json.dumps(steps, ensure_ascii=False))
        self.assertNotIn("10000000146", steps[0]["text"])  # TCKN maskelenir
        steps = mind_feed.exchange_steps(*exchange(
            [{"function_response": {"name": "report_table_query", "response": {"result": {"rows": [1, 2], "truncated": True}}}},
             {"text": "[Otomatik sistem kontrolü: kullanıcı bunu yazmadı] Veriyi şimdi oku."}],
            [{"text": "Son hakediş 30 Kasım."}],
        ))
        self.assertEqual([s["role"] for s in steps], ["tool_result", "control", "ai_text"])
        self.assertIn("rows: 2", steps[0]["text"])
        self.assertEqual(steps[1]["text"], "Veriyi şimdi oku.")
        verdict = mind_feed.exchange_steps(*exchange([{"text": '{"question": "q", "answer": "a"}'}],
                                                     [{"text": '{"answersQuestion": true}'}]))
        self.assertEqual([s["role"] for s in verdict], ["check", "check"])

    def test_turns_are_flat_newest_first_with_identity(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "nora.sqlite3"
            session = "web-session-1"
            digest = hashlib.sha256(session.encode()).hexdigest()
            run_id = "chat-" + digest[:32]
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("CREATE TABLE ai_exchanges (id INTEGER PRIMARY KEY, run_id TEXT, provider TEXT, model TEXT,"
                                   " request_json TEXT, response_json TEXT, status TEXT, error_type TEXT, input_tokens INT,"
                                   " output_tokens INT, duration_ms INT, created_at REAL)")
                connection.execute("CREATE TABLE agent_runs (run_id TEXT, kind TEXT)")
                connection.execute("CREATE TABLE nora_users (id INTEGER PRIMARY KEY, name TEXT, title TEXT, is_admin INT)")
                connection.execute("INSERT INTO nora_users VALUES (7, 'Ayşe Kaya', 'Puantaj', 0)")
                connection.execute("CREATE TABLE chat_turn_signals (id INTEGER PRIMARY KEY, session_hash TEXT, admin INT,"
                                   " user_id INT, channel TEXT)")
                connection.execute("INSERT INTO chat_turn_signals (session_hash, admin, user_id, channel) VALUES (?, 0, 7, 'web')",
                                   (digest[:16],))
                first, answer = exchange([{"text": "merhaba"}], [{"text": "Merhaba"}])
                second, _ = exchange([{"text": "puantaj girildi mi?"}], [{"text": "Evet"}])
                for req, at in ((first, 1.0), (second, 5.0)):
                    connection.execute("INSERT INTO ai_exchanges (run_id, provider, model, request_json, response_json,"
                                       " status, created_at) VALUES (?, 'gemini', 'm', ?, ?, 'succeeded', ?)", (run_id, req, answer, at))
                connection.execute("INSERT INTO ai_exchanges (run_id, provider, model, status, created_at)"
                                   " VALUES ('night-b', 'gemini', 'm', 'succeeded', 3.0)")
                connection.execute("INSERT INTO agent_runs VALUES ('night-b', 'idea_generation')")
                connection.execute("CREATE TABLE conversation_messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT,"
                                   " content TEXT, created_at REAL)")
                for role, text, at in (("user", "merhaba", 1), ("model", "Merhaba", 2), ("user", "puantaj?", 5), ("model", "Evet", 6)):
                    connection.execute("INSERT INTO conversation_messages (session_id, role, content, created_at)"
                                       " VALUES (?, ?, ?, ?)", (session, role, text, at))
            data = mind_feed.thinking_turns(db)
            talks = mind_feed.conversation_turns(db)
        self.assertEqual([t["question"] for t in data["turns"]], ["puantaj girildi mi?", None, "merhaba"])
        self.assertEqual(data["turns"][0]["who"], "Ayşe Kaya")
        self.assertEqual(data["turns"][1]["who"], "Fikir üretimi")
        self.assertTrue(data["turns"][1]["calls"][0]["stripped"])
        self.assertEqual([(t["question"], t["answer"], t["who"]) for t in talks],
                         [("puantaj?", "Evet", "Ayşe Kaya"), ("merhaba", "Merhaba", "Ayşe Kaya")])


class DeviceTagTests(unittest.TestCase):
    def test_device_tag_is_stable_short_and_distinguishes_devices(self):
        from nora.modules.conversations.turn_signals import device_tag
        self.assertEqual(device_tag("192.168.1.60"), device_tag("192.168.1.60"))
        self.assertNotEqual(device_tag("192.168.1.60"), device_tag("192.168.1.61"))
        self.assertRegex(device_tag("192.168.1.60"), r"^[0-9A-F]{4}$")
        self.assertIsNone(device_tag(None))

    def test_unrecognized_turn_is_labelled_by_device(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "nora.sqlite3"
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.row_factory = sqlite3.Row
                connection.execute("CREATE TABLE chat_turn_signals (id INTEGER PRIMARY KEY, session_hash TEXT, admin INT,"
                                   " user_id INT, channel TEXT, device_tag TEXT)")
                connection.execute("INSERT INTO chat_turn_signals (session_hash, admin, channel, device_tag)"
                                   " VALUES ('aaaa', 0, 'web', '3F2A'), ('bbbb', 0, 'web', NULL)")
                labels, _ = mind_feed._identities(connection)
        self.assertEqual(labels, {"aaaa": "Cihaz 3F2A", "bbbb": "Tanınmayan kullanıcı"})
