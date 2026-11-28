const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

const state = {
  me: null,
  csrf: "",
  users: [],
  activeUser: null,
  messages: new Map(),
  authMode: "login",
  socket: null,
  typingTimer: null,
  typingVisibleTimer: null,
};

const avatarColors = [
  ["#6b63e8", "#443eb5"],
  ["#3aa8a0", "#27756f"],
  ["#d36d8e", "#8d405d"],
  ["#df9751", "#9d5a28"],
  ["#4c8ed9", "#28578f"],
];

function colorFor(name = "") {
  const index = [...name].reduce((sum, char) => sum + char.charCodeAt(0), 0) % avatarColors.length;
  return avatarColors[index];
}

function setAvatar(element, user) {
  if (!element || !user) return;
  const colors = user.is_admin ? ["#ff8a5b", "#ff6b4a"] : colorFor(user.username);
  element.style.background = `linear-gradient(145deg, ${colors[0]}, ${colors[1]})`;
  element.textContent = user.username.trim().charAt(0).toUpperCase() || "R";
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && typeof options.body !== "string") {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.body);
  }
  if (state.csrf && options.method && options.method !== "GET") {
    headers["X-CSRF-Token"] = state.csrf;
  }
  const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
  let data;
  try {
    data = await response.json();
  } catch {
    data = {};
  }
  if (!response.ok) throw new Error(data.error || "حدث خطأ، حاول مرة أخرى");
  return data;
}

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.add("show");
  clearTimeout(element.hideTimer);
  element.hideTimer = setTimeout(() => element.classList.remove("show"), 2600);
}

function showAuth() {
  $("#authView").classList.remove("hidden");
  $("#appView").classList.add("hidden");
}

function showApp() {
  $("#authView").classList.add("hidden");
  $("#appView").classList.remove("hidden");
  $("#myName").textContent = state.me.username;
  setAvatar($("#myAvatar"), state.me);
  $("#adminButton").classList.toggle("hidden", !state.me.is_admin);
  loadUsers();
  connectSocket();
}

async function boot() {
  try {
    const data = await api("/api/me");
    state.me = data.user;
    state.csrf = data.csrf_token;
    showApp();
  } catch {
    showAuth();
  }
}

function setAuthMode(mode) {
  state.authMode = mode;
  const register = mode === "register";
  $("#loginTab").classList.toggle("active", !register);
  $("#registerTab").classList.toggle("active", register);
  $("#authTitle").textContent = register ? "انضم إلى RR" : "مرحبًا بعودتك";
  $("#authSubtitle").textContent = register ? "أنشئ حسابك وابدأ المحادثة" : "ادخل إلى عالمك في RR";
  $("#authSubmit span").textContent = register ? "إنشاء الحساب" : "دخول إلى RR";
  $("#password").autocomplete = register ? "new-password" : "current-password";
  $("#authError").textContent = "";
}

$("#loginTab").addEventListener("click", () => setAuthMode("login"));
$("#registerTab").addEventListener("click", () => setAuthMode("register"));
$("#togglePassword").addEventListener("click", () => {
  const input = $("#password");
  input.type = input.type === "password" ? "text" : "password";
});

$("#authForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#authSubmit");
  const error = $("#authError");
  button.disabled = true;
  error.textContent = "";
  try {
    const data = await api(`/api/${state.authMode}`, {
      method: "POST",
      body: { username: $("#username").value, password: $("#password").value },
    });
    state.csrf = data.csrf_token;
    const me = await api("/api/me");
    state.me = me.user;
    state.csrf = me.csrf_token;
    showApp();
  } catch (problem) {
    error.textContent = problem.message;
  } finally {
    button.disabled = false;
  }
});

async function shareSite() {
  const shareData = { title: "RR", text: "انضم إليّ في RR للمحادثات المباشرة", url: location.href };
  try {
    if (navigator.share) {
      await navigator.share(shareData);
    } else {
      await navigator.clipboard.writeText(location.href);
      toast("تم نسخ رابط الموقع");
    }
  } catch (error) {
    if (error.name !== "AbortError") toast("تعذّرت المشاركة");
  }
}

$$("[data-share]").forEach((button) => button.addEventListener("click", shareSite));

async function loadUsers() {
  try {
    const data = await api("/api/users");
    state.users = data.users;
    if (state.activeUser) {
      state.activeUser = state.users.find((user) => user.id === state.activeUser.id) || state.activeUser;
      updateChatHeader();
    }
    renderUsers();
  } catch (error) {
    toast(error.message);
  }
}

function renderUsers() {
  const query = $("#userSearch").value.trim().toLocaleLowerCase("ar");
  const users = state.users.filter((user) => user.username.toLocaleLowerCase("ar").includes(query));
  const list = $("#userList");
  list.replaceChildren();
  $("#peopleCount").textContent = state.users.length ? `${state.users.length} أشخاص` : "";
  $("#emptyUsers").classList.toggle("hidden", users.length !== 0);

  users.forEach((user) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `user-item${state.activeUser?.id === user.id ? " active" : ""}`;

    const avatar = document.createElement("div");
    avatar.className = `avatar${user.is_admin ? " admin-avatar" : ""}`;
    setAvatar(avatar, user);
    const presence = document.createElement("i");
    presence.className = `avatar-presence${user.online ? " online" : ""}`;
    avatar.append(presence);

    const meta = document.createElement("div");
    meta.className = "user-meta";
    const top = document.createElement("div");
    top.className = "user-top";
    const name = document.createElement("strong");
    name.textContent = user.username;
    top.append(name);
    if (user.is_admin) {
      const badge = document.createElement("span");
      badge.className = "dev-badge";
      badge.textContent = "المطوّر";
      top.append(badge);
    }
    const status = document.createElement("small");
    status.textContent = user.online ? "متصل الآن" : lastSeen(user.last_seen);
    meta.append(top, status);
    button.append(avatar, meta);

    if (user.unread) {
      const unread = document.createElement("span");
      unread.className = "unread";
      unread.textContent = user.unread > 99 ? "99+" : user.unread;
      button.append(unread);
    } else if (user.muted) {
      const muted = document.createElement("span");
      muted.textContent = "🔕";
      muted.title = "مكتوم";
      button.append(muted);
    }
    button.addEventListener("click", () => openChat(user));
    list.append(button);
  });
}

function lastSeen(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "غير متصل";
  const minutes = Math.max(0, Math.floor((Date.now() - date.getTime()) / 60000));
  if (minutes < 1) return "كان متصلًا الآن";
  if (minutes < 60) return `منذ ${minutes} د`;
  if (minutes < 1440) return `منذ ${Math.floor(minutes / 60)} س`;
  return date.toLocaleDateString("ar", { day: "numeric", month: "short" });
}

async function openChat(user) {
  state.activeUser = user;
  user.unread = 0;
  renderUsers();
  updateChatHeader();
  $("#emptyChat").classList.add("hidden");
  $("#activeChat").classList.remove("hidden");
  $("#appView").classList.add("chat-open");
  $("#messages").replaceChildren();
  state.messages.clear();
  try {
    const data = await api(`/api/messages/${user.id}`);
    data.messages.forEach(addMessage);
    scrollMessages();
    loadUsers();
  } catch (error) {
    toast(error.message);
  }
}

function updateChatHeader() {
  const user = state.activeUser;
  if (!user) return;
  $("#chatName").textContent = user.username;
  setAvatar($("#chatAvatar"), user);
  const status = $("#chatStatus");
  status.textContent = user.online ? "متصل الآن" : lastSeen(user.last_seen);
  status.classList.toggle("online", user.online);
  $("#muteButton span:last-child").textContent = user.muted ? "إلغاء كتم الإشعارات" : "كتم الإشعارات";
  $("#blockButton span:last-child").textContent = user.blocked ? "إلغاء الحظر" : "حظر المستخدم";
  $("#messageInput").disabled = user.blocked;
  $("#messageInput").placeholder = user.blocked ? "ألغِ الحظر لإرسال رسالة" : "اكتب رسالتك...";
}

function addMessage(message) {
  if (state.messages.has(message.id)) return;
  state.messages.set(message.id, message);
  const mine = message.sender_id === state.me.id;
  const row = document.createElement("div");
  row.className = `message-row${mine ? " mine" : ""}`;
  row.dataset.messageId = message.id;

  const bubble = document.createElement("div");
  bubble.className = `message-bubble${message.is_developer && !mine ? " developer-message" : ""}`;
  if (message.is_developer && !mine) {
    const label = document.createElement("div");
    label.className = "developer-label";
    label.textContent = "✦ رسالة من المطوّر RR";
    bubble.append(label);
  }
  const text = document.createElement("p");
  text.textContent = message.body;
  const time = document.createElement("time");
  time.dateTime = message.created_at;
  time.textContent = new Date(message.created_at).toLocaleTimeString("ar", {
    hour: "2-digit",
    minute: "2-digit",
  });
  bubble.append(text, time);
  row.append(bubble);
  $("#messages").append(row);
}

function scrollMessages() {
  const container = $("#messages");
  requestAnimationFrame(() => { container.scrollTop = container.scrollHeight; });
}

$("#messageForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = $("#messageInput").value.trim();
  if (!body || !state.activeUser) return;
  $("#sendButton").disabled = true;
  sendTyping(false);
  try {
    const data = await api("/api/messages", {
      method: "POST",
      body: { recipient_id: state.activeUser.id, body },
    });
    addMessage(data.message);
    $("#messageInput").value = "";
    resizeComposer();
    scrollMessages();
  } catch (error) {
    toast(error.message);
  } finally {
    $("#sendButton").disabled = false;
    $("#messageInput").focus();
  }
});

function resizeComposer() {
  const input = $("#messageInput");
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
}

function sendTyping(typing) {
  if (state.socket?.connected && state.activeUser) {
    state.socket.emit("typing", { recipient_id: state.activeUser.id, typing });
  }
}

$("#messageInput").addEventListener("input", () => {
  resizeComposer();
  sendTyping(true);
  clearTimeout(state.typingTimer);
  state.typingTimer = setTimeout(() => sendTyping(false), 900);
});
$("#messageInput").addEventListener("blur", () => sendTyping(false));
$("#messageInput").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("#messageForm").requestSubmit();
  }
});

function connectSocket() {
  if (typeof io === "undefined") {
    toast("تعذّر تشغيل الاتصال المباشر، حدّث الصفحة");
    return;
  }
  if (state.socket) state.socket.disconnect();
  state.socket = io({ transports: ["websocket", "polling"] });
  state.socket.on("message:new", (message) => {
    const fromActive = state.activeUser?.id === message.sender_id;
    if (fromActive) {
      addMessage(message);
      scrollMessages();
      api(`/api/messages/${message.sender_id}?after=${message.id - 1}`).catch(() => {});
    } else {
      const sender = state.users.find((user) => user.id === message.sender_id);
      if (sender && !sender.muted) {
        sender.unread = (sender.unread || 0) + 1;
        toast(message.is_developer ? "لديك رسالة من المطوّر RR" : `رسالة جديدة من ${sender.username}`);
      }
      renderUsers();
    }
  });
  state.socket.on("message:sent", (message) => {
    if (state.activeUser?.id === message.recipient_id) {
      addMessage(message);
      scrollMessages();
    }
  });
  state.socket.on("presence:update", ({ user_id, online }) => {
    const user = state.users.find((item) => item.id === user_id);
    if (user) {
      user.online = online;
      user.last_seen = new Date().toISOString();
      renderUsers();
      if (state.activeUser?.id === user_id) {
        state.activeUser = user;
        updateChatHeader();
      }
    }
  });
  state.socket.on("typing:update", ({ user_id, typing }) => {
    if (state.activeUser?.id !== user_id) return;
    $("#typingIndicator").classList.toggle("hidden", !typing);
    clearTimeout(state.typingVisibleTimer);
    if (typing) {
      state.typingVisibleTimer = setTimeout(
        () => $("#typingIndicator").classList.add("hidden"),
        1800,
      );
    }
  });
  state.socket.on("account:updated", ({ action, enabled }) => {
    if (action === "ban" && enabled) {
      toast("تم إيقاف حسابك");
      setTimeout(() => location.reload(), 1000);
    } else if (action === "mute") {
      state.me.is_chat_muted = enabled;
      toast(enabled ? "تم كتم حسابك من إرسال الرسائل" : "تم إلغاء كتم حسابك");
    }
  });
}

$("#userSearch").addEventListener("input", renderUsers);
$("#mobileBack").addEventListener("click", () => $("#appView").classList.remove("chat-open"));
$("#chatMenuButton").addEventListener("click", (event) => {
  event.stopPropagation();
  $("#chatMenu").classList.toggle("hidden");
});
document.addEventListener("click", () => $("#chatMenu").classList.add("hidden"));
$("#chatMenu").addEventListener("click", (event) => event.stopPropagation());

$("#muteButton").addEventListener("click", async () => {
  if (!state.activeUser) return;
  try {
    const data = await api(`/api/users/${state.activeUser.id}/mute`, { method: "POST" });
    state.activeUser.muted = data.muted;
    $("#chatMenu").classList.add("hidden");
    updateChatHeader();
    renderUsers();
    toast(data.muted ? "تم كتم الإشعارات" : "تم إلغاء الكتم");
  } catch (error) {
    toast(error.message);
  }
});

$("#blockButton").addEventListener("click", async () => {
  if (!state.activeUser) return;
  try {
    const data = await api(`/api/users/${state.activeUser.id}/block`, { method: "POST" });
    state.activeUser.blocked = data.blocked;
    $("#chatMenu").classList.add("hidden");
    updateChatHeader();
    renderUsers();
    toast(data.blocked ? "تم حظر المستخدم" : "تم إلغاء الحظر");
  } catch (error) {
    toast(error.message);
  }
});

$("#logoutButton").addEventListener("click", async () => {
  try {
    await api("/api/logout", { method: "POST" });
  } finally {
    location.reload();
  }
});

$("#adminButton").addEventListener("click", openAdmin);
$("#closeAdmin").addEventListener("click", () => $("#adminModal").classList.add("hidden"));
$("#adminModal").addEventListener("click", (event) => {
  if (event.target === $("#adminModal")) $("#adminModal").classList.add("hidden");
});

async function openAdmin() {
  $("#adminModal").classList.remove("hidden");
  await loadAdminUsers();
}

async function loadAdminUsers() {
  try {
    const data = await api("/api/admin/users");
    const users = data.users;
    $("#statUsers").textContent = users.length;
    $("#statOnline").textContent = users.filter((user) => user.online).length;
    $("#statBanned").textContent = users.filter((user) => user.is_banned).length;

    const recipients = users.filter((user) => user.id !== state.me.id && !user.is_banned);
    const select = $("#adminRecipient");
    select.replaceChildren();
    recipients.forEach((user) => {
      const option = document.createElement("option");
      option.value = user.id;
      option.textContent = user.username;
      select.append(option);
    });

    const list = $("#adminUsers");
    list.replaceChildren();
    users.forEach((user) => {
      const row = document.createElement("div");
      row.className = "admin-user";
      const avatar = document.createElement("div");
      avatar.className = "avatar";
      setAvatar(avatar, user);
      const details = document.createElement("div");
      const name = document.createElement("strong");
      name.textContent = `${user.username}${user.is_admin ? " — المطوّر" : ""}`;
      const info = document.createElement("small");
      info.textContent = `${user.online ? "متصل" : "غير متصل"} • ${new Date(user.created_at).toLocaleDateString("ar")} • ${user.registration_ip || "—"}`;
      details.append(name, info);
      row.append(avatar, details);
      if (!user.is_admin) {
        const actions = document.createElement("div");
        actions.className = "admin-actions";
        const mute = adminActionButton(user, "mute", user.is_chat_muted ? "إلغاء الكتم" : "كتم");
        const ban = adminActionButton(user, "ban", user.is_banned ? "إلغاء التبنيد" : "تبنيد");
        if (user.is_chat_muted) mute.classList.add("active");
        if (user.is_banned) ban.classList.add("active");
        actions.append(mute, ban);
        row.append(actions);
      }
      list.append(row);
    });
  } catch (error) {
    toast(error.message);
  }
}

function adminActionButton(user, action, label) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", async () => {
    try {
      await api(`/api/admin/users/${user.id}/${action}`, { method: "POST" });
      toast(action === "ban" ? "تم تحديث حالة الحساب" : "تم تحديث حالة الكتم");
      await loadAdminUsers();
      await loadUsers();
    } catch (error) {
      toast(error.message);
    }
  });
  return button;
}

$("#adminSend").addEventListener("click", async () => {
  const recipientId = Number($("#adminRecipient").value);
  const body = $("#adminMessage").value.trim();
  if (!recipientId || !body) {
    toast("اختر المستلم واكتب الرسالة");
    return;
  }
  const button = $("#adminSend");
  button.disabled = true;
  try {
    await api("/api/messages", { method: "POST", body: { recipient_id: recipientId, body } });
    $("#adminMessage").value = "";
    toast("تم إرسال رسالة المطوّر");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    $("#adminModal").classList.add("hidden");
    $("#chatMenu").classList.add("hidden");
  }
});

boot();
