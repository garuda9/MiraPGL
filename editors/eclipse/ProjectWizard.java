package org.mirapgl;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import org.eclipse.jface.dialogs.MessageDialog;
import org.eclipse.jface.viewers.IStructuredSelection;
import org.eclipse.jface.wizard.Wizard;
import org.eclipse.ui.*;
import org.eclipse.ui.dialogs.WizardNewProjectCreationPage;
import org.eclipse.ui.ide.IDE;

public class ProjectWizard extends Wizard implements INewWizard {
    private final WizardNewProjectCreationPage page = new WizardNewProjectCreationPage("project");
    public void init(IWorkbench workbench, IStructuredSelection selection) {
        setWindowTitle("New MiraPGL Project");
        page.setTitle("MiraPGL Project");
        page.setDescription("Choose a project name and folder for main.mj");
    }
    public void addPages() { addPage(page); }
    public boolean performFinish() {
        try {
            var project = page.getProjectHandle();
            var spec = project.getWorkspace().newProjectDescription(project.getName());
            if (!page.useDefaults()) spec.setLocationURI(page.getLocationURI());
            project.create(spec, null);
            project.open(null);
            var file = project.getFile("main.mj");
            var sample = "let message = \"Hello, World!\"\nprint(message)\n";
            file.create(new ByteArrayInputStream(sample.getBytes(StandardCharsets.UTF_8)),false,null);
            IDE.openEditor(PlatformUI.getWorkbench().getActiveWorkbenchWindow().getActivePage(),file);
            return true;
        } catch (Exception e) {
            MessageDialog.openError(getShell(),"Project creation failed",e.toString());
            return false;
        }
    }
}
