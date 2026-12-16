"""Live PyMOL graphics shared by the dock, menu and assistant."""
import json
import math

from pymol.Qt import QtGui
from .config import write_json
from .figures import checked_name
from .focus import checked_transparency
from .graphics import BASE, PALETTES, PRESETS

# Never load paths, molecular data or executable commands from a graphics preset.
SCALARS = (*BASE, "orthoscopic", "ray_orthoscopic", "antialias",
           "bg_rgb", "opaque_background", "ray_opaque_background")
COLOR_KEYS = {"bg_rgb", "ray_trace_color"}


def palette_for(cmd):
    """Only advertise a global palette if every polymer atom belongs to it."""
    # A PyMOL color wildcard resolves to a single index, not all matches.
    # Check every color actually in use before labeling mixed coloring.
    colors = set()
    # PyMOL builds and discards a temporary selection for "polymer", which
    # clears the last Ray image. "all" is persistent. Filter using the pinned
    # engine's cAtomFlag_polymer (layer2/AtomInfo.h) without changing the view.
    cmd.iterate("all", "add(color) if flags & polymer_flag else None",
                space={"add":colors.add, "polymer_flag":0x08000000})
    if colors:
        names = {index:name for name,index in cmd.get_color_indices(all=1) if index in colors}
        for key in PALETTES:
            prefix = "pymol_ai_" + ("gradient" if key == "residue_gradient" else key) + "_"
            if all(names.get(index,"").startswith(prefix) for index in colors):
                return key
    return "keep"


def lighting_name(state):
    """Lighting family, independent of manually overridden edges and shading."""
    for key, (_, _, overrides) in PRESETS.items():
        if all(abs(state[k] - overrides.get(k, BASE[k])) < 1e-5 for k in ("ambient", "direct")):
            if key in ("flat", "illustration"):
                return "illustration" if state["silhouettes"] else "flat"
            return key
    return None


def snapshot_settings(cmd):
    # Retain exact native values, including soft specularity or custom outlines
    # that cannot be represented by a discrete menu choice.
    values = {}
    for key in SCALARS:
        value = cmd.get_setting_tuple(key)[1][0]
        if key in COLOR_KEYS and value >= 0:
            r,g,b = (round(255*x) for x in cmd.get_color_tuple(value))
            value = 0x40000000 | (r << 16) | (g << 8) | b
        values[key] = value
    return values


def validate_style(data):
    from .tools import selection
    if not isinstance(data, dict) or set(data) != {"values","focus","palette"}:
        raise ValueError("Invalid graphics preset.")
    values = data["values"]
    if not isinstance(values, dict) or set(values) != set(SCALARS):
        raise ValueError("This preset has unrecognized graphics settings.")
    for key, value in values.items():
        if type(value) not in (int,float) or not math.isfinite(value):
            raise ValueError("Invalid value for " + key)
        if key in COLOR_KEYS:
            if type(value) is not int or not (0x40000000 <= value <= 0x40ffffff or -10 <= value < 0):
                raise ValueError("Invalid preset color.")
        elif abs(value) > 10000:
            raise ValueError("Out-of-range graphics setting.")
    if data["palette"] not in (*PALETTES, "keep"):
        raise ValueError("Invalid polymer palette.")
    focus = data["focus"]
    if focus is not None:
        if not isinstance(focus, dict) or set(focus) != {"selection","transparency"}:
            raise ValueError("Invalid highlight settings.")
        selection(focus["selection"])
        checked_transparency(focus["transparency"])
    return data


class GraphicsStyles:
    def __init__(self, directory):
        self.path = directory / "graphics-styles.json"

    def all(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {checked_name(key):validate_style(style) for key,style in data.items()}
        except FileNotFoundError:
            return {}
        except (AttributeError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Could not read your saved graphics presets.") from exc

    def get(self, name):
        style = self.all().get(checked_name(name))
        if not style:
            raise ValueError("Choose a saved graphics preset.")
        return style

    def save(self, name, cmd, focus, include_palette):
        name = checked_name(name)
        data = self.all()
        if name.casefold() in {n.casefold() for n in [*data, *(v[0] for v in PRESETS.values())]}:
            raise ValueError("That preset already exists. Choose another name.")
        if cmd.get_setting_text("bg_image_filename") or cmd.get_setting_boolean("bg_gradient"):
            raise ValueError("Choose a solid or transparent background before saving a preset.")
        data[name] = validate_style({
            "values":snapshot_settings(cmd),
            "focus":{"selection":focus.selection, "transparency":focus.transparency} if focus else None,
            "palette":palette_for(cmd) if include_palette else "keep"})
        write_json(self.path, data)
        return name

    def remove(self, name):
        data = self.all()
        if data.pop(checked_name(name), None) is None:
            raise ValueError("Choose a saved graphics preset.")
        write_json(self.path, data)


def apply_values(cmd, values):
    cmd.set("bg_image_filename", "")
    cmd.set("bg_gradient", 0)
    for key in SCALARS:
        cmd.set(key, values[key])


def ray_size(cmd):
    width,height = cmd.get_viewport()
    scale = min(1., 1800 / max(1, width, height))
    return max(1, round(width*scale)), max(1, round(height*scale))


def live_ray(cmd):
    """Render the live viewport. The model can inspect exactly this PNG in memory."""
    width,height = ray_size(cmd)
    cmd.ray(width, height, quiet=1)
    image = QtGui.QImage.fromData(cmd.png(None, prior=1, quiet=1))
    if image.isNull() or (image.width(), image.height()) != (width, height):
        raise ValueError("The current view could not be rendered.")
    return image
