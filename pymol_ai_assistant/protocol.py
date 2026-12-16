"""Structured calls for Responses and compatible chat endpoints, with a JSON fallback."""
import json
from .graphics import PRESETS, OPTION_VALUES, PALETTES
from .figures import PANELS
from .tools import FIELDS, REPRESENTATIONS, parse_reply, response_text, SYSTEM_PROMPT


def obj(props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def enum(values):
    return {"type": "string", "enum": list(values)}


def nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


TEXT = {"type": "string"}
BOOL = {"type": "boolean"}
NUMBER = {"type": "number"}
OPTIONS = obj({k: nullable(BOOL if type(values[0]) is bool else enum(values))
               for k, values in OPTION_VALUES.items()})
FIGURE = obj({k: nullable(v) for k,v in dict(panels={"type":"array", "items":enum(PANELS)},
              preset=enum([*PRESETS,"current"]), palette=enum([*PALETTES,"keep"]),
              highlights=TEXT, labels=BOOL, transparency=NUMBER, width={"type":"integer"},
              height={"type":"integer"}, options=OPTIONS).items()})


def action_spec(op, keys):
    kinds = {"operation":enum([op]), "options":OPTIONS, "settings":FIGURE, "panel":enum(PANELS),
             "preset":enum(PRESETS), "palette":enum(PALETTES), "representation":enum(sorted(REPRESENTATIONS)),
             "buffer":nullable(NUMBER), "transparency":nullable(NUMBER),
             "include_session":nullable(BOOL), "include_palette":nullable(BOOL), "include_focus":nullable(BOOL)}
    if op == "inspect_view":
        kinds["target"] = enum(["viewport","window"])
    return obj({key:kinds.get(key,TEXT) for key in ["operation",*sorted(keys-{"operation"})]})


FUNCTION = {
    "type":"function", "name":"pymol_actions", "strict":True,
    "description":"Run a batch of validated PyMOL actions. Null optional settings retain defaults. Read the results before reporting completion.",
    "parameters":obj({"message":TEXT, "actions":{"type":"array", "minItems":1, "maxItems":12,
                     "items":{"anyOf":[action_spec(op, keys) for op,keys in FIELDS.items()]}}}),
}
NATIVE_PROMPT = SYSTEM_PROMPT.replace(
    'Return one JSON object: {"message":"your explanation", "actions":[...]}. Use an empty actions list for answers.',
    "Use the pymol_actions function for operations. For an answer without actions, respond in plain text."
).replace('return an accurate message with actions: []','return an accurate plain text answer')


def omit_nulls(value):
    if isinstance(value, dict):
        return {k:omit_nulls(v) for k,v in value.items() if v is not None}
    if isinstance(value,list):
        return [omit_nulls(v) for v in value]
    return value


def decode(value, native):
    """Return message, validated actions, and a pending response item for tool pairing."""
    pending = None
    if native and isinstance(value, dict):
        if value.get("error") or value.get("status") in ("incomplete", "failed"):
            raise ValueError("The provider did not complete the tool call.")
        calls = []
        if value.get("choices"):
            choice = value["choices"][0]
            if choice.get("finish_reason") not in ("stop","tool_calls",None):
                raise ValueError("Incomplete tool response.")
            msg = choice.get("message",{})
            calls = msg.get("tool_calls") or []
            if calls:
                call = calls[0]["function"]
                pending = ("compatible", calls[0]["id"], [{"role":"assistant", "content":msg.get("content"), "tool_calls":calls}])
        else:
            items = value.get("output") or []
            calls = [item for item in items if item.get("type") == "function_call"]
            if calls:
                call = calls[0]
                pending = ("responses", call["call_id"], items)
        if calls:
            if len(calls) != 1 or call.get("name") != "pymol_actions" or not pending[1]:
                raise ValueError("Use exactly one pymol_actions call.")
            proposal = omit_nulls(json.loads(call["arguments"]))
            message, actions = parse_reply(json.dumps(proposal))
            if not actions:
                raise ValueError("Empty tool call.")
            return message, actions, pending
    text = response_text(value)
    if not text or not text.strip():
        raise ValueError("The provider returned no text.")
    message, actions = parse_reply(text)
    return message, actions, pending


def paired_history(pending, result, instruction):
    provider, identifier, previous = pending
    text = json.dumps(result,ensure_ascii=False)
    first = {"role":"user","content":instruction}
    if provider == "compatible":
        return [first, *previous, {"role":"tool","tool_call_id":identifier,"content":text}]
    return [first, *previous, {"type":"function_call_output","call_id":identifier,"output":text}]


def probe(bridge, model, provider, notify, finished):
    """Use only synthetic text and a color swatch. Never execute a probe call."""
    from pymol.Qt import QtCore, QtGui
    from .vision import encode_image
    import secrets
    color = secrets.choice(["red", "green", "blue"])
    sample = QtGui.QImage(96, 96, QtGui.QImage.Format_RGB32)
    sample.fill(QtGui.QColor(color))
    caps = {"text":False, "native":False, "vision":False}
    def check_vision(value,error):
        try:
            caps["vision"] = not error and response_text(value).strip().lower().strip(" .") == color
        except Exception:
            pass
        finished(caps, error)
    def check_native(value,error):
        if value and not error:
            try:
                _, actions, pending = decode(value, True)
                caps["native"] = bool(pending and actions == [{"operation":"command","command":"count_atoms all"}])
            except Exception:
                pass
        notify("Testing vision with a color sample…")
        bridge.request("request",check_vision, model=model,system="Return only the requested word.",
                       prompt="What solid color is shown? Answer red, green or blue.",images=[encode_image(sample,"test")[0]])
    def check_text(value,error):
        try:
            caps["text"] = bool(not error and response_text(value).strip())
        except Exception:
            pass
        if not caps["text"]:
            finished(caps,error or "No text response.")
        elif provider in ("openai","chatgpt","compatible"):
            notify("Testing structured actions without running them…")
            bridge.request("request",check_native, model=model,system="Test a tool schema. No actions will execute.",
                prompt='Call pymol_actions with one command action, command "count_atoms all".',images=[],
                native={"tool":FUNCTION,"history":[],"final":False})
        else:
            check_native(None,None)
    notify("Testing text…")
    bridge.request("request",check_text, model=model, system="Test connection.",prompt="Reply OK.",images=[])
