"use strict";

const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

let vscode = null;
try {
  vscode = require("vscode");
} catch (_err) {
  vscode = null;
}

class JsonRpcLspClient {
  constructor(pythonCmd, args, cwd, onNotification, onError) {
    this.pythonCmd = pythonCmd;
    this.args = args;
    this.cwd = cwd;
    this.onNotification = onNotification;
    this.onError = onError;
    this.proc = null;
    this.nextId = 1;
    this.pending = new Map();
    this.buffer = Buffer.alloc(0);
  }

  start() {
    if (this.proc) {
      return;
    }
    this.proc = spawn(this.pythonCmd, this.args, {
      cwd: this.cwd || process.cwd(),
      stdio: ["pipe", "pipe", "pipe"],
      env: Object.assign({}, process.env, { PYTHONDONTWRITEBYTECODE: "1" }),
    });

    this.proc.stdout.on("data", (chunk) => {
      this.buffer = Buffer.concat([this.buffer, chunk]);
      this._drainMessages();
    });

    this.proc.stderr.on("data", (chunk) => {
      if (this.onError) {
        this.onError(chunk.toString("utf8"));
      }
    });

    this.proc.on("exit", (code) => {
      this.proc = null;
      for (const entry of this.pending.values()) {
        entry.reject(new Error(`MiraPGL LSP exited with code ${code}`));
      }
      this.pending.clear();
    });
  }

  _drainMessages() {
    while (true) {
      const headerEnd = this.buffer.indexOf("\r\n\r\n");
      if (headerEnd === -1) {
        return;
      }
      const headerStr = this.buffer.slice(0, headerEnd).toString("ascii");
      const match = /Content-Length:\s*(\d+)/i.exec(headerStr);
      if (!match) {
        this.buffer = this.buffer.slice(headerEnd + 4);
        continue;
      }
      const contentLength = parseInt(match[1], 10);
      const bodyStart = headerEnd + 4;
      if (this.buffer.length < bodyStart + contentLength) {
        return;
      }
      const bodyBytes = this.buffer.slice(bodyStart, bodyStart + contentLength);
      this.buffer = this.buffer.slice(bodyStart + contentLength);

      try {
        const msg = JSON.parse(bodyBytes.toString("utf8"));
        this._handleMessage(msg);
      } catch (err) {
        if (this.onError) {
          this.onError(`LSP JSON parse error: ${err.message}`);
        }
      }
    }
  }

  _handleMessage(msg) {
    if (Object.prototype.hasOwnProperty.call(msg, "id") && msg.id !== null) {
      const entry = this.pending.get(msg.id);
      if (entry) {
        this.pending.delete(msg.id);
        if (msg.error) {
          entry.reject(new Error(msg.error.message || "LSP request error"));
        } else {
          entry.resolve(msg.result);
        }
      }
      return;
    }
    if (msg.method && this.onNotification) {
      this.onNotification(msg.method, msg.params);
    }
  }

  _writeFrame(payload) {
    if (!this.proc || !this.proc.stdin.writable) {
      return;
    }
    const json = JSON.stringify(payload);
    const len = Buffer.byteLength(json, "utf8");
    const frame = `Content-Length: ${len}\r\n\r\n${json}`;
    this.proc.stdin.write(frame, "utf8");
  }

  sendRequest(method, params) {
    if (!this.proc) {
      return Promise.reject(new Error("LSP process is not running"));
    }
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this._writeFrame({ jsonrpc: "2.0", id, method, params });
    });
  }

  sendNotification(method, params) {
    this._writeFrame({ jsonrpc: "2.0", method, params });
  }

  async stop() {
    if (!this.proc) {
      return;
    }
    try {
      await this.sendRequest("shutdown", null);
      this.sendNotification("exit", null);
    } catch (_err) {
      // Ignore shutdown transport errors on teardown
    }
    if (this.proc) {
      this.proc.kill();
      this.proc = null;
    }
  }
}

function resolveLaunchArgs(context) {
  let pythonCmd = "python";
  let cliPath = "";
  if (vscode) {
    const cfg = vscode.workspace.getConfiguration("mirapgl");
    pythonCmd = cfg.get("pythonPath", "python") || "python";
    cliPath = cfg.get("cliPath", "") || "";
  }
  const workspaceFolders = vscode && vscode.workspace.workspaceFolders;
  const cwd = workspaceFolders && workspaceFolders.length
    ? workspaceFolders[0].uri.fsPath
    : (context && context.extensionPath ? path.resolve(context.extensionPath, "..", "..") : process.cwd());

  if (cliPath && fs.existsSync(cliPath)) {
    return { pythonCmd, baseArgs: [cliPath], cwd };
  }
  const localEntry = path.join(cwd, "mirapgl.py");
  const installed = path.join(process.env.LOCALAPPDATA || "", "MiraPGL", "runtime", "Scripts", "python.exe");
  if (pythonCmd === "python") {
    const candidates = [
      path.join(cwd, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python"),
      installed,
    ];
    pythonCmd = candidates.find(p => path.isAbsolute(p) && fs.existsSync(p)) ||
      (process.platform === "win32" ? "python" : "python3");
  }
  if (fs.existsSync(localEntry)) {
    return { pythonCmd, baseArgs: [localEntry], cwd };
  }
  return { pythonCmd, baseArgs: ["-m", "mirapgl"], cwd };
}

function mapSeverity(lspSeverity) {
  if (!vscode) {
    return lspSeverity;
  }
  switch (lspSeverity) {
    case 1:
      return vscode.DiagnosticSeverity.Error;
    case 2:
      return vscode.DiagnosticSeverity.Warning;
    case 3:
      return vscode.DiagnosticSeverity.Information;
    default:
      return vscode.DiagnosticSeverity.Hint;
  }
}

function activate(context) {
  if (!vscode) {
    return { status: "stub-outside-vscode", lspSupported: true };
  }

  const output = vscode.window.createOutputChannel("MiraPGL");
  const diagnostics = vscode.languages.createDiagnosticCollection("mirapgl");
  const launch = resolveLaunchArgs(context);
  require("./workbench")(vscode, context, launch);

  const client = new JsonRpcLspClient(
    launch.pythonCmd,
    launch.baseArgs.concat(["lsp"]),
    launch.cwd,
    (method, params) => {
      if (method === "textDocument/publishDiagnostics" && params && params.uri) {
        const uri = vscode.Uri.parse(params.uri);
        const list = (params.diagnostics || []).map((d) => {
          const r = d.range || { start: { line: 0, character: 0 }, end: { line: 0, character: 1 } };
          const range = new vscode.Range(
            r.start.line || 0,
            r.start.character || 0,
            r.end.line || 0,
            r.end.character || 1
          );
          const diag = new vscode.Diagnostic(range, d.message || "", mapSeverity(d.severity));
          diag.source = d.source || "mirapgl";
          if (d.code) {
            diag.code = d.code;
          }
          return diag;
        });
        diagnostics.set(uri, list);
      }
    },
    (errText) => {
      output.appendLine(`[LSP stderr] ${errText.trim()}`);
    }
  );

  client.start();
  client.sendRequest("initialize", {
    processId: process.pid,
    rootUri: vscode.Uri.file(launch.cwd).toString(),
    capabilities: {
      textDocument: {
        completion: { completionItem: { snippetSupport: true } },
        hover: { contentFormat: ["markdown", "plaintext"] },
        publishDiagnostics: { relatedInformation: true },
      },
    },
  }).then(() => {
    client.sendNotification("initialized", {});
    for (const doc of vscode.workspace.textDocuments) {
      if (doc.languageId === "mirapgl") {
        client.sendNotification("textDocument/didOpen", {
          textDocument: {
            uri: doc.uri.toString(),
            languageId: "mirapgl",
            version: doc.version,
            text: doc.getText(),
          },
        });
      }
    }
  }).catch((err) => {
    output.appendLine(`[LSP init warning] ${err.message}`);
  });

  const runCliForActive = async (subcmd) => {
    const editor = vscode.window.activeTextEditor;
    if (!editor || editor.document.languageId !== "mirapgl") {
      vscode.window.showWarningMessage("Open a .mj file first.");
      return;
    }
    if (editor.document.isDirty && !await editor.document.save()) return;
    const filePath = editor.document.fileName;
    const args = launch.baseArgs.concat(subcmd, [filePath]);
    output.show(true);
    output.appendLine(`$ ${launch.pythonCmd} ${args.join(" ")}`);
    const proc = spawn(launch.pythonCmd, args, {
      cwd: launch.cwd,
      env: Object.assign({}, process.env, { PYTHONDONTWRITEBYTECODE: "1" }),
    });
    proc.stdout.on("data", (d) => output.append(d.toString("utf8")));
    proc.on("error", e => output.appendLine(e.message));
    proc.stderr.on("data", (d) => output.append(d.toString("utf8")));
  };

  context.subscriptions.push(
    output,
    diagnostics,
    vscode.workspace.onDidOpenTextDocument((doc) => {
      if (doc.languageId === "mirapgl") {
        client.sendNotification("textDocument/didOpen", {
          textDocument: {
            uri: doc.uri.toString(),
            languageId: "mirapgl",
            version: doc.version,
            text: doc.getText(),
          },
        });
      }
    }),
    vscode.workspace.onDidChangeTextDocument((e) => {
      if (e.document.languageId === "mirapgl") {
        client.sendNotification("textDocument/didChange", {
          textDocument: { uri: e.document.uri.toString(), version: e.document.version },
          contentChanges: [{ text: e.document.getText() }],
        });
      }
    }),
    vscode.workspace.onDidSaveTextDocument((doc) => {
      if (doc.languageId === "mirapgl") {
        client.sendNotification("textDocument/didSave", {
          textDocument: { uri: doc.uri.toString() },
          text: doc.getText(),
        });
      }
    }),
    vscode.languages.registerCompletionItemProvider(
      "mirapgl",
      {
        async provideCompletionItems(doc, position) {
          try {
            const res = await client.sendRequest("textDocument/completion", {
              textDocument: { uri: doc.uri.toString() },
              position: { line: position.line, character: position.character },
            });
            const items = Array.isArray(res) ? res : (res && res.items) || [];
            return items.map((it) => {
              const ci = new vscode.CompletionItem(it.label, it.kind || vscode.CompletionItemKind.Function);
              ci.detail = it.detail || "";
              ci.documentation = it.documentation || "";
              return ci;
            });
          } catch (_err) {
            return [];
          }
        },
      },
      "."
    ),
    vscode.languages.registerHoverProvider("mirapgl", {
      async provideHover(doc, position) {
        try {
          const res = await client.sendRequest("textDocument/hover", {
            textDocument: { uri: doc.uri.toString() },
            position: { line: position.line, character: position.character },
          });
          if (!res || !res.contents) {
            return null;
          }
          const value = typeof res.contents === "string" ? res.contents : res.contents.value || "";
          return new vscode.Hover(new vscode.MarkdownString(value));
        } catch (_err) {
          return null;
        }
      },
    }),
    vscode.languages.registerDocumentFormattingEditProvider("mirapgl", {
      async provideDocumentFormattingEdits(doc) {
        try {
          const edits = await client.sendRequest("textDocument/formatting", {
            textDocument: { uri: doc.uri.toString() },
            options: { tabSize: 4, insertSpaces: true },
          });
          return (edits || []).map((ed) => {
            const r = ed.range;
            return vscode.TextEdit.replace(
              new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character),
              ed.newText
            );
          });
        } catch (_err) {
          return [];
        }
      },
    }),
    vscode.commands.registerCommand("mirapgl.check", () => runCliForActive(["check"])),
    vscode.commands.registerCommand("mirapgl.run", () => runCliForActive([])),
    vscode.commands.registerCommand("mirapgl.vm", () => runCliForActive(["vm"])),
    vscode.commands.registerCommand("mirapgl.fmt", () => runCliForActive(["fmt"])),
    vscode.commands.registerCommand("mirapgl.lint", () => runCliForActive(["lint"])),
    vscode.commands.registerCommand("mirapgl.test", () => runCliForActive(["test"])),
    vscode.commands.registerCommand("mirapgl.aiSpec", () => {
      const guide = path.join(launch.cwd, "PROMPT_GUIDE.md");
      if (fs.existsSync(guide)) {
        vscode.workspace.openTextDocument(guide).then((d) => vscode.window.showTextDocument(d));
      } else {
        runCliForActive(["ai-spec"]);
      }
    }),
    { dispose: () => { client.stop(); } }
  );

  return { client };
}

function deactivate() {
  return undefined;
}

module.exports = {
  activate,
  deactivate,
  JsonRpcLspClient,
  resolveLaunchArgs,
};
