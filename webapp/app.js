const tg = window.Telegram.WebApp;
tg.ready(); tg.expand();
const $ = id => document.getElementById(id);
const state = { tab: "dialogs", chat: null, offset: 0, request: 0 };
const icons = { photo: "Фото", video: "Відео", voice: "Голосове", video_note: "Кружок", document: "Документ", audio: "Аудіо", animation: "GIF", sticker: "Стікер" };
const date = t => new Date(t * 1000).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" });

async function api(path, body) {
  const res = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers: { Authorization: "tma " + tg.initData, "Content-Type": "application/json", "ngrok-skip-browser-warning": "1" },
    body: body && JSON.stringify(body),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail?.toString() || "Помилка " + res.status);
  return res.json();
}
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

const load = guard(async (append = false) => {
  const request = ++state.request;
  if (!append) state.offset = 0;
  const q = encodeURIComponent($("q").value.trim());
  const dialogs = state.tab === "dialogs" && state.chat === null;
  const tab = state.tab === "dialogs" ? "all" : state.tab;
  const rows = await api(dialogs ? `dialogs?q=${q}` :
    `messages?tab=${tab}&q=${q}&offset=${state.offset}` + (state.chat === null ? "" : `&chat_id=${state.chat}`));
  if (request !== state.request) return;
  if (!append) $("list").replaceChildren();
  for (const r of rows) {
    const card = el(dialogs ? "button" : "div", "", "card item" + (r.deleted ? " deleted" : ""));
    const who = dialogs ? r.chat_name : r.is_outgoing ? `Ви → ${r.chat_name}` : r.sender_name;
    card.append(el("b", who), el("small", date(r.date) + (dialogs ? `, повідомлень: ${r.count}` : r.deleted ? ", видалено" : "")));
    for (const h of r.history || []) card.append(el("small", "Було: " + (h.old_text || "—")));
    card.append(el("span", [icons[r.media_type], r.text].filter(Boolean).join(": ")));
    if (dialogs) card.onclick = () => { state.chat = r.chat_id; $("back").hidden = false; load(); };
    $("list").append(card);
  }
  if (!rows.length && !append) $("list").append(el("p", "Поки що порожньо.", "muted"));
  state.offset += rows.length;
  $("more").hidden = dialogs || rows.length < 100;
});

const refresh = guard(async () => {
  const [s, c] = await Promise.all([api("stats"), api("settings")]);
  $("counts").textContent = `${s.chats} чатів · ${s.messages} повідомлень · ${s.deleted} видалено`;
  $("name").textContent = [c.user.first_name, c.user.last_name].filter(Boolean).join(" ");
  $("uname").textContent = (c.user.username ? "@" + c.user.username + ", " : "") + "ID " + c.user.id;
  $("status").textContent = !c.connection.enabled ? "Business не підключено" :
    c.connection.can_reply ? "Business підключено" : "Підключено, немає права відповідати (для архіву воно не потрібне)";
  $("chat").value = c.archive_chat; $("ignored").value = c.ignored.join(", "); $("logging").checked = c.logging;
  $("save").disabled = false;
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
  try { localStorage.theme = light ? "light" : "dark"; } catch {}
}
let saved; try { saved = localStorage.theme; } catch {}
theme(saved === "light");
$("light").onchange = e => theme(e.target.checked);
$("save").onclick = guard(async () => {
  const ignored = $("ignored").value.split(/[\s,]+/).filter(Boolean).map(Number);
  const chat = Number($("chat").value);
  if (![chat, ...ignored].every(Number.isSafeInteger) || !chat) throw new Error("ID мають бути цілими числами");
  await api("settings", { archive_chat: chat, ignored, logging: $("logging").checked });
  tg.showAlert("Збережено");
});
$("refresh").onclick = refresh;
refresh();
