# Safe Checkout Demo (MiraPGL)

Minimal e-commerce cart/checkout logic demonstrating:
- Formal contracts (`require` / `ensure`) preventing invalid quantities or negative totals
- Dimensional mass checking (`kg`) for parcel weight limits
- Interval uncertainty (`+-`) for delivery ETA windows
- Non-catchable `budget` bounds for checkout execution

## Run
    python mirapgl.py check demos/safe-checkout/main.mj
    python mirapgl.py run demos/safe-checkout/main.mj
    python mirapgl.py vm demos/safe-checkout/main.mj