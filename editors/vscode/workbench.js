"use strict";
const fs = require("fs").promises;
const path = require("path");

module.exports = function register(v, context, launch) {
  function command(name, action) {
    context.subscriptions.push(v.commands.registerCommand("mirapgl." + name, action));
  }
  command("new", async () => {
    const folders = await v.window.showOpenDialog({canSelectFiles:false,canSelectFolders:true,canSelectMany:false,openLabel:"Select parent folder"});
    if (!folders) return;
    const name = await v.window.showInputBox({prompt:"Project name",value:"HelloMira",
      validateInput:s => /^[A-Za-z][\w-]*$/.test(s) ? null : "Use letters, digits, - and _"});
    if (!name) return;
    const dir = path.join(folders[0].fsPath,name);
    await fs.mkdir(dir);
    const file = path.join(dir,"main.mj");
    await fs.writeFile(file,'let greeting = "Hello, World!"\nprint(greeting)\n',{flag:"wx"});
    await v.window.showTextDocument(v.Uri.file(file));
  });
  command("debug", async () => {
    const ed = v.window.activeTextEditor;
    if (!ed || ed.document.languageId !== "mirapgl" || !await ed.document.save()) return;
    const file = ed.document.fileName;
    const lines = v.debug.breakpoints.filter(b => b.enabled && b.location && b.location.uri.fsPath === file)
      .map(b => b.location.range.start.line+1);
    if (!lines.length) lines.push(ed.selection.active.line+1);
    const term = v.window.createTerminal({name:"MiraPGL Debug • n step, p name, c continue",
      shellPath:launch.pythonCmd, shellArgs:[...launch.baseArgs,"debug",file,"--break",lines.join(",")],
      cwd:launch.cwd,env:{PYTHONUNBUFFERED:"1"}});
    term.show();
  });
  command("install", async () => {
    const task = new v.Task({type:"mirapgl"},v.TaskScope.Global,"Install MiraPGL","MiraPGL",
      new v.ProcessExecution(launch.pythonCmd,["-m","pip","install",path.join(context.extensionPath,"mirapgl-1.2.1-py3-none-any.whl")]));
    await v.tasks.executeTask(task);
  });
};
