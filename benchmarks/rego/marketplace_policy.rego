# marketplace-order-guard — OPA/Rego reference port for the head-to-head
# benchmark harness (benchmarks/head_to_head.py).
#
# This is a faithful, line-by-line translation of the MiraPGL policy in
# blueprints/marketplace-order-guard/policy.mj so the harness compares the
# SAME rules across engines. It is benchmark input only; the authoritative
# production policy remains the SHA-256-pinned policy.mj.
#
# NOTE: Rego has no physical units. cm/g quantities are plain numbers, and the
# dimensional contracts (girth in cm, mass in g/kg) are enforced numerically.

package marketplace.order

import future.keywords.in

default decision := {"approved": false, "reason": "internal_error"}

# ---- Multi-item invoice totals ----
totals := t if {
    some items in input.items
    is_array(input.items)
    t := {
        "subtotal_cents": sum([item.price_cents * item.qty | item := input.items[_]]),
        "item_count": sum([item.qty | item := input.items[_]]),
        "parcel_mass_g": sum([item.mass_g * item.qty | item := input.items[_]]),
    }
}

per_item_ok if {
    every item in input.items {
        item.sku != ""
        count(item.sku) <= 64
        item.qty >= 1
        item.qty <= 10
        item.price_cents >= 1
        item.price_cents <= 500000
        item.mass_g >= 1.0
        item.mass_g <= 30000.0
        item.len_cm >= 0.1
        item.len_cm <= 150.0
        item.wid_cm >= 0.1
        item.wid_cm <= 150.0
        item.hei_cm >= 0.1
        item.hei_cm <= 150.0
        item.len_cm + 2 * (item.wid_cm + item.hei_cm) <= 330.0
        item.len_cm * item.wid_cm * item.hei_cm <= 250000.0
    }
}

promo_cents := floor(input.subtotal_cents * input.promo_percent / 100) if {
    object.get(input, "promo_percent", 0.0) > 0
} else := 0

# ---- Full decision ----
decision := {
    "approved": true,
    "item_count": totals.item_count,
    "subtotal_cents": totals.subtotal_cents,
    "discount_cents": promo_cents,
    "net_total_cents": totals.subtotal_cents - promo_cents,
    "parcel_mass_kg": totals.parcel_mass_g / 1000.0,
    "fraud_score": object.get(input, "failed_payments_last_hour", 0) * 2 + object.get(input, "refunds_last_hour", 0),
} if {
    is_array(input.items)
    count(input.items) >= 1
    count(input.items) <= 10
    per_item_ok
    totals.item_count > 0
    totals.item_count <= 100
    promo_cents >= 0
    promo_cents <= 50000
    promo_cents <= totals.subtotal_cents
    totals.subtotal_cents - promo_cents >= object.get(input, "min_net_total_cents", 0)
    object.get(input, "orders_last_hour", 0) >= 0
    object.get(input, "orders_last_hour", 0) <= 30
    object.get(input, "failed_payments_last_hour", 0) >= 0
    object.get(input, "failed_payments_last_hour", 0) <= 5
    object.get(input, "refunds_last_hour", 0) >= 0
    object.get(input, "refunds_last_hour", 0) <= 3
    object.get(input, "failed_payments_last_hour", 0) * 2 + object.get(input, "refunds_last_hour", 0) <= 10
    object.get(input, "account_age_days", 365) >= 0
    totals.parcel_mass_g > 0
    totals.parcel_mass_g <= input.carrier_limit_kg * 1000
    input.carrier_limit_kg <= 100
    object.get(input, "eta_hours", 48.0) > 0
    object.get(input, "eta_hours", 48.0) + object.get(input, "eta_uncertainty_hours", 6.0) <= 240
    not cancel_request_out_of_window
}

cancel_request_out_of_window if {
    object.get(input, "cancel_request", false) == true
    object.get(input, "minutes_since_order", 0.0) > 60.0
}
