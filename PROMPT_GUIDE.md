# PROMPT_GUIDE.md — Authoritative AI Coding Guide for MiraPGL v1.0.0

> **Single-Document Grounding Spec**: Read this guide (or `spec/ai_spec.json` / `mirapgl ai-spec`) before writing `.mj` code. Following these exact rules yields **zero syntax/static errors and zero runtime errors on the first try**.

---

## 1. Golden Rules (Zero-Error Checklist)

1. **Declare every variable** with `let x = ...` or `const X = ...` (never bare `x = ...` for new variables).
2. **Lowercase literals only**: `true`, `false`, `none` (never `True`, `False`, `None`, `null`, `undefined`).
3. **Functions**: `fn name(a, b):` or typed `fn name(a: m, b: s) -> m/s:` with **4-space indentation** (never `def`, `function`, `{}` blocks, or `;`).
4. **Logical & comparison operators**: `==`, `!=`, `<`, `<=`, `>`, `>=`, `and`, `or`, `not`, `in`, `not in` (never `===`, `!==`, `&&`, `||`, `!`).
5. **Attach 5D physical units directly to literals**: `899 kg`, `3.72 m/s2`, `14 min`, `12 V`, `2.5 A`, `100 kPa`, `25 degC`. Convert compatible units with `.to("unit")`.
6. **Guard divisors and bounds**: use `require b != 0, "msg"` or `try: ... catch err: ...` so division by zero or invalid inputs never fail unexpectedly.
7. **Contextual keywords**: `struct`, `use`, `test`, `catch`, `finally` only act as keywords in statement header position; they remain valid identifier names elsewhere.
8. **Built-in packages**: use `use astro`, `use dtn-bpv7 as dtn`, `use tensor`, `use web`, `use crypto`. Avoid `read_file`/`write_file`/`ffi_call` or filesystem `import "path"` when targeting sandboxed execution.
9. **Linear ownership**: after `let moved = move(buf)`, never read `buf` again (`PYR-ERR-0002`).
10. **Constant immutability**: never reassign a `const` variable or mutate a `const` list/dict (e.g., `const a = [1]` followed by `a[0] = 2` is blocked).

---

## 2. Exact Grammar & Control Flow

```mirapgl
# Bindings & Compound Assignment
let count = 0
const G_MARS = 3.72 m/s2
count += 5
count -= 1
count *= 2
count = count // 3   # integer floor division (supported compound ops: +=, -=, *=, /=)
let p = 2 ** 10      # exponentiation (right-associative, tighter than unary -)

# Conditionals (elif, elseif, else if all work)
if count > 10:
    print("high")
else if count > 0:
    print("nominal")
else:
    print("idle")

# Loops & break / continue
for i in range(0, 10):
    if i == 2:
        continue
    if i == 7:
        break
    print(i)

# Iterate over strings and dicts directly
for ch in "ARES":
    print(ch)

# Pattern Matching
let phase = "EDL"
match phase:
    "CRUISE" => print("Cruising")
    "EDL" =>
        print("Entry, Descent, Landing")
    _ => print("Standby")

# Structured Error Handling (BudgetError always propagates!)
try:
    fail "recoverable sensor timeout"
catch err:
    print(f"Caught {err.code} ({err.category}): {err.message}")
finally:
    print("Cleanup complete")
```

---

## 3. Functions, Lambdas, Structs, F-Strings & Slicing

```mirapgl
# Typed function with contracts
fn speed(dist: m, dt: s) -> m/s:
    require dt > 0 s, "dt must be positive"
    let v = dist / dt
    ensure v >= 0 m/s, "speed must be non-negative"
    return v

# Lambdas / Closures (both forms supported)
let double = (x) => x * 2
let add_k = fn(x, k): x + k
let nums = [1, 2, 3, 4]
let evens = filter((x) => x % 2 == 0, nums)
let total = reduce((a, b) => a + b, map(double, evens), 0)

# Indexing & Slicing (negative indices supported)
let last = nums[-1]      # 4
let mid = nums[1:3]      # [2, 3]
let tail = nums[-2:]     # [3, 4]
nums[0] = 99             # in-place list/dict mutation on `let` containers

# Typed Structs
struct RoverState:
    name: str
    energy: Wh = 420 Wh

let rover = RoverState(name="Ares-7")
rover.energy -= 20 Wh
print(f"{rover.name} battery: {rover.energy:.1f}")
```

---

## 4. 5D Physical & Electrical Units (`spec/units.json`)

Dimensions: **`(L, T, M, K, I)`** = Length (`m`), Time (`s`), Mass (`kg`), Temperature (`K`), Electric Current (`A`).

| Category | Canonical Units | Aliases / Compound |
| :--- | :--- | :--- |
| **Length** | `m`, `cm`, `mm`, `km`, `au`, `ft`, `mi` | `meter(s)`, `kilometer(s)`, `foot`, `feet`, `mile(s)` |
| **Time** | `s`, `ms`, `min`, `hr`, `sol` | `sec(s)`, `second(s)`, `minute(s)`, `hour(s)`, `sols` |
| **Mass** | `kg`, `g`, `t`, `lb` | `kilogram(s)`, `gram(s)`, `ton(s)`, `tonne(s)`, `pound(s)` |
| **Temperature** | `K`, `degC` | `kelvin(s)`, `celsius` |
| **Velocity / Accel** | `mps`, `kmh`, `mps2` | `m/s`, `km/h`, `kmph`, `m/s2` |
| **Force / Energy / Power** | `N`, `kN`, `lbf`, `J`, `kJ`, `MJ`, `Wh`, `kWh`, `W`, `kW` | `newton(s)`, `joule(s)`, `watt_hour(s)`, `watt(s)` |
| **Pressure** | `Pa`, `kPa`, `MPa`, `bar`, `atm`, `psi` | `pascal(s)`, `kilopascal(s)`, `megapascal(s)`, `bars` |
| **Frequency** | `Hz`, `kHz`, `MHz`, `rpm` | `hertz`, `kilohertz`, `megahertz` |
| **Electrical** | `V`, `mV`, `A`, `mA`, `ohm` | `volt(s)`, `amp(s)`, `ampere(s)`, `milliamp(s)`, `ohms` |
| **Data & Angle** | `B`, `KB`, `MB`, `GB`, `pct`, `rad`, `deg` | `byte(s)`, `kilobyte(s)`, `percent`, `radian(s)`, `degree(s)` |

```mirapgl
let power = 24 V * 2.5 A        # -> 60 W (exact 5D dimensional match!)
let resistance = 24 V / 2 A     # -> 12 ohm
let press = 2.0 atm             # -> .to("kPa") => 202.6 kPa
define_unit("league", 4828.032 m)
let dist = quantity(2, "league")
print(dist.to("km"))
```

---

## 5. Six Next-Gen Pillars Reference

```mirapgl
# 1. Dimensional Units: .to("unit"), .si, .value, .unit, quantity(val, unit)
# 2. TMR Radiation Memory:
let mem = tmr(420 Wh, "bat")
inject_fault(mem, 1, -999 Wh)
let safe = read(mem)            # auto-heals -> 420 Wh; mem.healed == 1

# 3. Probabilistic Uncertainty (+-) with full interval propagation:
let a = 10.0 m +- 0.2 m
let b = 5.0 m +- 0.1 m
let total = a + b               # 15 m +- 0.3 m
require total.within(14.5 m, 15.5 m), "out of bounds"

# 4. Delay-Tolerant Networking (DTN):
link_delay("earth", 14 min)
send "SCIENCE_OK" -> "earth" priority=10, ttl=1 sol
advance_clock(14 min)
let msg = receive "earth"

# 5. Formal Safety Contracts:
let cond = true
require cond, "precondition"
ensure cond, "postcondition"

# 6. Hard Energy & Step Budgets:
budget energy=100 Wh, steps=5000:
    spend(12 Wh)
```

---

## 6. Complete Standard Library Signatures

- **Core**: `print(*args)`, `show(*args)`, `len(obj)`, `range(start, stop?, step?)`, `str(val)`, `int(val)`, `float(val)`, `abs(x)`, `round(x, digits?)`, `append(list, item)`, `pop(container, idx?)`, `extend(list, other)`, `move(val)`
- **Math & Vectors**: `math_sin(x)`, `math_cos(x)`, `math_tan(x)`, `math_asin(x)`, `math_acos(x)`, `math_atan2(y, x)`, `math_sqrt(x)`, `math_pow(x, y)`, `math_exp(x)`, `math_log(x, base?)`, `math_floor(x)`, `math_ceil(x)`, `math_pi`, `math_e`, `clamp(x, lo, hi)`, `lerp(a, b, t)`, `min(*args)`, `max(*args)`, `sum(iterable, start?)`, `vec_dot(a, b)`, `vec_norm(a)`
- **Collections & Functional**: `sorted(iterable, reverse?, key?)`, `reversed(iterable)`, `enumerate(iterable, start?)`, `zip(*iterables)`, `map(fn, iterable)`, `filter(fn, iterable)`, `reduce(fn, iterable, initial?)`, `any(iterable)`, `all(iterable)`, `keys(dict)`, `values(dict)`, `items(dict)`, `has_key(dict, key)`, `unique(iterable)`
- **Strings**: `split(s, sep?)`, `join(sep, items)`, `trim(s, chars?)`, `upper(s)`, `lower(s)`, `replace(s, old, new)`, `contains(haystack, needle)`, `starts_with(s, prefix)`, `ends_with(s, suffix)`, `ord(ch)`, `chr(code)`, `substr(s, start, length?)`, `fmt(template, *args)`
- **Data, Crypto, Time & Bitwise**: `json_encode(obj)`, `json_decode(s)`, `csv_parse(text)`, `csv_encode(rows)`, `sha256_hash(s)`, `hmac_sha256(key, msg)`, `utc_now()`, `bit_and(a, b)`, `bit_or(a, b)`, `bit_xor(a, b)`, `bit_shl(a, shift)`, `bit_shr(a, shift)`
- **Units & Deterministic RNG**: `quantity(val, unit)`, `define_unit(name, scale_qty)`, `set_seed(seed)`, `rand()`, `rand_range(lo, hi)`
- **Host I/O & FFI (non-sandbox only)**: `read_file(path)`, `write_file(path, content)`, `append_file(path, content)`, `file_exists(path)`, `write_bytes(path, data)`, `ffi_call(module, func, *args)`

---

## 7. Built-In Test Blocks & Verification Workflow

```mirapgl
test "orbital energy check":
    let ke = 0.5 * 1000 kg * (100 m/s) ** 2
    require ke == 5 MJ, "kinetic energy mismatch"
```

Always validate before delivery:
```powershell
python mirapgl.py check program.mj
python mirapgl.py lint program.mj
python mirapgl.py test program.mj
python mirapgl.py vm program.mj
```
