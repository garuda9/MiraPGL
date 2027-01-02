# Writing a warehouse controller

A robot needs a metre of clearance. A reading of 1.1 metres sounds sufficient until you account for 15 centimetres of uncertainty. Decide using the lower bound.

~~~text
fn clearance(distance):
    return distance.min >= 1 m

let reading = 1.1 m +- 0.15 m
if clearance(reading):
    print("CLEAR")
else:
    print("STOP")

test "uncertainty changes the decision":
    require clearance(1.1 m +- 0.15 m) == false, "Too close"
    require clearance(1.2 m +- 0.15 m), "Should pass"
~~~

Expected output is STOP. Run the tests separately. Change the threshold to 1 s and ask the assistant to diagnose the incompatible dimensions. Restore metres and rerun.

## Limiting generated work

~~~text
budget steps=500, energy=20 Wh:
    let count = 0
    while count < 3:
        spend(5 Wh)
        count = count + 1
    print(count)
~~~

Expected output is 3. Try five iterations to exceed the declared energy allowance. Spending is modeled explicitly and does not meter electricity, API charges or wall time.

## Connecting an assistant

For a custom GPT named **MiraPGL Workshop**, use the [instruction text](https://mirapgl.github.io/MiraPGL/gpt-instructions.txt) and attach the [language guide](https://mirapgl.github.io/MiraPGL/llms-full.txt) and [example dataset](https://mirapgl.github.io/MiraPGL/examples.jsonl) as knowledge. Try this conversation starter.

> Write a warehouse automation program in MiraPGL. Compare a 1.1 m sensor reading with a 1 m stopping threshold. Show how ±0.15 m uncertainty affects the decision. Add a passing case and a failing case.

The expected decision is STOP. A hosted assistant needs an authenticated remote connection to execute local tools. Keep the stdio process private.

Install the package with pip install . in an activated virtual environment. Restart the editor with that environment on PATH. The repository supplies stdio settings for Claude Code, Gemini CLI, Cursor and VS Code. Review the server before enabling it. For Codex use `codex mcp add mirapgl -- mirapgl-mcp`. For a local model, retrieve the closest three requests with mirapgl_examples and include those examples in the model context.


The server accepts source strings, never file paths. Use mirapgl_generate, mirapgl_docs and mirapgl_examples with query, mirapgl_explain_error with diagnostic, and mirapgl_check, mirapgl_format, mirapgl_run and mirapgl_test with source. Run uses a 10,000-step language sandbox. Tests use the test runner. Both have a six-second process timeout. Run on an isolated host for untrusted submissions because these limits do not isolate operating system resources.

## Dataset

The MIT-licensed examples/library files and mirapgl/knowledge/examples.jsonl pair requests and expected stdout. Run python scripts/recipes.py to regenerate them. Parameterized exercises share patterns. Evaluate generalization with held-out tasks rather than randomly splitting related variants.
