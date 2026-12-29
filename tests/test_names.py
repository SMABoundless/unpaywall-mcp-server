"""Authors' names: both shapes Unpaywall gives them in, which part is the family name, and which names are groups.

Offline. The name cases are those of the OpenAlex MCP App, whose rules these are.
"""

import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from unpaywall_mcp_server import server  # noqa: E402


def split(name):
    return server._split_name(name)


def family(name):
    return split(name)[0]


def surname_first(name):
    return ", ".join(p for p in split(name) if p)


def bibtex_name(name):
    return server._bibtex_name(*split(name))


def raw(*names):
    """The authors of a record as Unpaywall now gives them."""
    return [{"author_position": "middle", "raw_author_name": n, "is_corresponding": False, "raw_affiliation_strings": []} for n in names]


def record(authors, **more):
    data = {"doi": "10.7717/peerj.4375", "title": "The state of OA", "genre": "journal-article", "journal_name": "PeerJ", "year": 2018, "z_authors": authors}
    data.update(more)
    return data


def bibtex_fields(entry):
    return dict(re.findall(r"(?m)^  (\w+) = \{(.*)\},$", entry))


class SplitNameTest(unittest.TestCase):
    def test_a_name_is_split_at_its_last_word_with_the_particles_before_it(self):
        self.assertEqual(split("Heather Piwowar"), ("Piwowar", "Heather", ""))
        self.assertEqual(split("  Jason   R Priem "), ("Priem", "Jason R", ""))
        self.assertEqual(family("Ludo van der Waltman"), "van der Waltman")
        self.assertEqual(family("Miriam Di Nunzio"), "Di Nunzio")
        self.assertEqual(family("Yves VAN DE PEER"), "VAN DE PEER")
        self.assertEqual(family("Aziza Al Rawahi"), "Al Rawahi")
        self.assertEqual(family("Talha bin Sarwar"), "bin Sarwar")
        self.assertEqual(family("Aristotle"), "Aristotle")
        # A particle cannot be the whole given name
        self.assertEqual(split("Van Morrison"), ("Morrison", "Van", ""))

    def test_a_capital_does_not_make_a_particle_of_a_name(self):
        self.assertEqual(split("Hung Van Nguyen"), ("Nguyen", "Hung Van", ""))
        self.assertEqual(split("Thi Le Nguyen"), ("Nguyen", "Thi Le", ""))
        self.assertEqual(family("Wen Bin Wei"), "Wei")
        self.assertEqual(family("Jong Do Seo"), "Seo")
        self.assertEqual(family("Ralph E Horne"), "Horne")
        # A Flemish "Van" is one, though
        self.assertEqual(family("Toon Van Gorp"), "Van Gorp")

    def test_two_family_names_joined_by_a_word_stay_together(self):
        self.assertEqual(split("José Ortega y Gasset"), ("Ortega y Gasset", "José", ""))
        self.assertEqual(split("Ana Mara de Oliveira e Silva"), ("de Oliveira e Silva", "Ana Mara", ""))
        self.assertEqual(family("Xavier María Triadó i Ivern"), "Triadó i Ivern")

    def test_a_name_that_ends_in_initials_is_family_name_first(self):
        self.assertEqual(split("Groth P"), ("Groth", "P", ""))
        self.assertEqual(split("Smith JA"), ("Smith", "JA", ""))
        self.assertEqual(split("Borovikova E.A."), ("Borovikova", "E.A.", ""))
        self.assertEqual(split("van der Berg J"), ("van der Berg", "J", ""))
        self.assertEqual(split("Chairma Lakshmi K R"), ("Chairma Lakshmi", "K R", ""))
        # Capitals that are a family name
        self.assertEqual(split("Eun Young LEE"), ("LEE", "Eun Young", ""))
        self.assertEqual(split("Xiaopeng LI"), ("LI", "Xiaopeng", ""))
        self.assertEqual(split("Laiza LIMPIN"), ("LIMPIN", "Laiza", ""))
        # The initials came first
        self.assertEqual(split("J. K. Rowling"), ("Rowling", "J. K.", ""))
        self.assertEqual(split("S. C"), ("C", "S.", ""))

    def test_a_name_with_a_comma_is_already_in_order_and_a_suffix_is_told_apart(self):
        self.assertEqual(split("Piwowar, Heather"), ("Piwowar", "Heather", ""))
        self.assertEqual(split("AHMED, MARWA,"), ("AHMED", "MARWA", ""))
        self.assertEqual(split("Martin Luther King Jr."), ("King", "Martin Luther", "Jr."))
        self.assertEqual(split("Clifford R. Jack, Jr."), ("Jack", "Clifford R.", "Jr."))
        self.assertEqual(split("Jack, Jr., Clifford R."), ("Jack", "Clifford R.", "Jr."))
        self.assertEqual(split("Jack, Clifford R., Jr."), ("Jack", "Clifford R.", "Jr."))
        self.assertEqual(split("Henry Ford II"), ("Ford", "Henry", "II"))

    def test_a_groups_name_is_kept_whole_and_a_persons_is_not_taken_for_one(self):
        for group in [
            "The RESPOND Study Group", "SUNRRISE Study Group", "Interdisciplinary Plant Science Consortium",
            "on behalf of the COACT group", "The UPMC REMAP-COVID Group, on behalf of the REMAP-CAP Investigators",
            "Vaccination60+ study group", "CoDaP investigators", "Directorate-General for Environment",
            "Barcelona Declaration on Open Research Information", "On Behalf Of The SnotWatch Collaboration Group",
            "for the Pediatric Acute & Critical care Medicine Asian Network (PACCMAN)",
            "Upmc Remap-Covid Investigators Remap-Cap Grp", "World Health Organization",
        ]:
            with self.subTest(group=group):
                self.assertEqual(split(group), (group, "", ""))
                self.assertEqual(surname_first(group), group)
        for person, family_name in [
            ("Anna Studyvin", "Studyvin"), ("Jan in 't Veld", "Veld"), ("Phan The Duy", "Duy"),
            ("Phuong The Nguyen", "Nguyen"), ("Marie Curie", "Curie"), ("Teamrat A. Ghezzehei", "Ghezzehei"),
            ("Mark Networkson", "Networkson"),
        ]:
            with self.subTest(person=person):
                self.assertEqual(family(person), family_name)

    def test_ris_gets_the_family_name_first_and_the_suffix_last(self):
        self.assertEqual(surname_first("Heather Piwowar"), "Piwowar, Heather")
        self.assertEqual(surname_first("Groth P"), "Groth, P")
        self.assertEqual(surname_first("Martin Luther King Jr."), "King, Martin Luther, Jr.")
        self.assertEqual(surname_first("Jack, Jr., Clifford R."), "Jack, Clifford R., Jr.")
        self.assertEqual(surname_first("Plato"), "Plato")

    def test_bibtex_gets_the_suffix_in_the_middle_and_a_group_in_braces(self):
        self.assertEqual(bibtex_name("Heather Piwowar"), "Piwowar, Heather")
        self.assertEqual(bibtex_name("Martin Luther King Jr."), "King, Jr., Martin Luther")
        self.assertEqual(bibtex_name("The RESPOND Study Group"), "{The RESPOND Study Group}")
        self.assertEqual(bibtex_name("Smith & Jones Consortium"), r"{Smith \& Jones Consortium}")
        self.assertEqual(bibtex_name("Plato"), "Plato", "one word needs no braces")
        self.assertTrue(server._is_et_al("Et al") and not server._is_et_al("Etal Smith"))


class AuthorShapesTest(unittest.TestCase):
    def test_a_name_given_as_one_string_is_read(self):
        data = record(raw("Heather Piwowar", "Jason Priem", "Ludo van der Waltman"))
        self.assertEqual(
            server._export_authors(data),
            [("Piwowar", "Heather", ""), ("Priem", "Jason", ""), ("van der Waltman", "Ludo", "")],
        )

    def test_a_family_and_a_given_name_are_used_as_they_are(self):
        data = record([{"family": "Ortega y Gasset", "given": "José"}, {"family": "", "given": "Voltaire"}])
        self.assertEqual(server._export_authors(data), [("Ortega y Gasset", "José", ""), ("Voltaire", "", "")])

    def test_a_record_can_hold_both_shapes(self):
        data = record([{"family": "Piwowar", "given": "Heather"}] + raw("Jason Priem"))
        self.assertEqual(server._export_authors(data), [("Piwowar", "Heather", ""), ("Priem", "Jason", "")])

    def test_the_family_and_given_name_win_where_an_author_has_both(self):
        data = record([{"family": "Piwowar", "given": "Heather", "raw_author_name": "H. Piwowar"}])
        self.assertEqual(server._export_authors(data), [("Piwowar", "Heather", "")])

    def test_a_librarys_dates_after_a_name_are_dropped(self):
        for name, wanted in [
            ("Martin, Gunther 1976-", ("Martin", "Gunther", "")),
            ("Morgan, Michael L. 1944-", ("Morgan", "Michael L.", "")),
            ("Austen, Jane, 1775-1817", ("Austen", "Jane", "")),
            ("Austen, Jane, 1775-1817.", ("Austen", "Jane", "")),
        ]:
            with self.subTest(name=name):
                self.assertEqual(server._export_authors(record(raw(name))), [wanted])
        # Digits that are not a pair of years leave the name a group's
        self.assertEqual(server._export_authors(record(raw("Vaccination60+ study group"))), [("Vaccination60+ study group", "", "")])

    def test_tags_entities_and_spare_commas_go(self):
        data = record(raw("Walton, Mark,", "  Jos&eacute;   <i>Ortega</i> y Gasset "))
        self.assertEqual(server._export_authors(data), [("Walton", "Mark", ""), ("Ortega y Gasset", "José", "")])

    def test_what_is_not_a_name_is_left_out(self):
        data = record([None, "Heather Piwowar", {}, {"raw_author_name": None}, {"raw_author_name": "  "}, {"raw_author_name": ","}, {"author_position": "first"}])
        self.assertEqual(server._export_authors(data), [])
        self.assertEqual(server._export_authors(record(None)), [])
        self.assertEqual(server._export_authors({}), [])


class ExportTest(unittest.TestCase):
    def test_ris_of_a_record_in_the_new_shape(self):
        data = record(raw("Heather Piwowar", "Groth P", "Martin Luther King Jr.", "The RESPOND Study Group"))
        self.assertEqual(
            [line for line in server._result_to_ris(data).splitlines() if line.startswith("AU")],
            ["AU  - Piwowar, Heather", "AU  - Groth, P", "AU  - King, Martin Luther, Jr.", "AU  - The RESPOND Study Group"],
        )

    def test_bibtex_of_a_record_in_the_new_shape(self):
        data = record(raw("Heather Piwowar", "Martin Luther King Jr.", "Smith & Jones Consortium"))
        entry = server._result_to_bibtex(data)
        self.assertEqual(entry.splitlines()[0], "@article{Piwowar2018,")
        self.assertEqual(
            bibtex_fields(entry)["author"],
            r"Piwowar, Heather and King, Jr., Martin Luther and {Smith \& Jones Consortium}",
        )

    def test_the_key_takes_the_family_name_whichever_shape_the_author_is_in(self):
        self.assertEqual(server._bibtex_keys([record(raw("Ludo van der Waltman"))]), ["vanderWaltman2018"])
        self.assertEqual(server._bibtex_keys([record(raw("Waltman, Ludo"))]), ["Waltman2018"])
        self.assertEqual(server._bibtex_keys([record([{"family": "Waltman", "given": "Ludo"}])]), ["Waltman2018"])
        self.assertEqual(server._bibtex_keys([record(raw("World Health Organization"))]), ["WorldHealthOrganization2018"])

    def test_et_al_is_not_an_author(self):
        data = record(raw("Heather Piwowar", "et al."))
        self.assertEqual([line for line in server._result_to_ris(data).splitlines() if line.startswith("AU")], ["AU  - Piwowar, Heather"])
        # BibTeX has its own word for it
        self.assertEqual(bibtex_fields(server._result_to_bibtex(data))["author"], "Piwowar, Heather and others")
        # On its own it names nobody
        alone = server._result_to_bibtex(record(raw("et al.")))
        self.assertNotIn("author", bibtex_fields(alone))
        self.assertEqual(alone.splitlines()[0], "@article{unknown2018,")

    def test_a_name_is_escaped_for_latex(self):
        data = record(raw("Mary_Ann O'Brien", "R&D {Lab} 42"))
        self.assertEqual(bibtex_fields(server._result_to_bibtex(data))["author"], r"O'Brien, Mary\_Ann and {R\&D \{Lab\} 42}")


class ShownWithAResultTest(unittest.TestCase):
    def test_names_in_the_new_shape_are_shown_as_written(self):
        data = record(raw("Heather Piwowar", "  Jason   Priem ", "The RESPOND Study Group"))
        self.assertEqual(server._get_authors(data), "Heather Piwowar; Jason Priem; The RESPOND Study Group")
        self.assertIn("Authors: Heather Piwowar; Jason Priem", server._format_result(1, data))
        self.assertIn("Authors: Heather Piwowar; Jason Priem", server._format_lookup(data))

    def test_names_in_the_old_shape_are_shown_as_before(self):
        data = record([{"family": "Piwowar", "given": "Heather"}, {"given": "Voltaire"}])
        self.assertEqual(server._get_authors(data), "Piwowar, Heather; Voltaire")

    def test_a_record_without_authors_says_so(self):
        for authors in (None, [], [{}], [None], [{"raw_author_name": ""}]):
            with self.subTest(authors=authors):
                self.assertEqual(server._get_authors(record(authors)), "Unknown")


if __name__ == "__main__":
    unittest.main()
