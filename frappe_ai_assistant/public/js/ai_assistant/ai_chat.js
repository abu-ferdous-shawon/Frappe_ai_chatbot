(function () {
  'use strict';
  if (window.__hrAiChatLoaded) { return; }
  window.__hrAiChatLoaded = true;

  // Do not show the widget on Frappe's login page.
  if (window.frappe && frappe.session && frappe.session.user === 'Guest') { return; }

  var BASE = (typeof window.HR_AI_BASE === 'string' ? window.HR_AI_BASE : '/ai').replace(/\/+$/, '');
  var assetVersion = document.currentScript?.src ? new URL(document.currentScript.src).search : '';
  var DEV_EMPLOYEE = typeof window.HR_AI_DEV_EMPLOYEE === 'string' ? window.HR_AI_DEV_EMPLOYEE : '';
  var MAX_IMAGES = 3;
  var MAX_CHARS = 1000;

  var CSS = `
  :host { all: initial; }
  .root { --bg:#ffffff; --bot:#eef0f5; --text:#1d2330; --muted:#6b7385; --line:#e3e6ec;
          --accent:#2f5bea; --accent-text:#ffffff; --err-bg:#fdecec; --err:#a32020; }
  .root[data-theme="dark"] { --bg:#1a1d26; --bot:#252a38; --text:#e8eaf0; --muted:#98a0b3;
          --line:#2a2f3c; --accent:#6c8cff; --accent-text:#0e1220; --err-bg:#3a1c1c; --err:#ff9a9a;
          --voice-bg:#38323e; --voice-hover:#493f50; --voice-color:#f4edf6; }
  .root { position:fixed; right:20px; bottom:20px; z-index:1040; color:var(--text);
          font:14px/1.5 system-ui,-apple-system,"Segoe UI","Noto Sans Bengali","Nirmala UI",sans-serif; }
  * { box-sizing:border-box; }
  [hidden] { display:none !important; }
  button, textarea { font:inherit; color:inherit; }
  .fab { width:52px; height:52px; border-radius:50%; border:0; cursor:pointer; font-size:22px;
         background:var(--accent); color:var(--accent-text); box-shadow:0 4px 14px rgba(0,0,0,.25); }
  .panel { position:absolute; right:0; bottom:64px; width:380px; height:min(600px, calc(100vh - 110px));
           display:flex; flex-direction:column; background:var(--bg); border:1px solid var(--line);
           border-radius:14px; box-shadow:0 10px 30px rgba(0,0,0,.28); overflow:hidden; }
  header { display:flex; flex-wrap:wrap; align-items:center; gap:6px; padding:10px 12px; border-bottom:1px solid var(--line); }
  header h2 { margin:0; font-size:15px; flex:1; }
  header button { border:1px solid var(--line); background:var(--bg); border-radius:8px; padding:3px 9px; cursor:pointer; }
  .msgs { flex:1; overflow-y:auto; padding:12px; display:flex; flex-direction:column; gap:8px; }
  .welcome { padding:8px 12px; border-bottom:1px solid var(--line); background:var(--bot); }
  .welcome-notice { position:absolute; bottom:64px; right:0; width:max-content; max-width:min(280px, 85vw);
                    padding:8px 12px; border:1px solid var(--line); border-radius:10px; background:var(--bg);
                    box-shadow:0 4px 14px rgba(0,0,0,.15); overflow-wrap:anywhere; }
  .history { flex:1; overflow:auto; padding:12px; }
  .history button, .older { border:1px solid var(--line); border-radius:8px; background:var(--bg);
                            padding:7px 9px; cursor:pointer; }
  .history-entry { display:block; width:100%; margin-bottom:8px; text-align:left; overflow-wrap:anywhere; }
  .history-entry span { display:block; font-size:.85em; color:var(--muted); }
  .older { align-self:center; flex-shrink:0; font-size:.9em; }
  .msg { flex-shrink:0; max-width:86%; padding:8px 12px; border-radius:14px; white-space:pre-wrap; overflow-wrap:anywhere; }
  .msg.user { align-self:flex-end; background:var(--accent); color:var(--accent-text); border-bottom-right-radius:4px; }
  .msg.bot { align-self:flex-start; background:var(--bot); border-bottom-left-radius:4px; }
  .msg.bot:not(.typing) { max-width:100%; padding:11px 13px; border:1px solid var(--line); --reply-size:15px; }
  .msg.typing { color:var(--muted); font-style:italic; }
  .msg.error { align-self:center; background:var(--err-bg); color:var(--err); font-size:13px; max-width:94%; }
  .msg img { display:block; max-width:160px; max-height:120px; border-radius:8px; margin-bottom:6px; }
  .msg.bot img { max-width:240px; max-height:240px; margin:8px 0 2px; }
  .caption { font-size:12px; color:var(--muted); }
  .files { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
  .files button { border:1px solid var(--line); background:var(--bg); border-radius:8px; padding:4px 9px; cursor:pointer; }
  .mutation-card { margin-top:10px; padding:10px; border:1px solid var(--line, #d5dae4); border-radius:8px; }
  .mutation-field { margin-top:6px; font-size:.9em; }
  .mutation-status { margin-top:6px; font-size:.9em; }
  .debug-toggle, .chat-debug { color:var(--muted); font-size:.85em; }
  .debug-toggle { display:flex; align-items:center; }
  .chat-debug { margin-top:8px; }
  .chat-debug summary { cursor:pointer; }
  .chat-debug pre { max-height:16rem; overflow:auto; padding:8px; border:1px solid var(--line); border-radius:6px; }
  .thumbs { display:flex; gap:8px; padding:6px 12px 0; flex-wrap:wrap; }
  .thumb { position:relative; }
  .thumb img { height:48px; border-radius:6px; border:1px solid var(--line); display:block; }
  .thumb button { position:absolute; top:-7px; right:-7px; width:18px; height:18px; padding:0; border-radius:50%;
                  border:1px solid var(--line); background:var(--bg); font-size:11px; line-height:1; cursor:pointer; }
  .composer { display:flex; gap:6px; align-items:flex-end; padding:10px 12px; border-top:1px solid var(--line); }
  .composer textarea { flex:1; min-width:0; resize:none; max-height:110px; padding:8px 10px; border:1px solid var(--line);
                       border-radius:10px; background:var(--bg); }
  .composer button { border:1px solid var(--line); background:var(--bg); border-radius:10px; padding:8px 11px; cursor:pointer; }
  .composer button.send { background:var(--accent); color:var(--accent-text); border-color:var(--accent); }
  button:disabled { opacity:.5; cursor:not-allowed; }
  textarea:focus, button:focus-visible { outline:2px solid var(--accent); outline-offset:1px; }
  @media (max-width:480px) {
    .root { right:10px; bottom:10px; }
    .panel { position:fixed; right:0; left:0; bottom:0; top:0; width:auto; height:auto; border-radius:0; }
    .fab { position:relative; z-index:1; }
  }`;

  function el(tag, props, children) {
    var node = document.createElement(tag);
    Object.keys(props || {}).forEach(function (k) {
      if (k === 'text') { node.textContent = props[k]; }
      else if (k === 'class') { node.className = props[k]; }
      else { node.setAttribute(k, props[k]); }
    });
    (children || []).forEach(function (c) { node.appendChild(c); });
    return node;
  }

  function headers(extra) {
    var h = Object.assign({}, extra || {});
    if (DEV_EMPLOYEE) { h['X-Dev-Employee'] = DEV_EMPLOYEE; }   // ignored by the server unless dev mode
    return h;
  }

  var host = el('div', { id: 'hr-ai-chat-host' });
  var shadow = host.attachShadow({ mode: 'open' });
  shadow.appendChild(el('style', { text: CSS }));
  var chatUi = import(BASE + '/chat_message.js' + assetVersion).then(function (format) {
    format.installReplyStyles(shadow);
    return format;
  }).catch(function () { return null; });
  var replyRenderer = chatUi.then(function (format) { return format?.renderReply; });
  var createRecordUi, formLoadAttempts = 0;
  function loadCreateRecordUi() {
    if (!createRecordUi) {
      var retry = formLoadAttempts++ ? '?retry=' + Date.now() : '';
      createRecordUi = import(BASE + '/create_record_form.js' + retry).then(function (ui) {
        ui.installFormStyles(shadow);
        return ui;
      }).catch(function () {
        createRecordUi = null;
        return null;
      });
    }
    return createRecordUi;
  }

  var fab = el('button', { class: 'fab', type: 'button', 'aria-label': 'Open HR Assistant', title: 'HR Assistant', text: '💬' });
  var msgs = el('div', { class: 'msgs', 'aria-live': 'polite' });
  var welcomeSlot = el('div', { class: 'welcome', role: 'status', hidden: '' });
  var welcomeNotice = el('div', { class: 'welcome-notice', role: 'status', hidden: '' });
  var historyView = el('div', { class: 'history', 'aria-label': 'Conversation history', hidden: '' });
  var olderBtn = el('button', { class: 'older', type: 'button', text: 'Load older messages', hidden: '' });
  var thumbs = el('div', { class: 'thumbs', hidden: '' });
  var input = el('textarea', { rows: '1', maxlength: String(MAX_CHARS), 'aria-label': 'Your question',
                               placeholder: 'Type your question… (Enter to send)' });
  var attach = el('button', { type: 'button', title: 'Attach images (max 3)', 'aria-label': 'Attach images', text: '📎' });
  var file = el('input', { type: 'file', accept: 'image/*', multiple: '', hidden: '' });
  var sendBtn = el('button', { class: 'send', type: 'button', text: 'Send' });
  var newBtn = el('button', { type: 'button', text: 'New chat' });
  var historyBtn = el('button', { type: 'button', text: 'History', 'aria-expanded': 'false' });
  var closeBtn = el('button', { type: 'button', 'aria-label': 'Close', text: '✕' });
  var debugInput = el('input', { type: 'checkbox' });
  var debugToggle = el('label', { class: 'debug-toggle' }, [debugInput, document.createTextNode('Debug')]);
  debugToggle.hidden = !!DEV_EMPLOYEE;

  var composer = el('div', { class: 'composer' }, [attach, file, input, sendBtn]);
  var panel = el('section', { class: 'panel', role: 'dialog', 'aria-label': 'HR Assistant', hidden: '' }, [
    el('header', {}, [el('h2', { text: 'HR Assistant' }), debugToggle, historyBtn, newBtn, closeBtn]),
    welcomeSlot, msgs, historyView, thumbs, composer,
  ]);
  var root = el('div', { class: 'root' }, [panel, welcomeNotice, fab]);
  shadow.appendChild(root);

  // Frappe has keyboard shortcuts; keep typing inside the widget from reaching them.
  ['keydown', 'keyup', 'keypress'].forEach(function (t) {
    panel.addEventListener(t, function (e) { e.stopPropagation(); });
  });

  // ---- theme: follow Frappe's theme, else the system ----
  function applyTheme() {
    var t = document.documentElement.getAttribute('data-theme');
    var dark = t === 'dark' || (t !== 'light' && window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches);
    root.setAttribute('data-theme', dark ? 'dark' : 'light');
  }
  applyTheme();
  try {
    new MutationObserver(applyTheme).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  } catch (e) { /* theme stays as set */ }

  // ---- chat state ----
  var convId = null, busy = false, pending = [], voiceInput = null, chatVersion = 0;
  var restored = false, sessionExpired = false, olderBefore = null;
  var welcome = chatUi.then(function (format) {
    return format?.createWelcome({
      container: welcomeSlot, endpoint: BASE + '/chat/welcome', headers: headers, onSessionEnd: sessionEnded,
      onWelcome: announceWelcome,
    });
  });

  function scrollDown() { msgs.scrollTop = msgs.scrollHeight; }

  function confirmationHeaders() {
    var csrf = window.frappe && frappe.csrf_token;
    return headers(typeof csrf === 'string' ? { 'X-Frappe-CSRF-Token': csrf } : {});
  }

  function openCreateRecord(ui, draft) {
    ui.openCreateRecordForm({
      draft, messages: msgs, base: BASE, headers: confirmationHeaders,
      addMessage: function () { return addMsg('bot', ''); }, scroll: scrollDown,
      getConversation: function () { return convId; },
      setConversation: function (id) { convId = id; },
    });
  }

  function showWelcome() {
    welcome.then(function (greeting) { if (!sessionExpired) greeting?.show(); });
  }

  function announceWelcome(name, loginKey) {
    if (loginKey) {
      try {
        var key = 'frappe-ai-assistant-welcomed-login';
        if (window.localStorage.getItem(key) === loginKey) return;
        window.localStorage.setItem(key, loginKey);
      } catch (error) { /* The greeting still works when browser storage is unavailable. */ }
    }
    if (!panel.hidden) return;
    welcomeNotice.textContent = name ? 'Hi, ' + name + '!' : 'Welcome to your HR Assistant!';
    welcomeNotice.hidden = false;
    setTimeout(function () { welcomeNotice.hidden = true; }, 7000);
  }

  function messageNode(kind, content, images) {
    var div = el('div', { class: 'msg ' + kind });
    (images || []).forEach(function (im) {
      div.appendChild(el('img', { src: im.preview, alt: 'attached image' }));
    });
    div.appendChild(typeof content === 'string' ? document.createTextNode(content) : content);
    return div;
  }

  function addMsg(kind, content, images) {
    var div = messageNode(kind, content, images);
    msgs.appendChild(div);
    scrollDown();
    return div;
  }

  function addFiles(div, files) {
    var box = el('div', { class: 'files' });
    files.forEach(function (f) {
      var b = el('button', { type: 'button', text: '⬇ ' + f.name });
      b.addEventListener('click', function () { download(f); });
      box.appendChild(b);
    });
    div.appendChild(box);
  }

  async function download(f) {
    try {
      var res = await fetch(BASE + '/reports/' + encodeURIComponent(f.id),
                            { credentials: 'same-origin', headers: headers() });
      if (!res.ok) { addMsg('error', 'This report is no longer available. Please ask for it again.'); return; }
      var url = URL.createObjectURL(await res.blob());
      var a = document.createElement('a');
      a.href = url; a.download = f.name;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 10000);
    } catch (e) { addMsg('error', 'Could not download the report.'); }
  }

  async function showPictures(div, pictures) {
    for (var i = 0; i < pictures.length; i++) {
      var p = pictures[i];
      try {
        var res = await fetch(BASE + '/pictures/' + encodeURIComponent(p.id),
                              { credentials: 'same-origin', headers: headers() });
        if (!res.ok) { throw new Error('not available'); }
        div.appendChild(el('img', { src: URL.createObjectURL(await res.blob()), alt: p.caption || 'picture' }));
        if (p.caption) { div.appendChild(el('div', { class: 'caption', text: p.caption })); }
      } catch (e) {
        div.appendChild(document.createTextNode('\n(The picture could not be loaded.)'));
      }
    }
    scrollDown();
  }

  function setBusy(on) {
    busy = on;
    var locked = on || sessionExpired;
    sendBtn.disabled = locked || !!voiceInput?.active; input.disabled = locked; attach.disabled = locked;
    historyBtn.disabled = newBtn.disabled = olderBtn.disabled = locked;
    voiceInput?.setChatBusy(locked);
    if (!locked && !panel.hidden && !composer.hidden) { input.focus(); }
  }

  function autosize() {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 110) + 'px';
  }

  function setHistoryView(show) {
    historyView.hidden = !show;
    msgs.hidden = composer.hidden = show;
    thumbs.hidden = show || !pending.length;
    historyBtn.textContent = show ? 'Back to chat' : 'History';
    historyBtn.setAttribute('aria-expanded', String(show));
  }

  function resetChat() {
    chatVersion++;
    voiceInput?.cancel();
    convId = olderBefore = null;
    pending = []; renderThumbs();
    input.value = ''; autosize();
    olderBtn.hidden = true;
    msgs.replaceChildren(olderBtn);
    setHistoryView(false);
  }

  function sessionEnded() {
    if (sessionExpired) return;
    sessionExpired = true;
    resetChat();
    welcomeNotice.hidden = true;
    historyView.replaceChildren();
    welcome.then(function (greeting) { greeting?.reset(); });
    setBusy(false);
    addMsg('error', 'Your session has expired. Please refresh the page and sign in again.');
  }

  async function readHistory(path, params) {
    var query = new URLSearchParams(params).toString();
    var res = await fetch(BASE + path + (query ? '?' + query : ''), {
      credentials: 'same-origin', cache: 'no-store', headers: headers(),
    });
    if (res.status === 401 || res.status === 403) sessionEnded();
    if (!res.ok || sessionExpired) throw new Error('History unavailable');
    return res.json();
  }

  function historyMessages(turns, render) {
    var fragment = document.createDocumentFragment();
    for (var turn of turns) {
      if (turn.question) {
        var question = messageNode('user', turn.question);
        if (turn.image_count) {
          question.appendChild(el('div', { class: 'caption', text: 'Images attached: ' + turn.image_count }));
        }
        fragment.appendChild(question);
      }
      if (turn.answer) fragment.appendChild(messageNode('bot', render ? render(turn.answer) : turn.answer));
    }
    return fragment;
  }

  async function openConversation(id) {
    var data = await readHistory('/chat/history', { conversation_id: id });
    var render = await replyRenderer;
    if (sessionExpired) return;
    resetChat();
    convId = id;
    olderBefore = data.before;
    olderBtn.hidden = !olderBefore;
    msgs.appendChild(historyMessages(data.turns, render));
    scrollDown();
  }

  async function restoreLatest() {
    restored = true;
    setBusy(true);
    try {
      var data = await readHistory('/chat/conversations');
      if (data.conversations.length) await openConversation(data.conversations[0].id);
    } catch (error) {
      if (!sessionExpired) {
        restored = false;
        addMsg('error', 'Could not load your previous chat. Open History to try again.');
      }
    } finally { setBusy(false); }
  }

  async function loadConversations(before) {
    setBusy(true);
    try {
      var data = await readHistory('/chat/conversations', before ? { before: before } : {});
      if (!before) historyView.replaceChildren();
      if (!data.conversations.length && !before) historyView.textContent = 'No saved chats yet.';
      for (var chat of data.conversations) {
        var entry = el('button', { class: 'history-entry', type: 'button', text: chat.title || 'Chat' }, [
          el('span', { text: (chat.updated_at || '').slice(0, 16) }),
        ]);
        entry.addEventListener('click', async function (id) {
          if (busy || sessionExpired) return;
          setBusy(true);
          try { await openConversation(id); restored = true; }
          catch (error) {
            if (!sessionExpired) historyView.appendChild(el('p', { text: 'Could not open this chat. Try again.' }));
          } finally { setBusy(false); }
        }.bind(null, chat.id));
        historyView.appendChild(entry);
      }
      if (data.before) {
        var more = el('button', { type: 'button', text: 'Load older chats' });
        more.addEventListener('click', function () {
          if (!busy) loadConversations(data.before).then(function (loaded) { if (loaded) more.remove(); });
        });
        historyView.appendChild(more);
      }
      return true;
    } catch (error) {
      if (!sessionExpired) historyView.appendChild(el('p', { text: 'Could not load your chats. Try again.' }));
      return false;
    } finally { setBusy(false); }
  }

  async function loadOlderMessages() {
    if (busy || !olderBefore) return;
    setBusy(true);
    try {
      var data = await readHistory('/chat/history', { conversation_id: convId, before: olderBefore });
      var render = await replyRenderer;
      if (sessionExpired) return;
      var height = msgs.scrollHeight;
      var position = msgs.scrollTop;
      msgs.insertBefore(historyMessages(data.turns, render), olderBtn.nextSibling);
      olderBefore = data.before;
      olderBtn.hidden = !olderBefore;
      msgs.scrollTop = position + msgs.scrollHeight - height;
    } catch (error) {
      if (!sessionExpired) addMsg('error', 'Could not load older messages. Try again.');
    } finally { setBusy(false); }
  }

  // ---- images: shrink in the browser, keep until sent ----
  async function toJpeg(f) {
    var url = URL.createObjectURL(f);
    try {
      var img = await new Promise(function (ok, bad) {
        var i = new Image(); i.onload = function () { ok(i); }; i.onerror = function () { bad(new Error('bad image')); }; i.src = url;
      });
      var scale = Math.min(1, 1600 / Math.max(img.width, img.height));
      var c = document.createElement('canvas');
      c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
      var g = c.getContext('2d');
      g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height);
      g.drawImage(img, 0, 0, c.width, c.height);
      var dataUrl = c.toDataURL('image/jpeg', 0.85);
      return { mime_type: 'image/jpeg', data: dataUrl.split(',')[1], preview: dataUrl };
    } finally { URL.revokeObjectURL(url); }
  }

  async function addImages(files) {
    for (var i = 0; i < files.length; i++) {
      var f = files[i];
      if (pending.length >= MAX_IMAGES) { addMsg('error', 'You can attach up to ' + MAX_IMAGES + ' images.'); break; }
      if (!f.type || f.type.indexOf('image/') !== 0) { continue; }
      try { pending.push(await toJpeg(f)); }
      catch (e) { addMsg('error', 'One image could not be read.'); }
    }
    renderThumbs();
  }

  function renderThumbs() {
    thumbs.replaceChildren();
    pending.forEach(function (im, idx) {
      var x = el('button', { type: 'button', title: 'Remove', 'aria-label': 'Remove image', text: '✕' });
      x.addEventListener('click', function () { pending.splice(idx, 1); renderThumbs(); });
      thumbs.appendChild(el('div', { class: 'thumb' }, [el('img', { src: im.preview, alt: 'to send' }), x]));
    });
    thumbs.hidden = pending.length === 0;
  }

  function detail(data, fallback) {
    return data && typeof data.detail === 'string' ? data.detail : fallback;
  }

  async function send() {
    var text = input.value.trim();
    if (!text && pending.length) { text = 'Please look at the attached image.'; }
    if (!text || busy || sessionExpired || voiceInput?.active) { return; }

    var sending = pending;
    var debug = debugInput.checked && !debugToggle.hidden;
    var version = chatVersion;
    pending = []; renderThumbs();
    setBusy(true);
    addMsg('user', text, sending);
    input.value = ''; autosize();
    var typing = addMsg('bot typing', 'Thinking…');

    try {
      var res = await fetch(BASE + '/chat', {
        method: 'POST',
        credentials: 'same-origin',
        headers: headers({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          message: text, conversation_id: convId, guided_forms: true, debug: debug,
          images: sending.map(function (i) { return { mime_type: i.mime_type, data: i.data }; }),
        }),
      });
      var data = {};
      try { data = await res.json(); } catch (e) { /* not JSON */ }
      var render = res.ok ? await replyRenderer : null;
      var wantsCreateForm = res.ok && typeof data.form?.doctype === 'string';
      var formUi = wantsCreateForm ? await loadCreateRecordUi() : null;
      typing.remove();
      if (chatVersion !== version) {
        setBusy(false);
        return;
      }

      if (res.ok) {
        convId = data.conversation_id;
        restored = true;
        if (formUi) {
          setBusy(false);
          openCreateRecord(formUi, data.form);
          return;
        }
        if (wantsCreateForm) {
          addMsg('error', 'The create form could not load. Send “open the form” to retry.');
          setBusy(false);
          return;
        }
        var answer = data.answer || '';
        var div = addMsg('bot', render ? render(answer) : answer);
        if (data.confirmation) {
          try {
            var confirmation = await import(BASE + '/mutation_confirmation.js');
            confirmation.addConfirmation(div, data.confirmation, data.conversation_id, BASE + '/chat/confirm', confirmationHeaders);
            scrollDown();
          } catch (error) {
            addMsg('error', 'The confirmation card could not load. Start a new proposal.');
          }
        }
        if (data.files && data.files.length) { addFiles(div, data.files); }
        if (data.pictures && data.pictures.length) { showPictures(div, data.pictures); }
        if (data.debug) {
          div.appendChild(el('details', { class: 'chat-debug' }, [
            el('summary', { text: 'Debug details' }), el('pre', { text: JSON.stringify(data.debug, null, 2) }),
          ]));
        } else if (debug) {
          div.appendChild(el('div', { class: 'chat-debug', text: 'Debug details require the System Manager role.' }));
        }
        scrollDown();
      } else if (res.status === 401) {
        sessionEnded();
      } else if (res.status === 403) {
        addMsg('error', detail(data, 'Your account is not set up to use the assistant. Please contact HR.'));
      } else if (res.status === 413) {
        addMsg('error', 'An image is too large. Please try a smaller one.');
      } else if (res.status === 422) {
        addMsg('error', detail(data, 'Your message or image could not be accepted.'));
      } else if (res.status === 429) {
        addMsg('error', 'You are sending messages too fast. Please wait a moment.');
      } else if (res.status === 503) {
        addMsg('error', detail(data, 'The assistant is unavailable right now. Please try again.'));
      } else {
        addMsg('error', detail(data, 'Something went wrong. Please try again.'));
      }
    } catch (e) {
      typing.remove();
      if (chatVersion === version) addMsg('error', 'Cannot reach the assistant. Check your connection and try again.');
    }
    setBusy(false);
  }

  // ---- events ----
  function toggle(open) {
    panel.hidden = !open;
    fab.setAttribute('aria-label', open ? 'Close HR Assistant' : 'Open HR Assistant');
    if (open && !sessionExpired) {
      welcomeNotice.hidden = true;
      showWelcome();
      if (!restored && !busy) restoreLatest();
      else if (!composer.hidden) input.focus();
    }
    else { voiceInput?.cancel(); }
  }
  fab.addEventListener('click', function () { toggle(panel.hidden); });
  closeBtn.addEventListener('click', function () { toggle(false); });
  newBtn.addEventListener('click', function () { restored = true; resetChat(); input.focus(); });
  historyBtn.addEventListener('click', function () {
    var show = historyView.hidden;
    setHistoryView(show);
    if (show) {
      historyView.textContent = 'Loading your chats…';
      loadConversations();
    } else { input.focus(); }
  });
  olderBtn.addEventListener('click', loadOlderMessages);
  sendBtn.addEventListener('click', send);
  attach.addEventListener('click', function () { file.click(); });
  file.addEventListener('change', function (e) { addImages(Array.prototype.slice.call(e.target.files)); e.target.value = ''; });
  input.addEventListener('input', autosize);
  input.addEventListener('keydown', function (e) {
    // isComposing: do not send while a Bangla/IME word is still being composed
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  input.addEventListener('paste', function (e) {
    var items = (e.clipboardData && e.clipboardData.files) || [];
    var imgs = Array.prototype.filter.call(items, function (f) { return f.type.indexOf('image/') === 0; });
    if (imgs.length) { e.preventDefault(); addImages(imgs); }
  });

  document.body.appendChild(host);
  showWelcome();
  window.addEventListener('pagehide', function () { host.hidden = true; });
  window.addEventListener('pageshow', function (event) { if (event.persisted) window.location.reload(); });

  async function initVoiceInput() {
    try {
      var response = await fetch(BASE + '/speech/config', { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok || !(await response.json()).enabled) return;
      var speech = await import(BASE + '/voice_input.js' + assetVersion);
      voiceInput = speech.mountVoiceInput({
        styleRoot: shadow, before: sendBtn, input: input, endpoint: BASE + '/stt', headers: headers,
        onActiveChange: function (active) { sendBtn.disabled = sessionExpired || busy || active; },
        onError: function (message) { addMsg('error', message); },
      });
      voiceInput.setChatBusy(busy || sessionExpired);
    } catch (error) { /* Typing is available when speech setup fails. */ }
  }
  initVoiceInput();
})();
