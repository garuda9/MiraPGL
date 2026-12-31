"""
MyraPGL v0.3 Stress Test — Top 20 Programs Developers Actually Build
Tests each program against:
  1. StaticSafetyChecker (pre-run unit/ownership/scope analysis)
  2. Interpreter (full runtime)
  3. MyraPGLVM (bytecode fast path vs fallback)
  4. RustCodegen (emits Rust source without crashing)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from myrapgl import Interpreter, MyraPGLVM, RustCodegen, StaticSafetyChecker, VMUnsupported


PROGRAMS = [
    ("01_hello_world", 'print("Hello, Mars!")'),
    ("02_fizzbuzz", """
let i = 1
while i <= 15:
    if i % 15 == 0:
        print("FizzBuzz")
    elif i % 3 == 0:
        print("Fizz")
    elif i % 5 == 0:
        print("Buzz")
    else:
        print(i)
    i = i + 1
"""),
    ("03_fib_recursive", """
fn fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)
print(fib(10))
"""),
    ("04_factorial_iter", """
fn fact(n):
    let acc = 1
    let i = 2
    while i <= n:
        acc = acc * i
        i = i + 1
    return acc
print(fact(6))
"""),
    ("05_prime_check", """
fn is_prime(n):
    if n < 2:
        return false
    let d = 2
    while d * d <= n:
        if n % d == 0:
            return false
        d = d + 1
    return true
print(is_prime(29))
"""),
    ("06_bubble_sort", """
let arr = [5, 1, 4, 2, 8]
let n = len(arr)
let i = 0
while i < n:
    let j = 0
    while j < n - i - 1:
        if arr[j] > arr[j + 1]:
            let tmp = arr[j]
            arr[j] = arr[j + 1]
            arr[j + 1] = tmp
        j = j + 1
    i = i + 1
print(arr)
"""),
    ("07_binary_search", """
let arr = [2, 5, 8, 12, 16, 23, 38]
let target = 16
let lo = 0
let hi = len(arr) - 1
let found = -1
while lo <= hi:
    let mid = (lo + hi) / 2
    let mid_i = round(mid, 0)
    if arr[mid_i] == target:
        found = mid_i
        lo = hi + 1
    elif arr[mid_i] < target:
        lo = mid_i + 1
    else:
        hi = mid_i - 1
print(found)
"""),
    ("08_word_count_dict", """
let words = ["mars", "rover", "mars", "sol", "rover", "mars"]
let counts = {}
for w in words:
    if w in counts:
        counts[w] = counts[w] + 1
    else:
        counts[w] = 1
print(counts)
"""),
    ("09_vector_dot_norm", """
let a = [1, 2, 3]
let b = [4, 5, 6]
print(vec_dot(a, b))
print(round(vec_norm(a), 3))
"""),
    ("10_json_roundtrip", """
let cfg = {"rover": "ARES-7", "sol": 142}
let encoded = json_encode(cfg)
let decoded = json_decode(encoded)
print(decoded["rover"])
"""),
    ("11_csv_telemetry", """
let raw = "sol,temp\\n140,-63\\n141,-58"
let rows = csv_parse(raw)
print(len(rows))
"""),
    ("12_mars_gravity_units", """
const MARS_G = 3.72 m/s2
let mass = 899 kg
let weight = mass * MARS_G
let dist = 4.5 km
let time = 2 hr
print(weight)
print((dist / time).to("kmh"))
"""),
    ("13_rover_uncertainty", """
let lidar = 18.4 m +- 0.6 m
if lidar.min < 18 m:
    print("AVOID")
else:
    print("CLEAR")
"""),
    ("14_tmr_radiation_shield", """
let bat = tmr(420 Wh, "bat")
inject_fault(bat, 2, -50 Wh)
print(read(bat))
print(bat.healed)
"""),
    ("15_dtn_mars_queue", """
link_delay("earth", 14 min)
send "IMG" -> "earth" priority=1, ttl=1 sol
send "ALERT" -> "earth" priority=10, ttl=1 sol
advance_clock(14 min)
print(receive "earth")
print(receive "earth")
"""),
    ("16_energy_budget_loop", """
budget energy=50 Wh, steps=100:
    let k = 0
    while k < 3:
        spend(10 Wh)
        k = k + 1
print("BUDGET_OK")
"""),
    ("17_contract_guarded_fn", """
fn safe_div(a, b):
    require b != 0, "division by zero"
    let r = a / b
    ensure r * b == a, "postcondition check"
    return r
print(safe_div(20, 4))
"""),
    ("18_closure_hof", """
fn make_adder(base):
    fn add(x):
        return base + x
    return add
let add10 = make_adder(10)
print(add10(5))
"""),
    ("19_web_route_handler", """
fn handle_user(id):
    return {"status": 200, "id": id, "role": "commander"}
let resp = handle_user(7)
print(json_encode(resp))
"""),
    ("20_linear_ownership_move", """
let packet = 256 kg
let moved_pkt = move(packet)
print(moved_pkt)
"""),
]


def main():
    print(f"{'PROGRAM':<26} {'SAFETY':<10} {'INTERP':<10} {'VM':<12} {'RUST_GEN':<10} NOTES")
    print("-" * 105)
    interp_pass = 0
    safety_pass = 0
    vm_native = 0
    issues = []

    for name, code in PROGRAMS:
        notes = []

        # 1. Static Safety Checker
        try:
            srep = StaticSafetyChecker().check_source(code)
            s_ok = "PASS" if srep.passed else "FAIL"
            if srep.passed:
                safety_pass += 1
            else:
                notes.append(f"SAFETY: {srep.issues[0].category} L{srep.issues[0].line}: {srep.issues[0].message}")
        except Exception as e:
            s_ok = "ERR"
            notes.append(f"SAFETY_ERR: {type(e).__name__}: {e}")

        # 2. Interpreter
        out = []
        try:
            Interpreter(output_fn=out.append).run_source(code)
            i_ok = "PASS"
            interp_pass += 1
        except Exception as e:
            i_ok = "FAIL"
            notes.append(f"INTERP: {type(e).__name__}: {e}")

        # 3. Bytecode VM
        vm_out = []
        try:
            MyraPGLVM(output_fn=vm_out.append).run_source(code)
            v_ok = "NATIVE"
            vm_native += 1
        except VMUnsupported:
            v_ok = "FALLBACK"
        except Exception as e:
            v_ok = "FAIL"
            notes.append(f"VM: {type(e).__name__}: {e}")

        # 4. Rust Codegen
        try:
            rs = RustCodegen().emit_program(code)
            todo_count = rs.count("// TODO lower:")
            r_ok = "FULL" if todo_count == 0 else f"PARTIAL({todo_count})"
        except Exception as e:
            r_ok = "ERR"
            notes.append(f"RUST: {type(e).__name__}: {e}")

        if notes:
            issues.append((name, notes))
        print(f"{name:<26} {s_ok:<10} {i_ok:<10} {v_ok:<12} {r_ok:<10} {'; '.join(notes)[:55]}")

    print("-" * 105)
    print(f"SUMMARY: Interpreter {interp_pass}/20 | Static Safety {safety_pass}/20 | VM Native {vm_native}/20")
    if issues:
        print("\nDETAILED ISSUES FOUND:")
        for name, nlist in issues:
            print(f"  [{name}]")
            for n in nlist:
                print(f"    - {n}")


if __name__ == "__main__":
    main()
