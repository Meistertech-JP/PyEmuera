"""Atomic viewport frames, immutable paged log history and acknowledgement lifetimes."""
import base64
from collections import OrderedDict, deque
from dataclasses import dataclass

from .errors import EraError
from .jsonl_api import ProtocolError
from .jsonl_v2_transport import encode, LINE

CHUNK = 192 * 1024
SNAPSHOT_BYTES = 8 * LINE
HISTORY_BYTES = 2 * LINE
FRAME_WINDOW = 2
RESEND_THRESHOLD = 64 * 1024


class LogHistory(deque):
    """Count evicted physical log rows independently of ERB logical line groups."""
    first = 0
    generation = 0

    def append(self, line):
        if len(self) == self.maxlen:
            self.first += 1
        super().append(line)
        self.generation += 1


def visible_rows(rows, height, content_height, requested_top):
    top = max(0,content_height-height)
    if requested_top is not None:
        top = min(requested_top,top)
    bottom = top+height
    return top, [r for r in rows if r["y"] < bottom and r["y"]+r["height"] > top]


def viewport(screen, requested_top):
    top, rows = visible_rows(screen["rows"], screen["height"], screen["content_height"], requested_top)
    bottom = top+screen["height"]
    ids = {f["node_id"] for row in rows for f in row["fragments"]}
    return dict(screen, scroll_y=top, rows=rows, nodes=[n for n in screen["nodes"] if n["node_id"] in ids],
                hit_regions=[h for h in screen["hit_regions"] if h["y"] < bottom and h["y"]+h["height"] > top])


def diff(old, new, key):
    prior = {v[key]:v for v in old}
    current = {v[key]:v for v in new}
    return {"upsert":[v for k,v in current.items() if v != prior.get(k)],
            "remove":[k for k in prior if k not in current],
            "order":list(current) if list(prior) != list(current) else None}


def chunk(raw, params, **info):
    offset, length = params.get("offset",0), params.get("length",CHUNK)
    if type(offset) is not int or type(length) is not int or not (0 <= offset < len(raw) and 0 < length <= CHUNK):
        raise ProtocolError("invalid_range", "Invalid offset/length for this snapshot")
    end = min(len(raw),offset+length)
    return dict(info,encoding="base64-json-utf8", total_bytes=len(raw), offset=offset, length=end-offset,
                next_offset=end if end < len(raw) else None, data=base64.b64encode(raw[offset:end]).decode("ascii"))


@dataclass
class Presented:
    view: dict
    raw: bytes
    history: tuple
    first: int
    log_current: str
    history_size: int
    image_update: bool = False


class Frames:
    def __init__(self, owner, assets, document):
        self.owner = owner
        self.assets = assets
        self.document = document
        self.pending = OrderedDict()
        self.current = None
        self.number = 0
        self.subscribed = True
        self.patch_view = False
        self.asset_deltas = False
        self.scroll_y = None

    def layout_options(self):
        config = self.owner.vm.data.config
        return dict(font_size=int(config.get("フォントサイズ", 18)),
                    line_height=int(config.get("一行の高さ", 19)),
                    button_wrap=config.get("ボタンの途中で行を折りかえさない") == "YES",
                    linefeed_as_1739=config.get("ver1739以前の非ボタン折り返しを再現する") == "YES")

    def build(self):
        owner = self.owner
        scene = None
        def prepare_view(nodes, rows, content_height):
            nonlocal scene
            _, visible = visible_rows(rows, owner.viewport["height"], content_height, self.scroll_y)
            ids = {part["node_id"] for row in visible for part in row["fragments"]}
            images = [nodes[key] for key in ids if nodes[key]["type"] == "image"]
            names = {node[field] for node in images for field in ("src", "srcb") if node[field]}
            scene = self.assets.capture(owner.vm, names)
            for node in images:
                sprite = scene["sprites"][node["src"]]
                if sprite is None:
                    # Font measurement may pump host requests during layout.
                    # Rebuild with AltText geometry if a source disappeared.
                    owner.resize_pending = True
                    continue
                # The inline node has its own button position; the crop's
                # offset belongs to the sprite.
                node.update((k, v) for k, v in sprite.items() if k != "position")
                node["sprite_position"] = sprite["position"]
                if node["srcb"]:
                    node["selected"] = scene["sprites"][node["srcb"]]

        screen = self.document.update(owner.vm.console, owner.viewport["width"], owner.viewport["height"],
                                      prepare_view=prepare_view if self.assets.viewport_only else None,
                                      **self.layout_options())
        view = viewport(screen,self.scroll_y)
        # TOOLTIP_SET* applies to the current view, including previously printed buttons.
        view["tooltip"] = dict(owner.vm.ui.get("tooltip", {}))
        view["frame_id"] = view["snapshot_id"] = str(self.number+1)
        view["scene"] = scene if scene is not None else self.assets.capture(owner.vm)
        raw = encode(view)
        if len(raw) > SNAPSHOT_BYTES:
            raise ProtocolError("snapshot_limit", "Visible frame exceeds the published snapshot budget")
        console = owner.vm.console
        # Keep a bounded suffix of the original OUTPUTLOG lines, without changing Console history.
        current = console.log_current
        size = len(current.encode("utf-8"))
        if size > HISTORY_BYTES:
            raise ProtocolError("history_line_limit", "Current logical line exceeds history page storage")
        lines = []
        for line in reversed(console.log_lines):
            cost = len(line.encode("utf-8")) + 8
            if size + cost > HISTORY_BYTES:
                break
            size += cost
            lines.append(line)
        first = console.log_lines.first + len(console.log_lines) - len(lines)
        return Presented(view,raw,tuple(reversed(lines)), first,current,size)

    def present(self):
        owner = self.owner
        while len(self.pending) >= FRAME_WINDOW:
            owner.pump(0.05)
        if not owner.viewport:
            owner.set_viewport(owner.host_request("viewport", {}))
        while True:
            owner.resize_pending = False
            collect = self.asset_deltas and self.subscribed and self.current is not None
            if collect:
                self.assets.begin_deltas()
            try:
                record = self.build()
                if not owner.resize_pending:
                    break
            except EraError as exc:
                if exc.code != "E_ASSET_LIMIT" or not self.pending:
                    raise
                count = len(self.pending)
                while len(self.pending) == count:
                    owner.pump(0.05)
            finally:
                deltas = self.assets.take_deltas() if collect else {}
        while sum(len(r.raw) for r in self.pending.values()) + len(record.raw) > SNAPSHOT_BYTES:
            owner.pump(0.05)
        view = record.view
        fid = view["frame_id"]
        previous_first = self.current.first if self.current else 0
        old = self.current.view if self.current else {}
        self.assets.pin(fid, view["scene"]["assets"])
        self.number += 1
        self.current = self.pending[fid] = record
        header = {k:view[k] for k in ("frame_id","snapshot_id","document_revision","layout_revision")}
        if record.first > previous_first:
            owner.event("history.truncated", snapshot_id=fid, first_cursor=str(record.first))
        prior_assets = {a["asset_id"]:a for a in old.get("scene",{}).get("assets",[])}
        replacements = {}
        for meta in view["scene"]["assets"]:
            previous = prior_assets.pop(meta["asset_id"], None)
            delta = deltas.get(meta["asset_id"])
            if (delta and previous and previous["asset_revision"] == delta["base_revision"]
                    and meta["asset_revision"] == delta["asset_revision"]):
                replacements[meta["asset_id"]] = delta
            if previous != meta:
                record.image_update = True
                owner.event("asset.created" if previous is None else "asset.changed", **meta)
        for meta in prior_assets.values():
            owner.event("asset.deleted",asset_id=meta["asset_id"],asset_revision=meta["asset_revision"])
        if self.subscribed:
            patch = dict(header, base_frame_id=old.get("frame_id"), operation="patch",
                         nodes=diff(old.get("nodes",[]),view["nodes"],"node_id"),
                         rows=diff(old.get("rows",[]),view["rows"],"row_id"))
            if self.patch_view:
                patch["view"] = {k: v for k, v in view.items() if k not in ("nodes", "rows", "scene")}
                if view["scene"] != old.get("scene"):
                    patch["view"]["scene"] = view["scene"]
                if replacements:
                    patch["asset_deltas"] = replacements
            if (not owner.try_display_patch(patch)
                    and (not patch.pop("asset_deltas", None) or not owner.try_display_patch(patch))):
                owner.event("display.patch", **header, operation="snapshot", base_frame_id=old.get("frame_id"))
        # Keep frame commits small. The snapshot contains all viewport metadata
        # and immutable asset references, never image bytes.
        if not old and len(record.raw) < RESEND_THRESHOLD:
            owner.event("frame.present", **view)
        else:
            if len(encode(view["scene"])) < RESEND_THRESHOLD:
                header["scene"] = view["scene"]
            owner.event("frame.present", **header, scroll_y=view["scroll_y"])

    def ack(self, params):
        fid = params.get("frame_id")
        if not isinstance(fid,str) or fid not in self.pending:
            raise ProtocolError("stale_frame","Frame is not awaiting acknowledgement")
        self.assets.ack(fid)
        del self.pending[fid]
        return {"frame_id":fid}

    def record(self, params):
        fid = params.get("snapshot_id",params.get("frame_id"))
        if fid is not None and not isinstance(fid,str):
            raise ProtocolError("invalid_params","snapshot_id must be a string")
        record = self.current
        if fid is not None and (not record or fid != record.view["snapshot_id"]):
            record = self.pending.get(fid)
        if not record:
            raise ProtocolError("stale_snapshot" if fid else "not_ready","Request the current display.snapshot")
        return record

    def snapshot(self, params):
        record = self.record(params)
        if "offset" not in params and "length" not in params and len(record.raw) < LINE-1024:
            return record.view
        return chunk(record.raw,params,snapshot_id=record.view["snapshot_id"],
                     document_revision=record.view["document_revision"])

    def history(self, params):
        record = self.record(params)
        fid = record.view["snapshot_id"]
        cursor = params.get("cursor",str(record.first))
        limit = params.get("limit",100)
        if not isinstance(cursor,str) or not cursor.isascii() or not cursor.isdecimal() or len(cursor)>19 or type(limit) is not int or not 1 <= limit <= 100:
            raise ProtocolError("invalid_range","Invalid history cursor or page length")
        index = int(cursor)-record.first
        if not 0 <= index <= len(record.history):
            raise ProtocolError("stale_cursor","Request the current snapshot without a cursor")
        lines = record.history[index:index+limit]
        page = {"snapshot_id":fid, "first_cursor":str(record.first), "next_cursor":str(int(cursor)+len(lines)),
                "has_more":index+len(lines)<len(record.history), "lines":lines,"current":record.log_current}
        raw = encode(page)
        if "offset" in params or len(raw) >= LINE-1024:
            return chunk(raw,params,snapshot_id=fid,cursor=cursor)
        return page

