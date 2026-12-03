"""Bounded translation jobs; one condition protects document, queue, and generation."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass
import hashlib
import json
import threading
import time

from .profiles import ProviderError, parse_profile
from .units import Part, Protected, Unit, counter, display_units, string


@dataclass(frozen=True)
class Node:
    revision: str
    units: tuple
    paragraph: str
    lang: str
    status: bool


@dataclass
class Job:
    id: str
    scope: tuple
    generation: str
    profile: object
    unit: Unit
    context: str
    terms: tuple
    manual: bool
    ready: float
    deadline: float
    cancel: threading.Event
    started: bool = False


def ref_list(unit):
    return [{"node_id": n, "node_revision": r} for n, r in unit.refs]


class TranslationService:
    def __init__(self, emit, translate, *, workers=1, queue_limit=128, cache_limit=256):
        if not (1 <= workers <= 8 and 1 <= queue_limit <= 1024 and 0 <= cache_limit <= 4096):
            raise ValueError("Invalid service limits")
        self.emit = emit
        self.translate = translate
        self.cv = threading.Condition()
        self.workers = workers
        self.busy = 0
        self.queue_limit = queue_limit
        self.cache_limit = cache_limit
        self.cache = OrderedDict()
        self.jobs = {}
        self.nodes = {}
        self.manual_sources = {}
        self.deleted = {}
        self.visible = set()
        self.submitted = set()
        self.scope = None
        self.generation = 0
        self.profile = None
        self.context = ""
        self.terms = ()
        self.debounce_ms = 250
        self.auto = True
        self.output_mode = "separate"
        self.stable = False
        self.last_error = None
        self.closed = False
        self.next_id = 0
        self.seq = 0
        for _ in range(workers):
            threading.Thread(target=self._worker, daemon=True, name="translation-worker").start()
        threading.Thread(target=self._deadlines, daemon=True, name="translation-deadlines").start()

    def _event(self, name, job, **data):
        self.seq += 1
        refs = ref_list(job.unit)
        self.emit({"type":"event", "event":"translation."+name, "seq":str(self.seq), "job_id":job.id,
                   "target":{"session":job.scope[0], "epoch":job.scope[1], **refs[0]}, "source_refs":refs,
                   "profile_generation":job.generation, **data})

    def _finish(self, job, event, **data):
        if event == "failed":
            self.last_error = data["error"]["code"]
        job.cancel.set()
        del self.jobs[job.id]
        self._event(event, job, **data)
        self.cv.notify_all()

    def _cancel(self, predicate, reason):
        ids = []
        for job in list(self.jobs.values()):
            if predicate(job):
                ids.append(job.id)
                self._finish(job, "cancelled", reason=reason)
        return ids

    def configure(self, params):
        with self.cv:
            profile = parse_profile(params["profile"]) if "profile" in params else self.profile
            if profile is None:
                raise ProviderError("not_configured")
            languages = {k: params[k] for k in ("source_lang", "target_lang") if k in params}
            if languages:
                profile = parse_profile(dict(asdict(profile), **languages))
            context = string(params.get("context", self.context), empty=True)
            debounce = params.get("debounce_ms", self.debounce_ms)
            auto = params.get("auto", self.auto)
            mode = params.get("output_mode", self.output_mode)
            terms = params.get("protected_terms", self.terms)
            if not isinstance(terms, (list,tuple)) or len(terms)>256:
                raise ProviderError("invalid_params")
            terms = tuple(sorted({string(t,limit=256) for t in terms},key=lambda t:(-len(t),t)))
            if mode not in ("separate", "replace"):
                raise ProviderError("invalid_params")
            if type(debounce) is not int or not 0 <= debounce <= 60000 or type(auto) is not bool:
                raise ProviderError("invalid_params")
            settings = (profile, context, debounce, auto, mode, terms)
            if settings != (self.profile, self.context, self.debounce_ms, self.auto, self.output_mode, self.terms):
                self._cancel(lambda j: True, "profile_changed")
                self.profile, self.context, self.debounce_ms, self.auto, self.output_mode, self.terms = settings
                self.generation += 1
                self.submitted.clear()
            return {"profile_generation":str(self.generation), "target_lang":profile.target_lang}

    def _queue(self, unit, manual, delay=0, context=None):
        if self.closed:
            raise ProviderError("service_closed")
        if len(unit.source)>65536 or len(unit.parts)>1024:
            raise ProviderError("unit_limit")
        if not self.profile:
            raise ProviderError("not_configured")
        ctx = self.context if context is None else context
        for j in self.jobs.values():
            if j.unit == unit and j.context == ctx:
                if manual:
                    j.manual, j.ready = True, time.monotonic()
                    self.cv.notify_all()
                return j.id
        if sum(not j.started for j in self.jobs.values()) >= self.queue_limit:
            raise ProviderError("queue_full")
        self.next_id += 1
        now = time.monotonic()
        j = Job(f"job-{self.next_id}", self.scope, str(self.generation), self.profile, unit, ctx, self.terms, manual,
                now+delay, now+self.profile.max_job_seconds, threading.Event())
        self.jobs[j.id] = j
        self._event("queued", j)
        self.cv.notify_all()
        return j.id

    def _groups(self):
        pending = []
        prior = None
        for key, node in self.nodes.items():
            # A named paragraph is the producer's explicit continuation boundary.
            whole = (node.paragraph and len(node.units)==1 and
                     all(p.field.endswith("text") for p in node.units[0].parts))
            group = (node.paragraph, node.lang) if whole else None
            if pending and (group is None or group != prior):
                yield Unit(tuple(pending))
                pending = []
            if group:
                pending.extend(node.units[0].parts)
            else:
                yield from node.units
            prior = group
        if pending:
            yield Unit(tuple(pending))

    def observe(self, p):
        scope = (string(p.get("session"), limit=256), counter(p.get("epoch")))
        raw = p.get("nodes", [])
        deleted = p.get("deleted", [])
        if not isinstance(raw,list) or not isinstance(deleted,list) or len(raw)+len(deleted)>4096:
            raise ProviderError("invalid_params")
        updates = {}
        for n in raw:
            if not isinstance(n,dict):
                raise ProviderError("invalid_node")
            key = string(n.get("node_id"), limit=256)
            if key in updates:
                raise ProviderError("duplicate_node")
            kind = n.get("kind", n.get("type","text"))
            line = n.get("paragraph_id", n.get("logical_line_id",""))
            if kind not in ("text","span","style") or n.get("title") or n.get("role") in ("status","column"):
                line = ""
            updates[key] = Node(counter(n.get("node_revision")),tuple(display_units(n)),
                                string(line,limit=256,empty=True), string(n.get("lang",""),limit=64,empty=True),
                                kind=="status" or n.get("role")=="status")
        deleted = {string(k,limit=256) for k in deleted}
        if deleted & updates.keys():
            raise ProviderError("invalid_params")
        visible = p.get("visible")
        if type(visible) is bool:
            visible = list(updates) if visible else []
        if visible is not None:
            if not isinstance(visible,list) or len(visible)>4096:
                raise ProviderError("invalid_params")
            visible = {string(k,limit=256) for k in visible}
        stable = p.get("stable")
        if stable is not None and type(stable) is not bool and stable not in ("input","key","page","printw","timed"):
            raise ProviderError("invalid_params")
        with self.cv:
            if self.scope and scope[0]==self.scope[0] and int(scope[1])<int(self.scope[1]):
                raise ProviderError("stale_epoch")
            reset = scope!=self.scope
            old = {} if reset else self.nodes
            manual = {} if reset else dict(self.manual_sources)
            removed = {} if reset else dict(self.deleted)
            nodes = {k:v for k,v in old.items() if k not in deleted}
            changed = set(deleted)
            for key in deleted:
                if key in old:
                    removed[key] = (old[key].revision, hash(old[key]))
                elif key in manual:
                    removed[key] = (manual[key][0], None)
                else:
                    removed.setdefault(key, (None, None))
                manual.pop(key, None)
            for k,v in updates.items():
                if k in removed:
                    revision, fingerprint = removed[k]
                    if revision is not None and (int(v.revision) < int(revision) or
                                                 (v.revision == revision and hash(v) != fingerprint)):
                        raise ProviderError("stale_revision")
                    del removed[k]
                prior_manual = manual.pop(k, None)
                if prior_manual and int(v.revision) < int(prior_manual[0]):
                    raise ProviderError("stale_revision")
                prev = old.get(k)
                if prev and (int(v.revision)<int(prev.revision) or (v.revision==prev.revision and v!=prev)):
                    raise ProviderError("stale_revision")
                if v!=prev:
                    changed.add(k)
                nodes[k]=v
            if len(nodes)>4096 or sum(len(p.text) for n in nodes.values() for u in n.units for p in u.parts)>1048576:
                raise ProviderError("document_limit")
            if nodes.keys() == updates.keys():
                nodes = updates  # A full public snapshot supplies the display order.
            if len(removed) > 8192:
                removed = dict(list(removed.items())[-8192:])
            if reset:
                self.submitted.clear()
                self.visible.clear()
            self.scope,self.nodes=scope,nodes
            self.manual_sources=manual
            self.deleted=removed
            if stable is not None or reset or changed:
                self.stable=bool(stable)
            self.visible=(visible if visible is not None else self.visible) & nodes.keys()
            groups=list(self._groups())
            live=set(groups)
            self.submitted.intersection_update(live)
            self._cancel(lambda j: reset or any(k in changed for k,_ in j.unit.refs)
                         or (any(k in nodes for k,_ in j.unit.refs) and j.unit not in live), "display_changed")
            ids, overflow = [], 0
            if self.profile and self.auto:
                for unit in groups:
                    refs=[k for k,_ in unit.refs]
                    if not unit.natural or not any(k in self.visible for k in refs) or unit in self.submitted:
                        continue
                    if all((nodes[k].lang or self.profile.source_lang).casefold()==self.profile.target_lang.casefold() for k in refs):
                        continue
                    status=all(nodes[k].status for k in refs)
                    if not self.stable and not status:
                        continue
                    try:
                        ids.append(self._queue(unit, False, 0 if self.stable else self.debounce_ms/1000))
                    except ProviderError as exc:
                        if exc.code!="queue_full": raise
                        overflow+=1
                        continue
                    self.submitted.add(unit)
            self.cv.notify_all()
            return {"job_ids":ids,"queue_full":overflow,"profile_generation":str(self.generation)}

    def submit(self,p):
        target=p.get("target")
        if not isinstance(target,dict):
            raise ProviderError("invalid_target")
        scope=(string(target.get("session"),limit=256),counter(target.get("epoch")))
        key=string(target.get("node_id"),limit=256)
        rev=counter(target.get("node_revision"))
        with self.cv:
            if self.scope is not None and self.scope!=scope:
                raise ProviderError("stale_target")
            node=self.nodes.get(key)
            if key in self.deleted or (node and node.revision!=rev):
                raise ProviderError("stale_target")
            context=string(p.get("context",self.context), empty=True)
            if node:
                choices=[u for u in self._groups() if (key,rev) in u.refs]
                if "source_refs" in p:
                    choices=[u for u in choices if ref_list(u)==p["source_refs"]]
                if "source_text" in p:
                    choices=[u for u in choices if u.source==p["source_text"]]
                index=p.get("unit_index",0)
                if type(index) is not int or not 0<=index<len(choices):
                    raise ProviderError("invalid_target")
                unit=choices[index]
            elif "source_text" in p and "source_refs" not in p:
                text=string(p["source_text"])
                digest = hashlib.sha256(text.encode("utf-8")).digest()
                previous = self.manual_sources.get(key)
                if previous and (int(rev) < int(previous[0]) or
                                 (rev == previous[0] and digest != previous[1])):
                    raise ProviderError("stale_target")
                if previous is None and len(self.manual_sources) >= 4096:
                    raise ProviderError("document_limit")
                unit=Unit((Part(key,rev,"text",text),))
            else:
                raise ProviderError("invalid_target")
            if self.scope is None:
                self.scope=scope
            if node is None:
                if previous and rev != previous[0]:
                    self._cancel(lambda j: (key, previous[0]) in j.unit.refs, "display_changed")
                self.manual_sources[key] = (rev, digest)
            return {"job_id":self._queue(unit,True,context=context)}

    def cancel(self,p):
        with self.cv:
            if "job_id" in p:
                job_id=string(p["job_id"],limit=256)
                ids=self._cancel(lambda j:j.id==job_id,"requested")
            elif isinstance(p.get("target"),dict):
                t=p["target"]
                scope=(string(t.get("session"),limit=256),counter(t.get("epoch")))
                key=string(t.get("node_id"),limit=256)
                rev=counter(t.get("node_revision"))
                ids=self._cancel(lambda j:j.scope==scope and (key,rev) in j.unit.refs,"requested")
            elif "profile_generation" in p:
                generation = counter(p["profile_generation"])
                ids = self._cancel(lambda j: j.generation == generation, "requested")
            else:
                raise ProviderError("invalid_params")
            return {"cancelled":ids}

    def status(self):
        with self.cv:
            return {"profile_generation":str(self.generation),"configured":self.profile is not None,
                    "queued":sum(not j.started for j in self.jobs.values()),"busy_workers":self.busy,
                    "workers":self.workers,"queue_limit":self.queue_limit,"cache_entries":len(self.cache),
                    "cache_limit":self.cache_limit,"closed":self.closed,"last_error":self.last_error,
                    "source_lang": self.profile.source_lang if self.profile else None,
                    "target_lang": self.profile.target_lang if self.profile else None,
                    "output_mode":self.output_mode}

    def close(self):
        with self.cv:
            self.closed=True
            self._cancel(lambda j:True,"shutdown")
            self.cv.notify_all()
            return {"closed":True}

    def _deadlines(self):
        with self.cv:
            while not self.closed:
                now=time.monotonic()
                for job in list(self.jobs.values()):
                    if job.deadline<=now:
                        self._finish(job,"failed",error={"code":"deadline_exceeded"})
                earliest=min((j.deadline for j in self.jobs.values()),default=None)
                self.cv.wait(None if earliest is None else max(0,earliest-time.monotonic()))

    def _take(self):
        with self.cv:
            while not self.closed:
                now=time.monotonic()
                pending=[j for j in self.jobs.values() if not j.started]
                eligible=[j for j in pending if j.ready<=now<j.deadline]
                if eligible:
                    job=min(eligible,key=lambda j:(not j.manual,not any(k in self.visible for k,_ in j.unit.refs)))
                    job.started=True
                    self.busy+=1
                    self._event("started",job)
                    return job
                wake=min((j.ready for j in pending if j.ready>now),default=None)
                self.cv.wait(None if wake is None else max(0,wake-now))
            return None

    def _worker(self):
        while (job:=self._take()) is not None:
            try:
                self._translate(job)
            except Exception as exc:
                with self.cv:
                    if job.id in self.jobs:
                        code=exc.code if isinstance(exc,ProviderError) else "translation_failed"
                        self._finish(job,"failed",error={"code":code})
            finally:
                with self.cv:
                    self.busy-=1
                    self.cv.notify_all()

    def _translate(self,job):
        protected=Protected(job.unit,job.terms)
        parts=job.unit.parts
        material=[job.profile.fingerprint(), job.context, job.terms, protected.text, [(p.text,p.literal) for p in parts]]
        key=hashlib.sha256(json.dumps(material,ensure_ascii=False,separators=(",",":")).encode()).digest()
        with self.cv:
            if job.id not in self.jobs:
                return
            texts=self.cache.get(key)
            if texts is not None:
                self.cache.move_to_end(key)
        hit=texts is not None
        if not hit:
            text=self.translate(job.profile,protected.text,job.context,job.deadline,job.cancel)
            texts=protected.restore(text)
        with self.cv:
            if job.id not in self.jobs:
                return
            if time.monotonic()>=job.deadline:
                self._finish(job,"failed",error={"code":"deadline_exceeded"})
                return
            if self.cache_limit and not hit:
                self.cache[key]=texts
                while len(self.cache)>self.cache_limit:
                    self.cache.popitem(last=False)
            overlay=[dict(node_id=p.node_id,node_revision=p.revision,field=p.field,text=t) for p,t in zip(parts,texts)]
            self._finish(job,"result",source_text=job.unit.source,translated_text="".join(texts),
                         target_lang=job.profile.target_lang,overlays=overlay,cached=hit)
