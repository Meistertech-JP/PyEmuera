"""Read a wait, send 9 to quit the bundled sample, and shut down."""
import json
import subprocess
import sys

pyz, variant = sys.argv[1:]
with subprocess.Popen(
    [sys.executable, pyz, variant, "--jsonl-api"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
) as engine:
    try:
        def read():
            line = engine.stdout.readline()
            if not line:
                raise RuntimeError("Engine closed stdout")
            return json.loads(line)

        hello = read()
        if hello["type"] != "hello" or hello["protocol"] != "pyemuera.jsonl.1":
            raise RuntimeError(hello)

        def request(method, **params):
            engine.stdin.write(json.dumps({
                "protocol": hello["protocol"], "session": hello["session"],
                "id": method, "method": method, "params": params,
            }) + "\n")
            engine.stdin.flush()
            while (message := read()).get("id") != method:
                if message["type"] != "event":
                    raise RuntimeError(message)
            if not message["ok"]:
                raise RuntimeError(message["error"])
            return message["result"]

        wait = read()
        if wait.get("event") != "input_wait":
            raise RuntimeError(wait)
        state = request("get_state")
        print("phase:", state["phase"])
        print("choices:", len(request("get_choices")["choices"]))
        print("RESULT:", request("get_variable", name="RESULT")["variable"]["value"])
        request("input", revision=state["revision"], value={"type": "integer", "value": "9"})
        ended = read()
        if ended.get("event") != "session" or ended["phase"] != "exited":
            raise RuntimeError(ended)
        print("game phase:", ended["phase"])
        request("shutdown")
    finally:
        engine.stdin.close()
    if engine.wait():
        raise SystemExit(engine.returncode)
