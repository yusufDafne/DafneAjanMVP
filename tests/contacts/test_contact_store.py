import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.contacts.contact_store import (
    find_contact_for_interests,
    get_contact_profile,
    list_internal_contacts,
    register_internal_contact,
    register_internal_contacts,
    remove_internal_contact,
    resolve_recipient,
    save_contact_profile,
)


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

    def test_seeded_yusuf_profile_separates_expertise_from_personality(self):
        profile = get_contact_profile("Yusuf", self.db_path)

        self.assertIn("ERP mühendisliği", profile["profile"]["expertise"])
        self.assertIn(
            "Dafne Mühendislik sistem geliştirmesinden sorumlu",
            profile["profile"]["responsibilities"],
        )
        self.assertEqual(profile["profile"]["characteristics"], [])
        self.assertEqual(profile["profile"]["personalizationInfluence"], 0.1)

    def test_internal_sender_can_be_registered_with_a_default_profile(self):
        profile = register_internal_contact(
            "Ayşe Demir",
            "ayse.demir@dafneconstruction.com",
            self.db_path,
        )

        self.assertEqual(profile["status"], "resolved")
        self.assertEqual(profile["displayName"], "Ayşe Demir")
        self.assertEqual(profile["profile"]["expertise"], [])
        self.assertEqual(profile["profile"]["characteristics"], [])

    def test_bulk_contact_registration_is_listed_and_rejects_external_or_duplicate_emails(self):
        contacts = register_internal_contacts(
            [
                {
                    "displayName": "Ayşe Demir",
                    "email": "ayse.demir@dafneconstruction.com",
                },
                {
                    "displayName": "Mehmet Kaya",
                    "email": "mehmet.kaya@dafneconstruction.com",
                },
            ],
            self.db_path,
        )
        self.assertTrue(
            any(contact["email"] == "ayse.demir@dafneconstruction.com" for contact in contacts)
        )
        before = list_internal_contacts(self.db_path)
        with self.assertRaisesRegex(ValueError, "Yalnızca"):
            register_internal_contacts(
                [
                    {
                        "displayName": "External",
                        "email": "external@example.com",
                    }
                ],
                self.db_path,
            )
        with self.assertRaisesRegex(ValueError, "yinelenen"):
            register_internal_contacts(
                [
                    {
                        "displayName": "Ayşe",
                        "email": "ayse.demir@dafneconstruction.com",
                    },
                    {
                        "displayName": "Ayşe",
                        "email": "AYSE.DEMIR@DAFNECONSTRUCTION.COM",
                    },
                ],
                self.db_path,
            )
        self.assertEqual(list_internal_contacts(self.db_path), before)

    def test_contact_roles_route_interest_notifications_and_temporary_contacts_can_be_removed(self):
        contacts = register_internal_contacts(
            [
                {
                    "displayName": "Dafne Erp",
                    "email": "system@dafneconstruction.com",
                    "title": "Geçici Puantaj Yetkilisi",
                    "department": "Puantaj",
                    "workAreas": ["Puantaj", "Mesai"],
                    "isTemporary": True,
                }
            ],
            self.db_path,
        )
        temporary_contact = next(
            item
            for item in contacts
            if item["email"] == "system@dafneconstruction.com"
        )
        self.assertEqual(temporary_contact["department"], "Puantaj")
        self.assertTrue(temporary_contact["isTemporary"])

        selected = find_contact_for_interests(["puantaj", "mesai"], self.db_path)
        self.assertEqual(selected["status"], "resolved")
        self.assertEqual(
            selected["contact"]["email"],
            "system@dafneconstruction.com",
        )

        self.assertTrue(
            remove_internal_contact(
                "system@dafneconstruction.com",
                self.db_path,
            )
        )
        self.assertEqual(
            resolve_recipient("system@dafneconstruction.com", self.db_path)["status"],
            "not_found",
        )
        with self.assertRaisesRegex(ValueError, "Birincil yönetici"):
            remove_internal_contact(
                "yusufakcakaya@dafneconstruction.com",
                self.db_path,
            )

    def test_profile_updates_are_bounded_and_keep_personalization_weak(self):
        updated = save_contact_profile(
            "Yusuf",
            {
                "characteristics": ["eğlenceli"],
                "interests": ["ERP"],
                "personalizationInfluence": 0.1,
            },
            self.db_path,
        )

        self.assertEqual(updated["profile"]["characteristics"], ["eğlenceli"])
        self.assertEqual(updated["profile"]["personalizationInfluence"], 0.1)
        with self.assertRaisesRegex(ValueError, "0 ile 0.1"):
            save_contact_profile(
                "Yusuf",
                {"personalizationInfluence": 0.8},
                self.db_path,
            )

    def test_interest_routing_selects_a_unique_match_and_uses_upper_mind_fallback(self):
        register_internal_contact(
            "Ayşe Demir",
            "ayse.demir@dafneconstruction.com",
            self.db_path,
        )
        save_contact_profile(
            "Ayşe Demir",
            {"interests": ["satın alma", "tedarik"]},
            self.db_path,
        )

        matched = find_contact_for_interests(
            ["satın alma", "procurement"],
            self.db_path,
        )
        fallback = find_contact_for_interests(
            ["legal compliance"],
            self.db_path,
        )

        self.assertEqual(matched["contact"]["email"], "ayse.demir@dafneconstruction.com")
        self.assertTrue(matched["matched"])
        self.assertEqual(
            fallback["contact"]["email"],
            "yusufakcakaya@dafneconstruction.com",
        )
        self.assertFalse(fallback["matched"])

    def test_empty_and_short_values_never_count_as_a_match(self):
        # Boş birim/unvan ('' her metnin içinde geçer) ve 'İK' ('tedarik' içinde geçer)
        # gerçek eşleşme sayılmamalı; eşleşme yoksa üst akıl yedeği kullanılır.
        register_internal_contacts(
            [{
                "displayName": "Kısa Birim",
                "email": "kisa.birim@dafneconstruction.com",
                "title": "Uzman",
                "department": "İK",
            }],
            self.db_path,
        )

        # agent_engine.notify_data_quality_contact'ın satın alma kaynağı için kullandığı liste
        result = find_contact_for_interests(
            ["procurement", "purchasing", "satın alma", "tedarik"],
            self.db_path,
        )

        self.assertFalse(result["matched"])
        self.assertEqual(result["contact"]["email"], "yusufakcakaya@dafneconstruction.com")


if __name__ == "__main__":
    unittest.main()
