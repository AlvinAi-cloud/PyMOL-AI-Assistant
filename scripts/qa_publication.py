"""Frozen GUI exercise for the live graphics and batch workflow. Uses synthetic AI only."""
import base64
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer
import json
import os
from pathlib import Path
import threading
import traceback

from pymol.Qt import QtCore, QtGui, QtWidgets
from pmg_qt import pymol_qt_gui
from pymol_ai_assistant.config import profile_dir, write_json
from pymol_ai_assistant.vision import load_reference
from pymol_ai_assistant.figures import read_recipe
from pymol_ai_assistant.live_graphics import live_ray
from pymol_ai_assistant.ui import AccountsDialog

OUT = Path(os.environ['PYMOL_PUBLICATION_QA']).resolve()
assert profile_dir() == OUT/'profile'
requests, errors = [], []
state = {"probes":[]}
spec = {"panels":["cartoon","surface","focus"], "palette":"keep", "width":840, "height":560,
        "preset":"soft","options":{"projection":"orthographic","background":"transparent","quality":"standard"}}


class Provider(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def answer(self,choice):
        answer=json.dumps({"choices":[choice]}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def do_POST(self):
        try:
            body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            messages=body["messages"]
            content=messages[-1]["content"]
            if len(state["probes"])<3:
                assert "example_1hpv" not in json.dumps(body)
                if content=="Reply OK.":
                    state["probes"].append("text")
                    return self.answer({"message":{"content":"OK"},"finish_reason":"stop"})
                if isinstance(content,str):
                    assert body["tools"][0]["function"]["strict"] is True
                    state["probes"].append("native")
                    action={"operation":"command","command":"count_atoms all"}
                    call={"type":"function","id":"test",
                          "function":{"name":"pymol_actions","arguments":json.dumps({"message":"","actions":[action]})}}
                    return self.answer({"message":{"tool_calls":[call]},"finish_reason":"tool_calls"})
                image=QtGui.QImage.fromData(base64.b64decode(content[-1]["image_url"]["url"].split(",")[1]))
                assert image.size()==QtCore.QSize(96,96)
                rgb=image.pixelColor(0,0).getRgb()[:3]
                state["probes"].append("vision")
                return self.answer({"message":{"content":["red","green","blue"][rgb.index(max(rgb))]},"finish_reason":"stop"})
            assert body["tools"][0]["function"]["strict"] is True
            assert not body["parallel_tool_calls"]
            prompt=json.loads(content[0]["text"])
            items=content[1:]
            if len(requests)>=4:
                n=len(requests)+1
                assert "live view" in prompt["currentRequest"]
                assert "Graphics Settings" in messages[0]["content"]
                assert prompt["imageOrder"][0].startswith("Reference")
                assert len(items)==(1 if n==5 else 2)
                requests.append({"live":n})
                if n==5:
                    actions=[{"operation":"graphics_preset","preset":"studio"},
                             {"operation":"graphics_options","options":{"outline_color":"charcoal","silhouettes":True,"background":"white"}},
                             {"operation":"graphics_focus","selection":"organic","transparency":.47},
                             {"operation":"graphics_preview"}]
                else:
                    assert prompt["imageOrder"][1]=="PyMOL Ray of the live view"
                    assert len(items[1]["image_url"]["url"])>1000
                    graphic=prompt["scene"]["graphics"]
                    assert graphic["focus"]["transparency"]==.47
                    assert graphic["lighting"]=="studio" and graphic["current"]["silhouettes"]
                    assert json.loads(messages[-2]["content"])["ok"]
                    return self.answer({"message":{"content":"Updated the live view and inspected its Ray render."},"finish_reason":"stop"})
                call={"type":"function","id":"live",
                      "function":{"name":"pymol_actions","arguments":json.dumps({"message":"","actions":actions})}}
                return self.answer({"message":{"tool_calls":[call]},"finish_reason":"tool_calls"})
            assert "Match" in prompt["currentRequest"]
            assert prompt["imageOrder"][0].startswith("Reference")
            n=len(requests)+1
            assert len(items)==(1 if n==1 else 4)
            assert len(items)==len(prompt["imageOrder"])
            images=[base64.b64decode(x["image_url"]["url"].split(",")[1]) for x in items]
            assert all(len(img)>1000 for img in images)
            if n>1:
                assert images[0]==requests[0]["images"][0]
                assert messages[-2]["role"]=="tool" and messages[-2]["tool_call_id"]=="turn"+str(n-1)
                result=json.loads(messages[-2]["content"])
                assert result["ok"],result.get("error")
                assert json.loads(result["execution"])["results"][0]["result"]["exported"]==(n==4)
            requests.append({"images":images})
            if n<=3:
                if n==3:
                    assert requests[1]["images"][2]!=requests[2]["images"][2]
                params={**spec,"preset":"soft" if n==1 else "paper_cutout"}
                action={"operation":"figure_preview" if n<3 else "figure_export","settings":params}
                call={"type":"function","id":"turn"+str(n),
                      "function":{"name":"pymol_actions","arguments":json.dumps({"message":"","actions":[action]})}}
                choice={"message":{"tool_calls":[call]},"finish_reason":"tool_calls"}
            else:
                choice={"message":{"content":"Saved three matching panels and a figure recipe."},"finish_reason":"stop"}
            self.answer(choice)
        except Exception:
            errors.append(traceback.format_exc())
            self.send_error(400)


server=ThreadingTCPServer(("127.0.0.1",0),Provider)
threading.Thread(target=server.serve_forever,daemon=True).start()


def fail(message):
    write_json(OUT/"result.json",{"ok":False,"error":str(message),"provider":errors})
    pymol_qt_gui.window.close()


def check():
    try:
        w=pymol_qt_gui.window
        dock=w.ai_assistant
        assert not errors,errors
        if len(requests)==6:
            assert len(w.cmd.png(None,prior=1,quiet=1))>1000, "AI feedback cleared the live Ray"
        result=dock.tools.last_figure
        assert not hasattr(dock,"figure_dialog")
        assert result.folder and result.folder.is_dir()
        assert dock.tools.context()["figures"]["latestSettings"]["preset"]=="paper_cutout"
        recipe,view,frame=read_recipe(result.folder/"figure.json")
        assert frame==w.cmd.get_state() and recipe["preset"]=="paper_cutout"
        assert len(list(result.folder.glob("*.png")))==3
        assert dock.reference is None and len(dock.tools.images)==0
        assert "base64" not in dock.conversations.path.read_text()
        assert "Local tools" not in dock.conversations.path.read_text()
        assert dock.width()==238,dock.width()
        if len(requests)==4 and not state.get("sent_live"):
            for img in result.folder.glob("*.png"):
                loaded=QtGui.QImage(str(img))
                assert loaded.hasAlphaChannel() and loaded.pixelColor(0,0).alpha()==0
                assert loaded.size()==QtCore.QSize(840,560)
            assert list(w.cmd.get_view())==view==state["view"]
            assert w.cmd.get_session()["names"]==state["names"]
            assert not w.graphics_ui.panel.isVisible()
            state["sent_live"]=True
            w.graphics_ui.panel_action.trigger()
            dock.set_reference(state["ref"])
            dock.input.setPlainText("Match the reference lighting in my live view and highlight the ligand at 47% transparency.")
            dock.send()
            return
        assert len(requests)==6,(len(requests),dock.history[-1])
        panel=w.graphics_ui.panel
        assert panel.isVisible() and panel.body.isEnabled()
        assert panel.presets.currentData()=="studio"
        assert panel.controls["outline_color"].currentData()=="charcoal"
        assert panel.focus.isChecked() and panel.slider.value()==47
        panel.grab().save(str(OUT/"ai-settings.png"))
        old=dock.conversations.current
        dock.new_chat()
        assert not dock.history
        assert "latestSettings" not in dock.tools.context()["figures"]
        dock.new_chat(old)
        assert dock.history[0]["role"]=="You"
        dock.new_chat()
        dock.sync_workspace()
        assert not dock.history
        dock.grab().save(str(OUT/"dock.png"))
        write_json(OUT/"result.json",{"ok":True,"calls":6,"liveReference":True,"liveRay":True,"aiHighlights":True,"strictActions":True,"reference":True,
                   "capabilityTests":state["probes"],
                   "threePanels":True,"refinementChecked":True,"sourceUnchanged":True,
                   "tiff":state["tiff"],"camera":view,"conversationIsolation":True,"folder":str(result.folder)})
        w.close()
    except Exception:
        fail(traceback.format_exc())


def connected(value,error):
    try:
        assert not error,error
        w=pymol_qt_gui.window
        d=w.ai_assistant
        d.restored(value,None)
        d.example()
        state["account_dialog"]=AccountsDialog(d,refresh=False)
        state["account_dialog"].test_button.click()
        QtCore.QTimer.singleShot(200,after_probe)
    except Exception:
        fail(traceback.format_exc())


def after_probe():
    try:
        w=pymol_qt_gui.window
        d=w.ai_assistant
        acct=state["account_dialog"]
        if not acct.test_button.isEnabled():
            QtCore.QTimer.singleShot(150,after_probe)
            return
        assert state["probes"]==["text","native","vision"],state["probes"]
        assert d.model_capabilities(d.model)=={"text":True,"vision":True,"native":True},acct.status.text()
        acct.grab().save(str(OUT/"accounts.png"))
        acct.close()
        d.tools.export_root=OUT/"exports"
        ref=live_ray(w.cmd)
        state["ref"]=ref
        state["tiff"]=ref.save(str(OUT/"reference.tif"),"TIFF")
        if state["tiff"]:
            ref=load_reference(OUT/"reference.tif")
        mime=QtCore.QMimeData()
        mime.setImageData(ref)
        d.input.insertFromMimeData(mime)
        assert d.reference
        state["view"]=list(w.cmd.get_view())
        state["names"]=w.cmd.get_session()["names"]
        d.agent.finished.connect(lambda:QtCore.QTimer.singleShot(300,check))
        d.input.setPlainText("Match the reference and export a three-panel figure.")
        d.send()
    except Exception:
        fail(traceback.format_exc())


def ready():
    try:
        w=pymol_qt_gui.window
        if not hasattr(w,'ai_assistant') or w.ai_assistant.bridge.process.state()!=QtCore.QProcess.Running:
            QtCore.QTimer.singleShot(250,ready)
            return
        w.ai_assistant.bridge.request("connect",connected,
             connection={"provider":"compatible","endpoint":f"http://127.0.0.1:{server.server_address[1]}","apiKey":""},
             model="synthetic-model",remember=False)
    except Exception:
        fail(traceback.format_exc())


def timeout():
    if not (OUT/"result.json").exists():
        fail("Publication GUI timeout")


def close_errors():
    popup = QtWidgets.QApplication.activeModalWidget()
    if isinstance(popup, QtWidgets.QMessageBox):
        errors.append(popup.text())
        popup.reject()


watch = QtCore.QTimer()
watch.timeout.connect(close_errors)
watch.start(500)
QtCore.QTimer.singleShot(800,ready)
QtCore.QTimer.singleShot(85000,timeout)
