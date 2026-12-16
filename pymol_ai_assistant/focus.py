"""Explicit translucent-protein focus view, independent of lighting and colors."""
import math
import re


FOCUS_HELP = (
    "Make enabled protein cartoons transparent (70% by default) and show enabled organic ligands plus "
    "any actively selected protein residues as opaque sticks. Existing protein surface patches remain "
    "visible with the same transparency. Ligand spheres and surfaces give way to sticks "
    "so the bonds remain visible. Keeps molecular colors, coordinates, "
    "camera, labels and lighting. Changes protein representations. Select internal "
    "protein residues first if you want to highlight them as well. Use Ray for the final "
    "transparent appearance. Try Soft lighting or turn off Silhouettes if dark outlines "
    "obscure small ligand details. Turn off Transparent protein in Graphics Settings to restore the previous representations."
)


def default_focus_selection(cmd):
    """Use enabled organic ligands and the active mouse selection."""
    selection = "organic"
    if "sele" in cmd.get_names("selections", enabled_only=1):
        selection += " or (%sele and polymer.protein)"
    return "enabled and (" + selection + ")"


def _enabled_scope(cmd):
    # The atom selector "enabled" ignores parent-group visibility. A %group
    # selection includes all its descendants, even for disabled groups.
    groups = set(cmd.get_names("group_objects"))
    disabled_groups = groups.difference(cmd.get_names("group_objects", enabled_only=1))
    if not disabled_groups:
        return "enabled"

    wildcard = cmd.get("wildcard")
    for name in disabled_groups:
        if not re.fullmatch(r"[A-Za-z0-9_.+^\-]+", name) or (wildcard and wildcard[0] in name):
            raise ValueError("Rename the disabled group with a plain name before applying the focus view.")
    group_selection = " or ".join("%" + name for name in sorted(disabled_groups))
    return f"(enabled and not ({group_selection}))"


def _focus_selections(cmd, selection):
    if not isinstance(selection, str) or not selection.strip():
        raise ValueError("Select a ligand or protein residue to highlight.")
    scope = _enabled_scope(cmd)
    protein = f"({scope} and polymer.protein)"
    if not cmd.count_atoms(protein):
        raise ValueError("Load and enable a protein before applying the translucent focus view.")
    highlights = f"({scope} and (organic or polymer.protein) and not solvent)"
    target = f"(byres (({selection.strip()}) and {highlights})) and {highlights}"
    try:
        count = cmd.count_atoms(target)
    except Exception:
        raise ValueError("Choose a valid ligand or protein-residue selection.") from None
    if not count:
        raise ValueError("Select an organic ligand or protein residue in an enabled object to highlight.")
    return protein, target


def focus_target(cmd, selection):
    """Validate without mutations and return the whole-residue highlight selection."""
    return _focus_selections(cmd, selection)[1]


def apply_focus(cmd, selection, transparency=.70):
    """Show a translucent protein scaffold with opaque whole-residue focus sticks."""
    checked_transparency(transparency)
    protein, target = _focus_selections(cmd, selection)
    protein_atoms = cmd.count_atoms(protein)
    highlighted_atoms = cmd.count_atoms(target)
    surface = protein + " and rep surface"
    surface_atoms = cmd.count_atoms(surface)
    temporary_surface = None
    try:
        # Capture an existing surface subset before hiding representations. A
        # temporary disabled selection avoids assuming anything about object names.
        if surface_atoms:
            temporary_surface = cmd.get_unused_name("_pymol_ai_focus_surface")
            cmd.select(temporary_surface, surface, enable=0, quiet=1)
        # Hide the geometry only. Existing labels survive focus.
        for rep in ("sticks", "spheres", "surface", "mesh", "dots", "lines",
                    "nonbonded", "nb_spheres", "ribbon", "cartoon", "ellipsoids"):
            cmd.hide(rep, protein)
        cmd.show("cartoon", protein)
        cmd.set("cartoon_transparency", float(transparency), protein)
        if temporary_surface:
            cmd.show("surface", temporary_surface)
            cmd.set("transparency", float(transparency), protein)
        ligand = f"({target}) and organic and not polymer"
        # Opaque ligand shells can cover the sticks that the focus view adds.
        for representation in ("spheres", "surface", "mesh", "dots"):
            cmd.hide(representation, ligand)
        cmd.show("sticks", target)
        cmd.set("stick_transparency", 0, target)
        cmd.set("stick_radius", .22, target)
    finally:
        if temporary_surface:
            cmd.delete(temporary_surface)
    return {
        "selection": selection,
        "proteinAtoms": protein_atoms,
        "highlightedAtoms": highlighted_atoms,
        "proteinTransparency": float(transparency),
        "retainedSurfaceAtoms": surface_atoms,
        "note": (
            "Enabled protein representations changed to a translucent cartoon, retaining "
            "any previously visible protein surface subset. Highlighted whole "
            "residues or organic ligand are opaque sticks. Molecular colors, "
            "coordinates, camera and lighting were retained. Other nonprotein "
            "atoms were left unchanged. Use Ray for the final transparent appearance."
        ),
    }


def checked_transparency(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("Protein transparency must be a number between 0 and 1.")
    return float(value)


def resolve_highlights(cmd, selection):
    return default_focus_selection(cmd) if selection == "auto" else selection


class LiveFocus:
    """Reversible display edits. Never restore a whole session to turn focus off.

    Atom representation bits and overrides are local to this molecule/project.
    The previous copy remains immutable so a checkpoint can restore the control.
    """
    def __init__(self, cmd, selection, transparency):
        from pymol import setting
        self.selection = selection
        self.transparency = checked_transparency(transparency)
        expression = resolve_highlights(cmd, selection)
        protein, target = _focus_selections(cmd, expression)
        self.indices = {}
        for model, index in cmd.index(target):
            self.indices.setdefault(model, []).append(index)
        self.bonds = {}
        for key in ("stick_radius", "stick_transparency"):
            for model, bonds in cmd.get_bond(key, target, target):
                self.bonds[key, model] = [(a,b,value) for a,b,value in bonds if value is not None]
        keys = [setting._get_index(name) for name in ("cartoon_transparency", "transparency")]
        atoms = {}
        def remember(model, index, reps, s):
            overrides = set(s)
            atoms[model, index] = (reps, {key: s[key] if key in overrides else None for key in keys})
        scope = f"({protein}) or ({target})"
        cmd.iterate(scope, "remember(model,index,reps,s)", space={"remember":remember})
        self.result = apply_focus(cmd, expression, self.transparency)
        self.protein = set(cmd.index(protein))
        self.has_surface = bool(self.result["retainedSurfaceAtoms"])
        self.changes = {}
        def compare(model, index, reps, s):
            old, values = atoms[model, index]
            overrides = set(s)
            # Include overrides equal to the initial value. A later slider drag
            # can still change them and turning focus off must restore them.
            changed = {key:value for key,value in values.items()
                       if (s[key] if key in overrides else None) != value
                       or ((model,index) in self.protein and (key == keys[0] or self.has_surface))}
            self.changes[model, index] = (old ^ reps, old, changed)
        cmd.iterate(scope, "compare(model,index,reps,s)", space={"compare":compare})

    def adjust(self, cmd, value):
        from copy import copy
        updated = copy(self)
        updated.transparency = checked_transparency(value)
        # Keep the original highlighted atoms even if the user has since picked
        # a different residue, rotated, relabeled or changed the lighting.
        def update(model, index, s):
            if (model, index) in self.protein:
                s.cartoon_transparency = updated.transparency
                if self.has_surface:
                    s.transparency = updated.transparency
        cmd.alter("polymer.protein", "update(model,index,s)", space={"update":update})
        cmd.rebuild("polymer.protein", "cartoon")
        if self.has_surface:
            cmd.rebuild("polymer.protein", "surface")
        updated.result = dict(self.result, proteinTransparency=updated.transparency)
        return updated

    def restore(self, cmd):
        def restore_atom(model, index, reps, s):
            record = self.changes.get((model,index))
            if record is None:
                return reps
            mask, old, values = record
            for key,value in values.items():
                s[key] = value
            return (reps & ~mask) | (old & mask)
        cmd.alter("all", "reps=restore_atom(model,index,reps,s)", space={"restore_atom":restore_atom})
        # PyMOL stores stick radius and transparency on bonds. Reset the target
        # bonds together, then reinstate any pre-existing per-bond overrides.
        group = cmd.get_unused_name("_pma_highlights")
        single = cmd.get_unused_name("_pma_highlight_bond")
        try:
            for (key,model), bonds in self.bonds.items():
                if not self.indices.get(model):
                    continue
                cmd.select_list(group, model, self.indices[model], mode="index")
                cmd.unset_bond(key, group, group, quiet=1)
                for a,b,value in bonds:
                    cmd.select_list(single, model, [a,b], mode="index")
                    cmd.set_bond(key, value, single, single, quiet=1)
        finally:
            for name in (single,group):
                if name in cmd.get_names("selections"):
                    cmd.delete(name)
        cmd.rebuild()

    def state(self):
        return {"selection": self.selection, "transparency": self.transparency,
                "highlightedAtoms": self.result["highlightedAtoms"]}
