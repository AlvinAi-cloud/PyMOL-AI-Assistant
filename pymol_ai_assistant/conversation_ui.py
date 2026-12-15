"""Small, local history and recovery controls for the assistant dock."""
from datetime import datetime
from pymol.Qt import QtCore, QtWidgets, QtGui

from .projects import Conversations, scope_key
from .vision import encode_image, load_reference
from .figure_ui import FigureDialog, default_folder, with_progress


class PromptEdit(QtWidgets.QPlainTextEdit):
    image_pasted = QtCore.Signal(object)

    def canInsertFromMimeData(self, source):
        return source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        if source.hasImage():
            self.image_pasted.emit(source.imageData())
        else:
            super().insertFromMimeData(source)


def stamp(path):
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%b %d, %Y  %H:%M:%S")


class Workspace:
    def init_workspace(self):
        self.conversations = Conversations(self.tools.directory)
        self.capabilities = {}
        self.reference = self.figure_dialog = None
        self.pending_figure = None
        self.agent.finished.connect(self.show_figure_result)
        self.tools.export_root = default_folder(self.tools.directory)
        self.tools.render_figure = lambda *a,**kw: with_progress(self.window(),*a,**kw)
        self.tools.figure_callback = self.figure_result
        self.sync_timer = QtCore.QTimer(self)
        self.sync_timer.setInterval(1400)
        self.sync_timer.timeout.connect(self.sync_workspace)
        self.sync_timer.start()

    def install_workflow(self,layout):
        row = QtWidgets.QHBoxLayout()
        self.flow_buttons = []
        for label,tip,callback in [
                ("Figures…","Prepare matched Ray panels and save custom presets.",self.figures),
                ("Attach","Attach a reference image for this request. You can also paste an image.",self.attach),
                ("Chats ▾","New chat, switch conversations and recover scenes.",None)]:
            b = QtWidgets.QPushButton(label)
            b.setToolTip(tip)
            b.setMinimumWidth(0)
            b.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
            if callback:
                b.clicked.connect(callback)
            else:
                menu=QtWidgets.QMenu(b)
                menu.aboutToShow.connect(self.populate_chats)
                self.chats_menu=menu
                b.clicked.connect(lambda _checked=False,btn=b: menu.popup(btn.mapToGlobal(QtCore.QPoint(0,btn.height()))))
            row.addWidget(b, 4 if label=="Figures…" else 3)
            self.flow_buttons.append(b)
        row.setSpacing(4)
        layout.addLayout(row)
        self.reference_chip=QtWidgets.QPushButton("Reference attached  ×")
        self.reference_chip.setToolTip("Included with the next Send and visual comparisons in that turn. Click to remove.")
        self.reference_chip.setIconSize(QtCore.QSize(34,26))
        self.reference_chip.clicked.connect(self.clear_reference)
        self.reference_chip.hide()
        layout.addWidget(self.reference_chip)

    def model_capabilities(self, model):
        return self.capabilities.setdefault((scope_key(self.connection),model),{})

    def sync_workspace(self):
        if self.agent.active:
            return False
        changed = self.tools.sync_project()
        if self.figure_dialog and (changed or self.figure_dialog.project != self.tools.project):
            self.figure_dialog.close()
            self.figure_dialog.deleteLater()
            self.figure_dialog=None
        if self.conversations.switch(self.tools.project, self.connection):
            self.load_history()
            self.clear_reference()
            self.input.clear()
            self._activity_trace=""
            self.render()
            self.refresh_activity()
            return True
        return False

    def load_history(self):
        self.tools.chat_figure = None
        self.history = self.conversations.read(self.conversations.path)

    def new_chat(self, identifier=None):
        if self.agent.active:
            return
        self.sync_workspace()
        self.conversations.select(identifier)
        self.load_history()
        self.clear_reference()
        self.input.clear()
        self._activity_trace=""
        self.update_status()
        self.render()
        self.input.setFocus()

    def populate_chats(self):
        self.sync_workspace()
        menu = self.chats_menu
        menu.clear()
        menu.addAction("New chat",lambda:self.new_chat())
        menu.addAction("New project with this scene",self.fresh_project)
        menu.addSeparator()
        for path in self.conversations.entries():
            rows = self.conversations.read(path)
            if rows:
                label = next((r["text"] for r in rows if r["role"]=="You"), "Chat").replace("\n"," ")
                action=menu.addAction(label[:48].replace("&","&&"))
                action.setCheckable(True)
                action.setChecked(path.stem==self.conversations.current)
                action.triggered.connect(lambda checked=False,key=path.stem:self.new_chat(key))
        menu.addSeparator()
        menu.addAction("Local chat archive…",self.archive)
        menu.addAction("Recover earlier scene…",self.recover)

    def fresh_project(self):
        if not self.agent.active:
            self.tools.sync_project(fresh=True)
            self.sync_workspace()
            self.set_status("New project. Older conversations and recovery files remain local.")

    def archive(self):
        if self.agent.active:
            return
        dlg=QtWidgets.QDialog(self)
        dlg.setWindowTitle("Local chat archive")
        dlg.resize(690,500)
        layout=QtWidgets.QVBoxLayout(dlg)
        note=QtWidgets.QLabel("Archived messages stay on this computer. Viewing a chat here does not add it to a model request.")
        note.setWordWrap(True)
        layout.addWidget(note)
        items=QtWidgets.QListWidget()
        items.setMaximumHeight(156)
        viewer=QtWidgets.QPlainTextEdit()
        viewer.setReadOnly(True)
        layout.addWidget(items)
        layout.addWidget(viewer,1)
        paths=self.conversations.entries(archived=True)
        for p in paths:
            rows=self.conversations.read(p)
            name=next((r["text"] for r in rows if r["role"]=="You"),"Chat")
            items.addItem(stamp(p)+"    "+name[:52].replace("\n"," "))
        def display(i):
            viewer.setPlainText("\n\n".join(row["role"]+"\n"+row["text"] for row in
                                self.conversations.read(paths[i])) if 0<=i<len(paths) else "")
        items.currentRowChanged.connect(display)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        buttons.rejected.connect(dlg.reject)
        delete=buttons.addButton("Delete selected chat",QtWidgets.QDialogButtonBox.DestructiveRole)
        def remove():
            i=items.currentRow()
            if i>=0 and QtWidgets.QMessageBox.question(dlg,"Delete local chat","Permanently delete this saved chat?")==QtWidgets.QMessageBox.Yes:
                path=paths.pop(i)
                if path==self.conversations.path:
                    self.clear()
                else:
                    path.unlink(missing_ok=True)
                items.takeItem(i)
                display(items.currentRow())
        delete.clicked.connect(remove)
        layout.addWidget(buttons)
        if paths:
            items.setCurrentRow(0)
        else:
            viewer.setPlainText("No saved chats yet.")
        dlg.exec()
        dlg.deleteLater()

    def recover(self):
        if self.agent.active:
            return
        files=self.tools.recovery_files()
        if not files:
            QtWidgets.QMessageBox.information(self,"Scene recovery","There are no recovery files in this profile.")
            return
        names=[f"{i+1}.  {stamp(p)}    Project {p.name[:6]}    " + ("Before restore" if p.parent.name=="recovery" else "Before edit") for i,p in enumerate(files)]
        value,ok=QtWidgets.QInputDialog.getItem(self,"Recover earlier scene",
            "Choose a local scene. The current scene will be backed up first.",names,0,False)
        if ok:
            try:
                self.tools.restore_file(files[names.index(value)],previous_project=True)
                self.sync_workspace()
                self.set_status("Restored as a new project. Previous scene saved in recovery.")
            except Exception as error:
                QtWidgets.QMessageBox.warning(self,"Scene recovery",str(error))

    def clear_reference(self):
        self.reference = None
        self.reference_chip.setIcon(QtGui.QIcon())
        self.reference_chip.hide()

    def set_reference(self,image):
        try:
            self.sync_workspace()
            if isinstance(image,QtGui.QPixmap):
                image=image.toImage()
            if not isinstance(image,QtGui.QImage) or image.isNull() or image.width()*image.height()>64_000_000:
                raise ValueError("Use an image up to 64 megapixels.")
            self.reference = encode_image(image,"Reference")[0]
            thumb=image.scaled(48,36,QtCore.Qt.KeepAspectRatio,QtCore.Qt.SmoothTransformation)
            self.reference_chip.setIcon(QtGui.QIcon(QtGui.QPixmap.fromImage(thumb)))
            self.reference_chip.show()
            self.set_status("Reference ready for the next Send. Click × to remove.")
            return True
        except Exception as error:
            self.set_status(str(error))
            return False

    def attach(self):
        if self.agent.active:
            return False
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,"Attach a style reference","","Images (*.png *.jpg *.jpeg *.tif *.tiff *.webp *.bmp)")
        if path:
            try:
                return self.set_reference(load_reference(path))
            except Exception as error:
                QtWidgets.QMessageBox.warning(self,"Reference image",str(error))
        return False

    def figures(self):
        if self.agent.active:
            return
        self.sync_workspace()
        try:
            if self.figure_dialog is None:
                self.figure_dialog=FigureDialog(self)
                self.figure_dialog.project=self.tools.project
            else:
                dialog=self.figure_dialog
                dialog.reload_styles(dialog.styles.currentData())
            self.figure_dialog.show()
            self.figure_dialog.raise_()
            self.figure_dialog.activateWindow()
        except Exception as error:
            QtWidgets.QMessageBox.warning(self,"Publication figures",str(error))

    def figure_result(self,result):
        if self.figure_dialog is not None:
            self.figure_dialog.display(result,adopt=True)
        self.pending_figure = self.tools.project
        self.flow_buttons[0].setToolTip("Open the latest Ray panels and their settings.")

    def show_figure_result(self):
        project, self.pending_figure = self.pending_figure, None
        self.sync_workspace()
        if project == self.tools.project and self.tools.last_figure and not self.agent.stopped:
            self.figures()
