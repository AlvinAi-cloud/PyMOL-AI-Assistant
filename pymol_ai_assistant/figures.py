"""Publication figures. Render copies of the loaded scene, never the working document."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

from pymol.Qt import QtCore, QtGui

from . import __version__
from .commands import CommandCancelled
from .config import write_json
from .focus import apply_focus, default_focus_selection, _enabled_scope
from .graphics import GraphicsControls, PRESETS, PALETTES

PANELS = {"cartoon": "Cartoon", "surface": "Surface", "focus": "Ligand / residue focus", "current": "Current view"}
DEFAULT = dict(panels=["cartoon", "surface", "focus"], preset="current", palette="keep",
               highlights="auto", labels=True, transparency=.70, width=1800, height=1200,
               options={})
STYLE_NAME = re.compile(r"[\w .()+-]{1,48}\Z", re.UNICODE)
GEOMETRY = ("sticks", "lines", "spheres", "mesh", "dots", "ribbon", "surface",
            "nonbonded", "nb_spheres", "ellipsoids", "cartoon")


def checked_name(value):
    if not isinstance(value, str) or not STYLE_NAME.fullmatch(value) or not value.strip(" ."):
        raise ValueError("Use a preset name with 1–48 letters, numbers, spaces or simple punctuation.")
    return value.strip()


def settings(spec):
    from .tools import selection
    if not isinstance(spec, dict) or spec.keys() - DEFAULT.keys():
        raise ValueError("Use the figure fields listed in scene.figures.")
    plan = {**DEFAULT, **spec}
    panels = plan["panels"]
    if (not isinstance(panels, list) or not 1 <= len(panels) <= 4
            or any(not isinstance(p, str) or p not in PANELS for p in panels)
            or len(set(panels)) != len(panels)):
        raise ValueError("Choose one to four distinct panels from cartoon, surface, focus and current.")
    if plan["preset"] not in (*PRESETS, "current") or plan["palette"] not in (*PALETTES, "keep"):
        raise ValueError("Choose an available lighting preset and polymer palette.")
    if type(plan["labels"]) is not bool:
        raise ValueError("Set labels to true or false.")
    if type(plan["transparency"]) not in (float, int) or not 0 <= plan["transparency"] <= 1:
        raise ValueError("Focus transparency must be between 0 and 1.")
    plan["highlights"] = selection(plan["highlights"])
    if any(type(plan[k]) is not int or not 256 <= plan[k] <= 4800 for k in ("width", "height")):
        raise ValueError("Choose 256–4800 pixels for each dimension.")
    if plan["width"] * plan["height"] > 12_000_000:
        raise ValueError("Use up to 12 megapixels per panel.")
    if "options" in spec and spec["options"] != {}:
        GraphicsControls.validate_options(spec["options"])
    # A batch using the live view inherits its true projection, background and
    # quality unless an override was explicitly requested.
    plan["options"] = dict(plan["options"])
    return plan


def camera_values(view):
    if not isinstance(view, (list, tuple)) or len(view) != 18 or any(
            type(n) not in (int, float) or not math.isfinite(n) or abs(n) > 1e8 for n in view):
        raise ValueError("Invalid PyMOL camera in this recipe.")
    return list(view)


def read_recipe(path):
    path = Path(path)
    if path.stat().st_size > 100_000:
        raise ValueError("This recipe is too large.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != "pymol-ai-figure-1":
        raise ValueError("Choose a figure.json exported by PyMOL AI-Assistant.")
    return settings(data.get("settings")), camera_values(data.get("camera")), state_number(data.get("state"))


def state_number(value):
    if type(value) is not int or value < 1:
        raise ValueError("The saved molecular state is invalid.")
    return value


def set_framing(cmd, view, state):
    view, state = camera_values(view), state_number(state)
    if cmd.get_state() != state:
        if state > max(1, cmd.count_states("all")):
            raise ValueError("This structure lacks the saved state. Open the original session or uncheck Use saved camera and state.")
        cmd.set("state", state, quiet=1)
    if cmd.get_state() != state:
        raise ValueError("Could not set the requested molecular state.")
    cmd.set_view(view, animate=0)


class PanelLog:
    """Keep a non-executable record of display commands for the exported recipe."""
    def __init__(self, cmd):
        self.cmd = cmd
        self.commands = []

    def __getattr__(self, name):
        method = getattr(self.cmd, name)
        if name not in ("set", "show", "hide", "bg_color"):
            return method
        def record(*args, **kwargs):
            value = method(*args, **kwargs)
            self.commands.append([name, *args])
            return value
        return record


class Styles:
    """Local named, portable styles without embedded camera, molecules or commands."""
    def __init__(self, directory):
        self.path = Path(directory) / "figure-styles.json"

    def all(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            return {checked_name(key): settings(value) for key, value in saved.items()}
        except FileNotFoundError:
            return {}
        except (AttributeError, ValueError, TypeError) as error:
            raise ValueError("The saved figure presets could not be read.") from error

    def get(self, name):
        plan = self.all().get(checked_name(name))
        if plan is None:
            raise ValueError("That custom preset is no longer available.")
        return plan

    def save(self, name, spec):
        name, plan = checked_name(name), settings(spec)
        values = self.all()
        if name in values:
            raise ValueError("Choose a different name or remove the existing preset first.")
        values[name] = plan
        write_json(self.path, values)
        return name

    def remove(self, name):
        values = self.all()
        values.pop(checked_name(name), None)
        write_json(self.path, values)


def panel_selection(cmd, plan):
    return default_focus_selection(cmd) if plan["highlights"] == "auto" else plan["highlights"]


def apply_panel(cmd, plan, panel):
    """Apply a validated style to an isolated scene or explicitly to the current view."""
    graphics = GraphicsControls(cmd)
    scope = _enabled_scope(cmd)
    polymer = f"({scope}) and polymer"
    ligand = f"({scope}) and organic and not solvent"
    if panel in ("cartoon", "surface") and not cmd.count_atoms(polymer):
        raise ValueError("This panel needs an enabled polymer. Use Current view for other objects.")
    if plan["preset"] != "current":
        graphics.apply_preset(plan["preset"])
    if plan["options"]:
        graphics.set_options(plan["options"])
    if plan["palette"] != "keep":
        graphics.apply_palette(plan["palette"], polymer)
        if isinstance(cmd, PanelLog):
            cmd.commands.append(["graphics_palette", plan["palette"], polymer])
    if panel == "focus":
        whole = panel_selection(cmd, plan)
        # A matching focus panel replaces the protein surface with a cartoon.
        cmd.hide("surface", f"({scope}) and polymer.protein")
        apply_focus(cmd, whole, plan["transparency"])
    elif panel in ("cartoon", "surface"):
        for rep in GEOMETRY:
            cmd.hide(rep, f"({polymer}) or ({ligand})")
        cmd.show(panel, polymer)
        cmd.set("cartoon_transparency" if panel == "cartoon" else "transparency", 0, polymer)
        if cmd.count_atoms(ligand):
            cmd.show("sticks", ligand)
            cmd.set("stick_transparency", 0, ligand)
            cmd.set("stick_radius", .22, ligand)
    if not plan["labels"]:
        cmd.hide("labels", scope)
    return graphics.state()


def snapshot(cmd, spec, view=None, state=None):
    from .focus import focus_target
    plan = settings(spec)
    if not cmd.get_names("objects", enabled_only=1):
        raise ValueError("Open a structure or load Example before rendering.")
    if "focus" in plan["panels"]:
        try:
            focus_target(cmd, panel_selection(cmd, plan))
        except ValueError as error:
            raise ValueError("Focus needs an enabled protein and a ligand or selected residue. "
                             "Select a residue, specify Highlights or deselect Focus.") from error
    # Capture on the GUI thread. Workers only receive the independent snapshot.
    return (cmd.get_session(compress=0, cache=0), plan,
            camera_values(cmd.get_view() if view is None else view),
            state_number(cmd.get_state() if state is None else state))


@dataclass
class FigureResult:
    plan: dict
    camera: list
    state: int
    images: dict
    warnings: list
    folder: object
    dimensions: tuple

    def summary(self):
        return {"panels": list(self.images), "settings": self.plan, "warnings": self.warnings,
                "width": self.dimensions[0], "height": self.dimensions[1],
                "folder": str(self.folder) if self.folder else None, "renderer": "PyMOL Ray",
                "exported": bool(self.folder), "cameraLocked": True, "state":self.state}


def preview_image(image, background):
    """Flatten only the thumbnail, preserving the full RGBA export."""
    size = image.size().scaled(820, 660, QtCore.Qt.KeepAspectRatio)
    if image.width() > size.width():
        image = image.scaled(size, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
    thumb = QtGui.QImage(image.size(), QtGui.QImage.Format_RGB32)
    thumb.fill(QtGui.QColor("black" if background == "black" else "white"))
    painter = QtGui.QPainter(thumb)
    painter.drawImage(0, 0, image)
    painter.end()
    return thumb


def check_pixels(image, panel):
    import numpy as np
    rgba = image.convertToFormat(QtGui.QImage.Format_RGBA8888)
    ptr = rgba.constBits()
    ptr.setsize(rgba.byteCount())
    data = np.frombuffer(ptr, dtype=np.uint8).reshape(image.height(), image.width(), 4)
    if np.all(data[:, :, 3] == 0) or np.all(data == data[0, 0]):
        raise ValueError(f"The {panel} panel is empty. Check the view and visible objects.")
    if data[0,0,3] == 0:
        occupied = data[:, :, 3] > 24
    else:
        occupied = np.max(np.abs(data[:,:,:3].astype('int16') - data[0,0,:3]), axis=2) > 15
    warnings = []
    if occupied[[0,-1],:].any() or occupied[:,[0,-1]].any():
        warnings.append(PANELS[panel] + " reaches the image edge. Zoom out if needed.")
    if occupied.mean() < .018:
        warnings.append(PANELS[panel] + " occupies little of the image. Check the framing.")
    return warnings


def render(data, destination=None, include_session=False, cancelled=None, progress=None):
    """Render into a temporary folder. Publish only a complete set of files."""
    import pymol2
    session, plan, view, state = data
    export = destination is not None
    if export:
        destination = Path(destination).expanduser().resolve()
        destination.mkdir(parents=True, exist_ok=True)
    width, height = plan["width"], plan["height"]
    if not export:
        scale = min(1, 720 / max(width, height))
        width, height = max(1, round(width * scale)), max(1, round(height * scale))
    images, warnings, files = {}, [], []
    final = None
    def check_cancel():
        if cancelled is not None and cancelled.is_set():
            raise CommandCancelled("Rendering stopped. No partial set was exported.")
    with tempfile.TemporaryDirectory(dir=destination if export else None, prefix=".pymol-figures-") as temp:
        work = Path(temp)
        check_cancel()
        with pymol2.PyMOL() as engine:
            c = engine.cmd
            for index, panel in enumerate(plan["panels"], 1):
                check_cancel()
                if progress:
                    progress(f"Ray · {index}/{len(plan['panels'])} · {PANELS[panel]}")
                c.set_session(session, steal=0)
                set_framing(c, view, state)
                c.set("max_threads", 4)
                if index == 1 and export and include_session:
                    c.save(str(work / "source.pse"))
                log = PanelLog(c)
                applied = apply_panel(log, plan, panel)
                if not export:
                    c.set("antialias", 1)
                if any(abs(x-y) > 1e-4 for x,y in zip(c.get_view()[:17], view[:17])):
                    raise ValueError("Could not preserve the camera for " + PANELS[panel])
                target = work / f"{index:02d}-{panel}.png"
                c.png(str(target), width, height, dpi=300, ray=1, quiet=1)
                check_cancel()
                image = QtGui.QImage(str(target))
                if image.isNull() or (image.width(), image.height()) != (width, height):
                    raise ValueError("PyMOL did not produce the requested PNG dimensions.")
                warnings.extend(check_pixels(image, panel))
                images[panel] = preview_image(image, applied["background"])
                if not export:
                    images[panel] = image
                files.append({"panel": panel, "file": target.name, "graphics": applied,
                              "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
                if export:
                    write_json(work / (target.stem + ".commands.json"), log.commands)
                    files[-1]["displayCommands"] = target.stem + ".commands.json"
        if export:
            manifest = {"format":"pymol-ai-figure-1", "version":__version__, "settings":plan,
                        "camera":view, "state":state, "panels":files, "dpi":300,
                        "warnings":warnings, "sourceSession":"source.pse" if include_session else None}
            write_json(work/"figure.json", manifest)
            check_cancel()
            name = "PyMOL " + datetime.now().strftime("%Y-%m-%d %H.%M.%S")
            final = destination / name
            for count in range(1, 10000):
                try:
                    final.mkdir(mode=0o700)
                    break
                except FileExistsError:
                    final = destination / f"{name} ({count})"
            else:
                raise ValueError("Choose another folder for this export.")
            try:
                for file in work.iterdir():
                    file.rename(final / file.name)
            except Exception:
                shutil.rmtree(final, ignore_errors=True)
                raise
    return FigureResult(plan, view, state, images, warnings, final, (width,height))
