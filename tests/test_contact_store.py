import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from server.contact_store import resolve_recipient


class ContactStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "contacts.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_seeded_contact_resolves_by_full_or_first_name(self):
        full_name = resolve_recipient("Yusuf Akçakaya", self.db_path)
        first_name = resolve_recipient("Yusuf", self.db_path)

        self.assertEqual(full_name["email"], "yusufakcakaya@dafneconstruction.com")
        self.assertEqual(first_name["email"], full_name["email"])

    def test_generated_first_name_address_resolves_to_registered_contact(self):
        result = resolve_recipient("yusuf@dafneconstruction.com", self.db_path)
        self.assertEqual(result["displayName"], "Yusuf Akçakaya")
        self.assertEqual(result["email"], "yusufakcakaya@dafneconstruction.com")

    def test_unregistered_name_or_address_is_not_resolved(self):
        for recipient in ("Ali Veli", "ali@dafneconstruction.com"):
            with self.subTest(recipient=recipient):
                result = resolve_recipient(recipient, self.db_path)
                self.assertEqual(result["status"], "not_found")

    def test_same_first_name_returns_numberable_candidates(self):
        resolve_recipient("Yusuf Akçakaya", self.db_path)
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO contacts (display_name, normalized_name, email)
                    VALUES (?, ?, ?)
                    """,
                    ("Yusuf Acar", "yusuf acar", "yusufacar@dafneconstruction.com"),
                )

        result = resolve_recipient("Yusuf", self.db_path)
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(len(result["options"]), 2)

        generated_address = resolve_recipient("yusuf@dafneconstruction.com", self.db_path)
        self.assertEqual(generated_address["status"], "ambiguous")
        self.assertEqual(len(generated_address["options"]), 2)


if __name__ == "__main__":
    unittest.main()
