using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;

class Setup {
    static int Run(string file, string arguments, string folder) {
        var launch = new ProcessStartInfo(file, arguments);
        launch.WorkingDirectory = folder;
        launch.UseShellExecute = false;
        using (var child = Process.Start(launch)) {
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    static string Python(string work) {
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        foreach (string exe in new string[] { Path.Combine(local,@"Programs\Python\Python312\python.exe"),"py.exe","python.exe","python3.exe" }) {
            try {
                if (Run(exe,"-c \"import sys;sys.exit(sys.version_info < (3,10))\"",work)==0) return exe;
            } catch (System.ComponentModel.Win32Exception) {}
        }
        return null;
    }
    static int Main(string[] args) {
        bool test = args.Length == 1 && args[0] == "--smoke";
        string work = Path.Combine(Path.GetTempPath(), "MiraPGL-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        try {
            using (var data = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
            using (var zip = new ZipArchive(data, ZipArchiveMode.Read)) {
                foreach (var entry in zip.Entries) {
                    if (entry.Name != entry.FullName) throw new IOException("Invalid resource path");
                    entry.ExtractToFile(Path.Combine(work, entry.Name));
                }
            }
            string python = Python(work);
            if (python == null && !test) {
                Run("winget.exe","install --id Python.Python.3.12 -e --scope user --source winget",work);
                python = Python(work);
            }
            if (python == null) throw new Exception("Python 3.10 or newer is required.");
            return Run(python,"-I install.py" + (test ? " --smoke" : ""),work);
        } catch (Exception error) {
            Console.Error.WriteLine(error.Message);
            return 1;
        } finally {
            if (!test) { Console.WriteLine("Press Enter to close."); Console.ReadLine(); }
            if (Path.GetDirectoryName(work).TrimEnd('\\') == Path.GetTempPath().TrimEnd('\\') &&
                Path.GetFileName(work).StartsWith("MiraPGL-")) Directory.Delete(work,true);
        }
    }
}
