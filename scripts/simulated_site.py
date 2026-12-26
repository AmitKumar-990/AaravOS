"""Offline planner fixture. Real QML, approvals, project publication and Edge."""

import json
import sys
from unittest.mock import patch
import httpx
from ui_latency import run
from core.routing import Router


def simulate(req):
    assert req.url.host == "openrouter.ai"
    html = '<meta name="viewport" content="width=device-width"><output id="display"></output><div></div><script src="fixture.js"></script>'
    js = """
let input="";
for (const key of "0123456789+-=") {
 const b=document.createElement("button");
 b.textContent=key;
 b.onclick=()=>{
   if(key!=="=") input+=key;
   else {
      const [a,b]=input.split(/[+-]/).map(Number);
      document.querySelector("output").value=input.includes("+")?a+b:a-b;
   }
 };
 document.querySelector("div").append(b);
}"""
    files = {"index.html": html, "fixture.js": js}
    reply = json.dumps(
        {
            "reply": "Synthetic browser fixture only",
            "steps": [
                {"action": "project", "payload": "fixture\n" + json.dumps(files)},
                {"action": "calculator-test", "payload": "fixture/index.html"},
            ],
        }
    )
    data = json.dumps({"choices": [{"delta": {"content": reply}}]})
    return httpx.Response(200, text="data: " + data + "\n\ndata: [DONE]\n")


def fake(provider):
    return "synthetic" if provider == "openrouter" else ""


if __name__ == "__main__":
    sys.argv = ["simulated_site.py", "--coding"]
    with (
        patch("core.engine.credential", fake),
        patch("main.credential", fake),
        patch("core.engine.Router", lambda: Router(httpx.MockTransport(simulate))),
    ):
        run()
