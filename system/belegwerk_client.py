#!/usr/bin/env python3
"""Call Belegwerk from a script.

Belegwerk is an HTTP MCP server on loopback. Script calls preserve exact
source bytes and avoid transcription when preparing statement evidence.

The handshake is required: initialize, keep the Mcp-Session-Id, send
notifications/initialized (it answers with an empty body), then call tools.
"""
import json, urllib.request

from door.profile import port


def door_url():
    """The Belegwerk's door on loopback, at the profile's services.door_port (Contract F)."""
    return f"http://127.0.0.1:{port('door_port')}/mcp"

class Door:
    def __init__(self, trace_id):
        self.trace = trace_id
        self.sid = None
        _, init = self._post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "aussagewerk-batch-fetch", "version": "0"}}})
        self.version = init["result"]["serverInfo"]["version"]
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, body):
        h = {"Content-Type": "application/json",
             "Accept": "application/json, text/event-stream"}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        req = urllib.request.Request(door_url(), data=json.dumps(body).encode(), headers=h)
        with urllib.request.urlopen(req, timeout=30) as r:
            if self.sid is None:
                self.sid = r.headers.get("Mcp-Session-Id")
            raw = r.read().decode()
        if not raw.strip():
            return self.sid, None
        for line in raw.splitlines():
            if line.startswith("data: "):
                raw = line[6:]
                break
        return self.sid, json.loads(raw)

    def call(self, tool, **args):
        # Every call carries the session's trace_id, including script-driven ones.
        # Calling Belegwerk from code changes who dials, not what the contract asks
        # for: its brief (instructions()) and its register discipline apply here
        # exactly as they do to an agent, and a script that skipped the trace_id
        # would silently punch holes in the register the notes are built from.
        args.setdefault("trace_id", self.trace)
        _, out = self._post({"jsonrpc": "2.0", "id": 99, "method": "tools/call",
                             "params": {"name": tool, "arguments": args}})
        if "error" in out:
            raise RuntimeError(out["error"])
        return json.loads(out["result"]["content"][0]["text"])
