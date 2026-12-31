"""Build executable examples. Compare actual stdout with independently specified answers."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mirapgl.environment import SandboxRunner

rows = []
def add(topic, request, code, expected):
    report = SandboxRunner(default_steps=10000).run(code)
    actual = "\n".join(report.output)
    if not report.passed or actual != str(expected):
        raise ValueError((code, expected, actual, report.error_message))
    rows.append(dict(topic=topic, request=request, code=code, expected=actual))

add("basics","Print Hello World.",'print("Hello, World!")',"Hello, World!")
add("basics","Greet a user with a formatted string.",'let name = "Girish"\nprint(f"Hello {name}")',"Hello Girish")
add("algorithms","Calculate factorial of six with recursion.",'''fn factorial(n):
    if n < 2:
        return 1
    return n * factorial(n - 1)
print(factorial(6))''',720)

for topic, scenarios in {
    "business": ["invoice", "payroll", "shipping", "rent", "advertising"],
    "inventory": ["warehouse pallets", "spare parts", "medicine packs", "books", "batteries"],
    "agents": ["agent tool calls", "chatbot replies", "retry attempts", "agent tokens", "model requests"],
    "robotics": ["robot moves", "gripper cycles", "warehouse robot deliveries", "drone flights", "rover turns"],
    "iot": ["sensor packets", "gateway messages", "radio frames", "meter readings", "camera captures"]
}.items():
    for i, label in enumerate(scenarios):
        k = ["business","inventory","agents","robotics","iot"].index(topic)*5+i
        a,b,c = 10+k, 3+i, 15+k+i%3
        values = [a,b,c]
        prefix = f"let counts = {values}\n"
        if i == 0:
            add(topic, f"Total three batches of {label} {values}.", prefix + '''let total = 0
for count in counts:
    total = total + count
print(total)''', sum(values))
        elif i == 1:
            add(topic, f"Double the final batch of {label} in {values} before summing.",prefix+'''print(counts[0] + counts[1] + 2 * counts[2])''',a+b+2*c)
        elif i == 2:
            add(topic, f"Compute the range of {label} across {values}.",prefix+'''let low = counts[0]
let high = low
for x in counts:
    if x < low:
        low = x
    if x > high:
        high = x
print(high - low)''',max(values)-min(values))
        elif i == 3:
            add(topic, f"Find the first batch of {label} below 10 in {values}.",prefix+'''fn small(items):
    for x in items:
        if x < 10:
            return x
    return 0
print(small(counts))''',b)
        else:
            add(topic, f"Calculate cumulative {label} from {values} recursively.",prefix+'''fn accumulate(items, n):
    if n == 0:
        return 0
    return items[n - 1] + accumulate(items, n - 1)
print(accumulate(counts, len(counts)))''',sum(values))
        add(topic, f"Find peak {label} across {values}.", prefix + '''let peak = 0
for count in counts:
    if count > peak:
        peak = count
print(peak)''', max(values))
        add(topic, f"Count batches of {label} above 9 in {values}.", prefix + '''let hits = 0
for count in counts:
    if count > 9:
        hits = hits + 1
print(hits)''',2)
        add(topic, f"How many more {label} are needed to raise {a} to {c}?", f'''fn deficit(stock, goal):
    if stock >= goal:
        return 0
    return goal - stock
print(deficit({a}, {c}))''', c-a)
        add(topic, f"Limit {label} to {a} out of {c} requested.",f'''let used = 0
budget steps=500:
    while used < {c} and used < {a}:
        used = used + 1
print(used)''',a)
        add(topic, f"Check if {a} plus {b} exceeds the {label} limit of {c}.", f'''let limit = {c}
if {a} + {b} > limit:
    print("over")
else:
    print("ok")''',"over" if a+b>c else "ok")
        add(topic, f"Calculate cost for {a} units of {label} at {b} per unit.",f'''fn cost(quantity, rate):
    require quantity >= 0, "Negative quantity"
    return quantity * rate
print(cost({a}, {b}))''', a*b)
        add(topic, f"Recover the {label} count of {a} after one replica fails.", f'''let state = tmr({a}, "count")
inject_fault(state, 1, -1)
print(read(state))
require state.healed == 1, "Repair failed"''',a)

for i,unit in enumerate(["m","s","V","A","W","Wh","kg","m/s"]):
    for end, sign in [("min",-1),("max",1)]:
        add("sensors", f"Find the {end} bound of {10+i} {unit} with tolerance 2 {unit}.",
            f"let sample = {10+i} {unit} +- 2 {unit}\nprint(sample.{end})",f"{10+i+sign*2} {unit}")

add("robotics","Write a warehouse automation program in MiraPGL that stops a robot if clearance may fall below one metre.",'''let lidar = 1.1 m +- 0.15 m
if lidar.min < 1 m:
    print("STOP")
else:
    print("CLEAR")''',"STOP")

if __name__ == "__main__":
    assert len(set(r["code"] for r in rows)) == len(rows)
    out = ROOT/"examples"/"library"
    out.mkdir(exist_ok=True)
    for i,row in enumerate(rows):
        name = f"{i:03}-{row['topic']}.mj"
        (out/name).write_text("# "+row["request"]+"\n# Expected: "+row["expected"]+"\n"+row["code"]+"\n",encoding="utf8")
    (ROOT/"mirapgl/knowledge/examples.jsonl").write_text(
        "".join(json.dumps(row)+"\n" for row in rows),encoding="utf8")
    print(len(rows), "verified requests,",len(set(r["code"] for r in rows)), "distinct programs")
