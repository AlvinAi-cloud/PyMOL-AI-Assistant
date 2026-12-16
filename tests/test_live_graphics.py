"""Live graphics operations share one scene, checkpoint system and tool schema."""
import json
import tempfile
from pathlib import Path
import unittest

import pymol2
from pymol_ai_assistant import figures
from pymol_ai_assistant.graphics import OPTION_VALUES
from pymol_ai_assistant.live_graphics import snapshot_settings, palette_for
from pymol_ai_assistant.protocol import FUNCTION, decode
from pymol_ai_assistant.tools import MolecularTools, parse_reply


def action(operation, **args):
    return dict(operation="graphics_"+operation, **args)


class LiveGraphicsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = pymol2.PyMOL()
        self.engine.start()
        self.cmd = c = self.engine.cmd
        c.fab("AGSA","model_one")
        c.fragment("benzene","guest")
        c.hide("everything")
        c.show("cartoon","model_one")
        c.show("surface","model_one and resi 2")
        c.show("spheres","guest")
        c.set("cartoon_transparency",.22,"model_one")
        c.set("cartoon_transparency",.33,"model_one and resi 3")
        c.set("transparency",.35,"model_one and resi 1")
        c.set("stick_radius",.39,"guest and index 1+2")
        c.set("stick_transparency",.55,"guest and index 1+2")
        c.select("sele","model_one and resi 3 and name CA")
        self.tools = MolecularTools(c,Path(self.tmp.name))

    def tearDown(self):
        self.engine.stop()
        self.tmp.cleanup()

    def display(self):
        c = self.cmd
        rows = []
        c.iterate("all","rows.append((model,index,reps,s.cartoon_transparency,s.transparency,sorted(s)))",space={"rows":rows})
        return rows,c.get_bond("stick_radius","all","all"),c.get_bond("stick_transparency","all","all")

    def apply(self, operation, **kwargs):
        self.tools.apply([action(operation,**kwargs)])

    def test_toggle_preserves_unrelated_edits_and_atom_and_bond_overrides(self):
        c = self.cmd
        before = self.display()
        self.apply("focus",selection="auto",transparency=.4)
        self.assertEqual(self.tools.context()["graphics"]["focus"]["transparency"],.4)
        self.assertGreater(c.count_atoms("sele and rep sticks"),0)
        self.apply("transparency",transparency=.65)
        c.turn("y",16)
        c.color("red","model_one")
        self.apply("preset",preset="full")
        lighting = self.tools.graphics.state()
        camera = c.get_view()
        self.apply("unfocus")
        self.assertEqual(before,self.display())
        self.assertEqual(c.get_view(),camera)
        self.assertEqual(self.tools.graphics.state(),lighting)
        self.assertEqual(c.count_atoms("model_one and color red"),c.count_atoms("model_one"))
        self.assertEqual(c.get_names("selections",enabled_only=1),["sele"])
        self.assertIsNone(self.tools.context()["graphics"]["focus"])

    def test_changing_target_removes_stale_sticks_and_slider_keeps_selection(self):
        c = self.cmd
        before = self.display()
        self.apply("focus",selection="organic")
        self.apply("focus",selection="sele",transparency=.6)
        self.assertEqual(c.count_atoms("guest and rep sticks"),0)
        self.assertGreater(c.count_atoms("guest and rep spheres"),0)
        c.select("sele","model_one and resi 1")
        self.apply("transparency",transparency=0)
        self.assertEqual(c.count_atoms("sele and rep sticks"),0)
        self.assertGreater(c.count_atoms("model_one and resi 3 and rep sticks"),0)
        self.apply("unfocus")
        self.assertEqual(self.display(),before)

    def test_undo_reinstates_live_focus_without_changing_source_file(self):
        c = self.cmd
        path = Path(self.tmp.name)/"doc.pse"
        c.save(str(path))
        self.apply("focus",selection="auto",transparency=.6)
        self.apply("transparency",transparency=.9)
        self.assertTrue(self.tools.undo())
        self.assertEqual(self.tools.focus.transparency,.6)
        self.apply("unfocus")
        self.assertTrue(path.samefile(c.get("session_file")))
        self.assertGreater(c.count_atoms("guest and rep spheres"),0)
        self.assertTrue(self.tools.undo())
        self.assertIsNotNone(self.tools.focus)

    def test_saved_preset_round_trips_live_parameters_and_optional_intent(self):
        t,c = self.tools,self.cmd
        c.copy("other","model_one")
        self.apply("preset",preset="publication")
        self.apply("options",options={"background":"transparent","quality":"high","projection":"orthographic","shadows":True})
        self.apply("palette",palette="pastel_chains",selection="polymer")
        self.assertEqual(palette_for(c),"pastel_chains")
        self.apply("focus",selection="auto",transparency=.46)
        expected = snapshot_settings(c)
        checkpoint = t.last_checkpoint
        self.apply("save",name="My paper",include_focus=True,include_palette=True)
        self.assertEqual(t.last_checkpoint,checkpoint)
        self.assertEqual(t.context()["graphics"]["savedPresets"],["My paper"])
        self.apply("unfocus")
        self.apply("reset")
        c.color("green","model_one")
        self.assertEqual(palette_for(c),"keep")
        c.turn("y",10)
        orientation = c.get_view()[:17]
        self.apply("load",name="My paper")
        self.assertEqual(t.focus.transparency,.46)
        self.assertEqual(expected,snapshot_settings(c))
        self.assertEqual(orientation,c.get_view()[:17])
        self.assertEqual(palette_for(c),"pastel_chains")
        self.apply("remove",name="My paper")
        self.assertFalse(t.graphics_styles.all())

    def test_save_keeps_current_molecule_independent_by_default(self):
        c = self.cmd
        self.apply("focus",selection="sele")
        self.apply("save",name="Original")
        self.apply("unfocus")
        c.color("green","all")
        c.select("sele","none")
        self.apply("preset",preset="soft")
        self.apply("load",name="Original")
        self.assertIsNone(self.tools.focus)
        self.assertEqual(c.count_atoms("color green"),c.count_atoms("all"))
        with self.assertRaises(ValueError):
            self.apply("save",name="Original")

    def test_bad_focus_never_loses_an_active_view(self):
        self.apply("focus",selection="auto")
        before = self.display()
        for value in (-.1,1.01,False,"0.4",float("nan")):
            with self.assertRaises(ValueError):
                self.apply("focus",selection="organic",transparency=value)
        with self.assertRaises(ValueError):
            self.apply("focus",selection="none")
        self.assertEqual(before,self.display())
        self.assertEqual(self.tools.focus.transparency,.7)
        self.cmd.delete("all")
        self.cmd.fab("AA","other")
        self.assertIsNone(self.tools.context()["graphics"]["focus"])

    def test_native_and_portable_graphics_contracts(self):
        actions = {v["properties"]["operation"]["enum"][0]:v for v in FUNCTION["parameters"]["properties"]["actions"]["items"]["anyOf"]}
        for op in ("preset","options","palette","focus","unfocus","transparency","preview","reset","load","save","remove"):
            self.assertIn("graphics_"+op,actions)
        self.assertEqual(set(actions["graphics_options"]["properties"]["options"]["properties"]), set(OPTION_VALUES))
        request = dict(message="",actions=[action("focus",selection="organic",transparency=.61),
                                           action("options",options={"shadows":True,"depth_cue":None})])
        data = {"output":[dict(type="function_call",name="pymol_actions",call_id="t",arguments=json.dumps(request))]}
        decoded = decode(data,True)[1]
        self.tools.apply(decoded)
        self.assertEqual(self.tools.focus.transparency,.61)
        self.assertTrue(self.tools.graphics.state()["shadows"])
        portable = parse_reply(json.dumps(dict(actions=[action("focus",selection="sele")])))[1]
        self.tools.apply(portable)
        self.assertEqual(self.tools.focus.transparency,.7)

    def test_ray_survives_display_polling_and_assistant_feedback(self):
        self.cmd.viewport(320,280)
        self.tools.begin_turn()
        self.tools.apply([action("preset",preset="studio"),action("preview")],grouped=True)
        before = self.cmd.png(None,prior=1,quiet=1)
        self.assertEqual(self.tools.request_context()["graphics"]["lighting"], "studio")
        palette_for(self.cmd)
        self.tools.graphics.state()
        self.tools.sync_project()
        self.assertEqual(before,self.cmd.png(None,prior=1,quiet=1))
        self.cmd.set("ray_shadows",0)
        self.assertFalse(self.tools.request_context()["graphics"]["current"]["shadows"])

    def test_live_preview_in_memory_and_batch_follow_current_options(self):
        self.apply("preset",preset="studio")
        self.apply("options",options={"background":"black","projection":"perspective","quality":"standard"})
        c = self.cmd
        c.viewport(500,360)
        original = snapshot_settings(c)
        camera = c.get_view()
        cp = self.tools.last_checkpoint
        self.apply("preview")
        self.assertEqual(len(self.tools.images),1)
        self.assertTrue(self.tools.images[0].startswith("data:image/jpeg"))
        self.assertEqual(self.tools.last_checkpoint,cp)
        self.assertEqual(c.get_view(),camera)
        data = figures.snapshot(c,dict(preset="current", panels=["current","cartoon"],width=450,height=360))
        self.assertEqual(data[1]["options"],{})
        result = figures.render(data,Path(self.tmp.name))
        manifest = json.loads((result.folder/"figure.json").read_text())
        for info in manifest["panels"]:
            for key,expected in {"background":"black","projection":"perspective","quality":"standard","shadows":True}.items():
                self.assertEqual(info["graphics"][key],expected)
        self.assertEqual(original,snapshot_settings(c))
        self.assertEqual(c.get_view(),camera)
