"""Cards that outside assistants can draw from a tool's answer (MCP Apps, spec 2026-01-26).

One card so far: open tasks. It only shows what the tool already returned (no amounts), has no buttons, calls no tool
and loads nothing from the network. Assistants without card support ignore it and read the text answer.
"""

MIME = 'text/html;profile=mcp-app'
TASKS_URI = 'ui://studioos/open-tasks.html'

_TASKS_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Open tasks</title>
<style>
:root{color-scheme:light dark}
body{font:14px/1.4 system-ui,sans-serif;margin:0;padding:12px}
ul{list-style:none;margin:8px 0 0;padding:0}
li{border-top:1px solid #8884;padding:8px 0;overflow-wrap:anywhere}
small{display:block;opacity:.75}
.late{font-weight:600;color:#b3261e}
@media (prefers-color-scheme:dark){.late{color:#ffb4ab}}
</style></head><body>
<strong id="head">Open tasks</strong><ul id="list"></ul>
<script>
(function () {
  var send = function (m) { m.jsonrpc = '2.0'; window.parent.postMessage(m, '*'); };
  var line = function (parent, tag, text, cls) {
    var el = document.createElement(tag); el.textContent = text; if (cls) el.className = cls; parent.appendChild(el); return el;
  };
  var size = function () { send({method: 'ui/notifications/size-changed', params: {width: document.body.scrollWidth, height: document.body.scrollHeight}}); };
  var show = function (data) {
    var list = document.getElementById('list'), head = document.getElementById('head');
    list.textContent = '';
    if (!data || !data.tasks) { head.textContent = (data && data.note) || 'Nothing to show.'; size(); return; }
    head.textContent = data.total + (data.total === 1 ? ' open task' : ' open tasks') + (data.total > data.tasks.length ? ' (first ' + data.tasks.length + ')' : '');
    data.tasks.forEach(function (t) {
      var li = line(list, 'li', ''); line(li, 'span', t.title);
      line(li, 'small', [t.project, t.assignee, t.due_date && 'due ' + t.due_date, t.progress_percent + '%'].filter(Boolean).join(' · '));
      if (t.overdue) line(li, 'small', 'Overdue', 'late');
    });
    size();
  };
  window.addEventListener('message', function (e) {
    var m = e.data;
    if (e.source !== window.parent || !m || m.jsonrpc !== '2.0') return;
    if (m.id === 1 && m.result) send({method: 'ui/notifications/initialized', params: {}});
    else if (m.method === 'ui/notifications/tool-result') show(m.params && m.params.structuredContent);
    else if (m.method === 'ui/resource-teardown' && m.id !== undefined) send({id: m.id, result: {}});
  });
  send({id: 1, method: 'ui/initialize', params: {protocolVersion: '2026-01-26',
    clientInfo: {name: 'studioos-open-tasks', version: '1'}, appCapabilities: {availableDisplayModes: ['inline']}}});
})();
</script></body></html>
"""

CARDS = {TASKS_URI: ('open-tasks', 'Open tasks', _TASKS_HTML)}
