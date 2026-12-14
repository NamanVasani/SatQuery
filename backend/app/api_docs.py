"""Offline API explorer; avoids third-party Swagger scripts blocked by local CSP."""

import html
import secrets
from fastapi.responses import HTMLResponse


def api_docs(schema):
    """Render the self-hosted API docs page for the given OpenAPI schema."""
    nonce = secrets.token_urlsafe(24)
    options = "".join(
        f'<option value="{html.escape(method.upper()+" "+path)}">{html.escape(method.upper()+" "+path)}</option>'
        for path, methods in schema["paths"].items()
        for method in methods
        if method in ("get", "post")
    )
    body = (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>SatQuery local API</title>
<h1>SatQuery local API explorer</h1><p>Local service on port 8004. Health reports liveness; satellite, planner, model and map availability require their own checks. Requests use your configured provider allowance.</p>
<p><a href="/openapi.json">OpenAPI request and response schemas</a></p>
<form id="explorer"><label for="endpoint">Endpoint</label> <select id="endpoint">"""
        + options
        + '''</select>
<p><label>JSON body (see schemas)<br><textarea id="body" rows="12" cols="55">{}</textarea></label></p>
<button type="submit">Send local request</button><button type="button" id="cancel">Cancel</button></form><pre id="result" aria-live="polite"></pre>
<style nonce="'''
        + nonce
        + '''">body{font-family:system-ui,sans-serif;margin:1rem;max-width:60rem}textarea,select,input{max-width:100%;box-sizing:border-box}pre{white-space:pre-wrap;overflow-wrap:anywhere}button{margin:.25rem .25rem .25rem 0}</style>
<script nonce="'''
        + nonce
        + """">
let controller;
document.querySelector('#cancel').onclick=()=>controller?.abort();
document.querySelector('#explorer').onsubmit=async event=>{
 event.preventDefault();controller?.abort();controller=new AbortController();
 const [method,path]=document.querySelector('#endpoint').value.split(' ');
 const result=document.querySelector('#result');result.textContent='Requesting…';
 try {
  const init={method,signal:AbortSignal.any([controller.signal,AbortSignal.timeout(130000)])};
  if(method==='POST') {
   init.body=JSON.stringify(JSON.parse(document.querySelector('#body').value));init.headers={'Content-Type':'application/json'};
  }
  const response=await fetch(path,init);const type=response.headers.get('content-type')||'';
  result.textContent='HTTP '+response.status+'\\n'+(type.includes('json')?JSON.stringify(await response.json(),null,2):type.startsWith('image/')?'Image returned; use the application to inspect imagery and provenance.':await response.text());
 } catch(error) {result.textContent=error.message;}
};</script></html>"""
    )
    return HTMLResponse(
        body,
        headers={
            "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        },
    )
