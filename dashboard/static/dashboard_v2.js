// 위협도 대시보드 v2 화면 전용. dashboard.js 다음에 읽는다 (templates/dashboard/dashboard_v2.html).
// 기능(API·박스·표·패널·지도)은 dashboard.js 그대로 쓰고, 여기서는 v2 에만 있는 칸을 그린다:
//   대응수준 카드 · 커스텀 타임라인(재생·탐색·이벤트 마커) · 전차 위협도 순위 카드
// dashboard.js 는 고치지 않고, 그 전역 함수 render / renderPanelA / highlight 를 감싸 끝난 뒤 새 칸을 갱신한다.

/* ===== 표시용 상수 ===== */
const LEVEL_NAME = { 1: "즉시 보고", 2: "우선 감시", 3: "지속 감시", 4: "관심" };
const SVG = (path, size = 28) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
const LEVEL_ICON = {                                                         // 색 말고도 모양으로 단계 구분 (흑백 출력·색약)
    1: SVG('<path d="M7.86 2h8.28L22 7.86v8.28L16.14 22H7.86L2 16.14V7.86z"/><path d="M12 8v4M12 16h.01"/>'),       // 팔각형 !
    2: SVG('<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4M12 17h.01"/>'),  // 삼각형 !
    3: SVG('<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>'),                                        // 원 !
    4: SVG('<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>'),                     // 방패 ✓
};
const ICON_PLAY = SVG('<path d="M6 3v18l15-9z"/>', 20);
const ICON_PAUSE = SVG('<path d="M7 4h3v16H7zM14 4h3v16h-3z"/>', 20);
const RATES = [0.5, 1, 2];                                                   // 속도 버튼이 도는 값 (시작은 dashboard.js PLAYBACK_RATE)
const vid = $("frame-video");
const mmss = (s) => (Number.isFinite(s) ? `${pad(Math.floor(s / 60))}:${pad(Math.floor(s % 60))}` : "00:00");

/* ===== dashboard.js 함수 감싸기 ===== */
const BOX_CAT = { "전차": "tank", "미확인": "tank", "기갑차": "vehicle", "포병": "vehicle", "인원": "person" };  // 영상 박스 색 = 분류
const _render = render, _renderPanelA = renderPanelA, _highlight = highlight, _renderBoxes = renderBoxes;
render = function () { _render(); renderTanks(); buildMarkers(); };      // 새 분석 결과
renderBoxes = function () {                                                                 // 박스에 분류 클래스 (cat-tank 등)
    _renderBoxes();
    const cat = Object.fromEntries(targets.map((t) => [t.tracking_id, BOX_CAT[t.category]]));
    document.querySelectorAll(".bbox").forEach((b) => b.classList.add(`cat-${cat[b.dataset.id] || "vehicle"}`));
};
renderPanelA = function () { _renderPanelA(); renderLevelCard(); notifyLevel(); };                         // 단계 변화 (영상 재생 중 live 포함)
highlight = function () {                                                                    // 표적 선택 강조
    _highlight();
    document.querySelectorAll("[data-tid]").forEach((el) => {
        el.classList.toggle("selected", el.dataset.tid === selectedId);
        if (el.matches("button")) el.setAttribute("aria-pressed", String(el.dataset.tid === selectedId));
    });
};

/* ===== 대응수준 카드 ===== */
function shownClusters() {                                                   // 재생 중이면 지금 화면에 있는 군집만, 지금 프레임 값으로
    return live ? data.clusters.filter((c) => live.clusters[c.cluster_id]).map((c) => ({ ...c, ...live.clusters[c.cluster_id] }))
        : data.clusters;
}
function renderLevelCard() {
    if (!data) return;
    const stage = effectiveStage(), ai = aiStage();
    const top = shownClusters().slice().sort((a, b) => a.level - b.level || b.score - a.score)[0];  // 가장 위급한 군집
    $("pa-panel").dataset.level = stage;
    $("lv-icon").innerHTML = LEVEL_ICON[stage];
    $("lv-num").textContent = stage;
    $("lv-name").textContent = LEVEL_NAME[stage];
    const cmd = top && targets.some((t) => t.cluster_id === top.cluster_id && t.is_commander);
    $("lv-reason").textContent = top
        ? [`${top.echelon.name}급 ${top.echelon.n}대`, cmd && "지휘전차 포함", `군집점수 ${Math.round(top.score)}`,
           commanderStage != null && `AI 권고 ${ai}단계`].filter(Boolean).join(" · ")
        : "탐지 표적 없음";
}

/* ===== 전차 위협도 순위 카드 (영상 아래) ===== */
function keyTags(t) {                                                        // 첫 줄 태그 2개: 지휘관 조치·부품·검토 순
    return [t.is_core && "핵심표적", t.is_commander && "지휘전차", t.count_held && "중복 의심", t.has_cope_cage && "cope cage",
            t.is_unknown && "분석관 검토", t.is_new && "신규"].filter(Boolean).slice(0, 2);
}

function axisTags(t) {                                                       // 둘째 줄 태그 2개: 가장 높은·낮은 지수 ('방호력 강점', '기동력 약점')
    const sc = t.scores || t.est_scores;                                     // 미확인·변형은 계열 상위25% 추정값
    if (!sc) return [];
    const ax = ["firepower", "mobility", "protection"].sort((a, b) => sc[b] - sc[a]);
    return [`${STAT_LABEL[ax[0]]} 강점`, `${STAT_LABEL[ax[2]]} 약점`];
}

function renderTanks() {
    const ranked = targets.filter((t) => t.rank != null);                    // 전차·미확인 (위협도 순)
    $("tank-count").textContent = `(${ranked.length})`;
    // 카드 1장 = crop · 순위·ID·판정 · 기종 · 위협도(큰 숫자)+단계 · 핵심 태그 2개 · 신뢰도·소속 군집 단계 · 강점·약점 태그
    $("tank-list").innerHTML = ranked.length ? ranked.map((t) => {
        const [stLabel, stCls] = STATUS[t.status] || STATUS.Unknown;
        return `<li><button type="button" class="tank-card lv${t.level}${t.is_unknown ? " unk" : ""}" data-tid="${esc(t.tracking_id)}" aria-pressed="false">
            <span class="tc-crop">${t.crop_url ? `<img src="${esc(t.crop_url)}" alt="" loading="lazy">` : "crop 없음"}</span>
            <span class="tc-body">
                <span class="tc-top"><b>#${t.rank} ${esc(t.tracking_id)}</b><span class="st-badge st-${stCls}">${stLabel}</span></span>
                <span class="tc-model" title="${esc(modelName(t))}">${esc(t.model || t.family && `${t.family} 계열 추정` || "기종 미상")}</span>
                <span class="tc-score" title="위협도"><b>${t.threat ?? "—"}</b>${t.grade ? `<span class="grade ${GRADE_CLASS[t.grade]}">${esc(t.grade)}</span>` : ""}</span>
                <span class="tc-meta">${keyTags(t).map((x) => `<span class="tag">${x}</span>`).join("")}<span>신뢰도 ${Math.round((t.confidence || 0) * 100)}% · ${t.level}단계</span></span>
                <span class="tc-reasons">${axisTags(t).map((x, i) => `<span class="tag ${i ? "weak" : "strong"}"${t.scores ? "" : ` title="${esc(t.threat_source || "")} 기준 추정"`}>${x}</span>`).join("")}</span>
            </span></button></li>`;
    }).join("") : `<li class="tank-empty">탐지된 전차 없음</li>`;
    $("tank-list").querySelectorAll("[data-tid]").forEach((b) => b.addEventListener("click", () => selectTarget(b.dataset.tid)));
    markOffscreen();
}

function markOffscreen() {                                                   // 지금 프레임에 박스가 안 보이는 전차 카드는 흐리게
    const hiddenIds = new Set([...document.querySelectorAll(".bbox")].filter((b) => b.style.display === "none").map((b) => b.dataset.id));
    document.querySelectorAll(".tank-card").forEach((c) => c.classList.toggle("offscreen", hiddenIds.has(c.dataset.tid)));
}

/* ===== 타임라인: 재생·탐색·속도·전체화면 (영상의 기본 컨트롤은 없앰) ===== */
function duration() {                                                        // 영상 길이 (메타데이터 전이면 타임라인 마지막 시각)
    const tl = data && data.source.timeline;
    return Number.isFinite(vid.duration) && vid.duration > 0 ? vid.duration : (tl && tl.length ? tl[tl.length - 1].t || 0 : 0);
}
function syncTimeline() {
    const on = !vid.hidden && !!vid.src;
    $("timeline").classList.toggle("off", !on);
    ["tl-play", "tl-seek", "tl-rate", "tl-full"].forEach((id) => { $(id).disabled = !on; });
    const d = duration();
    $("tl-seek").value = d ? Math.round((vid.currentTime / d) * 1000) : 0;
    $("tl-time").textContent = `${mmss(vid.currentTime)} / ${mmss(d)}`;
    $("tl-play").innerHTML = vid.paused ? ICON_PLAY : ICON_PAUSE;
    $("tl-play").setAttribute("aria-label", vid.paused ? "재생" : "일시 정지");
}
$("tl-play").addEventListener("click", () => (vid.paused ? vid.play() : vid.pause()));
$("tl-seek").addEventListener("input", (e) => { vid.currentTime = (e.target.value / 1000) * duration(); });
$("tl-rate").addEventListener("click", () => {
    const next = RATES[(RATES.indexOf(vid.playbackRate) + 1) % RATES.length];
    vid.playbackRate = vid.defaultPlaybackRate = next;
    $("tl-rate").textContent = `${next}×`;
});
$("tl-full").addEventListener("click", () => { $("video").requestFullscreen?.(); });
["timeupdate", "play", "pause", "loadedmetadata", "durationchange", "emptied"].forEach((ev) => vid.addEventListener(ev, syncTimeline));
vid.addEventListener("timeupdate", markOffscreen);                           // dashboard.js syncBoxes 다음에 돎 (등록 순서)
vid.addEventListener("loadedmetadata", buildMarkers);                        // 길이를 알게 되면 마커 위치 다시

/* ===== 타임라인 이벤트 마커: 대응수준 변화 · 신규 전차 · 지휘전차 (누르면 그 시각으로) ===== */
function buildMarkers() {
    const tl = (data && data.source.timeline) || [], d = duration(), box = $("tl-markers");
    box.innerHTML = "";
    if (!tl.length || !d) return;
    const marks = [], first = {};
    let prev = null;
    tl.forEach((f) => {
        if (f.t == null) return;
        const lv = f.live && f.live.level;
        if (lv != null && prev != null && lv !== prev)
            marks.push({ t: f.t, kind: "level", level: lv, label: `${mmss(f.t)} 대응수준 ${prev}→${lv}단계 (${LEVEL_NAME[lv]})` });
        if (lv != null) prev = lv;
        Object.keys(f.boxes).forEach((id) => { if (!(id in first)) first[id] = f.t; });
    });
    const t0 = tl[0].t;
    targets.filter((t) => t.rank != null && first[t.tracking_id] > t0)        // 처음부터 있던 전차는 신규 아님
        .forEach((t) => marks.push({ t: first[t.tracking_id], kind: "new", id: t.tracking_id, label: `${mmss(first[t.tracking_id])} 신규 전차 ${t.tracking_id}` }));
    targets.filter((t) => t.is_commander && first[t.tracking_id] != null)
        .forEach((t) => marks.push({ t: first[t.tracking_id], kind: "cmd", id: t.tracking_id, label: `${mmss(first[t.tracking_id])} 지휘전차 ${t.tracking_id} (안테나)` }));
    marks.forEach((m) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = `tl-mark ${m.kind}`;
        b.style.left = `${Math.min(m.t / d, 1) * 100}%`;
        if (m.level) b.style.setProperty("--lv-mk", `var(--level-${m.level})`);
        b.title = m.label;
        b.setAttribute("aria-label", m.label);
        b.addEventListener("click", () => { vid.currentTime = m.t; if (m.id) selectTarget(m.id); });
        box.appendChild(b);
    });
}

/* ===== 통합 지도: 분석해 둔 영상 전부를 한 지도에. 다른 영상 군집·관측 지점을 누르면 그 영상으로 전환 ===== */
const _renderMap = renderMap;
renderTabs = function () { $("video-tabs").hidden = true; };                 // 영상 탭 대신 지도에서 고름
renderMap = function () {
    if (!map) return;
    _renderMap();                                                            // 지금 영상: 군집 원·표적 마커·관측 지점
    const pts = targets.map((t) => [t.position.lat, t.position.lon]);
    const go = (v) => fetchResult(`/api/threats?video=${encodeURIComponent(v)}`, {});
    (data.overview || []).forEach((o) => {
        pts.push([o.observer.lat, o.observer.lon]);
        if (o.video === data.video) return;                                  // 지금 영상은 위에서 그림
        L.circleMarker([o.observer.lat, o.observer.lon], { radius: 5, color: "#fff", weight: 1.5, fillColor: "#5b6577", fillOpacity: 1 })
            .bindTooltip("관측 지점").on("click", () => go(o.video)).addTo(mapLayer);
        o.clusters.forEach((c) => {
            pts.push([c.lat, c.lon]);
            L.circleMarker([c.lat, c.lon], { radius: 8 + Math.min(c.n, 8), color: stageColor(c.level), weight: 2, fillColor: stageColor(c.level), fillOpacity: 0.35 })
                .bindTooltip(`${esc(c.cluster_id)} · ${c.n}대 · ${STAGE_SHORT[c.level]} · ${esc(c.echelon)}급`)
                .on("click", () => go(o.video)).addTo(mapLayer);
        });
    });
    if (pts.length) map.fitBounds(pts, { padding: [20, 20], maxZoom: 15 });
};

/* ===== 전차 카드 줄: 마우스 휠(세로)로 가로 이동. 끝에 닿으면 페이지가 스크롤되게 막지 않음 ===== */
$("tank-list").addEventListener("wheel", (e) => {
    const el = e.currentTarget;
    if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;                    // 터치패드 가로 스크롤은 그대로
    const atEnd = e.deltaY > 0 ? el.scrollLeft + el.clientWidth >= el.scrollWidth - 1 : el.scrollLeft <= 0;
    if (atEnd) return;
    el.scrollLeft += e.deltaY;
    e.preventDefault();
}, { passive: false });

/* ===== 대응단계 변화 알림: 팝업 + 단계별 소리 =====
   언제: 영상 재생 중 지금 프레임 단계가 바뀔 때, 같은 영상 재판정(전술·지휘전차 변경)으로 단계가 바뀔 때. 영상 전환은 기준만 새로.
   격상(숫자 감소) = 소리 + 팝업, 완화 = 팝업만. 영상이 반복 재생돼도 같은 변화는 분석 결과 1건당 한 번만. */
const TONES = {                                                              // [주파수 Hz, 길이 s] — 0 Hz = 쉼. 단계가 높을수록 높고 급하게
    1: [[988, .12], [0, .06], [988, .12], [0, .06], [988, .12], [0, .06], [1319, .4]],
    2: [[784, .16], [0, .1], [784, .28]],
    3: [[587, .32]],
    4: [[440, .22]],
};
let audioCtx = null, seenData = null, prevLive = null;
const prevResult = {}, alerted = new Set();
let soundOn = true;
try { soundOn = localStorage.getItem("lv-sound") !== "off"; } catch { /* 저장소를 못 쓰면 켬 */ }
const toasts = document.body.appendChild(Object.assign(document.createElement("div"), { className: "lv-toasts" }));

function unlockAudio() {                                                     // 브라우저는 사용자가 한 번 누른 뒤에만 소리를 허용
    if (!audioCtx && (window.AudioContext || window.webkitAudioContext)) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx && audioCtx.state === "suspended") audioCtx.resume();
}
["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, unlockAudio, { once: true }));

function playTone(lv) {
    if (!soundOn || !audioCtx || audioCtx.state !== "running") return;
    let t = audioCtx.currentTime;
    TONES[lv].forEach(([hz, len]) => {
        if (hz) {
            const osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
            osc.type = lv === 1 ? "square" : "sine";
            osc.frequency.value = hz;
            gain.gain.setValueAtTime(0.0001, t);
            gain.gain.exponentialRampToValueAtTime(0.25, t + 0.015);           // 딸깍 소리 없게 짧게 올리고 내림
            gain.gain.exponentialRampToValueAtTime(0.0001, t + len);
            osc.connect(gain).connect(audioCtx.destination);
            osc.start(t);
            osc.stop(t + len + 0.02);
        }
        t += len;
    });
}

function levelAlert(lv, prev) {
    const up = lv < prev;
    if (up) playTone(lv);
    const el = document.createElement("div");
    el.className = `lv-toast lv${lv}`;
    el.setAttribute("role", lv <= 2 && up ? "alert" : "status");
    el.innerHTML = `<span class="lv-toast-icon">${LEVEL_ICON[lv]}</span>
        <span class="lv-toast-body"><b>${up ? "대응단계 격상" : "대응단계 완화"} · ${lv}단계 ${LEVEL_NAME[lv]}</b>
        <span>${prev}단계 → ${lv}단계</span>
        <span class="lv-toast-msg">${esc(data.alert.message || "")}</span></span>
        <button type="button" class="lv-toast-close">${lv === 1 && up ? "확인" : "닫기"}</button>`;
    el.querySelector("button").addEventListener("click", () => el.remove());
    toasts.prepend(el);
    while (toasts.children.length > 3) toasts.lastElementChild.remove();      // 최근 3개만
    if (!(lv === 1 && up)) setTimeout(() => el.remove(), 7000);              // 1단계 격상은 확인 누를 때까지 남김
}

function notifyLevel() {
    if (!data) return;
    if (data !== seenData) {                                                 // 새 응답: 같은 영상 재판정이면 단계 비교, 영상 전환이면 기준만
        const before = prevResult[data.video];
        if (seenData && seenData.video === data.video && before != null && before !== data.alert.level)
            levelAlert(data.alert.level, before);
        prevResult[data.video] = data.alert.level;
        seenData = data;
        prevLive = null;
        alerted.clear();
        return;
    }
    if (!live || live.level == null) return;
    if (prevLive != null && live.level !== prevLive) {
        const key = `${prevLive}>${live.level}`;
        if (!alerted.has(key)) { alerted.add(key); levelAlert(live.level, prevLive); }
    }
    prevLive = live.level;
}

const soundBtn = $("sound-btn");
const syncSoundBtn = () => { soundBtn.setAttribute("aria-pressed", soundOn); soundBtn.textContent = soundOn ? "알림음 켬" : "알림음 끔"; };
soundBtn.addEventListener("click", () => {
    soundOn = !soundOn;
    try { localStorage.setItem("lv-sound", soundOn ? "on" : "off"); } catch { /* 이번 화면에서만 */ }
    syncSoundBtn();
    if (soundOn) { unlockAudio(); playTone(3); }                             // 켤 때 들리는지 바로 확인
});
syncSoundBtn();

syncTimeline();
if (data) render();                                                        // API 응답이 이 파일보다 먼저 왔으면 새 칸을 지금 그림
