"""A09 fixed offline HTTP fixtures; no request may leave loopback."""
import json
import os
import queue
import socket
import threading
import time
import unittest
from dataclasses import FrozenInstanceError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from pyemuera.translation.profiles import ProviderError, parse_profile
from pyemuera.translation.providers import DEEPL_BYTES, probe, translate


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.requests = []
        self.answers = []
        self.base = f"http://127.0.0.1:{self.server_port}"
        self.worker = threading.Thread(target=self.serve_forever, kwargs={"poll_interval":0.01}, daemon=True)
        self.worker.start()

    def close(self):
        self.shutdown()
        self.worker.join()
        self.server_close()


class Handler(BaseHTTPRequestHandler):
    def reply(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        body = json.loads(raw) if raw else None
        self.server.requests.append((self.path, self.headers.get("Authorization"), body, len(raw)))
        answer = self.server.answers.pop(0) if self.server.answers else None
        if answer is None:
            if self.path.endswith("/translate"):
                answer = (200, {"translations":[{"text":t} for t in body["text"]]}, {})
            else:
                answer = (200, completion("translated", "messages" in body), {})
        if answer == "disconnect":
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        if answer == "timeout":
            time.sleep(0.2)
            return
        code, data, headers = answer
        data = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        if "Content-Length" not in headers:
            self.send_header("Content-Length", str(len(data)))
        for k,v in headers.items():
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = reply

    def log_message(self, *args):
        pass


def completion(text, chat=True, reason="stop"):
    choice = {"index":0, "finish_reason":reason}
    if chat:
        choice["message"] = {"role":"assistant","content":text}
    else:
        choice["text"] = text
    return {"choices":[choice]}


class WireTest(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.addCleanup(self.server.close)
        env = patch.dict(os.environ, {"TEST_PROVIDER_KEY":"fixture-auth"})
        env.start()
        self.addCleanup(env.stop)

    def profile(self, transport="openai_chat", **settings):
        values = dict(id="fixture",transport=transport,base_url=self.server.base, model="fixture-model")
        if transport=="deepl":
            values["api_key_env"]="TEST_PROVIDER_KEY"
        values.update(settings)
        return parse_profile(values)

    def test_deepl_auth_order_context_languages_and_versions(self):
        p = self.profile("deepl",base_url=self.server.base+"/prefix/v2/",target_lang="en-US",glossary_id="g-id")
        self.assertEqual(translate(p,["風","空"],context="weather"),["風","空"])
        path,auth,body,_ = self.server.requests[0]
        self.assertEqual((path,auth),("/prefix/v2/translate","DeepL-Auth-Key fixture-auth"))
        self.assertEqual(body,{"text":["風","空"],"source_lang":"JA","target_lang":"EN-US",
                               "context":"weather","glossary_id":"g-id"})
        self.server.answers.append((200,[{"lang":"en","usable_as_source":True,"usable_as_target":False},
                                         {"lang":"en-US","usable_as_source":False,"usable_as_target":True}],{}))
        self.assertEqual(probe(p),{"source_languages":["en"],"target_languages":["en-US"]})
        self.assertEqual(self.server.requests[1][:2],("/prefix/v3/languages?resource=translate_text",auth))

    def test_deepl_actual_utf8_body_bound_small_batch_and_mapping(self):
        p = self.profile("deepl")
        inputs = ["引用符"+'"\\'*800+"空"*46000]+[str(i) for i in range(19)]
        self.assertEqual(translate(p,inputs),inputs)
        self.assertGreater(len(self.server.requests),2)
        for _,_,body,n in self.server.requests:
            self.assertLessEqual(n,DEEPL_BYTES)
            self.assertLessEqual(len(body["text"]),16)

    def test_deepl_count_and_status_shape(self):
        p = self.profile("deepl")
        self.server.answers.extend([(200,{"translations":[{"text":"one"}]},{}),
                                    (200,[{"lang":"en","usable_as_source":"false","usable_as_target":True}],{})])
        with self.assertRaisesRegex(ProviderError,"invalid_response"):
            translate(p,["one","two"])
        with self.assertRaisesRegex(ProviderError,"invalid_response"):
            probe(p)

    def test_chat_custom_base_current_parameter_and_no_secret_body(self):
        p=self.profile(base_url=self.server.base+"/tenant/v1/",api_key_env="TEST_PROVIDER_KEY",
                       max_completion_tokens=64,system_prompt="Translate {source_lang} > {target_lang}")
        self.assertEqual(translate(p,["sample"],context="weather"),["translated"])
        path,auth,body,_=self.server.requests[0]
        self.assertEqual((path,auth),("/tenant/v1/chat/completions","Bearer fixture-auth"))
        self.assertEqual(body,{"model":"fixture-model","max_completion_tokens":64,"messages":[
            {"role":"system","content":"Translate ja > en\nReference context:\nweather"},{"role":"user","content":"sample"}]})
        self.assertNotIn("fixture-auth",repr(p))

    def test_worker_reuses_local_transport_without_reusing_auth_or_body(self):
        from pyemuera.translation import providers
        profile = self.profile(api_key_env="TEST_PROVIDER_KEY")
        with patch.object(providers, "_transport", threading.local()), \
             patch.object(providers.request, "build_opener", wraps=providers.request.build_opener) as build, \
             patch.object(providers.request, "getproxies", side_effect=AssertionError("local proxy")):
            translate(profile, ["first"])
            with patch.dict(os.environ, {"TEST_PROVIDER_KEY": "replacement"}):
                translate(profile, ["second"])
            translate(self.profile(), ["third"])
            self.assertEqual(build.call_count, 1)
        self.assertEqual([r[1] for r in self.server.requests],
                         ["Bearer fixture-auth", "Bearer replacement", None])
        self.assertEqual([r[2]["messages"][-1]["content"] for r in self.server.requests],
                         ["first", "second", "third"])

    def test_transport_isolated_by_worker_and_proxy_policy(self):
        from pyemuera.translation import providers
        external = "https://example.invalid"
        proxy = {"https": "http://127.0.0.1:8888"}
        with patch.object(providers, "_transport", threading.local()), \
             patch.object(providers.request, "getproxies", side_effect=[{}, {}, proxy]):
            local = providers._opener(self.server.base)
            remote = providers._opener(external)
            self.assertIsNot(remote, local)
            self.assertIs(remote, providers._opener(external))
            self.assertIsNot(remote, providers._opener(external))
            self.assertIs(local, providers._opener(self.server.base))
            other = []
            t = threading.Thread(target=lambda: other.append(providers._opener(self.server.base)))
            t.start()
            t.join(5)
            self.assertEqual(len(other), 1)
            self.assertIsNot(local, other[0])

    def test_raw_plamo_templates(self):
        p=self.profile("openai_completions",max_tokens=32)
        self.assertEqual(translate(p,["風"]),["translated"])
        self.assertEqual(self.server.requests[0][0],"/v1/completions")
        self.assertEqual(self.server.requests[0][2],{
            "model":"fixture-model","temperature":0,"stop":["<|plamo:op|>"],"max_tokens":32,
            "prompt":"<|plamo:op|>dataset\ntranslation\n<|plamo:op|>input lang=Japanese\n風\n<|plamo:op|>output lang=English\n"})
        p=self.profile("openai_completions",prompt_profile="plamo3_translate",source_lang="en",target_lang="ja")
        translate(p,["wind"],context="weather")
        body=self.server.requests[-1][2]
        self.assertEqual(body["prompt"],"<|plamo:tag|>dataset<|plamo:msg|>translation"
                         "<|plamo:tag|>context<|plamo:msg|>weather"
                         "<|plamo:tag|>input<|plamo:key|>lang<|plamo:val|>en<|plamo:msg|>wind"
                         "<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>ja<|plamo:msg|>")
        self.assertEqual(body["stop"],["<|plamo:tag|>","<|plamo:bos|>"])

    def test_invalid_json_response_refusal_empty_and_truncation(self):
        refusal=completion(None)
        refusal["choices"][0]["message"]["refusal"]="sensitive diagnostic"
        for body,expected in [(b"broken","invalid_json"),({}, "invalid_response"),(refusal,"refusal"),
                              (completion("   "),"empty_output"),(completion("part",reason="length"),"truncated"),
                              (completion("",reason="content_filter"),"refusal")]:
            with self.subTest(expected=expected):
                self.server.answers.append((200,body,{}))
                with self.assertRaises(ProviderError) as caught:
                    translate(self.profile(),["sample"])
                self.assertEqual(caught.exception.code,expected)

    def test_terminal_http_errors_are_safe_and_not_replayed(self):
        cases=[(401,"bad","auth"),(403,"bad","auth"),(456,"bad","quota"),
               (429,"insufficient_quota","quota"),(404,"model_not_found","unsupported_model")]
        for status,api,expected in cases:
            with self.subTest(status=status):
                self.server.answers.append((status,{"error":{"code":api,"message":"fixture-auth"}},{}))
                start=len(self.server.requests)
                with self.assertRaises(ProviderError) as caught:
                    translate(self.profile(max_attempts=2),["sample"])
                self.assertEqual((caught.exception.code,caught.exception.status),(expected,status))
                self.assertNotIn("fixture-auth",str(caught.exception))
                self.assertEqual(len(self.server.requests)-start,1)

    def test_no_automatic_retry_then_opt_in_and_bounded(self):
        for status in (429,503):
            err=(status,{},{"Retry-After":"0"})
            self.server.answers.append(err)
            with self.assertRaises(ProviderError):
                translate(self.profile(),["sample"])
            self.server.answers.extend((err,(200,completion("ok"),{})))
            self.assertEqual(translate(self.profile(max_attempts=2),["sample"]),["ok"])
            self.server.answers.extend((err,err))
            with self.assertRaises(ProviderError):
                translate(self.profile(max_attempts=2),["sample"])
        self.assertEqual(len(self.server.requests),10)

    def test_disconnect_timeout_and_deadline_do_not_repost(self):
        p=self.profile(max_attempts=2,request_timeout_seconds=0.05)
        for answer,expected in (("timeout","timeout"),("disconnect","connection"),
                                ((429,{},{"Retry-After":"99"}),"rate_limit")):
            self.server.answers.append(answer)
            with self.assertRaises(ProviderError) as caught:
                translate(p,["hello"],deadline=time.monotonic()+0.5)
            self.assertEqual(caught.exception.code,expected)
        cancel=threading.Event()
        cancel.set()
        with self.assertRaisesRegex(ProviderError,"cancelled"):
            translate(p,["hello"],cancelled=cancel)
        with self.assertRaisesRegex(ProviderError,"deadline"):
            translate(p,["hello"],deadline=time.monotonic()-1)
        self.assertEqual(len(self.server.requests),3)

    def test_redirect_never_forwards_auth_or_text(self):
        other=Server()
        self.addCleanup(other.close)
        self.server.answers.extend((code,{},{"Location":other.base+"/other"}) for code in (301,302,307,308))
        for _ in range(4):
            with self.assertRaisesRegex(ProviderError,"redirect"):
                translate(self.profile(api_key_env="TEST_PROVIDER_KEY"),["private fixture"])
        self.assertFalse(other.requests)
        self.assertEqual(len(self.server.requests),4)

    def test_profile_is_immutable_and_cache_has_no_key(self):
        p=self.profile(api_key_env="TEST_PROVIDER_KEY")
        self.assertEqual(p.fingerprint(),self.profile(api_key_env="ANOTHER_ENV").fingerprint())
        self.assertNotEqual(p.fingerprint(),self.profile(temperature=0.1).fingerprint())
        self.assertNotEqual(p.fingerprint(),self.profile(system_prompt="simple").fingerprint())
        with self.assertRaises(FrozenInstanceError):
            p.target_lang="de"
        for opt in ({"api_key":"fixture-auth"},{"base_url":"https://u:k@example.org"},
                    {"base_url":"https://example.org/v1?key=fixture-auth"},{"max_attempts":3},
                    {"temperature":float("nan")},{"base_url":"http://example.org","api_key_env":"K"},
                    {"request_timeout_seconds":False},{"stop":"end"},{"max_tokens":8,"max_completion_tokens":8}):
            with self.assertRaisesRegex(ProviderError,"invalid_profile|insecure_auth"):
                self.profile(**opt)

    def test_lms_status_start_is_explicit_and_http_model_report_separate(self):
        p=self.profile("openai_completions",lms_start=True)
        models={"data":[{"id":"another-model"}]}
        self.server.answers.append((200,models,{}))
        with patch("pyemuera.translation.providers.shutil.which",return_value="lms") as _, \
             patch("pyemuera.translation.providers._lms",side_effect=[
                 (0,b'{"running":false}'),(0,b''),(0,b'{"running":true,"port":1234}')]) as cli:
            result=probe(p)
            self.assertTrue(result["lms_server_running"])
            self.assertTrue(result["http_ready"])
            self.assertFalse(result["model_available"])
            self.assertEqual([c.args[1] for c in cli.call_args_list],
                [["server","status","--json","--quiet"],["server","start","--port",str(self.server.server_port)],
                 ["server","status","--json","--quiet"]])
        self.server.answers.append((200,{"data":[{"id":"fixture-model"}]},{}))
        with patch("pyemuera.translation.providers.shutil.which",return_value=None):
            self.assertEqual(probe(p),{"lms_available":False,"http_ready":True,"model_available":True})
        self.assertTrue(all(r[0]=="/v1/models" for r in self.server.requests))

    def test_missing_key_rejected_before_network(self):
        with patch.dict(os.environ,clear=True):
            with self.assertRaisesRegex(ProviderError,"auth"):
                translate(self.profile(api_key_env="TEST_PROVIDER_KEY"),["sample"])
        self.assertFalse(self.server.requests)

    def test_incomplete_framing_rejects_even_valid_json_without_repost(self):
        data = json.dumps(completion("partial")).encode()
        self.server.answers.append((200, data, {"Content-Length": str(len(data) + 1)}))
        with self.assertRaisesRegex(ProviderError, "incomplete_response"):
            translate(self.profile(max_attempts=2), ["sample"])
        self.assertEqual(len(self.server.requests), 1)

    def test_plamo2_profile_language_names(self):
        p = self.profile("openai_completions", source_lang="fr", target_lang="ja",
                         language_names={"fr": "French"})
        translate(p, ["Vent"])
        self.assertIn("input lang=French\nVent\n", self.server.requests[0][2]["prompt"])
        with self.assertRaisesRegex(ProviderError, "invalid_profile"):
            self.profile("openai_completions", language_names={"fr": "French\nextra"})

    def test_real_job_adapter_observes_text_and_returns_node_revision(self):
        from pyemuera.translation.jobs import TranslationService
        from pyemuera.translation.service import _translate

        events = queue.Queue()
        service = TranslationService(events.put_nowait, _translate)
        self.addCleanup(service.close)
        service.configure({"profile": {"id": "fixture", "transport": "openai_chat",
                                       "base_url": self.server.base, "model": "fixture-model"}})
        service.observe({"session": "fixture", "epoch": "1", "visible": ["label"],
                         "nodes": [{"kind": "text", "node_id": "label", "node_revision": "4",
                                    "text": "風"}], "stable": True})
        while True:
            event = events.get(timeout=2)
            if event["event"] == "translation.result":
                break
            self.assertNotIn(event["event"], {"translation.failed", "translation.cancelled"})
        self.assertEqual(event["source_text"], "風")
        self.assertEqual(event["translated_text"], "translated")
        self.assertEqual(event["source_refs"], [{"node_id": "label", "node_revision": "4"}])
        self.assertEqual(self.server.requests[0][2]["messages"][-1], {"role": "user", "content": "風"})
