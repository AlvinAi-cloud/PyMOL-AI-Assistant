"""Publication workspace shared by manual and assistant-driven Ray jobs."""
from pathlib import Path
import json
import threading

from pymol.Qt import QtCore, QtGui, QtWidgets as W
from . import figures
from .graphics import OPTION_VALUES, PALETTES, PRESETS, HELP
from .config import write_json
from .commands import CommandCancelled

TITLES = {"shadows":"Shadows", "surface_depth":"Surface depth", "depth_cue":"Depth cue",
          "silhouettes":"Silhouettes", "outline_strength":"Outline", "outline_color":"Outline color",
          "material":"Material", "background":"Background", "projection":"Projection", "quality":"Ray quality"}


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
        self.setWindowTitle("Publication figures")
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


def combo(items):
    box = W.QComboBox()
    box.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(10)
    box.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
    for key,text in items:
        box.addItem(text,key)
    return box


def button(label, fn, tip):
    b = W.QPushButton(label)
    b.setAutoDefault(False)
    b.clicked.connect(lambda _checked=False:fn())
    b.setToolTip(tip)
    return b


def default_folder(directory):
    try:
        value = json.loads((directory/"figure-output.json").read_text())["folder"]
        if isinstance(value,str) and Path(value).is_absolute():
            return Path(value)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    pictures = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.PicturesLocation)
    return (Path(pictures) if pictures else Path.home()) / "PyMOL Figures"


def caption(text):
    label = W.QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


class FigureDialog(W.QDialog):
    def __init__(self, dock):
        super().__init__(dock.window())
        self.dock, self.tools = dock, dock.tools
        self.result = self.camera = self.frame = self.current_panel = None
        self.setWindowTitle("Publication Figures")
        self.resize(1000, 685)
        self.setMinimumWidth(810)
        outer = W.QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)
        top = W.QHBoxLayout()
        self.styles = combo([])
        self.styles.setMinimumWidth(210)
        self.styles.setMaximumWidth(260)
        self.styles.activated.connect(self.load_style)
        self.reload_styles()
        top.addWidget(caption("My presets"))
        top.addWidget(self.styles)
        top.addWidget(button("Save as…",self.save_style,"Save all current panel, lighting and output choices as a reusable preset."))
        top.addWidget(button("Remove",self.remove_style,"Remove the selected saved preset from this profile."))
        top.addStretch()
        top.addWidget(button("Load recipe…",self.load_recipe,"Use the camera and settings from a figure.json with the active document."))
        top.addWidget(button("Match reference…",self.match,"Attach an example image to the assistant. You can edit the message before sending."))
        outer.addLayout(top)
        layout = W.QHBoxLayout()
        layout.setSpacing(18)
        outer.addLayout(layout,1)
        controls = W.QWidget()
        controls.setFixedWidth(319)
        left = W.QVBoxLayout(controls)
        left.setContentsMargins(0,0,0,0)
        layout.addWidget(controls)
        self.tabs = W.QTabWidget()
        left.addWidget(self.tabs)
        normal, options = W.QWidget(), W.QWidget()
        self.tabs.addTab(normal,"Layout")
        self.tabs.addTab(options,"Lighting and edges")
        form = W.QFormLayout(normal)
        form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(9)
        form.addRow(caption("Panels with a shared camera"))
        panels = W.QGridLayout()
        self.panels = {}
        for i,(name,title) in enumerate(figures.PANELS.items()):
            item = self.panels[name] = W.QCheckBox("Focus" if name=="focus" else title)
            item.setToolTip({"focus":"Translucent protein with opaque ligand or selected-residue sticks.",
                             "current":"Keep the representations in the current viewport.",
                             "surface":"Show enabled polymers as an opaque molecular surface.",
                             "cartoon":"Show enabled polymers as a cartoon with ligand sticks."}[name])
            panels.addWidget(item,i//2,i%2)
        form.addRow(panels)
        self.lighting = combo([("current","Current lighting")]+[(k,v[0]) for k,v in PRESETS.items()])
        self.palette = combo([("keep","Keep my colors")]+[(k,v[0]) for k,v in PALETTES.items()])
        for box,items in [(self.lighting,PRESETS),(self.palette,PALETTES)]:
            for i,v in enumerate(items.values(),1):
                box.setItemData(i,v[1],QtCore.Qt.ToolTipRole)
        form.addRow("Lighting", self.lighting)
        form.addRow("Polymers", self.palette)
        self.options = {}
        extra = W.QFormLayout(options)
        extra.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
        extra.setVerticalSpacing(12)
        extra.addRow(caption("Override preset settings"))
        for k in ("background","projection","quality","material","shadows","surface_depth","depth_cue","silhouettes","outline_strength","outline_color"):
            entries = [(v,("On" if v else "Off") if isinstance(v,bool) else str(v).capitalize()) for v in OPTION_VALUES[k]]
            required = k in figures.DEFAULT["options"]
            box = self.options[k] = combo(entries if required else [(None, "Preset default")]+entries)
            box.setToolTip(HELP[k])
            (form if required else extra).addRow(TITLES[k], box)
        extra.addRow(W.QLabel("Outline settings require Silhouettes."))
        self.highlights = W.QLineEdit()
        self.highlights.setPlaceholderText("Auto · ligand + sele")
        self.highlights.setToolTip("Enter a PyMOL selection such as organic or sele. Leave blank for enabled ligands and selected residues.")
        form.addRow("Highlights",self.highlights)
        self.opacity = W.QSpinBox()
        self.opacity.setRange(0,100)
        self.opacity.setSuffix("%")
        self.opacity.setToolTip("Protein transparency in the focus panel. Highlight sticks remain opaque.")
        form.addRow("Transparency",self.opacity)
        self.labels = W.QCheckBox("Keep existing labels")
        form.addRow(self.labels)
        self.width_box, self.height_box = W.QSpinBox(), W.QSpinBox()
        dims = W.QHBoxLayout()
        for index,widget in enumerate((self.width_box,self.height_box)):
            widget.setRange(256,4800)
            widget.setSingleStep(100)
            widget.setAccessibleName("Height in pixels" if index else "Width in pixels")
            if index: dims.addWidget(W.QLabel("×"))
            dims.addWidget(widget)
        form.addRow("Size (px)",dims)
        self.use_recipe = W.QCheckBox("Use saved camera and state")
        self.use_recipe.setToolTip("Use the framing and molecular state from the recipe or the latest AI panels. Uncheck to use the live view.")
        self.use_recipe.setEnabled(False)
        form.addRow(self.use_recipe)
        self.include_session = W.QCheckBox("Include full source session (.pse)")
        self.include_session.setToolTip("Saves all loaded objects, including hidden ones, locally beside the PNGs. Only include this when appropriate to share.")
        left.addWidget(self.include_session)

        right = W.QVBoxLayout()
        layout.addLayout(right,1)
        header = W.QHBoxLayout()
        self.heading = caption("Ray preview")
        header.addWidget(self.heading,1)
        self.info = W.QLabel("300 dpi PNG  ·  One file per panel")
        header.addWidget(self.info)
        right.addLayout(header)
        self.canvas = W.QLabel("Choose panels on the left, then click Preview.\nThe working scene stays unchanged.")
        self.canvas.setAlignment(QtCore.Qt.AlignCenter)
        self.canvas.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Ignored)
        self.canvas.setMinimumSize(340,195)
        self.canvas.setStyleSheet("QLabel {background:#ffffff;color:#496073;border:1px solid #c8d2db;border-radius:7px;padding:5px;}")
        right.addWidget(self.canvas,1)
        self.thumbs = W.QHBoxLayout()
        self.thumbs.setSpacing(8)
        right.addLayout(self.thumbs)
        self.status = W.QLabel("Previews use a smaller Ray render. Export uses the selected resolution.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setMinimumHeight(37)
        self.status.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        right.addWidget(self.status)
        foot = W.QHBoxLayout()
        self.output = W.QLabel()
        self.output.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred)
        self.output.setTextFormat(QtCore.Qt.PlainText)
        self.output.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.folder_label()
        foot.addWidget(button("Folder…",self.choose_folder,"Select the local output folder for manual and assistant figure sets."))
        foot.addWidget(self.output,1)
        self.reveal = button("Show files",self.reveal_export,"Open the most recent exported folder in the file manager.")
        self.reveal.setEnabled(False)
        foot.addWidget(self.reveal)
        foot.addWidget(button("Apply view",self.apply_view,"Apply the chosen panel and settings to the active scene with an automatic checkpoint."))
        self.preview_button = button("Preview",lambda:self.run(False),"Ray-render the checked panels at preview size without changing your scene.")
        self.export_button = button("Export set…",lambda:self.run(True),"Choose a folder for numbered PNGs and figure.json. Existing files are preserved.")
        foot.addWidget(self.preview_button)
        foot.addWidget(self.export_button)
        outer.addLayout(foot)
        self.apply_plan(figures.DEFAULT)
        self.panels["focus"].setChecked(self.can_focus())
        self.refresh_dependencies()
        for panel in self.panels.values():
            panel.toggled.connect(self.refresh_dependencies)
        self.options["silhouettes"].currentIndexChanged.connect(self.refresh_dependencies)
        for w in self.findChildren(W.QComboBox):
            if w is not self.styles:
                w.currentIndexChanged.connect(self.dirty)
        for w in self.findChildren(W.QCheckBox):
            if w is not self.include_session:
                w.toggled.connect(self.dirty)
        for w in [self.width_box,self.height_box,self.opacity]:
            w.valueChanged.connect(self.dirty)
        self.highlights.textChanged.connect(self.dirty)
        self.dock.agent.busy_changed.connect(self.setDisabled)
        if self.tools.last_figure:
            self.display(self.tools.last_figure, adopt=True)

    def can_focus(self):
        from .focus import focus_target, default_focus_selection
        try:
            focus_target(self.tools.cmd, default_focus_selection(self.tools.cmd))
            return True
        except Exception:
            return False

    def refresh_dependencies(self):
        for w in (self.opacity,self.highlights):
            w.setEnabled(self.panels["focus"].isChecked())
        for k in ("outline_strength","outline_color"):
            self.options[k].setEnabled(self.options["silhouettes"].currentData() is not False)

    def dirty(self):
        if self.result:
            self.status.setText("Settings changed. Preview again to update the panels.")

    def apply_plan(self,plan):
        plan = figures.settings(plan)
        self.order = list(plan["panels"]) + [k for k in self.panels if k not in plan["panels"]]
        for key,w in self.panels.items():
            w.setChecked(key in plan["panels"])
        self.lighting.setCurrentIndex(self.lighting.findData(plan["preset"]))
        self.palette.setCurrentIndex(self.palette.findData(plan["palette"]))
        self.highlights.setText("" if plan["highlights"] == "auto" else plan["highlights"])
        self.labels.setChecked(plan["labels"])
        self.opacity.setValue(round(plan["transparency"]*100))
        for k,w in self.options.items():
            value = plan["options"].get(k)
            w.setCurrentIndex(next(i for i in range(w.count()) if w.itemData(i)==value))
        self.width_box.setValue(plan["width"])
        self.height_box.setValue(plan["height"])

    def plan(self):
        return figures.settings(dict(panels=[key for key in self.order if self.panels[key].isChecked()],
            preset=self.lighting.currentData(), palette=self.palette.currentData(),
            highlights=self.highlights.text().strip() or "auto", labels=self.labels.isChecked(),
            transparency=self.opacity.value()/100, width=self.width_box.value(), height=self.height_box.value(),
            options={k:w.currentData() for k,w in self.options.items() if w.currentData() is not None}))

    def run(self,export):
        try:
            plan = self.plan()
            if export and not self.choose_folder():
                return
            view = self.camera if self.use_recipe.isChecked() else None
            data = figures.snapshot(self.tools.cmd, plan, view, self.frame if view else None)
            result = with_progress(self,data,self.tools.export_root if export else None,
                                   self.include_session.isChecked() and export)
            self.tools.last_figure = result
            self.tools.chat_figure = result.plan
            self.camera, self.frame = result.camera, result.state
            self.use_recipe.setEnabled(True)
            self.display(result)
        except Exception as error:
            self.problem(error)

    def show_panel(self,panel):
        self.current_panel = panel
        self.heading.setText(figures.PANELS[panel])
        for i in range(self.thumbs.count()):
            item = self.thumbs.itemAt(i).widget()
            item.setChecked(item.property("panel")==panel)
        self.scale_image()

    def scale_image(self):
        if self.result and self.current_panel in self.result.images:
            image = self.result.images[self.current_panel]
            size = self.canvas.contentsRect().size()
            if size.width()>1 and size.height()>1:
                ratio = self.canvas.devicePixelRatioF()
                scaled = QtGui.QPixmap.fromImage(image).scaled(
                    size * ratio, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
                scaled.setDevicePixelRatio(ratio)
                self.canvas.setPixmap(scaled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scale_image()

    def display(self,result,adopt=False):
        if adopt:
            self.apply_plan(result.plan)
            self.styles.setCurrentIndex(0)
            self.camera, self.frame = result.camera, result.state
            self.use_recipe.setEnabled(True)
            self.use_recipe.setChecked(True)
        self.result = result
        while self.thumbs.count():
            old = self.thumbs.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for panel,image in result.images.items():
            tile = W.QToolButton()
            tile.setProperty("panel",panel)
            tile.setText("Focus" if panel=="focus" else figures.PANELS[panel])
            tile.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
            tile.setSizePolicy(W.QSizePolicy.Expanding,W.QSizePolicy.Fixed)
            tile.setCheckable(True)
            tile.setIcon(QtGui.QIcon(QtGui.QPixmap.fromImage(figures.preview_image(image,result.plan["options"]["background"]))))
            tile.setIconSize(QtCore.QSize(106,64))
            tile.clicked.connect(lambda checked=False,p=panel:self.show_panel(p))
            tile.setStyleSheet("QToolButton {border:1px solid #c3ccd6;border-radius:6px;background:white;color:#35455a;padding:5px;} QToolButton:checked {border:2px solid #2679c8;padding:4px;background:#eef6ff;}")
            self.thumbs.addWidget(tile)
        self.show_panel(self.current_panel if self.current_panel in result.images else next(iter(result.images)))
        self.info.setText(("Export" if result.folder else "Preview") + "  ·  %d × %d px"%result.dimensions)
        if result.folder:
            self.last_folder=result.folder
            self.reveal.setEnabled(True)
        self.status.setText(("Saved in “" + result.folder.name + "”. Choose Show files to open the folder." if result.folder else
                             "Camera locked across panels. Choose a thumbnail to inspect it.")+
                            "  " + " ".join(result.warnings))
        QtCore.QTimer.singleShot(0,self.scale_image)

    def folder_label(self):
        folder = str(self.tools.export_root)
        self.output.setToolTip(folder)
        self.output.setText(self.output.fontMetrics().elidedText(self.tools.export_root.name or folder,QtCore.Qt.ElideMiddle,225))

    def choose_folder(self):
        start = self.tools.export_root
        chosen = W.QFileDialog.getExistingDirectory(self,"Save figure sets in",str(start if start.is_dir() else start.parent))
        if chosen:
            self.tools.export_root=Path(chosen)
            self.folder_label()
            write_json(self.tools.directory/"figure-output.json",{"folder":chosen})
        return bool(chosen)

    def reveal_export(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.last_folder)))

    def reload_styles(self,chosen=None):
        self.styles.clear()
        self.styles.addItem("Custom settings",None)
        for name in sorted(self.tools.styles.all(),key=str.casefold):
            self.styles.addItem(name,name)
        if chosen:
            self.styles.setCurrentIndex(self.styles.findData(chosen))

    def load_style(self):
        name = self.styles.currentData()
        if name:
            self.apply_plan(self.tools.styles.get(name))
            self.use_recipe.setChecked(False)
            self.status.setText("Loaded “"+name+"”. Preview to see this style on the current scene.")

    def save_style(self):
        name,ok = W.QInputDialog.getText(self,"Save figure preset","Preset name")
        if ok:
            try:
                saved = self.tools.styles.save(name,self.plan())
                self.reload_styles(saved)
                self.status.setText("Saved “"+saved+"” for other figures.")
            except Exception as error:
                self.problem(error)

    def remove_style(self):
        name=self.styles.currentData()
        if name and W.QMessageBox.question(self,"Remove preset","Remove “"+name+"” from My presets?")==W.QMessageBox.Yes:
            self.tools.styles.remove(name)
            self.reload_styles()

    def load_recipe(self):
        path,_ = W.QFileDialog.getOpenFileName(self,"Load a figure recipe","","Figure recipe (*.json)")
        if path:
            try:
                plan,self.camera,self.frame=figures.read_recipe(path)
                self.apply_plan(plan)
                self.styles.setCurrentIndex(0)
                self.use_recipe.setEnabled(True)
                self.use_recipe.setChecked(True)
                self.status.setText("Using the saved camera and state with the open scene. For an exact match, open the same source session first.")
            except Exception as error:
                self.problem(error)

    def apply_view(self):
        try:
            plan=self.plan()
            panel=self.current_panel if self.current_panel in plan["panels"] else plan["panels"][0]
            framing = (self.camera, self.frame) if self.use_recipe.isChecked() else None
            self.tools.apply([{"operation":"figure_apply","settings":plan,"panel":panel}], framing=framing)
            self.status.setText("Applied "+figures.PANELS[panel]+" to the live scene. A checkpoint was saved.")
        except Exception as error:
            self.problem(error)

    def match(self):
        try:
            plan=self.plan()
            if self.dock.attach():
                self.dock.input.setPlainText("Match the reference style using my current camera. Prepare and inspect a figure preview, refine it if needed, and keep my molecular colors. Start from these settings. "+json.dumps(plan))
                self.close()
                self.dock.show()
                self.dock.input.setFocus()
        except Exception as error:
            self.problem(error)

    def problem(self,error):
        self.status.setText(str(error))
        if not isinstance(error,CommandCancelled):
            W.QMessageBox.warning(self,"Publication figures",str(error))
