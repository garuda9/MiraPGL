# Your first MiraPGL project

Install Python 3.10 or newer and run `python -m pip install .` from a trusted source checkout. On Windows the preview installer uses an existing Python installation or requests Python through WinGet. It installs a private environment, adds its Scripts folder to the user PATH and installs plugins in detected VS Code and Eclipse installations. Restart your IDE. The ZIP alternative requires Python on PATH.

## Preview downloads

These are unsigned development builds. Check the [SHA-256 checksums](https://garuda9.github.io/MiraPGL/SHA256SUMS.txt) before use. The IDE packages are awaiting live editor testing.

* [Windows setup](https://garuda9.github.io/MiraPGL/MiraPGL-Setup.exe) or [ZIP bundle](https://garuda9.github.io/MiraPGL/MiraPGL-Windows.zip)
* [Eclipse](https://garuda9.github.io/MiraPGL/org.mirapgl_1.2.0.jar) · [VS Code](https://garuda9.github.io/MiraPGL/mirapgl.vsix) · [IntelliJ](https://garuda9.github.io/MiraPGL/MiraPGL-IntelliJ.jar)
* [Python wheel](https://garuda9.github.io/MiraPGL/mirapgl-1.2.0-py3-none-any.whl) · [MIT dataset](https://garuda9.github.io/MiraPGL/examples.jsonl)

## Hello World

Save this file as main.mj.

```text
let message = "Hello, World!"
print(message)
```

Run `mirapgl run main.mj` in a new terminal. You should see Hello, World! Web Studio is optional.

## Choose an editor

* Eclipse users can place org.mirapgl_1.2.0.jar in dropins and restart. Choose File → New → Other → MiraPGL Project. Use the MiraPGL menu to check, run or debug at the selected line. The Windows installer checks the standard user Eclipse folders.
* VS Code users can install mirapgl.vsix with Extensions → Install from VSIX. Run MiraPGL: New Project. Set a breakpoint and press F5.
* IntelliJ users can install MiraPGL-IntelliJ.jar via Settings → Plugins → Install Plugin from Disk. In an open project use Tools → MiraPGL → New Project. Choose Debug at Caret to stop on an executable line.

## Inspect an incorrect result

Put the cursor on the print line of main.mj and start debugging. Enter `p message` in the debug console to inspect the variable, `n` to step and `c` to continue. These integrations use the CLI debugger.

## Evaluate AI-generated programs

Run `python scripts/evaluate.py` to list prompts. Save one response per named file without Markdown fences. In an isolated environment run `python scripts/evaluate.py responses`. Each function must pass three inputs and produce no extra output. A score measures behavior on the supplied cases only. The reference implementations in benchmarks/reference are for testing the evaluator. Exclude those files from the model context.

## Why bounds matter

A sensor reading has units and often has a tolerance. If a stop decision depends on distance, use the minimum plausible distance. If the decision depends on whether a load will fit, use the maximum plausible load. Mixing up these directions can reverse a decision even when every dimension is correct. The warehouse tutorial demonstrates the boundary case.

## Build from source

Build a wheel with python -m pip wheel --no-deps . -w build. Copy the wheel and LICENSE into editors/vscode and run npx @vscode/vsce package there. On Windows run editors/eclipse/build.ps1 against the Eclipse plugin pool and editors/intellij/build.ps1 with JDK 21. Package the Windows scripts with the wheel, mirapgl.vsix and the Eclipse JAR. Install Markdown 3.8.2 and run python scripts/site.py to build the static reference.
