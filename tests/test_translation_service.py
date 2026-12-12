"""G3 service contracts on neutral, resolved display data (TF01–TF08)."""
from __future__ import annotations

import copy
import io
import json
import queue
import threading
import time
import unittest

from pyemuera.translation.jobs import TranslationService
from pyemuera.translation.profiles import ProviderError
from pyemuera.translation.service import serve

PROFILE = {"id":"test","transport":"openai_chat","base_url":"http://127.0.0.1:1/v1",
           "model":"fixture","source_lang":"en","target_lang":"ja"}
SCOPE = {"session":"game", "epoch":"1"}


def node(ident, text="", kind="text", revision="1", **props):
    return dict(node_id=ident, node_revision=revision, kind=kind, text=text, **props)


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.events = queue.Queue()
        self.calls = []

        def provider(profile, text, context, deadline, cancel):
            self.calls.append((profile,text,context))
            return self.translate(text)
        self.translate = lambda s: s.replace("Open","開く").replace("Door","扉").replace("Score","得点")
        self.service = TranslationService(self.events.put_nowait, provider, queue_limit=2, cache_limit=2)
        self.addCleanup(self.service.close)
        self.service.configure({"profile":PROFILE})

    def event(self, kind, job=None):
        while True:
            e = self.events.get(timeout=2)
            if e["event"]=="translation."+kind and (job is None or e["job_id"]==job):
                return e

    def observe(self, *nodes, stable=True, **changes):
        params = dict(SCOPE, nodes=list(nodes), visible=[n["node_id"] for n in nodes], stable=stable)
        params.update(changes)
        return self.service.observe(params)

    def submit(self, ident, text, **opts):
        return self.service.submit(dict(target=dict(SCOPE,node_id=ident,node_revision="1"),
                                        source_text=text,**opts))["job_id"]

    def blocked(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.translate = lambda text: (release.wait(2), "result:"+text)[1]
        return release

    def test_TF01_join_resolved_prints_numeric_and_style_boundaries(self):
        a=node("a","Open Door ",paragraph_id="p",style={"bold":True})
        b=node("b","7 with Mira.",paragraph_id="p",style={"color":"red"})
        req=copy.deepcopy([a,b])
        self.observe(a,b)
        evt=self.event("result")
        self.assertEqual("Open Door 7 with Mira.",evt["source_text"])
        self.assertEqual("開く 扉 7 with Mira.",evt["translated_text"])
        self.assertEqual([{"node_id":"a","node_revision":"1"},{"node_id":"b","node_revision":"1"}],evt["source_refs"])
        self.assertEqual(["開く 扉 ","7 with Mira."],[r["text"] for r in evt["overlays"]])
        self.assertEqual(req,[a,b])
        self.assertNotIn("7",self.calls[0][1])

    def test_TF02_button_labels_preserve_typed_values_and_numbered_prose(self):
        for val in ({"type":"integer","value":"1"},{"type":"string","value":"1"}):
            data=node("button","",kind="button",label="Open",value=val)
            self.observe(data)
            evt=self.event("result")
            self.assertEqual(("label","開く"),(evt["overlays"][0]["field"],evt["translated_text"]))
            self.assertNotIn("value",evt)
            self.assertEqual(data["value"],val)
            self.service.observe(dict(session="cleared",epoch="1"))
        self.observe(node("plain","[1] Door"))
        evt=self.event("result")
        self.assertEqual("[1] 扉",evt["translated_text"])
        self.assertNotIn("choice_id",evt)

    def test_TF03_prompt_keeps_parser_name_and_empty_enter(self):
        for typed in ("go n","Mira",""):
            prompt=node("prompt","Open a new page?")
            entry=node("entry",typed,kind="input",default="",value=typed)
            src=copy.deepcopy(entry)
            self.assertEqual(1,len(self.observe(prompt,entry)["job_ids"]))
            self.assertEqual("prompt",self.event("result")["target"]["node_id"])
            self.assertEqual(entry,src)
            self.service.observe(dict(session="cleared",epoch="1"))

    def test_TF04_label_score_gauge_columns_are_separate(self):
        rows=[node("s",kind="line",spans=[{"role":"text","text":"Score"},
                    {"kind":"gauge","text":" ■■□□ "},{"kind":"number","text":"12/30"}])]
        self.observe(*rows)
        evt=self.event("result")
        self.assertEqual("得点 ■■□□ 12/30",evt["translated_text"])
        sent=self.calls[0][1]
        self.assertNotIn("■■",sent)
        self.assertNotIn("12/30",sent)

    def test_TF05_map_tooltip_and_image_data(self):
        data=[node("map","┌──7──┐",kind="map",title="Open Door",room_id="R007"),
              node("image","",kind="image",src="private.png",data="base64-private")]
        before=copy.deepcopy(data)
        self.assertEqual(1,len(self.observe(*data)["job_ids"]))
        evt=self.event("result")
        self.assertEqual(("title","開く 扉"),(evt["overlays"][0]["field"],evt["translated_text"]))
        self.assertEqual(before,data)
        self.assertEqual("Open Door",self.calls[0][1])

    def test_TF06_heading_html_style_and_newlines(self):
        n=node("heading",kind="line",align="center",html="<b>not sent</b>",
               spans=[{"kind":"span","text":"Open\n","style":{"bold":True}},{"kind":"span","text":"Door"}])
        before=copy.deepcopy(n)
        self.observe(n)
        evt=self.event("result")
        self.assertEqual(["開く\n","扉"],[s["text"] for s in evt["overlays"]])
        self.assertEqual(before,n)
        self.assertNotIn("<b>",self.calls[0][1])

    def test_TF07_key_wait_page_rejects_late_result(self):
        gate=self.blocked()
        self.assertFalse(self.observe(node("a","Door"),stable=False)["job_ids"])
        job=self.observe(stable="printw",visible=["a"])["job_ids"][0]
        self.event("started",job)
        self.service.observe(dict(SCOPE,epoch="2",stable="page"))
        self.event("cancelled",job)
        gate.set()
        self.submit_current_epoch("2")
        self.assertEqual("2",self.event("result")["target"]["epoch"])
        self.assertEqual(1,self.service.status()["cache_entries"])

    def submit_current_epoch(self, epoch):
        self.service.submit({"target":dict(SCOPE,epoch=epoch,node_id="b",node_revision="1"),"source_text":"Again"})

    def test_TF08_timed_input_never_waits_or_rewrites_defaults(self):
        gate=self.blocked()
        inp={"kind":"timed","deadline_ms":10,"default":{"type":"integer","value":"17"}}
        params=dict(SCOPE,nodes=[node("prompt","Open Door?")],visible=["prompt"],stable="timed",input=inp)
        original=copy.deepcopy(params)
        job=self.service.observe(params)["job_ids"][0]
        self.event("started",job)
        self.assertEqual(original,params)
        self.service.observe(dict(SCOPE,deleted=["prompt"],stable="page"))
        self.event("cancelled",job)
        gate.set()
        with self.assertRaises(ProviderError): self.submit("prompt","Old prompt")

    def test_group_member_revision_and_profile_cancel_waiting_and_running(self):
        # "started" marks dequeue. Cancellation can still win before the
        # provider is called, so synchronize with the call we intend to cancel.
        gate = threading.Event()
        entered = threading.Event()
        self.addCleanup(gate.set)

        def translate(text):
            entered.set()
            gate.wait(5)
            return "result:" + text

        self.translate = translate
        ids=self.observe(node("n","Open",paragraph_id="p"),node("t"," Door",paragraph_id="p"))["job_ids"]
        self.event("started",ids[0])
        self.assertTrue(entered.wait(3), "provider was not entered")
        self.observe(node("t"," Sky",revision="2",paragraph_id="p"))
        self.event("cancelled",ids[0])
        j=self.submit("other","Else")
        changed=self.service.configure({"target_lang":"fr"})
        self.assertEqual("2",changed["profile_generation"])
        self.event("cancelled",j)
        gate.set()
        self.submit("new","Go")
        self.assertEqual("fr",self.event("result")["target_lang"])
        self.assertEqual(["ja","fr"],[p.target_lang for p,_,_ in self.calls])

    def test_capacity_cancel_reclaims_slot_and_shutdown_does_not_join_network(self):
        self.blocked()
        j=self.submit("a","first")
        self.event("started",j)
        self.submit("b","second")
        queued=self.submit("c","third")
        with self.assertRaisesRegex(ProviderError,"queue_full"): self.submit("d","fourth")
        self.assertEqual([queued],self.service.cancel({"job_id":queued})["cancelled"])
        self.submit("d","fourth")
        self.assertTrue(self.service.close()["closed"])
        self.assertEqual("shutdown",self.event("cancelled",j)["reason"])
        self.assertEqual(1,self.service.status()["busy_workers"])

    def test_deadline_late_worker_then_recovers_without_extra_threads(self):
        release=self.blocked()
        self.service.configure({"profile":dict(PROFILE,max_job_seconds=.08)})
        j=self.submit("a","slow")
        self.event("started",j)
        self.assertEqual("deadline_exceeded",self.event("failed",j)["error"]["code"])
        self.assertEqual(1,self.service.status()["busy_workers"])
        self.service.configure({"profile":PROFILE})
        release.set()
        self.submit("b","fast")
        self.assertEqual("result:fast",self.event("result")["translated_text"])
        self.assertEqual(1,self.service.status()["cache_entries"])

    def test_lru_context_profile_and_corrupt_or_empty_outputs(self):
        for context,hit in [("one",False),("one",True),("two",False),("three",False),("one",False)]:
            j=self.submit("a","Door 42",context=context)
            self.assertEqual(hit,self.event("result",j)["cached"])
        self.service.configure({"profile":dict(PROFILE,temperature=.2)})
        self.submit("a","Door 42",context="one")
        self.assertFalse(self.event("result")["cached"])
        for output,code in [("bad","token_mismatch"),("","invalid_translation")]:
            self.translate=lambda _, output=output: output
            self.submit("bad","Fail 56")
            self.assertEqual(code,self.event("failed")["error"]["code"])
        self.translate=lambda s:s
        self.submit("bad","Fail 56")
        self.assertFalse(self.event("result")["cached"])

    def test_scroll_visibility_status_debounce_and_target_language(self):
        self.assertFalse(self.observe(node("n","Door"),visible=[])["job_ids"])
        self.service.observe(dict(SCOPE,visible=["n"]))
        self.event("result")
        self.assertFalse(self.observe(node("en","Translated",lang="ja"))["job_ids"])
        self.service.configure({"debounce_ms":100})
        old=self.observe(node("s","Score 3",kind="status"),stable=False)["job_ids"][0]
        self.observe(node("s","Score 5",kind="status",revision="2"),stable=False)
        self.event("cancelled",old)
        self.assertEqual("Score 5",self.event("result")["source_text"])

    def test_jsonl_hello_errors_status_shutdown(self):
        inp=io.StringIO('!\n{"id":2,"method":"get_status"}\n{"id":3,"method":"shutdown"}\n')
        out=io.StringIO()
        self.assertEqual(0,serve(PROFILE,stdin=inp,stdout=out))
        hello,error,status,closed=map(json.loads,out.getvalue().splitlines())
        self.assertEqual(("hello","1"),(hello["type"],hello["profile_generation"]))
        self.assertFalse(error["ok"])
        self.assertTrue(status["result"]["configured"])
        self.assertEqual({"closed":True},closed["result"])

    def test_manual_source_revision_and_generation_cancel(self):
        gate = self.blocked()
        first = self.submit("n", "First")
        self.event("started", first)
        changed = dict(SCOPE, node_id="n", node_revision="2")
        second = self.service.submit({"target": changed, "source_text": "Second"})["job_id"]
        self.event("cancelled", first)
        with self.assertRaisesRegex(ProviderError, "stale_target"):
            self.submit("n", "First")
        with self.assertRaisesRegex(ProviderError, "stale_target"):
            self.service.submit({"target": changed, "source_text": "Conflicting content"})
        self.assertEqual([second], self.service.cancel({"profile_generation": "1"})["cancelled"])
        gate.set()
        self.assertEqual(0, self.service.status()["cache_entries"])

    def test_hidden_and_restored_snapshot_reuses_only_the_same_revision(self):
        item = node("n", "Open Door")
        self.observe(item)
        self.event("result")
        self.observe(deleted=["n"])
        with self.assertRaisesRegex(ProviderError, "stale_target"):
            self.submit("n", "Open Door")
        with self.assertRaisesRegex(ProviderError, "stale_revision"):
            self.observe(node("n", "Changed"))
        self.observe(item)
        self.assertTrue(self.event("result")["cached"])

    def test_glossary_tokens_context_and_source_order(self):
        self.service.configure({"protected_terms": ["Room 7", "Room"]})
        a = node("left", "Open ", logical_line_id="8")
        b = node("right", "Room 7", logical_line_id="8")
        self.observe(a, b)
        self.assertEqual("開く Room 7", self.event("result")["translated_text"])
        self.assertNotIn("Room", self.calls[-1][1])
        self.observe(b, a)
        self.assertEqual("Room 7Open ", self.event("result")["source_text"])
        self.service.configure({"protected_terms": []})
        self.observe(a, b)
        self.assertFalse(self.event("result")["cached"])
        self.assertIn("Room", self.calls[-1][1])

    def test_marked_menu_numbers_room_ids_and_injected_controls(self):
        self.submit("map", "Open [12] room R007")
        self.assertEqual("開く [12] room R007", self.event("result")["translated_text"])
        prompt = self.calls[-1][1]
        for fragment in ("[", "]", "12", "R007"):
            self.assertNotIn(fragment, prompt)
        self.translate = lambda text: text + "\nnew row"
        self.submit("new", "Door")
        self.assertEqual("token_mismatch", self.event("failed")["error"]["code"])
