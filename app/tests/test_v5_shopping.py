from contextlib import closing
import os
import unittest
from uuid import uuid4

from app.services.inventory_service import _resolve_product


class MatcherTests(unittest.TestCase):
    products = [
        {"product_id": 1, "product_name": "Clinical Brand 0.5 mg Tablet",
         "brand_name": "Clinical Brand", "generic_name": "Caravine", "strength": "0.5 mg", "dosage_form": "Tablet"},
        {"product_id": 2, "product_name": "Clinical Brand 5 mg Syrup",
         "brand_name": "Clinical Brand", "generic_name": "Caravine", "strength": "5 mg", "dosage_form": "Syrup"},
        {"product_id": 3, "product_name": "Caravane 5 mg Tablet",
         "generic_name": "Caravane", "strength": "5 mg", "dosage_form": "Tablet"},
    ]
    aliases = [{"product_id": 1, "alias": "CAV", "alias_type": "VERIFIED"}]

    def resolve(self, query):
        return _resolve_product(self.products, self.aliases, query)

    def test_deterministic_matching_preserves_constraints(self):
        for text, method in (
            ("Clinical Brand 0.5 mg Tablet", "EXACT"),
            ("  CLINICAL-BRAND 0.5mg tablets ", "NORMALIZED"),
            ("CAV", "ALIAS"),
            ("Caravine tablet", "CATALOGUE_NAME"),
            ("clinical 0.5 mg", "PARTIAL"),
        ):
            with self.subTest(text=text):
                product, matched, _ = self.resolve(text)
                self.assertEqual(product["product_id"], 1)
                self.assertEqual(matched, method)
        self.assertEqual(self.resolve("Caravine 5 mg capsule"), (None, None, []))
        self.assertEqual(self.resolve("Caravine 7 mg"), (None, None, []))
        self.assertEqual(self.resolve("Unrelated ZZZZZ"), (None, None, []))
        self.assertEqual(len(self.resolve("clinical brand")[2]), 2)

    def test_fuzzy_matches_only_return_confirmation_candidates(self):
        product, match, candidates = self.resolve("carvine 0.5 mg tablet")
        self.assertIsNone(product)
        self.assertIsNone(match)
        self.assertEqual([row["product_id"] for row in candidates], [1])
        self.assertEqual(candidates[0]["match_method"], "FUZZY")
        self.assertGreaterEqual(candidates[0]["match_score"], 75)
        self.assertEqual(self.resolve("Caravane 5 mg tablet")[0]["product_id"], 3)


@unittest.skipUnless(os.getenv("PHARMAGENT_ISOLATED_TEST") == "1", "Use the isolated test runner.")
class ShoppingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.database.db import get_connection
        with closing(get_connection()) as conn, conn:
            conn.executemany("""
                INSERT INTO medicines (product_id, product_name, price_inr, generic_name, brand_name, strength, dosage_form)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, [
                (92001, "V5 Pyrexol 500 mg Tablet", 60, "Pyrexol", "V5", "500 mg", "tablet"),
                (92002, "V5 Pyrexol 650 mg Tablet", 90, "Pyrexol", "V5", "650 mg", "tablet"),
                (92003, "V5 Zintavir 10 mg Capsule", 30, "Zintavir", "V5", "10 mg", "capsule"),
                (92004, "V5 Pyrexol 250 mg Syrup", 70, "Pyrexol", "V5", "250 mg", "syrup"),
            ])
            conn.executemany("""
                INSERT INTO medicines (product_id, product_name, price_inr, generic_name, strength, dosage_form)
                VALUES (?, ?, 10, 'Vidamax', ?, 'tablet')
            """, [(93000 + strength, f"Vidamax {strength} mg Tablet", f"{strength} mg") for strength in range(1, 7)])
            conn.executemany("""
                INSERT INTO prescription_policies VALUES (?, ?, 'ISOLATED FIXTURE', NULL)
            """, [(92001, "FALSE"), (92002, "TRUE"), (92003, "FALSE"), (92004, "FALSE")])
            conn.executemany("""
                INSERT INTO inventory(product_id, stock_quantity, inventory_source) VALUES (?, ?, 'SIMULATED')
            """, [(92001, 20), (92002, 20), (92003, 20), (92004, 0)])

    def setUp(self):
        from app.agents.supervisor_agent import supervisor_agent
        from app.tests.test_utils import create_test_customer
        self.agent = supervisor_agent
        self.customer = create_test_customer()
        self.session = uuid4().hex

    def send(self, text, source="text"):
        return self.agent.process_message(text, self.customer, self.session, source)

    def cart(self):
        cart = self.agent.get_active_cart(self.customer)
        return {row["product_id"]: row["quantity"] for row in cart["items"]} if cart else {}

    def test_generic_search_cards_quantity_cart_changes_and_expiry(self):
        first = self.send("I need some Pyrexol")
        self.assertEqual(first["stage"], "SELECT_PRODUCT")
        candidates = first["candidates"]
        self.assertEqual(len(candidates), 3)
        self.assertEqual({row["stock_quantity"] for row in candidates}, {0, 20})
        self.assertEqual({row["prescription_status"] for row in candidates}, {"TRUE", "FALSE"})
        selection = candidates[0]["select_command"]
        self.assertEqual(self.send(selection)["stage"], "SELECT_QUANTITY")
        self.assertEqual(self.cart(), {})
        self.assertIn("expired", self.send(selection)["response"])
        self.assertEqual(self.send("2")["stage"], "ADDED_TO_CART")
        self.assertEqual(self.cart(), {92001: 2})
        self.send("make it 3")
        self.assertEqual(self.cart(), {92001: 3})
        self.send("add one more")
        self.assertEqual(self.cart(), {92001: 4})
        self.send("remove that medicine")
        self.assertEqual(self.cart(), {})
        self.assertIn("expired", self.send(selection)["response"])

    def test_product_filters_and_numbered_quantity_keep_the_catalogue_choice(self):
        self.assertEqual(self.send("I need some Pyrexol")["stage"], "SELECT_PRODUCT")
        available = self.send("show only available products")
        self.assertEqual([row["product_id"] for row in available["candidates"]], [92001, 92002])
        narrowed = self.send("show me the 500 mg tablet")
        self.assertEqual([row["product_id"] for row in narrowed["candidates"]], [92001])
        chosen = self.send("add two of the first product")
        self.assertEqual(chosen["stage"], "CONFIRM_PRODUCT")
        self.assertEqual(self.cart(), {})
        self.send("yes")
        self.assertEqual(self.cart(), {92001: 2})

    def test_other_options_advances_to_next_page_and_invalidates_old_cards(self):
        first = self.send("I need some Vidamax")
        self.assertEqual(len(first["candidates"]), 5)
        next_page = self.send("show me other options")
        self.assertEqual([item["product_id"] for item in next_page["candidates"]], [93006])
        self.assertIn("expired", self.send(first["candidates"][0]["select_command"])["response"])

    def test_direct_strength_and_form_and_ambiguous_quantity_preservation(self):
        self.assertEqual(self.send("Add 2 Pyrexol 500 mg tablets")["stage"], "ADDED_TO_CART")
        self.assertEqual(self.cart(), {92001: 2})
        self.assertEqual(self.send("I need 2 Pyrexol")["stage"], "SELECT_STRENGTH")
        self.assertEqual(self.send("the third one")["stage"], "ADDED_TO_CART")
        self.assertEqual(self.cart(), {92001: 2, 92002: 2})

    def test_ambiguous_batch_preserves_quantity_and_applies_once(self):
        reply = self.send("I need 2 Pyrexol and 1 Zintavir")
        self.assertEqual(reply["stage"], "SELECT_PRODUCT")
        self.assertEqual(self.cart(), {})
        second = self.send("the cheaper one")
        self.assertEqual(second["stage"], "CONFIRM_VOICE_ORDER")
        self.assertEqual(self.cart(), {})
        self.assertEqual(self.send("yes")["stage"], "ADDED_TO_CART")
        self.assertEqual(self.cart(), {92001: 2, 92003: 1})
        self.send("yes")
        self.assertEqual(self.cart(), {92001: 2, 92003: 1})
        self.assertEqual(self.send("Proceed to checkout")["stage"], "CHECKOUT_VALIDATED")

    def test_voice_card_adds_the_selected_product_only_after_confirmation(self):
        first = self.send("I need 2 Pyrxol", "voice")
        selected = next(row for row in first["candidates"] if row["product_id"] == 92001)
        self.assertEqual(self.send(selected["select_command"], "voice")["stage"], "CONFIRM_PRODUCT")
        self.assertEqual(self.cart(), {})
        self.assertIn("expired", self.send(selected["select_command"], "voice")["response"])
        self.assertEqual(self.send("yes", "voice")["stage"], "ADDED_TO_CART")
        self.assertEqual(self.cart(), {92001: 2})

    def test_voice_typo_confirmation_cancellation_and_session_isolation(self):
        first = self.send("I need 2 Pyrxol", "voice")
        self.assertTrue(first["candidates"])
        self.assertTrue(all(row["match_method"] == "FUZZY" for row in first["candidates"]))
        self.assertEqual(self.cart(), {})
        command = first["candidates"][0]["select_command"]
        other_session = self.agent.process_message(command, self.customer, "other-session", "voice")
        self.assertIn("expired", other_session["response"])
        other_customer = self.agent.process_message(command, "other-customer", self.session, "voice")
        self.assertIn("expired", other_customer["response"])
        self.assertEqual(self.send("cancel that", "voice")["stage"], None)
        self.assertEqual(self.cart(), {})


if __name__ == "__main__":
    unittest.main()
