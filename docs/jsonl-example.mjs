// Read a wait, send 9 to quit the bundled sample, and shut down.
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";

const [python, pyz, variant] = process.argv.slice(2);
const engine = spawn(python, [pyz, variant, "--jsonl-api"], {
  stdio: ["pipe", "pipe", "inherit"],
});
const closed = once(engine, "close");
engine.stdin.on("error", () => lines.close());
const lines = createInterface({ input: engine.stdout, crlfDelay: Infinity });
const iterator = lines[Symbol.asyncIterator]();

try {
  async function read() {
    const { done, value } = await iterator.next();
    if (done) throw new Error("Engine closed stdout");
    return JSON.parse(value);
  }

  const hello = await read();
  if (hello.type !== "hello" || hello.protocol !== "pyemuera.jsonl.1") {
    throw new Error(JSON.stringify(hello));
  }

  async function request(method, params = {}) {
    engine.stdin.write(JSON.stringify({
      protocol: hello.protocol, session: hello.session, id: method, method, params,
    }) + "\n");
    let message = await read();
    while (message.id !== method) {
      if (message.type !== "event") throw new Error(JSON.stringify(message));
      message = await read();
    }
    if (!message.ok) throw new Error(JSON.stringify(message.error));
    return message.result;
  }

  const wait = await read();
  if (wait.event !== "input_wait") throw new Error(JSON.stringify(wait));
  const state = await request("get_state");
  console.log("phase:", state.phase);
  console.log("choices:", (await request("get_choices")).choices.length);
  console.log("RESULT:", (await request("get_variable", { name: "RESULT" })).variable.value);
  await request("input", { revision: state.revision, value: { type: "integer", value: "9" } });
  const ended = await read();
  if (ended.event !== "session" || ended.phase !== "exited") {
    throw new Error(JSON.stringify(ended));
  }
  console.log("game phase:", ended.phase);
  await request("shutdown");
} finally {
  engine.stdin.end();
  lines.close();
  const [code, signal] = await closed;
  if (code !== 0) throw new Error(`PyEmuera exited with ${signal ?? code}`);
}
