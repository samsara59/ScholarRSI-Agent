import unittest

from scholar_rsi.services.critic_service import CriticService


class TestCriticPDFGrounding(unittest.TestCase):

    def setUp(self):
        self.service = object.__new__(CriticService)

    def ground(self, quote, paragraphs, index=1):
        result = self.service._ground_findings(
            [{
                "quote": quote,
                "paragraph_index": index,
            }],
            paragraphs,
        )
        return result[0]

    def test_pdf_line_break_gen_erating(self):
        paragraph = (
            "A calendar app simplifies scheduling by gen-\n"
            "erating reminders for each upcoming event."
        )
        quote = (
            "A calendar app simplifies scheduling by generating "
            "reminders for each upcoming event."
        )
        finding = self.ground(quote, [paragraph])
        self.assertEqual(finding["grounding_status"], "GROUNDED")

    def test_pdf_ligature_and_hyphenation(self):
        paragraph = (
            "For each scheduled trip, the oﬃce checks the conﬁrma-\n"
            "tion number and records the departure and arrival times "
            "on a printed timetable for the station."
        )
        quote = (
            "For each scheduled trip, the office checks the confirmation "
            "number and records the depar-ture and arri-val times "
            "on a printed timetable for the station."
        )
        finding = self.ground(quote, [paragraph])
        self.assertEqual(finding["grounding_status"], "GROUNDED")

    def test_chinese_translation_not_present_must_fail(self):
        paragraph = "The city library extends its opening hours on weekends."
        quote = "市图书馆在周末延长开放时间。"
        finding = self.ground(quote, [paragraph])
        self.assertEqual(finding["grounding_status"], "FAILED")

    def test_unique_quote_recovers_wrong_paragraph_index(self):
        paragraphs = [
            "This is an unrelated first paragraph.",
            "The unique source evidence sentence is located here.",
            "This is another unrelated paragraph.",
        ]

        finding = self.ground(
            "The unique source evidence sentence",
            paragraphs,
            index=1,
        )

        self.assertEqual(finding["grounding_status"], "GROUNDED")
        self.assertEqual(finding["paragraph_index"], 2)

    def test_ambiguous_cross_paragraph_match_is_not_guessed(self):
        paragraphs = [
            "The same quoted evidence appears here.",
            "The same quoted evidence appears here.",
        ]

        finding = self.ground(
            "The same quoted evidence",
            paragraphs,
            index=3,
        )

        self.assertEqual(finding["grounding_status"], "FAILED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
