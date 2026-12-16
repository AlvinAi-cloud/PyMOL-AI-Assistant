"""Automatic assistant → PyMOL → result → assistant loop."""
import json
import uuid

from pymol.Qt import QtCore

from .commands import CommandCancelled
from .protocol import SYSTEM_PROMPT, NATIVE_PROMPT, FUNCTION, decode, paired_history


def result_text(value):
    if not isinstance(value, dict):
        return str(value)
    for key, label in (("distance","Distance"), ("rmsd","Alignment RMSD")):
        if key in value and "unit" in value:
            return f"{label}  {value[key]:.3f} {value['unit']}"
    if "fasta" in value:
        return value["fasta"]
    if "matchedAtoms" in value:
        return f"{value['matchedAtoms']:,} matching atoms"
    if "exported" in value and "panels" in value:
        title = "Exported" if value["exported"] else "Ray preview"
        size = f"{value['width']} × {value['height']} px"
        panels = ", ".join(value["panels"])
        return "\n".join([f"{title} · {size}", panels, *value.get("warnings", [])])
    if "highlightedAtoms" in value:
        return f"Highlighted {value['highlightedAtoms']:,} atoms"
    if "polymerAtomsColored" in value:
        return f"Colored {value['polymerAtomsColored']:,} polymer atoms"
    if "preset" in value and "label" in value:
        return "Applied " + value["label"]
    if "current" in value or "viewportProjection" in value:
        return "Updated graphics"
    return json.dumps(value, ensure_ascii=False)


def execution_text(execution):
    lines = []
    for item in execution.get("results", []):
        if isinstance(item, dict):
            lines.append("PyMOL> " + item.get("command", ""))
            if item.get("output"):
                lines.append(item["output"])
            if item.get("result") is not None:
                lines.append(result_text(item["result"]))
        else:
            lines.append(str(item))
    if execution.get("sceneRestored"):
        lines.append("Restored the automatic scene checkpoint.")
    return "\n".join(lines) or "Molecular actions completed."


class ToolWorker(QtCore.QObject):
    # Like the ChatMol interaction design, PyMOL operations stay on Qt's main
    # thread; the native AI service handles inference without blocking the GUI.
    result_ready = QtCore.Signal(object)
    finished = QtCore.Signal()

    def __init__(self, tools, actions, parent):
        super().__init__(parent)
        self.tools, self.actions = tools, actions
        self.running = False

    def isRunning(self):
        return self.running

    def start(self):
        self.running = True
        QtCore.QTimer.singleShot(0, self.run)

    def run(self):
        try:
            outputs = self.tools.apply(self.actions, grouped=True)
            result = {"ok": True, "outputs": outputs, "execution": self.tools.last_execution}
        except Exception as error:
            result = {"ok": False, "error": str(error), "cancelled": isinstance(error, CommandCancelled), "execution": self.tools.last_execution}
        self.running = False
        self.result_ready.emit(result)
        self.finished.emit()


class AssistantAgent(QtCore.QObject):
    message = QtCore.Signal(str, str)
    status = QtCore.Signal(str)
    activity = QtCore.Signal(str)
    busy_changed = QtCore.Signal(bool)
    finished = QtCore.Signal()
    MAX_STEPS = 8

    def __init__(self, bridge, tools, history, parent=None):
        super().__init__(parent)
        self.bridge, self.tools, self.history = bridge, tools, history
        self.active = False
        self.worker = None
        self.token = None

    def start(self, model, *, provider="", capabilities=None, reference=None):
        if self.active:
            return
        self.model = model
        self.capabilities = capabilities if capabilities is not None else {}
        self.native = self.capabilities.get("native", provider in ("openai","chatgpt"))
        self.tools.vision_available = self.capabilities.get("vision", True)
        self.reference = reference
        self.replay, self.pending = [], None
        self.conversation = [row for row in self.history() if row["role"] in ("You","Assistant")][-10:]
        self.instruction = next((row["text"] for row in reversed(self.conversation) if row["role"] == "You"), "")
        self.token = uuid.uuid4().hex
        self.step = 0
        self.results = []
        self.stopped = False
        self.active = True
        self.tools.begin_turn()
        self.project = self.tools.project
        self.busy_changed.emit(True)
        self.request_next()

    def cancel(self):
        if not self.active:
            return
        self.stopped = True
        self.tools.cancelled.set()
        self.status.emit("Stopping after the current command…")
        self.bridge.request("cancel", lambda *_args: None)

    def request_next(self):
        if self.stopped:
            self.finish("Stopped. Completed changes remain; you can ask the assistant to restore its checkpoint.")
            return
        if self.step >= self.MAX_STEPS:
            self.finish("Stopped after eight assistant steps. Ask to continue if more work is needed.")
            return
        self.step += 1
        self.status.emit("AI working · step %d/%d" % (self.step, self.MAX_STEPS))
        try:
            context = self.tools.request_context()
            if self.tools.project != self.project:
                self.finish("The project changed. Stopped before sending the new scene.")
                return
            images, labels = self.tools.images, self.tools.image_labels
            self.tools.images, self.tools.image_labels = [], []
            if self.reference and (self.step == 1 or images):
                images.insert(0, self.reference)
                labels.insert(0, "Reference supplied for visual style")
            final = self.step == self.MAX_STEPS
            data = {"scene":context, "currentRequest":self.instruction,
                    "conversation":self.conversation, "toolResults":self.results[-5:],
                    "imageOrder":labels, "finalStep":final, "remainingSteps":self.MAX_STEPS-self.step}
            prompt = json.dumps(data, ensure_ascii=False)
            while len(prompt.encode()) > 480_000 and len(data["toolResults"]) > 1:
                data["toolResults"] = data["toolResults"][1:]
                prompt = json.dumps(data,ensure_ascii=False)
            self.payload = (prompt,images)
            self.dispatch()
        except Exception as error:
            self.finish("Could not prepare the next request. " + str(error))

    def dispatch(self):
        prompt, images = self.payload
        token = self.token
        options = {}
        if self.native:
            options["native"] = {"tool":FUNCTION, "history":self.replay, "final":self.step==self.MAX_STEPS}
        self.bridge.request("request", lambda value,error:self.reply(value,error,token), model=self.model,
            system=NATIVE_PROMPT if self.native else SYSTEM_PROMPT, prompt=prompt, images=images, **options)

    def reply(self, value, error, token):
        if token != self.token or not self.active:
            return
        if self.stopped:
            self.finish("Stopped. Completed changes remain; ask to restore the checkpoint to reverse scene changes.")
            return
        if self.tools.sync_project() or self.project != self.tools.project:
            self.finish("The project changed. No further actions were applied.")
            return
        if error:
            if self.native and error.startswith("Native actions rejected"):
                self.capabilities["native"] = self.native = False
                self.status.emit("Using portable actions for this model…")
                self.dispatch()
                return
            if self.payload[1] and error.startswith("Image input rejected"):
                self.capabilities["vision"] = self.tools.vision_available = False
                if not self.reference:
                    info = json.loads(self.payload[0])
                    info["imageOrder"] = []
                    info["scene"]["inspection"]["imagesAvailable"] = False
                    info["imageError"] = "No images delivered. Use text queries only."
                    self.payload = json.dumps(info,ensure_ascii=False), []
                    self.message.emit("Assistant", "This model declined images. Continuing with text queries.")
                    self.dispatch()
                    return
            self.finish(error)
            return
        if self.native:
            self.capabilities["native"] = True
        if self.payload[1]:
            self.capabilities["vision"] = True
        try:
            message, actions, self.pending = decode(value,self.native)
            if actions and self.step == self.MAX_STEPS:
                self.finish("Reached the last step. No further commands were run. Ask to continue if needed.")
                return
        except Exception as error:
            self.results.append({"ok": False, "error": "Invalid assistant response: " + str(error)})
            self.status.emit("Requesting a corrected assistant response…")
            QtCore.QTimer.singleShot(0, self.request_next)
            return
        if message:
            self.message.emit("Assistant", message)
        if not actions:
            self.finish()
            return
        self.activity.emit("\n".join(action.get("command", json.dumps(action)) for action in actions))
        self.status.emit("Executing PyMOL commands…")
        worker = ToolWorker(self.tools, actions, self)
        self.worker = worker
        worker.result_ready.connect(self.tool_result)
        def cleanup():
            if self.worker is worker:
                self.worker = None
            worker.deleteLater()
        worker.finished.connect(cleanup)
        worker.start()

    def tool_result(self, result):
        execution = result.get("execution", {})
        trace = execution_text(execution)
        if result.get("error"):
            trace += "\n" + result["error"]
        self.activity.emit(trace)
        self.message.emit("Local tools", trace[:12_000])
        # Keep valid JSON under the context budget, even for large print-outs.
        raw = json.dumps(execution, ensure_ascii=False)
        if len(raw.encode()) > 96_000:
            compact = {**execution, "truncated":True, "results":[]}
            for item in execution.get("results",[]):
                if len(json.dumps(item,ensure_ascii=False).encode()) > 4000:
                    item = {"command":str(item.get("command",""))[:200],
                            "output":str(item.get("output",item.get("result","")))[:600],"truncated":True}
                compact["results"].append(item)
            raw = json.dumps(compact,ensure_ascii=False)
            if len(raw.encode()) > 96_000:
                compact["results"] = [item for item in compact["results"] if isinstance(item,dict)
                                      and isinstance(item.get("result"),dict) and item["result"].get("unit")]
                raw = json.dumps(compact,ensure_ascii=False)
        feedback = {"ok": result["ok"], "error": result.get("error"), "execution": raw}
        self.results.append(feedback)
        if self.pending:
            self.replay.extend(paired_history(self.pending,feedback,self.instruction))
            self.pending = None
            if len(json.dumps(self.replay,ensure_ascii=False).encode()) > 1_250_000:
                self.replay = []
                self.native = False
        if self.stopped or result.get("cancelled"):
            self.finish("Stopped. Completed changes remain; ask the assistant to restore its checkpoint if needed.")
        else:
            QtCore.QTimer.singleShot(0, self.request_next)

    def finish(self, notice=None):
        if notice:
            self.message.emit("Assistant", notice)
            self.status.emit(notice)
        self.active = False
        self.reference = self.payload = self.pending = self.instruction = None
        self.results = self.replay = self.conversation = []
        self.tools.images, self.tools.image_labels = [], []
        self.busy_changed.emit(False)
        if not notice:
            self.status.emit("Ready · " + self.model)
        self.finished.emit()
