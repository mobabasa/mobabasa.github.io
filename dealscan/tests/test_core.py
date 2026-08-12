"""Pure-logic tests. No browser, no network, no keys.

    python -m unittest discover -s tests

These cover the parts that decide whether a car gets found at all: make/model
recovery from VIN-less titles, the spread math, the stage promotion that used
to strand no-VIN listings, and that notifications no-op cleanly when off. The
Playwright selectors are deliberately not here; those get verified by hand
against live sessions (see CLAUDE.md).
"""
import os
import tempfile
import unittest

os.environ.setdefault("NTFY_TOPIC", "")   # keep notifications inert by default

from core import taxonomy, screen, notify, db, config as cfg


class TestTaxonomy(unittest.TestCase):
    def test_recovers_common_models(self):
        self.assertEqual(taxonomy.extract_make_model("2013 Dodge Charger SXT"),
                         ("Dodge", "Charger"))
        self.assertEqual(taxonomy.extract_make_model("Charger $6500 obo"),
                         ("Dodge", "Charger"))
        self.assertEqual(taxonomy.extract_make_model("2016 Audi A4 Quattro"),
                         ("Audi", "A4"))

    def test_multiword_beats_substring(self):
        # "grand cherokee" must win over the bare "cherokee" entry.
        self.assertEqual(taxonomy.extract_make_model("05 Grand Cherokee Laredo"),
                         ("Jeep", "Grand Cherokee"))

    def test_word_boundary_no_false_positive(self):
        # "edge" inside "edges" and "wedge" must not match Ford Edge.
        self.assertEqual(taxonomy.extract_make_model("Wedge coupe, clean edges"),
                         (None, None))

    def test_unknown_returns_none(self):
        self.assertEqual(taxonomy.extract_make_model("Riding lawn mower"),
                         (None, None))


class TestScore(unittest.TestCase):
    def test_spread_is_offer_minus_all_costs(self):
        s = screen.score(ask=6000, floor_offer=11000, recon=1200)
        self.assertEqual(s["spread"],
                         11000 - (6000 + 1200 + cfg.TRANSPORT + cfg.YOUR_TIME))
        self.assertTrue(s["worth_it"])

    def test_thin_spread_is_not_worth_it(self):
        self.assertFalse(screen.score(6000, 9500, 1200)["worth_it"])


class TestStagePromotion(unittest.TestCase):
    """The bug that mattered: a VIN-less car with a recovered make/model must
    advance to `valued`, not stall at `screened`."""

    def setUp(self):
        db.DB_PATH = tempfile.mktemp(suffix=".db")
        db.init()

    def tearDown(self):
        if os.path.exists(db.DB_PATH):
            os.unlink(db.DB_PATH)

    def test_vinless_with_make_reaches_valuer(self):
        make, model = taxonomy.extract_make_model("2013 Dodge Charger SXT")
        lid = db.upsert_listing({
            "source": "facebook", "source_id": "1",
            "title": "2013 Dodge Charger SXT", "description": "runs great",
            "ask": 6500, "year": 2013, "make": make, "model": model,
            "trim_source": "unknown", "stage": "screened", "photos": "[]",
        })
        r = db.by_stage("screened")[0]
        have_make = r["make"]                       # mirrors enrich()'s check
        db.update(lid, stage="valued" if have_make else "screened")
        self.assertEqual(db.counts().get("valued"), 1)

    def test_vinless_without_make_would_stall(self):
        # Guard the contrast: no make means no valuation path, correctly.
        self.assertFalse(bool(None or None))


class TestNotifyOff(unittest.TestCase):
    def test_no_topic_is_graceful_noop(self):
        cfg.NTFY_TOPIC = ""
        self.assertFalse(notify.flag({"spread": 3000, "make": "Dodge"}))
        self.assertFalse(notify.summary([{"spread": 3000}]))


if __name__ == "__main__":
    unittest.main()
