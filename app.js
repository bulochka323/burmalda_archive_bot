const tg = window.Telegram.WebApp;
tg.ready(); tg.expand();
const $ = id => document.getElementById(id);
const state = { tab: "dialogs", chat: null, offset: 0, request: 0 };
const icons = { photo: "Фото", video: "Видео", voice: "Голосовое", video_note: "Кружок", document: "Документ", audio: "Аудио", animation: "GIF", sticker: "Стикер" };
const date = t => new Date(t * 1000).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });

async function request(path, body, method) {
  const res = await fetch("/api/" + path, {
    method: method || (body ? "POST" : "GET"),
    headers: { Authorization: "tma " + tg.initData, "Content-Type": "application/json", "ngrok-skip-browser-warning": "1" },
    body: body && JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw new Error(typeof detail === "string" ? detail : "Ошибка " + res.status);
  }
  return res;
}
const api = async (...a) => (await request(...a)).json();
const ttl = s => s < 60 ? `${s} сек` : s < 3600 ? `${Math.floor(s / 60)} мин` : `${Math.floor(s / 3600)} ч`;
const confirmAsk = text => new Promise(done => tg.isVersionAtLeast("6.2") ? tg.showConfirm(text, done) : done(window.confirm(text)));
const notice = text => tg.isVersionAtLeast("6.2") ? tg.showAlert(text) : window.alert(text);
const guard = fn => async (...a) => {
  $("error").textContent = "";
  try { await fn(...a); } catch (e) { $("error").textContent = e.message; }
};

// textContent замість innerHTML: тексти співрозмовників не виконуються як код
function el(tag, text, cls) {
  const node = document.createElement(tag);
  node.textContent = text; if (cls) node.className = cls;
  return node;
}

function mediaButton(r, card) {
  const tags = { photo: "img", video: "video", video_note: "video", voice: "audio", audio: "audio" };
  const tag = tags[r.media_type];
  const button = el("button", tag ? "Открыть медиа" : "Отправить в чат");
  button.onclick = guard(async () => {
    if (!tag) { await api(`media/${r.id}/send`, null, "POST"); return notice("Запрос выполнен, проверьте чат архива"); }
    const node = document.createElement(tag);
    node.src = URL.createObjectURL(await (await request(`media/${r.id}`)).blob());
    node.controls = true; node.playsInline = true;
    button.replaceWith(node);
  });
  return button;
}

const load = guard(async (append = false) => {
  const request = ++state.request;
  if (!append) state.offset = 0;
  const q = encodeURIComponent($("q").value.trim());
  const dialogs = state.tab === "dialogs" && state.chat === null;
  const tab = state.tab === "dialogs" ? "all" : state.tab;
  const rows = await api(dialogs ? `dialogs?q=${q}&offset=${state.offset}` :
    `messages?tab=${tab}&q=${q}&offset=${state.offset}` + (state.chat === null ? "" : `&chat_id=${state.chat}`));
  if (request !== state.request) return;
  if (!append) $("list").replaceChildren();
  for (const r of rows) {
    const card = el(dialogs ? "button" : "div", "", "card item" + (r.deleted ? " deleted" : ""));
    const who = dialogs ? r.chat_name : r.is_outgoing ? `Вы → ${r.chat_name}` : r.sender_name;
    card.append(el("b", who), el("small", date(r.date) + (dialogs ? `, сообщений: ${r.count}` : "")));
    for (const h of r.history || []) card.append(el("small", "Было: " + (h.old_text || "—")));
    card.append(el("span", [icons[r.media_type], r.text].filter(Boolean).join(": ")));
    if (r.deleted) card.append(el("small", r.deleted_at ? `⏱ прожило ${ttl(r.deleted_at - r.date)}` : "удалено", "badge"));
    if (r.has_media) card.append(mediaButton(r, card));
    if (dialogs) card.onclick = () => { state.chat = r.chat_id; $("back").hidden = false; load(); };
    $("list").append(card);
  }
  if (!rows.length && !append) $("list").append(el("p", "Пока пусто.", "muted"));
  state.offset += rows.length;
  $("more").hidden = rows.length < 50;
});

const loadAdmin = guard(async () => {
  const a = await api("admin/overview");
  $("astats").textContent = `Пользователей: ${a.users}, подключено: ${a.connected}, сообщений: ${a.messages}, удалений: ${a.deleted}, правок: ${a.edits}`;
  $("users").replaceChildren(...a.list.map(u => {
    const row = el("div", "", "card item");
    const button = el("button", u.is_banned ? "Разблокировать" : "Заблокировать");
    button.onclick = guard(async () => {
      if (!await confirmAsk(`${button.textContent} ${u.user_id}?`)) return;
      await api(`admin/ban/${u.user_id}?banned=${!u.is_banned}`, null, "POST");
      await loadAdmin();
    });
    row.append(el("b", u.first_name || "—"), el("small", `${u.user_id} @${u.username || "—"} ${u.is_connected ? "подключён" : ""}`), button);
    return row;
  }));
});

const FLAGS = ["logging", "log_edits", "save_media"];
const refresh = guard(async () => {
  const [s, c] = await Promise.all([api("stats"), api("settings")]);
  $("counts").textContent = `${s.chats} чатов, ${s.messages} сообщений, ${s.deleted} удалено`;
  $("quick").textContent = `Правок: ${s.edits}. Хранение: ${c.retention > 0 ? c.retention + " ч" : "без срока"}`;
  $("name").textContent = [c.user.first_name, c.user.last_name].filter(Boolean).join(" ");
  $("uname").textContent = (c.user.username ? "@" + c.user.username + ", " : "") + "ID " + c.user.id;
  $("status").textContent = !c.connection.enabled ? "Business не подключён" :
    c.connection.can_reply ? "Business подключён" : "Подключён без права ответа (для архива оно не нужно)";
  $("chat").value = c.archive_chat; $("ignored").value = c.ignored.join(", ");
  FLAGS.forEach(f => $(f).checked = c[f]);
  $("save").disabled = false;
  $("adminTab").hidden = !c.is_admin;
  if (c.is_admin) await loadAdmin();
  await load();
});

function reset(tab) {
  state.tab = tab; state.chat = null; $("back").hidden = true;
  document.querySelectorAll("#tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === tab));
  load();
}
document.querySelectorAll("#tabs button").forEach(b => b.onclick = () => reset(b.dataset.tab));
$("back").onclick = () => reset("dialogs");
$("more").onclick = () => load(true);
let timer;
$("q").oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
document.querySelectorAll("nav button").forEach(b => b.onclick = () => {
  document.querySelectorAll("nav button").forEach(x => x.classList.toggle("on", x === b));
  document.querySelectorAll("section").forEach(s => s.hidden = s.id !== b.dataset.page);
});
function theme(light) {
  document.documentElement.classList.toggle("light", light); $("light").checked = light;
  const color = light ? "#f3f7f5" : "#0b0f0e";
  if (tg.isVersionAtLeast("6.1")) { tg.setHeaderColor(color); tg.setBackgroundColor(color); }
  
}
let saved; try { saved = localStorage.theme; } catch {}
theme(saved ? saved === "light" : tg.colorScheme === "light");
$("light").onchange = e => { theme(e.target.checked); try { localStorage.theme = e.target.checked ? "light" : "dark"; } catch {} };
$("save").onclick = guard(async () => {
  const ignored = $("ignored").value.split(/[\s,]+/).filter(Boolean).map(Number);
  const chat = Number($("chat").value);
  if (![chat, ...ignored].every(Number.isSafeInteger) || !chat) throw new Error("ID должны быть целыми числами");
  await api("settings", { archive_chat: chat, ignored, ...Object.fromEntries(FLAGS.map(f => [f, $(f).checked])) });
  notice("Сохранено");
});
$("send").onclick = guard(async () => {
  const text = $("text").value.trim();
  if (!text || !await confirmAsk("Отправить сообщение всем?")) return;
  $("send").disabled = true;
  try { notice("Отправлено: " + (await api("admin/broadcast", { text })).sent); $("text").value = ""; }
  finally { $("send").disabled = false; }
});
if (tg.isVersionAtLeast("6.1")) {
  tg.BackButton.onClick(() => { tg.BackButton.hide(); reset("dialogs"); });
  $("list").addEventListener("click", () => { if (state.chat !== null) tg.BackButton.show(); });
}
$("refresh").onclick = refresh;
refresh();
