"""Host-backed platform queries and primitive events (top-left viewport pixels)."""
from .errors import EraError
from .jsonl_api import ProtocolError


def integer(value, name, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        raise ProtocolError("invalid_input", f"Invalid {name}")
    return value


def keyboard_snapshot(value):
    """Decode Win32 pressed/toggle bits for the 256 virtual keys."""
    if not isinstance(value, str) or len(value) != 512:
        raise ProtocolError("invalid_input", "Invalid keyboard_state")
    try:
        states = bytes.fromhex(value)
    except ValueError as exc:
        raise ProtocolError("invalid_input", "Invalid keyboard_state") from exc
    if len(states) != 256 or any(state & 0x7e for state in states):
        raise ProtocolError("invalid_input", "Invalid keyboard_state")
    return states


class HostInput:
    def __init__(self, owner):
        self.owner = owner
        self.mouse = None
        self.keys = {}
        self.visible_keys = None

    def sync_keys(self):
        self.visible_keys = self.owner.keyboard_state

    def viewport(self):
        if not self.owner.viewport:
            self.owner.set_viewport(self.owner.host_request("viewport", {}))
        return self.owner.viewport

    def active(self):
        view = self.viewport()
        if "focused" not in view:
            self.owner.set_viewport(self.owner.host_request("viewport", {}))
        if "focused" not in self.owner.viewport:
            raise EraError("Host viewport omitted focus", code="E_HOST_REPLY")
        return self.owner.viewport["focused"]

    def client_size(self):
        view = self.viewport()
        return view["width"], view["height"]

    def mouse_position(self):
        # MOUSEX/Y query the current pointer, including after the last click or
        # outside the canvas. A primitive event instead uses its captured point.
        pos = self.owner.host_request("pointer.position", {})
        if not isinstance(pos, dict):
            raise EraError("Invalid pointer.position reply", code="E_HOST_REPLY")
        return self.native_position(pos)

    def native_position(self, p):
        x, y = self.coordinates(p)
        return x, y - self.client_size()[1]

    @staticmethod
    def coordinates(p):
        return (integer(p.get("x"), "x", -(2**31), 2**31-1),
                integer(p.get("y"), "y", -(2**31), 2**31-1))

    def key_state(self, vk):
        if self.visible_keys is not None:
            state = self.visible_keys[vk]
            return (-32768 if state & 0x80 else 0) + (state & 1)
        if vk in self.keys:
            return self.keys[vk]
        # A sampled VK may have no matching Tk transitions (e.g. a side-specific
        # modifier). Do not retain that sample as if it were a delivered event.
        reply = self.owner.host_request("key.state", {"keycode": vk})
        if not isinstance(reply, dict) or type(reply.get("state")) is not int or not -32768 <= reply["state"] <= 32767:
            raise EraError("Invalid key.state reply", code="E_HOST_REPLY")
        return reply["state"]

    def key(self, p):
        vk = integer(p.get("keycode"), "keycode", 0,255)
        if type(p.get("down")) is not bool:
            raise ProtocolError("invalid_input", "down must be a boolean")
        state = integer(p["state"], "key state", -32768,32767) if "state" in p else None
        if "keyboard_state" in p:
            self.owner.keyboard_state = keyboard_snapshot(p["keyboard_state"])
        elif self.owner.keyboard_state is not None and state is not None:
            states = bytearray(self.owner.keyboard_state)
            states[vk] = (0x80 if state < 0 else 0) | (state & 1)
            self.owner.keyboard_state = bytes(states)
        elif state is not None:
            self.keys[vk] = state
        else:
            self.keys.pop(vk, None)
        return vk

    def primitive_pointer(self, p, map_id):
        x, y = self.native_position(p)
        if p.get("action") == "wheel":
            delta = integer(p.get("delta"),"wheel delta", -(2**31), 2**31-1)
            return (2,delta,x,y,0)
        if p.get("action") == "down":
            # Tk button numbering is left/middle/right; WinForms uses flag bits.
            button = integer(p.get("button"), "button", 1,5)
            flag = (0x100000,0x400000,0x200000,0x800000,0x1000000)[button-1]
            return (1,flag,x,y,map_id)
        return None

    def clear_input(self):
        reply = self.owner.host_request("input.edit", {"text": ""})
        if not isinstance(reply, dict) or reply.get("text") != "":
            raise EraError("Host did not clear the input field", code="E_HOST_REPLY")

