package org.mirapgl;
import com.intellij.openapi.actionSystem.*;
import com.intellij.openapi.fileEditor.*;
import com.intellij.openapi.fileTypes.FileType;
import com.intellij.openapi.vfs.LocalFileSystem;
import java.awt.BorderLayout;
import java.awt.event.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import javax.swing.*;

public abstract class Tools extends AnAction {
    public static final class Source implements FileType {
        public static final Source INSTANCE = new Source();
        public String getName() { return "MiraPGL"; }
        public String getDescription() { return "MiraPGL source"; }
        public String getDefaultExtension() { return "mj"; }
        public Icon getIcon() { return null; }
        public boolean isBinary() { return false; }
    }
    public static final class Run extends Tools {}
    public static final class Check extends Tools {}
    public static final class Debug extends Tools {}
    public static final class New extends Tools {}

    public void actionPerformed(AnActionEvent event) {
        var project = event.getProject();
        if (project == null) return;
        try {
            if (this instanceof New) {
                var folder = new JFileChooser(project.getBasePath());
                folder.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY);
                if (folder.showDialog(null,"Choose parent folder") != JFileChooser.APPROVE_OPTION) return;
                String name = JOptionPane.showInputDialog("Project name","HelloMira");
                if (name == null) return;
                if (!name.matches("[a-zA-Z][a-zA-Z0-9_-]*")) throw new IOException("Use letters, numbers, hyphens and underscores");
                Path dir = Files.createDirectory(folder.getSelectedFile().toPath().resolve(name));
                Path file = Files.writeString(dir.resolve("main.mj"),"let greeting = \"Hello, World!\"\nprint(greeting)\n",StandardOpenOption.CREATE_NEW);
                var source = LocalFileSystem.getInstance().refreshAndFindFileByPath(file.toString().replace('\\','/'));
                if (source != null) FileEditorManager.getInstance(project).openFile(source,true);
                return;
            }
            var editor = event.getData(CommonDataKeys.EDITOR);
            if (editor == null) throw new IOException("Open a .mj file first.");
            var manager = FileDocumentManager.getInstance();
            var file = manager.getFile(editor.getDocument());
            if (file == null || !"mj".equals(file.getExtension())) throw new IOException("Select a .mj file");
            manager.saveDocument(editor.getDocument());
            if (manager.isDocumentUnsaved(editor.getDocument())) return;
            var cmd = new ArrayList<String>();
            String local = System.getenv("LOCALAPPDATA");
            Path exe = Path.of(local == null ? "" : local,"MiraPGL","runtime","Scripts","python.exe");
            if (local != null && Files.isRegularFile(exe)) cmd.addAll(List.of(exe.toString(),"-m","mirapgl"));
            else cmd.add("mirapgl");
            cmd.add(getClass().getSimpleName().toLowerCase(Locale.ROOT));
            cmd.add(file.getPath());
            if (this instanceof Debug) cmd.addAll(List.of("--break",Integer.toString(editor.getCaretModel().getLogicalPosition().line+1)));
            var builder = new ProcessBuilder(cmd).directory(new File(file.getPath()).getParentFile()).redirectErrorStream(true);
            builder.environment().put("PYTHONUNBUFFERED","1");
            console(builder.start());
        } catch (Exception e) { JOptionPane.showMessageDialog(null,e.toString(),"MiraPGL",JOptionPane.ERROR_MESSAGE); }
    }

    private void console(Process process) {
        var window = new JFrame("MiraPGL • n step, p name, c continue, q quit");
        var output = new JTextArea(20,72);
        output.setEditable(false);
        var input = new JTextField();
        var writer = new PrintWriter(process.getOutputStream(),true);
        input.addActionListener(e -> {writer.println(input.getText()); input.setText("");});
        window.add(new JScrollPane(output));
        window.add(input,BorderLayout.SOUTH);
        window.setDefaultCloseOperation(JFrame.DISPOSE_ON_CLOSE);
        window.addWindowListener(new WindowAdapter(){
            public void windowClosed(WindowEvent e){ process.destroy(); }
        });
        window.pack();
        window.setVisible(true);
        var reader = new Thread(() -> {
            try (var stream = process.inputReader()) {
                String line;
                while ((line=stream.readLine()) != null) {
                    String s = line;
                    SwingUtilities.invokeLater(() -> output.append(s+"\n"));
                }
            } catch (IOException e) { SwingUtilities.invokeLater(() -> output.append(e.toString())); }
            finally { SwingUtilities.invokeLater(() -> input.setEnabled(false)); }
        });
        reader.setDaemon(true);
        reader.start();
    }
}
