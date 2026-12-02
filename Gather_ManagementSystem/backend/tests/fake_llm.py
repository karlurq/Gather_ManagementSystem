"""A tiny fake AI server (OpenAI-style and Gemini-style) used only by the tests.

It makes tool calls the way a real model would, then answers from the tool results, so the
test proves that real database data flows through the assistant. Run: python tests/fake_llm.py 9100
"""
import json
import sys
from flask import Flask, request, jsonify

app = Flask(__name__)
LOG: list = []


def reply(message, finish="stop"):
    return jsonify({"id": "x", "object": "chat.completion", "created": 0, "model": "fake",
                    "choices": [{"index": 0, "finish_reason": finish, "message": message}]})


def tool_call(name, args, cid="call_1"):
    return reply({"role": "assistant", "content": None, "tool_calls": [
        {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}, "tool_calls")


@app.get("/log")
def log():
    return jsonify(LOG)


@app.delete("/log")
def clear_log():
    LOG.clear()
    return jsonify([])


def g_reply(*parts):
    return jsonify({"candidates": [{"content": {"role": "model", "parts": list(parts)}, "finishReason": "STOP"}]})


def g_error(code, status, message):
    return jsonify({"error": {"code": code, "status": status, "message": message}}), code


@app.post("/v1beta/models/<path:model_action>")
def gemini(model_action):
    body = request.get_json()
    key = request.headers.get("x-goog-api-key", "")
    if "bad" in key:
        return g_error(400, "INVALID_ARGUMENT", f"API key not valid. Please pass a valid API key. ({key})")
    if "quota" in key:
        return g_error(429, "RESOURCE_EXHAUSTED", "You exceeded your current quota.")
    if "nomodel" in key:
        return g_error(404, "NOT_FOUND", "models/x is not found.")
    for tool in body.get("tools", []):
        for fn in tool["functionDeclarations"]:
            if "parameters" in fn and not fn["parameters"].get("properties"):
                return g_error(400, "INVALID_ARGUMENT", "parameters.properties should be non-empty")
    contents = body["contents"]
    signed = any(p.get("thoughtSignature") == "SIG" for c in contents if c["role"] == "model" for p in c["parts"])
    LOG.append({"key": key, "model": model_action.split(":")[0], "key_in_url": b"key=" in request.query_string,
                "signature_returned": signed})
    last = contents[-1]["parts"][-1]
    if "functionResponse" in last:
        if not signed:
            return g_error(400, "INVALID_ARGUMENT", "Function call is missing a thought_signature")
        return g_reply({"text": "FROM_TOOL " + json.dumps(last["functionResponse"]["response"])[:1500]})
    text = last["text"].lower()
    system = body["systemInstruction"]["parts"][0]["text"]
    if system.startswith("You write event descriptions"):
        return g_reply({"text": "A calm, hands-on session for people who want to learn by doing."})
    if "problem" in text:
        return g_reply({"functionCall": {"name": "get_overview", "args": {}}, "thoughtSignature": "SIG"})
    if "create" in text:
        return g_reply({"functionCall": {"name": "propose_create_event", "args": {
            "title": "Gemini Party", "starts_at": "2030-06-01T18:00:00+08:00"}}, "thoughtSignature": "SIG"})
    return g_reply({"text": "OK"})


@app.post("/v1/chat/completions")
def completions():
    body = request.get_json()
    msgs = body["messages"]
    LOG.append({"system": msgs[0]["content"], "n": len(msgs), "has_tools": bool(body.get("tools"))})
    last = msgs[-1]
    if last["role"] == "tool":
        return reply({"role": "assistant", "content": "FROM_TOOL " + last["content"][:1500]})
    if msgs[0]["content"].startswith("You help people choose events"):
        # Event recommendations: answer with the shortlist in reverse order, so a test can see the AI's order win.
        data = json.loads(last["content"])
        picks = [{"id": e["id"], "reason": f"FAKE pick: {e['title']}"} for e in reversed(data["shortlist"])]
        return reply({"role": "assistant", "content": json.dumps({"picks": picks[: data["max_picks"]]})})
    text = last["content"].lower()
    if "describe" in text or msgs[0]["content"].startswith("You write event descriptions"):
        return reply({"role": "assistant", "content": "A calm, hands-on session for people who want to learn by doing."})
    if "problem" in text or "attention" in text:
        return tool_call("get_overview", {})
    if "create" in text:
        return tool_call("propose_create_event", {"title": "Launch Party", "starts_at": "2030-05-01T18:00:00+08:00", "venue": "Rooftop", "capacity": 50})
    if "bad" in text:
        return tool_call("propose_update_event", {"event_id": 999, "capacity": 5})
    return reply({"role": "assistant", "content": "ok"})


if __name__ == "__main__":
    app.run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 9100)
