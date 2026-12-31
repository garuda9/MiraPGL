"""
MiraPGL First-Shot AI Evaluation Suite (R2 — 28 Diverse Engineering Tasks)
Evaluates 28 canonical engineering tasks across all 4 execution/verification gates:
  1. StaticSafetyChecker (pre-execution verification)
  2. Interpreter (reference runtime, 0 runtime errors + functional output check)
  3. MiraPGLVM (native bytecode execution, 0 VMUnsupported, identical output)
  4. RustCodegen (zero-GC Rust emission + structural/semantic prelude validation)
"""

import os
import re
import shutil
import sys
import tempfile
from typing import Callable, Dict, List, Set, Tuple

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from mirapgl import (
    EnvironmentManager,
    Interpreter,
    MiraPGLVM,
    RustCodegen,
    StaticSafetyChecker,
    VMUnsupported,
)
from mirapgl.backends.rust_codegen import RUST_RUNTIME_PRELUDE


def _strip_rust_strings_and_comments(code: str) -> str:
    """Strip Rust comments, string literals, raw strings, and char literals for delimiter checks."""
    out: List[str] = []
    i = 0
    n = len(code)
    while i < n:
        c = code[i]
        # Line comment
        if c == "/" and i + 1 < n and code[i + 1] == "/":
            while i < n and code[i] != "\n":
                i += 1
            continue
        # Block comment (supports nesting)
        if c == "/" and i + 1 < n and code[i + 1] == "*":
            depth = 1
            i += 2
            while i < n and depth > 0:
                if code[i] == "/" and i + 1 < n and code[i + 1] == "*":
                    depth += 1
                    i += 2
                elif code[i] == "*" and i + 1 < n and code[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            continue
        # Raw string r#"..."# or r"..."
        if c == "r" and i + 1 < n and (code[i + 1] == "#" or code[i + 1] == '"'):
            j = i + 1
            hashes = 0
            while j < n and code[j] == "#":
                hashes += 1
                j += 1
            if j < n and code[j] == '"':
                j += 1
                closer = '"' + ("#" * hashes)
                end = code.find(closer, j)
                if end == -1:
                    raise AssertionError("Unterminated Rust raw string literal")
                i = end + len(closer)
                continue
        # Regular / byte string
        if c == '"' or (c == "b" and i + 1 < n and code[i + 1] == '"'):
            i += 2 if c == "b" else 1
            closed = False
            while i < n:
                if code[i] == "\\":
                    i += 2
                    continue
                if code[i] == '"':
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise AssertionError("Unterminated Rust string literal")
            continue
        # Char literal vs lifetime ('a)
        if c == "'":
            if i + 2 < n and code[i + 1] == "\\":
                end_c = i + 4 if (i + 3 < n and code[i + 3] == "'") else (i + 3 if (i + 2 < n and code[i + 2] == "'") else -1)
                if end_c != -1:
                    i = end_c
                    continue
            if i + 2 < n and code[i + 2] == "'":
                i += 3
                continue
        out.append(c)
        i += 1
    return "".join(out)


def validate_emitted_rust(rs_code: str, label: str = "<program>") -> None:
    """Offline structural and semantic validator for RustCodegen output."""
    if "/* inferred */ _" in rs_code:
        raise AssertionError(f"[{label}] Unresolved '/* inferred */ _' type marker in Rust codegen")
    if "// TODO lower:" in rs_code:
        raise AssertionError(f"[{label}] Found '// TODO lower:' marker in Rust codegen")
    if "fn main()" not in rs_code:
        raise AssertionError(f"[{label}] Missing 'fn main()' in emitted Rust")

    stripped = _strip_rust_strings_and_comments(rs_code)
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {v: k for k, v in pairs.items()}
    stack: List[str] = []
    for ch in stripped:
        if ch in pairs:
            stack.append(ch)
        elif ch in closing:
            if not stack or stack[-1] != closing[ch]:
                raise AssertionError(f"[{label}] Unbalanced Rust delimiter {ch!r}")
            stack.pop()
    if stack:
        raise AssertionError(f"[{label}] Unclosed Rust delimiters remaining: {stack!r}")

    prelude_defs: Set[str] = set(re.findall(r"\bfn\s+(rt_[A-Za-z0-9_]+)\s*\(", RUST_RUNTIME_PRELUDE))
    # Also include fn rt_* generated dynamically if any
    all_defs: Set[str] = set(re.findall(r"\bfn\s+(rt_[A-Za-z0-9_]+)\s*\(", rs_code)) | prelude_defs

    main_idx = rs_code.find("fn main()")
    user_part = rs_code[main_idx:] if main_idx != -1 else rs_code
    referenced_rt = set(re.findall(r"\b(rt_[A-Za-z0-9_]+)\s*\(", user_part))
    missing_rt = sorted(referenced_rt - all_defs)
    if missing_rt:
        raise AssertionError(f"[{label}] Emitted Rust references undefined rt_* helpers: {missing_rt}")

    stripped_user = _strip_rust_strings_and_comments(user_part)
    if re.search(r"(?:\(|,\s*)_rt\)", stripped_user):
        raise AssertionError(f"[{label}] main() passes owned '_rt' instead of '&mut _rt'")

    for m in re.finditer(r"catch_unwind\s*\(", stripped_user):
        pos = m.end() - 1
        depth = 0
        idx = pos
        while idx < len(stripped_user):
            if stripped_user[idx] == "(":
                depth += 1
            elif stripped_user[idx] == ")":
                depth -= 1
                if depth == 0:
                    break
            idx += 1
        closure_src = stripped_user[pos : idx + 1]
        if re.search(r"\b(?:break|continue)\s*;", closure_src):
            raise AssertionError(f"[{label}] catch_unwind closure contains raw break;/continue;")

    # Verify break/continue (including _CtrlFlow::Break => break / Continue => continue)
    # are never emitted outside a while/for/loop block anywhere in the generated user section.
    user_section = (
        rs_code[len(RUST_RUNTIME_PRELUDE) :]
        if rs_code.startswith(RUST_RUNTIME_PRELUDE)
        else user_part
    )
    stripped_section = _strip_rust_strings_and_comments(user_section)
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[{}();]", stripped_section)
    brace_stack: List[str] = []
    pending_loop = False
    pending_fn = False
    paren_depth = 0
    for tok in toks:
        if tok == "(":
            paren_depth += 1
        elif tok == ")":
            paren_depth = max(0, paren_depth - 1)
        elif tok in ("for", "while", "loop") and paren_depth == 0:
            pending_loop = True
        elif tok == "fn" and paren_depth == 0:
            pending_fn = True
            pending_loop = False
        elif tok == ";" and paren_depth == 0:
            pending_loop = False
            pending_fn = False
        elif tok == "{":
            if paren_depth == 0 and pending_fn:
                brace_stack.append("fn")
            elif paren_depth == 0 and pending_loop:
                brace_stack.append("loop")
            else:
                brace_stack.append("block")
            if paren_depth == 0:
                pending_loop = False
                pending_fn = False
        elif tok == "}":
            if brace_stack:
                brace_stack.pop()
        elif tok in ("break", "continue"):
            in_loop = False
            for scope in reversed(brace_stack):
                if scope == "loop":
                    in_loop = True
                    break
                if scope == "fn":
                    break
            if not in_loop:
                raise AssertionError(f"[{label}] '{tok}' emitted outside any while/for/loop block")


def _check_lines(expected: List[str]) -> Callable[[List[str]], None]:
    def _fn(out: List[str]) -> None:
        assert out == expected, f"Expected {expected!r}, got {out!r}"
    return _fn


def _check_contains(*needles: str) -> Callable[[List[str]], None]:
    def _fn(out: List[str]) -> None:
        joined = "\n".join(out)
        for n in needles:
            assert n in joined, f"Expected {n!r} in output:\n{joined}"
    return _fn


TASKS: List[Tuple[str, str, Callable[[List[str]], None]]] = [
    (
        "01_mars_climate_orbiter_units",
        """
const MARS_G = 3.72 m/s2
let mass = 899 kg
let weight = mass * MARS_G
let dist = 4.5 km
let dur = 2 hr
let speed = (dist / dur).to("kmh")
let energy = (weight * 10 m).to("kJ")
print(weight)
print(speed)
print(energy)
""",
        _check_contains("3344 N", "2.25 km/h", "33.44 kJ"),
    ),
    (
        "02_hohmann_transfer_astro",
        """
use astro
let r_leo = 6778 km
let r_geo = 42164 km
let dv = astro.hohmann_delta_v(r_leo, r_geo)
require dv > 3000 m/s, "delta-v sanity"
print(round(dv.to("kmh"), 0))
""",
        lambda out: len(out) == 1 and "km/h" in out[0],
    ),
    (
        "03_mars_edl_pid_budget",
        """
fn edl_step(alt: m, target_v: m/s, actual_v: m/s) -> m/s2:
    require alt >= 0 m, "altitude non-negative"
    let err = target_v - actual_v
    let cmd = err / 2 s
    ensure cmd >= -20 m/s2, "thrust within physical bounds"
    return cmd

let accel = 0 m/s2
budget energy=100 Wh, steps=100:
    let alt = 120 m
    let v = -12 m/s
    let i = 0
    while i < 3:
        accel = edl_step(alt, -2 m/s, v)
        spend(10 Wh)
        alt = alt - 30 m
        v = v + accel * 1 s
        i += 1
print(round(accel, 2))
""",
        _check_contains("1.25 m/s2"),
    ),
    (
        "04_tmr_single_fault_healing",
        """
let bat = tmr(420 Wh, "primary_bat")
inject_fault(bat, 1, -999 Wh)
let safe = read(bat)
print(safe)
print(bat.healed)
""",
        _check_lines(["420 Wh", "1"]),
    ),
    (
        "05_tmr_double_fault_detection",
        """
let nav = tmr(100 m, "nav_alt")
inject_fault(nav, 0, 1 m)
inject_fault(nav, 1, 2 m)
let status = "OK"
try:
    let v = read(nav)
    print(v)
catch err:
    status = "RAD_FAULT_CAUGHT:" + err.category
print(status)
""",
        _check_contains("RAD_FAULT_CAUGHT:"),
    ),
    (
        "06_uncertain_sensor_fusion",
        """
let lidar_a = 18.4 m +- 0.6 m
let lidar_b = 4.2 m +- 0.4 m
let total = lidar_a + lidar_b
print(round(total.min, 1))
print(round(total.max, 1))
print(total.within(20 m, 25 m))
""",
        _check_lines(["21.6 m", "23.6 m", "true"]),
    ),
    (
        "07_dtn_priority_ttl_pipeline",
        """
link_delay("earth", 14 min)
send "LOW" -> "earth" priority=1, ttl=1 sol
send "ALERT" -> "earth" priority=10, ttl=1 sol
send "EXPIRED" -> "earth" priority=9, ttl=5 min
print(receive "earth")
advance_clock(14 min)
print(receive "earth")
print(receive "earth")
print(dropped_bundles())
""",
        _check_lines(["none", "ALERT", "LOW", "1"]),
    ),
    (
        "08_matrix_multiply_nested_for",
        """
let A = [[1, 2], [3, 4]]
let B = [[5, 6], [7, 8]]
let C = [[0, 0], [0, 0]]
for i in range(2):
    for j in range(2):
        let acc = 0
        for k in range(2):
            acc += A[i][k] * B[k][j]
        C[i][j] = acc
print(C)
""",
        _check_lines(["[[19, 22], [43, 50]]"]),
    ),
    (
        "09_bubble_sort_in_place",
        """
let arr = [5, 1, 4, 2, 8]
let n = len(arr)
for i in range(n):
    for j in range(n - i - 1):
        if arr[j] > arr[j + 1]:
            let tmp = arr[j]
            arr[j] = arr[j + 1]
            arr[j + 1] = tmp
print(arr)
""",
        _check_lines(["[1, 2, 4, 5, 8]"]),
    ),
    (
        "10_binary_search_break_floordiv",
        """
let arr = [2, 5, 8, 12, 16, 23, 38]
let target = 16
let lo = 0
let hi = len(arr) - 1
let found = -1
while lo <= hi:
    let mid = (lo + hi) // 2
    if arr[mid] == target:
        found = mid
        break
    elif arr[mid] < target:
        lo = mid + 1
    else:
        hi = mid - 1
print(found)
""",
        _check_lines(["4"]),
    ),
    (
        "11_word_freq_dict_not_in_sorted",
        """
let words = ["mars", "rover", "mars", "sol", "rover", "mars"]
let counts = {}
for w in words:
    if w not in counts:
        counts[w] = 1
    else:
        counts[w] += 1
let ks = sorted(keys(counts))
for k in ks:
    print(f"{k}:{counts[k]}")
""",
        _check_lines(["mars:3", "rover:2", "sol:1"]),
    ),
    (
        "12_json_csv_sha256_telemetry",
        """
let csv_raw = "sol,temp\\n140,-63\\n141,-58\\n142,-51"
let rows = csv_parse(csv_raw)
let data_rows = rows[1:]
let warm = filter((r) => int(r[1]) > -60, data_rows)
let payload = json_encode({"count": len(warm), "last": warm[-1][0]})
let sig = sha256_hash(payload)
print(len(warm))
print(len(sig))
""",
        _check_lines(["2", "64"]),
    ),
    (
        "13_closures_map_filter_reduce",
        """
let nums = [1, 2, 3, 4, 5, 6]
let evens = filter((x) => x % 2 == 0, nums)
let squared = map(fn(x): x ** 2, evens)
let total = reduce((acc, x) => acc + x, squared, 0)
print(total)
""",
        _check_lines(["56"]),
    ),
    (
        "14_match_state_machine",
        """
fn next_phase(cur, alt):
    match cur:
        "CRUISE" => return "ENTRY"
        "ENTRY" =>
            if alt < 10 km:
                return "CHUTE"
            return "ENTRY"
        "CHUTE" => return "TOUCHDOWN"
        _ => return "SAFE"

print(next_phase("CRUISE", 500 km))
print(next_phase("ENTRY", 8 km))
print(next_phase("CHUTE", 0 m))
""",
        _check_lines(["ENTRY", "CHUTE", "TOUCHDOWN"]),
    ),
    (
        "15_try_catch_recovery",
        """
fn safe_ratio(a, b):
    try:
        return a / b
    catch err:
        return -1

print(safe_ratio(20, 4))
print(safe_ratio(20, 0))
""",
        _check_lines(["5.0", "-1"]),
    ),
    (
        "16_struct_definition_mutation",
        """
struct RoverTelemetry:
    sol: int
    battery: Wh = 420 Wh
    active: bool = true

let t = RoverTelemetry(sol=142)
t.battery = t.battery - 20 Wh
print(t.sol)
print(t.battery)
print(t.active)
""",
        _check_lines(["142", "400 Wh", "true"]),
    ),
    (
        "17_fstring_and_string_stdlib",
        """
let raw = "  ares-7,sol-142,nominal  "
let parts = split(trim(upper(raw)), ",")
let joined = join(" | ", parts)
let temp = -63.456
print(f"{joined} @ {temp:.1f}")
""",
        _check_lines(["ARES-7 | SOL-142 | NOMINAL @ -63.5"]),
    ),
    (
        "18_compound_sci_notation_slicing",
        """
let au = 1.496e11 m
let val = 10
val += 5
val -= 3
val *= 2
val /= 3
let samples = [10, 20, 30, 40, 50]
print(au > 1e11 m)
print(val)
print(samples[-3:])
""",
        _check_lines(["true", "8.0", "[30, 40, 50]"]),
    ),
    (
        "19_electrical_power_5d_units",
        """
let bus_v = 28 V
let load_i = 2.5 A
let power = bus_v * load_i
let r_load = bus_v / load_i
let energy = (power * 4 hr).to("Wh")
print(power.to("W"))
print(r_load.to("ohm"))
print(energy)
""",
        _check_lines(["70 W", "11.2 ohm", "280 Wh"]),
    ),
    (
        "20_pressure_and_thermal_units",
        """
let p_atm = 101.325 kPa
let p_pa = p_atm.to("Pa")
let t_c = 25 degC
let t_k = t_c.to("K")
print(round(p_pa.value, 0))
print(round(t_k.value, 2))
print(t_k)
""",
        _check_contains("101325", "298.15", "K"),
    ),
    (
        "21_deterministic_monte_carlo",
        """
set_seed(42)
let a = round(rand(), 4)
let b = rand_range(1, 100)
set_seed(42)
let a2 = round(rand(), 4)
let b2 = rand_range(1, 100)
print(a == a2 and b == b2)
""",
        _check_lines(["true"]),
    ),
    (
        "22_typed_modular_nav_pipeline",
        """
fn nav(d: m, t: s) -> m/s:
    require t > 0 s, "positive time required"
    let v = d / t
    ensure v >= 0 m/s, "non-negative speed"
    return v

let speed = nav(900 m, 30 s)
print(speed.to("kmh"))
""",
        _check_lines(["108 km/h"]),
    ),
    (
        "23_define_custom_unit",
        """
define_unit("martian_mile", 1609.344 m)
let leg = quantity(2, "martian_mile")
print(round(leg.to("km"), 3))
""",
        _check_lines(["3.219 km"]),
    ),
    (
        "24_linear_ownership_move",
        """
let packet = 512 kg
let owned = move(packet)
print(owned)
""",
        _check_lines(["512 kg"]),
    ),
    (
        "25_builtin_test_block",
        """
fn add_qty(a: m, b: m) -> m:
    return a + b

test "add_qty works":
    require add_qty(3 m, 4 m) == 7 m, "sum must be 7 m"

print(add_qty(3 m, 4 m))
""",
        _check_lines(["7 m"]),
    ),
    (
        "26_tensor_classifier",
        """
use tensor
let weights = [0.6, 0.8]
let inputs = [1.0, 2.0]
let score = tensor.dot(weights, inputs)
let probs = tensor.softmax([score, 0.5])
print(tensor.argmax(probs))
""",
        _check_lines(["0"]),
    ),
    (
        "27_crypto_signed_envelope",
        """
use crypto
let secret = "mars-key-01"
let env = crypto.sign_envelope({"rover": "ARES-7", "sol": 142}, secret)
print(crypto.verify_envelope(env, secret))
print(crypto.verify_envelope(env, "wrong-key"))
""",
        _check_lines(["true", "false"]),
    ),
    (
        "28_sandbox_transport_candidate",
        """
mission "SOL-143-CANDIDATE":
    let d = 12 km
    let t = 30 min
    let v = (d / t).to("kmh")
    require v == 24 km/h, "expected 24 km/h"
    print(v)
""",
        _check_contains("[MISSION] SOL-143-CANDIDATE", "24 km/h"),
    ),
]


def run_eval() -> int:
    print(f"{'TASK':<34} {'SAFETY':<8} {'INTERP':<8} {'VM':<10} {'RUST':<10} NOTES")
    print("-" * 92)

    all_passed = 0
    for idx, (name, code, verifier) in enumerate(TASKS, start=1):
        notes: List[str] = []
        s_ok = i_ok = v_ok = r_ok = "FAIL"

        # 1. StaticSafetyChecker
        try:
            srep = StaticSafetyChecker(check_ram=False).check_source(code)
            if srep.passed:
                s_ok = "PASS"
            else:
                notes.append("SAFETY: " + "; ".join(str(i) for i in srep.issues))
        except Exception as exc:
            notes.append(f"SAFETY_EXC: {type(exc).__name__}: {exc}")

        # 2. Interpreter
        interp_out: List[str] = []
        try:
            Interpreter(output_fn=interp_out.append).run_source(code)
            verifier(interp_out)
            i_ok = "PASS"
        except Exception as exc:
            notes.append(f"INTERP: {type(exc).__name__}: {exc}")

        # 3. Bytecode VM (must be native, no VMUnsupported fallback)
        vm_out: List[str] = []
        try:
            MiraPGLVM(output_fn=vm_out.append).run_source(code)
            if vm_out != interp_out:
                notes.append(f"VM_PARITY: interp={interp_out!r} vs vm={vm_out!r}")
            else:
                v_ok = "NATIVE"
        except VMUnsupported as exc:
            v_ok = "FALLBACK"
            notes.append(f"VM_UNSUPPORTED: {exc}")
        except Exception as exc:
            notes.append(f"VM: {type(exc).__name__}: {exc}")

        # 4. RustCodegen + structural/semantic validator
        try:
            rs = RustCodegen().emit_program(code)
            validate_emitted_rust(rs, name)
            r_ok = "VALID"
        except Exception as exc:
            notes.append(f"RUST: {type(exc).__name__}: {exc}")

        # Task 28 also exercises EnvironmentManager sandbox -> transport -> live pipeline
        if idx == 28 and s_ok == "PASS" and i_ok == "PASS":
            tmp = tempfile.mkdtemp(prefix="mirapgl_eval28_")
            try:
                env = EnvironmentManager(root_dir=tmp)
                bundle = env.submit_candidate(code, source_name="sol143.mj", author="ai-eval")
                assert bundle.status == "PENDING", f"Expected PENDING, got {bundle.status}"
                env.promote(bundle.bundle_id)
                live_out = env.run_live()
                assert live_out == interp_out, f"Live output mismatch: {live_out!r}"
            except Exception as exc:
                i_ok = "FAIL"
                notes.append(f"ENV: {type(exc).__name__}: {exc}")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

        if s_ok == "PASS" and i_ok == "PASS" and v_ok == "NATIVE" and r_ok == "VALID":
            all_passed += 1

        print(f"{name:<34} {s_ok:<8} {i_ok:<8} {v_ok:<10} {r_ok:<10} {'; '.join(notes)[:60]}")

    print("-" * 92)
    print(f"SUMMARY: {all_passed}/{len(TASKS)} tasks passed 100% across Safety + Interpreter + Native VM + RustCodegen")
    return 0 if all_passed == len(TASKS) else 1


if __name__ == "__main__":
    raise SystemExit(run_eval())
