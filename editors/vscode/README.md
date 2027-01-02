# MiraPGL Developer Tools

Use **MiraPGL: New Project** from the command palette to create main.mj. Run the file with **MiraPGL: Run Active File**. Set a line breakpoint and press F5. Type n to step, p followed by a variable name to inspect, and c to continue in the debug terminal.

Install Python 3.10 or later, then use **MiraPGL: Install Runtime** to install the bundled wheel. Reload the window. Windows setup includes a private Python environment. Use mirapgl.pythonPath for a custom Python executable and mirapgl.cliPath for a source checkout.

Only open trusted projects. A local mirapgl.py and a workspace Python virtual environment can be used to execute commands. See the [project](https://github.com/mirapgl/MiraPGL) for examples.
