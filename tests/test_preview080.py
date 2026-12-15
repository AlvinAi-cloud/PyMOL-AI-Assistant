"""Offline tests for project boundaries, agent protocol and reproducible figures."""
import json
from pathlib import Path
import tempfile
import unittest

import pymol2
from pymol.Qt import QtCore, QtGui

from pymol_ai_assistant.agent import AssistantAgent, execution_text
from pymol_ai_assistant.figures import render, snapshot, settings, read_recipe
from pymol_ai_assistant.projects import Conversations
from pymol_ai_assistant.protocol import FUNCTION, decode, paired_history, probe
from pymol_ai_assistant.tools import MolecularTools, parse_reply


def action(op, **kwargs):
    return {"operation":op, **kwargs}


def native_response(actions):
    return {"status":"completed", "output":[
        {"type":"reasoning","encrypted_content":"test-only"},
        {"type":"function_call","name":"pymol_actions","call_id":"batch1",
         "arguments":json.dumps({"message":"Working", "actions":actions})}]}


class AgentStub:
    def __init__(self,respond):
        self.sent = []
        self.respond = respond

    def request(self, action, callback, **opts):
        self.sent.append(opts)
        result,err = self.respond(len(self.sent),opts)
        callback(result,err)


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.engine = pymol2.PyMOL()
        self.engine.start()
        self.c = self.engine.cmd
        self.c.fab("AGAS","sample")
        self.c.fragment("benzene","guest")
        self.c.orient("all")
        self.tools=MolecularTools(self.c,self.root)

    def tearDown(self):
        self.engine.stop()
        self.temp.cleanup()

    def test_undo_is_scoped_and_backs_up_manual_changes(self):
        self.tools.apply([action('color',selection='all',color='teal')])
        old=self.tools.last_checkpoint
        self.assertEqual(self.c.get("session_file"),"")
        self.c.delete("all")
        self.c.fab("GTGT","new_scene")
        new=MolecularTools(self.c,self.root)
        self.assertFalse(new.undo())
        self.assertFalse(self.tools.context()['commandLine']['canRestoreCheckpoint'])
        self.assertFalse(self.tools.undo())
        self.assertTrue(self.c.count_atoms("new_scene"))
        new.restore_file(old,previous_project=True)
        self.assertIn("sample", self.c.get_names("objects"))
        backup=next((self.root/"recovery").glob("*.pse"))
        new.restore_file(backup,previous_project=True)
        self.assertIn("new_scene",self.c.get_names("objects"))

    def test_reload_other_structure_same_name_and_protect_doc(self):
        doc=self.root/"original.pse"
        self.c.save(str(doc))
        self.tools.apply([action("graphics_preset",preset="studio")])
        # PyMOL uses forward slashes on Windows. Verify the active file itself.
        self.assertTrue(doc.samefile(self.c.get("session_file")))
        self.c.delete("sample")
        self.c.fab("GTGT","sample")
        self.assertFalse(self.tools.undo())

    def test_iterate_and_ray_preserve_undo(self):
        self.tools.apply([action('graphics_preset',preset='studio')])
        check = self.tools.last_checkpoint
        self.tools.apply([action('command',command='iterate sample and name CA, print(name)')])
        self.assertEqual(self.tools.last_checkpoint,check)
        self.tools.apply([action('command',command='ray 280, 200')])
        self.assertEqual(self.tools.last_checkpoint,check)
        self.assertTrue(self.tools.undo())

    def test_visibility_focus_and_stale_selection(self):
        self.c.copy("other","sample")
        self.c.group("folder","other")
        self.c.disable("folder")
        self.c.label("sample and name CA and resi 2",'"Test"')
        self.c.select("sele","sample and name CA",enable=0)
        self.tools.apply([action("graphics_focus",selection="sample and resi 2")])
        scene=self.tools.context()
        objects={o["name"]:o for o in scene["objects"]}
        self.assertFalse(objects["other"]["enabled"])
        self.assertTrue(objects["sample"]["enabled"])
        self.assertEqual(objects["sample"]["representations"]["labels"],1)
        self.assertEqual(scene["selectedAtoms"],0)
        self.assertEqual(len(scene["camera"]),18)
        self.assertNotIn("sele",scene["activeSelections"])

    def test_mixed_actions_return_every_measurement(self):
        self.c.copy("other","sample")
        self.tools.apply([action("graphics_preset",preset="soft"),
            action("distance",selection1="sample and name N and resi 2",selection2="sample and name CA and resi 2",name="test_dist"),
            action("align",mobile="other",target="sample"),action("zoom",selection="sample")])
        rows=self.tools.last_execution["results"]
        self.assertEqual(len(rows),4)
        self.assertAlmostEqual(rows[1]["result"]["distance"],self.c.get_distance("sample and name N and resi 2","sample and name CA and resi 2"))
        self.assertAlmostEqual(rows[2]["result"]["rmsd"],0,places=3)
        self.assertEqual(rows[2]["result"]["unit"],"Å")
        text=execution_text(self.tools.last_execution)
        self.assertIn("Distance  %.3f Å"%rows[1]["result"]["distance"],text)
        self.assertIn("Alignment RMSD  0.000 Å",text)

    def test_raw_tools_not_persisted_or_replayed_between_providers(self):
        memory=Conversations(self.root)
        a,b={"provider":"compatible","endpoint":"a"},{"provider":"compatible","endpoint":"b"}
        memory.switch(self.tools.project,a)
        self.tools.apply([action("get_sequence",selection="sample")])
        fasta=self.tools.last_execution['results'][0]['result']['fasta']
        memory.save([{"role":"You","text":"Read it."},{"role":"Local tools","text":fasta}])
        self.assertNotIn("AGAS",(self.root/"last-operation.json").read_text())
        self.assertNotIn("AGAS",memory.path.read_text())
        path=memory.path
        memory.switch(self.tools.project,b)
        self.assertFalse(memory.path.exists())
        memory.switch(self.tools.project,a)
        self.assertEqual(memory.path,path)
        memory.select()
        self.assertFalse(memory.path.exists())
        self.assertEqual(len(memory.entries()),1)
        memory.switch("another",a)
        self.assertFalse(memory.entries())

    def run_turn(self,respond,**opts):
        commands=AgentStub(respond)
        history=[{"role":"You","text":"Keep this camera."},{"role":"Local tools","text":"Previous private trace"}]
        agent=AssistantAgent(commands,self.tools,lambda:history)
        loop=QtCore.QEventLoop()
        agent.message.connect(lambda role,text:history.append(dict(role=role,text=text)))
        agent.finished.connect(loop.quit)
        agent.start("test",**opts)
        if agent.active:
            QtCore.QTimer.singleShot(8000,loop.quit)
            loop.exec()
        self.assertFalse(agent.active)
        return commands.sent,history

    def test_request_pinned_and_last_step_cannot_change_scene(self):
        def respond(n,opts):
            return {"output_text":json.dumps({"message":"working", "actions":[action("command",command="count_atoms all" if n<8 else "delete all")]})},None
        sent,_=self.run_turn(respond)
        self.assertEqual(len(sent),8)
        for step in sent:
            self.assertEqual(json.loads(step["prompt"])["currentRequest"],"Keep this camera.")
            self.assertNotIn("Previous private trace",step["prompt"])
        self.assertTrue(json.loads(sent[-1]["prompt"])["finalStep"])
        self.assertGreater(self.c.count_atoms("all"),0)

    def test_native_replay_and_multiple_inspections(self):
        self.tools.capture=lambda name:(name,{"target":name})
        def respond(n,opts):
            if n==1:
                return native_response([action("inspect_view",target="viewport"),action("inspect_view",target="window")]),None
            return {"output_text":"Finished."},None
        sent,_=self.run_turn(respond,provider="openai",reference="ref")
        self.assertEqual(sent[1]["images"],["ref","viewport","window"])
        self.assertEqual(len(json.loads(sent[1]["prompt"])["imageOrder"]),3)
        records=sent[1]["native"]["history"]
        self.assertEqual(records[1]["encrypted_content"],"test-only")
        self.assertEqual(records[-1]["call_id"],"batch1")
        self.assertEqual(records[-1]["type"],"function_call_output")

    def test_native_rejection_only_retries_request(self):
        def respond(n,opts):
            if n==1:
                return None,"Native actions rejected. Try portable actions."
            return {"output_text":"Done."},None
        sent,_=self.run_turn(respond,provider="openai")
        self.assertEqual(len(sent),2)
        self.assertIn("native",sent[0])
        self.assertNotIn("native",sent[1])
        self.assertEqual(sent[0]["prompt"],sent[1]["prompt"])

    def test_reject_foreign_call_and_incomplete_json(self):
        call=native_response([action("zoom",selection="sample")])
        call["output"][1]["name"]="foreign"
        with self.assertRaises(ValueError):
            decode(call,True)
        with self.assertRaises(ValueError):
            parse_reply('{"message": "Done", "actions":[')
        self.assertTrue(FUNCTION["strict"])

    def test_capability_probe_uses_no_molecular_data(self):
        result=[]
        def respond(n,opts):
            if n==1:
                return {"output_text":"OK"},None
            if n==2:
                return native_response([action("command",command="count_atoms all")]),None
            import base64
            image=QtGui.QImage.fromData(base64.b64decode(opts["images"][0].split(",")[1]))
            rgb=image.pixelColor(3,3).getRgb()[:3]
            return {"output_text":["red","green","blue"][rgb.index(max(rgb))]},None
        bridge=AgentStub(respond)
        probe(bridge,"fake","openai",lambda status:None,lambda caps,err:result.append(caps))
        self.assertEqual(result,[{"text":True,"vision":True,"native":True}])
        self.assertTrue(all("sample" not in row["prompt"] for row in bridge.sent))

    def test_figure_plan_rejects_unknown_keys_and_oversize(self):
        for bad in [{"panels":[]},{"preset":"random"},{"width":4800,"height":4800},
                    {"highlights":"all; hide all"},{"transparency":float("nan")},{"folder":"/tmp"},
                    {"labels":"true"},{"options":{"unknown":False}}]:
            with self.assertRaises(ValueError):
                settings(bad)

    def test_recipe_state_and_camera_replay(self):
        self.c.create("sample", "sample", 1, 2)
        self.c.translate([2,0,0], "sample", state=2, camera=0)
        self.c.frame(2)
        self.assertEqual(self.c.get_state(),2)
        plan={"panels":["surface","cartoon"],"width":400,"height":280,
              "options":{"quality":"standard"}}
        result=render(snapshot(self.c,plan),self.root,True)
        spec,camera,state=read_recipe(result.folder/"figure.json")
        self.assertEqual(state,2)
        self.c.frame(1)
        self.c.turn('y',8)
        repeat=render(snapshot(self.c,spec,camera,state),self.root)
        self.assertEqual(list(repeat.images),["surface","cartoon"])
        self.assertEqual(repeat.state,2)
        self.assertEqual(result.images["cartoon"],repeat.images["cartoon"])
        self.assertEqual(self.c.get_state(),1)
        self.tools.apply([action("figure_apply",settings=plan,panel="cartoon")],framing=(camera,state))
        self.assertEqual(self.c.get_state(),2)
        self.assertTrue(self.tools.undo())
        self.assertEqual(self.c.get_state(),1)

    def test_cancel_set_does_not_publish_partial_panels(self):
        from threading import Event
        from pymol_ai_assistant.commands import CommandCancelled
        stop=Event()
        data=snapshot(self.c,{"width":320,"height":280})
        def cancel_on_second(progress):
            if "2/3" in progress:
                stop.set()
        with self.assertRaises(CommandCancelled):
            render(data,self.root,True,stop,cancel_on_second)
        self.assertFalse(list(self.root.glob("PyMOL *")))
        self.assertFalse(list(self.root.glob(".pymol-figures*")))

    def test_scene_replacement_while_waiting_stops_turn(self):
        def respond(n,opts):
            self.c.delete("all")
            self.c.fab("GGGG","other")
            return native_response([action("command",command="delete all")]),None
        sent,history=self.run_turn(respond,provider="openai")
        self.assertEqual(len(sent),1)
        self.assertIn("project changed",history[-1]["text"])
        self.assertTrue(self.c.count_atoms("other"))

    def test_strict_tool_with_empty_figure_overrides(self):
        v=native_response([action("figure_preview",settings={"options":{"shadows":None},
                                                             "preset":None})])
        _,actions,_=decode(v,True)
        self.assertEqual(self.tools.validate(actions)[0]["settings"],settings({}))

    def test_failed_image_request_retries_in_text_only(self):
        self.tools.capture=lambda name:(name,{"target":name})
        def respond(n,opts):
            if n == 1:
                return native_response([action("inspect_view",target="viewport")]),None
            if n == 2:
                return None,"Image input rejected by this model."
            return {"output_text":"No screenshot was delivered."},None
        sent,_=self.run_turn(respond,provider="openai")
        self.assertEqual(sent[1]["images"],["viewport"])
        self.assertEqual(sent[2]["images"],[])
        self.assertFalse(json.loads(sent[2]["prompt"])["scene"]["inspection"]["imagesAvailable"])

    def test_styles_and_preview_use_a_separate_engine(self):
        plan={"panels":["cartoon","surface","focus"],"width":400,"height":280,
              "palette":"pastel_chains","options":{"background":"transparent","quality":"standard"}}
        self.tools.apply([action("figure_save_style",name="Example",settings=plan)])
        self.assertEqual(self.tools.styles.get("Example"),settings(plan))
        with self.assertRaises(ValueError):
            self.tools.styles.save("Example",plan)
        original=self.c.get_session()
        self.tools.apply([action("figure_preview",settings=plan)])
        self.assertIsNone(self.tools.last_checkpoint)
        self.assertEqual(len(self.tools.images),3)
        self.assertTrue(all(img.hasAlphaChannel() for img in self.tools.last_figure.images.values()))
        for key in ["view","names"]:
            self.assertEqual(original[key],self.c.get_session()[key])
        self.tools.apply([action("figure_apply_style",name="Example",panel="surface")])
        self.assertTrue(self.c.count_atoms("rep surface"))
        self.assertTrue(self.tools.undo())
        self.assertEqual(original["names"],self.c.get_session()["names"])

    def test_export_replay_no_overwrite_and_size(self):
        plan={"panels":["cartoon"],"width":400,"height":280,"options":{"quality":"standard"}}
        data=snapshot(self.c,plan)
        first=render(data,self.root,True)
        self.assertTrue((first.folder/"source.pse").is_file())
        spec,camera,state=read_recipe(first.folder/"figure.json")
        self.assertEqual(state,1)
        self.assertIn(["show","cartoon","(enabled) and polymer"],
                      json.loads((first.folder/"01-cartoon.commands.json").read_text()))
        self.c.turn('y',15)
        second=render(snapshot(self.c,spec,camera,state),self.root)
        self.assertNotEqual(first.folder,second.folder)
        self.assertFalse((second.folder/"source.pse").exists())
        a,b=(QtGui.QImage(str(folder/"01-cartoon.png")) for folder in (first.folder,second.folder))
        self.assertEqual(a.size(),QtCore.QSize(400,280))
        self.assertEqual(first.camera, second.camera)
        self.assertEqual(first.state, second.state)
        # Ray can vary RGB under fully transparent pixels. Compare the actual
        # composited colors and alpha exactly, including partially covered edges.
        fmt = QtGui.QImage.Format_RGBA8888_Premultiplied
        self.assertTrue(a.hasAlphaChannel() and b.hasAlphaChannel())
        self.assertEqual(a.convertToFormat(fmt), b.convertToFormat(fmt))
        self.assertEqual(self.c.get("session_file"),"")
