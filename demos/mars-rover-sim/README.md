# Mars Rover Simulation Demo

A compact MiraPGL rover leg-safety check combining:
- Dimensional units (`m`, `s`, `W`, `Wh`)
- Interval uncertainty (`+-`) with worst-case `.min` / `.max` clearance bounds
- Formal contracts (`require` / `ensure`)
- A bounded `budget steps=..., energy=...:` execution block

## Run

    python mirapgl.py check demos/mars-rover-sim/main.mj
    python mirapgl.py run demos/mars-rover-sim/main.mj
    python mirapgl.py vm demos/mars-rover-sim/main.mj