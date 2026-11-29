import unittest
from pixel_agency.duplicates import find_similar_reports, similarity_score

class DuplicateMatcherTests(unittest.TestCase):
    def test_similar_title_and_description_rank_high(self):
        score = similarity_score("App crashes on login", "Login screen closes after tapping sign in",
                                 "App crash during login", "The login screen closes after sign in is tapped")
        self.assertGreaterEqual(score, 0.32)

    def test_unrelated_reports_not_returned(self):
        target = {"id": 1, "title": "Login crash", "description": "App closes during sign in"}
        candidates = [{"id": 2, "title": "Change profile color", "description": "Need a dark theme"}]
        self.assertEqual(find_similar_reports(target, candidates), [])

    def test_excludes_self_and_deleted(self):
        target = {"id": 1, "title": "Login crash", "description": "App closes during sign in"}
        candidates = [dict(target), {"id": 2, "title": target["title"], "description": target["description"], "is_deleted": True}]
        self.assertEqual(find_similar_reports(target, candidates), [])

if __name__ == "__main__": unittest.main()
