/* Frappe AI Assistant: loads the chat widget and maps its requests to this app's whitelisted methods.
 *
 * The widget was written against a REST-style backend (POST /chat, GET /reports/<id> ...). Inside Frappe
 * those become /api/method/frappe_ai_assistant.api.<name>. The mapping lives here, in one place, so the
 * widget files stay unchanged.
 */
(function () {
  'use strict';
  if (window.__aiAssistantLoader) { return; }
  window.__aiAssistantLoader = true;

  var STATIC = '/assets/frappe_ai_assistant/js/ai_assistant';
  var API = '/api/method/frappe_ai_assistant.api.';
  var assetVersion = document.currentScript?.src ? new URL(document.currentScript.src).search : '';
  window.HR_AI_BASE = STATIC;

  function user() {
    if (window.frappe && frappe.session && frappe.session.user) { return frappe.session.user; }
    if (window.frappe && frappe.boot && frappe.boot.user && frappe.boot.user.name) { return frappe.boot.user.name; }
    return '';
  }

  function route(path, method) {
    var m;
    if (path === '/speech/config') { return API + 'speech_config'; }
    if (path === '/stt') { return API + 'transcribe'; }
    if (path === '/chat/welcome') { return API + 'welcome'; }
    if (path === '/chat/conversations') { return API + 'conversations'; }
    if (path === '/chat/history') { return API + 'conversation_history'; }
    if (path === '/chat/confirm') { return API + 'confirm'; }
    if (path === '/chat') { return API + 'chat'; }
    if (/^\/chat\/(record|create)-form\/choices$/.test(path)) { return API + 'record_form_choices'; }
    if (path === '/chat/record-form/records') { return API + 'record_form_records'; }
    if (/^\/chat\/(record|create)-form$/.test(path)) { return API + (method === 'GET' ? 'record_form_schema' : 'propose_record'); }
    if ((m = /^\/reports\/([0-9a-f]{32})$/.exec(path))) { return API + 'download_report?report_id=' + m[1]; }
    if ((m = /^\/pictures\/([0-9a-f]{32})$/.exec(path))) { return API + 'picture?picture_id=' + m[1]; }
    return null;
  }

  function serverMessage(data) {
    try {
      var list = JSON.parse(data._server_messages || '[]');
      var first = list.length ? JSON.parse(list[0]) : null;
      if (first && first.message) { return String(first.message).replace(/<[^>]*>/g, ''); }
    } catch (e) { /* fall through */ }
    return '';
  }

  function json(body, status) {
    return new Response(JSON.stringify(body), { status: status, headers: { 'Content-Type': 'application/json' } });
  }

  var realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    var url = typeof input === 'string' ? input : '';
    if (url.indexOf(STATIC + '/') !== 0 || /\.js(\?|$)/.test(url)) { return realFetch(input, init); }

    var rest = url.slice(STATIC.length);
    var q = rest.indexOf('?');
    var path = q < 0 ? rest : rest.slice(0, q);
    var query = q < 0 ? '' : rest.slice(q + 1);
    var method = ((init && init.method) || 'GET').toUpperCase();

    var target = route(path, method);
    if (!target) { return Promise.resolve(json({ detail: 'Unknown assistant request.' }, 404)); }
    if (query) { target += (target.indexOf('?') < 0 ? '?' : '&') + query; }

    var options = Object.assign({}, init || {});
    var headers = Object.assign({ Accept: 'application/json' }, options.headers || {});
    if (window.frappe && typeof frappe.csrf_token === 'string') { headers['X-Frappe-CSRF-Token'] = frappe.csrf_token; }
    options.headers = headers;
    options.credentials = 'same-origin';

    return realFetch(target, options).then(function (res) {
      var type = res.headers.get('Content-Type') || '';
      if (type.indexOf('application/json') < 0) { return res; }      // report or picture download
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (res.ok) { return json(data && 'message' in data ? data.message : data, res.status); }
        var text = serverMessage(data || {});
        return json({ detail: text || (data && data.exception) || 'Something went wrong.' }, res.status);
      });
    });
  };

  function start() {
    if (user() === 'Guest' || document.getElementById('ai-assistant-chat-script')) { return; }
    var s = document.createElement('script');
    s.id = 'ai-assistant-chat-script';
    s.src = STATIC + '/ai_chat.js' + assetVersion;
    s.async = true;
    s.onerror = function () { console.warn('AI Assistant: could not load ' + s.src); };
    document.head.appendChild(s);
  }

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', start); }
  else { start(); }
})();
