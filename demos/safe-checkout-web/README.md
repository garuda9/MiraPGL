# Safe Checkout Web Storefront Demo

Runnable local storefront pairing a static HTML frontend with a zero-dependency Python HTTP wrapper around the static, SHA-256-pinned `policy.mj` checkout contract (`policy.sha256`). Pricing, parcel mass, carrier weight limit, and ETA uncertainty live in `policy.mj` and are evaluated in-process by the MiraPGL runtime; no `.mj` source is generated per request.

## Run

    python demos/safe-checkout-web/server.py

Open `http://127.0.0.1:8765` in your browser. Try increasing quantities past the carrier weight limit (or setting all quantities to `0`) to watch the MiraPGL `require` contract block the checkout.