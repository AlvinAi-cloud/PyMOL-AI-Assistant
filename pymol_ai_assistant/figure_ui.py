"""Optional batch actions. Single images use PyMOL’s native Draw/Ray and export controls."""
from pathlib import Path
import json
import threading

from pymol.Qt import QtCore, QtGui, QtWidgets as W
from . import figures
from .config import write_json
from .commands import CommandCancelled

class RenderThread(QtCore.QThread):
    progress = QtCore.Signal(str)

    def run(self):
        try:
            self.result = figures.render(*self.args, cancelled=self.stop, progress=self.progress.emit)
        except Exception as error:
            self.error = error


class RenderProgress(W.QDialog):
    """Only explicit cancellation sets the shared assistant stop flag."""
    def __init__(self, parent, stop):
        super().__init__(parent)
        self.stop = stop
        self.setWindowTitle("Batch rendering")
        self.setWindowModality(QtCore.Qt.ApplicationModal)
        self.setMinimumWidth(360)
        layout = W.QVBoxLayout(self)
        self.label = W.QLabel("Preparing a copy of the scene…")
        layout.addWidget(self.label)
        bar = W.QProgressBar()
        bar.setRange(0, 0)
        layout.addWidget(bar)
        self.buttons = W.QDialogButtonBox(W.QDialogButtonBox.Cancel)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def reject(self):
        # Keep the window modal until PyMOL finishes the active Ray call.
        self.stop.set()
        self.label.setText("Stopping after this panel…")
        self.buttons.setDisabled(True)


def with_progress(parent, data, destination=None, include_session=False, cancelled=None):
    """The worker owns its PyMOL instance. The GUI thread owns the live instance."""
    worker = RenderThread(parent)
    worker.stop = cancelled if cancelled is not None else threading.Event()
    worker.error, worker.result = None, None
    worker.args = data, destination, include_session
    panel = RenderProgress(parent, worker.stop)
    worker.progress.connect(panel.label.setText)
    worker.finished.connect(panel.accept)
    worker.start()
    panel.exec()
    worker.wait()
    panel.deleteLater()
    worker.deleteLater()
    if worker.error:
        raise worker.error
    return worker.result


def default_folder(directory):
    try:
        value = json.loads((directory/"figure-output.json").read_text())["folder"]
        if isinstance(value,str) and Path(value).is_absolute():
            return Path(value)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    pictures = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.PicturesLocation)
    return (Path(pictures) if pictures else Path.home()) / "PyMOL Figures"


class BatchActions:
    """A submenu for matched sets and 0.8 recipes, without another viewer."""
    def __init__(self, owner, menu_type, help_text):
        self.owner, self.tools = owner, owner.dock.tools
        self.menu = menu_type("Batch rendering",owner.menu)
        help_text(owner.menu.addMenu(self.menu),
                  "Render several matching PNGs from one camera using the live graphics settings. The active scene stays unchanged.")
        self.panels = {}
        for name,title in figures.PANELS.items():
            item = self.panels[name] = self.menu.addAction(title)
            item.setCheckable(True)
            item.setChecked(name in ("cartoon","surface"))
            help_text(item, {"current":"Render the current representations along with the other selected images.",
                "focus":"Show the current highlights on a translucent cartoon, or use ligands and selected residues at 70% transparency.",
                "cartoon":"Include a cartoon and ligand sticks with the same camera and colors.",
                "surface":"Include a molecular surface and ligand sticks with the same camera and colors."}[name])
        self.menu.addSeparator()
        self.dimensions = (1800,1200)
        self.size = self.menu.addAction("Size…   1800 × 1200 px",self.change_size)
        help_text(self.size,"Set pixel dimensions for matching 300 dpi PNGs. The maximum is 12 megapixels per panel.")
        self.source = self.menu.addAction("Include source session")
        self.source.setCheckable(True)
        help_text(self.source,"Also save source.pse including hidden objects. Only share if you intend to include all loaded data.")
        self.labels = self.menu.addAction("Keep existing labels")
        self.labels.setCheckable(True)
        self.labels.setChecked(True)
        help_text(self.labels,"Keep labels already shown on the structure in all matching images.")
        self.menu.addSeparator()
        self.export = self.menu.addAction("Render matching images…",self.render_set)
        help_text(self.export, "Choose a folder for the selected PNGs, a recipe and display records. Each batch creates a new subfolder.")
        self.repeat = self.menu.addAction("Repeat recipe…",self.replay)
        help_text(self.repeat,"Choose a previous figure.json and render its images using the original session, saved camera and state.")
        self.previous = self.menu.addAction("Use saved batch preset…",self.legacy)
        help_text(self.previous,"Render a set from a batch preset previously saved by the assistant or in version 0.8.")
        self.folder = self.menu.addAction("Choose output folder…",self.choose_folder)
        help_text(self.folder,"Choose the default location for both assistant and manual batch renders.")
        self.reveal = self.menu.addAction("Show last batch", self.show_last)
        help_text(self.reveal,"Open the most recently exported batch in the file manager.")
        self.menu.aboutToShow.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.export.setEnabled(sum(item.isChecked() for item in self.panels.values()) >= 2)
        self.reveal.setEnabled(bool(self.tools.last_figure and self.tools.last_figure.folder))
        try:
            self.previous.setVisible(bool(self.tools.styles.all()))
        except ValueError:
            self.previous.setVisible(False)

    def show_last(self):
        result = self.tools.last_figure
        if result and result.folder:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(result.folder)))

    def change_size(self):
        import re
        text,ok = W.QInputDialog.getText(self.owner.window,"Batch image size",
                "Width × height in pixels per image",text="%d × %d" % self.dimensions)
        if not ok:
            return
        try:
            width,height = map(int,re.split(r"[xX×]",text))
            figures.settings({"width":width,"height":height})
            self.dimensions = width,height
            self.size.setText("Size…   %d × %d px" % self.dimensions)
        except ValueError:
            self.problem("Use width × height, 256 to 4800 pixels on each side, up to 12 megapixels.")

    def choose_folder(self):
        path = W.QFileDialog.getExistingDirectory(self.owner.window, "Choose batch output folder", str(self.tools.export_root))
        if path:
            self.tools.export_root = Path(path)
            write_json(self.tools.directory/"figure-output.json", {"folder":path})
            return True
        return False

    def problem(self,message):
        W.QMessageBox.warning(self.owner.window,"Batch rendering",str(message))

    def render_set(self):
        self.owner.dock.sync_workspace()
        focus = self.tools.focus
        self.run({"panels":[k for k,item in self.panels.items() if item.isChecked()],
                  "preset":"current", "palette":"keep", "labels":self.labels.isChecked(),
                  "highlights":focus.selection if focus else "auto",
                  "transparency":focus.transparency if focus else .70,
                  "width":self.dimensions[0],"height":self.dimensions[1]})

    def legacy(self):
        try:
            styles = self.tools.styles.all()
            name,ok = W.QInputDialog.getItem(self.owner.window,"Batch preset","Choose a saved batch preset",sorted(styles),0,False)
            if ok:
                self.run(styles[name])
        except Exception as exc:
            self.problem(exc)

    def replay(self):
        path,_ = W.QFileDialog.getOpenFileName(self.owner.window,"Repeat a recipe with the open session","","Figure recipe (*.json)")
        if path:
            try:
                self.run(*figures.read_recipe(path))
            except Exception as exc:
                self.problem(exc)

    def run(self,plan,camera=None,frame=None):
        if self.owner.dock.agent.active:
            return
        try:
            self.owner.dock.sync_workspace()
            data = figures.snapshot(self.tools.cmd,plan,camera,frame)
            if not self.choose_folder():
                return
            result = with_progress(self.owner.window,data,self.tools.export_root,self.source.isChecked())
            self.tools.last_figure = result
            self.tools.chat_figure = result.plan
            self.owner.dock.set_status("Saved %d images in %s. " % (len(result.images),result.folder) + " ".join(result.warnings))
            self.refresh()
            self.show_last()
        except CommandCancelled:
            self.owner.dock.set_status("Batch cancelled.")
        except Exception as exc:
            self.problem(exc)
