import sqlite3
import sys
import tempfile
from contextlib import closing
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.conversations.html_presenter import html_to_text, looks_html, to_html  # noqa: E402
from nora.modules.mail.email_templates import EMAIL_STYLES, render_agent_email  # noqa: E402
from nora.modules.planning.autonomous_jobs import build_idea_discovery_context  # noqa: E402
from nora.modules.planning.tool_cadence import ToolCadenceStore  # noqa: E402


class HtmlPresenterTests(unittest.TestCase):
    def test_model_html_table_is_kept_and_numbers_right_aligned(self):
        out = to_html("Özet:\n<table>\n <tr><th>Para</th><th>Tutar</th></tr>\n <tr><td>TL</td><td>1.250,50</td></tr>\n</table>\nBitti.")
        self.assertEqual(
            out,
            'Özet:<table><tr><th>Para</th><th>Tutar</th></tr><tr><td>TL</td>'
            '<td align="right">1.250,50</td></tr></table>Bitti.',
        )

    def test_unsafe_markup_is_removed(self):
        out = to_html('<table><tr><td onclick="x()" style="color:red">a</td></tr></table>'
                      '<script>alert(1)</script><img src=x onerror=alert(1)>'
                      '<a href="javascript:alert(1)">j</a><a href="https://drive.google.com/x">d</a>')
        self.assertNotIn("script", out)
        self.assertNotIn("onclick", out)
        self.assertNotIn("onerror", out)
        self.assertNotIn("style", out)
        self.assertNotIn("<img", out)
        self.assertNotIn("javascript", out)
        self.assertIn('<a>j</a>', out)
        self.assertIn('href="https://drive.google.com/x"', out)

    def test_text_is_escaped_and_unclosed_tags_closed(self):
        out = to_html("<ul><li>a < b & <b>c")
        self.assertEqual(out, "<ul><li>a &lt; b &amp; <strong>c</strong></li></ul>")

    def test_markdown_fallback_becomes_table_without_email_styles(self):
        out = to_html("**Toplam**\n\n| Para | Tutar |\n|---|---|\n| TL | 10,5 |")
        self.assertIn("<strong>Toplam</strong>", out)
        self.assertIn('<th align="left">Para</th>', out)
        self.assertIn('<td align="right">10,5</td>', out)
        self.assertNotIn("style=", out)
        self.assertNotIn("|", out)

    def test_inline_tags_alone_are_html_but_not_inside_markdown_table(self):
        self.assertEqual(to_html("Toplam <b>5</b>\nTL"), "Toplam <strong>5</strong><br>TL")
        self.assertFalse(looks_html("| A |\n|---|\n| <b>x</b> |"))

    def test_model_style_answer_from_live_check(self):
        out = to_html("Toplamlar:\n<table><tr><td>2.370.152,50 LYD</td></tr></table>\n*Veriler `Data_Cash` sekmesinden.*")
        self.assertIn('<td align="right">2.370.152,50 LYD</td>', out)
        self.assertTrue(out.endswith("<em>Veriler <code>Data_Cash</code> sekmesinden.</em>"))

    def test_plain_text_has_no_markup(self):
        self.assertFalse(looks_html("Kasa net 1.200 TL."))
        self.assertEqual(to_html("Kasa net 1.200 TL."), "<p>Kasa net 1.200 TL.</p>")

    def test_email_html_body_gets_server_styles_and_plain_copy(self):
        body = "<p>Merhaba</p><table><tr><th>A</th></tr><tr><td>5</td></tr></table>"
        rendered = render_agent_email({"to": "a@dafneconstruction.com", "subject": "s", "body": body})
        self.assertIn(f'<th style="{EMAIL_STYLES["th"]}">A</th>', rendered["htmlBody"])
        self.assertTrue(rendered["body"].startswith("Merhaba\n\nA\n5"))
        self.assertEqual(html_to_text("<ul><li>x</li><li>y</li></ul>"), "- x\n- y")


class ToolCadenceTests(unittest.TestCase):
    def test_idle_tool_interval_grows_fast_profile_faster_and_resets_when_productive(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "t.sqlite3"
            store = ToolCadenceStore(db)
            usage = {"report_table_query": {"uses": 9, "errors": 2}, "bad name!": {"uses": 1}}
            store.due("2026-12-01", usage)  # ilk görülme: temel aralığa yayılır
            self.assertEqual({row["tool"] for row in store.all()}, {"report_table_query", "html_yanit"})
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("UPDATE tool_dev_cadence SET next_due_on = '2026-12-01', offered_on = NULL")
            due = store.due("2026-12-01", usage)
            self.assertEqual([item["tool"] for item in due], ["report_table_query", "html_yanit"])
            # ertesi gece fikir çıkmamış: normal ×2, fast ×3
            self.assertEqual(store.due("2026-12-02", usage), [])
            rows = {row["tool"]: row for row in store.all()}
            self.assertEqual(rows["report_table_query"]["intervalDays"], 14)
            self.assertEqual(rows["html_yanit"]["intervalDays"], 21)
            self.assertEqual(rows["html_yanit"]["nextDueOn"], "2026-12-23")
            self.assertEqual(rows["html_yanit"]["idleStreak"], 1)
            store.record_outcome("2026-12-02", ["tool:report_table_query", "chat:tool_error"])
            rows = {row["tool"]: row for row in store.all()}
            self.assertEqual((rows["report_table_query"]["intervalDays"], rows["report_table_query"]["idleStreak"]),
                             (7, 0))

    def test_due_tools_become_discovery_signals(self):
        context = build_idea_discovery_context(
            [], [], {}, tool_reviews=[{"tool": "html_yanit", "saturation": "fast", "errors": 0}])
        self.assertIn("tool:html_yanit", context["availableDiscoverySignals"])
        self.assertEqual(context["toolReviews"][0]["saturation"], "fast")


if __name__ == "__main__":
    unittest.main()
