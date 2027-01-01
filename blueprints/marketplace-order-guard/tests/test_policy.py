import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import server

class TestMarketplaceOrderGuard(unittest.TestCase):
    def test_policy_integrity_passes(self):
        sha = server.verify_policy_integrity()
        self.assertEqual(len(sha), 64)

    def test_happy_path_approved(self):
        params, err = server.validate_payload({
            "subtotal_cents": 6796,
            "discount_cents": 500,
            "item_count": 4,
            "parcel_mass_kg": 1.3,
            "carrier_limit_kg": 2.0,
        })
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertIn("[SAFETY] PASS", res["safety"])
        self.assertIn("net_cents=6296", res["output"])

    def test_reject_zero_items(self):
        _, err = server.validate_payload({
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": 0,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err[0], "CONTRACT_ITEMS")

    def test_reject_negative_subtotal(self):
        _, err = server.validate_payload({
            "subtotal_cents": -500, "discount_cents": 0, "item_count": 1,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err[0], "CONTRACT_SUBTOTAL")

    def test_reject_excessive_discount(self):
        _, err = server.validate_payload({
            "subtotal_cents": 1000, "discount_cents": 1200, "item_count": 1,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err[0], "CONTRACT_DISCOUNT")

    def test_reject_overweight_parcel(self):
        _, err = server.validate_payload({
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": 2,
            "parcel_mass_kg": 3.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err[0], "CONTRACT_OVERWEIGHT")

    def test_reject_nan_and_string_injection(self):
        _, err1 = server.validate_payload({
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": 1,
            "parcel_mass_kg": float("nan"), "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err1[0], "NON_FINITE")
        _, err2 = server.validate_payload({
            "subtotal_cents": "1000; drop table orders", "discount_cents": 0, "item_count": 1,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err2[0], "INVALID_TYPE")

    def test_reject_boolean_as_int(self):
        _, err = server.validate_payload({
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": True,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err[0], "INVALID_TYPE")

if __name__ == "__main__":
    unittest.main()