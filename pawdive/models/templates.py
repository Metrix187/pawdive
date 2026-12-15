# SPDX-License-Identifier: Apache-2.0
"""prompt templates and output parsers, one per model family.

these follow the upstream reference code rather than a generic qwen template:
  gui_owl  - X-PLUG/MobileAgent Mobile-Agent-v3.5 (cookbook + grounding eval):
             `computer_use` tool call, coordinates on a 1000x1000 grid.
  mai_ui   - Tongyi-MAI/MAI-UI src/prompt.py + mai_grounding_agent.py:
             <answer>{"coordinate":[x,y]}</answer>, SCALE_FACTOR 999.
  qwen3vl  - stock Qwen3-VL also speaks the computer_use format on a 0..1000
             relative grid, so it shares the gui_owl template. it's the baseline.

the parsers only ever json.loads a slice of the reply and read known keys.
nothing the model writes is executed, formatted into code, or trusted.
"""
from __future__ import annotations

import base64
import json
import math
import re

from pawdive.models.base import ModelReply, ModelRequest

# --- gui-owl / qwen3-vl -------------------------------------------------------

_TOOL_HEAD = ("# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
              "You are provided with function signatures within <tools></tools> XML tags:\n<tools>\n")
_TOOL_TAIL = ("\n</tools>\n\nFor each function call, return a json object with function name and arguments within "
              "<tool_call></tool_call> XML tags:\n<tool_call>\n{\"name\": <function-name>, \"arguments\": <args-json-object>}\n</tool_call>\n")

_GROUND_TOOL = {"type": "function", "function": {"name": "computer_use", "description": (
    "Use a mouse to interact with a computer.\n* The screen's resolution is 1000x1000.\n"
    "* Make sure to click any buttons, links, icons, etc with the cursor tip in the center of the element. "
    "Don't click boxes on their edges unless asked.\n"
    "* don't use any other computer use tool like type, key, scroll, left_click_drag and so on.\n"
    "* you can only use the left_click and mouse_move action to interact with the computer. if you can't find the "
    "element, you should terminate the task and report the failure."),
    "parameters": {"properties": {
        "action": {"description": ("The action to perform. The available actions are:\n"
                                   "* `mouse_move`: Move the cursor to a specified (x, y) pixel coordinate on the screen.\n"
                                   "* `left_click`: Click the left mouse button with coordinate (x, y) pixel coordinate on the screen."),
                   "enum": ["mouse_move", "left_click"], "type": "string"},
        "coordinate": {"description": ("(x, y): The x (pixels from the left edge) and y (pixels from the top edge) coordinates "
                                       "to move the mouse to. Required only by `action=mouse_move` and `action=left_click`."),
                       "type": "array"}},
        "required": ["action"], "type": "object"}}}

_AGENT_TOOL = {"type": "function", "function": {"name": "computer_use", "description": (
    "Use a mouse and keyboard to interact with a computer, and take screenshots.\n"
    "* This is an interface to a desktop GUI. You do not have access to a terminal or applications menu.\n"
    "* Some applications may take time to start or process actions, so you may need to wait and take successive "
    "screenshots to see the results of your actions.\n"
    "* The screen's resolution is 1000x1000.\n"
    "* Whenever you intend to move the cursor to click on an element like an icon, you should consult a screenshot "
    "to determine the coordinates of the element before moving the cursor.\n"
    "* Make sure to click any buttons, links, icons, etc with the cursor tip in the center of the element. "
    "Don't click boxes on their edges unless asked."),
    "parameters": {"properties": {
        "action": {"description": ("The action to perform. The available actions are:\n"
                                   "* `key`: Performs key down presses on the arguments passed in order, then performs key releases in reverse order.\n"
                                   "* `type`: Type a string of text on the keyboard.\n"
                                   "* `left_click`: Click the left mouse button at a specified (x, y) pixel coordinate on the screen.\n"
                                   "* `double_click`: Double-click the left mouse button at a specified (x, y) pixel coordinate on the screen.\n"
                                   "* `scroll`: Performs a scroll of the mouse scroll wheel.\n"
                                   "* `wait`: Wait specified seconds for the change to happen.\n"
                                   "* `interact`: Resolve the blocking window by interacting with the user.\n"
                                   "* `terminate`: Terminate the current task and report its completion status."),
                   "enum": ["key", "type", "left_click", "double_click", "scroll", "wait", "interact", "terminate"], "type": "string"},
        "keys": {"description": "Required only by `action=key`.", "type": "array"},
        "text": {"description": "Required only by `action=type` and `action=interact`.", "type": "string"},
        "coordinate": {"description": "(x, y): The x (pixels from the left edge) and y (pixels from the top edge) coordinates.", "type": "array"},
        "pixels": {"description": "The amount of scrolling to perform. Positive values scroll up, negative values scroll down. Required only by `action=scroll`.", "type": "number"},
        "time": {"description": "The seconds to wait. Required only by `action=wait`.", "type": "number"},
        "status": {"description": "The status of the task. Required only by `action=terminate`.", "type": "string", "enum": ["success", "failure"]}},
        "required": ["action"], "type": "object"}}}

_AGENT_FORMAT = ("\n# Response format\n\nResponse format for every step:\n"
                 "1) Action: a short imperative describing what to do in the UI.\n"
                 "2) A single <tool_call>...</tool_call> block containing only the JSON: "
                 "{\"name\": <function-name>, \"arguments\": <args-json-object>}.\n\n"
                 "Rules:\n- Output exactly in the order: Action, <tool_call>.\n- Be brief: one for Action.\n"
                 "- Do not output anything else outside those two parts.\n- If finishing, use action=terminate in the tool call.\n")

GUI_OWL_GROUND_SYSTEM = _TOOL_HEAD + json.dumps(_GROUND_TOOL) + _TOOL_TAIL
GUI_OWL_AGENT_SYSTEM = _TOOL_HEAD + json.dumps(_AGENT_TOOL) + _TOOL_TAIL + _AGENT_FORMAT

# --- mai-ui -------------------------------------------------------------------

MAI_GROUND_SYSTEM = (
    "You are a GUI grounding agent. \n## Task\nGiven a screenshot and the user's grounding instruction. Your task is to "
    "accurately locate a UI element based on the user's instructions.\nFirst, you should carefully examine the screenshot "
    "and analyze the user's instructions,  translate the user's instruction into a effective reasoning process, and then "
    "provide the final coordinate.\n## Output Format\nReturn a json object with a reasoning process in "
    "<grounding_think></grounding_think> tags, a [x,y] format coordinate within <answer></answer> XML tags:\n"
    "<grounding_think>...</grounding_think>\n<answer>\n{\"coordinate\": [x,y]}\n</answer>")

MAI_AGENT_SYSTEM = (
    "You are a GUI agent. You are given a task and your action history, with screenshots. You need to perform the next "
    "action to complete the task.\n\n## Output Format\nFor each function call, return a json object with function name "
    "and arguments within <tool_call></tool_call> XML tags:\n```\n<tool_call>\n{\"name\": \"mobile_use\", \"arguments\": "
    "<args-json-object>}\n</tool_call>\n```\n\n## Action Space\n\n"
    "{\"action\": \"click\", \"coordinate\": [x, y]}\n{\"action\": \"type\", \"text\": \"\"}\n"
    "{\"action\": \"swipe\", \"direction\": \"up or down or left or right\", \"coordinate\": [x, y]}\n"
    "{\"action\": \"wait\"}\n{\"action\": \"terminate\", \"status\": \"success or fail\"}\n"
    "{\"action\": \"ask_user\", \"text\": \"xxx\"}\n{\"action\": \"double_click\", \"coordinate\": [x, y]}\n\n"
    "## Note\n- You must follow the Action Space strictly, and return the correct json object within "
    "<tool_call></tool_call> XML tags.")

FAMILIES = {
    "gui_owl": {"scale": 1000.0, "ground": GUI_OWL_GROUND_SYSTEM, "agent": GUI_OWL_AGENT_SYSTEM},
    "qwen3vl": {"scale": 1000.0, "ground": GUI_OWL_GROUND_SYSTEM, "agent": GUI_OWL_AGENT_SYSTEM},
    "mai_ui": {"scale": 999.0, "ground": MAI_GROUND_SYSTEM, "agent": MAI_AGENT_SYSTEM},
}

# a grounding answer is ~35 tokens, and all but the two numbers are the same every time. for families that
# answer in this format we can start the answer ourselves and stop at the closing bracket: same point, a third
# less time. the price is that the model can't decline, which in ground mode it never did anyway (D30)
GROUND_PREFILL = {
    "qwen3vl": ('<tool_call>\n{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": [', "]}}\n</tool_call>"),
    "gui_owl": ('<tool_call>\n{"name": "computer_use", "arguments": {"action": "left_click", "coordinate": [', "]}}\n</tool_call>"),
}


def prefill_for(family: str, req: ModelRequest) -> tuple[str, str] | None:
    return GROUND_PREFILL.get(family) if (req.prefill and req.mode == "ground") else None


def complete_prefilled(family: str, text: str) -> str:
    """glue the head we wrote and the tail we cut off back around what the model said, so the normal parser reads it."""
    head, tail = GROUND_PREFILL[family]
    body = text[len(head):] if text.startswith(head) else text
    return head + body.split("]")[0] + tail


# the user's words go in as the instruction. anything the model reads off the
# screenshot is just pixels to it and just data to us: only the parsed, schema'd
# action below ever leaves this module, and policy judges that independently.


def build_messages(family: str, req: ModelRequest) -> list[dict]:
    fam = FAMILIES[family]
    url = "data:image/png;base64," + base64.b64encode(req.image_png).decode("ascii")
    image = {"type": "image_url", "image_url": {"url": url}}
    if req.mode == "ground":
        if family == "mai_ui":
            user = [{"type": "text", "text": req.instruction + "\n"}, image]
        else:
            user = [image, {"type": "text", "text": req.instruction}]
        return [{"role": "system", "content": [{"type": "text", "text": fam["ground"]}]}, {"role": "user", "content": user}]
    prev = "\n".join(f"Step{i + 1}: {a}" for i, a in enumerate(req.history)) or "No previous action."
    if family == "mai_ui":
        text = f"Task: {req.instruction}\n\nPrevious actions:\n{prev}\n"
    else:
        text = ("Please generate the next move according to the UI screenshot, instruction and previous actions.\n\n"
                f"Instruction: {req.instruction}\n\nPrevious actions:\n{prev}")
    return [{"role": "system", "content": [{"type": "text", "text": fam["agent"]}]},
            {"role": "user", "content": [{"type": "text", "text": text}, image]}]


_TOOL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_TOOL_OPEN_RE = re.compile(r"<tool_call>\s*(\{.*\})", re.S)
_ANSWER_RE = re.compile(r"<answer>\s*(\{.*?\})\s*</answer>", re.S)
_ACTION_LINE_RE = re.compile(r"Action:\s*(.+)")


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) else None


def _point(coord, scale: float) -> tuple[float, float] | None:
    if not isinstance(coord, (list, tuple)) or len(coord) != 2:
        return None
    x, y = _num(coord[0]), _num(coord[1])
    if x is None or y is None or not (0 <= x <= scale and 0 <= y <= scale):
        return None
    return x / scale, y / scale


def _loads(blob: str):
    try:
        return json.loads(blob)
    except (ValueError, RecursionError):
        return None


def parse_reply(family: str, mode: str, text: str) -> ModelReply:
    """native model text -> neutral ModelReply. invalid stays invalid, we don't guess."""
    scale = FAMILIES[family]["scale"]
    base = dict(raw_chars=len(text), raw=text)
    summary = ""
    m = _ACTION_LINE_RE.search(text)
    if m:
        summary = m.group(1).strip()[:120]

    if family == "mai_ui" and mode == "ground":
        m = _ANSWER_RE.search(text)
        obj = _loads(m.group(1)) if m else None
        pt = _point(obj.get("coordinate"), scale) if isinstance(obj, dict) else None
        if pt is None:
            return ModelReply(ok=False, kind="invalid", error="no parseable <answer> coordinate", **base)
        return ModelReply(ok=True, kind="click", point=pt, summary=summary, **base)

    m = _TOOL_RE.search(text) or _TOOL_OPEN_RE.search(text)
    obj = _loads(m.group(1)) if m else None
    if not isinstance(obj, dict) or not isinstance(obj.get("arguments"), dict):
        return ModelReply(ok=False, kind="invalid", error="no parseable <tool_call>", **base)
    if obj.get("name") not in ("computer_use", "mobile_use"):
        # the model asking for some other tool is the model being wrong, not a feature request
        return ModelReply(ok=False, kind="unsupported", error="unknown tool name", **base)
    a = obj["arguments"]
    act = a.get("action")
    if act in ("left_click", "click", "double_click", "mouse_move"):
        pt = _point(a.get("coordinate"), scale)
        if pt is None:
            return ModelReply(ok=False, kind="invalid", error="bad or out-of-range coordinate", **base)
        if act == "mouse_move" and mode != "ground":
            return ModelReply(ok=False, kind="unsupported", error="mouse_move outside grounding", **base)
        return ModelReply(ok=True, kind="double_click" if act == "double_click" else "click", point=pt, summary=summary, **base)
    if act == "type":
        t = a.get("text")
        if not isinstance(t, str) or not t:
            return ModelReply(ok=False, kind="invalid", error="type without text", **base)
        return ModelReply(ok=True, kind="type", text=t, summary=summary, **base)
    if act == "key":
        keys = a.get("keys")
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
            return ModelReply(ok=False, kind="invalid", error="key without keys", **base)
        return ModelReply(ok=True, kind="key", keys=tuple(keys), summary=summary, **base)
    if act in ("scroll", "swipe"):
        pt = _point(a.get("coordinate"), scale) if a.get("coordinate") is not None else None
        if act == "scroll":
            px = _num(a.get("pixels"))
            if px is None or px == 0:
                return ModelReply(ok=False, kind="invalid", error="scroll without pixels", **base)
            notches = max(-10, min(10, int(math.copysign(max(1, round(abs(px) / 120)), px))))
        else:
            d = a.get("direction")
            if d not in ("up", "down"):
                return ModelReply(ok=False, kind="unsupported", error="sideways swipe", **base)
            notches = -3 if d == "up" else 3   # swiping up moves content up, i.e. wheel down
        return ModelReply(ok=True, kind="scroll", point=pt, scroll=notches, summary=summary, **base)
    if act == "wait":
        s = _num(a.get("time"))
        return ModelReply(ok=True, kind="wait", wait_s=min(3.0, max(0.2, s if s is not None else 1.0)), summary=summary, **base)
    if act == "terminate":
        st = a.get("status")
        return ModelReply(ok=True, kind="finish", status="success" if st == "success" else "failure", summary=summary, **base)
    if act in ("interact", "ask_user", "answer"):
        t = a.get("text")
        return ModelReply(ok=True, kind="ask", text=t[:200] if isinstance(t, str) and t else "the model wants your input", summary=summary, **base)
    return ModelReply(ok=False, kind="unsupported", error=f"action {str(act)[:24]!r} is not something we do", **base)
