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
  selectedFilter: "none",
  installPrompt: null,
  peer: null,
  localStream: null,
  callUserId: null,
  callType: null,
  pendingOffer: null,
  socialMediaFile: null,
  socialOrigin: "gallery",
  recorder: null,
  recordedChunks: [],
  activeRoom: null,
  gameTimer: null,
  gameVoice: null,
  recordedSoundFile: null,
  snapStream: null,
  snapFacing: "environment",
  snapAudio: null,
  snapSlides: [],
  librarySounds: [],
  storyItems: [],
  storyCursor: 0,
  storySlide: 0,
  storyTimer: null,
  avatarSource: null,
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
  const colors = ["developer", "helper"].includes(user.role)
    ? ["#ff8a5b", "#ff6b4a"]
    : colorFor(user.username || "");
  element.style.background = `linear-gradient(145deg, ${colors[0]}, ${colors[1]})`;
  element.replaceChildren();
  if (user.avatar_url) {
    const image = document.createElement("img");
    image.src = user.avatar_url;
    image.alt = "";
    element.append(image);
    return;
  }
  element.textContent = (user.username || "R").trim().charAt(0).toUpperCase() || "R";
}

function refreshMyAvatar() {
  setAvatar($("#myAvatar"), state.me);
  $("#removeAvatar").classList.toggle("hidden", !state.me?.avatar_url);
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && typeof options.body !== "string" && !(options.body instanceof FormData)) {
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
  refreshMyAvatar();
  $("#adminButton").classList.toggle("hidden", !["developer", "helper"].includes(state.me.role));
  $("#supportBanner").classList.toggle("hidden", !state.me.impersonating);
  const helperOnly = state.me.role === "helper";
  $$('[data-view="photos"], .call-button, #newPostButton').forEach((element) => {
    element.classList.toggle("hidden", helperOnly);
  });
  $$('[data-view="streak"], [data-view="sounds"], [data-view="games"]').forEach((element) => {
    element.classList.remove("hidden");
  });
  loadUsers();
  if (!helperOnly) loadPosts();
  connectSocket();
  const invitedRoom = new URLSearchParams(location.search).get("room");
  if (invitedRoom) setTimeout(() => {
    switchView("games");
    joinGameRoom(invitedRoom);
  }, 400);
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
    populateSocialUsers();
  } catch (error) {
    toast(error.message);
  }
}

function renderUsers() {
  const query = $("#userSearch").value.trim().toLocaleLowerCase("ar");
  const users = state.users.filter((user) => user.username.toLocaleLowerCase("ar").includes(query));
  const list = $("#userList");
  list.replaceChildren();
  $("#peopleCount").textContent = state.me.role === "developer" && state.users.length
    ? `${state.users.length} أشخاص`
    : "";
  $("#emptyUsers").classList.toggle("hidden", users.length !== 0);

  users.forEach((user) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `user-item${state.activeUser?.id === user.id ? " active" : ""}`;

    const avatar = document.createElement("div");
    avatar.className = `avatar${["developer", "helper"].includes(user.role) ? " admin-avatar" : ""}`;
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
    if (["developer", "helper"].includes(user.role)) {
      const badge = document.createElement("span");
      badge.className = "dev-badge";
      badge.textContent = user.role === "developer" ? "المطوّر" : "روحي RR";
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
    if (user.streak_count) {
      const streak = document.createElement("span");
      streak.className = "streak-label";
      streak.textContent = `🔥 ${user.streak_count}`;
      button.append(streak);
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
  clearReply();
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
  $("#chatStreak").textContent = user.streak_count ? `🔥 ${user.streak_count} يوم` : "";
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
    label.textContent = message.sender_role === "helper"
      ? "✦ رسالة من روحي RR"
      : "✦ رسالة من المطوّر RR";
    bubble.append(label);
  }
  if (message.reply_body) {
    const quote = document.createElement("blockquote");
    quote.className = "reply-quote";
    quote.textContent = message.reply_body;
    bubble.append(quote);
  }
  if (message.image_url) {
    const video = /\.(mp4|webm|mov|m4v|3gp)(\?|$)/i.test(message.image_url);
    const media = document.createElement(video ? "video" : "img");
    media.className = "message-photo";
    media.src = message.image_url;
    if (video) {
      media.controls = true;
      media.playsInline = true;
      media.volume = Number(message.video_volume ?? 1);
    } else {
      media.alt = "صورة محفوظة";
    }
    media.addEventListener("click", (event) => {
      event.stopPropagation();
      openChatMedia(message);
    });
    bubble.append(media);
  }
  if (message.sound_url) {
    const sound = document.createElement("button");
    sound.type = "button";
    sound.className = "message-sound";
    sound.textContent = `♫ ${message.sound_name || "صوت الستريك"}`;
    sound.addEventListener("click", (event) => {
      event.stopPropagation();
      openChatMedia(message);
    });
    bubble.append(sound);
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
  bubble.addEventListener("click", () => selectMessage(message, bubble));
  row.append(bubble);
  $("#messages").append(row);
}

function clearReply() {
  state.replyTo = null;
  state.pendingMessage = null;
  $("#replyBar")?.classList.add("hidden");
  document.querySelectorAll(".message-bubble.selected").forEach((node) => node.classList.remove("selected"));
}

function selectMessage(message, bubble) {
  document.querySelectorAll(".message-bubble.selected").forEach((node) => node.classList.remove("selected"));
  bubble.classList.add("selected");
  state.pendingMessage = message;
  state.replyTo = null;
  $("#replyPreview").textContent = message.body || "صورة";
  $("#confirmReply").classList.remove("hidden");
  $("#replyBar").classList.remove("hidden");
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
      body: {
        recipient_id: state.activeUser.id,
        body,
        reply_to: state.replyTo?.id || null,
      },
    });
    addMessage(data.message);
    clearReply();
    if (Number.isInteger(data.message.streak_count)) {
      state.activeUser.streak_count = data.message.streak_count;
      updateChatHeader();
    }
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
  state.socket.on("streak-viewed", (payload) => {
    const item = (state.storyItems || []).find((entry) => entry.story_key === payload.story_key);
    if (!item || item.sender_id !== state.me?.id) return;
    item.viewers = item.viewers || [];
    const existing = item.viewers.find((person) => person.username === payload.username);
    if (existing) existing.saved = existing.saved || payload.saved;
    else item.viewers.push({ username: payload.username, saved: !!payload.saved });
    const open = state.storyItems[state.storyCursor];
    if (open?.story_key === payload.story_key) paintStoryMeta(open);
  });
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
  state.socket.on("user:avatar", ({ user_id, avatar_url }) => {
    const user = state.users.find((item) => item.id === user_id);
    if (user) {
      if (avatar_url) user.avatar_url = avatar_url;
      else delete user.avatar_url;
      renderUsers();
      if (state.activeUser?.id === user_id) {
        state.activeUser = user;
        updateChatHeader();
      }
    }
    if (state.me?.id === user_id) {
      if (avatar_url) state.me.avatar_url = avatar_url;
      else delete state.me.avatar_url;
      refreshMyAvatar();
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
  state.socket.on("helper-request:reviewed", ({ status }) => {
    toast(status === "approved" ? "وافق المطوّر على طلب المراسلة" : "رفض المطوّر طلب المراسلة");
  });
  state.socket.on("helper-request:new", ({ target_name }) => {
    toast(`طلب مراسلة جديد للشخص: ${target_name}`);
    if (!$("#adminModal").classList.contains("hidden")) loadApprovalRequests();
  });
  state.socket.on("post:new", () => {
    if (!$("#photosPane").classList.contains("hidden")) loadPosts();
  });
  state.socket.on("social:streak-new", () => {
    if (!$("#streakPane").classList.contains("hidden")) loadStreakFeed();
  });
  state.socket.on("social:room-updated", ({ code }) => {
    if (state.activeRoom?.code === code) refreshActiveRoom();
    else if (!$("#gamesPane").classList.contains("hidden")) loadGameRooms();
  });
  state.socket.on("room-updated", (room) => {
    if (room.removed || room.status === "closed") {
      if (state.activeRoom?.id === room.id) exitClosedRoom();
      else if (!$("#gamesPane").classList.contains("hidden")) loadGameRooms();
      return;
    }
    if (state.activeRoom?.id === room.id) refreshActiveRoom();
    else if (!$("#gamesPane").classList.contains("hidden")) loadGameRooms();
  });
  state.socket.on("room-closed", ({ id }) => {
    if (state.activeRoom?.id === id) exitClosedRoom();
    else if (!$("#gamesPane").classList.contains("hidden")) loadGameRooms();
  });
  state.socket.on("game-voice:signal", handleGameVoiceSignal);
  state.socket.on("room-chat-new", (message) => {
    if (state.activeRoom?.id === message.room_id) refreshActiveRoom();
  });
  state.socket.on("call:offer", incomingCall);
  state.socket.on("call:answer", async (data) => {
    if (!state.peer || data.user_id !== state.callUserId) return;
    await state.peer.setRemoteDescription(data.answer);
    $("#callStatus").textContent = "متصل";
  });
  state.socket.on("call:ice", async (data) => {
    if (!state.peer || data.user_id !== state.callUserId || !data.candidate) return;
    try { await state.peer.addIceCandidate(data.candidate); } catch {}
  });
  state.socket.on("call:end", () => endCall(false));
  state.socket.on("call:decline", () => {
    toast("تم رفض المكالمة");
    endCall(false);
  });
}

function createPeer(recipientId) {
  const peer = new RTCPeerConnection({
    iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
  });
  peer.onicecandidate = ({ candidate }) => {
    if (candidate) state.socket.emit("call:ice", { recipient_id: recipientId, candidate });
  };
  peer.ontrack = (event) => {
    $("#remoteVideo").srcObject = event.streams[0];
    $("#callStatus").textContent = "متصل";
  };
  peer.onconnectionstatechange = () => {
    if (["failed", "closed", "disconnected"].includes(peer.connectionState)) endCall(false);
  };
  state.peer = peer;
  return peer;
}

async function getCallMedia(video) {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video });
  state.localStream = stream;
  $("#localVideo").srcObject = stream;
  $("#localVideo").classList.toggle("hidden", !video);
  $("#remoteVideo").classList.toggle("hidden", !video);
  $("#toggleCamera").classList.toggle("hidden", !video);
  return stream;
}

function showCall(user, status) {
  $("#callModal").classList.remove("hidden");
  $("#callName").textContent = user?.username || "مكالمة RR";
  $("#callStatus").textContent = status;
  setAvatar($("#callAvatar"), user || { username: "R", role: "user" });
}

async function startCall(video) {
  if (!state.activeUser || !state.socket?.connected) {
    toast("اختر شخصًا متصلًا أولاً");
    return;
  }
  state.callUserId = state.activeUser.id;
  state.callType = video ? "video" : "audio";
  $("#acceptCall").classList.add("hidden");
  showCall(state.activeUser, "جارٍ الاتصال...");
  try {
    const stream = await getCallMedia(video);
    const peer = createPeer(state.callUserId);
    stream.getTracks().forEach((track) => peer.addTrack(track, stream));
    const offer = await peer.createOffer();
    await peer.setLocalDescription(offer);
    state.socket.emit("call:offer", {
      recipient_id: state.callUserId,
      offer,
      video,
    });
  } catch (error) {
    toast(error.name === "NotAllowedError" ? "يجب السماح بالكاميرا والميكروفون" : "تعذّر بدء المكالمة");
    endCall(false);
  }
}

function incomingCall(data) {
  if (state.peer || state.pendingOffer) {
    state.socket.emit("call:decline", { recipient_id: data.user_id });
    return;
  }
  state.callUserId = data.user_id;
  state.callType = data.video ? "video" : "audio";
  state.pendingOffer = data.offer;
  const caller = state.users.find((user) => user.id === data.user_id) || {
    id: data.user_id,
    username: data.username,
    role: "user",
  };
  showCall(caller, data.video ? "مكالمة فيديو واردة" : "مكالمة صوتية واردة");
  $("#acceptCall").classList.remove("hidden");
}

async function acceptIncomingCall() {
  if (!state.pendingOffer) return;
  $("#acceptCall").classList.add("hidden");
  try {
    const stream = await getCallMedia(state.callType === "video");
    const peer = createPeer(state.callUserId);
    stream.getTracks().forEach((track) => peer.addTrack(track, stream));
    await peer.setRemoteDescription(state.pendingOffer);
    const answer = await peer.createAnswer();
    await peer.setLocalDescription(answer);
    state.socket.emit("call:answer", { recipient_id: state.callUserId, answer });
    state.pendingOffer = null;
    $("#callStatus").textContent = "متصل";
  } catch {
    toast("تعذّر قبول المكالمة");
    endCall(true);
  }
}

function endCall(notify = true) {
  if (notify && state.callUserId && state.socket?.connected) {
    state.socket.emit(
      state.pendingOffer ? "call:decline" : "call:end",
      { recipient_id: state.callUserId },
    );
  }
  state.localStream?.getTracks().forEach((track) => track.stop());
  state.peer?.close();
  state.peer = null;
  state.localStream = null;
  state.pendingOffer = null;
  state.callUserId = null;
  $("#remoteVideo").srcObject = null;
  $("#localVideo").srcObject = null;
  $("#callModal").classList.add("hidden");
}

$("#voiceCallButton").addEventListener("click", () => startCall(false));
$("#videoCallButton").addEventListener("click", () => startCall(true));
$("#acceptCall").addEventListener("click", acceptIncomingCall);
$("#declineCall").addEventListener("click", () => endCall(true));
$("#toggleMic").addEventListener("click", () => {
  const track = state.localStream?.getAudioTracks()[0];
  if (track) {
    track.enabled = !track.enabled;
    $("#toggleMic").classList.toggle("active", !track.enabled);
  }
});
$("#toggleCamera").addEventListener("click", () => {
  const track = state.localStream?.getVideoTracks()[0];
  if (track) {
    track.enabled = !track.enabled;
    $("#toggleCamera").classList.toggle("active", !track.enabled);
  }
});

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

$("#myAvatar").addEventListener("click", () => $("#avatarInput").click());
$("#changeAvatar").addEventListener("click", () => $("#avatarInput").click());
$("#avatarInput").addEventListener("change", () => {
  const file = $("#avatarInput").files[0];
  if (!file) return;
  state.avatarSource = file;
  const preview = $("#avatarPreview");
  preview.onload = () => fitCrop(preview, $("#avatarCrop"));
  preview.src = URL.createObjectURL(file);
  $("#avatarSizeSheet").classList.remove("hidden");
});
$("#cancelAvatar").addEventListener("click", () => {
  state.avatarSource = null;
  $("#avatarInput").value = "";
  $("#avatarSizeSheet").classList.add("hidden");
});
$("#saveAvatar").addEventListener("click", async () => {
  if (!state.avatarSource) return;
  const file = await exportCrop(state.avatarSource, $("#avatarPreview"), $("#avatarCrop"));
  const form = new FormData();
  form.append("avatar", file);
  $("#saveAvatar").disabled = true;
  try {
    const data = await api("/api/me/avatar", { method: "POST", body: form });
    state.me = { ...state.me, ...data.user };
    refreshMyAvatar();
    $("#avatarSizeSheet").classList.add("hidden");
    state.avatarSource = null;
    toast("تم تغيير صورة الحساب");
  } catch (error) {
    toast(error.message);
  } finally {
    $("#saveAvatar").disabled = false;
    $("#avatarInput").value = "";
  }
});
$("#removeAvatar").addEventListener("click", async () => {
  try {
    const data = await api("/api/me/avatar", { method: "DELETE" });
    state.me = { ...state.me, ...data.user };
    delete state.me.avatar_url;
    refreshMyAvatar();
    toast("تمت إزالة صورة الحساب");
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
    $("#adminStats").classList.toggle("hidden", !data.can_manage);
    $("#auditSection").classList.toggle("hidden", !data.can_manage);
    $("#approvalSection").classList.toggle("hidden", !data.can_manage);
    $("#helperRequestButton").classList.toggle("hidden", data.can_manage);
    $("#adminTitle").textContent = data.can_manage ? "لوحة المطوّر" : "رسائل روحي RR";
    if (data.can_manage) {
      $("#statUsers").textContent = users.length;
      $("#statOnline").textContent = users.filter((user) => user.online).length;
      $("#statBanned").textContent = users.filter((user) => user.is_banned).length;
      loadAuditLogs();
      loadApprovalRequests();
    }

    const recipients = users.filter((user) => user.id !== state.me.id && !user.is_banned);
    const select = $("#adminRecipient");
    select.replaceChildren();
    recipients.forEach((user) => {
      const option = document.createElement("option");
      option.value = user.id;
      option.textContent = user.username;
      option.dataset.role = user.role;
      select.append(option);
    });
    updateHelperRequestVisibility();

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
      name.textContent = `${user.username}${user.role !== "user" ? ` — ${user.role_label}` : ""}`;
      const info = document.createElement("small");
      info.textContent = data.can_manage
        ? `${user.online ? "متصل" : "غير متصل"} • ${new Date(user.created_at).toLocaleDateString("ar")} • ${user.registration_ip || "—"}`
        : (user.online ? "متصل الآن" : "غير متصل");
      details.append(name, info);
      row.append(avatar, details);
      if (data.can_manage && user.role === "user") {
        const actions = document.createElement("div");
        actions.className = "admin-actions";
        const mute = adminActionButton(user, "mute", user.is_chat_muted ? "إلغاء الكتم" : "كتم");
        const ban = adminActionButton(user, "ban", user.is_banned ? "إلغاء التبنيد" : "تبنيد");
        const reset = document.createElement("button");
        reset.type = "button";
        reset.textContent = "كلمة مرور جديدة";
        reset.addEventListener("click", () => resetUserPassword(user));
        const support = document.createElement("button");
        support.type = "button";
        support.textContent = "دخول للمساعدة";
        support.addEventListener("click", () => impersonateUser(user));
        if (user.is_chat_muted) mute.classList.add("active");
        if (user.is_banned) ban.classList.add("active");
        actions.append(mute, ban, reset, support);
        row.append(actions);
      }
      list.append(row);
    });
  } catch (error) {
    toast(error.message);
  }
}

function updateHelperRequestVisibility() {
  if (state.me.role !== "helper") return;
  const selectedRole = $("#adminRecipient").selectedOptions[0]?.dataset.role;
  $("#helperRequestButton").classList.toggle("hidden", selectedRole !== "user");
}

$("#adminRecipient").addEventListener("change", updateHelperRequestVisibility);

async function resetUserPassword(user) {
  const password = window.prompt(`اكتب كلمة مرور جديدة لحساب ${user.username} (8 أحرف على الأقل):`);
  if (!password) return;
  try {
    await api(`/api/admin/users/${user.id}/reset-password`, {
      method: "POST",
      body: { password },
    });
    toast("تم تعيين كلمة المرور الجديدة");
    loadAuditLogs();
  } catch (error) {
    toast(error.message);
  }
}

async function impersonateUser(user) {
  if (!window.confirm(`الدخول إلى حساب ${user.username} بوضع المساعدة؟ سيتم تسجيل العملية.`)) return;
  try {
    const data = await api(`/api/admin/users/${user.id}/impersonate`, { method: "POST" });
    state.csrf = data.csrf_token;
    location.reload();
  } catch (error) {
    toast(error.message);
  }
}

async function loadAuditLogs() {
  try {
    const data = await api("/api/admin/audit");
    const container = $("#auditLogs");
    container.replaceChildren();
    data.logs.forEach((log) => {
      const row = document.createElement("div");
      row.className = "audit-log";
      const action = document.createElement("span");
      action.textContent = `${log.actor_name}: ${log.action}${log.target_name ? ` — ${log.target_name}` : ""}`;
      const date = document.createElement("time");
      date.textContent = new Date(log.created_at).toLocaleString("ar");
      row.append(action, date);
      container.append(row);
    });
  } catch {}
}

async function loadApprovalRequests() {
  try {
    const data = await api("/api/admin/message-requests");
    const container = $("#approvalRequests");
    container.replaceChildren();
    const pending = data.requests.filter((request) => request.status === "pending");
    if (!pending.length) {
      const empty = document.createElement("small");
      empty.textContent = "لا توجد طلبات معلقة";
      container.append(empty);
      return;
    }
    pending.forEach((request) => {
      const row = document.createElement("div");
      row.className = "approval-request";
      const details = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = request.helper_name;
      const target = document.createElement("small");
      target.textContent = `يريد مراسلة: ${request.target_name}`;
      details.append(title, target);
      const actions = document.createElement("div");
      actions.className = "approval-actions";
      const approve = document.createElement("button");
      approve.className = "approve";
      approve.textContent = "موافقة";
      approve.addEventListener("click", () => decideApproval(request.id, "approve"));
      const reject = document.createElement("button");
      reject.className = "reject";
      reject.textContent = "رفض";
      reject.addEventListener("click", () => decideApproval(request.id, "reject"));
      actions.append(approve, reject);
      row.append(details, actions);
      container.append(row);
    });
  } catch (error) {
    toast(error.message);
  }
}

async function decideApproval(requestId, decision) {
  try {
    await api(`/api/admin/message-requests/${requestId}/${decision}`, { method: "POST" });
    toast(decision === "approve" ? "تم السماح بالمراسلة" : "تم رفض الطلب");
    loadApprovalRequests();
    loadAuditLogs();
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

$("#helperRequestButton").addEventListener("click", async () => {
  const targetId = Number($("#adminRecipient").value);
  const targetName = $("#adminRecipient").selectedOptions[0]?.textContent;
  if (!targetId) {
    toast("اختر الشخص المطلوب");
    return;
  }
  try {
    const data = await api("/api/helper/message-requests", {
      method: "POST",
      body: { target_id: targetId },
    });
    toast(`تم إرسال طلب لمراسلة ${data.target_name || targetName}`);
  } catch (error) {
    toast(error.message);
  }
});

function switchView(view) {
  const panes = {
    photos: $("#photosPane"),
    streak: $("#streakPane"),
    sounds: $("#soundsPane"),
    games: $("#gamesPane"),
  };
  const featureViews = ["streak", "sounds", "games"];
  Object.entries(panes).forEach(([name, pane]) => pane.classList.toggle("hidden", name !== view));
  $("#chatPane").classList.toggle("hidden", Object.prototype.hasOwnProperty.call(panes, view));
  $("#appView").classList.toggle("photos-open", view === "photos");
  $("#appView").classList.toggle("feature-open", featureViews.includes(view));
  if (view === "chats") {
    $("#appView").classList.remove("chat-open", "photos-open", "feature-open");
    $("#chatPane").classList.remove("hidden");
  }
  $$("[data-view]").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  if (view === "photos") loadPosts();
  if (view !== "streak") {
    resetStreakComposer();
    closeStory();
  }
  if (view === "streak") loadStreakFeed();
  if (view === "sounds") loadSounds();
  if (view === "games") loadGameRooms();
}

$$("[data-view]").forEach((button) => button.addEventListener("click", () => switchView(button.dataset.view)));

$("#newPostButton").addEventListener("click", () => $("#postComposer").classList.toggle("hidden"));
$("#cancelPost").addEventListener("click", resetPostComposer);
$("#postImage").addEventListener("change", () => {
  const file = $("#postImage").files[0];
  if (!file) return;
  state.postSource = file;
  const preview = $("#postPreview");
  preview.onload = () => fitCrop(preview, $("#postPreviewWrap"));
  preview.src = URL.createObjectURL(file);
  $("#postPreviewWrap").classList.remove("hidden");
  $("#postSizeControls").classList.remove("hidden");
});

$$("[data-filter]").forEach((button) => button.addEventListener("click", () => {
  state.selectedFilter = button.dataset.filter;
  $$("[data-filter]").forEach((item) => item.classList.toggle("active", item === button));
  $("#postPreview").className = `filter-${state.selectedFilter}`;
}));

function resetPostComposer() {
  $("#postComposer").classList.add("hidden");
  $("#postImage").value = "";
  $("#postCaption").value = "";
  $("#postPreview").src = "";
  $("#postPreviewWrap").classList.add("hidden");
  $("#postSizeControls").classList.add("hidden");
  state.postSource = null;
  state.selectedFilter = "none";
  $$("[data-filter]").forEach((item) => item.classList.toggle("active", item.dataset.filter === "none"));
}

$("#publishPost").addEventListener("click", async () => {
  const source = state.postSource || $("#postImage").files[0];
  if (!source) {
    toast("اختر صورة أولاً");
    return;
  }
  const file = await exportCrop(source, $("#postPreview"), $("#postPreviewWrap"));
  const data = new FormData();
  data.append("image", file);
  data.append("caption", $("#postCaption").value);
  data.append("filter", state.selectedFilter);
  $("#publishPost").disabled = true;
  try {
    await api("/api/posts", { method: "POST", body: data });
    resetPostComposer();
    await loadPosts();
    toast("تم نشر الصورة");
  } catch (error) {
    toast(error.message);
  } finally {
    $("#publishPost").disabled = false;
  }
});

async function loadPosts() {
  if (!state.me) return;
  try {
    const data = await api("/api/posts");
    renderPosts(data.posts);
  } catch (error) {
    toast(error.message);
  }
}

function renderPosts(posts) {
  const feed = $("#postsFeed");
  feed.replaceChildren();
  $("#emptyPosts").classList.toggle("hidden", posts.length !== 0);
  posts.forEach((post) => {
    const card = document.createElement("article");
    card.className = "post-card";
    const head = document.createElement("div");
    head.className = "post-card-head";
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    setAvatar(avatar, { username: post.username, role: post.role, avatar_url: post.avatar_url });
    const meta = document.createElement("div");
    const name = document.createElement("strong");
    name.textContent = post.username;
    const date = document.createElement("small");
    date.textContent = new Date(post.created_at).toLocaleString("ar", { dateStyle: "medium", timeStyle: "short" });
    meta.append(name, date);
    head.append(avatar, meta);
    if (post.user_id === state.me.id || state.me.role === "developer") {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "حذف";
      remove.addEventListener("click", async () => {
        try {
          await api(`/api/posts/${post.id}`, { method: "DELETE" });
          loadPosts();
        } catch (error) {
          toast(error.message);
        }
      });
      head.append(remove);
    }
    const image = document.createElement("img");
    image.src = `/api/uploads/${encodeURIComponent(post.image_name)}`;
    image.alt = post.caption || `صورة ${post.username}`;
    image.className = `filter-${post.filter_name}`;
    card.append(head, image);
    if (post.caption) {
      const caption = document.createElement("p");
      caption.textContent = post.caption;
      card.append(caption);
    }
    feed.append(card);
  });
}

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  state.installPrompt = event;
  $("#installButton").classList.remove("hidden");
});

$("#installButton").addEventListener("click", async () => {
  if (!state.installPrompt) {
    toast("من قائمة المتصفح اختر «إضافة إلى الشاشة الرئيسية»");
    return;
  }
  state.installPrompt.prompt();
  await state.installPrompt.userChoice;
  state.installPrompt = null;
  $("#installButton").classList.add("hidden");
});

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/static/service-worker.js").catch(() => {}));
}

$("#stopSupport").addEventListener("click", async () => {
  try {
    const data = await api("/api/admin/stop-impersonating", { method: "POST" });
    state.csrf = data.csrf_token;
    location.reload();
  } catch (error) {
    toast(error.message);
  }
});

function populateSocialUsers() {
  const selects = [$("#streakRecipients"), $("#shortcutMembers")];
  selects.forEach((select) => {
    const selected = new Set([...select.selectedOptions].map((option) => Number(option.value)));
    select.replaceChildren();
    state.users.filter((user) => user.id !== state.me.id).forEach((user) => {
      const option = document.createElement("option");
      option.value = user.id;
      option.textContent = user.username;
      option.selected = selected.has(user.id);
      select.append(option);
    });
  });
  renderSnapPeople();
}

$("#newStreakButton").addEventListener("click", openSnap);
$("#cancelStreak").addEventListener("click", resetStreakComposer);
$("#captureNowButton").addEventListener("click", captureSnap);
$("#flipCameraButton").addEventListener("click", async () => {
  state.snapFacing = state.snapFacing === "environment" ? "user" : "environment";
  try { await startSnapCamera(); } catch { toast("تعذّر قلب الكاميرا"); }
});
$("#retakeSnap").addEventListener("click", async () => {
  state.snapSlides.pop();
  state.socialMediaFile = state.snapSlides.at(-1) || null;
  renderSnapFilm();
  stopSnapAudio();
  try { await startSnapCamera(); } catch { toast("اسمح باستخدام الكاميرا أو اختر من الصور"); }
});
$("#openSoundSheet").addEventListener("click", () => {
  $("#snapSendSheet").classList.add("hidden");
  $("#snapSoundSheet").classList.toggle("hidden");
});
$("#openSendSheet").addEventListener("click", () => {
  $("#snapSoundSheet").classList.add("hidden");
  renderSnapPeople();
  $("#snapSendSheet").classList.remove("hidden");
});
$("#clearSnapSound").addEventListener("click", () => chooseSnapSound(null));
$("#showSoundSticker").addEventListener("click", () => {
  if (!$("#streakSound").value) {
    toast("اختر صوتًا أول");
    return;
  }
  $("#soundSticker").classList.toggle("hidden");
});
(() => {
  const sticker = $("#soundSticker");
  let drag = null;
  sticker.addEventListener("pointerdown", (event) => {
    const box = sticker.getBoundingClientRect();
    drag = { dx: event.clientX - box.left, dy: event.clientY - box.top };
    sticker.setPointerCapture(event.pointerId);
  });
  sticker.addEventListener("pointermove", (event) => {
    if (!drag) return;
    const stage = $("#streakComposer").getBoundingClientRect();
    const x = Math.min(stage.width - 40, Math.max(0, event.clientX - stage.left - drag.dx));
    const y = Math.min(stage.height - 24, Math.max(0, event.clientY - stage.top - drag.dy));
    sticker.style.left = `${x}px`;
    sticker.style.top = `${y}px`;
  });
  sticker.addEventListener("pointerup", () => { drag = null; });
})();
$("#pickMediaButton").addEventListener("click", () => {
  state.socialOrigin = "gallery";
  $("#streakMediaInput").removeAttribute("capture");
  $("#streakMediaInput").accept = "image/*,video/*";
  $("#streakMediaInput").click();
});
$("#fallbackPick").addEventListener("click", () => $("#pickMediaButton").click());
$("#confirmReply").addEventListener("click", () => {
  if (!state.pendingMessage) return;
  state.replyTo = state.pendingMessage;
  $("#replyPreview").textContent = `ترد على: ${state.pendingMessage.body || "صورة"}`;
  $("#confirmReply").classList.add("hidden");
  $("#messageInput").focus();
});
$("#cancelReply").addEventListener("click", clearReply);
$("#addSnapPhoto").addEventListener("click", async () => {
  $("#snapSoundSheet").classList.add("hidden");
  $("#snapSendSheet").classList.add("hidden");
  try {
    await startSnapCamera();
  } catch {
    $("#streakMediaInput").click();
  }
});
$("#streakMediaInput").addEventListener("change", () => {
  const files = [...$("#streakMediaInput").files];
  if (!files.length) return;
  state.socialOrigin = "gallery";
  files.forEach((file, index) => setSocialMedia(file, index > 0 || state.snapSlides.length > 0));
  $("#streakMediaInput").value = "";
});

function syncOverlay() {
  const camera = !$("#streakComposer")?.classList.contains("hidden");
  const story = !$("#storyViewer")?.classList.contains("hidden");
  const chatMedia = !$("#chatMediaViewer")?.classList.contains("hidden");
  document.querySelector(".app-shell")?.classList.toggle("overlay-open", camera || story || chatMedia);
}

function playInside(url) {
  const audio = warmSound(url);
  if (!audio) return null;
  if (state.storyAudio && state.storyAudio !== audio && !state.storyAudio.paused) state.storyAudio.pause();
  if (state.snapAudio && state.snapAudio !== audio && !state.snapAudio.paused) state.snapAudio.pause();
  state.inlineAudio = audio;
  try { audio.currentTime = 0; } catch {}
  audio.play().catch(() => {});
  return audio;
}

function openChatMedia(message) {
  const viewer = $("#chatMediaViewer");
  const image = $("#chatMediaImage");
  const video = $("#chatMediaVideo");
  const sticker = $("#chatMediaSticker");
  const volumeWrap = $("#chatVideoVolumeWrap");
  if (!viewer || !message?.image_url) return;
  const isVideo = /\.(mp4|webm|mov|m4v|3gp)(\?|$)/i.test(message.image_url);
  image.classList.toggle("hidden", isVideo);
  video.classList.toggle("hidden", !isVideo);
  if (isVideo) {
    image.removeAttribute("src");
    video.src = message.image_url;
    video.volume = Number(message.video_volume ?? 1);
    $("#chatVideoVolume").value = String(video.volume);
    volumeWrap.classList.remove("hidden");
    video.play().catch(() => {});
  } else {
    video.pause();
    video.removeAttribute("src");
    image.src = message.image_url;
    volumeWrap.classList.add("hidden");
  }
  if (message.sound_name && message.sound_x != null && message.sound_y != null) {
    sticker.textContent = `♫ ${message.sound_name}`;
    sticker.style.left = `${message.sound_x}%`;
    sticker.style.top = `${message.sound_y}%`;
    sticker.classList.remove("hidden");
  } else {
    sticker.classList.add("hidden");
  }
  $("#chatMediaTitle").textContent = message.sound_name ? `♫ ${message.sound_name}` : "الصورة كاملة";
  viewer.classList.remove("hidden");
  syncOverlay();
  if (message.sound_url) playInside(message.sound_url);
}

function closeChatMedia() {
  $("#chatMediaViewer")?.classList.add("hidden");
  $("#chatMediaVideo")?.pause();
  state.inlineAudio?.pause();
  syncOverlay();
}
$("#closeChatMedia")?.addEventListener("click", closeChatMedia);
$("#snapVideoVolume")?.addEventListener("input", () => {
  const playback = $("#snapPlayback");
  if (playback) playback.volume = Number($("#snapVideoVolume").value);
});
$("#chatVideoVolume")?.addEventListener("input", () => {
  const video = $("#chatMediaVideo");
  if (video) video.volume = Number($("#chatVideoVolume").value);
});

async function openSnap() {
  $("#streakComposer").classList.remove("hidden");
  syncOverlay();
  $("#snapSoundSheet").classList.add("hidden");
  $("#snapSendSheet").classList.add("hidden");
  $("#snapCamera").classList.add("hidden");
  $("#snapFallback").classList.add("hidden");
  chooseSnapSound(null);
  state.socialMediaFile = null;
  state.snapSlides = [];
  renderSnapFilm();
  state.socialOrigin = "camera";
  loadSounds();
  try {
    await startSnapCamera();
    $("#snapFallback").classList.add("hidden");
  } catch {
    $("#snapCamera").classList.add("hidden");
    $("#snapFallback").classList.remove("hidden");
    toast("الكاميرا مو متاحة. اضغط من الصور");
  }
}

async function startSnapCamera() {
  stopSnapCamera();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: state.snapFacing } },
      audio: false,
    });
  } catch {
    stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
  }
  state.snapStream = stream;
  const camera = $("#snapCamera");
  camera.srcObject = stream;
  camera.classList.remove("hidden");
  $("#snapStill").classList.add("hidden");
  $("#snapPlayback").classList.add("hidden");
  $("#snapCaptureBar").classList.remove("hidden");
  $("#snapReviewBar").classList.add("hidden");
  await camera.play();
}

function stopSnapCamera() {
  state.snapStream?.getTracks().forEach((track) => track.stop());
  state.snapStream = null;
  const camera = $("#snapCamera");
  if (camera) camera.srcObject = null;
}

function renderSnapFilm() {
  const film = $("#snapFilm");
  if (!film) return;
  film.replaceChildren();
  state.snapSlides.forEach((file, index) => {
    const thumb = document.createElement(file.type.startsWith("video/") ? "video" : "img");
    thumb.src = URL.createObjectURL(file);
    if (index === state.snapSlides.length - 1) thumb.className = "active";
    film.append(thumb);
  });
  film.classList.toggle("hidden", !state.snapSlides.length);
}

function captureSnap() {
  const camera = $("#snapCamera");
  if (!state.snapStream || !camera.videoWidth) {
    toast("الكاميرا غير جاهزة. اختر من الصور أو اسمح بالكاميرا");
    return;
  }
  const canvas = document.createElement("canvas");
  canvas.width = camera.videoWidth;
  canvas.height = camera.videoHeight;
  canvas.getContext("2d").drawImage(camera, 0, 0);
  canvas.toBlob((blob) => {
    if (!blob) return;
    state.socialOrigin = "camera";
    setSocialMedia(new File([blob], `snap-${Date.now()}.jpg`, { type: "image/jpeg" }), state.snapSlides.length > 0);
  }, "image/jpeg", 0.92);
}

function setSocialMedia(file, append = false) {
  const liveFrame = cropFrames.get($("#snapStill"));
  if (state.socialMediaFile && liveFrame) state.socialMediaFile.rrCrop = { ...liveFrame };
  if (!append) state.snapSlides = [];
  state.snapSlides.push(file);
  if (state.snapSlides.length > 10) {
    state.snapSlides.pop();
    toast("الحد عشر صور في الستريك الواحد");
    return;
  }
  state.socialMediaFile = file;
  state.snapSource = file;
  renderSnapFilm();
  stopSnapCamera();
  const url = URL.createObjectURL(file);
  const still = $("#snapStill");
  const playback = $("#snapPlayback");
  const studio = $("#streakComposer");
  if (file.type.startsWith("video/")) {
    studio.classList.remove("manual-crop");
    still.classList.add("hidden");
    playback.classList.remove("hidden");
    playback.src = url;
    playback.volume = Number($("#snapVideoVolume")?.value || 1);
    playback.play().then(() => {
      if (state.snapAudio?.paused) state.snapAudio.play().catch(() => {});
    }).catch(() => {});
    $("#snapVideoVolumeWrap")?.classList.remove("hidden");
  } else {
    playback.pause();
    playback.classList.add("hidden");
    $("#snapVideoVolumeWrap")?.classList.add("hidden");
    still.classList.remove("hidden");
    studio.classList.add("manual-crop");
    still.onload = () => fitCrop(still, studio);
    still.src = url;
  }
  $("#snapCamera").classList.add("hidden");
  $("#snapCaptureBar").classList.add("hidden");
  $("#snapReviewBar").classList.remove("hidden");
  $("#snapSizeSheet").classList.toggle("hidden", !file.type.startsWith("image/"));
}

const cropFrames = new WeakMap();

function fitCrop(img, stage) {
  const box = stage.getBoundingClientRect();
  const ratio = (img.naturalWidth || 1) / (img.naturalHeight || 1);
  let width = box.width;
  let height = width / ratio;
  if (height < box.height) {
    height = box.height;
    width = height * ratio;
  }
  cropFrames.set(img, {
    scale: 1,
    baseWidth: width,
    baseHeight: height,
    left: (box.width - width) / 2,
    top: (box.height - height) / 2,
  });
  paintCrop(img);
}

function paintCrop(img) {
  const frame = cropFrames.get(img);
  if (!frame) return;
  img.style.width = `${frame.baseWidth * frame.scale}px`;
  img.style.height = `${frame.baseHeight * frame.scale}px`;
  img.style.left = `${frame.left}px`;
  img.style.top = `${frame.top}px`;
}

function zoomCrop(img, stage, clientX, clientY, factor) {
  const frame = cropFrames.get(img);
  if (!frame) return;
  const box = stage.getBoundingClientRect();
  const next = Math.min(5, Math.max(1, frame.scale * factor));
  const applied = next / frame.scale;
  const px = clientX - box.left;
  const py = clientY - box.top;
  frame.left = px - (px - frame.left) * applied;
  frame.top = py - (py - frame.top) * applied;
  frame.scale = next;
  paintCrop(img);
}

function bindCrop(img, stage) {
  if (!img || !stage || img.dataset.cropBound) return;
  img.dataset.cropBound = "1";
  stage.addEventListener("wheel", (event) => {
    if (img.classList.contains("hidden") || !cropFrames.get(img)) return;
    event.preventDefault();
    zoomCrop(img, stage, event.clientX, event.clientY, event.deltaY < 0 ? 1.08 : 1 / 1.08);
  }, { passive: false });
  const pointers = new Map();
  let pinch = 0;
  stage.addEventListener("pointerdown", (event) => {
    if (!cropFrames.get(img) || img.classList.contains("hidden")) return;
    if (event.target.closest("button, a, input, textarea, select, .snap-sheet, .snap-bar, .snap-top, .sound-sticker")) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  });
  stage.addEventListener("pointermove", (event) => {
    if (!pointers.has(event.pointerId)) return;
    const previous = pointers.get(event.pointerId);
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const frame = cropFrames.get(img);
    if (!frame) return;
    if (pointers.size >= 2) {
      const pts = [...pointers.values()];
      const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      if (pinch) {
        zoomCrop(img, stage, (pts[0].x + pts[1].x) / 2, (pts[0].y + pts[1].y) / 2, dist / pinch);
      }
      pinch = dist;
      return;
    }
    frame.left += event.clientX - previous.x;
    frame.top += event.clientY - previous.y;
    paintCrop(img);
  });
  const release = (event) => {
    pointers.delete(event.pointerId);
    if (pointers.size < 2) pinch = 0;
  };
  stage.addEventListener("pointerup", release);
  stage.addEventListener("pointercancel", release);
}

function exportCrop(file, img, stage) {
  const frame = file?.rrCrop || cropFrames.get(img);
  if (!file?.type?.startsWith("image/") || !frame || !stage) return Promise.resolve(file);
  const box = stage.getBoundingClientRect();
  return createImageBitmap(file).then((bitmap) => new Promise((resolve) => {
    const shownW = frame.baseWidth * frame.scale;
    const shownH = frame.baseHeight * frame.scale;
    const scaleX = bitmap.width / shownW;
    const scaleY = bitmap.height / shownH;
    const sx = Math.max(0, Math.min(bitmap.width - 1, -frame.left * scaleX));
    const sy = Math.max(0, Math.min(bitmap.height - 1, -frame.top * scaleY));
    const sw = Math.max(1, Math.min(bitmap.width - sx, box.width * scaleX));
    const sh = Math.max(1, Math.min(bitmap.height - sy, box.height * scaleY));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(sw));
    canvas.height = Math.max(1, Math.round(sh));
    canvas.getContext("2d").drawImage(bitmap, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
    bitmap.close?.();
    canvas.toBlob((blob) => {
      resolve(blob ? new File([blob], `rr-photo-${Date.now()}.jpg`, { type: "image/jpeg" }) : file);
    }, "image/jpeg", 0.92);
  }));
}

bindCrop($("#snapStill"), $("#streakComposer"));
bindCrop($("#postPreview"), $("#postPreviewWrap"));
bindCrop($("#avatarPreview"), $("#avatarCrop"));

function stopOtherAudio(current) {
  document.querySelectorAll("audio").forEach((audio) => {
    if (audio !== current) audio.pause();
  });
  if (state.snapAudio && state.snapAudio !== current) state.snapAudio.pause();
  if (state.storyAudio && state.storyAudio !== current) state.storyAudio.pause();
}

function chooseSnapSound(sound) {
  $("#streakSound").value = sound ? String(sound.id) : "";
  $("#snapSoundName").textContent = sound ? sound.name : "بدون صوت";
  $("#openSoundSheet").textContent = sound ? sound.name : "صوت";
  $$("#snapSoundList .snap-sound").forEach((button) => button.classList.toggle("active", button.dataset.id === String(sound?.id || "")));
  stopSnapAudio();
  const sticker = $("#soundSticker");
  if (sound?.audio_url) {
    const audio = warmSound(sound.audio_url);
    if (state.storyAudio && state.storyAudio !== audio) state.storyAudio.pause();
    state.snapAudio = audio;
    try { audio.currentTime = 0; } catch {}
    audio.play().catch(() => {});
    sticker.textContent = `♫ ${sound.name}`;
    sticker.style.left = "50%";
    sticker.style.top = "72%";
    sticker.classList.remove("hidden");
  } else {
    sticker.classList.add("hidden");
  }
  $("#snapSoundSheet").classList.add("hidden");
}

function stopSnapAudio() {
  state.snapAudio?.pause();
  state.snapAudio = null;
}

function renderSnapSounds() {
  const list = $("#snapSoundList");
  if (!list) return;
  list.replaceChildren();
  const sounds = state.librarySounds || [];
  const groups = [
    ["محفوظة", sounds.filter((sound) => sound.saved)],
    ["خاصة", sounds.filter((sound) => sound.owner_id === state.me?.id && sound.visibility === "private")],
    ["عامة", sounds.filter((sound) => sound.visibility === "public" && !sound.saved)],
  ];
  let shown = 0;
  groups.forEach(([title, items]) => {
    if (!items.length) return;
    const heading = document.createElement("strong");
    heading.className = "snap-sound-label";
    heading.textContent = title;
    list.append(heading);
    items.forEach((sound) => {
      shown += 1;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "snap-sound";
      button.dataset.id = sound.id;
      button.textContent = sound.creator_name ? `${sound.name} • ${sound.creator_name}` : sound.name;
      button.addEventListener("click", () => chooseSnapSound(sound));
      list.append(button);
    });
  });
  if (!shown) {
    const empty = document.createElement("p");
    empty.textContent = "لا توجد أصوات بعد. أنشئ صوتًا من صفحة الأصوات.";
    list.append(empty);
  }
}

function renderSnapPeople() {
  const box = $("#snapPeople");
  const select = $("#streakRecipients");
  if (!box || !select) return;
  box.replaceChildren();
  [...select.options].forEach((option) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = option.selected ? "active" : "";
    chip.textContent = option.textContent;
    chip.addEventListener("click", () => {
      option.selected = !option.selected;
      chip.classList.toggle("active", option.selected);
      if (option.selected) setAudience("direct");
    });
    box.append(chip);
  });
}

async function toggleAudioRecording(button, onComplete) {
  if (state.recorder?.state === "recording") {
    state.recorder.stop();
    button.textContent = button.dataset.idleText || "بدء التسجيل";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.recordedChunks = [];
    const recorder = new MediaRecorder(stream);
    state.recorder = recorder;
    recorder.ondataavailable = (event) => {
      if (event.data.size) state.recordedChunks.push(event.data);
    };
    recorder.onstop = () => {
      stream.getTracks().forEach((track) => track.stop());
      const blob = new Blob(state.recordedChunks, { type: recorder.mimeType || "audio/webm" });
      onComplete(new File([blob], `rr-voice-${Date.now()}.webm`, { type: blob.type }));
      state.recorder = null;
    };
    button.dataset.idleText = button.textContent;
    button.textContent = "إيقاف وحفظ التسجيل";
    recorder.start();
  } catch {
    toast("يجب السماح باستخدام الميكروفون");
  }
}

function resetStreakComposer() {
  stopSnapCamera();
  stopSnapAudio();
  $("#snapPlayback")?.pause();
  $("#streakComposer")?.classList.add("hidden");
  $("#snapFallback")?.classList.add("hidden");
  syncOverlay();
  if ($("#streakMediaInput")) $("#streakMediaInput").value = "";
  if ($("#streakCaption")) $("#streakCaption").value = "";
  if ($("#globalStreak")) setAudience("direct");
  if ($("#streakSound")) $("#streakSound").value = "";
  if ($("#snapSoundName")) $("#snapSoundName").textContent = "بدون صوت";
  state.socialMediaFile = null;
  state.snapSlides = [];
  renderSnapFilm();
  state.snapSource = null;
  state.socialOrigin = "gallery";
  $("#snapSizeSheet")?.classList.add("hidden");
  $("#snapVideoVolumeWrap")?.classList.add("hidden");
  if ($("#snapVideoVolume")) $("#snapVideoVolume").value = "1";
  if ($("#snapStill")) $("#snapStill").style.clipPath = "";
}

$("#sendStreak").addEventListener("click", async () => {
  if (!state.socialMediaFile) {
    toast("صوّر أو اختر ملفًا أولاً");
    return;
  }
  const recipients = [...$("#streakRecipients").selectedOptions].map((option) => Number(option.value));
  if (!$("#globalStreak").checked && !recipients.length) {
    toast("اختر مستلمًا أو فعّل الستريك العام");
    return;
  }
  const liveFrame = cropFrames.get($("#snapStill"));
  if (state.socialMediaFile && liveFrame) state.socialMediaFile.rrCrop = { ...liveFrame };
  const form = new FormData();
  for (const file of state.snapSlides) {
    const media = file.type.startsWith("image/")
      ? await exportCrop(file, $("#snapStill"), $("#streakComposer"))
      : file;
    form.append("media", media);
  }
  const sticker = $("#soundSticker");
  if ($("#streakSound").value && sticker && !sticker.classList.contains("hidden")) {
    const box = $("#streakComposer").getBoundingClientRect();
    const place = sticker.getBoundingClientRect();
    form.append("sound_x", String(((place.left - box.left) / box.width) * 100));
    form.append("sound_y", String(((place.top - box.top) / box.height) * 100));
  }
  form.append("recipients", JSON.stringify(recipients));
  form.append("audience", $("#globalStreak").checked ? "global" : "direct");
  form.append("origin", state.socialOrigin);
  form.append("caption", $("#streakCaption").value);
  form.append("sound_id", $("#streakSound").value);
  if (state.snapSlides.some((file) => file.type.startsWith("video/"))) {
    form.append("video_volume", $("#snapVideoVolume")?.value || "1");
  }
  $("#sendStreak").disabled = true;
  try {
    await api("/api/social/streaks", { method: "POST", body: form });
    resetStreakComposer();
    loadStreakFeed();
    toast("تم إرسال الستريك");
  } catch (error) {
    toast(error.message);
  } finally {
    $("#sendStreak").disabled = false;
  }
});

$$("[data-streak-feed]").forEach((button) => button.addEventListener("click", () => {
  $$("[data-streak-feed]").forEach((item) => item.classList.toggle("active", item === button));
  loadStreakFeed(button.dataset.streakFeed);
}));

async function loadStreakFeed(feed = document.querySelector("[data-streak-feed].active")?.dataset.streakFeed || "mine") {
  try {
    const data = await api(`/api/social/streaks?feed=${encodeURIComponent(feed)}`);
    const items = data.items || data.streaks || data.posts || [];
    renderStreakFeed(feed === "global" ? items.filter((item) => item.audience === "global") : items);
  } catch (error) {
    if (!String(error.message).includes("404")) toast(error.message);
  }
}

function renderStreakFeed(items) {
  const container = $("#streakFeed");
  container.replaceChildren();
  state.storyItems = items;
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "empty-posts";
    empty.textContent = "لا توجد ستريكات بعد";
    container.append(empty);
    return;
  }
  items.forEach((item, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `story-bubble${item.seen ? " seen" : ""}`;
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    setAvatar(avatar, {
      username: item.username || item.sender_name,
      role: item.role || item.sender_role || "user",
      avatar_url: item.avatar_url,
    });
    const name = document.createElement("small");
    const who = item.username || item.sender_name || "";
    const count = (item.slides || []).length;
    name.textContent = count > 1 ? `${who} • ${count}` : who;
    button.append(avatar, name);
    button.addEventListener("click", () => openStory(index));
    container.append(button);
  });
  warmFeed(items);
}

function warmSound(url) {
  if (!url) return null;
  const key = new URL(url, location.href).href;
  if (!state.warmAudio) state.warmAudio = new Map();
  let audio = state.warmAudio.get(key);
  if (!audio) {
    audio = new Audio();
    audio.preload = "auto";
    audio.loop = true;
    audio.playsInline = true;
    audio.src = key;
    try { audio.load(); } catch {}
    state.warmAudio.set(key, audio);
  }
  return audio;
}

function warmImage(url) {
  if (!url) return;
  if (!state.warmImages) state.warmImages = new Set();
  if (state.warmImages.has(url)) return;
  state.warmImages.add(url);
  const img = new Image();
  img.decoding = "async";
  img.src = url;
}

function warmStory(item) {
  if (!item) return;
  warmSound(item.sound_url);
  storySlides(item).forEach((slide) => {
    const kind = slide.media_type || "";
    if (kind === "video" || String(kind).startsWith("video")) return;
    warmImage(slide.media_url);
  });
}

function warmFeed(items) {
  (items || []).forEach((item, index) => {
    warmSound(item.sound_url);
    if (index < 8) warmStory(item);
  });
}

function storySlides(item) {
  if (item?.slides?.length) return item.slides;
  return [{ media_url: item.media_url, media_type: item.media_type || item.kind || "photo" }];
}

function openStory(index) {
  const item = state.storyItems[index];
  if (!item) {
    closeStory();
    return;
  }
  state.storyCursor = index;
  state.storySlide = 0;
  state.soundStory = null;
  $("#storyViewer").classList.remove("hidden");
  syncOverlay();
  warmStory(item);
  warmStory(state.storyItems[index + 1]);
  showStorySlide();
  if (item.sender_id !== state.me?.id && !item.seen) {
    item.seen = true;
    api(`/api/social/streaks/${item.id}/view`, { method: "POST", body: {} }).catch(() => {});
  }
}

function closeStory() {
  clearTimeout(state.storyTimer);
  clearTimeout(state.storyHoldTimer);
  state.storyAudio?.pause();
  state.storyAudio = null;
  state.soundStory = null;
  const video = $("#storyVideo");
  if (video && !video.paused) video.pause();
  video?.classList.add("hidden");
  $("#storyViewer")?.classList.add("hidden");
  $("#storyViewer")?.classList.remove("holding");
  syncOverlay();
  loadStreakFeed();
}

function paintStoryMeta(current) {
  const owner = current.sender_id === state.me?.id;
  const save = $("#saveStory");
  save.classList.toggle("hidden", owner);
  save.textContent = current.saved ? "محفوظ" : "حفظ";
  const box = $("#storyViewers");
  if (!owner) {
    box.textContent = "";
    return;
  }
  const names = (current.viewers || []).map((person) => (
    person.saved ? `${person.username} · حفظ` : person.username
  ));
  box.textContent = names.length ? `شاهده: ${names.join("  •  ")}` : "ما شافه أحد للحين";
}

function showStorySlide() {
  clearTimeout(state.storyTimer);
  const item = state.storyItems[state.storyCursor];
  if (!item) {
    closeStory();
    return;
  }
  const slides = storySlides(item);
  if (state.storySlide >= slides.length) {
    const next = state.storyCursor + 1;
    if (state.storyItems[next]) {
      state.paintedStory = null;
      openStory(next);
    } else {
      closeStory();
    }
    return;
  }
  if (state.storySlide < 0) {
    if (state.storyCursor === 0) {
      state.storySlide = 0;
    } else {
      state.storyCursor -= 1;
      state.storySlide = storySlides(state.storyItems[state.storyCursor]).length - 1;
    }
  }
  const slide = storySlides(state.storyItems[state.storyCursor])[state.storySlide];
  const current = state.storyItems[state.storyCursor];
  const slidesNow = storySlides(current);
  const progress = $("#storyProgress");
  if (progress.childElementCount !== slidesNow.length) {
    progress.replaceChildren();
    slidesNow.forEach(() => progress.append(document.createElement("span")));
  }
  [...progress.children].forEach((bar, index) => {
    bar.className = index < state.storySlide ? "seen" : index === state.storySlide ? "current" : "";
  });
  if (state.paintedStory !== state.storyCursor) {
    state.paintedStory = state.storyCursor;
    const who = $("#storyWho");
    who.replaceChildren();
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    setAvatar(avatar, {
      username: current.username || current.sender_name,
      role: current.role || current.sender_role || "user",
      avatar_url: current.avatar_url,
    });
    const label = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = current.username || current.sender_name || "";
    const detail = document.createElement("small");
    const people = (current.recipients || []).map((person) => person.username).filter(Boolean);
    detail.textContent = current.audience === "global" ? "عام" : (people.join("، ") || "لشخص");
    label.append(title, detail);
    who.append(avatar, label);
    const mine = current.sender_id === state.me?.id || state.me?.role === "developer";
    $("#deleteStory").classList.toggle("hidden", !mine);
  }
  paintStoryMeta(current);
  const storyKey = current.story_key || current.id;
  playStorySound(current, state.soundStory !== storyKey);
  state.soundStory = storyKey;
  const image = $("#storyImage");
  const video = $("#storyVideo");
  const kind = slide.media_type || "";
  const nextSlide = slidesNow[state.storySlide + 1];
  const nextKind = nextSlide?.media_type || "";
  if (nextSlide && nextKind !== "video" && !String(nextKind).startsWith("video")) warmImage(nextSlide.media_url);
  if (kind === "video" || kind.startsWith("video")) {
    image.classList.add("hidden");
    video.classList.remove("hidden");
    const nextSrc = new URL(slide.media_url, location.href).href;
    if (video.src !== nextSrc) video.src = slide.media_url;
    const level = Number(slide.video_volume ?? current.video_volume ?? 1);
    video.volume = Number.isFinite(level) ? level : 1;
    video.onended = null;
    video.play().then(() => playStorySound(current, false)).catch(() => {});
  } else {
    if (!video.paused) {
      video.addEventListener("pause", () => playStorySound(current, false), { once: true });
      video.pause();
    }
    video.classList.add("hidden");
    image.classList.remove("hidden");
    const nextSrc = new URL(slide.media_url, location.href).href;
    if (image.getAttribute("src") !== slide.media_url && image.src !== nextSrc) {
      image.decoding = "async";
      image.src = slide.media_url;
    }
  }
  const soundMark = $("#storySound");
  if (current.sound_name && current.sound_x != null && current.sound_y != null) {
    soundMark.textContent = `♫ ${current.sound_name}`;
    soundMark.style.left = `${current.sound_x}%`;
    soundMark.style.top = `${current.sound_y}%`;
    soundMark.classList.add("live");
    soundMark.classList.remove("hidden");
  } else {
    soundMark.classList.remove("live");
    soundMark.classList.add("hidden");
  }
  $("#storyCaption").textContent = current.caption || "";
}

function playStorySound(current, restart) {
  if (!current?.sound_url) {
    if (state.storyAudio && !state.storyAudio.paused) state.storyAudio.pause();
    state.storyAudio = null;
    return;
  }
  const audio = warmSound(current.sound_url);
  const same = state.storyAudio === audio;
  if (same && !restart && !audio.paused) return;
  if (state.snapAudio && state.snapAudio !== audio && !state.snapAudio.paused) state.snapAudio.pause();
  if (state.inlineAudio && state.inlineAudio !== audio && !state.inlineAudio.paused) state.inlineAudio.pause();
  if (state.storyAudio && state.storyAudio !== audio && !state.storyAudio.paused) state.storyAudio.pause();
  state.storyAudio = audio;
  if (restart) {
    try { audio.currentTime = 0; } catch {}
  }
  if (audio.paused || restart) audio.play().catch(() => {});
}

function stepStory(delta) {
  if (state.storySuppress) {
    state.storySuppress = false;
    return;
  }
  state.storySlide += delta;
  showStorySlide();
}
function bindStoryHold(button) {
  if (!button || button.dataset.hold) return;
  button.dataset.hold = "1";
  button.addEventListener("pointerdown", () => {
    clearTimeout(state.storyHoldTimer);
    state.storyHoldTimer = setTimeout(() => {
      state.storySuppress = true;
      $("#storyViewer")?.classList.add("holding");
      state.storyAudio?.pause();
      const video = $("#storyVideo");
      if (video && !video.classList.contains("hidden") && !video.paused) video.pause();
    }, 170);
  });
  const resume = (keepSuppress) => {
    clearTimeout(state.storyHoldTimer);
    if (!$("#storyViewer")?.classList.contains("holding")) return;
    $("#storyViewer").classList.remove("holding");
    if (!keepSuppress) state.storySuppress = false;
    const video = $("#storyVideo");
    if (video && !video.classList.contains("hidden")) video.play().catch(() => {});
    if (state.storyAudio?.paused) state.storyAudio.play().catch(() => {});
  };
  button.addEventListener("pointerup", () => resume(true));
  button.addEventListener("pointercancel", () => resume(false));
  button.addEventListener("pointerleave", () => resume(false));
}
$("#closeStory").addEventListener("click", closeStory);
$("#storyNext").addEventListener("click", () => stepStory(1));
$("#storyBack")?.addEventListener("click", () => stepStory(-1));
$("#storyPrev").addEventListener("click", () => stepStory(-1));
bindStoryHold($("#storyNext"));
bindStoryHold($("#storyBack"));
document.addEventListener("keydown", (event) => {
  if ($("#storyViewer")?.classList.contains("hidden")) return;
  if (event.key === "ArrowLeft") stepStory(1);
  if (event.key === "ArrowRight") stepStory(-1);
  if (event.key === "Escape") closeStory();
});
$("#saveStory").addEventListener("click", async () => {
  const item = state.storyItems[state.storyCursor];
  if (!item || item.sender_id === state.me?.id) return;
  const slide = storySlides(item)[state.storySlide] || item;
  try {
    const data = await api(`/api/social/streaks/${slide.id || item.id}/save`, { method: "POST", body: {} });
    item.saved = true;
    toast(data.saved ? "انحفظ الستريك وانتقل للمحادثة" : "الستريك محفوظ من قبل");
    closeStory();
  } catch (error) {
    toast(error.message);
  }
});
$("#deleteStory").addEventListener("click", async () => {
  const item = state.storyItems[state.storyCursor];
  if (!item) return;
  try {
    await api(`/api/social/streaks/${item.id}`, { method: "DELETE" });
    closeStory();
    loadStreakFeed();
    toast("تم حذف الستريك");
  } catch (error) {
    toast(error.message);
  }
});

$("#shortcutSelect").addEventListener("change", () => {
  const shortcut = state.shortcuts?.find((item) => item.id === Number($("#shortcutSelect").value));
  if (!shortcut) return;
  const members = new Set(
    (shortcut.member_ids || shortcut.members || []).map((member) =>
      typeof member === "object" ? Number(member.id) : Number(member),
    ),
  );
  [...$("#streakRecipients").options].forEach((option) => { option.selected = members.has(Number(option.value)); });
  setAudience("direct");
  renderSnapPeople();
});

function setAudience(mode) {
  const global = mode === "global";
  $("#globalStreak").checked = global;
  $("#audienceGlobal")?.classList.toggle("active", global);
  $("#audienceDirect")?.classList.toggle("active", !global);
  $("#snapPeople")?.classList.toggle("hidden", global);
  if (global) {
    [...$("#streakRecipients").options].forEach((option) => { option.selected = false; });
    renderSnapPeople();
  }
}
$("#audienceDirect")?.addEventListener("click", () => setAudience("direct"));
$("#audienceGlobal")?.addEventListener("click", () => setAudience("global"));

$("#newSoundButton").addEventListener("click", () => $("#soundComposer").classList.toggle("hidden"));
$("#cancelSound").addEventListener("click", () => {
  $("#soundComposer").classList.add("hidden");
  resetSoundTrim();
});

function clampSoundTrim() {
  const start = $("#soundTrimStart");
  const end = $("#soundTrimEnd");
  if (Number(start.value) > Number(end.value) - 0.1) {
    if (document.activeElement === start) end.value = String(Number(start.value) + 0.1);
    else start.value = String(Math.max(0, Number(end.value) - 0.1));
  }
  const from = Number(start.value).toFixed(1);
  const to = Number(end.value).toFixed(1);
  $("#soundTrimLabel").textContent = `${from} ث → ${to} ث`;
}

function isVideoSound(file) {
  return (file?.type || "").startsWith("video/") || /\.(mp4|mov|m4v)$/i.test(file?.name || "");
}

function fillTrim(duration) {
  const length = Math.max(0.2, duration);
  [$("#soundTrimStart"), $("#soundTrimEnd")].forEach((input) => {
    input.max = String(length);
    input.step = length > 30 ? "0.1" : "0.05";
  });
  $("#soundTrimStart").value = "0";
  $("#soundTrimEnd").value = String(length);
  $("#soundTrim").classList.remove("hidden");
  clampSoundTrim();
}

function readMediaDuration(file) {
  const url = URL.createObjectURL(file);
  state.trimUrl = url;
  const media = document.createElement(isVideoSound(file) ? "video" : "audio");
  media.preload = "metadata";
  media.playsInline = true;
  media.src = url;
  state.trimMedia = media;
  return new Promise((resolve, reject) => {
    media.addEventListener("loadedmetadata", () => resolve(media.duration), { once: true });
    media.addEventListener("error", () => reject(new Error("metadata")), { once: true });
  });
}

async function prepareSoundTrim(file) {
  resetSoundTrim();
  const video = isVideoSound(file);
  if (!video && file.size <= 24 * 1024 * 1024) {
    try {
      const ctx = new AudioContext();
      const buffer = await ctx.decodeAudioData(await file.arrayBuffer());
      await ctx.close();
      state.soundBuffer = buffer;
      state.trimUrl = URL.createObjectURL(file);
      $("#soundPreview").src = state.trimUrl;
      fillTrim(buffer.duration);
      return;
    } catch {}
  }
  try {
    const duration = await readMediaDuration(file);
    if (!Number.isFinite(duration) || duration <= 0) throw new Error("duration");
    $("#soundPreview").src = state.trimUrl;
    fillTrim(duration);
    if (video) toast("حرّك بداية القص ونهايته، ثم احفظ. بينقص الصوت من تسجيل الشاشة");
  } catch {
    toast("ما قدرت أفتح القص لهذا الملف");
  }
}

function resetSoundTrim() {
  state.soundBuffer = null;
  state.trimMedia?.pause();
  state.trimMedia = null;
  if (state.trimUrl) URL.revokeObjectURL(state.trimUrl);
  state.trimUrl = null;
  const preview = $("#soundPreview");
  if (preview) {
    preview.pause();
    preview.removeAttribute("src");
    preview.onTimeStop = null;
  }
  $("#soundTrim")?.classList.add("hidden");
}

function audioBufferToWav(buffer) {
  const channels = buffer.numberOfChannels;
  const rate = buffer.sampleRate;
  const samples = buffer.length;
  const dataSize = samples * channels * 2;
  const view = new DataView(new ArrayBuffer(44 + dataSize));
  const write = (offset, text) => { for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i)); };
  write(0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  write(8, "WAVE");
  write(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, channels, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * channels * 2, true);
  view.setUint16(32, channels * 2, true);
  view.setUint16(34, 16, true);
  write(36, "data");
  view.setUint32(40, dataSize, true);
  let offset = 44;
  const data = [];
  for (let channel = 0; channel < channels; channel += 1) data.push(buffer.getChannelData(channel));
  for (let i = 0; i < samples; i += 1) {
    for (let channel = 0; channel < channels; channel += 1) {
      const sample = Math.max(-1, Math.min(1, data[channel][i]));
      view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
      offset += 2;
    }
  }
  return new Blob([view], { type: "audio/wav" });
}

async function recordTrimmedRange(url, video, start, end) {
  const media = document.createElement(video ? "video" : "audio");
  media.playsInline = true;
  media.preload = "auto";
  media.src = url;
  media.style.cssText = "position:fixed;width:1px;height:1px;opacity:0;pointer-events:none";
  document.body.appendChild(media);
  try {
    await new Promise((resolve, reject) => {
      media.addEventListener("loadeddata", resolve, { once: true });
      media.addEventListener("error", () => reject(new Error("media")), { once: true });
    });
    const ctx = new AudioContext();
    if (ctx.state === "suspended") await ctx.resume();
    const source = ctx.createMediaElementSource(media);
    const dest = ctx.createMediaStreamDestination();
    source.connect(dest);
    const choices = ["audio/mp4", "audio/webm;codecs=opus", "audio/webm", "audio/aac"];
    const mime = choices.find((item) => window.MediaRecorder && MediaRecorder.isTypeSupported(item)) || "";
    if (!window.MediaRecorder) throw new Error("recorder");
    const recorder = new MediaRecorder(dest.stream, mime ? { mimeType: mime } : undefined);
    const chunks = [];
    recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
    const stopped = new Promise((resolve) => { recorder.onstop = resolve; });
    media.currentTime = Math.max(0, start);
    await new Promise((resolve) => media.addEventListener("seeked", resolve, { once: true }));
    recorder.start();
    await media.play();
    await new Promise((resolve) => {
      const watch = () => {
        if (media.currentTime >= end - 0.05 || media.ended) resolve();
        else requestAnimationFrame(watch);
      };
      watch();
    });
    media.pause();
    if (recorder.state !== "inactive") recorder.stop();
    await stopped;
    source.disconnect();
    await ctx.close();
    const type = (recorder.mimeType || mime || "audio/mp4").split(";")[0];
    const ext = type.includes("webm") ? "webm" : "m4a";
    return new File(chunks, `rr-sound-${Date.now()}.${ext}`, { type: type || "audio/mp4" });
  } finally {
    media.pause();
    media.remove();
  }
}

async function trimmedSoundFile(file) {
  const start = Number($("#soundTrimStart").value);
  const end = Number($("#soundTrimEnd").value);
  const buffer = state.soundBuffer;
  if (buffer) {
    const untouched = start <= 0.05 && end >= buffer.duration - 0.05;
    if (untouched && !isVideoSound(file)) return file;
    const startSample = Math.max(0, Math.floor(start * buffer.sampleRate));
    const endSample = Math.min(buffer.length, Math.ceil(end * buffer.sampleRate));
    const length = Math.max(1, endSample - startSample);
    const ctx = new AudioContext();
    const sliced = ctx.createBuffer(buffer.numberOfChannels, length, buffer.sampleRate);
    for (let channel = 0; channel < buffer.numberOfChannels; channel += 1) {
      sliced.getChannelData(channel).set(buffer.getChannelData(channel).subarray(startSample, endSample));
    }
    await ctx.close();
    return new File([audioBufferToWav(sliced)], `rr-sound-${Date.now()}.wav`, { type: "audio/wav" });
  }
  if (!state.trimUrl) return file;
  const untouched = start <= 0.05 && end >= Number($("#soundTrimEnd").max) - 0.05;
  if (untouched && !isVideoSound(file)) return file;
  return recordTrimmedRange(state.trimUrl, isVideoSound(file), start, end);
}
$("#soundFile").addEventListener("change", () => {
  const file = $("#soundFile").files[0];
  if (!file) return;
  state.recordedSoundFile = null;
  prepareSoundTrim(file);
});
$("#recordSoundButton").addEventListener("click", () =>
  toggleAudioRecording($("#recordSoundButton"), (file) => {
    state.recordedSoundFile = file;
    $("#soundFile").value = "";
    prepareSoundTrim(file);
    toast("تم تسجيل الصوت. قصّه إن حبيت، ثم اكتب اسمه واحفظه");
  }),
);
$("#soundTrimStart").addEventListener("input", clampSoundTrim);
$("#soundTrimEnd").addEventListener("input", clampSoundTrim);
$("#previewSoundTrim").addEventListener("click", () => {
  const audio = $("#soundPreview");
  const start = Number($("#soundTrimStart").value);
  const end = Number($("#soundTrimEnd").value);
  audio.currentTime = start;
  stopOtherAudio(audio);
  audio.play().catch(() => {});
  audio.onTimeStop = end;
});
$("#soundPreview").addEventListener("timeupdate", () => {
  const audio = $("#soundPreview");
  if (audio.onTimeStop != null && audio.currentTime >= audio.onTimeStop) {
    audio.pause();
    audio.onTimeStop = null;
  }
});
$("#saveSound").addEventListener("click", async () => {
  const source = $("#soundFile").files[0] || state.recordedSoundFile;
  const name = $("#soundName").value.trim();
  if (!source || !name) {
    toast("اختر أو سجّل صوتًا واكتب اسمه");
    return;
  }
  let file;
  try {
    if (isVideoSound(source)) toast("جاري قص الصوت...");
    file = await trimmedSoundFile(source);
  } catch {
    toast("ما قدرت أقص الصوت. جرّب مقطع أقصر");
    return;
  }
  const form = new FormData();
  form.append("audio", file);
  form.append("name", name);
  form.append("creator_name", $("#soundCreator").value.trim());
  form.append("visibility", $("#soundVisibility").value);
  try {
    await api("/api/social/sounds", { method: "POST", body: form });
    $("#soundComposer").classList.add("hidden");
    $("#soundFile").value = "";
    state.recordedSoundFile = null;
    $("#soundName").value = "";
    $("#soundCreator").value = "";
    resetSoundTrim();
    loadSounds();
    toast("تم حفظ الصوت");
  } catch (error) {
    toast(error.message);
  }
});

$$("[data-sound-tab]").forEach((button) => button.addEventListener("click", () => {
  $$("[data-sound-tab]").forEach((item) => item.classList.toggle("active", item === button));
  loadSounds(button.dataset.soundTab);
}));

async function loadSounds(scope = document.querySelector("[data-sound-tab].active")?.dataset.soundTab || "public") {
  try {
    const [soundData, shortcutData] = await Promise.all([
      api(`/api/social/sounds?scope=${encodeURIComponent(scope)}`),
      api("/api/social/shortcuts"),
    ]);
    const allSounds = soundData.sounds || soundData.items || [];
    state.librarySounds = allSounds;
    allSounds.forEach((sound) => warmSound(sound.audio_url));
    const sounds = scope === "mine"
      ? allSounds.filter((sound) => sound.owner_id === state.me.id && sound.visibility === "private")
      : scope === "saved"
        ? allSounds.filter((sound) => sound.saved)
        : allSounds.filter((sound) => sound.visibility === "public");
    renderSounds(sounds, scope);
    renderSnapSounds();
    state.shortcuts = shortcutData.shortcuts || [];
    renderShortcuts();
    const soundSelect = $("#streakSound");
    const current = soundSelect.value;
    soundSelect.replaceChildren(new Option("بدون صوت", ""));
    allSounds.forEach((sound) => soundSelect.append(new Option(sound.name, sound.id)));
    soundSelect.value = current;
  } catch (error) {
    if (!String(error.message).includes("404")) toast(error.message);
  }
}

function renderSounds(sounds, scope = "public") {
  const container = $("#soundsList");
  container.replaceChildren();
  if (!sounds.length) {
    const empty = document.createElement("div");
    empty.className = "empty-posts";
    empty.textContent = scope === "saved"
      ? "ما حفظت أي صوت بعد"
      : scope === "mine"
        ? "ما عندك أصوات خاصة"
        : "لا توجد أصوات عامة";
    container.append(empty);
    return;
  }
  sounds.forEach((sound) => {
    const card = document.createElement("article");
    card.className = "sound-card";
    const meta = document.createElement("div");
    const name = document.createElement("strong");
    name.textContent = sound.name;
    const creator = document.createElement("small");
    creator.textContent = sound.creator_name || sound.owner_name || "بدون اسم";
    meta.append(name, creator);
    const audio = document.createElement("audio");
    audio.controls = true;
    audio.preload = "none";
    audio.playsInline = true;
    audio.src = sound.audio_url || sound.url || `/api/social/media/${encodeURIComponent(sound.filename)}`;
    audio.addEventListener("play", () => stopOtherAudio(audio));
    card.append(meta, audio);
    if (sound.visibility === "public") {
      const keep = document.createElement("button");
      keep.type = "button";
      keep.className = "secondary-button";
      keep.textContent = sound.saved ? "إزالة من المحفوظة" : "حفظ";
      keep.addEventListener("click", async () => {
        try {
          const data = await api(`/api/social/sounds/${sound.id}/save`, { method: "POST", body: {} });
          sound.saved = data.saved;
          toast(data.saved ? "انحفظ الصوت" : "انشال من المحفوظة");
          loadSounds();
        } catch (error) {
          toast(error.message);
        }
      });
      card.append(keep);
    }
    if (sound.owner_id === state.me?.id || state.me?.role === "developer") {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "secondary-button";
      remove.textContent = "حذف";
      remove.addEventListener("click", async () => {
        try {
          await api(`/api/social/sounds/${sound.id}`, { method: "DELETE" });
          loadSounds();
          toast("تم حذف الصوت");
        } catch (error) {
          toast(error.message);
        }
      });
      card.append(remove);
    }
    container.append(card);
  });
}

$("#manageShortcuts").addEventListener("click", () => $("#shortcutsPanel").classList.toggle("hidden"));
$("#saveShortcut").addEventListener("click", async () => {
  const name = $("#shortcutName").value.trim();
  const memberIds = [...$("#shortcutMembers").selectedOptions].map((option) => Number(option.value));
  if (!name || !memberIds.length) {
    toast("اكتب اسم الاختصار واختر مستخدمًا واحدًا على الأقل");
    return;
  }
  try {
    await api("/api/social/shortcuts", { method: "POST", body: { name, members: memberIds } });
    $("#shortcutName").value = "";
    await loadSounds();
    toast("تم حفظ الاختصار");
  } catch (error) {
    toast(error.message);
  }
});

function renderShortcuts() {
  const select = $("#shortcutSelect");
  select.replaceChildren(new Option("اختصار مستلمين", ""));
  const list = $("#shortcutsList");
  list.replaceChildren();
  (state.shortcuts || []).forEach((shortcut) => {
    select.append(new Option(shortcut.name, shortcut.id));
    const row = document.createElement("div");
    row.className = "audit-log";
    const name = document.createElement("span");
    name.textContent = `${shortcut.name} • ${(shortcut.member_ids || shortcut.members || []).length} مستخدم`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "حذف";
    remove.addEventListener("click", async () => {
      try {
        await api(`/api/social/shortcuts/${shortcut.id}`, { method: "DELETE" });
        loadSounds();
      } catch (error) { toast(error.message); }
    });
    row.append(name, remove);
    list.append(row);
  });
}

$$("[data-game-type]").forEach((button) => button.addEventListener("click", async () => {
  try {
    const data = await api("/api/social/rooms", {
      method: "POST",
      body: {
        name: `${gameName(button.dataset.gameType)} — ${state.me.username}`,
        game_type: button.dataset.gameType,
        visibility: $("#publicGameToggle").checked ? "public" : "private",
      },
    });
    const roomData = await api(`/api/social/rooms/${data.id}`);
    openGameRoom(roomData.room);
  } catch (error) {
    toast(error.message);
  }
}));
$("#refreshGames").addEventListener("click", loadGameRooms);
$("#leaveGame").addEventListener("click", async () => {
  const room = state.activeRoom;
  stopGameVoice();
  state.activeRoom = null;
  clearInterval(state.gameTimer);
  clearInterval(state.roomCloseTimer);
  $("#gameRoom").classList.add("hidden");
  $("#gamesHome").classList.remove("hidden");
  $("#balootRules").classList.add("hidden");
  if (room) {
    try { await api(`/api/social/rooms/${room.id}/leave`, { method: "POST" }); } catch {}
  }
  loadGameRooms();
});
$("#shareGame").addEventListener("click", async () => {
  if (!state.activeRoom) return;
  const url = new URL(location.href);
  url.search = "";
  url.searchParams.set("room", state.activeRoom.code);
  try {
    if (navigator.share) await navigator.share({ title: `لعبة ${gameName(state.activeRoom.game_type)} في RR`, url: url.toString() });
    else {
      await navigator.clipboard.writeText(url.toString());
      toast("تم نسخ رابط دعوة اللعبة");
    }
  } catch (error) {
    if (error.name !== "AbortError") toast("تعذّرت مشاركة اللعبة");
  }
});

async function loadGameRooms() {
  try {
    const data = await api("/api/social/rooms");
    const container = $("#publicRooms");
    container.replaceChildren();
    (data.rooms || []).forEach((room) => {
      const card = document.createElement("article");
      card.className = "room-card";
      const title = document.createElement("strong");
      title.textContent = gameName(room.game_type);
      const details = document.createElement("small");
      const count = room.players?.length ?? room.player_count ?? 0;
      details.textContent = `${room.host_name || "غرفة عامة"} • ${count} لاعبين • ${room.code || ""}`;
      const join = document.createElement("button");
      join.type = "button";
      join.textContent = "دخول اللعبة";
      join.addEventListener("click", () => joinGameRoom(room.id, room.code));
      card.append(title, details, join);
      container.append(card);
    });
    if (!(data.rooms || []).length) {
      const empty = document.createElement("div");
      empty.className = "empty-posts";
      empty.textContent = "لا توجد ألعاب عامة الآن. أنشئ أول لعبة.";
      container.append(empty);
    }
  } catch (error) {
    if (!String(error.message).includes("404")) toast(error.message);
  }
}

function gameName(type) {
  return { xo: "إكس أو", uno: "أونو", seenjeem: "سين جيم", baloot: "بلوت سعودي" }[type] || type;
}

async function joinGameRoom(idOrCode, knownCode = null) {
  try {
    let roomId = Number.isInteger(idOrCode) ? idOrCode : null;
    if (roomId) {
      await api(`/api/social/rooms/${roomId}/join`, {
        method: "POST",
        body: knownCode ? { code: knownCode } : {},
      });
    } else {
      await api("/api/social/rooms/join", { method: "POST", body: { code: idOrCode } });
      const rooms = await api("/api/social/rooms");
      roomId = rooms.rooms.find((room) => room.code === String(idOrCode).toUpperCase())?.id;
    }
    if (!roomId) throw new Error("تعذّر العثور على غرفة اللعبة");
    const data = await api(`/api/social/rooms/${roomId}`);
    openGameRoom(data.room);
  } catch (error) {
    toast(error.message);
  }
}

function openGameRoom(room) {
  const sameRoom = state.gameVoice?.roomId === room.id;
  state.activeRoom = room;
  $("#gamesHome").classList.add("hidden");
  $("#gameRoom").classList.remove("hidden");
  $("#gameRoomTitle").textContent = gameName(room.game_type);
  $("#gameRoomCode").textContent = `رمز الغرفة: ${room.code}`;
  renderGameRoom(room);
  if (!sameRoom) startGameVoice(room);
  else syncGameVoicePeers(room);
}

async function refreshActiveRoom() {
  if (!state.activeRoom) return;
  try {
    const data = await api(`/api/social/rooms/${state.activeRoom.id}`);
    openGameRoom(data.room || data);
  } catch {}
}

function exitClosedRoom() {
  stopGameVoice();
  state.activeRoom = null;
  clearInterval(state.gameTimer);
  clearInterval(state.roomCloseTimer);
  $("#gameRoom").classList.add("hidden");
  $("#gamesHome").classList.remove("hidden");
  $("#balootRules").classList.add("hidden");
  toast("انقفلت اللعبة لأن ما فيها لاعبين كافيين");
  loadGameRooms();
}

function renderGameRoom(room) {
  const lobby = $("#gameLobby");
  lobby.replaceChildren();
  (room.players || []).forEach((player) => {
    const chip = document.createElement("span");
    chip.className = "player-chip";
    chip.textContent = `${player.username}${player.team ? ` • فريق ${player.team}` : ""}`;
    lobby.append(chip);
  });
  clearInterval(state.roomCloseTimer);
  if ((room.players || []).length < 2 && room.closes_at) {
    const note = document.createElement("p");
    note.className = "room-close-note";
    lobby.append(note);
    const tick = () => {
      const left = Math.max(0, Math.ceil((new Date(room.closes_at).getTime() - Date.now()) / 1000));
      note.textContent = left
        ? `تنقفل الغرفة بعد ${left} ثانية إذا ما دخل لاعب ثاني`
        : "جاري إقفال الغرفة";
    };
    tick();
    state.roomCloseTimer = setInterval(tick, 250);
  }
  const board = $("#gameBoard");
  board.replaceChildren();
  if (room.game_type === "xo") renderXO(room, board);
  if (room.game_type === "uno") renderUNO(room, board);
  if (room.game_type === "seenjeem") renderSeenJeem(room, board);
  if (room.game_type === "baloot") renderBaloot(room, board);
  renderGameMessages(room.messages || room.chat || []);
}

function renderXO(room, container) {
  const stateData = room.state || {};
  if (stateData.phase === "lobby") {
    const start = document.createElement("button");
    start.className = "primary-small";
    start.textContent = "بدء إكس أو";
    start.addEventListener("click", () => gameAction("start", {}));
    container.append(start);
  }
  const status = document.createElement("p");
  const turnPlayer = room.players.find((player) => player.id === stateData.turn);
  const winnerPlayer = room.players.find((player) => player.id === stateData.winner);
  status.textContent = stateData.winner
    ? `الفائز: ${winnerPlayer?.username || (stateData.winner === "draw" ? "تعادل" : stateData.winner)}`
    : `الدور: ${turnPlayer?.username || "بانتظار لاعب"}`;
  const board = document.createElement("div");
  board.className = "xo-board";
  (stateData.board || Array(9).fill("")).forEach((value, index) => {
    const cell = document.createElement("button");
    cell.type = "button";
    cell.textContent = value || "";
    cell.disabled = Boolean(value || stateData.winner);
    cell.addEventListener("click", () => gameAction("xo/move", { index }));
    board.append(cell);
  });
  container.append(status, board);
}

const UNO_COLORS = [["red", "أحمر"], ["yellow", "أصفر"], ["green", "أخضر"], ["blue", "أزرق"]];
const UNO_LABELS = { skip: "تخطي", reverse: "عكس", draw2: "+2", wild: "لون", draw4: "+4" };

function renderUNO(room, container) {
  const game = room.state || {};
  const table = document.createElement("div");
  table.className = "uno-table";
  const status = document.createElement("p");
  const currentId = game.player_order?.[game.turn_index];
  const current = room.players.find((player) => player.id === currentId);
  const winner = room.players.find((player) => player.id === game.winner);
  const colorName = Object.fromEntries(UNO_COLORS)[game.current_color] || "";
  status.textContent = game.winner
    ? `الفائز: ${winner?.username || game.winner}`
    : game.phase === "playing"
      ? `الدور: ${current?.username || "..."}${colorName ? ` • اللون: ${colorName}` : ""}`
      : "بانتظار بدء اللعبة";
  table.append(status);
  if (game.phase !== "playing" && game.phase !== "finished") {
    const start = document.createElement("button");
    start.className = "primary-small";
    start.textContent = "بدء أونو";
    start.addEventListener("click", () => gameAction("start", {}));
    table.append(start);
  } else if (game.phase === "playing") {
    const counts = document.createElement("p");
    counts.textContent = (room.players || []).map((player) => {
      const total = game.hand_counts?.[player.id] ?? game.hand_counts?.[String(player.id)] ?? 0;
      return `${player.username}: ${total}`;
    }).join(" • ");
    const discard = document.createElement("div");
    discard.className = "uno-discard";
    const caption = document.createElement("small");
    caption.textContent = "آخر ورقة";
    discard.append(caption);
    const topCard = Array.isArray(game.discard) ? game.discard[game.discard.length - 1] : game.discard;
    if (topCard) discard.append(createUnoCard(topCard, false));
    const hand = document.createElement("div");
    hand.className = "uno-hand";
    (game.your_hand || []).forEach((card, index) => {
      const element = createUnoCard(card, true);
      element.addEventListener("click", () => {
        if (card.color === "wild") {
          chooseUnoColor(table, (color) => gameAction("uno/play", { card_index: index, color }));
          return;
        }
        gameAction("uno/play", { card_index: index, color: null });
      });
      hand.append(element);
    });
    const draw = document.createElement("button");
    draw.className = "primary-small";
    draw.textContent = "سحب ورقة";
    draw.addEventListener("click", () => gameAction("uno/draw", {}));
    table.append(counts, discard, hand, draw);
  }
  container.append(table);
}

function chooseUnoColor(table, onChoose) {
  table.querySelector(".uno-colors")?.remove();
  const picker = document.createElement("div");
  picker.className = "uno-colors";
  UNO_COLORS.forEach(([value, label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `uno-${value}`;
    button.textContent = label;
    button.addEventListener("click", () => onChoose(value));
    picker.append(button);
  });
  table.append(picker);
}

function createUnoCard(card, interactive) {
  const element = document.createElement(interactive ? "button" : "span");
  if (interactive) element.type = "button";
  element.className = `uno-card uno-${card.color || "wild"}`;
  element.textContent = UNO_LABELS[card.value] || card.label || card.value || "?";
  return element;
}

function seenQuestions() {
  return [100, 200, 400, 600].flatMap((points) => [{ points, slot: 0 }, { points, slot: 1 }]);
}

function pickSeenTopic(category, question, holder) {
  holder.querySelector(".topic-picker")?.remove();
  const topics = category.topics || [];
  if (!topics.length) {
    gameAction("seenjeem/select", {
      category: category.name,
      points: question.points,
      slot: question.slot || 0,
    });
    return;
  }
  const picker = document.createElement("div");
  picker.className = "topic-picker";
  const title = document.createElement("strong");
  title.textContent = `اختر فئة ${category.name}`;
  picker.append(title);
  topics.forEach((topic) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = topic.name;
    button.addEventListener("click", () => gameAction("seenjeem/select", {
      category: category.name,
      topic: topic.name,
      points: question.points,
      slot: question.slot || 0,
    }));
    picker.append(button);
  });
  holder.append(picker);
}

function renderSeenJeem(room, container) {
  const game = room.state || {};
  const catalog = game.catalog || [];
  const byName = new Map(catalog.map((item) => [item.name, item]));
  const phase = game.phase || (game.started ? "playing" : "lobby");
  if (phase === "lobby") {
    const setup = document.createElement("div");
    setup.className = "quiz-setup";
    setup.innerHTML = `
      <h3>سين جيم</h3>
      <input id="teamOneName" placeholder="اسم الفريق الأول" value="الفريق الأول">
      <input id="teamTwoName" placeholder="اسم الفريق الثاني" value="الفريق الثاني">
      <p>اختر الفئات. كل فئة لها صورتها، وداخلها فرعان قبل ما يطلع السؤال.</p>
      <div id="quizCategories" class="quiz-categories"></div>
      <button id="startQuiz" class="primary-small" type="button">بدء اللعبة</button>`;
    container.append(setup);
    const holder = setup.querySelector("#quizCategories");
    catalog.forEach((category) => {
      const label = document.createElement("label");
      label.className = "quiz-pick";
      const image = document.createElement("img");
      image.src = category.image;
      image.alt = category.name;
      image.decoding = "async";
      const name = document.createElement("span");
      name.textContent = category.name;
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = category.name;
      label.append(image, name, checkbox);
      holder.append(label);
    });
    setup.querySelector("#startQuiz").addEventListener("click", () => {
      const categories = [...holder.querySelectorAll("input:checked")].map((input) => input.value);
      if (!categories.length) {
        toast("اختر فئة واحدة على الأقل");
        return;
      }
      gameAction("seenjeem/setup", {
        team_one: setup.querySelector("#teamOneName").value,
        team_two: setup.querySelector("#teamTwoName").value,
        categories,
      });
    });
    return;
  }
  const teamOne = game.teams?.[0] || game.team_one || { name: "الفريق الأول", score: 0 };
  const teamTwo = game.teams?.[1] || game.team_two || { name: "الفريق الثاني", score: 0 };
  game.team_one = teamOne;
  game.team_two = teamTwo;
  const scores = document.createElement("div");
  scores.className = "quiz-scores";
  [teamOne, teamTwo].forEach((team, index) => {
    const chip = document.createElement("div");
    chip.className = `quiz-score${phase !== "finished" && game.turn === index ? " turn" : ""}`;
    const points = document.createElement("b");
    points.textContent = team.score || 0;
    const name = document.createElement("span");
    name.textContent = team.name;
    chip.append(points, name);
    scores.append(chip);
  });
  container.append(scores);
  if (phase === "finished") {
    const done = document.createElement("p");
    const winner = game.winner === "draw" ? "تعادل" : game.teams?.[game.winner]?.name;
    done.textContent = winner ? `انتهت اللعبة: ${winner}` : "انتهت اللعبة";
    container.append(done);
  }
  if (game.active_question) {
    renderActiveQuestion(room, game, container);
    return;
  }
  if (phase !== "finished") {
    const turn = document.createElement("p");
    turn.textContent = `الدور: ${game.teams?.[game.turn]?.name || ""}`;
    container.append(turn);
  }
  const board = document.createElement("div");
  board.className = "quiz-board";
  (game.categories || []).forEach((category) => {
    const info = byName.get(category.name || category) || { name: category.name || category, questions: seenQuestions() };
    const column = document.createElement("section");
    column.className = "quiz-column";
    const head = document.createElement("div");
    head.className = "quiz-head";
    if (info.image) {
      const image = document.createElement("img");
      image.src = info.image;
      image.alt = info.name;
      image.decoding = "async";
      head.append(image);
    }
    const title = document.createElement("strong");
    title.textContent = info.name;
    head.append(title);
    column.append(head);
    (info.questions || seenQuestions()).forEach((question) => {
      const key = `${info.name}:${question.points}:${question.slot || 0}`;
      const used = (game.used || []).includes(key);
      const button = document.createElement("button");
      button.className = `quiz-cell${used ? " used" : ""}`;
      button.textContent = question.points;
      button.disabled = Boolean(used || phase === "finished");
      button.addEventListener("click", () => pickSeenTopic(info, question, column));
      column.append(button);
    });
    board.append(column);
  });
  container.append(board);
}

function renderActiveQuestion(room, game, container) {
  const question = game.active_question;
  const catalog = new Map((game.catalog || []).map((item) => [item.name, item]));
  const card = document.createElement("div");
  card.className = "question-card";
  const imageSource = catalog.get(question.category)?.image;
  if (imageSource) {
    const image = document.createElement("img");
    image.src = imageSource;
    image.alt = question.category;
    image.className = "question-banner";
    image.decoding = "async";
    card.append(image);
  }
  const meta = document.createElement("p");
  meta.textContent = `${question.category}${question.topic ? ` / ${question.topic}` : ""} • ${question.points} نقطة • ${question.passed ? "فرصة الفريق الثاني" : "فرصة الفريق الأول"}`;
  const timer = document.createElement("div");
  timer.className = "question-timer";
  const text = document.createElement("h2");
  text.textContent = question.question;
  const answer = document.createElement("p");
  answer.className = "hidden";
  answer.textContent = `الإجابة: ${question.answer || "عند مضيف اللعبة"}`;
  const reveal = document.createElement("button");
  reveal.className = "secondary-button";
  reveal.textContent = "إظهار الإجابة للطرفين";
  if (question.revealed && question.answer) answer.classList.remove("hidden");
  if (room.host?.id === state.me?.id && !question.revealed) {
    reveal.addEventListener("click", () => gameAction("seenjeem/reveal", {}));
  } else {
    reveal.classList.add("hidden");
  }
  const pass = document.createElement("button");
  pass.className = "secondary-button";
  pass.textContent = question.passed ? "انتقلت الفرصة، وللفريق الثاني 60 ثانية" : "تمرير للفريق الثاني";
  pass.disabled = Boolean(question.passed);
  pass.addEventListener("click", () => gameAction("seenjeem/pass", {}));
  const controls = document.createElement("div");
  controls.className = "composer-actions";
  ["one", "two", "none"].forEach((team) => {
    const button = document.createElement("button");
    button.className = team === "none" ? "secondary-button" : "primary-small";
    button.textContent = team === "one" ? game.team_one.name : team === "two" ? game.team_two.name : "لا أحد";
    button.addEventListener("click", () => gameAction("seenjeem/resolve", {
      team: team === "one" ? 0 : team === "two" ? 1 : null,
    }));
    controls.append(button);
  });
  card.append(meta, timer, text, answer, reveal, pass, controls);
  container.append(card);
  clearInterval(state.gameTimer);
  const isHost = room.host?.id === state.me?.id;
  state.gameTimer = setInterval(() => {
    const remaining = Math.max(0, Math.ceil((new Date(question.deadline).getTime() - Date.now()) / 1000));
    timer.textContent = `${remaining} ثانية`;
    if (!remaining) {
      clearInterval(state.gameTimer);
      if (isHost && !question.passed) gameAction("seenjeem/pass", {});
    }
  }, 250);
}

async function renderBaloot(room, container) {
  const note = document.createElement("div");
  note.className = "question-card";
  note.innerHTML = "<h3>البلوت السعودي</h3><p>أربعة لاعبين، فريقان، والشريك أمامك. تبدأ اللعبة عند اكتمال المقاعد.</p>";
  const rules = document.createElement("button");
  rules.className = "secondary-button";
  rules.textContent = "عرض قوانين البلوت";
  rules.addEventListener("click", loadBalootRules);
  const start = document.createElement("button");
  start.className = "primary-small";
  start.textContent = "تأكيد المقاعد وبدء البلوت";
  start.addEventListener("click", () => gameAction("start", {}));
  note.append(rules, start);
  container.append(note);
}

async function loadBalootRules() {
  try {
    const data = await api("/api/social/baloot/rules");
    const rules = data.rules || data;
    const projects = rules.projects
      ? Object.entries(rules.projects).map(([name, value]) => `${name}: ${value}`).join("، ")
      : "سرا، خمسين، مائة، أربعمائة، وبلوت";
    $("#balootRules").innerHTML = `
      <h2>قوانين البلوت السعودي</h2>
      <h3>الأساس</h3><p>${rules.deck?.cards || 32} ورقة، ${rules.players || 4} لاعبين في فريقين، والفوز عند ${rules.target_score || 152} بنط.</p>
      <h3>التوزيع والشراء</h3><p>${rules.deal?.description || "يوزّع 3 ثم 2، ثم تظهر ورقة الشراء. اللعب صن أو حكم."}</p>
      <h3>المشاريع</h3><p>${projects}</p>
      <h3>الشات</h3><p>شات البلوت عام لكل اللاعبين داخل الغرفة.</p>`;
    $("#balootRules").classList.remove("hidden");
  } catch (error) { toast(error.message); }
}

async function gameAction(action, body) {
  if (!state.activeRoom) return;
  try {
    const roomId = state.activeRoom.id;
    let endpoint = action;
    let payload = body;
    if (action === "xo/move") payload = { position: body.index };
    if (action === "uno/play") {
      endpoint = "uno/action";
      payload = { action: "play", card_index: body.card_index, color: body.color };
    }
    if (action === "uno/draw") {
      endpoint = "uno/action";
      payload = { action: "draw" };
    }
    if (action === "seenjeem/setup") payload = { teams: [body.team_one, body.team_two], categories: body.categories };
    const data = await api(`/api/social/rooms/${roomId}/${endpoint}`, {
      method: "POST", body: payload,
    });
    await refreshActiveRoom();
  } catch (error) { toast(error.message); }
}

$("#gameChatForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = $("#gameChatInput").value.trim();
  if (!body || !state.activeRoom) return;
  try {
    await api(`/api/social/rooms/${state.activeRoom.id}/chat`, {
      method: "POST", body: { body },
    });
    $("#gameChatInput").value = "";
    await refreshActiveRoom();
  } catch (error) { toast(error.message); }
});

function renderGameMessages(messages) {
  const container = $("#gameMessages");
  container.replaceChildren();
  messages.forEach((message) => {
    const row = document.createElement("div");
    row.className = "game-message";
    const name = document.createElement("strong");
    name.textContent = `${message.username}: `;
    row.append(name, document.createTextNode(message.body));
    container.append(row);
  });
  container.scrollTop = container.scrollHeight;
}

function emptyGameVoice(roomId = null) {
  return { roomId, stream: null, muted: true, peers: new Map(), audios: new Map() };
}

function signalVoice(targetId, kind, payload) {
  const voice = state.gameVoice;
  if (!voice?.roomId || !state.socket?.connected) return;
  const body = payload?.toJSON ? payload.toJSON() : payload;
  state.socket.emit("game-voice:signal", {
    room_id: voice.roomId,
    target_id: targetId,
    kind,
    payload: body,
  });
}

function updateGameMicButton() {
  const button = $("#gameMic");
  if (!button) return;
  const live = Boolean(state.gameVoice && !state.gameVoice.muted);
  button.textContent = live ? "المايك شغال" : "المايك مغلق";
  button.classList.toggle("live", live);
}

function dropVoicePeer(peerId) {
  const voice = state.gameVoice;
  if (!voice) return;
  voice.peers.get(peerId)?.close();
  voice.peers.delete(peerId);
  voice.audios.get(peerId)?.remove();
  voice.audios.delete(peerId);
}

function ensureVoicePeer(peerId, asOfferer) {
  const voice = state.gameVoice;
  if (!voice) return null;
  if (voice.peers.has(peerId)) return voice.peers.get(peerId);
  const peer = new RTCPeerConnection({ iceServers: [{ urls: "stun:stun.l.google.com:19302" }] });
  voice.peers.set(peerId, peer);
  peer.onicecandidate = ({ candidate }) => {
    if (candidate) signalVoice(peerId, "ice", candidate);
  };
  peer.ontrack = (event) => {
    let audio = voice.audios.get(peerId);
    if (!audio) {
      audio = document.createElement("audio");
      audio.autoplay = true;
      audio.playsInline = true;
      voice.audios.set(peerId, audio);
      document.body.append(audio);
    }
    audio.srcObject = event.streams[0];
    audio.play().catch(() => {});
  };
  if (asOfferer) {
    if (voice.stream) voice.stream.getTracks().forEach((track) => peer.addTrack(track, voice.stream));
    else peer.addTransceiver("audio", { direction: "recvonly" });
  }
  return peer;
}

async function connectVoicePeer(peerId) {
  const peer = ensureVoicePeer(peerId, true);
  if (!peer || peer.signalingState !== "stable") return;
  const offer = await peer.createOffer();
  await peer.setLocalDescription(offer);
  signalVoice(peerId, "offer", peer.localDescription);
}

function startGameVoice(room) {
  stopGameVoice();
  state.gameVoice = emptyGameVoice(room.id);
  updateGameMicButton();
  syncGameVoicePeers(room);
}

function syncGameVoicePeers(room) {
  const voice = state.gameVoice;
  if (!voice || voice.roomId !== room.id) return;
  const ids = new Set((room.players || []).map((player) => player.id));
  [...voice.peers.keys()].forEach((peerId) => {
    if (!ids.has(peerId)) dropVoicePeer(peerId);
  });
  (room.players || []).forEach((player) => {
    if (player.id !== state.me.id && state.me.id < player.id && !voice.peers.has(player.id)) {
      connectVoicePeer(player.id).catch(() => {});
    }
  });
}

function stopGameVoice() {
  const voice = state.gameVoice;
  if (!voice) return;
  voice.stream?.getTracks().forEach((track) => track.stop());
  [...voice.peers.keys()].forEach(dropVoicePeer);
  state.gameVoice = null;
  updateGameMicButton();
}

async function handleGameVoiceSignal(data) {
  const voice = state.gameVoice;
  if (!voice || data.room_id !== voice.roomId || data.user_id === state.me?.id) return;
  const peer = ensureVoicePeer(data.user_id, false);
  if (!peer) return;
  try {
    if (data.kind === "offer") {
      if (peer.signalingState === "have-local-offer" && state.me.id > data.user_id) {
        await peer.setLocalDescription({ type: "rollback" });
      }
      await peer.setRemoteDescription(data.payload);
      const answer = await peer.createAnswer();
      await peer.setLocalDescription(answer);
      signalVoice(data.user_id, "answer", peer.localDescription);
    } else if (data.kind === "answer") {
      if (!peer.currentRemoteDescription) await peer.setRemoteDescription(data.payload);
    } else if (data.kind === "ice" && data.payload) {
      await peer.addIceCandidate(data.payload);
    }
  } catch {}
}

async function toggleGameMic() {
  if (!state.gameVoice) return;
  const voice = state.gameVoice;
  const enabling = voice.muted;
  if (enabling && !voice.stream) {
    try {
      voice.stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
    } catch {
      toast("اسمح بالميكروفون إذا تبي تتكلم");
      return;
    }
    const track = voice.stream.getAudioTracks()[0];
    if (track) track.enabled = false;
    for (const [peerId, peer] of voice.peers) {
      const sender = peer.getSenders().find((item) => !item.track || item.track.kind === "audio");
      if (sender && track) await sender.replaceTrack(track);
      else if (track) peer.addTrack(track, voice.stream);
      try { await connectVoicePeer(peerId); } catch {}
    }
    (state.activeRoom?.players || []).forEach((player) => {
      if (player.id !== state.me.id && !voice.peers.has(player.id)) {
        connectVoicePeer(player.id).catch(() => {});
      }
    });
  }
  voice.muted = !enabling;
  voice.stream?.getAudioTracks().forEach((track) => { track.enabled = enabling; });
  updateGameMicButton();
}

$("#gameMic").addEventListener("click", () => { toggleGameMic().catch(() => toast("تعذّر تشغيل المايك")); });

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    $("#adminModal").classList.add("hidden");
    $("#chatMenu").classList.add("hidden");
  }
});

boot();
