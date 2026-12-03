"use strict";

const byId = id => document.getElementById(id);
const dayNames = ["Pon", "Wt", "Śr", "Czw", "Pt", "Sob", "Nd"];
const fullDays = ["Poniedziałek", "Wtorek", "Środa", "Czwartek", "Piątek", "Sobota", "Niedziela"];
const pad = number => String(number).padStart(2, "0");
const card = (tag, content, className) => {
  const element = document.createElement(tag);
  if (content !== undefined) element.textContent = content;
  if (className) element.className = className;
  return element;
};
let minute = 30;
let state = {alarms: [], xp: 0, palette: "fabryczny", font: "fabryczna"};
let proof = null;
let ringing = null;
let sound = null;
let pollBusy = false;
let ringActionBusy = false;
let freshId = null;
let adminAuth = "";
let openChannel;
let pendingWake;

async function api(path, data) {
  let response;
  try {
    response = await fetch("/api/" + path, data === undefined ? {} : {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
    });
  } catch {
    throw new Error("Brak połączenia z budzikiem. Sprawdź, czy program w Pythonie nadal działa.");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Nie udało się wykonać operacji.");
  return result;
}

function notice(message = "") {
  byId("notice").textContent = message;
  byId("notice").hidden = !message;
}

function changeView() {
  const candidate = location.hash.slice(1);
  const target = ["nastawnik", "pamiec", "pass", "docs"].includes(candidate) ? candidate : "nastawnik";
  document.querySelectorAll(".view").forEach(section => { section.hidden = section.id !== target; });
  document.querySelectorAll("nav a").forEach(link => {
    const active = link.hash === "#" + target;
    link.classList.toggle("selected", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
}

function drawClock() {
  const stamp = pad(byId("hour").value) + ":" + pad(minute);
  byId("minuteValue").textContent = pad(minute);
  byId("timeText").textContent = stamp;
  byId("heroTime").textContent = stamp;
}

function clockTick() {
  const now = new Date();
  byId("wallclock").textContent = [now.getHours(), now.getMinutes(), now.getSeconds()].map(pad).join(":");
  const hour = now.getHours() + now.getMinutes() / 60;
  const factor = Math.max(0, Math.min(1, (Math.abs(hour - 12) - 5) / 5));
  byId("shade").style.opacity = byId("immersive").checked ? (0.25 * factor).toFixed(3) : 0;
}

function gravity() {
  if (byId("nastawnik").hidden || document.querySelector("dialog[open]")) return;
  const pieces = [...document.querySelectorAll(".fallable, .days label, .stageheader>span")];
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  for (const element of pieces.filter(() => Math.random() < 0.65)) {
    if (element.getAnimations().length) continue;
    const distance = reduced ? 4 : 20 + Math.random() * 47;
    const angle = reduced ? 0 : (Math.random() - 0.5) * 21;
    const floor = 'translateY(' + distance + 'px) rotate(' + angle + 'deg)';
    element.animate([
      {transform: "none", offset: 0, easing: "ease-in"},
      {transform: floor, offset: 0.30, easing: "ease-out"},
      {transform: 'translateY(' + distance * 0.57 + 'px)', offset: 0.44, easing: "ease-in"},
      {transform: floor, offset: 0.57}, {transform: floor, offset: 0.78, easing: "ease-out"},
      {transform: "none", offset: 1}
    ], {duration: reduced ? 450 : 1700, delay: Math.random() * 200});
  }
}

function collect() {
  return {name: byId("alarmName").value, hour: Number(byId("hour").value), minute,
    days: [...document.querySelectorAll("#days input:checked")].map(el => Number(el.value)),
    snooze: byId("snooze").valueAsNumber, volume: Number(byId("volume").value)};
}

function renderArchive() {
  const area = byId("archive");
  area.replaceChildren();
  byId("receipt").hidden = freshId === null;
  if (freshId !== null) byId("receipt").textContent = "Zapisano alarm nr " + freshId + ".";
  if (!state.alarms.length) {
    const empty = card("div", undefined, "empty panel");
    const link = card("a", "Otwórz nastawnik →", "textlink");
    link.href = "#nastawnik";
    empty.append(card("h2", "Pamięć jest pusta"), card("p", "Zatwierdzone alarmy pojawią się w tym miejscu."), link);
    area.append(empty);
  }
  for (const alarm of state.alarms) {
    const item = card("article", undefined, "archive-card panel");
    const time = pad(alarm.hour) + ":" + pad(alarm.minute);
    const setting = card("div");
    setting.append(card("h2", alarm.name),
      card("p", alarm.days.map(index => dayNames[index]).join(" · ") +
        "   /   Drzemka " + alarm.snooze + " min   /   Głośność " + alarm.volume + "%"));
    const next = alarm.next ? new Date(alarm.next).toLocaleString("pl-PL", {weekday:"short", day:"numeric",
      month:"short", year:"numeric", hour:"2-digit", minute:"2-digit"}) : "";
    const status = alarm.ringing ? "Alarm dzwoni" : alarm.enabled ?
      (alarm.snoozing ? "Odłożona pobudka: " : "Najbliższy sygnał: ") + next : "Alarm nieaktywny";
    setting.append(card("p", status));
    if (alarm.delay) setting.append(card("p", "Przyznane spóźnienie: +" + alarm.delay + " min.", "drift"));
    const label = card("label");
    const toggle = card("input");
    toggle.type = "checkbox"; toggle.checked = alarm.enabled;
    label.append(toggle, document.createTextNode("Aktywny"));
    toggle.addEventListener("change", async () => {
      toggle.disabled = true;
      try { applyState(await api("alarm", {id:alarm.id, action:"enable", enabled:toggle.checked})); notice(); }
      catch (err) { toggle.checked = alarm.enabled; notice(err.message); }
      finally { toggle.disabled = false; }
    });
    item.append(card("div", time, "archive-time"), setting, label);
    area.append(item);
  }
}

const palettes = [["fabryczny","Studio nocne",0],["arbuz","Arbuz",1],["bursztyn","Bursztyn",3],["ocean","Ocean",4],["irys","Irys",5],["menta","Mięta",6]];
const fonts = [["fabryczna","Fabryczny",0],["maszyna","Maszyna do pisania",2],["gazeta","Gazeta",3],["rounded","Zaokrąglona",4],["wingdings","Wingdings",5]];
function options(id, choices, current) {
  const select = byId(id);
  select.replaceChildren();
  for (const [value, label, cost] of choices) {
    const option = new Option(label + (cost > state.xp ? " · od " + cost + " st." : ""), value);
    option.disabled = cost > state.xp;
    select.add(option);
  }
  select.value = current;
}

function applyState(fetched) {
  state = fetched;
  byId("alarmCount").textContent = state.alarms.length;
  document.documentElement.dataset.palette = state.palette;
  document.documentElement.dataset.font = state.font;
  renderArchive();
  byId("xp").textContent = "Stemple: " + state.xp;
  const progress = byId("progress");
  progress.replaceChildren();
  ["Kolory fabryczne","Paleta Arbuz","Krój Maszyna","Bursztyn i Gazeta","Ocean i Zaokrąglona","Irys i Wingdings","Mięta"].forEach((label, index) => {
    const tile = card("div", undefined, "track" + (state.xp >= index ? " earned" : ""));
    tile.append(card("strong", String(index).padStart(2, "0")), card("small", label));
    progress.append(tile);
  });
  options("palette", palettes, state.palette);
  options("font", fonts, state.font);
  drawClock();
}

async function changeStyle() {
  try {
    applyState(await api("style", {palette: byId("palette").value, font: byId("font").value}));
    notice();
  } catch (err) { applyState(state); notice(err.message); }
}

async function showProof(result) {
  if (result.saved !== undefined) {
    freshId = result.saved;
    applyState(await api("state"));
    byId("verification").close();
    proof = null;
    location.hash = "pamiec";
    return;
  }
  proof = result;
  byId("stepLabel").textContent = "WERYFIKACJA · " + (proof.step + 1) + " Z 4";
  byId("proofTitle").textContent = proof.title;
  byId("prompt").textContent = proof.prompt;
  byId("sample").textContent = proof.sample;
  byId("hint").textContent = proof.hint || "";
  byId("answer").value = "";
  byId("proofError").textContent = "";
  const target = proof.kind === "target";
  byId("targetBox").hidden = !target;
  byId("answer").hidden = target;
  byId("answer").required = !target;
  document.querySelector("label[for=answer]").hidden = target;
  byId("nextProof").hidden = target;
  byId("sample").hidden = target;
  byId("nextProof").textContent = proof.step === 3 ? "Zapisz alarm →" : "Sprawdź →";
  if (!byId("verification").open) byId("verification").showModal();
  (target ? byId("targetBox").firstElementChild : byId("answer")).focus();
}

function enableAudio() {
  try {
    sound ??= new AudioContext();
    if (sound.state === "suspended") sound.resume().catch(() => {});
  } catch { /* Sygnał wizualny działa także bez wyjścia audio. */ }
}

function beep() {
  if (!ringing || !ringing.volume || !sound || sound.state !== "running") return;
  const gain = sound.createGain();
  const osc = sound.createOscillator();
  const t = sound.currentTime;
  osc.frequency.setValueAtTime(660, t);
  osc.frequency.setValueAtTime(880, t + 0.14);
  gain.gain.setValueAtTime(0, t);
  gain.gain.linearRampToValueAtTime(0.13 * ringing.volume / 100, t + 0.025);
  gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.42);
  osc.connect(gain); gain.connect(sound.destination);
  osc.onended = () => { osc.disconnect(); gain.disconnect(); };
  osc.start(t); osc.stop(t + 0.43);
}

async function poll() {
  if (pollBusy || ringActionBusy) return;
  pollBusy = true;
  try {
    const result = await api("poll", {});
    if (ringActionBusy) return;
    if (byId("notice").dataset.connection === "lost") {
      notice(); delete byId("notice").dataset.connection;
    }
    const hadPrompt = Boolean(pendingWake);
    showPending(result.ringing.length ? null : result.pending[0]);
    const next = result.ringing[0] || null;
    if (next?.id === ringing?.id) {
      if (hadPrompt && !pendingWake) applyState(await api("state"));
      return;
    }
    ringing = next;
    if (next) {
      startTuning();
      byId("ringName").textContent = next.name;
      byId("ringInfo").textContent = "Godzina nastawy " + pad(next.hour) + ":" + pad(next.minute) +
        " · Głośność " + next.volume + "%";
      byId("snoozeRing").textContent = "Drzemka · " + next.snooze + " min";
      byId("ringError").textContent = "";
      if (byId("channel87").open) byId("channel87").close();
      if (!byId("ring").open) byId("ring").showModal();
      beep();
    } else if (byId("ring").open) byId("ring").close();
    applyState(await api("state"));
  } catch (err) { notice(err.message); byId("notice").dataset.connection = "lost"; }
  finally { pollBusy = false; }
}

function showPending(item) {
  const box = byId("preWake");
  pendingWake = item;
  if (!item) { if (box.open) box.close(); return; }
  byId("preInfo").textContent = item.name + " · " + item.due.slice(11,16) + ". Bez potwierdzenia pobudka przesunie się o godzinę.";
  if (!box.open) box.showModal();
}

function startTuning() {
  let round = 0;
  const game = byId("wakeGame"), prompt = byId("wakePrompt");
  function pass() {
    if (round === 3) return ringAction("dismiss");
    round++; render();
  }
  function button(label, click) {
    const b = card("button", label); b.onclick = click; game.append(b); return b;
  }
  function render() {
    game.replaceChildren(); game.className = "";
    byId("ringError").textContent = "";
    byId("station").textContent = "Pobudka · " + (round+1) + " / 4";
    if (round === 0) {
      prompt.textContent = "Złap uciekającą kropkę."; game.className = "arena"; button("●",pass);
    } else if (round === 1) {
      prompt.textContent = "Naciśnij liczby rosnąco."; let expected = 1;
      const order = [[2,3,1],[3,1,2],[2,1,3]][Math.floor(Math.random()*3)];
      for (const n of order) button(n, event => {
        if (n !== expected) { render(); byId("ringError").textContent="Od początku tej rundy."; return; }
        event.currentTarget.disabled = true; if (++expected === 4) pass();
      });
    } else if (round === 2) {
      const target = 3 + Math.floor(Math.random()*16);
      prompt.textContent = "Ustaw suwak dokładnie na " + target + ".";
      const slider = card("input"); slider.type="range"; slider.min=0; slider.max=20; slider.value=0;
      slider.setAttribute("aria-label","Strojenie"); const value = card("output","0");
      slider.oninput = () => {value.textContent=slider.value;}; game.append(slider,value);
      button("Zatwierdź", () => Number(slider.value)===target ? pass() : byId("ringError").textContent="Jeszcze nie ta wartość.");
    } else {
      prompt.textContent = "Kliknij kolor liter, którymi zapisano słowo.";
      const labels=["Fiolet","Mięta","Róż"], colors=["#bc9aff","#5de6ac","#ff92c0"];
      const ink=Math.floor(Math.random()*3), word=card("strong",labels[(ink+1)%3]);
      word.style.color=colors[ink]; game.append(word);
      labels.forEach((v,i)=>button(v,()=> i===ink ? pass() : byId("ringError").textContent="Spójrz na kolor liter."));
    }
  }
  render();
}
async function ringAction(action) {
  if (!ringing || ringActionBusy) return;
  ringActionBusy = true;
  try {
    applyState(await api("alarm", {id:ringing.id, action}));
    ringing = null;
    byId("ring").close();
  } catch (err) { byId("ringError").textContent = err.message; }
  finally { ringActionBusy = false; }
}

// Rozpoznajemy kliknięcia w istniejące strzałki. Zmiana minut działa przy każdym kliknięciu.
function setupServiceChannel() {
  const dialog = byId("channel87");
  const slot = byId("videoSlot");
  let remaining = 0;
  let right = false;
  const target = byId("closeChannel");
  const placeTarget = () => {
    const area = byId("hunt");
    const width = Math.max(0, area.clientWidth - target.offsetWidth);
    const height = Math.max(0, area.clientHeight - target.offsetHeight);
    target.style.left = width * ((right ? 0.7 : 0) + Math.random() * 0.3) + "px";
    target.style.top = height * Math.random() + "px";
    right = !right;
  };
  new ResizeObserver(() => { if (dialog.open) placeTarget(); }).observe(byId("hunt"));
  const labelTarget = () => {
    target.textContent = ["Łap X", "Jeszcze tu!", "Pudło? Klikaj!"][remaining % 3] + " × " + remaining;
    target.setAttribute("aria-label", "Traf w cel. Pozostało " + remaining);
  };

  openChannel = () => {
    remaining = 11 + Math.floor(Math.random() * 13);
    labelTarget();
    dialog.showModal();
    document.documentElement.requestFullscreen?.().catch(() => {});
    placeTarget();
    const player = document.createElement("video");
    player.playsInline = player.loop = player.autoplay = true;
    player.disablePictureInPicture = true;
    player.disableRemotePlayback = true;
    player.muted = false;
    player.oncontextmenu = event => event.preventDefault();
    player.onpause = () => {
      if (dialog.open && player.isConnected && !player.error) player.play().catch(() => {});
    };
    player.src = "/1.mp4";
    player.onerror = () => slot.replaceChildren(card("p", "Nie udało się otworzyć pliku 1.mp4."));
    player.play().catch(() => {});
    slot.replaceChildren(player);
  };

  target.onclick = () => {
    if (--remaining === 0) dialog.close();
    else { labelTarget(); placeTarget(); }
  };
  dialog.addEventListener("cancel", event => event.preventDefault());
  dialog.addEventListener("close", () => {
    slot.replaceChildren();
    if (document.fullscreenElement === document.documentElement) document.exitFullscreen().catch(() => {});
  });
  window.addEventListener("hashchange", () => {

    if (dialog.open) dialog.close();
  });
}

function initialize() {
  setupServiceChannel();
  setupGames();
  dayNames.forEach((name, i) => {
    const label = card("label");
    const checkbox = card("input");
    checkbox.type = "checkbox"; checkbox.value = i; checkbox.checked = i < 5;
    checkbox.setAttribute("aria-label", fullDays[i]);
    label.append(checkbox, card("span", name)); byId("days").append(label);
  });
  drawClock(); clockTick(); changeView();
  byId("volume").oninput = () => { byId("volumeValue").textContent = byId("volume").value + "%"; };
  byId("immersive").onchange = clockTick;
  byId("accept").onclick = async () => {
    byId("accept").disabled = true;
    try { notice(); await showProof(await api("start", collect())); }
    catch (err) { notice(err.message); byId("notice").scrollIntoView({block:"nearest"}); }
    finally { byId("accept").disabled = false; }
  };
  byId("closeVerify").onclick = () => byId("verification").close();
  byId("targetBox").firstElementChild.onclick = () => { byId("answer").value="HIT"; byId("proofForm").requestSubmit(); };
  byId("proofForm").onsubmit = async event => {
    event.preventDefault();
    if (byId("nextProof").disabled) return;
    byId("nextProof").disabled = true;
    try { await showProof(await api("verify", {token:proof.token, step:proof.step, answer:byId("answer").value})); }
    catch (err) { byId("proofError").textContent = err.message; byId("answer").select(); }
    finally { byId("nextProof").disabled = false; }
  };
  byId("palette").onchange = changeStyle; byId("font").onchange = changeStyle;
  setupExtras();
  {
    byId("testRing").onclick = async event => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        enableAudio();
        const response = await fetch("/admin/test", {method:"POST", headers:{"Content-Type":"application/json",Authorization:adminAuth}, body:"{}"});
        if (!response.ok) throw new Error("Nie udało się wywołać próby.");
        byId("testStatus").textContent = "Próba uruchomiona.";
        await poll();
      } catch (error) { byId("testStatus").textContent = error.message; }
      finally { button.disabled = false; }
    };
  }
  byId("snoozeRing").onclick = () => ringAction("snooze");
  byId("ring").addEventListener("cancel", event => event.preventDefault());
  window.addEventListener("hashchange", () => {
    changeView();
    if (!byId("pamiec").hidden || !byId("pass").hidden) api("state").then(applyState).catch(err => notice(err.message));
  });
  window.addEventListener("pointerdown", enableAudio);
  window.addEventListener("keydown", event => {
    enableAudio();
    if (event.key.toLowerCase() === "g" && !event.ctrlKey && !event.altKey && !event.metaKey &&
        !event.target.matches("input,textarea,select") && !event.repeat) gravity();
  });
  api("state").then(applyState).catch(err => notice(err.message));
  poll();
  setInterval(clockTick, 1000);
  setInterval(poll, 1800);
  setInterval(beep, 1400);

}
initialize();

function setupGames() {
  const hour = byId("hour"), dial = byId("dial"), aim = byId("aim");
  const setHour = value => {
    hour.value = (value + 24) % 24;
    byId("hourText").textContent = pad(hour.value);
    dial.style.setProperty("--angle", (Number(hour.value) * 15) + "deg");
    drawClock();
  };
  function point(event) {
    const rect = dial.getBoundingClientRect();
    const x = event.clientX - rect.left - rect.width / 2;
    const y = event.clientY - rect.top - rect.height / 2;
    if (Math.hypot(x, y) > rect.width * .15) setHour(Math.round(Math.atan2(x, -y) * 12 / Math.PI));
  }
  dial.onpointerdown = event => { dial.setPointerCapture(event.pointerId); point(event); };
  dial.onpointermove = event => { if (dial.hasPointerCapture(event.pointerId)) point(event); };
  dial.onkeydown = event => {
    if (!["ArrowLeft","ArrowRight","ArrowDown","ArrowUp","Enter"," "].includes(event.key)) return;
    event.preventDefault();
    setHour(Number(hour.value) + (["ArrowLeft","ArrowDown"].includes(event.key) ? -1 : 1));
  };
  setHour(7);
  aim.oninput = () => { byId("throw").textContent = "Rzuć o :" + pad(aim.value); };
  const ball = byId("ball"), basket = byId("basket");
  const shoot = byId("throw");
  shoot.onclick = async () => {
    shoot.disabled = true;
    const position = ball.offsetLeft;
    const hit = Math.abs(position + ball.offsetWidth / 2 - basket.offsetLeft - basket.offsetWidth / 2) <= basket.offsetWidth / 2;
    ball.style.animationPlayState = "paused";
    const flight = ball.animate([{transform:"translateY(0)"},{transform:"translateY(-13px)",offset:.25},{transform:"translateY(43px)"}],{duration:420});
    await flight.finished;
    if (hit) {
      minute = Number(aim.value); drawClock();
      basket.style.left = (16 + Math.random() * 60) + "%";
    }
    byId("score").textContent = hit ? "Kosz! Ustawiono :" + pad(minute) : "Pudło! Spróbuj jeszcze raz.";
    ball.style.animationPlayState = "running"; shoot.disabled = false;
  };
  const effects = [
    ["rotate(0deg)", "rotate(360deg)"],
    ["translateX(0)", "translateX(18px)", "translateX(-12px)", "translateX(0)"],
    ["translateY(0)", "translateY(-13px)", "translateY(4px)", "translateY(0)"],
    ["scale(1)", "scale(.78)", "scale(1.05)", "scale(1)"],
    ["skewX(0deg)", "skewX(12deg)", "skewX(-9deg)", "skewX(0deg)"],
    ["perspective(500px) rotateY(0deg)", "perspective(500px) rotateY(360deg)"]
  ];
  let remaining = [];
  function animateClock() {
    if (document.hidden || byId("nastawnik").hidden || document.querySelector("dialog[open]") ||
        matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (!remaining.length) remaining = effects.slice();
    const [effect] = remaining.splice(Math.floor(Math.random()*remaining.length), 1);
    const frames = effect.map(transform => ({transform}));
    const timing = {duration:1050, easing:"ease-in-out"};
    document.querySelector(".instrument").animate(frames, timing);
    const control = Math.random() < .5 ? dial : shoot;
    control.animate(frames, timing);
  }
  setInterval(animateClock, 3500);
}

function setupExtras() {
  byId("adminLink").onclick = e => { e.preventDefault(); byId("login").showModal(); };
  if (location.pathname.startsWith("/admin")) byId("login").showModal();
  byId("leaveLogin").onclick = () => byId("login").close();
  byId("loginForm").onsubmit = async e => {
    e.preventDefault(); const user=byId("user").value, password=byId("pw").value;
    try {
      const response=await fetch("/api/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({user,password})});
      if(!response.ok) throw Error("Niepoprawny login lub hasło.");
      const result=await response.json(); byId("loginForm").reset(); byId("loginError").textContent="";
      byId("login").close();
      if(result.mode==="channel") { adminAuth=""; byId("adminPanel").hidden=true; openChannel(); }
      else {adminAuth="Bearer "+result.token; byId("adminPanel").hidden=false; byId("testRing").focus();}
    } catch(err){byId("loginError").textContent=err.message;}
  };
  byId("confirmWake").onclick=async () => {
    if (!pendingWake) return;
    try { await api("confirm",pendingWake); showPending(null); } catch(err){notice(err.message);}
  };
  byId("preWake").oncancel=e=>e.preventDefault();
  const key=byId("xorKey");
  fetch("/docs.xor").then(r=>r.arrayBuffer()).then(buf=>{
    const bytes=new Uint8Array(buf);
    const scroll = byId("docScroll");
    const cat = byId("docCat");
    const decoder = new TextDecoder();
    const preview = Array.from(bytes.slice(0,120), b => b.toString(16).padStart(2,"0")).join(" ");
    const update = () => {
      const k = key.valueAsNumber;
      const valid = Number.isInteger(k) && k >= 0 && k <= 256;
      const troll = valid && [1,69,256].includes(k);
      const decoded = valid ? decoder.decode(bytes.map(b => b ^ k)) : "";
      const unlocked = valid && decoded.startsWith("Budzik\n");
      byId("troll").hidden = !troll;
      scroll.hidden = troll;
      scroll.classList.toggle("unlocked", unlocked);
      scroll.scrollTop = 0;
      byId("docEnding").hidden = !unlocked;
      if (unlocked) {
        const [intro, message] = decoded.split("\n\n");
        byId("docText").textContent = intro;
        byId("docMessage").textContent = message;
        if (!cat.hasAttribute("src")) cat.src = "/3.gif";
      } else {
        cat.removeAttribute("src");
        byId("docMessage").textContent = "";
        byId("docText").textContent = valid ? decoded : (key.value ? "Zakres klucza: 0–256." : preview);
      }
    };
    key.oninput=update;update();
  }).catch(()=>{byId("docText").textContent="Nie udało się odczytać instrukcji.";});
}
