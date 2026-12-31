package org.mirapgl;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import org.eclipse.core.commands.*;
import org.eclipse.core.resources.IFile;
import org.eclipse.jface.dialogs.MessageDialog;
import org.eclipse.jface.text.ITextSelection;
import org.eclipse.ui.console.*;
import org.eclipse.ui.handlers.HandlerUtil;

public class Action extends AbstractHandler {
    public Object execute(ExecutionEvent event) {
        var editor = HandlerUtil.getActiveEditor(event);
        var file = editor == null ? null : editor.getEditorInput().getAdapter(IFile.class);
        var shell = HandlerUtil.getActiveShell(event);
        if (file == null || !"mj".equals(file.getFileExtension())) {
            MessageDialog.openInformation(shell,"MiraPGL","Open a .mj file first.");
            return null;
        }
        if (editor.isDirty()) editor.doSave(null);
        if (editor.isDirty()) return null;
        String mode = event.getCommand().getId().substring("org.mirapgl.".length());
        var cmd = new ArrayList<String>();
        String local = System.getenv("LOCALAPPDATA");
        Path runtime = Path.of(local == null ? "" : local,"MiraPGL","runtime","Scripts","python.exe");
        if (local != null && Files.isRegularFile(runtime)) {
            cmd.addAll(List.of(runtime.toString(),"-m","mirapgl"));
        } else cmd.add("mirapgl");
        cmd.add(mode);
        cmd.add(file.getLocation().toOSString());
        if (mode.equals("debug")) {
            int line = HandlerUtil.getCurrentSelection(event) instanceof ITextSelection sel ? sel.getStartLine()+1 : 1;
            cmd.addAll(List.of("--break",Integer.toString(line)));
        }
        var console = new IOConsole("MiraPGL " + mode,null);
        var manager = ConsolePlugin.getDefault().getConsoleManager();
        manager.addConsoles(new IConsole[]{console});
        manager.showConsoleView(console);
        var worker = new Thread(() -> {
            try (var out = console.newOutputStream()) {
                try {
                    var builder = new ProcessBuilder(cmd).directory(file.getLocation().toFile().getParentFile()).redirectErrorStream(true);
                    builder.environment().put("PYTHONUNBUFFERED","1");
                    var process = builder.start();
                    if (mode.equals("debug")) {
                        out.write("Debug commands: n step, p name, c continue, q quit\n");
                        var input = new Thread(() -> {
                            try { console.getInputStream().transferTo(process.getOutputStream()); }
                            catch (IOException ignored) {}
                        });
                        input.setDaemon(true);
                        input.start();
                    }
                    process.getInputStream().transferTo(out);
                    out.write("\nExit " + process.waitFor() + "\n");
                } catch (Exception error) { out.write(error.toString()); }
            } catch (IOException error) { error.printStackTrace(); }
            finally { try { console.getInputStream().close(); } catch (IOException ignored) {} }
        });
        worker.setDaemon(true);
        worker.start();
        return null;
    }
}
