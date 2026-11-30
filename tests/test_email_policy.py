import unittest

from nora.modules.mail.email_policy import validate_internal_email


class ValidateInternalEmailTests(unittest.TestCase):
    def test_accepts_one_or_more_exact_domain_recipients(self):
        result = validate_internal_email(
            "buyer@dafneconstruction.com, FINANCE@DAFNECONSTRUCTION.COM",
            "Purchase update",
            "The purchase is ready.",
        )
        self.assertEqual(
            result["to"],
            "buyer@dafneconstruction.com, FINANCE@DAFNECONSTRUCTION.COM",
        )

    def test_rejects_external_and_subdomain_recipients(self):
        for recipient in (
            "buyer@example.com",
            "buyer@sub.dafneconstruction.com",
            "buyer@dafneconstruction.com,other@example.com",
        ):
            with self.subTest(recipient=recipient):
                with self.assertRaises(ValueError):
                    validate_internal_email(recipient, "Subject", "Body")

    def test_rejects_empty_subject_or_body(self):
        with self.assertRaises(ValueError):
            validate_internal_email("buyer@dafneconstruction.com", " ", "Body")
        with self.assertRaises(ValueError):
            validate_internal_email("buyer@dafneconstruction.com", "Subject", " ")


if __name__ == "__main__":
    unittest.main()
