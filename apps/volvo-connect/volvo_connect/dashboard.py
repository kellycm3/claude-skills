"""Local web dashboard: http://127.0.0.1:<port>

Security model (it can unlock your car, so this matters):
* binds to 127.0.0.1 only - not reachable from your network;
* every /api call needs a random per-launch token sent in a custom header, so a
  malicious web page you visit can't forge a request (cross-site request forgery);
* the Host header must be 127.0.0.1/localhost, which blocks DNS-rebinding attacks;
* unlock / engine-start need a confirm() in the page as well.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .api import COMMANDS, SENSITIVE_COMMANDS, VolvoAPIError, explain_error
from .snapshot import collect, convert

CACHE_SECONDS = 60  # one snapshot is ~14 calls; the API allows 100/min


def serve(client, vin: str, units: str = "imperial", port: int = 8766) -> None:
    token = secrets.token_urlsafe(32)
    lock = threading.Lock()
    cache: dict = {"at": 0.0, "snap": None}
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    def snapshot(force: bool = False) -> dict:
        with lock:
            if force or not cache["snap"] or time.time() - cache["at"] > CACHE_SECONDS:
                cache["snap"] = collect(client, vin)
                cache["at"] = time.time()
            return cache["snap"]

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str = "application/json"):
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.send_header("cache-control", "no-store")
            self.send_header("x-content-type-options", "nosniff")
            self.send_header("content-security-policy",
                             "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj).encode())

        def _guard(self, api: bool) -> bool:
            if self.headers.get("host") not in allowed_hosts:
                self._send(421, b"bad host", "text/plain")
                return False
            if api and not secrets.compare_digest(self.headers.get("x-dashboard-token", ""), token):
                self._json(403, {"error": "missing or wrong dashboard token"})
                return False
            return True

        def do_GET(self):  # noqa: N802
            if self.path == "/":
                if self._guard(api=False):
                    page = PAGE.replace("__TOKEN__", token).replace("__UNITS__", units)
                    self._send(200, page.encode(), "text/html; charset=utf-8")
            elif self.path.startswith("/api/snapshot"):
                if self._guard(api=True):
                    snap = snapshot(force="force=1" in self.path)
                    self._json(200, _display(snap, units))
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):  # noqa: N802
            if not self.path.startswith("/api/command/"):
                return self._send(404, b"not found", "text/plain")
            if not self._guard(api=True):
                return
            name = self.path.rsplit("/", 1)[-1]
            if name not in COMMANDS:
                return self._json(400, {"error": f"unknown command {name}"})
            length = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            if name in SENSITIVE_COMMANDS and body.get("confirm") is not True:
                return self._json(400, {"error": f"{name} needs confirm=true"})
            try:
                res = client.command(vin, name, body.get("runtimeMinutes"))
                cache["at"] = 0  # next snapshot is fresh
                self._json(200, res)
            except VolvoAPIError as e:
                self._json(502, {"error": explain_error(e)})
            except ValueError as e:
                self._json(400, {"error": str(e)})

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Dashboard running at http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


def _display(snap: dict, units: str) -> dict:
    """Pre-convert units server-side so the page stays dumb."""
    d = snap["data"]

    def fmt(section, key):
        item = (d.get(section) or {}).get(key) or {}
        v, u = convert(item.get("value"), item.get("unit"), units)
        return f"{v} {u}".strip()

    det = d.get("details") or {}
    coords = ((d.get("location") or {}).get("geometry") or {}).get("coordinates") or []
    return {
        "title": f"{det.get('modelYear', '')} Volvo {(det.get('descriptions') or {}).get('model', '')}".strip(),
        "vin": snap["vin"],
        "fetched_at": snap["fetched_at"],
        "lock": ((d.get("doors") or {}).get("centralLock") or {}).get("value", "-"),
        "engine": ((d.get("engine_status") or {}).get("engineStatus") or {}).get("value", "-"),
        "tiles": [
            ["Fuel", fmt("fuel", "fuelAmount")],
            ["Range", fmt("statistics", "distanceToEmpty")],
            ["Odometer", fmt("odometer", "odometer")],
            ["Avg consumption", fmt("statistics", "averageFuelConsumption")],
            ["Trip A", fmt("statistics", "tripMeter1")],
            ["Service in", fmt("diagnostics", "distanceToService")],
        ],
        "location": coords[:2] if len(coords) >= 2 else None,
        "attention": snap["attention"],
        "errors": snap["errors"],
    }


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>XC90</title>
<style>
:root{--bg:#f6f6f4;--card:#fff;--ink:#141414;--mute:#6b6b6b;--line:#e4e4e0;--accent:#1c6bba;--warn:#b54708;--bad:#b42318;--ok:#067647}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--card:#1d1d1d;--ink:#f1f1f1;--mute:#a3a3a3;--line:#2e2e2e;--accent:#6aa9ec;--warn:#f79009;--bad:#f97066;--ok:#47cd89}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--ink)}
main{max-width:860px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:22px;margin:0}.sub{color:var(--mute);font-size:13px}
header{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;margin-bottom:18px}
.status{display:flex;gap:10px;margin-bottom:14px;flex-wrap:wrap}
.pill{padding:6px 12px;border-radius:999px;border:1px solid var(--line);background:var(--card);font-weight:600}
.pill.ok{color:var(--ok)}.pill.bad{color:var(--bad)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.tile .k{color:var(--mute);font-size:12px}.tile .v{font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}
section{margin-top:22px}h2{font-size:14px;text-transform:uppercase;letter-spacing:.04em;color:var(--mute);margin:0 0 8px}
ul{margin:0;padding-left:18px}.warn li{color:var(--warn)}.err li{color:var(--mute)}
.btns{display:flex;flex-wrap:wrap;gap:8px}
button{font:inherit;padding:9px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
button:hover{border-color:var(--accent)}button.danger{color:var(--bad)}button:disabled{opacity:.5;cursor:wait}
#msg{min-height:20px;margin-top:10px;font-size:14px}
a{color:var(--accent)}
</style></head><body><main>
<header><div><h1 id="title">Loading…</h1><div class="sub" id="sub"></div></div>
<button onclick="load(true)">Refresh</button></header>
<div class="status"><span class="pill" id="lock">–</span><span class="pill" id="engine">–</span></div>
<div class="grid" id="tiles"></div>
<section id="att"><h2>Needs attention</h2><ul class="warn" id="attl"></ul></section>
<section><h2>Location</h2><div id="loc" class="sub">–</div></section>
<section><h2>Controls</h2><div class="btns">
<button onclick="cmd('lock')">Lock</button>
<button class="danger" onclick="cmd('unlock')">Unlock</button>
<button onclick="cmd('climate-start')">Start climate</button>
<button onclick="cmd('climate-stop')">Stop climate</button>
<button class="danger" onclick="cmd('engine-start')">Start engine</button>
<button onclick="cmd('engine-stop')">Stop engine</button>
<button onclick="cmd('honk-flash')">Honk + flash</button>
</div><div id="msg" class="sub"></div></section>
<section id="errs" hidden><h2>Unavailable</h2><ul class="err" id="errl"></ul></section>
</main><script>
const TOKEN="__TOKEN__";const H={"x-dashboard-token":TOKEN};
const $=id=>document.getElementById(id);
function esc(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
async function load(force){
  $("sub").textContent="Fetching…";
  try{
    const r=await fetch("/api/snapshot"+(force?"?force=1":""),{headers:H});const s=await r.json();
    if(!r.ok)throw new Error(s.error||r.status);
    $("title").textContent=s.title||"Volvo";
    $("sub").textContent="VIN "+s.vin+" · updated "+new Date(s.fetched_at).toLocaleTimeString();
    $("lock").textContent=s.lock==="LOCKED"?"Locked":s.lock==="UNLOCKED"?"Unlocked":"Lock: "+s.lock;
    $("lock").className="pill "+(s.lock==="LOCKED"?"ok":s.lock==="UNLOCKED"?"bad":"");
    $("engine").textContent="Engine "+String(s.engine).toLowerCase();
    $("tiles").innerHTML=s.tiles.map(([k,v])=>`<div class="tile"><div class="k">${esc(k)}</div><div class="v">${esc(v||"–")}</div></div>`).join("");
    $("attl").innerHTML=s.attention.length?s.attention.map(a=>`<li>${esc(a)}</li>`).join(""):"<li style='color:var(--ok)'>All clear</li>";
    if(s.location){const[lon,lat]=s.location;$("loc").innerHTML=`${lat.toFixed(5)}, ${lon.toFixed(5)} · <a target="_blank" rel="noopener" href="https://maps.google.com/?q=${lat},${lon}">Open map</a>`}
    const e=Object.entries(s.errors);$("errs").hidden=!e.length;$("errl").innerHTML=e.map(([k,v])=>`<li>${esc(k)}: ${esc(v)}</li>`).join("");
  }catch(err){$("sub").textContent="Error: "+err.message}
}
async function cmd(name){
  const body={};
  if(name==="unlock"&&!confirm("Unlock the car?"))return;
  if(name==="engine-start"){
    const m=prompt("Run engine for how many minutes? (1-15)","10");if(m===null)return;
    body.runtimeMinutes=Math.max(1,Math.min(15,parseInt(m,10)||10));
    if(!confirm(`Start the engine for ${body.runtimeMinutes} min? Make sure the car is outdoors.`))return;
  }
  if(name==="unlock"||name==="engine-start")body.confirm=true;
  document.querySelectorAll("button").forEach(b=>b.disabled=true);$("msg").textContent="Sending "+name+"…";
  try{
    const r=await fetch("/api/command/"+name,{method:"POST",headers:{...H,"content-type":"application/json"},body:JSON.stringify(body)});
    const s=await r.json();$("msg").textContent=r.ok?`${name}: ${s.invokeStatus}${s.message?" – "+s.message:""}`:`${name} failed: ${s.error}`;
    if(r.ok)setTimeout(()=>load(true),4000);
  }catch(err){$("msg").textContent="Error: "+err.message}
  finally{document.querySelectorAll("button").forEach(b=>b.disabled=false)}
}
load(false);setInterval(()=>load(false),120000);
</script></body></html>"""
