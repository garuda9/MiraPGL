"""Score generated .mj submissions against held-out inputs. Run on an isolated machine."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mirapgl.mcp import invoke

# Each completion defines a function. Evaluate multiple inputs to reject constant answers.
cases = {
    "restock": ("Define restock(stock, target). Order only the positive shortfall.",
        [("4, 17","13"), ("20, 17","0"), ("0, 0","0")]),
    "clear": ("Define clear(reading). Return 1 if every possible reading is at least 2 m, otherwise 0.",
        [("2.25 m +- 0.25 m","1"), ("2.1 m +- 0.25 m","0"),("3 m +- 0.1 m","1")]),
    "energy": ("Define energy(power, duration). Return energy in Wh.",
        [("25 W, 3 hr","75 Wh"),("2 W, 0 hr","0 Wh"),("100 W, 2 hr","200 Wh")]),
    "peak": ("Define peak(samples). Return the largest element of a nonempty integer list.",
        [("[-3,-2,-9]","-2"),("[7]","7"),("[3,2,7,4]","7")]),
    "sum_to": ("Define sum_to(n) to total all integers from zero to n.",
        [("0","0"),("5","15"),("12","78")])
}
if __name__ == "__main__":
    if len(sys.argv) != 2:
        for name,(prompt,_) in cases.items():
            print(name+".mj",prompt)
        sys.exit()
    scores = {}
    for name,(_,tests) in cases.items():
        try:
            source = (Path(sys.argv[1])/(name+".mj")).read_text("utf8")
            source += "".join(f"\nprint({name}({args}))" for args,_ in tests)
            check = json.loads(invoke("check",source))
            run = json.loads(invoke("run",source))
            scores[name] = check["passed"] and run["passed"] and run["output"] == [expected for _,expected in tests]
        except Exception as exc:
            print(name, str(exc)[:500], file=sys.stderr)
            scores[name] = False
    print(json.dumps(scores))
    print(sum(scores.values()),"/",len(scores))
    sys.exit(int(not all(scores.values())))
