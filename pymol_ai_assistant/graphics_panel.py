"""Non-modal controls for the existing PyMOL viewport."""
from functools import partial
import textwrap

from pymol.Qt import QtCore, QtWidgets as W
from .focus import FOCUS_HELP
from .graphics import BASE, HELP, OPTION_VALUES, PALETTES, PRESETS
from .live_graphics import lighting_name, palette_for, snapshot_settings

Qt = QtCore.Qt
TITLES = {"shadows":"Shadows", "surface_depth":"Surface depth", "depth_cue":"Depth cue",
          "silhouettes":"Silhouettes", "outline_strength":"Outline weight", "outline_color":"Outline color",
          "material":"Material", "background":"Background", "projection":"Projection", "quality":"Ray quality"}
HINTS = {
    "simple":"Balanced lighting for everyday viewing.",
    "soft":"Gentle shading brings out surface grooves.",
    "full":"Ray reveals shadows between overlapping parts.",
    "flat":"Even colors for diagrams. Try silhouettes.",
    "publication":"Fine outlines on white for print figures.",
    "illustration":"Flat colors with strong contours for diagrams.",
    "paper_cutout":"Matte shading with fine charcoal edges.",
    "studio":"Bright highlights for surfaces and sticks.",
}
TARGETS = [("auto","Ligands + selection"), ("organic","Ligands only"), ("sele","Selection only"),
           ("custom","Custom selection…")]


def tip(widget, message):
    widget.setToolTip(textwrap.fill(message, width=54))
    widget.setAccessibleDescription(message)
    return widget


def select(box, data):
    index = box.findData(data)
    box.setCurrentIndex(index if index >= 0 else 0)


def combo(name, items, description):
    box = W.QComboBox()
    box.setObjectName("settings_" + name)
    box.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(6)
    box.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
    for key,label in items:
        box.addItem(label,key)
        box.setItemData(box.count()-1, textwrap.fill(HELP.get(name+"_"+key,description),54), Qt.ToolTipRole)
    return tip(box, description)


def push(label, handler, description):
    btn = W.QPushButton(label)
    btn.setAutoDefault(False)
    btn.clicked.connect(lambda _=False:handler())
    return tip(btn, description)


class GraphicsPanel(W.QDockWidget):
    def __init__(self, owner):
        super().__init__("Graphics Settings", owner.window)
        self.owner, self.tools = owner, owner.dock.tools
        self.setObjectName("PyMOL_Graphics_Settings")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setMinimumWidth(287)
        self.setMaximumWidth(430)
        self._project = None
        self._styles = None
        self._syncing = False
        self._gesture = None
        self._focus_state = None
        self.controls = {}
        scroll = W.QScrollArea()
        scroll.setFrameShape(W.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        self.body = W.QWidget()
        self.body.setObjectName("settings_body")
        self.body.setStyleSheet("""
            #settings_body QWidget { font-size: 12px; }
            #settings_body QLabel[section="true"] { font-size: 13px; font-weight: 600; }
            #settings_body QLabel[hint="true"] { font-size: 12px; }
            #settings_body QPushButton { padding: 5px 9px; }
        """)
        scroll.setWidget(self.body)
        self.setWidget(scroll)
        self.layout_box = W.QVBoxLayout(self.body)
        self.layout_box.setContentsMargins(14, 10, 14, 13)
        self.layout_box.setSpacing(6)
        self.save_button = push("Save…", self.save_style, "Save current lighting, background, projection and Ray quality. Include polymer colors or highlights if desired.")
        self.section("Lighting preset", self.save_button, first=True)
        self.presets = combo("preset", [], "Apply a lighting preset to the live scene. Hover over an entry for details.")
        self.presets.setAccessibleName("Lighting preset")
        self.presets.activated.connect(self.choose_style)
        self.layout_box.addWidget(self.presets)
        self.hint = self.note("")
        self.hint.setMinimumHeight(32)

        self.section("Appearance")
        form = self.form()
        for key in ("background", "projection", "material"):
            self.add_choice(form,key)
        self.palette_box = combo("palette", [("keep","Current colors")]+[(k,v[0]) for k,v in PALETTES.items()], HELP["palettes"])
        self.palette_box.model().item(0).setEnabled(False)
        for index,(_,help_text) in enumerate(PALETTES.values(),1):
            self.palette_box.setItemData(index,textwrap.fill(help_text,54),Qt.ToolTipRole)
        self.palette_box.activated.connect(self.choose_palette)
        self.row(form, "Polymer colors", self.palette_box)
        self.section("Lighting and edges")
        grid = W.QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.layout_box.addLayout(grid)
        for i,key in enumerate(("surface_depth","shadows","depth_cue","silhouettes")):
            check = self.controls[key] = tip(W.QCheckBox(TITLES[key]),HELP[key])
            check.setObjectName("settings_" + key)
            check.clicked.connect(partial(self.option,key))
            grid.addWidget(check,i//2,i%2)
        form = self.form()
        for key in ("outline_strength","outline_color"):
            self.add_choice(form,key)
        self.section("Highlights")
        self.focus = tip(W.QCheckBox("Transparent protein"),FOCUS_HELP)
        self.focus.setObjectName("settings_focus")
        self.focus.clicked.connect(self.toggle_focus)
        self.layout_box.addWidget(self.focus)
        form = self.form()
        self.targets = combo("target", TARGETS, "Show whole residues and ligands as opaque sticks. Choose Selection only for the PyMOL selection named sele. Reselect a choice to update after picking new residues.")
        self.targets.activated.connect(self.target_changed)
        self.row(form,"Highlight",self.targets)
        self.expression = tip(W.QLineEdit(), "Enter a PyMOL selection, then press Return to apply the new highlight.")
        self.expression.setObjectName("settings_expression")
        self.expression.setPlaceholderText("PyMOL selection · press Return")
        self.expression.setMaxLength(400)
        self.expression.returnPressed.connect(self.apply_target)
        self.expression.hide()
        self.layout_box.addWidget(self.expression)
        self.slider = W.QSlider(Qt.Horizontal)
        self.slider.setObjectName("settings_transparency_slider")
        self.percent = W.QSpinBox()
        self.percent.setObjectName("settings_transparency_percent")
        self.percent.setSuffix("%")
        self.percent.setKeyboardTracking(False)
        self.drag_timer = QtCore.QTimer(self)
        self.drag_timer.setSingleShot(True)
        self.drag_timer.setInterval(55)
        self.drag_timer.timeout.connect(self.flush_drag)
        self.slider.sliderPressed.connect(self.begin_drag)
        self.slider.sliderReleased.connect(self.end_drag)
        line = W.QHBoxLayout()
        line.addWidget(W.QLabel("Transparency"))
        for field in (self.slider,self.percent):
            field.setRange(0,100)
            field.setValue(70)
            field.setAccessibleName("Protein transparency in percent")
            tip(field, "0% is opaque. At 100% only the highlighted sticks and other visible objects remain. Ray shows final transparency.")
            field.valueChanged.connect(self.transparency)
            line.addWidget(field)
        self.layout_box.addLayout(line)
        self.section("Rendering")
        self.add_choice(self.form(),"quality")
        self.note("Use Ray for shadows and outlines. Rotate to return to the interactive view.")
        self.layout_box.addStretch(1)
        foot = W.QHBoxLayout()
        self.reset = push("Reset",lambda:self.run("graphics_reset"), HELP["reset"])
        self.ray = push("Ray preview",self.owner.render_preview, HELP["render_preview"])
        self.ray.setObjectName("settings_ray_preview")
        foot.addWidget(self.reset)
        foot.addWidget(self.ray,1)
        self.layout_box.addLayout(foot)
        self.error = self.note("")
        self.error.hide()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(850)
        self.timer.timeout.connect(self.poll)
        self.visibilityChanged.connect(self.visibility)
        self.owner.dock.agent.busy_changed.connect(self.busy)

    def sizeHint(self):
        return QtCore.QSize(302,730)

    def note(self, text):
        label = W.QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setProperty("hint",True)
        label.setWordWrap(True)
        label.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred)
        self.layout_box.addWidget(label)
        return label

    def section(self, text, extra=None, first=False):
        if not first:
            self.layout_box.addSpacing(6)
            rule = W.QFrame()
            rule.setFrameShape(W.QFrame.HLine)
            rule.setFrameShadow(W.QFrame.Sunken)
            self.layout_box.addWidget(rule)
        row = W.QHBoxLayout()
        label = W.QLabel(text)
        label.setProperty("section",True)
        row.addWidget(label,1)
        if extra:
            row.addWidget(extra)
        self.layout_box.addLayout(row)

    def form(self):
        form = W.QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(6)
        form.setVerticalSpacing(6)
        self.layout_box.addLayout(form)
        return form

    def row(self, form, title, widget):
        label = W.QLabel(title)
        label.setMinimumWidth(95)
        label.setBuddy(widget)
        label.setToolTip(widget.toolTip())
        widget.setAccessibleName(title)
        form.addRow(label,widget)

    def add_choice(self,form,key):
        entries = [("custom","Custom")] + [(v,"Transparent PNG" if v=="transparent" else v.capitalize()) for v in OPTION_VALUES[key]]
        box = self.controls[key] = combo(key,entries,HELP[key])
        box.model().item(0).setEnabled(False)
        box.activated.connect(lambda i:self.option(key,box.itemData(i)))
        self.row(form,TITLES[key],box)

    def visibility(self, visible):
        if visible:
            self.poll()
            self.timer.start()
        else:
            self.timer.stop()
            self.end_drag()

    def busy(self, active):
        self.body.setDisabled(active)
        self.end_drag()
        if not active and self.isVisible():
            self.poll()

    def poll(self):
        if (self.owner.dock.agent.active or self._syncing or self.slider.isSliderDown()
                or (self.percent.hasFocus() and self.percent.lineEdit().isModified()) or W.QApplication.activePopupWidget()):
            return
        try:
            self.owner.dock.sync_workspace()
            self.refresh()
        except Exception as exc:
            self.notice(str(exc))

    def notice(self, message):
        self.error.setText(message)
        self.error.setVisible(bool(message))

    def reload_presets(self, saved):
        if self._styles == saved:
            return
        self._styles = saved
        self.presets.clear()
        self.presets.addItem("Current lighting","")
        self.presets.model().item(0).setEnabled(False)
        for key,(label,description,_) in PRESETS.items():
            self.presets.addItem(label,key)
            self.presets.setItemData(self.presets.count()-1, textwrap.fill(description,54), Qt.ToolTipRole)
        if saved:
            self.presets.insertSeparator(self.presets.count())
            for name in sorted(saved,key=str.casefold):
                self.presets.addItem(name,"saved:"+name)
                self.presets.setItemData(self.presets.count()-1,"Apply your saved graphics preset.",Qt.ToolTipRole)

    def refresh(self, state=None):
        if self._syncing:
            return
        self._syncing = True
        try:
            if self._project != self.tools.project:
                self._project = self.tools.project
                self._focus_state = None
                self.expression.clear()
                self.targets.setCurrentIndex(0)
                self.expression.hide()
                self.slider.setValue(70)
                self.percent.setValue(70)
                self.notice("")
            state = state or self.tools.graphics.state()
            try:
                saved = self.tools.graphics_styles.all()
            except ValueError as exc:
                saved = {}
                self.notice(str(exc))
            self.reload_presets(saved)
            key = lighting_name(state)
            palette = palette_for(self.tools.cmd)
            focus = self.tools.focus
            if self.tools.active_style:
                style = saved.get(self.tools.active_style)
                if (not style or style["values"] != snapshot_settings(self.tools.cmd)
                        or style["palette"] not in ("keep",palette)
                        or style["focus"] and (not focus or style["focus"] !=
                            {"selection":focus.selection,"transparency":focus.transparency})):
                    self.tools.active_style = None
            select(self.presets,"saved:"+self.tools.active_style if self.tools.active_style else key or "")
            self.hint.setText("Your saved settings are active." if self.tools.active_style else
                              HINTS.get(key,"Choose a preset or adjust individual settings."))
            tip(self.presets, PRESETS[key][1] if key and not self.tools.active_style else HELP["button"])
            for name,control in self.controls.items():
                if isinstance(control,W.QCheckBox):
                    control.setChecked(state[name])
                else:
                    if name == "material":
                        defaults = dict(BASE, **PRESETS[key][2]) if key else {}
                        inherited = key and all(abs(self.tools.cmd.get_setting_float(k)-defaults[k])<1e-5 for k in ("specular","reflect","shininess"))
                        control.setItemText(0,"Preset finish" if inherited else "Custom")
                    select(control,state[name])
                    tip(control, HELP.get(name+"_"+state[name],HELP[name]))
            for name in ("outline_strength","outline_color"):
                self.controls[name].setEnabled(state["silhouettes"])
            select(self.palette_box,palette)
            self.focus.setChecked(bool(focus))
            self.slider.setEnabled(bool(focus))
            self.percent.setEnabled(bool(focus))
            if focus:
                if focus.selection != self._focus_state:
                    selection = focus.selection
                    is_custom = self.targets.findData(selection)<0
                    select(self.targets, "custom" if is_custom else selection)
                    self.expression.setVisible(is_custom)
                    self.expression.setText(selection if is_custom else "")
                value = round(focus.transparency*100)
                self.slider.setValue(value)
                self.percent.setValue(value)
            self._focus_state = focus.selection if focus else None
        finally:
            self._syncing = False

    def run(self, operation, **values):
        if self._syncing or self.owner.dock.agent.active:
            return
        self.notice("")
        return self.owner.apply({"operation":operation, **values}, inline=True)

    def option(self,key,value):
        self.run("graphics_options",options={key:value})

    def choose_palette(self,index):
        self.run("graphics_palette",palette=self.palette_box.itemData(index),selection="polymer")

    def choose_style(self,index):
        key = self.presets.itemData(index)
        if not key:
            return
        if key.startswith("saved:"):
            self.run("graphics_load",name=key[6:])
        else:
            self.run("graphics_preset",preset=key)

    def save_style(self):
        dialog = W.QDialog(self)
        dialog.setWindowTitle("Save graphics preset")
        layout = W.QVBoxLayout(dialog)
        name = W.QLineEdit()
        name.setPlaceholderText("Preset name")
        name.setMaxLength(48)
        layout.addWidget(name)
        layout.addWidget(W.QLabel("Save lighting, background, projection and Ray quality."))
        include_palette = W.QCheckBox("Include polymer palette")
        include_palette.setEnabled(self.palette_box.currentData() != "keep")
        include_focus = W.QCheckBox("Include highlights and transparency")
        include_focus.setEnabled(bool(self.tools.focus))
        for check in (include_palette,include_focus):
            layout.addWidget(check)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Save|W.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        buttons.button(W.QDialogButtonBox.Save).setEnabled(False)
        name.textChanged.connect(lambda text:buttons.button(W.QDialogButtonBox.Save).setEnabled(bool(text.strip())))
        layout.addWidget(buttons)
        if dialog.exec():
            title = name.text().strip()
            self.run("graphics_save",name=title,include_focus=include_focus.isChecked(),include_palette=include_palette.isChecked())
        dialog.deleteLater()

    def toggle_focus(self,enabled):
        if enabled:
            self.apply_target()
        else:
            self.run("graphics_unfocus")

    def target_changed(self,index):
        custom = self.targets.itemData(index) == "custom"
        self.expression.setVisible(custom)
        if custom:
            self.expression.setFocus()
            self.expression.selectAll()
        elif self.focus.isChecked():
            self.apply_target()

    def apply_target(self):
        expr = self.targets.currentData()
        if expr == "custom":
            expr = self.expression.text().strip()
            if not expr:
                self.notice("Enter a selection and press Return.")
                self.expression.setFocus()
                self.focus.setChecked(bool(self.tools.focus))
                return
        self._focus_state = None
        self.run("graphics_focus",selection=expr,transparency=self.slider.value()/100)

    def begin_drag(self):
        self._gesture = {"project":self.tools.project, "started":False}

    def end_drag(self):
        if self.drag_timer.isActive():
            self.drag_timer.stop()
            self.flush_drag()
        self._gesture = None

    def flush_drag(self):
        if self._gesture:
            self.set_transparency(self.slider.value())

    def transparency(self,value):
        if self._syncing or not self.focus.isChecked() or self.owner.dock.agent.active:
            return
        if self._gesture and self._gesture["started"]:
            # Coalesce fast mouse moves without delaying the final value.
            if not self.drag_timer.isActive():
                self.drag_timer.start()
            return
        self.set_transparency(value)

    def set_transparency(self,value):
        # One drag is one reversible action, not one .pse per slider tick.
        drag = self._gesture
        if drag and drag["project"] != self.tools.project:
            self._gesture = None
            self.refresh()
            return
        action = {"operation":"graphics_transparency","transparency":value/100}
        done = self.owner.apply(action,inline=True,grouped=bool(drag and drag["started"]))
        if drag:
            drag["started"] = bool(done)
