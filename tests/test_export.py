"""The RIS and BibTeX exports: plain text, special characters and citation keys. Offline."""

import asyncio
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from unpaywall_mcp_server import server  # noqa: E402


def record(family="Piwowar", given="Heather", year=2018, **more):
    """An Unpaywall record with the fields the exports read."""
    data = {
        "doi": "10.7717/peerj.4375",
        "title": "The state of OA",
        "genre": "journal-article",
        "journal_name": "PeerJ",
        "publisher": "PeerJ",
        "year": year,
        "z_authors": [{"family": family, "given": given}] if family or given else None,
    }
    data.update(more)
    return data


def balance(text):
    """How many braces are left open at the end of a BibTeX text, counted as BibTeX counts them."""
    return text.count("{") - text.count("}")


def fields(entry):
    """The fields of one entry: name -> value as written between the outer braces."""
    return dict(re.findall(r"(?m)^  (\w+) = \{(.*)\},$", entry))


class PlainTextTest(unittest.TestCase):
    def test_tags_entities_and_line_breaks_go(self):
        for value, wanted in [
            ("The <i>Drosophila</i> genome", "The Drosophila genome"),
            ("Science &amp; Education", "Science & Education"),
            ("Science &amp;amp; Education", "Science & Education"),
            ("A title\nover two lines\r\nor three", "A title over two lines or three"),
            ("H&lt;sub&gt;2&lt;/sub&gt;O", "H2O"),
            ("<jats:p>One.</jats:p><jats:p>Two.</jats:p>", "One. Two."),
            (None, ""),
            (2018, "2018"),
        ]:
            with self.subTest(value=value):
                self.assertEqual(server._plain_text(value), wanted)

    def test_a_comparison_is_not_a_tag(self):
        self.assertEqual(server._plain_text("p < 0.05 and x > 3"), "p < 0.05 and x > 3")


class RisTest(unittest.TestCase):
    def test_a_plain_record(self):
        data = record(
            journal_issns="2167-8359",
            best_oa_location={"url_for_pdf": "https://peerj.com/articles/4375.pdf", "url_for_landing_page": "https://peerj.com/articles/4375"},
        )
        self.assertEqual(
            server._result_to_ris(data),
            "TY  - JOUR\n"
            "TI  - The state of OA\n"
            "AU  - Piwowar, Heather\n"
            "JO  - PeerJ\n"
            "PY  - 2018\n"
            "DO  - 10.7717/peerj.4375\n"
            "PB  - PeerJ\n"
            "SN  - 2167-8359\n"
            "UR  - https://peerj.com/articles/4375.pdf\n"
            "ER  - ",
        )

    def test_every_value_stays_on_its_own_line(self):
        data = record(title="A title\nER  - \nTY  - JOUR", journal_name="Science &amp;\r\nEducation", publisher="<b>Wiley</b>")
        ris = server._result_to_ris(data)
        # One record still: the title's line breaks cannot end it or start another
        self.assertEqual([line[:6] for line in ris.splitlines()], ["TY  - ", "TI  - ", "AU  - ", "JO  - ", "PY  - ", "DO  - ", "PB  - ", "ER  - "])
        self.assertIn("TI  - A title ER - TY - JOUR\n", ris)
        self.assertIn("JO  - Science & Education\n", ris)
        self.assertIn("PB  - Wiley\n", ris)

    def test_a_record_with_gaps(self):
        data = {"doi": "10.1/x", "title": None, "year": None, "z_authors": None, "genre": None, "best_oa_location": None}
        self.assertEqual(server._result_to_ris(data), "TY  - GEN\nDO  - 10.1/x\nER  - ")


class EscapeTest(unittest.TestCase):
    def test_characters_latex_reads_as_commands_are_escaped(self):
        self.assertEqual(
            server._bibtex_escape(r"R&D: 50% of #1 costs $5_000 ~ x^2 \ y"),
            r"R\&D: 50\% of \#1 costs \$5\_000 \textasciitilde{} x\textasciicircum{}2 \textbackslash{} y",
        )

    def test_paired_braces_are_escaped_as_braces(self):
        self.assertEqual(server._bibtex_escape("The set {a, b}"), r"The set \{a, b\}")

    def test_a_brace_without_its_partner_becomes_a_command(self):
        self.assertEqual(server._bibtex_escape("An open { brace"), r"An open \textbraceleft{} brace")
        self.assertEqual(server._bibtex_escape("A closing } brace"), r"A closing \textbraceright{} brace")
        self.assertEqual(server._bibtex_escape("} then {"), r"\textbraceright{} then \textbraceleft{}")

    def test_a_doi_is_written_as_it_stands_except_a_brace_without_its_partner(self):
        self.assertEqual(server._bibtex_verbatim("10.1002/(sici)1097_x%3C1::aid-1%3E3.0.co;2-#"), "10.1002/(sici)1097_x%3C1::aid-1%3E3.0.co;2-#")
        self.assertEqual(server._bibtex_verbatim("10.1000/a{b}c"), "10.1000/a{b}c")
        self.assertEqual(server._bibtex_verbatim("10.1000/a{b"), "10.1000/a%7Bb")
        self.assertEqual(server._bibtex_verbatim("10.1000/a}b"), "10.1000/a%7Db")


class EntryTest(unittest.TestCase):
    def test_a_plain_record_is_written_as_before(self):
        self.assertEqual(
            server._result_to_bibtex(record()),
            "@article{Piwowar2018,\n"
            "  title = {The state of OA},\n"
            "  author = {Piwowar, Heather},\n"
            "  journal = {PeerJ},\n"
            "  year = {2018},\n"
            "  doi = {10.7717/peerj.4375},\n"
            "  publisher = {PeerJ},\n"
            "}",
        )

    def test_every_text_field_is_escaped(self):
        data = record(
            family="O'Brien & Co",
            given="Mary_Ann",
            title="Costs & benefits: 50% of #1",
            journal_name="Science &amp; Education",
            publisher="Wiley & Sons",
            doi="10.1000/a_b",
        )
        got = fields(server._result_to_bibtex(data))
        self.assertEqual(got["title"], r"Costs \& benefits: 50\% of \#1")
        self.assertEqual(got["author"], r"O'Brien \& Co, Mary\_Ann")
        self.assertEqual(got["journal"], r"Science \& Education")
        self.assertEqual(got["publisher"], r"Wiley \& Sons")
        # A DOI is read as it stands
        self.assertEqual(got["doi"], "10.1000/a_b")

    def test_a_lone_brace_in_any_field_leaves_the_entry_closed(self):
        for name in ("title", "journal_name", "publisher", "doi"):
            for brace in ("{", "}"):
                with self.subTest(field=name, brace=brace):
                    entry = server._result_to_bibtex(record(**{name: f"before {brace} after"}))
                    self.assertEqual(balance(entry), 0)
                    self.assertTrue(entry.endswith("\n}"))
        for brace in ("{", "}"):
            entry = server._result_to_bibtex(record(family=f"Smith{brace}", given=f"A{brace}"))
            self.assertEqual(balance(entry), 0)

    def test_a_comma_at_the_end_of_a_name_is_dropped(self):
        # BibTeX refuses "Mark, Walton," and stops reading the entry's names
        data = record(family="Mark", given="Walton,")
        self.assertEqual(fields(server._result_to_bibtex(data))["author"], "Mark, Walton")
        self.assertIn("AU  - Mark, Walton\n", server._result_to_ris(data))
        self.assertIn("AU  - Cragg\n", server._result_to_ris(record(family="Cragg,", given="")))

    def test_a_name_holding_the_word_and_is_not_split_in_two(self):
        got = fields(server._result_to_bibtex(record(family="Research and Development Group", given="")))
        self.assertEqual(got["author"], "{Research and Development Group}")

    def test_a_record_without_a_year_has_no_year_field(self):
        entry = server._result_to_bibtex(record(year=None))
        self.assertEqual(entry.splitlines()[0], "@article{Piwowarnd,")
        self.assertNotIn("year", fields(entry))
        self.assertNotIn("None", entry)

    def test_a_record_with_gaps(self):
        data = {"doi": "10.1/x", "title": None, "year": None, "z_authors": None, "genre": None}
        self.assertEqual(server._result_to_bibtex(data), "@misc{unknownnd,\n  doi = {10.1/x},\n}")


class KeysTest(unittest.TestCase):
    def test_the_key_is_the_family_name_and_the_year(self):
        self.assertEqual(server._bibtex_keys([record()]), ["Piwowar2018"])
        self.assertEqual(server._bibtex_keys([record(family="", given="Voltaire")]), ["Voltaire2018"])

    def test_only_plain_letters_and_digits_go_in(self):
        for family, key in [
            ("van der Linden", "vanderLinden2018"),
            ("Müller", "Muller2018"),
            ("O'Brien, Jr.", "OBrienJr2018"),
            ("Søren{sen}", "Sorensen2018"),
            ("Smith & Jones", "SmithJones2018"),
        ]:
            with self.subTest(family=family):
                self.assertEqual(server._bibtex_keys([record(family=family)]), [key])
        for key in server._bibtex_keys([record(family="李", given="明"), record(family="", given=""), record(z_authors=[])]):
            self.assertRegex(key, r"^unknown2018[a-z]*$")

    def test_no_two_keys_are_the_same(self):
        self.assertEqual(server._bibtex_keys([record(), record(), record()]), ["Piwowar2018", "Piwowar2018a", "Piwowar2018b"])

    def test_keys_that_differ_only_in_case_count_as_the_same(self):
        self.assertEqual(server._bibtex_keys([record(family="Lee"), record(family="LEE")]), ["Lee2018", "LEE2018a"])

    def test_a_key_made_with_a_letter_is_not_given_twice(self):
        keys = server._bibtex_keys([record(family="Lee"), record(family="Lee"), record(family="Lee2018a", year=None)])
        self.assertEqual(len({k.lower() for k in keys}), 3)

    def test_letters_run_past_z(self):
        keys = server._bibtex_keys([record() for _ in range(28)])
        self.assertEqual(keys[26:], ["Piwowar2018z", "Piwowar2018aa"])


class ExportToolTest(unittest.TestCase):
    def setUp(self):
        self.held = server._last_results

    def tearDown(self):
        server._last_results = self.held

    def test_an_export_gives_each_entry_its_own_key(self):
        server._last_results = [record(), record(title="Costs & benefits")]
        text = asyncio.run(server.unpaywall_export_bibtex())
        self.assertIn("BibTeX Export (2 records)", text)
        self.assertEqual(re.findall(r"(?m)^@article\{(\w+),$", text), ["Piwowar2018", "Piwowar2018a"])
        self.assertIn(r"title = {Costs \& benefits}", text)

    def test_ris_export(self):
        server._last_results = [record(title="A title\nover two lines")]
        text = asyncio.run(server.unpaywall_export_ris())
        self.assertIn("RIS Export (1 records)", text)
        self.assertIn("TI  - A title over two lines\n", text)

    def test_nothing_to_export(self):
        server._last_results = []
        self.assertIn("No results to export", asyncio.run(server.unpaywall_export_bibtex()))
        self.assertIn("No results to export", asyncio.run(server.unpaywall_export_ris()))


if __name__ == "__main__":
    unittest.main()
