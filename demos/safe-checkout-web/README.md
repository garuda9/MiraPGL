# Safe Checkout Web Storefront Demo

Runnable local storefront pairing a static HTML frontend with a zero-dependency Python HTTP server that executes real `mirapgl.py check` and `mirapgl.py run` validation on each checkout.

## Run

    python demos/safe-checkout-web/server.py

Open `http://127.0.0.1:8765` in your browser. Try increasing quantities past the carrier weight limit (or setting all quantities to `0`) to watch the MiraPGL `require` contract block the checkout.