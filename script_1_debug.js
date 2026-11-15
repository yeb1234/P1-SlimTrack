
/* 鈹€鈹€鈹€ STATE 鈹€鈹€鈹€ */
const state = {
  name: '',
  gender: '鐢?',
  weight: null,
  goalWeight: null,
  height: null,
  age: null,
  activityIdx: 1, // 0=涔呭潗, 1=鏋佸皯, 2=杞诲害, 3=涓害, 4=娲昏穬, 5=闈炲父娲昏穬, 6=楂樺己搴?  speedIdx: 1, // 0=鏋佹俯鍜? 1=娓╁拰, 2=鏍囧噯, 3=绉瀬, 4=寮哄寲
  exercisePreferences: [],
  productPreferences: [],
  dietaryPreferences: '',
  favoriteFoods: '',
  cautionNotes: '',
  manualDailyIntake: null,
  hasOldGoal: false, // tracks whether user changed goal weight
  hasManualGoalOverride: false,
  waterGoal: 2000,
  isEmptyProfile: true,
};

const weightLog = [];

const STORAGE_KEY = 'slimtrack.v2.data';
const REPORT_CACHE_KEY = 'slimtrack.report.cache.v1';
const REPORT_CACHE_TTL_MS = 60 * 1000; // Demo: 1 鍒嗛挓銆傜敓浜у缓璁敼涓?12 * 60 * 60 * 1000锛?2 灏忔椂锛?let reportCacheTimer = null;

// 鈹€鈹€鈹€ 楗按 / 楗鏃ュ織 鈹€鈹€鈹€
let waterLog = {};   // { 'YYYY-MM-DD': ml }
let dietLog = {};    // { 'YYYY-MM-DD': [{ meal:'breakfast', foods:[...], kcal:0 }] }
let onboardingDraftSnapshot = null;
let suppressOnboardingPersist = false;
let onboardingResetOnFinish = false;

const EMPTY_STATE_TEMPLATE = Object.freeze({
  name: '',
  gender: '鐢?',
  weight: null,
  goalWeight: null,
  height: null,
  age: null,
  activityIdx: 1,
  speedIdx: 1,
  exercisePreferences: [],
  productPreferences: [],
  dietaryPreferences: '',
  favoriteFoods: '',
  cautionNotes: '',
  manualDailyIntake: null,
  hasOldGoal: false,
  hasManualGoalOverride: false,
  waterGoal: 2000,
  isEmptyProfile: true,
});

function getDemoScenarioData() {
  return {
    state: {
      name: '闄堟槑',
      gender: '鐢?',
      weight: 78.6,
      goalWeight: 72.0,
      height: 176,
      age: 34,
      activityIdx: 3,
      speedIdx: 2,
      exercisePreferences: ['鏈夋哀', '鍔涢噺璁粌', '楠戣'],
      productPreferences: ['ffit8', '椴ㄩ奔鑿茬壒', 'Optislim', '钖勮嵎鍋ュ悍'],
      dietaryPreferences: '宸ヤ綔鏃ュ崍椁愬澶栧崠锛屾櫄椁愬笇鏈涙竻娣★紱涓嶅枩娆㈠お鐢滅殑浠ｉ',
      favoriteFoods: '楦¤兏鑲夈€佺墰鑲夈€侀浮铔嬨€佽眴鑵愩€佺孩钖€佽タ鍏拌姳銆佹棤绯栭吀濂?',
      cautionNotes: '澶т綋閲嶉樁娈靛厛閬垮厤楂樺啿鍑昏窇璺筹紱宸ヤ綔鏃ヤ箙鍧愶紝娉ㄦ剰鏅氶棿鏆撮鍜岃ˉ姘翠笉瓒筹紱濡傚嚭鐜拌繛缁揩閫熸定閲嶃€佹诞鑲裤€佹皵鐭紝鍏堝鏍歌褰曞苟鍙婃椂灏卞尰銆?',
      manualDailyIntake: 1850,
      hasOldGoal: true,
      waterGoal: 2400,
      isEmptyProfile: false
    },
    weightLog: [
      { date: '2026-01-05', w: 96.8 },
      { date: '2026-01-12', w: 96.1 },
      { date: '2026-01-19', w: 95.2 },
      { date: '2026-01-26', w: 94.4 },
      { date: '2026-02-02', w: 93.8 },
      { date: '2026-02-09', w: 93.0 },
      { date: '2026-02-16', w: 92.4 },
      { date: '2026-02-23', w: 91.2 },
      { date: '2026-03-02', w: 90.6 },
      { date: '2026-03-09', w: 89.4 },
      { date: '2026-03-16', w: 88.6 },
      { date: '2026-03-23', w: 87.9 },
      { date: '2026-03-30', w: 86.8 },
      { date: '2026-04-06', w: 85.9 },
      { date: '2026-04-13', w: 84.7 },
      { date: '2026-04-20', w: 83.6 },
      { date: '2026-04-27', w: 82.1 },
      { date: '2026-05-01', w: 80.2 },
      { date: '2026-05-03', w: 79.1 },
      { date: '2026-05-04', w: 78.6 }
    ],
    waterLog: {
      '2026-05-01': 2100,
      '2026-05-02': 2300,
      '2026-05-03': 2500,
      '2026-05-04': 2200
    },
    dietLog: {
      '2026-05-04': [
        {
          mealType: 'breakfast',
          foods: [
            { name: '楦¤泲', amount: 2, unit: '涓?', kcal: 155, protein: 13, carbs: 1.1, fat: 11 },
            { name: '鐕曢害', amount: 50, unit: 'g', kcal: 195, protein: 8.5, carbs: 33.2, fat: 3.5 },
            { name: '鐗涘ザ', amount: 250, unit: 'ml', kcal: 135, protein: 7.5, carbs: 12.5, fat: 8 }
          ],
          time: '2026-05-04T08:10:00+08:00'
        },
        {
          mealType: 'lunch',
          foods: [
            { name: '楦¤兏鑲?', amount: 180, unit: 'g', kcal: 301, protein: 55.8, carbs: 0, fat: 6.5 },
            { name: '绫抽キ', amount: 120, unit: 'g', kcal: 139, protein: 3.1, carbs: 31.1, fat: 0.4 },
            { name: '瑗垮叞鑺?', amount: 250, unit: 'g', kcal: 85, protein: 7, carbs: 16.5, fat: 1 },
            { name: '姗勬娌?', amount: 5, unit: 'ml', kcal: 45, protein: 0, carbs: 0, fat: 5 }
          ],
          time: '2026-05-04T12:35:00+08:00'
        },
        {
          mealType: 'snack',
          foods: [
            { name: '鏃犵硸閰稿ザ', amount: 200, unit: 'g', kcal: 120, protein: 7, carbs: 12, fat: 3 },
            { name: 'ffit8铔嬬櫧妫?', amount: 1, unit: '鏍?', kcal: 180, protein: 15, carbs: 18, fat: 6 }
          ],
          time: '2026-05-04T16:20:00+08:00'
        },
        {
          mealType: 'dinner',
          foods: [
            { name: '璞嗚厫', amount: 200, unit: 'g', kcal: 152, protein: 16, carbs: 4, fat: 8.4 },
            { name: '楸?', amount: 160, unit: 'g', kcal: 160, protein: 28.8, carbs: 0, fat: 4.8 },
            { name: '绾㈣柉', amount: 120, unit: 'g', kcal: 103, protein: 1.9, carbs: 24.1, fat: 0.1 }
          ],
          time: '2026-05-04T18:40:00+08:00'
        }
      ]
    }
  };
}

function getDemoScenarioData2() {
  return {
    state: {
      name: '鏉庡',
      gender: '濂?',
      weight: 82.8,
      goalWeight: 68.0,
      height: 165,
      age: 31,
      activityIdx: 1,
      speedIdx: 2,
      exercisePreferences: ['鐟滀冀', '鏈夋哀'],
      productPreferences: ['钖勮嵎鍋ュ悍', 'WonderLab', '椴ㄩ奔鑿茬壒'],
      dietaryPreferences: '宸ヤ綔鏃ュ帇鍔涘ぇ锛岀粡甯稿鍗栵紱鍠滄濂惰尪鍜岀敎鍙ｉ浂椋燂紝鏅氶瀹规槗鍚冨锛涗笉澶兘鎺ュ彈澶矇鎰熺殑浠ｉ',
      favoriteFoods: '绫抽キ銆侀潰鏉°€佸ザ鑼躲€侀浮鑲夈€侀浮铔嬨€佺暘鑼勩€侀吀濂?',
      cautionNotes: '涓や釜鏈堜綋閲嶅嚑涔庢病鏈変笅闄嶏紝鍏堝鏍哥儹閲忚褰曞噯纭€с€佸懆鏈ギ椋熴€侀ギ鏂欑儹閲忓拰杩愬姩棰戠巼锛涢伩鍏嶇敤鏋佷綆鐑噺鎶ュ鎬ц妭椋熴€?',
      manualDailyIntake: 1650,
      hasOldGoal: true,
      hasManualGoalOverride: true,
      waterGoal: 2200,
      isEmptyProfile: false
    },
    weightLog: [
      { date: '2026-03-02', w: 83.6 },
      { date: '2026-03-09', w: 83.4 },
      { date: '2026-03-16', w: 83.8 },
      { date: '2026-03-23', w: 83.3 },
      { date: '2026-03-30', w: 83.5 },
      { date: '2026-04-06', w: 83.2 },
      { date: '2026-04-13', w: 83.6 },
      { date: '2026-04-20', w: 83.1 },
      { date: '2026-04-27', w: 83.4 },
      { date: '2026-05-04', w: 82.8 }
    ],
    waterLog: {
      '2026-05-01': 1200,
      '2026-05-02': 1500,
      '2026-05-03': 900,
      '2026-05-04': 1300
    },
    dietLog: {
      '2026-05-04': [
        {
          mealType: 'breakfast',
          foods: [
            { name: '楦¤泲', amount: 1, unit: '涓?', kcal: 78, protein: 6.5, carbs: 0.6, fat: 5.5 },
            { name: '鐗涘ザ', amount: 250, unit: 'ml', kcal: 135, protein: 7.5, carbs: 12.5, fat: 8 }
          ],
          time: '2026-05-04T08:30:00+08:00'
        },
        {
          mealType: 'lunch',
          foods: [
            { name: '绫抽キ', amount: 220, unit: 'g', kcal: 255, protein: 5.7, carbs: 57, fat: 0.7 },
            { name: '楦¤兏鑲?', amount: 90, unit: 'g', kcal: 150, protein: 27.9, carbs: 0, fat: 3.2 },
            { name: '姗勬娌?', amount: 12, unit: 'ml', kcal: 108, protein: 0, carbs: 0, fat: 12 }
          ],
          time: '2026-05-04T12:20:00+08:00'
        },
        {
          mealType: 'snack',
          foods: [
            { name: '濂惰尪', amount: 1, unit: '鏉?', kcal: 420, protein: 5, carbs: 68, fat: 14 },
            { name: '铔嬬櫧妫?', amount: 1, unit: '鏍?', kcal: 210, protein: 12, carbs: 24, fat: 8 }
          ],
          time: '2026-05-04T16:40:00+08:00'
        },
        {
          mealType: 'dinner',
          foods: [
            { name: '绫抽キ', amount: 180, unit: 'g', kcal: 209, protein: 4.7, carbs: 46.6, fat: 0.5 },
            { name: '璞嗚厫', amount: 120, unit: 'g', kcal: 91, protein: 9.6, carbs: 2.4, fat: 5 },
            { name: '姗勬娌?', amount: 15, unit: 'ml', kcal: 135, protein: 0, carbs: 0, fat: 15 }
          ],
          time: '2026-05-04T20:15:00+08:00'
        }
      ]
    }
  };
}

function applyDataSnapshot(snapshot, options = {}) {
  Object.assign(state, snapshot.state || {});
  if (Array.isArray(snapshot.weightLog)) {
    weightLog.splice(0, weightLog.length, ...snapshot.weightLog);
  }
  waterLog = snapshot.waterLog && typeof snapshot.waterLog === 'object' ? snapshot.waterLog : {};
  dietLog = snapshot.dietLog && typeof snapshot.dietLog === 'object' ? snapshot.dietLog : {};
  if (options.closeOnboarding !== false) {
    document.getElementById('onboarding').style.display = 'none';
  }
  refreshAllDerivedUI({
    syncBackend: options.syncBackend !== false,
    resetReport: options.resetReport !== false,
    persist: options.persist !== false
  });
}

function loadDemoScenario() {
  const ok = confirm('鍔犺浇 Demo 鍦烘櫙浼氳鐩栧綋鍓嶆祻瑙堝櫒閲岀殑鏈湴鏁版嵁銆傚缓璁厛瀵煎嚭澶囦唤銆傜‘瀹氱户缁悧锛?');
  if (!ok) return;
  applyDataSnapshot(getDemoScenarioData(), { syncBackend: true });
  localStorage.setItem('slimtrack.demo.loaded', 'demo1');
  const chatMessages = document.getElementById('chatMessages');
  if (chatMessages) {
    chatMessages.innerHTML = `
      <div class="chat-msg bot">
        Demo 宸插姞杞斤細闄堟槑浠?96.8kg 鍒?78.6kg锛岀疮璁′笅闄?18.2kg銆?br><br>
        浣犲彲浠ユ紨绀鸿繖鍑犲彞锛?br>
        鈥?鏍规嵁鎴戣繖鍑犱釜鏈堢殑鏁版嵁锛屽府鎴戞€荤粨涓轰粈涔堢槮涓嬫潵浜?br>
        鈥?浠婂ぉ浣撻噸娑ㄤ簡2鏂わ紝甯垜鍒ゆ柇瑕佷笉瑕佹媴蹇?br>
        鈥?缁欐垜涓€浠戒笅鍛ㄧ户缁噺鑴傜殑楗鍜岃繍鍔ㄥ畨鎺?br>
        鈥?鐢熸垚涓€浠介€傚悎缁欐暀缁冪湅鐨勫仴搴锋姤鍛?        <span class="time">鍒氬垰</span>
      </div>`;
  }
  showPage('dashboard');
  toast('Demo 鍦烘櫙宸插姞杞斤細浠庤儢鍒扮槮瀹屾暣杞ㄨ抗');
}

function loadDemoScenario2() {
  const ok = confirm('鍔犺浇 Demo2 鍋滄粸鍦烘櫙浼氳鐩栧綋鍓嶆祻瑙堝櫒閲岀殑鏈湴鏁版嵁銆傚缓璁厛瀵煎嚭澶囦唤銆傜‘瀹氱户缁悧锛?');
  if (!ok) return;
  applyDataSnapshot(getDemoScenarioData2(), { syncBackend: true });
  localStorage.setItem('slimtrack.demo.loaded', 'demo2');
  const chatMessages = document.getElementById('chatMessages');
  if (chatMessages) {
    chatMessages.innerHTML = `
      <div class="chat-msg bot">
        Demo2 宸插姞杞斤細鏉庡涓や釜鏈堜綋閲嶄粠 83.6kg 鍒?82.8kg锛屾暣浣撳嚑涔庡仠婊烇紝骞跺瓨鍦ㄩギ姘翠笉瓒炽€佸ザ鑼堕浂椋熴€佸鍗栨补鑴傚拰杩愬姩棰戠巼涓嶈冻鐨勯棶棰樸€?br><br>
        浣犲彲浠ユ紨绀鸿繖鍑犲彞锛?br>
        鈥?涓轰粈涔堟垜涓や釜鏈堟病鎬庝箞鐦?br>
        鈥?甯垜鎵惧嚭浣撻噸鍋滄粸鐨勪富瑕佸師鍥?br>
        鈥?缁欐垜涓€浠戒笉鏋佺浣嗚兘閲嶆柊鍚姩鍑忚剛鐨勮鍒?br>
        鈥?鐢熸垚涓€浠藉仴搴锋姤鍛婄湅鐪嬮棶棰樺湪鍝噷
        <span class="time">鍒氬垰</span>
      </div>`;
  }
  showPage('dashboard');
  toast('Demo2 宸插姞杞斤細浣撻噸鍋滄粸涓庢墽琛岄棶棰樺満鏅?');
}

function persistData() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({
    state,
    weightLog,
    waterLog,
    dietLog,
    onboardingDone: suppressOnboardingPersist ? false : document.getElementById('onboarding').style.display === 'none'
  }));
}

function loadPersistedData() {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (!raw) return false;

  try {
    const parsed = JSON.parse(raw);
    if (parsed.state && typeof parsed.state === 'object') {
      Object.assign(state, parsed.state);
    }
    if (Array.isArray(parsed.weightLog) && parsed.weightLog.length) {
      weightLog.splice(0, weightLog.length, ...parsed.weightLog);
    }
    if (parsed.waterLog && typeof parsed.waterLog === 'object') {
      waterLog = parsed.waterLog;
    }
    if (parsed.dietLog && typeof parsed.dietLog === 'object') {
      dietLog = parsed.dietLog;
    }
    if (parsed.onboardingDone) {
      document.getElementById('onboarding').style.display = 'none';
    } else {
      document.getElementById('onboarding').style.display = 'flex';
    }
    return true;
  } catch (err) {
    console.warn('Failed to load saved SlimTrack data:', err);
    return false;
  }
}

function getLatestWeightEntry() {
  return weightLog.length ? weightLog[weightLog.length - 1] : null;
}

function getCurrentWeight() {
  return getLatestWeightEntry()?.w ?? state.weight;
}

function getStartWeight() {
  return weightLog[0]?.w ?? getCurrentWeight();
}

function getWeeklyLossTarget() {
  return [0.2, 0.3, 0.5, 0.8, 1.0][state.speedIdx] || 0.5;
}

function getActivityLabel(idx) {
  return ['涔呭潗涓嶅姩', '鏋佸皯娲诲姩', '杞诲害娲诲姩', '涓瓑娲诲姩', '娲昏穬鐢熸椿', '闈炲父娲昏穬', '楂樺己搴﹁缁?'][idx] || '杞诲害娲诲姩';
}

function getSpeedLabel(idx) {
  return ['鏋佹俯鍜?', '娓╁拰', '鏍囧噯', '绉瀬', '寮哄寲'][idx] || '鏍囧噯';
}

function getBmiMeta(bmiVal) {
  if (bmiVal < 18.5) return { label: '鍋忕槮', cls: 'neutral' };
  if (bmiVal < 24) return { label: '姝ｅ父', cls: 'good' };
  if (bmiVal < 28) return { label: '杞诲害瓒呴噸', cls: 'warn' };
  return { label: '鑲ヨ儢', cls: 'bad' };
}

function getWeeklyLossDisplay() {
  if (weightLog.length < 2) return { value: 0, cls: 'neutral', text: '璁板綍涓嶈冻锛岀户缁拷韪?' };
  const latest = weightLog[weightLog.length - 1];
  const weekAgo = [...weightLog].reverse().find(entry => {
    const diffDays = (new Date(latest.date) - new Date(entry.date)) / 86400000;
    return diffDays >= 7;
  }) || weightLog[0];
  const weeklyLoss = +(weekAgo.w - latest.w).toFixed(1);
  if (weeklyLoss > 0) {
    const target = getWeeklyLossTarget();
    return {
      value: weeklyLoss,
      cls: weeklyLoss >= target ? 'good' : 'warn',
      text: weeklyLoss >= target ? '杈惧埌褰撳墠鍛ㄧ洰鏍?' : '杩樺彲鍐嶇ǔ涓€鐐?'
    };
  }
  if (weeklyLoss < 0) return { value: weeklyLoss, cls: 'bad', text: '鏈懆鍑虹幇鍥炲崌' };
  return { value: 0, cls: 'neutral', text: '鏈懆鍩烘湰鎸佸钩' };
}

function getTodayLocalDate() {
  return formatLocalDate(new Date());
}

function formatLocalDate(date) {
  const offsetMs = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offsetMs).toISOString().slice(0,10);
}

function getRelativeLocalDate(deltaDays) {
  const d = new Date();
  d.setDate(d.getDate() + deltaDays);
  return formatLocalDate(d);
}

function parseChatDateLabel(label) {
  if (!label) return null;
  if (label === '浠婂ぉ') return getTodayLocalDate();
  if (label === '鏄ㄥぉ') return getRelativeLocalDate(-1);
  if (label === '鍓嶅ぉ') return getRelativeLocalDate(-2);
  if (label === '鏄庡ぉ') return getRelativeLocalDate(1);
  return null;
}

function extractChatDateFromText(text, defaultDate = getTodayLocalDate()) {
  const label = text.match(/浠婂ぉ|鏄庡ぉ|鏄ㄥぉ|鍓嶅ぉ/)?.[0];
  if (label) return parseChatDateLabel(label) || defaultDate;

  const fullDate = text.match(/(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})/);
  if (fullDate) return makeLocalDateString(fullDate[1], fullDate[2], fullDate[3]) || defaultDate;

  const monthDate = text.match(/(?:^|[^\d])(\d{1,2})[月/-](\d{1,2})(?:日)?/);
  if (monthDate) return makeLocalDateString(new Date().getFullYear(), monthDate[1], monthDate[2]) || defaultDate;

  return defaultDate;
}

function makeLocalDateString(year, month, day) {
  const d = new Date(Number(year), Number(month) - 1, Number(day));
  if (Number.isNaN(d.getTime())) return null;
  return formatLocalDate(d);
}

function normalizeWeightToKg(value, unit = 'kg') {
  const num = parseFloat(value);
  if (!Number.isFinite(num)) return null;
  const normalizedUnit = String(unit || 'kg').toLowerCase();
  const isJin = /^(斤|jin)$/i.test(normalizedUnit);
  const kg = isJin ? num / 2 : num;
  return Math.round(kg * 10) / 10;
}

function parseChineseNumber(raw) {
  const text = String(raw || '').trim();
  if (!text) return null;
  if (/^\d+(?:\.\d+)?$/.test(text)) return parseFloat(text);

  const normalized = text
    .replace(/两/g, '二')
    .replace(/俩/g, '二')
    .replace(/點|点/g, '.');

  if (/^[一二三四五六七八九十百千万半零\d.]+$/.test(normalized) === false) return null;
  if (normalized === '半') return 0.5;

  if (normalized.includes('.')) {
    const [intPartRaw, fracPartRaw] = normalized.split('.');
    const intPart = intPartRaw ? parseChineseNumber(intPartRaw) : 0;
    if (intPart === null) return null;
    const fracMap = { 零: '0', 一: '1', 二: '2', 三: '3', 四: '4', 五: '5', 六: '6', 七: '7', 八: '8', 九: '9', 半: '5' };
    let fracDigits = '';
    for (const ch of fracPartRaw) {
      if (/\d/.test(ch)) fracDigits += ch;
      else if (fracMap[ch]) fracDigits += fracMap[ch];
      else return null;
    }
    return parseFloat(`${intPart}.${fracDigits}`);
  }

  const digitMap = { 零: 0, 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 };
  const unitMap = { 十: 10, 百: 100, 千: 1000, 万: 10000 };
  let total = 0;
  let section = 0;
  let number = 0;

  for (const ch of normalized) {
    if (ch === '半') {
      number += 0.5;
      continue;
    }
    if (/\d/.test(ch)) {
      number = parseInt(ch, 10);
      continue;
    }
    if (ch in digitMap) {
      number = digitMap[ch];
      continue;
    }
    if (ch in unitMap) {
      const unit = unitMap[ch];
      if (unit === 10000) {
        section = (section + (number || 0)) * unit;
        total += section;
        section = 0;
      } else {
        section += (number || 1) * unit;
      }
      number = 0;
      continue;
    }
    return null;
  }

  return total + section + number;
}

function parseLocalizedWeightNumber(raw) {
  const direct = parseFloat(raw);
  if (Number.isFinite(direct)) return direct;
  return parseChineseNumber(raw);
}

function parseWeightDeltaFromText(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  const deltaRe = /(涨了|涨|上升了|上升|增加了|增加|多了|胖了|重了|瘦了|轻了|降了|下降了|下降|减少了|减少)\s*([零一二三四五六七八九十百千万半两俩\d]+(?:[点\.][零一二三四五六七八九十半两俩\d]+)?)\s*(斤|kg|KG|公斤|千克)/;
  const match = raw.match(deltaRe);
  if (!match) return null;
  const changeWord = match[1];
  const amount = parseLocalizedWeightNumber(match[2]);
  if (!Number.isFinite(amount)) return null;
  const unit = match[3];
  const deltaKg = normalizeWeightToKg(amount, unit);
  if (!Number.isFinite(deltaKg)) return null;
  const sign = /瘦|轻|降|下降|减少/.test(changeWord) ? -1 : 1;
  return {
    changeWord,
    amount,
    unit,
    deltaKg: Math.round(sign * deltaKg * 10) / 10
  };
}

function isValidBodyWeightKg(value) {
  return Number.isFinite(value) && value >= 20 && value <= 350;
}

function getWeightEntryBefore(date) {
  return [...weightLog]
    .filter(entry => entry.date < date)
    .sort((a, b) => b.date.localeCompare(a.date))[0] || null;
}

function buildUserCautionNotes() {
  const notes = [];
  const bmi = getCurrentWeight() / ((state.height / 100) ** 2);
  const weeklyLoss = getWeeklyLossTarget();
  const dietary = state.dietaryPreferences || '';
  const prodPrefs = state.productPreferences || [];
  const exPrefs = state.exercisePreferences || [];

  if (state.cautionNotes) notes.push(state.cautionNotes);
  if (bmi >= 28) {
    notes.push('BMI >= 28锛氳繍鍔ㄥ缓璁紭鍏堜綆鍐插嚮椤圭洰锛屽蹇蛋銆侀獞琛屻€佹父娉炽€佹き鍦嗘満锛涙殏缂撹窇姝ャ€佽烦缁冲拰楂樿烦璺?HIIT銆?');
  } else if (bmi >= 24) {
    notes.push('BMI 澶勪簬瓒呴噸鍖洪棿锛氬缓璁湁姘х粨鍚堝姏閲忚缁冿紝浼樺厛绋冲畾鎵ц锛屼笉杩芥眰鏋佺鐑噺璧ゅ瓧銆?');
  }
  if (weeklyLoss >= 0.8) {
    notes.push('褰撳墠鍑忛噸閫熷害鐩爣鍋忕Н鏋侊細闇€鍏虫敞鐤插姵銆佺潯鐪犮€侀ゥ楗挎劅鍜岃泲鐧借川鎽勫叆锛屼笉寤鸿浣庝簬 1200 kcal/澶┿€?');
  }
  if (/涔崇硸|鐗涘ザ|濂?.test(dietary)) {
    notes.push('楗鍋忓ソ鎻愬埌涔崇硸/濂剁被鐩稿叧闄愬埗锛氭帹鑽愪骇鍝佹椂浼樺厛鎻愰啋鏌ョ湅涔崇硸銆佸ザ婧愬拰閰嶆枡琛ㄣ€?');
  }
  if (/娴烽矞|铏緗楸紎杩囨晱/.test(dietary)) {
    notes.push('楗鍋忓ソ鎻愬埌娴烽矞鎴栬繃鏁忛闄╋細娑夊強楸艰櫨銆侀奔娌广€佹捣浜у搧琛ュ墏鏃跺繀椤诲厛鎻愰啋纭杩囨晱鎯呭喌銆?');
  }
  if (/涓嶅悆杈灏戣荆|鑳億鑲?.test(dietary)) {
    notes.push('楗鍋忓ソ鎻愬埌鍙ｅ懗鎴栬偁鑳冮檺鍒讹細澶栧崠寤鸿浼樺厛娓呮堡銆佸皯杈ｃ€佸皯娌癸紝閬垮厤閲嶅彛鍛冲埡婵€銆?');
  }
  if (!prodPrefs.length) {
    notes.push('鐢ㄦ埛鏈缃骇鍝佸枩濂斤細鎺ㄨ崘浜у搧鍓嶅厛璇㈤棶棰勭畻銆佸彛鍛炽€佹槸鍚︽帴鍙椾唬椁愬拰鏄惁鏈夎繃鏁?绂佸繉銆?');
  }
  if (prodPrefs.includes('鑹惧缇?')) {
    notes.push('鐢ㄦ埛鍋忓ソ鑹惧缇庯細鍙寜钀ュ吇鏀寔琛ㄨ揪锛屼笉鎵胯娌荤枟銆佸厤鐤不鐤楁垨鐩存帴鍑忚剛鏁堟灉銆?');
  }
  if (prodPrefs.includes('OPTIFAST') || prodPrefs.includes('Optislim')) {
    notes.push('鐢ㄦ埛鍋忓ソ娴峰 VLCD 浠ｉ锛氬缓璁綔涓虹煭鏈熶竴椁愭浛鎹㈡垨缁撴瀯鍖栨柟妗堬紝闀挎湡鎴栨參鐥呬汉缇ゅ簲鍜ㄨ鍖荤敓/钀ュ吇甯堛€?');
  }
  if (exPrefs.includes('HIIT') && bmi >= 24) {
    notes.push('鐢ㄦ埛鍠滄 HIIT 浣嗕綋閲嶄粛鍋忛珮锛氫紭鍏堟帹鑽愪綆鍐插嚮闂存瓏鐗堟湰锛岄伩鍏嶉珮璺宠穬鍔ㄤ綔銆?');
  }

  return [...new Set(notes)].join('锛?');
}

function validateWeightPlausibility(value, options = {}) {
  if (!Number.isFinite(value)) {
    return { ok: false, severity: 'block', reason: '浣撻噸鏁板€兼棤娉曡瘑鍒紝璇烽噸鏂拌緭鍏ャ€?' };
  }
  if (value < 20 || value > 350) {
    return { ok: false, severity: 'block', reason: `璇嗗埆鍒?${value.toFixed(1)}kg锛屾槑鏄捐秴鍑轰汉浣撲綋閲嶈寖鍥达紝璇风‘璁ゅ崟浣嶆垨鏁板€笺€俙 };
  }

  const warnings = [];
  if (value < 35 || value > 250) {
    warnings.push(`璇嗗埆鍒?${value.toFixed(1)}kg锛屽睘浜庨潪甯歌鎴愪汉浣撻噸鑼冨洿锛屽缓璁‘璁ゅ崟浣嶅拰鏁板€笺€俙);
  }

  const current = getCurrentWeight();
  if (options.deltaKg !== undefined) {
    const absDelta = Math.abs(options.deltaKg);
    if (absDelta > Math.max(80, current * 0.75)) {
      return { ok: false, severity: 'block', reason: `杩欐鍙樺寲绾?${absDelta.toFixed(1)}kg锛屾瀬鍙兘鏄崟浣嶆垨璇箟璇嗗埆閿欒銆俙 };
    }
    if (absDelta >= 5) {
      warnings.push(`鍗曟鍙樺寲绾?${absDelta.toFixed(1)}kg锛屽彲鑳戒笌姘村垎銆佺洂鍒嗐€佺硸鍘熴€佹帓渚裤€佺О閲嶆潯浠舵垨姘磋偪鏈夊叧锛屽缓璁悓涓€鏉′欢涓嬪绉般€俙);
    } else if (absDelta >= 2) {
      warnings.push(`鐭湡鍙樺寲绾?${absDelta.toFixed(1)}kg锛岄€氬父鏇村彲鑳芥槸姘村垎/鑲犻亾鍐呭鐗╂尝鍔紝寤鸿鐪嬭繛缁秼鍔裤€俙);
    }
  }

  if (options.compareWithPrevious !== false && options.date) {
    const previous = getWeightEntryBefore(options.date) || getLatestWeightEntry();
    if (previous && previous.date !== options.date) {
      const days = Math.max(1, Math.abs((new Date(options.date) - new Date(previous.date)) / 86400000));
      const diff = Math.abs(value - previous.w);
      const gain = value - previous.w;
      if (diff > Math.max(80, previous.w * 0.75)) {
        return { ok: false, severity: 'block', reason: `鍜屼笂涓€鏉¤褰曠浉宸?${diff.toFixed(1)}kg锛屾瀬鍙兘鏄崟浣嶆垨璇箟璇嗗埆閿欒銆俙 };
      }
      if (days <= 2 && diff >= 5) {
        warnings.push(`鍜屼笂涓€鏉¤褰?${previous.w.toFixed(1)}kg 鐩稿樊 ${diff.toFixed(1)}kg锛?-2澶╁唴 5kg 绾у彉鍖栧缓璁绉帮紝鑻ヤ即闅忔诞鑲挎垨姘旂煭搴斿挩璇㈠尰鐢熴€俙);
      } else if (days <= 3 && gain >= 2) {
        warnings.push(`杩?${days} 澶╀笂鍗?${gain.toFixed(1)}kg锛屽揩閫熸定閲嶅彲鑳芥彁绀烘按鍒嗘酱鐣欙紝寤鸿鍏虫敞鑴氳笣/鑵块儴娴偪銆佹皵鐭瓑鐥囩姸銆俙);
      } else if (days <= 7 && gain >= 5) {
        warnings.push(`涓€鍛ㄥ唴涓婂崌 ${gain.toFixed(1)}kg锛屽缓璁鏍哥О閲嶆潯浠跺苟鍏虫敞姘磋偪鐩稿叧鐥囩姸銆俙);
      } else if (days <= 30 && diff >= 10) {
        warnings.push(`杩?${days} 澶╁彉鍖?${diff.toFixed(1)}kg锛屽箙搴﹁緝澶э紝寤鸿纭璁板綍鏄惁鍑嗙‘銆俙);
      }
    }
  }

  return warnings.length
    ? { ok: true, severity: 'warn', reason: warnings.join(' ') }
    : { ok: true, severity: 'ok', reason: '' };
}

function normalizeWeightLog() {
  weightLog.sort((a, b) => a.date.localeCompare(b.date));
  if (weightLog.length > 0) {
    state.weight = weightLog[weightLog.length - 1].w;
  }
}

function upsertWeightEntry(date, weight) {
  const existing = weightLog.find(entry => entry.date === date);
  if (existing) {
    existing.w = weight;
  } else {
    weightLog.push({ date, w: weight });
    weightLog.sort((a, b) => a.date.localeCompare(b.date));
  }
  state.weight = weight;
}

let profileSyncTimer = null;
function queueProfileSync(delay = 600) {
  clearTimeout(profileSyncTimer);
  profileSyncTimer = setTimeout(() => syncProfileToBackend({ silent: true }), delay);
}

function resetReportView() {
  const content = document.getElementById('reportContent');
  const genArea = document.getElementById('reportGenArea');
  if (content) content.style.display = 'none';
  if (genArea) genArea.style.display = 'block';
  const bar = document.getElementById('rpt_progress_bar');
  if (bar) bar.style.width = '0%';
  setAiReportState(false);
  const statusEl = document.getElementById('reportGenStatus');
  if (statusEl) statusEl.textContent = '涓撳睘澧炲己涓嶅彲鐢ㄦ椂浼氳嚜鍔ㄤ娇鐢ㄦ湰鍦板寮虹増';
  updateReportButtons('initial');
}

function refreshAllDerivedUI(options = {}) {
  normalizeWeightLog();
  syncProfileForm();
  syncOnboardingForm();
  updateHeroFromState();
  recalcTDEE();
  renderLog();
  if (window.logInited) updateLogChart();
  rebuildPredChart();
  if (options.resetReport !== false) resetReportView();
  if (options.persist !== false) persistData();
  if (options.syncBackend) queueProfileSync();
}

function getNutritionTargets(intake) {
  const proteinPct = 20, carbsPct = 50, fatPct = 30;
  return {
    protein: Math.round(intake * proteinPct / 100 / 4),
    carbs: Math.round(intake * carbsPct / 100 / 4),
    fat: Math.round(intake * fatPct / 100 / 9),
    water: state.waterGoal || 2000
  };
}

function getTodayNutritionTotals(date = getTodayLocalDate()) {
  const todayDiets = dietLog[date] || [];
  const totals = {
    kcal: 0,
    protein: 0,
    carbs: 0,
    fat: 0,
    water: waterLog[date] || 0,
    entries: todayDiets.length
  };
  todayDiets.forEach(entry => {
    (entry.foods || []).forEach(f => {
      totals.kcal += f.kcal || 0;
      totals.protein += f.protein || 0;
      totals.carbs += f.carbs || 0;
      totals.fat += f.fat || 0;
    });
  });
  totals.kcal = Math.round(totals.kcal);
  totals.protein = Math.round(totals.protein * 10) / 10;
  totals.carbs = Math.round(totals.carbs * 10) / 10;
  totals.fat = Math.round(totals.fat * 10) / 10;
  return totals;
}

function updateNutritionSummary(tdee, intake, dailyDeficit) {
  const targets = getNutritionTargets(intake);
  const proteinTargetG = targets.protein;
  const carbsTargetG = targets.carbs;
  const fatTargetG = targets.fat;
  const waterTarget = targets.water;
  const bmiVal = getCurrentWeight() / ((state.height / 100) ** 2);
  const bmiMeta = getBmiMeta(bmiVal);
  const weeklyLoss = getWeeklyLossDisplay();

  // --- Actual intake from today's logs ---
  const todayTotals = getTodayNutritionTotals();
  const actualKcal = todayTotals.kcal;
  const actualProtein = todayTotals.protein;
  const actualCarbs = todayTotals.carbs;
  const actualFat = todayTotals.fat;
  const actualWater = todayTotals.water;

  const remaining = Math.max(0, intake - actualKcal);

  document.getElementById('dash_weekly_loss').innerHTML = `${weeklyLoss.value > 0 ? '-' : weeklyLoss.value < 0 ? '+' : ''}${Math.abs(weeklyLoss.value).toFixed(1)}<span class="unit">kg</span>`;
  document.getElementById('dash_weekly_sub').textContent = weeklyLoss.text;
  document.getElementById('dash_weekly_sub').className = `metric-sub ${weeklyLoss.cls}`;
  document.getElementById('dash_intake').innerHTML = `${actualKcal.toLocaleString()}<span class="unit">kcal</span>`;
  document.getElementById('dash_intake_sub').textContent = `浠婃棩宸叉憚鍏?${actualKcal.toLocaleString()} kcal锛岀洰鏍?${intake.toLocaleString()} kcal`;
  document.getElementById('dash_deficit').innerHTML = `${dailyDeficit.toLocaleString()}<span class="unit">kcal</span>`;
  document.getElementById('dash_deficit_sub').textContent = dailyDeficit >= 700 ? '鑺傚鍋忓揩锛屾敞鎰忔仮澶? : dailyDeficit >= 400 ? '鑺傚绋冲Ε' : '鏇村鏄撻暱鏈熷潥鎸?';
  document.getElementById('dash_deficit_sub').className = `metric-sub ${dailyDeficit >= 700 ? 'warn' : 'good'}`;
  document.getElementById('dash_bmi_sub').textContent = bmiMeta.label;
  document.getElementById('dash_bmi_sub').className = `metric-sub ${bmiMeta.cls}`;

  document.getElementById('cal_intake').textContent = actualKcal.toLocaleString();
  document.getElementById('cal_target').textContent = tdee.toLocaleString();
  document.getElementById('cal_deficit').textContent = remaining.toLocaleString();

  // Progress bars - actual vs target
  const pPct = proteinTargetG > 0 ? Math.min(100, Math.round(actualProtein / proteinTargetG * 100)) : 0;
  document.getElementById('prog_protein').style.width = `${pPct}%`;
  document.getElementById('prog_protein_pct').textContent = `${actualProtein}g / ${proteinTargetG}g`;

  const cPct = carbsTargetG > 0 ? Math.min(100, Math.round(actualCarbs / carbsTargetG * 100)) : 0;
  document.getElementById('prog_carbs').style.width = `${cPct}%`;
  document.getElementById('prog_carbs_pct').textContent = `${actualCarbs}g / ${carbsTargetG}g`;

  const fPct = fatTargetG > 0 ? Math.min(100, Math.round(actualFat / fatTargetG * 100)) : 0;
  document.getElementById('prog_fat').style.width = `${fPct}%`;
  document.getElementById('prog_fat_pct').textContent = `${actualFat}g / ${fatTargetG}g`;

  const wPct = waterTarget > 0 ? Math.min(100, Math.round(actualWater / waterTarget * 100)) : 0;
  document.getElementById('prog_water').style.width = `${wPct}%`;
  document.getElementById('prog_water_pct').textContent = `${actualWater}ml / ${waterTarget}ml`;

  // Diet page
  document.getElementById('diet_breakfast_kcal').textContent = Math.round(actualKcal * 0.3).toLocaleString();
  document.getElementById('diet_lunch_kcal').textContent = Math.round(actualKcal * 0.4).toLocaleString();
  document.getElementById('diet_dinner_kcal').textContent = Math.round(actualKcal * 0.3).toLocaleString();
  document.getElementById('diet_total_kcal').textContent = actualKcal.toLocaleString();
  document.getElementById('diet_deficit_text').textContent = `璧ゅ瓧 -${dailyDeficit.toLocaleString()} kcal 路 宸叉憚鍏?${actualKcal.toLocaleString()} kcal`;

  document.getElementById('macro_protein_g').textContent = `${actualProtein}g / ${proteinTargetG}g`;
  document.getElementById('macro_protein_kcal').textContent = `= ${Math.round(actualProtein * 4)} kcal`;
  document.getElementById('macro_protein_fill').style.width = `${pPct}%`;

  document.getElementById('macro_carbs_g').textContent = `${actualCarbs}g / ${carbsTargetG}g`;
  document.getElementById('macro_carbs_kcal').textContent = `= ${Math.round(actualCarbs * 4)} kcal 路 鍏ㄨ胺鐗╀负涓籤;
  document.getElementById('macro_carbs_fill').style.width = `${cPct}%`;

  document.getElementById('macro_fat_g').textContent = `${actualFat}g / ${fatTargetG}g`;
  document.getElementById('macro_fat_kcal').textContent = `= ${Math.round(actualFat * 9)} kcal 路 浼樺厛涓嶉ケ鍜宍;
  document.getElementById('macro_fat_fill').style.width = `${fPct}%`;
}

function syncProfileForm() {
  if (state.isEmptyProfile) {
    document.getElementById('p_name').value = '';
    document.getElementById('p_gender').value = state.gender || '鐢?';
    document.getElementById('p_weight').value = '';
    document.getElementById('p_goal').value = '';
    document.getElementById('p_height').value = '';
    document.getElementById('p_age').value = '';
    document.getElementById('p_activity').selectedIndex = state.activityIdx || 1;
    document.getElementById('p_speed').selectedIndex = state.speedIdx || 1;
    document.getElementById('p_dietary').value = '';
    document.getElementById('p_fav_foods').value = '';
    setCheckedValuesInProfileGroup('杩愬姩鍠滃ソ', []);
    setCheckedValuesInProfileGroup('浠ｉ/椋熷搧鍠滃ソ', []);
    autoSuggestProfileGoal();
    return;
  }
  document.getElementById('p_name').value = state.name;
  document.getElementById('p_gender').value = state.gender || '鐢?';
  document.getElementById('p_weight').value = getCurrentWeight();
  document.getElementById('p_goal').value = state.goalWeight;
  document.getElementById('p_height').value = state.height;
  document.getElementById('p_age').value = state.age;
  document.getElementById('p_activity').selectedIndex = state.activityIdx;
  document.getElementById('p_speed').selectedIndex = state.speedIdx;
  document.getElementById('p_dietary').value = state.dietaryPreferences || '';
  document.getElementById('p_fav_foods').value = state.favoriteFoods || '';
  setCheckedValuesInProfileGroup('杩愬姩鍠滃ソ', state.exercisePreferences);
  setCheckedValuesInProfileGroup('浠ｉ/椋熷搧鍠滃ソ', state.productPreferences);
  autoSuggestProfileGoal();
}

function syncOnboardingForm() {
  applyOnboardingPlaceholders();
  if (state.isEmptyProfile) {
    document.getElementById('ob_name').value = '';
    document.getElementById('ob_gender').value = state.gender || '鐢?';
    document.getElementById('ob_age').value = '';
    document.getElementById('ob_height').value = '';
    document.getElementById('ob_weight').value = '';
    document.getElementById('ob_goal').value = '';
    obActivityIdx = state.activityIdx || 1;
    obSpeedIdx = state.speedIdx || 1;
    document.querySelectorAll('#ob3 .ob-option').forEach((el, idx) => {
      el.classList.toggle('selected', idx === obActivityIdx);
    });
    document.querySelectorAll('#ob4 .ob-option').forEach((el, idx) => {
      el.classList.toggle('selected', idx === obSpeedIdx);
    });
    autoSuggestObGoal();
    return;
  }
  document.getElementById('ob_name').value = state.name;
  document.getElementById('ob_gender').value = state.gender || '鐢?';
  document.getElementById('ob_age').value = state.age;
  document.getElementById('ob_height').value = state.height;
  document.getElementById('ob_weight').value = getCurrentWeight();
  document.getElementById('ob_goal').value = state.goalWeight;
  obActivityIdx = state.activityIdx;
  obSpeedIdx = state.speedIdx;

  document.querySelectorAll('#ob3 .ob-option').forEach((el, idx) => {
    el.classList.toggle('selected', idx === obActivityIdx);
  });
  document.querySelectorAll('#ob4 .ob-option').forEach((el, idx) => {
    el.classList.toggle('selected', idx === obSpeedIdx);
  });
  autoSuggestObGoal();
}

function openOnboarding(step = 1) {
  onboardingReentry = true;
  onboardingDraftSnapshot = JSON.parse(JSON.stringify({
    state,
    weightLog,
    waterLog,
    dietLog
  }));
  suppressOnboardingPersist = true;
  syncOnboardingForm();
  goStep(step);
  updateOnboardingUiState();
  document.getElementById('onboarding').style.display = 'flex';
}

function getProfileGroupByLabel(labelText) {
  return [...document.querySelectorAll('#profile .form-group')].find(group =>
    group.querySelector('.form-label')?.textContent.includes(labelText)
  ) || null;
}

function getCheckedValuesFromProfileGroup(labelText) {
  const group = getProfileGroupByLabel(labelText);
  if (!group) return [];
  return [...group.querySelectorAll('input[type="checkbox"]:checked')].map(cb => cb.value);
}

function setCheckedValuesInProfileGroup(labelText, values = []) {
  const group = getProfileGroupByLabel(labelText);
  if (!group) return;
  const selected = new Set(values);
  group.querySelectorAll('input[type="checkbox"]').forEach(cb => {
    cb.checked = selected.has(cb.value);
  });
}

function collectProfileStateFromForm() {
  state.gender = document.getElementById('p_gender').value || state.gender || '鐢?';
  state.exercisePreferences = getCheckedValuesFromProfileGroup('杩愬姩鍠滃ソ');
  state.productPreferences = getCheckedValuesFromProfileGroup('浠ｉ/椋熷搧鍠滃ソ');
  state.dietaryPreferences = document.getElementById('p_dietary')?.value?.trim() || '';
  state.favoriteFoods = document.getElementById('p_fav_foods')?.value?.trim() || '';
}

function getCurrentProfilePayload() {
  collectProfileStateFromForm();
  const currentWeight = getCurrentWeight();
  const bmi = Number.isFinite(currentWeight) && Number.isFinite(state.height) && state.height
    ? +((currentWeight / ((state.height/100)**2)).toFixed(1))
    : null;
  return {
    name: state.name,
    gender: state.gender,
    height: state.height,
    weight: currentWeight,
    goal_weight: state.goalWeight,
    age: state.age,
    activity_level: getActivityLabel(state.activityIdx),
    tdee: document.getElementById('tdee_val')?.textContent?.replace(' kcal','') || '鈥?',
    daily_intake: document.getElementById('intake_val')?.textContent?.replace(' kcal','') || '鈥?',
    weekly_loss_target: getWeeklyLossTarget(),
    bmi,
    exercise_preferences: [...state.exercisePreferences],
    product_preferences: [...state.productPreferences],
    dietary_preferences: state.dietaryPreferences,
    favorite_foods: state.favoriteFoods,
    caution_notes: buildUserCautionNotes()
  };
}

/* 鈹€鈹€鈹€ ONBOARDING 鈹€鈹€鈹€ */
let obActivityIdx = 1, obSpeedIdx = 1;
let onboardingReentry = false;
const ONBOARDING_RECOMMENDED_PLACEHOLDER = Object.freeze({
  name: '鏉庡',
  age: 28,
  height: 165,
  weight: 68.0,
  goalWeight: 56.0
});

function applyOnboardingPlaceholders() {
  const rec = ONBOARDING_RECOMMENDED_PLACEHOLDER;
  const fields = {
    ob_name: `鎺ㄨ崘锛?{rec.name}`,
    ob_age: `鎺ㄨ崘锛?{rec.age}`,
    ob_height: `鎺ㄨ崘锛?{rec.height}`,
    ob_weight: `鎺ㄨ崘锛?{rec.weight.toFixed(1)}`,
    ob_goal: `鎺ㄨ崘锛?{rec.goalWeight.toFixed(1)}`
  };
  Object.entries(fields).forEach(([id, placeholder]) => {
    const el = document.getElementById(id);
    if (el) el.placeholder = placeholder;
  });
}

function updateOnboardingUiState() {
  const canCancel = onboardingReentry || !!onboardingDraftSnapshot;
  document.querySelectorAll('.ob-cancel-action').forEach(el => {
    el.style.display = canCancel ? 'inline-block' : 'none';
  });
  document.querySelectorAll('.ob-reentry-note').forEach(el => {
    el.style.display = canCancel ? 'block' : 'none';
  });
}

function goStep(n) {
  document.querySelectorAll('.ob-step').forEach((s,i) => s.classList.toggle('active', i === n-1));
  document.querySelectorAll('.ob-step-indicator').forEach(indicator => {
    indicator.querySelectorAll('.ob-dot').forEach((d,i) => {
      d.classList.toggle('active', i === n-1);
      d.classList.toggle('done', i < n-1);
    });
  });
  updateOnboardingUiState();
}
function selectActivity(el, idx) {
  document.querySelectorAll('#ob3 .ob-option').forEach(o => o.classList.remove('selected'));
  el.classList.add('selected'); obActivityIdx = idx;
}
function selectSpeed(el, idx) {
  document.querySelectorAll('#ob4 .ob-option').forEach(o => o.classList.remove('selected'));
  el.classList.add('selected'); obSpeedIdx = idx;
}
function finishOnboarding() {
  if (onboardingResetOnFinish) {
    const confirmed = window.confirm('淇濆瓨鏂扮殑鍒濆璁剧疆浼氭竻闄ゅ綋鍓嶆。妗堛€佷綋閲嶈褰曘€侀ギ椋熼ギ姘磋褰曞拰鎶ュ憡缂撳瓨锛屽苟鐢ㄥ垰濉啓鐨勪俊鎭噸鏂板紑濮嬨€傜‘瀹氶噸缃苟淇濆瓨鍚楋紵');
    if (!confirmed) return;
  }

  const name = document.getElementById('ob_name').value.trim() || '鐢ㄦ埛';
  const gender = document.getElementById('ob_gender').value || state.gender || '鐢?';
  const w = parseFloat(document.getElementById('ob_weight').value) || 82.4;
  const g = parseFloat(document.getElementById('ob_goal').value) || 70;
  const h = parseFloat(document.getElementById('ob_height').value) || 175;
  const age = parseInt(document.getElementById('ob_age').value) || 28;
  const weightCheck = validateWeightPlausibility(w, { date: getTodayLocalDate(), compareWithPrevious: false });
  if (!weightCheck.ok) { toast(weightCheck.reason); return; }
  if (!Number.isFinite(h) || h < 120 || h > 230) { toast('韬珮寤鸿濉啓 120鈥?30cm 涔嬮棿鐨勬暟鍊笺€?'); return; }
  if (!Number.isFinite(g) || g < 30 || g > 250) { toast('鐩爣浣撻噸寤鸿濉啓 30鈥?50kg 涔嬮棿鐨勬暟鍊笺€?'); return; }
  if (!Number.isFinite(age) || age < 10 || age > 100) { toast('骞撮緞寤鸿濉啓 10鈥?00 宀佷箣闂寸殑鏁板€笺€?'); return; }

  state.name = name; state.gender = gender; state.weight = w; state.goalWeight = g;
  state.height = h; state.age = age; state.activityIdx = obActivityIdx; state.speedIdx = obSpeedIdx;
  state.isEmptyProfile = false;
  state.hasManualGoalOverride = true;
  if (onboardingResetOnFinish) {
    clearTransientLocalState({ clearChatLayout: false });
    clearWeightRecords();
    clearDailyTrackingData();
    clearChatMessages();
  }
  upsertWeightEntry(getTodayLocalDate(), w);

  document.getElementById('onboarding').style.display = 'none';
  onboardingReentry = false;
  onboardingResetOnFinish = false;
  onboardingDraftSnapshot = null;
  suppressOnboardingPersist = false;
  refreshAllDerivedUI({ syncBackend: true });
  toast('娆㈣繋锛? + name + '锛佷綘鐨勭洰鏍囧凡璁剧疆濂?馃帀');
}
function skipOnboarding() {
  document.getElementById('onboarding').style.display = 'none';
  onboardingReentry = false;
  onboardingResetOnFinish = false;
  onboardingDraftSnapshot = null;
  suppressOnboardingPersist = false;
  persistData();
}

function cancelOnboarding() {
  if (!onboardingDraftSnapshot) {
    skipOnboarding();
    return;
  }
  applyDataSnapshot(onboardingDraftSnapshot, {
    syncBackend: false,
    resetReport: false,
    persist: false,
    closeOnboarding: true
  });
  onboardingDraftSnapshot = null;
  onboardingReentry = false;
  onboardingResetOnFinish = false;
  suppressOnboardingPersist = false;
  syncOnboardingForm();
  toast('宸插彇娑堜慨鏀癸紝淇濈暀鍘熻缃?');
}

function showInitialOnboarding() {
  onboardingReentry = false;
  onboardingResetOnFinish = false;
  onboardingDraftSnapshot = null;
  suppressOnboardingPersist = false;
  syncOnboardingForm();
  goStep(1);
  updateOnboardingUiState();
  document.getElementById('onboarding').style.display = 'flex';
}

function resetUserProfileState() {
  Object.assign(state, JSON.parse(JSON.stringify(EMPTY_STATE_TEMPLATE)));
}

function clearWeightRecords() {
  weightLog.splice(0, weightLog.length);
  state.weight = null;
}

function clearDailyTrackingData() {
  waterLog = {};
  dietLog = {};
}

function clearChatMessages() {
  const chatMessages = document.getElementById('chatMessages');
  if (chatMessages) chatMessages.innerHTML = '';
}

function clearTransientLocalState(options = {}) {
  clearCachedAiReport();
  localStorage.removeItem('slimtrack.demo.loaded');
  if (options.clearChatLayout) {
    localStorage.removeItem('slimtrack.chat.width');
    localStorage.removeItem('slimtrack.chat.height');
    localStorage.removeItem('slimtrack.chat.right');
    localStorage.removeItem('slimtrack.chat.bottom');
    localStorage.removeItem('slimtrack.chat.fullscreen');
  }
}

function resetToEmptyState(options = {}) {
  clearTransientLocalState({ clearChatLayout: options.clearChatLayout === true });
  resetUserProfileState();
  clearWeightRecords();
  clearDailyTrackingData();
  onboardingDraftSnapshot = null;
  onboardingReentry = false;
  suppressOnboardingPersist = true;
  clearChatMessages();
  refreshAllDerivedUI({ syncBackend: options.syncBackend === true, persist: false });
}

function startOnboardingSetup() {
  onboardingResetOnFinish = !state.isEmptyProfile;
  onboardingReentry = onboardingResetOnFinish;
  onboardingDraftSnapshot = onboardingResetOnFinish ? JSON.parse(JSON.stringify({
    state,
    weightLog,
    waterLog,
    dietLog
  })) : null;
  suppressOnboardingPersist = true;
  resetUserProfileState();
  clearWeightRecords();
  clearDailyTrackingData();
  syncOnboardingForm();
  goStep(2);
  document.getElementById('onboarding').style.display = 'flex';
}

function getSuggestedGoalWeight({ gender, height, currentWeight }) {
  const h = Number(height);
  const w = Number(currentWeight);
  if (!Number.isFinite(h) || h < 120 || h > 230) return null;
  const bmiTarget = gender === '濂?' ? 21.2 : 22.0;
  let suggested = Math.round((((h / 100) ** 2) * bmiTarget) * 10) / 10;
  if (Number.isFinite(w) && w > 0) {
    suggested = Math.min(suggested, Math.round((w * 0.94) * 10) / 10);
    suggested = Math.max(suggested, Math.round((w * 0.72) * 10) / 10);
  }
  return Math.max(40, Math.min(200, suggested));
}

function markObGoalManual() {
  state.hasManualGoalOverride = true;
  state.hasOldGoal = true;
}

function markProfileGoalManual() {
  state.hasManualGoalOverride = true;
  state.hasOldGoal = true;
}

function autoSuggestObGoal(force = false) {
  if (!force && state.hasManualGoalOverride) return;
  const gender = document.getElementById('ob_gender')?.value || state.gender || '鐢?';
  const height = parseFloat(document.getElementById('ob_height')?.value);
  const currentWeight = parseFloat(document.getElementById('ob_weight')?.value);
  const suggested = getSuggestedGoalWeight({ gender, height, currentWeight });
  if (!Number.isFinite(suggested)) {
    syncObGoalSlider();
    return;
  }
  const input = document.getElementById('ob_goal');
  if (input) input.value = suggested.toFixed(1);
  syncObGoalSlider();
}

function autoSuggestProfileGoal(force = false) {
  if (!force && state.hasManualGoalOverride) return;
  const gender = document.getElementById('p_gender')?.value || state.gender || '鐢?';
  const height = parseFloat(document.getElementById('p_height')?.value);
  const currentWeight = parseFloat(document.getElementById('p_weight')?.value);
  const suggested = getSuggestedGoalWeight({ gender, height, currentWeight });
  if (!Number.isFinite(suggested)) {
    syncPGoalSlider();
    return;
  }
  const input = document.getElementById('p_goal');
  if (input) input.value = suggested.toFixed(1);
  syncPGoalSlider();
}

function applyObGoalSuggestion() {
  state.hasManualGoalOverride = false;
  autoSuggestObGoal(true);
  toast('宸叉寜褰撳墠淇℃伅閲嶆柊棰勬祴鐩爣浣撻噸');
}

/* 鈹€鈹€鈹€ ONBOARDING GOAL SLIDER 鈹€鈹€鈹€ */
function syncObGoalSlider() {
  const input = document.getElementById('ob_goal');
  const slider = document.getElementById('ob_goal_slider');
  const tip = document.getElementById('obGoalTip');
  if (state.isEmptyProfile && !String(input.value || '').trim()) {
    slider.value = ONBOARDING_RECOMMENDED_PLACEHOLDER.goalWeight;
    tip.textContent = `鎺ㄨ崘锛?{ONBOARDING_RECOMMENDED_PLACEHOLDER.goalWeight.toFixed(1)} kg`;
    return;
  }
  let val = parseFloat(input.value) || 70;
  val = Math.max(40, Math.min(200, val));
  slider.value = val;
  input.value = val.toFixed(1);
  tip.textContent = `鐩爣浣撻噸锛?{val.toFixed(1)} kg`;
}
function syncObGoalInput() {
  const input = document.getElementById('ob_goal');
  const slider = document.getElementById('ob_goal_slider');
  const tip = document.getElementById('obGoalTip');
  const val = parseFloat(slider.value) || 70;
  input.value = val.toFixed(1);
  tip.textContent = `鐩爣浣撻噸锛?{val.toFixed(1)} kg`;
}
function cycleObGoalMode() {
  applyObGoalSuggestion();
}

/* 鈹€鈹€鈹€ PAGE NAV 鈹€鈹€鈹€ */
const pages = ['dashboard','profile','log','diet','exercise','products','report'];
function showPage(id) {
  pages.forEach(p => document.getElementById(p).classList.toggle('active', p === id));
  document.querySelectorAll('.nav-btn').forEach((b,i) => b.classList.toggle('active', pages[i] === id));
  document.querySelectorAll('.bn-item').forEach((b,i) => b.classList.toggle('active', ['dashboard','log','diet','exercise','report'][i] === id));
  if (id === 'log' && !window.logInited) { initLogChart(); window.logInited = true; }
  if (id === 'diet' && !window.dietInited) { initMacroChart(); window.dietInited = true; }
  if (id === 'exercise' && !window.exInited) { initExChart(); window.exInited = true; }
}

/* 鈹€鈹€鈹€ TOAST 鈹€鈹€鈹€ */
let toastTimer = null;
function toast(msg) {
  const el = document.getElementById('toastEl');
  if (!el) return;
  clearTimeout(toastTimer);
  const text = String(msg || '').trim();
  if (!text) {
    el.classList.remove('show');
    el.textContent = '';
    return;
  }
  el.textContent = text;
  el.classList.add('show');
  toastTimer = setTimeout(() => {
    el.classList.remove('show');
    setTimeout(() => {
      if (!el.classList.contains('show')) {
        el.textContent = '';
      }
    }, 220);
  }, 2600);
}

/* 鈹€鈹€鈹€ TDEE CALC 鈹€鈹€鈹€ */
function recalcTDEE() {
  if (state.isEmptyProfile) {
    document.getElementById('bmr_val').textContent = '鈥?kcal';
    document.getElementById('tdee_val').textContent = '鈥?kcal';
    document.getElementById('intake_val').textContent = '鈥?kcal';
    document.getElementById('intake_desc').textContent = '璇峰厛濉啓鍩烘湰淇℃伅浠ョ敓鎴愮儹閲忓缓璁?';
    updateNutritionSummary(0, 0, 0);
    return;
  }
  const w = parseFloat(document.getElementById('p_weight').value) || state.weight;
  const h = parseFloat(document.getElementById('p_height').value) || state.height;
  const age = parseInt(document.getElementById('p_age').value) || state.age;
  const actIdx = document.getElementById('p_activity').selectedIndex;
  const multipliers = [1.2, 1.375, 1.55, 1.55, 1.725, 1.9, 2.1];
  const bmr = Math.round(10*w + 6.25*h - 5*age + 5);
  const tdee = Math.round(bmr * multipliers[actIdx]);
  const weeklyLoss = [0.2, 0.3, 0.5, 0.8, 1.0][document.getElementById('p_speed').selectedIndex] || 0.5;
  const dailyDeficit = Math.round((weeklyLoss * 7700) / 7);
  const calculatedIntake = Math.max(1200, Math.round(tdee - dailyDeficit));
  const intake = state.manualDailyIntake || calculatedIntake;
  document.getElementById('bmr_val').textContent = bmr.toLocaleString() + ' kcal';
  document.getElementById('tdee_val').textContent = tdee.toLocaleString() + ' kcal';
  document.getElementById('intake_val').textContent = intake.toLocaleString() + ' kcal';
  const actualDeficit = Math.max(0, tdee - intake);
  document.getElementById('intake_desc').textContent = state.manualDailyIntake
    ? `寤鸿鎽勫叆 ${intake.toLocaleString()} kcal锛屽綋鍓嶈丹瀛楃害 ${actualDeficit} kcal`
    : `鐑噺璧ゅ瓧 ${dailyDeficit} kcal锛岄璁℃瘡鍛ㄥ噺閲?${weeklyLoss.toFixed(1)} kg`;
  updateNutritionSummary(tdee, intake, actualDeficit);
}

/* 鈹€鈹€鈹€ SAVE PROFILE 鈹€鈹€鈹€ */
function saveProfile() {
  state.name = document.getElementById('p_name').value;
  const profileWeight = parseFloat(document.getElementById('p_weight').value) || getCurrentWeight();
  const goalWeight = parseFloat(document.getElementById('p_goal').value) || state.goalWeight;
  const height = parseFloat(document.getElementById('p_height').value) || state.height;
  const age = parseInt(document.getElementById('p_age').value) || state.age;
  const weightCheck = validateWeightPlausibility(profileWeight, { date: getTodayLocalDate(), compareWithPrevious: false });
  if (!weightCheck.ok) { toast(weightCheck.reason); return; }
  if (!Number.isFinite(goalWeight) || goalWeight < 30 || goalWeight > 250) { toast('鐩爣浣撻噸寤鸿濉啓 30鈥?50kg 涔嬮棿鐨勬暟鍊笺€?'); return; }
  if (!Number.isFinite(height) || height < 120 || height > 230) { toast('韬珮寤鸿濉啓 120鈥?30cm 涔嬮棿鐨勬暟鍊笺€?'); return; }
  if (!Number.isFinite(age) || age < 10 || age > 100) { toast('骞撮緞寤鸿濉啓 10鈥?00 宀佷箣闂寸殑鏁板€笺€?'); return; }
  state.goalWeight = goalWeight;
  state.height = height;
  state.age = age;
  state.isEmptyProfile = false;
  state.hasManualGoalOverride = true;
  state.activityIdx = document.getElementById('p_activity').selectedIndex;
  state.speedIdx = document.getElementById('p_speed').selectedIndex;
  collectProfileStateFromForm();
  if (Math.abs(profileWeight - getCurrentWeight()) > 0.001) {
    upsertWeightEntry(getTodayLocalDate(), profileWeight);
  } else {
    state.weight = profileWeight;
  }
  refreshAllDerivedUI({ syncBackend: true });
  toast('妗ｆ宸蹭繚瀛橈紝棰勬祴鏇茬嚎宸叉洿鏂?鉁?');
}

/* 鈹€鈹€鈹€ UPDATE HERO 鈹€鈹€鈹€ */
function updateHeroFromState() {
  if (state.isEmptyProfile) {
    document.getElementById('heroGreeting').textContent = getGreeting() + '娆㈣繋寮€濮嬭缃?馃憢';
    document.getElementById('heroLost').textContent = '鈥?';
    document.getElementById('heroLeft').textContent = '鈥?';
    document.getElementById('h_cw').textContent = '鈥?';
    document.getElementById('h_gw').textContent = '鈥?';
    document.getElementById('h_bmi').textContent = '鈥?';
    document.getElementById('h_eta').textContent = '鈥?';
    document.getElementById('dash_bmi').textContent = '鈥?';
    document.getElementById('ms_cw').textContent = '鈥?';
    document.getElementById('ms_gw').textContent = '鈥?';
    document.getElementById('navAvatar').textContent = 'ST';
    document.getElementById('reportAvatar').textContent = 'ST';
    document.getElementById('reportName').textContent = '浣犵殑鍋ュ悍鎶ュ憡';
    document.getElementById('bmi_label').textContent = '寰呭～鍐?';
    document.getElementById('bmiNeedle').style.left = '50%';
    return;
  }
  const currentWeight = getCurrentWeight();
  const startWeight = getStartWeight();
  const weeklyLoss = getWeeklyLossTarget();
  const bmi = (currentWeight / ((state.height/100)**2)).toFixed(1);
  const lost = (startWeight - currentWeight).toFixed(1);
  const left = (currentWeight - state.goalWeight).toFixed(1);
  const weeksLeft = Math.max(0, left) / weeklyLoss;
  const eta = new Date(); eta.setDate(eta.getDate() + weeksLeft*7);
  const etaStr = (eta.getMonth()+1) + '/' + eta.getDate();

  document.getElementById('heroGreeting').textContent = getGreeting() + state.name + ' 馃憢';
  document.getElementById('heroLost').textContent = Math.max(0, lost);
  document.getElementById('heroLeft').textContent = Math.max(0, left);
  document.getElementById('h_cw').textContent = currentWeight.toFixed(1);
  document.getElementById('h_gw').textContent = state.goalWeight.toFixed(1);
  document.getElementById('h_bmi').textContent = bmi;
  document.getElementById('h_eta').textContent = etaStr;
  document.getElementById('dash_bmi').textContent = bmi;
  document.getElementById('ms_cw').textContent = currentWeight.toFixed(1);
  document.getElementById('ms_gw').textContent = state.goalWeight.toFixed(1);
  document.getElementById('navAvatar').textContent = state.name.slice(0,2).toUpperCase();
  document.getElementById('reportAvatar').textContent = state.name.slice(0,2).toUpperCase();
  document.getElementById('reportName').textContent = state.name + ' 鐨勫仴搴锋姤鍛?';

  // BMI needle
  const bmiVal = parseFloat(bmi);
  const bmiMeta = getBmiMeta(bmiVal);
  const bmiPct = Math.min(95, Math.max(5, ((bmiVal - 14) / (40 - 14)) * 100));
  document.getElementById('bmiNeedle').style.left = bmiPct + '%';
  let bmiText = bmiVal + ' 鈥? + bmiMeta.label;
  document.getElementById('bmi_label').textContent = bmiText;
}

function getGreeting() {
  const h = new Date().getHours();
  return h < 12 ? '鏃╀笂濂斤紝' : h < 18 ? '涓嬪崍濂斤紝' : '鏅氫笂濂斤紝';
}

/* 鈹€鈹€鈹€ WEIGHT LOG 鈹€鈹€鈹€ */
function renderLog() {
  const list = document.getElementById('weightLogList');
  list.innerHTML = [...weightLog].reverse().map((r, i, arr) => {
    const prev = arr[i+1];
    const delta = prev ? (r.w - prev.w) : 0;
    const deltaStr = i === arr.length-1 ? '' : (delta > 0 ? '+' : '') + delta.toFixed(1) + ' kg';
    const cls = delta < 0 ? 'dn' : delta > 0 ? 'up' : '';
    const dateStr = r.date;
    return `<div class="log-item" data-date="${dateStr}">
      <span class="log-date">${dateStr}</span>
      <span class="log-weight" id="lw_${dateStr}">${r.w.toFixed(1)} kg</span>
      <span class="log-delta ${cls}">${deltaStr}</span>
      <span class="log-item-actions">
        <button onclick="editWeight('${dateStr}')" title="缂栬緫">鉁忥笍</button>
        <button class="del-btn" onclick="deleteWeight('${dateStr}')" title="鍒犻櫎">馃棏锔?/button>
      </span>
    </div>`;
  }).join('');
}
// renderLog called in DOMContentLoaded

document.getElementById('dateInput').value = getTodayLocalDate();

function refreshAfterWeightChange() {
  refreshAllDerivedUI({ syncBackend: true });
}

function editWeight(dateStr) {
  const entry = weightLog.find(r => r.date === dateStr);
  if (!entry) return;
  const span = document.getElementById('lw_' + dateStr);
  const currentVal = entry.w.toFixed(1);
  span.innerHTML = `<input class="weight-edit-input" type="number" step="0.1" value="${currentVal}" style="width:70px;padding:4px 8px;border:1.5px solid var(--blue);border-radius:6px;font-size:14px;text-align:center;font-family:'Outfit',sans-serif;outline:none;">
    <button onclick="saveWeight('${dateStr}')" style="background:none;border:none;cursor:pointer;padding:2px 6px;color:var(--green);font-size:13px;">鉁?/button>
    <button onclick="renderLog()" style="background:none;border:none;cursor:pointer;padding:2px 6px;color:var(--red);font-size:13px;">鉁?/button>`;
  const inp = span.querySelector('input');
  inp.focus();
  inp.select();
}

function saveWeight(dateStr) {
  const span = document.getElementById('lw_' + dateStr);
  const inp = span.querySelector('input');
  if (!inp) return;
  const val = parseFloat(inp.value);
  const plausibility = validateWeightPlausibility(val, { date: dateStr, compareWithPrevious: false });
  if (!plausibility.ok) { toast(plausibility.reason); return; }
  upsertWeightEntry(dateStr, val);
  refreshAfterWeightChange();
  toast(plausibility.severity === 'warn' ? `宸叉洿鏂帮紝寤鸿澶嶆牳锛?{val.toFixed(1)} kg` : `鉁?宸叉洿鏂?${dateStr} 浣撻噸涓?${val.toFixed(1)} kg`);
}

function deleteWeight(dateStr) {
  if (!confirm(`纭畾瑕佸垹闄?${dateStr} 鐨勪綋閲嶈褰曞悧锛焋)) return;
  const idx = weightLog.findIndex(r => r.date === dateStr);
  if (idx === -1) return;
  weightLog.splice(idx, 1);
  if (weightLog.length > 0) state.weight = weightLog[weightLog.length - 1].w;
  refreshAfterWeightChange();
  toast(`宸插垹闄?${dateStr} 鐨勮褰昤);
}

function clearWeightLogOnly() {
  const ok = window.confirm('纭畾娓呯┖鎵€鏈変綋閲嶈褰曞悧锛熸。妗堝熀鏈俊鎭細淇濈暀锛岄娴嬫洸绾夸細閲嶇疆銆?');
  if (!ok) return;
  clearWeightRecords();
  refreshAllDerivedUI({ syncBackend: true });
  toast('宸叉竻绌轰綋閲嶈褰?');
}

function addWeight() {
  const w = parseFloat(document.getElementById('weightInput').value);
  const d = document.getElementById('dateInput').value;
  if (!w || !d) { toast('璇峰～鍐欎綋閲嶅拰鏃ユ湡'); return; }
  const plausibility = validateWeightPlausibility(w, { date: d });
  if (!plausibility.ok) { toast(plausibility.reason); return; }
  upsertWeightEntry(d, w);
  refreshAfterWeightChange();
  document.getElementById('weightInput').value = '';
  toast(plausibility.severity === 'warn' ? `宸茶褰曪紝寤鸿澶嶆牳锛?{w.toFixed(1)} kg` : `鉁?宸茶褰?${w.toFixed(1)} kg`);
}

/* 鈹€鈹€鈹€ PREDICTION CHART 鈹€鈹€鈹€ */
let predChartInst = null;

function buildPredData() {
  const labels = [], actual = [], predicted = [];
  const startW = getStartWeight();
  const startDate = weightLog[0] ? new Date(weightLog[0].date) : new Date('2025-12-20');
  const weeklyLoss = getWeeklyLossTarget();
  const totalDays = Math.ceil((startW - state.goalWeight) / weeklyLoss) * 7 + 28;
  const totalPts = Math.min(Math.round(totalDays / 3), 60);

  for (let i = 0; i <= totalPts; i++) {
    const d = new Date(startDate); d.setDate(d.getDate() + i*3);
    labels.push((d.getMonth()+1)+'/'+d.getDate());
    const pval = Math.max(state.goalWeight, startW - i * (weeklyLoss * 3/7));
    predicted.push(+pval.toFixed(1));

    // match actual log data
    const dateStr = d.toISOString().slice(0,10);
    const latest = weightLog.filter(r => r.date <= dateStr).pop();
    actual.push(latest && d <= new Date() ? latest.w : null);
  }
  return { labels, actual, predicted };
}

function getWeightChartScale(...seriesList) {
  const values = seriesList
    .flat()
    .filter(v => Number.isFinite(v));
  if (!values.length) return { min: 40, max: 120, stepSize: 10 };

  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const span = Math.max(4, maxVal - minVal);
  const stepSize = span <= 8 ? 2 : span <= 18 ? 5 : 10;
  const lowerPadding = minVal >= 70
    ? Math.max(10, span * 0.55)
    : minVal >= 55
    ? Math.max(6, span * 0.45)
    : Math.max(4, span * 0.35);
  const upperPadding = Math.max(3, span * 0.18);
  let min = Math.floor((minVal - lowerPadding) / stepSize) * stepSize;
  let max = Math.ceil((maxVal + upperPadding) / stepSize) * stepSize;

  if (max - min < stepSize * 4) {
    const center = (minVal + maxVal) / 2;
    min = Math.floor((center - stepSize * 2) / stepSize) * stepSize;
    max = Math.ceil((center + stepSize * 2) / stepSize) * stepSize;
  }

  min = Math.max(0, min);
  max = Math.max(max, min + stepSize * 4);
  return { min, max, stepSize };
}

function formatWeightTick(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '';
  return `${num.toFixed(1)} kg`;
}

function applyPredChartScale(actual, predicted) {
  if (!predChartInst) return;
  const scale = getWeightChartScale(actual, predicted);
  const y = predChartInst.options.scales.y;
  y.beginAtZero = false;
  y.min = scale.min;
  y.max = scale.max;
  y.ticks.stepSize = scale.stepSize;
}

function rebuildPredChart() {
  if (!predChartInst) return;
  const { labels, actual, predicted } = buildPredData();
  predChartInst.data.labels = labels;
  predChartInst.data.datasets[0].data = actual;
  predChartInst.data.datasets[1].data = predicted;
  applyPredChartScale(actual, predicted);
  predChartInst.update();
}

(function initPredChart() {
  const { labels, actual, predicted } = buildPredData();
  const predScale = getWeightChartScale(actual, predicted);
  predChartInst = new Chart(document.getElementById('predChart'), {
    type: 'line',
    data: { labels, datasets: [
      { label:'瀹為檯浣撻噸', data:actual, borderColor:'#3B82F6', backgroundColor:'rgba(59,130,246,0.08)', borderWidth:2.5, pointRadius:3, pointBackgroundColor:'#3B82F6', tension:0.4, fill:true },
      { label:'棰勬祴杞ㄨ抗', data:predicted, borderColor:'#38BDF8', borderWidth:1.5, borderDash:[6,4], pointRadius:0, tension:0.4 }
    ]},
    options: {
      responsive:true, maintainAspectRatio:false,
      plugins:{ legend:{ display:false } },
      scales:{
        x:{ ticks:{ maxTicksLimit:8, font:{size:11}, color:'#7B95B4' }, grid:{ display:false } },
        y:{ beginAtZero:false, min:predScale.min, max:predScale.max, ticks:{ stepSize:predScale.stepSize, font:{size:11}, color:'#7B95B4', callback:v=>formatWeightTick(v) }, grid:{ color:'rgba(59,130,246,0.05)' } }
      }
    }
  });
})();

/* 鈹€鈹€鈹€ LOG CHART 鈹€鈹€鈹€ */
let logChartInst = null;
function initLogChart() {
  const logScale = getWeightChartScale(weightLog.map(r => r.w));
  logChartInst = new Chart(document.getElementById('logChart'), {
    type:'line',
    data:{
      labels: weightLog.map(r=>r.date.slice(5)),
      datasets:[{ label:'浣撻噸', data:weightLog.map(r=>r.w), borderColor:'#3B82F6', backgroundColor:'rgba(59,130,246,0.07)', borderWidth:2.5, pointRadius:5, pointBackgroundColor:'#3B82F6', tension:0.35, fill:true }]
    },
    options:{
      responsive:true, maintainAspectRatio:false,
      plugins:{ legend:{ display:false } },
      scales:{
        x:{ grid:{ display:false }, ticks:{ font:{size:11}, color:'#7B95B4' } },
        y:{
          min: logScale.min,
          max: logScale.max,
          ticks:{ stepSize:logScale.stepSize, font:{size:11}, color:'#7B95B4', callback:v=>formatWeightTick(v) },
          grid:{ color:'rgba(59,130,246,0.05)' }
        }
      }
    }
  });
}
function updateLogChart() {
  if (!logChartInst) return;
  logChartInst.data.labels = weightLog.map(r=>r.date.slice(5));
  logChartInst.data.datasets[0].data = weightLog.map(r=>r.w);
  const logScale = getWeightChartScale(weightLog.map(r => r.w));
  logChartInst.options.scales.y.min = logScale.min;
  logChartInst.options.scales.y.max = logScale.max;
  logChartInst.options.scales.y.ticks.stepSize = logScale.stepSize;
  logChartInst.update();
}

/* 鈹€鈹€鈹€ MACRO CHART 鈹€鈹€鈹€ */
function initMacroChart() {
  const macroChartEl = document.getElementById('macroChart');
  if (!macroChartEl) return;
  new Chart(macroChartEl, {
    type:'doughnut',
    data:{ labels:['铔嬬櫧璐?30%','纰虫按 40%','鑴傝偑 30%'], datasets:[{ data:[30,40,30], backgroundColor:['#3B82F6','#F59E0B','#38BDF8'], borderWidth:0, hoverOffset:6 }] },
    options:{ responsive:true, maintainAspectRatio:false, plugins:{ legend:{ display:false } }, cutout:'68%' }
  });
}

/* 鈹€鈹€鈹€ EXERCISE CHART 鈹€鈹€鈹€ */
function initExChart() {
  new Chart(document.getElementById('exChart'), {
    type:'bar',
    data:{
      labels:['鍛ㄤ竴','鍛ㄤ簩','鍛ㄤ笁','鍛ㄥ洓','鍛ㄤ簲','鍛ㄥ叚','鍛ㄦ棩'],
      datasets:[{ label:'娑堣€?kcal', data:[320,280,350,320,280,150,80], backgroundColor:['#3B82F6','#60A5FA','#F59E0B','#3B82F6','#60A5FA','#38BDF8','#BFDBFE'], borderRadius:8 }]
    },
    options:{
      responsive:true, maintainAspectRatio:false,
      plugins:{ legend:{ display:false } },
      scales:{
        x:{ grid:{ display:false }, ticks:{ font:{size:12}, color:'#7B95B4' } },
        y:{ ticks:{ font:{size:11}, color:'#7B95B4', callback:v=>v+' kcal' }, grid:{ color:'rgba(59,130,246,0.05)' } }
      }
    }
  });
}

/* 鈹€鈹€鈹€ REPORT 鈹€鈹€鈹€ */
let reportChartInst = null;


/* 鈹€鈹€鈹€ PRODUCTS 鈹€鈹€鈹€ */
function addToCart(name) { toast('鉁?宸插姞鍏ヨ喘鐗╄溅锛? + name); }

/* 鈹€鈹€鈹€ INIT 鈹€鈹€鈹€ */
// moved to DOMContentLoaded

/* 鈹€鈹€鈹€ PRODUCT FILTER 鈹€鈹€鈹€ */
function filterProducts(cat, btn) {
  document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  const brandCats = new Set(['cn', 'au', 'atomy']);

  document.querySelectorAll('.brand-section').forEach(section => {
    const sectionKey = section.dataset.section || '';
    let visibleCount = 0;

    section.querySelectorAll('.product-card').forEach(card => {
      const cats = (card.dataset.cat || '').split(/\s+/).filter(Boolean);
      const matched = cat === 'all'
        ? true
        : brandCats.has(cat)
        ? cats.includes(cat)
        : cats.includes(cat);

      card.style.display = matched ? '' : 'none';
      if (matched) visibleCount += 1;
    });

    const showSection = cat === 'all'
      ? visibleCount > 0
      : brandCats.has(cat)
      ? sectionKey === cat && visibleCount > 0
      : visibleCount > 0;

    section.style.display = showSection ? '' : 'none';
  });
}

/* 鈹€鈹€鈹€ MEAL PLAN DATA 鈹€鈹€鈹€ */
const mealPlans = [
  { // 鍛ㄤ竴
    label: "鍛ㄤ竴 路 涓紡楂樿泲鐧藉惎鍔ㄦ棩",
    breakfast: { name:"璞嗘祮楦¤泲鏉傜伯鏃╅", kcal:430, items:["鏃犵硸璞嗘祮 300ml","姘寸叜铔?2涓紙铔嬬櫧璐ㄧ害13g锛?',"鐜夌背/绾㈣柉 150g锛堜簩閫変竴锛?',"鏃犵硸閰稿ザ 100g","榛勭摐鎴栧皬鐣寗 1浠?'] },
    lunch: { name:"椋熷爞楦¤吙鏉傜伯瀹氶", kcal:590, items:["鏉傜伯楗?鍗婁唤绫抽キ 120g","鍘荤毊楦¤吙鎴栭浮鑳?150g","娓呯倰缁垮彾鑿?250g锛堝皯娌癸級","鐣寗铔嬭姳姹?1纰?',"閰辨眮鍙︽斁锛屽皯鍠濇堡搴?'] },
    dinner: { name:"娓呰捀楸艰眴鑵愭櫄椁?', kcal:450, items:["娓呰捀楸?150g锛堝皯閰辨补锛?',"瀚╄眴鑵?150g","钂滆搲濞冨▋鑿?鑿犺彍 250g","绱柉 80g 鎴栫帀绫冲崐鏍?',"鏅氶寤鸿 17:00-19:00 瀹屾垚"] },
    snack: { name:"鏃犵硸閰稿ザ/铔嬬櫧妫掍簩閫変竴", kcal:160, tip:"10:30 鎴?16:00 鍔犻锛岄伩鍏嶅ザ鑼跺拰鐢滈" },
  },
  { // 鍛ㄤ簩
    label: "鍛ㄤ簩 路 鍔涢噺璁粌鏃?',
    breakfast: { name:"璁粌鍓嶄腑寮忔棭椁?', kcal:470, items:["鍏ㄩ害棣掑ご 1涓垨鍏ㄩ害鍚愬徃 2鐗?',"楦¤泲 2涓?',"鏃犵硸璞嗘祮 300ml","棣欒晧鍗婃牴","璁粌鍓?1-2 灏忔椂鍚冨畬"] },
    lunch: { name:"鐦︾墰鑲夊弻鑿滃崍椁?', kcal:620, items:["鏉傜伯楗?100g","鐦︾墰鑲?120g","鍑夋媽榛勭摐 + 鐢熻彍 2浠?',"璞嗚厫姹?绱彍姹?1纰?',"灏戞补灏戦叡"] },
    dinner: { name:"璁粌鍚庢仮澶嶆櫄椁?', kcal:450, items:["铏句粊/楦¤兏 140g","钂哥孩钖?100g","娓呯倰鑿犺彍鎴栬タ鍏拌姳 250g","鐣寗璞嗚厫姹?',"璁粌鍚?1-2 灏忔椂鍐呰繘椋?'] },
    snack: { name:"鐗涘ザ/涔虫竻铔嬬櫧", kcal:150, tip:"璁粌鍚庤ˉ鍏呰泲鐧借川鍗冲彲锛屼笉蹇呴澶栧彔鍔犲浠介浂椋? },
  },
  { // 鍛ㄤ笁
    label: "鍛ㄤ笁 路 HIIT 鐕冭剛鏃?',
    breakfast: { name:"杞婚噺鎺х硸鏃╅", kcal:380, items:["鐕曢害绮?50g","姘寸叜铔?1涓?',"浣庤剛鐗涘ザ 200ml","鑽夎帗/鑻规灉 1浠?'] },
    lunch: { name:"楹昏荆鐑竻姹ょ増", kcal:540, items:["娓呮堡搴?+ 缁垮彾鑿?鑿岃弴/娴峰甫","璞嗚厫 150g + 铏?楦¤倝 120g","绮夐潰鍑忓崐鎴栦笉鍔?',"灏戣樃鏂欙紝閬垮厤楹婚叡鍜屽绮?'] },
    dinner: { name:"娓呮贰鏀跺彛鏅氶", kcal:430, items:["娓呯倰铏句粊 100g","鏉傜伯楗?80g","钂歌タ钁姦+棣欒弴","鍐摐姹ゆ垨鐣寗姹?'] },
    snack: { name:"浠ｉ濂舵様锛圚IIT 鍓嶅彲閫夛級", kcal:200, tip:"鍙湁绌鸿吂涓旂‘瀹炶缁冩椂鍐嶈ˉ锛屼笉蹇呮瘡娆￠兘鍠? },
  },
  { // 鍛ㄥ洓
    label: "鍛ㄥ洓 路 鏈夋哀鎭㈠鏃?',
    breakfast: { name:"鐕曢害鐗涘ザ鏃╅", kcal:430, items:["鐕曢害 40g","浣庤剛鐗涘ザ 250ml","楦¤泲 2涓?',"灏忕暘鑼?1浠?',"榛戝挅鍟?娓呰尪鍙€?'] },
    lunch: { name:"涓夋枃楸兼垨槌曢奔濂楅", kcal:600, items:["娓呰捀涓夋枃楸?槌曢奔 130g","鏉傜伯楗?100g","瑗垮叞鑺?+ 鑳¤悵鍗?250g","娓呮堡 1纰?'] },
    dinner: { name:"璞嗚厫铏句粊杞婚", kcal:420, items:["瀚╄眴鑵?200g","鐧界伡铏句粊 80g","钂滆搲鑿犺彍 200g","钀濆崪鎴栧啲鐡滄竻姹?'] },
    snack: { name:"鏃犵硸閰稿ザ + 鍧氭灉", kcal:180, tip:"涓嬪崍 3:30 宸﹀彸锛屽潥鏋滄帶鍒跺湪 10g 宸﹀彸" },
  },
  { // 鍛ㄤ簲
    label: "鍛ㄤ簲 路 绗簩娆″姏閲忔棩",
    breakfast: { name:"楂樿泲鐧藉嵎楗兼棭椁?', kcal:460, items:["楦¤泲鍗?2涓泲 + 鍏ㄩ害楗?1寮?',"鏃犵硸璞嗘祮 250ml","榛勭摐鏉?鐢熻彍","浣庤剛濂堕叒灏戦噺"] },
    lunch: { name:"楦¤吙绫抽キ鍙岃彍椁?', kcal:590, items:["鍘荤毊楦¤吙鑲?130g","绯欑背楗?100g","鍑夋媽鏈ㄨ€?+ 闈掕彍","绱彍铔嬭姳姹?'] },
    dinner: { name:"楸肩被娓呮贰鏅氶", kcal:450, items:["娓呰捀楸?150g","鐜夌背 100g","鐐掕タ鍏拌姳+铇戣弴","璞嗚厫姹?'] },
    snack: { name:"铔嬬櫧妫?鐗涘ザ浜岄€変竴", kcal:180, tip:"璁粌鍓嶅悗鎸夐ゥ楗跨▼搴﹁ˉ锛屼笉瑕佸洜涓衡€滃仴搴封€濆氨澶氬悆" },
  },
  { // 鍛ㄥ叚 寮规€ф棩
    label: "鍛ㄥ叚 路 寮规€ц皟鏁存棩锛?200 kcal锛?',
    breakfast: { name:"鍛ㄦ湯瀹跺父鏃╅", kcal:520, items:["鍏ㄩ害闈㈠寘/棣掑ご 2浠?',"楦¤泲 2涓?',"鐗涘ザ 250ml","姘存灉 1浠?',"鍧氭灉灏戦噺"] },
    lunch: { name:"鑱氶/澶栧崠搴斿鏂规", kcal:700, items:["鍏堢偣楸艰櫨銆侀浮鑲夈€佽眴鑵愬拰闈掕彍","涓婚鍗婁唤鍗冲彲锛屼笉鎶㈢涓€鍙?',"鐏攨浼樺厛娓呮堡銆佺槮鑲夈€佽眴鍒跺搧","閬垮厤娌圭偢鐢滃彛鍜岄厭绮惧彔鍔?',"鍚冨埌涓冨叓鍒嗛ケ灏卞仠"] },
    dinner: { name:"杞昏ˉ鏅氶", kcal:380, items:["鑻ュ崍椁愯秴鏍囷紝鏅氶鍥炲埌璞嗚厫+钄彍+姹?',"鍙互鐢ㄤ唬椁愭浛鎹㈠叾涓竴椁?',"娓╂按 500ml锛屽皯鍠濆惈绯栭ギ鏂?'] },
    snack: { name:"姘存灉 200g锛堜綆绯栦紭鍏堬級", kcal:100, tip:"鑽夎帗銆佽摑鑾撱€佽嫻鏋滀紭鍏堬紝姒磋幉銆佽崝鏋濄€佸ザ鑼剁被灏戠" },
  },
  { // 鍛ㄦ棩
    label: "鍛ㄦ棩 路 浼戞暣鎭㈠鏃?',
    breakfast: { name:"娓╁拰鎭㈠鏃╅", kcal:400, items:["鐕曢害绮?60g","浣庤剛鐗涘ザ 200ml","楦¤泲 1涓?',"鑻规灉/姗欏瓙 1浠?'] },
    lunch: { name:"瀹跺父鍧囪　鍗堥", kcal:560, items:["鏉傜伯楗?100g","娓呯倰璞嗚+鐦﹁倝鐗?80g","鍑夋媽榛勭摐","铔嬭姳姹?'] },
    dinner: { name:"杞婚噺鎭㈠鏅氶", kcal:400, items:["钄彍璞嗚厫姹わ紙澶ч噺锛?',"鑽為害闈?60g","钂搁浮铔嬬竟 1涓?',"娓呯倰缁垮彾鑿?'] },
    snack: { name:"浠ｉ濂舵様锛堝彲閫夛級", kcal:200, tip:"浼戞伅鏃ヤ笉鏄繀椤讳唬椁愶紝浼樺厛淇濊瘉鍏ㄥぉ涓嶈繃閲忓嵆鍙? },
  },
];

function switchDay(idx, btn) {
  document.querySelectorAll('.day-tab').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  const d = mealPlans[idx];
  document.getElementById('mealPlanContainer').innerHTML = `
    <div style="font-size:14px;font-weight:600;color:var(--text);margin-bottom:14px;">${d.label}</div>
    <div class="meal-plan-grid">
      ${renderMeal('馃寘 鏃╅', d.breakfast, '#3B82F6')}
      ${renderMeal('鈽€锔?鍗堥', d.lunch, '#6366F1')}
      ${renderMeal('馃寵 鏅氶', d.dinner, '#0EA5E9')}
    </div>
    <div style="padding:12px 16px;background:linear-gradient(135deg,var(--blue-xlight),#EEF2FF);border-radius:var(--radius);display:flex;align-items:center;gap:12px;">
      <div style="font-size:20px;">馃尶</div>
      <div>
        <div style="font-size:13px;font-weight:500;color:var(--text);">鍔犻寤鸿 路 ${d.snack.name} <span style="color:var(--blue);">${d.snack.kcal} kcal</span></div>
        <div style="font-size:12px;color:var(--text2);margin-top:2px;">${d.snack.tip}</div>
      </div>
    </div>
  `;
}
function renderMeal(label, meal, color) {
  return `<div style="padding:14px;border:1px solid var(--border);border-radius:var(--radius);background:var(--surface);">
    <div style="font-size:11px;font-weight:600;color:${color};text-transform:uppercase;letter-spacing:0.06em;margin-bottom:6px;">${label}</div>
    <div style="font-size:15px;font-weight:500;color:var(--text);margin-bottom:3px;">${meal.name}</div>
    <div style="font-size:12px;color:${color};font-weight:600;margin-bottom:10px;">${meal.kcal} kcal</div>
    <div style="font-size:12px;color:var(--text2);line-height:2;">${meal.items.map(i=>`鈥?${i}`).join('<br>')}</div>
  </div>`;
}
// init deferred to DOMContentLoaded

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function markdownInline(text) {
  return escapeHtml(text || '')
    .replace(/\*\*(.+?')\*\*/g, '<strong>$1</strong>')
    .replace(/`(.+?')`/g, '<code>$1</code>');
}

function renderAiReportText(text) {
  return escapeHtml(text || '').replace(/\n/g, '<br>');
}

function getCurrentReportCacheSignature(baseReportContext = '', userContext = '') {
  return JSON.stringify({
    name: state.name,
    height: state.height,
    goalWeight: state.goalWeight,
    weightLog: weightLog.map(item => [item.date, item.w]),
    todayNutrition: getTodayNutritionTotals(),
    baseReportContext,
    userContext
  });
}

function loadCachedAiReport(signature) {
  try {
    const raw = localStorage.getItem(REPORT_CACHE_KEY);
    if (!raw) return null;
    const cache = JSON.parse(raw);
    if (!cache || cache.signature !== signature || !cache.savedAt) return null;
    if ((Date.now() - cache.savedAt) > REPORT_CACHE_TTL_MS) return null;
    if (!cache.reportText) return null;
    return cache;
  } catch {
    return null;
  }
}

function saveCachedAiReport(signature, reportText, fallbackUsed = false) {
  const payload = {
    signature,
    reportText,
    fallbackUsed,
    savedAt: Date.now()
  };
  localStorage.setItem(REPORT_CACHE_KEY, JSON.stringify(payload));
}

function clearCachedAiReport() {
  localStorage.removeItem(REPORT_CACHE_KEY);
}

function getCachedAiReportRemainingMs(signature) {
  const cache = loadCachedAiReport(signature);
  if (!cache) return 0;
  return Math.max(0, REPORT_CACHE_TTL_MS - (Date.now() - cache.savedAt));
}

function formatCacheRemaining(ms) {
  return Math.max(1, Math.ceil(ms / 1000)) + '绉?';
}

function scheduleReportCacheRefresh(signature) {
  clearTimeout(reportCacheTimer);
  const remaining = getCachedAiReportRemainingMs(signature);
  if (!remaining) return;
  reportCacheTimer = setTimeout(() => {
    updateReportButtons('initial');
    const statusEl = document.getElementById('reportGenStatus');
    if (statusEl) statusEl.textContent = '涓撳睘鎶ュ憡缂撳瓨宸茶繃鏈燂紝鍙噸鏂扮敓鎴?';
  }, remaining + 200);
}

function setReportSource(mode, fallbackUsed = false) {
  const monthEl = document.getElementById('reportMonth');
  const statusEl = document.getElementById('reportGenStatus');
  if (monthEl) {
    const month = new Date().getMonth() + 1;
    monthEl.textContent = mode === 'llm'
      ? `${month}鏈堜笓灞炴姤鍛?{fallbackUsed ? ' 路 鏈湴鐗?' : ''}`
      : `${month}鏈堟櫘閫氭姤鍛奰;
  }
  if (statusEl) {
    statusEl.textContent = mode === 'llm'
      ? (fallbackUsed ? '娣卞害鏈嶅姟鏆備笉鍙敤锛屽綋鍓嶅睍绀烘湰鍦颁笓灞炴姤鍛?' : '褰撳墠灞曠ず涓撳睘澧炲己鎶ュ憡')
      : '褰撳墠灞曠ず鏅€氳鍒欑増鎶ュ憡';
  }
}

function updateReportButtons(mode = 'initial', fallbackUsed = false) {
  const primaryBtn = document.getElementById('genAiBtn');
  const secondaryBtn = document.getElementById('genLocalBtn');
  if (!primaryBtn || !secondaryBtn) return;

  const statusEl = document.getElementById('reportGenStatus');
  const readiness = getReportReadiness();
  if (!readiness.ok && mode === 'initial') {
    primaryBtn.textContent = '璁板綍婊?7 澶╁悗鐢熸垚';
    primaryBtn.onclick = () => showReportNotReadyMessage(readiness);
    secondaryBtn.textContent = '璁板綍婊?7 澶╁悗鐢熸垚';
    secondaryBtn.onclick = () => showReportNotReadyMessage(readiness);
    if (statusEl) {
      statusEl.textContent = `鍋ュ悍鎶ュ憡闇€瑕佽嚦灏?7 澶╂暟鎹紱褰撳墠绾?${readiness.days || 0} 澶╋紝杩樺樊 ${readiness.missingDays || 7} 澶ー;
    }
    return;
  }

  const signature = getCurrentReportCacheSignature(buildBaseReportContext(), buildUserContext());
  const hasValidCache = !!loadCachedAiReport(signature);
  scheduleReportCacheRefresh(signature);

  if (mode === 'llm_ready') {
    primaryBtn.textContent = '鏌ョ湅浣犵殑涓撳睘鎶ュ憡';
    primaryBtn.onclick = () => viewCurrentReport();
    secondaryBtn.textContent = '鐢熸垚鏅€氭姤鍛?';
    secondaryBtn.onclick = () => generateReport('local');
    return;
  }

  if (mode === 'llm_fallback') {
    primaryBtn.textContent = '鏌ョ湅浣犵殑涓撳睘鎶ュ憡';
    primaryBtn.onclick = () => viewCurrentReport();
    secondaryBtn.textContent = '鐢熸垚鏅€氭姤鍛?';
    secondaryBtn.onclick = () => generateReport('local');
    return;
  }

  if (mode === 'local_ready') {
    primaryBtn.textContent = hasValidCache ? '鏌ョ湅浣犵殑涓撳睘鎶ュ憡' : '鐢熸垚涓撳睘鎶ュ憡';
    primaryBtn.onclick = () => generateReport('llm');
    secondaryBtn.textContent = '鏌ョ湅鏅€氭姤鍛?';
    secondaryBtn.onclick = () => viewCurrentReport();
    return;
  }

  primaryBtn.textContent = hasValidCache ? '鏌ョ湅浣犵殑涓撳睘鎶ュ憡' : '鐢熸垚涓撳睘鎶ュ憡';
  primaryBtn.onclick = () => generateReport('llm');
  secondaryBtn.textContent = '鐢熸垚鏅€氭姤鍛?';
  secondaryBtn.onclick = () => generateReport('local');
}

function viewCurrentReport() {
  showPage('report');
  const content = document.getElementById('reportContent');
  if (content && content.style.display !== 'none') {
    content.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}

function setAiReportState(visible, html = '') {
  const card = document.getElementById('aiReportCard');
  const textEl = document.getElementById('aiReportText');
  if (!card || !textEl) return;
  textEl.innerHTML = html;
  card.style.display = visible ? 'block' : 'none';
}

function buildLocalDeepReportText(errorMessage = '') {
  const startW = getStartWeight();
  const curW = getCurrentWeight();
  const goalW = state.goalWeight;
  const lost = +(startW - curW).toFixed(1);
  const remaining = Math.max(0, +(curW - goalW).toFixed(1));
  const bmi = +(curW / ((state.height / 100) ** 2)).toFixed(1);
  const targets = getNutritionTargets(parseInt((document.getElementById('intake_val')?.textContent || '1600').replace(/[^\d]/g, ''), 10) || 1600);
  const todayTotals = getTodayNutritionTotals();
  const proteinGap = Math.max(0, Math.round((targets.protein - todayTotals.protein) * 10) / 10);
  const waterPct = targets.water ? Math.round(todayTotals.water / targets.water * 100) : 0;
  const demoMode = localStorage.getItem('slimtrack.demo.loaded');
  const isDemo = demoMode === 'true' || demoMode === 'demo1' || demoMode === 'demo2';
  const isDemo2 = demoMode === 'demo2';
  const productPrefs = (state.productPreferences || []).slice(0, 4);
  const productLine = productPrefs.length
    ? productPrefs.map((name, index) => `${index + 1}. ${name}锛氫紭鍏堟寜鐢ㄦ埛宸查€夋嫨鐨勫亸濂藉仛鍦烘櫙閫傞厤锛屼笉鍋氬揩閫熷噺閲嶆壙璇猴紱閫傚悎鐢ㄦ潵琛ヨ冻铔嬬櫧銆佹浛浠ｄ复鏃跺鍗栨垨鎻愰珮璁板綍渚垮埄鎬с€俙).join('\n')
    : '1. 楂樿泲鐧芥椁愯ˉ鍏咃細浼樺厛閫夋嫨楦¤兏鑲夈€侀奔铏俱€侀浮铔嬨€佽眴鑵愩€佹棤绯栭吀濂躲€俓n2. 浠ｉ/濂舵様锛氬彧寤鸿鍦ㄦ棭椁愭垨鍔犵彮鏅氶缂哄彛鏄庢樉鏃舵浛鎹紝涓嶅缓璁繛缁椁愪緷璧栥€俓n3. 璁板綍宸ュ叿锛氱户缁敤楗銆侀ギ姘村拰浣撻噸璁板綍鏍″噯鐪熷疄鎵ц锛岃€屼笉鏄彧鐪嬪崟鏃ヤ綋閲嶃€?';
  const demoLine = isDemo2
    ? '杩欐槸 Demo2 鍋滄粸鍦烘櫙锛氱敤鎴蜂袱涓湀浣撻噸鍑犱箮娌℃湁涓嬮檷锛岄噸鐐瑰睍绀哄钩鍙版湡璇嗗埆銆佹墽琛屾紡娲炲畾浣嶅拰娓╁拰閲嶅惎鏂规銆?'
    : isDemo
    ? '杩欐槸 Demo 鐢ㄦ埛浠?96.8kg 閫愭闄嶅埌褰撳墠浣撻噸鐨勯樁娈垫€у鐩橈紝閲嶇偣灞曠ず闀挎湡瓒嬪娍銆佷範鎯墽琛屽拰涓嬩竴闃舵濉戝舰銆?'
    : '杩欐槸鍩轰簬褰撳墠鏈湴鏁版嵁鐢熸垚鐨勬繁搴﹁В璇伙紝閫傚悎鍦ㄦ湇鍔′笉鍙敤鏃剁户缁煡鐪嬫牳蹇冪粨璁恒€?';
  const stateTone = isDemo2
    ? '褰撳墠鏇村儚鎵ц鍋滄粸鑰岄潪鐢熺悊骞冲彴锛屼笅涓€闃舵閲嶇偣鏄壘鍑洪珮鐑噺楗枡銆佸懆鏈鍗栥€佽泲鐧戒笉瓒冲拰杩愬姩棰戠巼涓嶈冻杩欎簺鍙敼鍙橀噺銆?'
    : '鏁翠綋鏂瑰悜绉瀬锛屼笅涓€闃舵鏇撮€傚悎鎶婂叧娉ㄧ偣鏀惧埌浣撹剛銆佽叞鍥淬€佷綋鑳藉拰鍔涢噺琛ㄧ幇銆?';

  return [
    '# 涓撳睘鍋ュ悍鎶ュ憡',
    '## 褰撳墠鐘舵€佹€荤粨',
    `${demoLine} 褰撳墠浣撻噸 **${curW.toFixed(1)}kg**锛孊MI **${bmi}**锛岀疮璁′笅闄?**${lost}kg**锛岃窛绂荤洰鏍囪繕宸?**${remaining.toFixed(1)}kg**銆?{stateTone}`,
    '## 浣撻噸瓒嬪娍鍒ゆ柇',
    lost > 0
      ? `- 杩囧幓璁板綍鏄剧ず浣撻噸鏁翠綋鍛堜笅闄嶈秼鍔裤€俓n- 鍗曟棩涓婂崌 1-2kg 澶氭暟涓庣洂鍒嗐€佺⒊姘淬€佺潯鐪犲拰姘村垎鏈夊叧锛屼笉寤鸿鍥犱负涓€澶╂尝鍔ㄥ氨澶у箙鑺傞銆俓n- 鏇村簲鍏虫敞 7 鏃ュ潎鍊硷紝鑰屼笉鏄崟鐐规暟瀛椼€俙
      : `- 鐩墠涓嬮檷瓒嬪娍杩樹笉鏄庢樉銆俓n- 寤鸿鍏堟妸绉伴噸銆侀ギ椋熷拰杩愬姩璁板綍杩炵画鍋氭弧 7 澶╋紝鍐嶅垽鏂湡瀹炲彉鍖栥€俙,
    '## 楗涓庨ギ姘?',
    `- 浠婃棩宸茶褰?**${todayTotals.kcal.toLocaleString()} kcal**銆俓n- 铔嬬櫧璐?**${todayTotals.protein}g / ${targets.protein}g**銆俓n- 楗按 **${todayTotals.water}ml / ${targets.water}ml**锛?{waterPct}%锛夈€俓n- ${proteinGap > 0 ? `杩樺樊绾?**${proteinGap}g** 铔嬬櫧璐紝鍙敤楦¤泲銆侀奔铏俱€佽眴鑵愩€佺墰濂舵垨鍗抽楦¤兏鑲夎ˉ瓒炽€俙 : '铔嬬櫧璐ㄥ畬鎴愬害涓嶉敊锛屾櫄椁愭敞鎰忓皯娌瑰皯鐩愬嵆鍙€?'}`,
    '## 杩愬姩涓庢仮澶?',
    '- 寤鸿淇濇寔姣忓懆 150-300 鍒嗛挓涓瓑寮哄害娲诲姩锛屽苟瀹夋帓 2-3 娆℃姉闃昏缁冦€俓n- 澶т綋閲嶆垨鑶濊笣涓嶉€傛椂锛屼紭鍏堝揩璧般€侀獞琛屻€佹き鍦嗘満銆佹父娉冲拰寮瑰姏甯﹁缁冦€俓n- 浣庡啿鍑绘瘮纭拺璺戣烦鏇村彲鎸佺画銆?',
    '## 浜у搧涓庡伐鍏峰缓璁?',
    productLine,
    '## 涓嬮樁娈?3 涓姩浣?',
    '1. 宸ヤ綔鏃ュ崍椁愬浐瀹氭垚鈥滃崐浠戒富椋?+ 涓€鎺屽績铔嬬櫧 + 鍙屼唤钄彍鈥濄€俓n2. 姣忓懆涓ゆ鍔涢噺璁粌锛岃褰曟繁韫层€佹帹銆佹媺鍜屾牳蹇冨姩浣滃畬鎴愬害銆俓n3. 姣忓ぉ鍚屼竴鏃堕棿绉伴噸锛岀湅 7 鏃ュ潎鍊硷紝涓嶇敤琚崟鏃ユ尝鍔ㄥ甫鑺傚銆?',
    '## 椋庨櫓鎻愰啋',
    errorMessage ? `> 鏈涓撳睘鎶ュ憡浣跨敤鏈湴瑙勫垯澧炲己锛屽師鍥狅細${errorMessage}` : '> 褰撳墠鎶ュ憡鍩轰簬鏈湴璁板綍鐢熸垚锛屽鍑虹幇蹇€熸定閲嶃€佹诞鑲裤€佹皵鐭€佽兏闂风瓑鎯呭喌锛屽厛澶嶆牳璁板綍骞跺強鏃跺挩璇㈠尰鐢熴€?'
  ].filter(Boolean).join('\n');
}

function getPlainTextById(id) {
  const el = document.getElementById(id);
  return el ? el.textContent.replace(/\s+/g, ' ').trim() : '';
}

function buildBaseReportContext() {
  const productCards = Array.from(document.querySelectorAll('.report-products-grid > div')).map(card => {
    const title = card.querySelector('div div')?.textContent?.trim() || '';
    const desc = Array.from(card.querySelectorAll('div div'))[1]?.textContent?.trim() || '';
    return title ? `${title}${desc ? '锛? + desc : ''}` : '';
  }).filter(Boolean);

  return `銆愭櫘閫氭姤鍛婂熀搴曪紝璇蜂繚鎸佸悓绛変俊鎭瘑搴﹀苟浼樺寲琛ㄨ揪锛屼笉瑕侀仐婕忓叧閿簨瀹炪€?鎶ュ憡鏍囬锛?{getPlainTextById('reportName')}
缁煎悎璇勫垎锛?{getPlainTextById('scoreNum')}锛涜瘎鍒嗙粨璁猴細${getPlainTextById('scoreTitle')}锛涜鏄庯細${getPlainTextById('scoreText')}
鏈湀鍑忛噸锛?{getPlainTextById('rpt_lost')}锛?{getPlainTextById('rpt_lost_sub')}锛?褰撳墠 BMI锛?{getPlainTextById('rpt_bmi')}锛?{getPlainTextById('rpt_bmi_sub')}锛?璁板綍娆℃暟锛?{getPlainTextById('rpt_days')}
棰勮杩橀渶锛?{getPlainTextById('rpt_weeks')}锛?{getPlainTextById('rpt_weeks_sub')}锛?鐩爣杩涘害锛氳捣濮?${getPlainTextById('rpt_start_w')}kg锛涘綋鍓?${getPlainTextById('rpt_cur_w')}kg锛涚洰鏍?${getPlainTextById('rpt_goal_w')}kg锛涘凡瀹屾垚 ${getPlainTextById('rpt_pct')}锛涜繕宸?${getPlainTextById('rpt_remaining')}kg
浣撻噸瓒嬪娍鏅€氳В璇伙細${getPlainTextById('insightWeight')}
钀ュ吇楗鏅€氳В璇伙細${getPlainTextById('insightNutrition')}
涓嬫湀琛屽姩寤鸿锛氬畧浣忚泲鐧借川搴曠嚎锛涗粠鍑忛噸杞悜濉戝舰锛涚ǔ瀹氱О閲嶅拰姘村垎
浜у搧鎺ㄨ崘锛?{productCards.join('锛?') || '鏆傛棤'}

銆愬寮鸿姹傘€?1. 鍩轰簬涓婇潰鐨勬櫘閫氭姤鍛婂熀搴曟墿鍐欏拰娑﹁壊锛屼俊鎭瘑搴﹁楂樹簬鏅€氱増锛屼笉瑕佸彧鍐欐鎷€?2. 鍙悎骞堕噸澶嶈〃杈撅紝浣嗗繀椤昏鐩栬瘎鍒嗐€佷綋閲嶈秼鍔裤€丅MI銆佽褰曟鏁般€佺洰鏍囪繘搴︺€佽惀鍏婚ギ姘淬€佽鍔ㄥ缓璁拰浜у搧寤鸿銆?3. 杈撳嚭涓?Markdown 浜岀骇鏍囬鍒嗗尯锛屽墠绔細鎶婂唴瀹瑰～鍥炴櫘閫氭姤鍛婂悓娆炬澘寮忥紝浣滀负鏇村崕涓姐€佹洿鍏呭疄鐨勫寮虹増銆俙;
}

function normalizeMarkdownLine(line) {
  return String(line || '')
    .replace(/^#{1,6}\s*/, '')
    .replace(/^[-*鈥\s+/, '')
    .replace(/^\d+[.)銆乚\s+/, '')
    .replace(/^>\s*/, '')
    .replace(/\|/g, ' 路 ')
    .replace(/\*\*(.+?')\*\*/g, '$1')
    .replace(/`(.+?')`/g, '$1')
    .trim();
}

function isUsefulReportLine(line) {
  const cleaned = String(line || '').trim();
  if (!cleaned) return false;
  if (/^[-|:\s]+$/.test(cleaned)) return false;
  if (/^\|?\s*-{2,}/.test(cleaned)) return false;
  if (/^#{1,6}\s*$/.test(cleaned)) return false;
  return true;
}

function parseMarkdownSections(text) {
  const rawLines = String(text || '').split(/\r?\n/);
  const sections = [];
  let current = null;

  for (const lineRaw of rawLines) {
    const line = lineRaw.trim();
    if (!line) continue;
    const headingMatch = line.match(/^(#{1,3})\s+(.+)$/);
    if (headingMatch) {
      if (current) sections.push(current);
      const level = headingMatch[1].length;
      if (level === 1) {
        current = null;
        continue;
      }
      current = { title: headingMatch[2].trim(), items: [] };
      continue;
    }
    if (!current) current = { title: '鎶ュ憡鎽樿', items: [] };
    current.items.push(line);
  }

  if (current) sections.push(current);
  return sections;
}

function findReportSection(sections, patterns) {
  return sections.find(section => patterns.some(pattern => pattern.test(section.title))) || null;
}

function getSectionLines(section) {
  return (section?.items || [])
    .filter(isUsefulReportLine)
    .map(normalizeMarkdownLine)
    .filter(Boolean)
    .filter(line => !/^[-路\s]+$/.test(line));
}

function buildReportInsightBlock({ icon, iconBg, background, title, lines, limit = 3 }) {
  if (!lines || !lines.length) return '';
  const displayLines = lines
    .filter(Boolean)
    .slice(0, limit)
    .map(line => line.length > 86 ? `${line.slice(0, 84)}鈥 : line);
  return `
    <div class="report-insight" style="background:${background};">
      <div class="insight-icon" style="background:${iconBg};">${icon}</div>
      <div class="insight-body">
        <div class="insight-title">${escapeHtml(title)}</div>
        <div class="insight-text">${displayLines.map(line => markdownInline(line)).join('<br>')}</div>
      </div>
    </div>
  `;
}

function buildReportInsightRow(blocks) {
  const html = blocks.filter(Boolean).join('');
  return html ? `<div class="report-insight-row">${html}</div>` : '';
}

function buildReportInsightStack(blocks) {
  return blocks
    .filter(Boolean)
    .join('');
}

function getWeightChangeSince(days) {
  if (weightLog.length < 2) return null;
  const latest = weightLog[weightLog.length - 1];
  const latestDate = new Date(latest.date);
  const baseline = [...weightLog].reverse().find(entry => {
    const diffDays = (latestDate - new Date(entry.date)) / 86400000;
    return diffDays >= days;
  }) || weightLog[0];
  const spanDays = Math.max(1, (latestDate - new Date(baseline.date)) / 86400000);
  return {
    kg: +(baseline.w - latest.w).toFixed(1),
    spanDays,
    weeklyKg: +(((baseline.w - latest.w) / spanDays) * 7).toFixed(2)
  };
}

function calculateHealthScore({ lost, pct, bmi, todayTotals, targets }) {
  const totalChange = getWeightChangeSince(56);
  const recentChange = getWeightChangeSince(28);
  const weeklyTarget = getWeeklyLossTarget();
  let score = 48;

  score += Math.min(18, Math.max(-8, pct * 0.18));

  const recentWeekly = recentChange?.weeklyKg ?? 0;
  if (recentWeekly >= weeklyTarget * 0.7 && recentWeekly <= 1.1) score += 18;
  else if (recentWeekly >= weeklyTarget * 0.35) score += 10;
  else if (recentWeekly > 0.05) score += 4;
  else if (recentWeekly >= -0.05) score -= 6;
  else score -= 12;

  const totalWeekly = totalChange?.weeklyKg ?? 0;
  if (totalWeekly >= weeklyTarget * 0.5) score += 10;
  else if (totalWeekly > 0.05) score += 4;
  else score -= 8;

  const reboundCount = weightLog.reduce((count, entry, index) => {
    if (index === 0) return count;
    return count + (entry.w > weightLog[index - 1].w ? 1 : 0);
  }, 0);
  const reboundRatio = weightLog.length > 1 ? reboundCount / (weightLog.length - 1) : 0;
  if (reboundRatio > 0.45) score -= 8;
  else if (reboundRatio > 0.3) score -= 4;
  else score += 4;

  if (bmi < 18.5) score -= 10;
  else if (bmi < 24) score += 8;
  else if (bmi < 28) score += 3;
  else score -= 4;

  const proteinPct = targets.protein ? todayTotals.protein / targets.protein : 0;
  const waterPct = targets.water ? todayTotals.water / targets.water : 0;
  if (proteinPct >= 0.9) score += 6;
  else if (proteinPct >= 0.7) score += 2;
  else score -= 4;
  if (waterPct >= 0.9) score += 4;
  else if (waterPct >= 0.65) score += 1;
  else score -= 4;

  if (lost <= 1 && weightLog.length >= 8) score = Math.min(score, 66);
  if (recentWeekly <= 0.08 && weightLog.length >= 8) score = Math.min(score, 64);
  if (lost < 0) score = Math.min(score, 55);

  return Math.round(Math.max(35, Math.min(97, score)));
}

function getScoreCopy(score, { lost, pct, bmi, bmiLabel }) {
  if (score >= 85) {
    return ['琛ㄧ幇浼樼锛屾寔缁繚鎸侊紒', `浣犲凡绱鍑忛噸 ${lost}kg锛孊MI 闄嶈嚦 ${bmi}锛?{bmiLabel}锛夛紝鍑忛噸杩涘害杈惧埌鎬荤洰鏍囩殑 ${pct}%锛岃繎鏈熻秼鍔垮拰鎵ц璐ㄩ噺閮戒笉閿欙紝缁х画淇濇寔褰撳墠鑺傚銆俙];
  }
  if (score >= 70) {
    return ['鐘舵€佽壇濂斤紝浠嶆湁浼樺寲绌洪棿', `绱鍑忛噸 ${lost}kg锛孊MI ${bmi}锛?{bmiLabel}锛夛紝杩涘害杈?${pct}%銆傛暣浣撴柟鍚戝彲琛岋紝浣嗕粛寤鸿缁х画绋冲畾楗璁板綍銆佽繍鍔ㄩ鐜囧拰楗按鎵ц銆俙];
  }
  if (score >= 55) {
    return ['杩涘睍鍋忔參锛岄渶瑕佽皟鏁寸瓥鐣?', `鐩墠绱鍑忛噸 ${lost}kg锛岃繘搴?${pct}%銆傝繎鏈熻秼鍔夸笉澶熺悊鎯筹紝寤鸿浼樺厛鎺掓煡澶栧崠娌硅剛銆侀ギ鏂欓浂椋熴€佸懆鏈斁鏉惧拰杩愬姩棰戠巼锛岃€屼笉鏄洿鎺ユ瀬绔妭椋熴€俙];
  }
  return ['鐘舵€侀璀︼紝寤鸿閲嶆柊鍚姩璁″垝', `鐩墠鍑忛噸鏁堟灉杈冨急锛孊MI ${bmi}锛?{bmiLabel}锛夈€傚缓璁厛鎶?7 澶╅ギ椋熴€侀ギ姘淬€佽繍鍔ㄥ拰浣撻噸璁板綍鍋氬畬鏁达紝鍐嶆寜鍙墽琛岀殑灏忕洰鏍囬噸鏂板惎鍔ㄣ€俙];
}

function getDefaultReportActionCards() {
  return [
    {
      icon: '馃',
      background: 'var(--blue-xlight)',
      title: '瀹堜綇铔嬬櫧璐ㄥ簳绾?',
      text: '宸ヤ綔鏃ヤ紭鍏堜繚璇侀浮鑳歌倝銆侀奔銆佽泲銆佽眴鑵愶紝鏅氶娓呮贰浣嗕笉绌鸿吂锛岀淮鎸佸噺鑴傛湡鑲岃倝閲忋€?'
    },
    {
      icon: '馃弮',
      background: 'var(--sky-light)',
      title: '浠庡噺閲嶈浆鍚戝褰?',
      text: '缁х画姣忓懆 3 娆℃湁姘э紝鍔犲叆 2 娆″姏閲忚缁冿紝涓嬩竴闃舵閲嶇偣浠庝綋閲嶄笅闄嶈浆鍚戣叞鍥村拰浣撹兘鏀瑰杽銆?'
    },
    {
      icon: '馃槾',
      background: '#DCFCE7',
      title: '绋冲畾绉伴噸鍜屾按鍒?',
      text: '姣忓ぉ鏃╄捣绌鸿吂绉伴噸锛涘熀纭€楗按 1500鈥?700ml锛岃繍鍔ㄦ垨澶╂皵鐑啀鎻愰珮鍒扮害 2000鈥?400ml锛涘崟鏃?1鈥?kg 娉㈠姩鍏堢湅姘村垎鍜岀洂鍒嗐€?'
    }
  ];
}

function getDefaultReportProductCards() {
  return [
    {
      icon: '馃イ',
      title: 'Optislim VLCD Classic 濂舵様',
      text: '杩涘彛浠ｉ鎰熷己 路 閫傚悎鏃╅/鏅氶鏇挎崲'
    },
    {
      icon: '馃拪',
      title: '钖勮嵎鍋ュ悍 姣忔棩鐕冧唬椁愬ザ鏄?',
      text: '閫傚悎杈硅褰曡竟鎺х儹閲忕殑闀挎湡绠＄悊鐢ㄦ埛'
    },
    {
      icon: '馃崡',
      title: '椴ㄩ奔鑿茬壒 鍗抽楦¤兏鑲?',
      text: '姝ｉ琛ヨ泲鐧芥洿瀹炵敤 路 椋熷爞澶栧崠鍙嬪ソ'
    },
    {
      icon: '馃尶',
      title: 'OPTIFAST VLCD ProteinPlus 濂舵様',
      text: '楂樿泲鐧戒复搴婂畾浣?路 閫傚悎缁撴瀯鍖栨浛椁?'
    }
  ];
}

function renderActionCards(cards) {
  const grid = document.querySelector('.report-actions-grid');
  if (!grid) return;
  grid.innerHTML = cards.map(card => `
    <div style="padding:16px;background:${card.background};border-radius:var(--radius);text-align:center;">
      <div style="font-size:28px;margin-bottom:8px;">${card.icon}</div>
      <div style="font-size:14px;font-weight:500;color:var(--text);margin-bottom:6px;">${escapeHtml(card.title)}</div>
      <div style="font-size:12px;color:var(--text2);line-height:1.7;">${markdownInline(card.text)}</div>
    </div>
  `).join('');
}

function renderProductCards(cards) {
  const grid = document.querySelector('.report-products-grid');
  if (!grid) return;
  grid.innerHTML = cards.map(card => `
    <div style="padding:14px;border:1px solid var(--border);border-radius:var(--radius);display:flex;gap:12px;align-items:flex-start;cursor:pointer;" onclick="showPage('products')">
      <span style="font-size:24px;">${card.icon}</span>
      <div>
        <div style="font-size:13px;font-weight:500;color:var(--text);margin-bottom:3px;">${escapeHtml(card.title)}</div>
        <div style="font-size:12px;color:var(--text3);">${markdownInline(card.text)}</div>
        <div style="font-size:12px;color:var(--blue);margin-top:4px;">鈫?鏌ョ湅浜у搧</div>
      </div>
    </div>
  `).join('');
}

function parseLabeledLine(line, fallbackTitle) {
  const cleaned = normalizeMarkdownLine(line);
  const match = cleaned.match(/^([^锛?']{2,24})[锛?']\s*(.+)$/);
  if (match) {
    return { title: match[1].trim(), text: match[2].trim() };
  }
  return { title: fallbackTitle, text: cleaned };
}

function pickActionIcon(title, text, index) {
  const source = `${title} ${text}`;
  if (/铔嬬櫧|楗|鏃╅|鍗堥|鏅氶|澶栧崠|楗按/.test(source)) return '馃';
  if (/杩愬姩|鍔涢噺|姝ヨ|楠戣|鏈夋哀|璁粌|鎭㈠/.test(source)) return '馃弮';
  if (/鐫＄湢|浣滄伅|绉伴噸|澶嶇洏|璁板綍|姘村垎/.test(source)) return '馃槾';
  return ['馃', '馃弮', '馃槾'][index % 3];
}

function pickProductIcon(title, text, index) {
  const source = `${title} ${text}`;
  if (/楦¤兏|铔嬬櫧|鐗涜倝|閰稿ザ|璞嗚厫/.test(source)) return '馃崡';
  if (/濂舵様|浠ｉ|鍐叉场/.test(source)) return '馃イ';
  if (/缁寸敓绱爘鐭跨墿璐▅琛ュ墏/.test(source)) return '馃拪';
  if (/杞婚|娌欐媺|璋风墿|妞嶇墿/.test(source)) return '馃尶';
  return ['馃イ', '馃拪', '馃崡', '馃尶'][index % 4];
}

function applyEnhancedReportToBase(text) {
  const sections = parseMarkdownSections(text);
  if (!sections.length) return false;

  const summarySection = findReportSection(sections, [/褰撳墠鐘舵€?', /鎬荤粨/, /姒傝/]);
  const weightSection = findReportSection(sections, [/浣撻噸/, /瓒嬪娍/]);
  const dietSection = findReportSection(sections, [/楗/, /楗按/, /钀ュ吇/]);
  const moveSection = findReportSection(sections, [/杩愬姩/, /鎭㈠/]);
  const productSection = findReportSection(sections, [/浜у搧/, /宸ュ叿/, /浠ｉ/]);
  const riskSection = findReportSection(sections, [/椋庨櫓/, /鎻愰啋/, /娉ㄦ剰/]);
  const actionSection = findReportSection(sections, [/鍔ㄤ綔/, /璁″垝/, /寤鸿/]);

  const summaryLines = getSectionLines(summarySection);
  const weightLines = getSectionLines(weightSection);
  const dietLines = getSectionLines(dietSection);
  const moveLines = getSectionLines(moveSection);
  const productLines = getSectionLines(productSection);
  const riskLines = getSectionLines(riskSection);
  const actionLines = getSectionLines(actionSection);

  const scoreTextEl = document.getElementById('scoreText');
  if (scoreTextEl && summaryLines.length) {
    const baseText = scoreTextEl.textContent.trim();
    const summaryText = normalizeMarkdownLine(summaryLines[0] || '');
    scoreTextEl.innerHTML = markdownInline(summaryText || baseText);
  }

  const weightEl = document.getElementById('insightWeight');
  if (weightEl) {
    const extraWeight = buildReportInsightRow([
      buildReportInsightBlock({
        icon: '鉁?',
        iconBg: '#BBF7D0',
        background: '#DCFCE7',
        title: '鏁翠綋鐘舵€?',
        lines: summaryLines.length > 1 ? summaryLines : summaryLines.slice(0, 1)
      }),
      buildReportInsightBlock({
        icon: '馃Л',
        iconBg: 'var(--blue-light)',
        background: 'var(--blue-xlight)',
        title: '涓撳睘瓒嬪娍琛ュ厖',
        lines: weightLines
      }),
      buildReportInsightBlock({
        icon: '鈿狅笍',
        iconBg: '#FDE68A',
        background: '#FEF3C7',
        title: '椋庨櫓鎻愰啋',
        lines: riskLines
      })
    ]);
    if (extraWeight) weightEl.innerHTML += extraWeight;
  }

  const nutritionEl = document.getElementById('insightNutrition');
  if (nutritionEl) {
    const extraNutrition = buildReportInsightRow([
      buildReportInsightBlock({
        icon: '馃',
        iconBg: '#BBF7D0',
        background: '#DCFCE7',
        title: '涓撳睘楗琛ュ厖',
        lines: dietLines
      }),
      buildReportInsightBlock({
        icon: '馃弮',
        iconBg: '#BFDBFE',
        background: 'var(--sky-light)',
        title: '杩愬姩涓庢仮澶?',
        lines: moveLines
      })
    ]);
    if (extraNutrition) nutritionEl.innerHTML += extraNutrition;
  }

  const defaultActionCards = getDefaultReportActionCards();
  const enhancedActionCards = actionLines.slice(0, 3).map((line, index) => {
    const parsed = parseLabeledLine(line, `閲嶇偣鍔ㄤ綔 ${index + 1}`);
    return {
      icon: pickActionIcon(parsed.title, parsed.text, index),
      background: defaultActionCards[index]?.background || 'var(--blue-xlight)',
      title: parsed.title,
      text: parsed.text
    };
  });
  renderActionCards(
    defaultActionCards.map((card, index) => enhancedActionCards[index] || card)
  );

  const defaultProductCards = getDefaultReportProductCards();
  const enhancedProductCards = productLines.slice(0, 4).map((line, index) => {
    const parsed = parseLabeledLine(line, `鎺ㄨ崘鏂规 ${index + 1}`);
    return {
      icon: pickProductIcon(parsed.title, parsed.text, index),
      title: parsed.title,
      text: parsed.text
    };
  });
  renderProductCards(
    defaultProductCards.map((card, index) => enhancedProductCards[index] || card)
  );

  return true;
}

function revealReportContent() {
  const contentEl = document.getElementById('reportContent');
  if (contentEl) contentEl.style.display = 'block';
  requestAnimationFrame(() => {
    if (reportChartInst && typeof reportChartInst.resize === 'function') {
      reportChartInst.resize();
    }
  });
}

function getReportReadiness() {
  const validDates = weightLog
    .map(entry => entry.date)
    .filter(Boolean)
    .sort();
  if (validDates.length < 2) {
    return {
      ok: false,
      days: validDates.length ? 1 : 0,
      missingDays: validDates.length ? 6 : 7,
      reason: '璁板綍澶╂暟涓嶈冻'
    };
  }
  const first = new Date(validDates[0]);
  const last = new Date(validDates[validDates.length - 1]);
  const spanDays = Math.floor((last - first) / 86400000) + 1;
  return {
    ok: spanDays >= 7,
    days: spanDays,
    missingDays: Math.max(0, 7 - spanDays),
    reason: spanDays >= 7 ? '' : '鏁版嵁鍛ㄦ湡涓嶈冻'
  };
}

function showReportNotReadyMessage(readiness) {
  const statusEl = document.getElementById('reportGenStatus');
  const contentEl = document.getElementById('reportContent');
  if (contentEl) contentEl.style.display = 'none';
  const days = readiness.days || 0;
  const missing = readiness.missingDays || 7;
  const msg = `鏆傛椂杩樹笉鑳界敓鎴愬仴搴锋姤鍛婏細褰撳墠鏈夋晥鏁版嵁鍛ㄦ湡绾?${days} 澶╋紝鑷冲皯闇€瑕佽繛缁?7 澶┿€俙;
  if (statusEl) {
    statusEl.innerHTML = `
      <div style="max-width:520px;margin:0 auto;line-height:1.7;color:var(--text2);">
        <strong style="color:var(--text);">鍏堝潥鎸佽褰曟弧 7 澶╋紝鍐嶇敓鎴愭姤鍛娿€?/strong><br>
        褰撳墠鏈夋晥鏁版嵁鍛ㄦ湡绾?<strong>${days}</strong> 澶╋紝杩樺樊 <strong>${missing}</strong> 澶┿€? 澶╁唴鎵嶈兘鐪嬪埌鍩虹瓒嬪娍锛岄伩鍏嶆妸鐩愬垎銆侀ギ姘淬€佺潯鐪犳垨鍗曟绉伴噸璇樊褰撴垚鐪熷疄鍙樺寲銆?        <br>杩欏嚑澶╁彲浠ョ户缁褰曚綋閲嶃€侀ギ椋熴€侀ギ姘村拰杩愬姩锛涙弧 7 澶╁悗鍐嶇敓鎴愶紝鎶ュ憡浼氭洿鍑嗙‘涔熸洿鍍忎竴浠界湡姝ｇ殑鍋ュ悍鎬荤粨銆?      </div>`;
  }
  toast(msg);
}

function renderBaseReport(options = {}) {
  const reveal = options.reveal !== false;
  const now = new Date();
  document.getElementById('reportDate').textContent = now.toLocaleDateString('zh-CN');
  document.getElementById('reportName').textContent = state.name + ' 鐨勫仴搴锋姤鍛?';
  document.getElementById('reportAvatar').textContent = state.name.slice(0,2).toUpperCase();

  const startW = getStartWeight();
  const curW = getCurrentWeight();
  const goalW = state.goalWeight;
  const weeklyLoss = getWeeklyLossTarget();
  const lost = +(startW - curW).toFixed(1);
  const remaining = +(curW - goalW).toFixed(1);
  const totalNeed = Math.max(0.1, startW - goalW);
  const pct = Math.max(0, Math.min(100, Math.round((lost / totalNeed) * 100)));
  const weeksLeft = Math.max(0, Math.ceil(Math.max(0, remaining) / Math.max(0.1, weeklyLoss)));
  const bmi = +(curW / ((state.height/100)**2)).toFixed(1);
  const bmiLabel = bmi < 18.5 ? '鍋忕槮' : bmi < 24 ? '姝ｅ父' : bmi < 28 ? '杞诲害瓒呴噸' : '鑲ヨ儢';
  const tdeeText = document.getElementById('tdee_val')?.textContent || '0 kcal';
  const intakeText = document.getElementById('intake_val')?.textContent || '0 kcal';
  const intake = parseInt(intakeText.replace(/[^\d]/g, ''), 10) || 0;
  const tdee = parseInt(tdeeText.replace(/[^\d]/g, ''), 10) || 0;
  const deficit = Math.max(0, tdee - intake);
  const targets = getNutritionTargets(intake || 1600);
  const todayTotals = getTodayNutritionTotals();
  const score = calculateHealthScore({ lost, pct, bmi, todayTotals, targets });
  const waterPct = targets.water ? Math.round(todayTotals.water / targets.water * 100) : 0;
  const proteinPct = targets.protein ? Math.min(140, Math.round(todayTotals.protein / targets.protein * 100)) : 0;
  const calorieGap = Math.max(0, (intake || 0) - todayTotals.kcal);
  const favoriteFoodText = state.favoriteFoods ? `鍋忓ソ椋熺墿鍙户缁洿缁?${escapeHtml(state.favoriteFoods)} 鍋氫綆娌逛綆绯栫粍鍚堛€俙 : '寤鸿鎶婇浮铔嬨€侀奔铏俱€侀浮鑳歌倝銆佺墰鑲夈€佽眴鑵愩€佹棤绯栭吀濂剁瓑浣滀负楂橀铔嬬櫧鏉ユ簮銆?';
  const dietaryText = state.dietaryPreferences ? `宸茶褰曢ギ椋熷亸濂斤細${escapeHtml(state.dietaryPreferences)}銆俙 : '鏆傛湭濉啓鐗规畩楗闄愬埗锛屽彲鍦ㄨ祫鏂欓噷琛ュ厖蹇屽彛銆佸彛鍛冲拰澶栧崠涔犳儻銆?';
  const productText = state.productPreferences?.length
    ? `浜у搧鍋忓ソ鍙紭鍏堝弬鑰?${escapeHtml(state.productPreferences.slice(0, 4).join('銆?'))}锛屼綔涓烘帶鐑噺鎴栬ˉ铔嬬櫧宸ュ叿銆俙
    : '濡傞渶瑕佷唬椁愭垨杞婚锛屽彲浼樺厛閫夋嫨楂樿泲鐧姐€佷綆娣诲姞绯栥€佹爣绛炬竻妤氱殑浜у搧銆?';

  document.getElementById('rpt_lost').innerHTML = lost + '<span class="unit">kg</span>';
  document.getElementById('rpt_lost_sub').textContent = lost >= 2 ? '浼樼杩涘害 馃帀' : lost > 0 ? '绋虫鍑忛噸涓?' : '闇€瑕佸姞鎶婂姴';
  document.getElementById('rpt_bmi').textContent = bmi;
  document.getElementById('rpt_bmi_sub').textContent = bmiLabel;
  document.getElementById('rpt_days').innerHTML = weightLog.length + '<span class="unit">娆?/span>';
  document.getElementById('rpt_weeks').innerHTML = weeksLeft + '<span class="unit">鍛?/span>';
  document.getElementById('rpt_weeks_sub').textContent = `鎸?{weeklyLoss}kg/鍛ㄩ€熷害`;
  document.getElementById('rpt_start_w').textContent = startW;
  document.getElementById('rpt_cur_w').textContent = curW.toFixed(1);
  document.getElementById('rpt_goal_w').textContent = goalW;
  document.getElementById('rpt_remaining').textContent = Math.max(0, remaining).toFixed(1);
  document.getElementById('scoreNum').textContent = score;

  requestAnimationFrame(() => {
    document.getElementById('rpt_progress_bar').style.width = pct + '%';
    document.getElementById('rpt_pct').textContent = pct + '%';
  });

  const [stitle, stext] = getScoreCopy(score, { lost, pct, bmi, bmiLabel });
  document.getElementById('scoreTitle').textContent = stitle;
  document.getElementById('scoreText').textContent = stext;

  const hasRebound = weightLog.some((r,i,a) => i > 0 && r.w > a[i-1].w);
  document.getElementById('insightWeight').innerHTML = `
    <div class="report-insight-row">
      <div class="report-insight" style="background:var(--blue-xlight);">
        <div class="insight-icon" style="background:var(--blue-light);">馃搲</div>
        <div class="insight-body">
          <div class="insight-title">鍑忛噸瓒嬪娍${lost > 0 ? '鑹ソ' : '闇€鏀瑰杽'}</div>
          <div class="insight-text">鍏辫褰?${weightLog.length} 娆★紝绱鍑忛噸 ${lost}kg锛屽钩鍧囨瘡鍛ㄧ害 ${(lost / Math.max(1, weightLog.length / 2)).toFixed(2)}kg锛?{lost >= weeklyLoss ? '澶勪簬褰撳墠鐩爣鑺傚鍐?' : '閫熷害鍋忔參锛屽缓璁鏌ョ儹閲忚丹瀛楁墽琛屾儏鍐?'}銆?/div>
        </div>
      </div>
      ${hasRebound ? '<div class="report-insight" style="background:#FEF3C7;"><div class="insight-icon" style="background:#FDE68A;">鈿狅笍</div><div class="insight-body"><div class="insight-title">妫€娴嬪埌浣撻噸鍙嶅脊</div><div class="insight-text">璁板綍涓嚭鐜颁綋閲嶅洖鍗囷紝鍙兘涓庡懆鏈ギ椋熸斁鏉炬垨姘村垎娉㈠姩鏈夊叧銆傚缓璁懆鏈繚鎸佽褰曚範鎯紝閬垮厤鏆撮銆?/div></div></div>' : '<div class="report-insight" style="background:#DCFCE7;"><div class="insight-icon" style="background:#BBF7D0;">鉁?/div><div class="insight-body"><div class="insight-title">浣撻噸鏃犳槑鏄惧弽寮?/div><div class="insight-text">璁板綍鏈熼棿浣撻噸绋冲畾涓嬮檷锛屾棤鏄庢樉娉㈠姩锛岃鏄庨ギ椋熷拰杩愬姩璁″垝鎵ц绋冲畾锛岀户缁繚鎸侊紒</div></div></div>'}
    </div>
  `;

  document.getElementById('insightNutrition').innerHTML = `
    <div class="report-insight" style="background:#DCFCE7;">
      <div class="insight-icon" style="background:#BBF7D0;">鉁?/div>
      <div class="insight-body">
        <div class="insight-title">鐑噺涓庡畯閲忚惀鍏?/div>
        <div class="insight-text">褰撳墠姣忔棩鎺ㄨ崘鎽勫叆绾?${intake.toLocaleString()} kcal锛岃丹瀛楃害 ${deficit.toLocaleString()} kcal銆備粖鏃ュ凡璁板綍 ${todayTotals.kcal.toLocaleString()} kcal锛岃繕鍙畨鎺掔害 ${calorieGap.toLocaleString()} kcal锛涜泲鐧借川 ${todayTotals.protein}g / ${targets.protein}g锛?{proteinPct}%锛夛紝纰虫按 ${todayTotals.carbs}g / ${targets.carbs}g锛岃剛鑲?${todayTotals.fat}g / ${targets.fat}g銆?/div>
      </div>
    </div>
    <div class="report-insight" style="background:var(--blue-xlight);margin-bottom:10px;">
      <div class="insight-icon" style="background:var(--blue-light);">馃嵄</div>
      <div class="insight-body">
        <div class="insight-title">椁愭缁撴瀯涓庝釜浜哄亸濂?/div>
        <div class="insight-text">${dietaryText} ${favoriteFoodText} 鏃╅瀹堜綇铔嬬櫧璐紝鍗堥鎺у埗涓婚鍜屾补鑴傦紝鏅氶浠ヨ敩鑿?浼樿川铔嬬櫧鏀跺彛锛岄伩鍏嶇敤鏋佷綆鐑噺纭墰瀵艰嚧澶滈棿琛ュ伩鎬ц繘椋熴€?/div>
      </div>
    </div>
    <div class="report-insight" style="background:#FEF3C7;margin-bottom:10px;">
      <div class="insight-icon" style="background:#FDE68A;">馃挧</div>
      <div class="insight-body">
        <div class="insight-title">姘村垎鎽勫叆${waterPct >= 90 ? '宸叉帴杩戣揪鏍?' : '寤鸿鍔犲己'}</div>
        <div class="insight-text">浠婃棩楗按 ${todayTotals.water}ml / ${targets.water}ml锛?{waterPct}%锛夈€傝嫢褰撳ぉ杩愬姩銆佸嚭姹椼€佸鍗栧亸鍜告垨浣撻噸鐭湡涓婃诞锛屼紭鍏堝鏍哥洂鍒嗐€侀ギ姘淬€佺潯鐪犲拰鎺掍究锛屼笉瑕佺珛鍒荤敤鏂鎴栬繃閲忚繍鍔ㄨˉ鍋裤€?/div>
      </div>
    </div>
    <div class="report-insight" style="background:#F0FDF4;">
      <div class="insight-icon" style="background:#BBF7D0;">馃洅</div>
      <div class="insight-body">
        <div class="insight-title">浜у搧涓庢墽琛岃ˉ鍏?/div>
        <div class="insight-text">${productText} 瀹冧滑鏇撮€傚悎浣滀负鏃╅銆佸姞鐝櫄椁愩€佽繍鍔ㄥ悗琛ョ粰鎴栧鍗栨棩鐨勭粨鏋勫寲鏇夸唬锛屼笉搴旀浛浠ｉ暱鏈熸椁愯兘鍔涖€?/div>
      </div>
    </div>
  `;

  renderActionCards(getDefaultReportActionCards());
  renderProductCards(getDefaultReportProductCards());

  if (reportChartInst) { reportChartInst.destroy(); }
  reportChartInst = new Chart(document.getElementById('reportChart'), {
    type: 'line',
    data: {
      labels: weightLog.map(r => r.date.slice(5)),
      datasets: [{
        label: '浣撻噸', data: weightLog.map(r => r.w),
        borderColor: '#3B82F6', backgroundColor: 'rgba(59,130,246,0.08)',
        borderWidth: 2.5, pointRadius: 4, pointBackgroundColor: '#3B82F6',
        tension: 0.4, fill: true
      }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false }, ticks: { font: { size: 11 }, color: '#7B95B4' } },
        y: { ticks: { font: { size: 11 }, color: '#7B95B4', callback: v => formatWeightTick(v) }, grid: { color: 'rgba(59,130,246,0.05)' } }
      }
    }
  });

  document.getElementById('reportGenArea').style.display = 'block';
  if (reveal) {
    revealReportContent();
  } else {
    document.getElementById('reportContent').style.display = 'none';
  }
}

async function generateReport(mode = 'llm') {
  const aiBtn = document.getElementById('genAiBtn');
  const localBtn = document.getElementById('genLocalBtn');
  const statusEl = document.getElementById('reportGenStatus');
  const contentEl = document.getElementById('reportContent');
  if (!aiBtn || !localBtn) return;

  const readiness = getReportReadiness();
  if (!readiness.ok) {
    showReportNotReadyMessage(readiness);
    updateReportButtons('initial');
    return;
  }

  aiBtn.disabled = true;
  localBtn.disabled = true;
  aiBtn.textContent = mode === 'llm' ? '姝ｅ湪鐢熸垚涓撳睘鎶ュ憡鈥?' : '鐢熸垚涓撳睘鎶ュ憡';
  localBtn.textContent = mode === 'local' ? '姝ｅ湪鐢熸垚鏅€氭姤鍛娾€?' : '鐢熸垚鏅€氭姤鍛?';
  if (statusEl) statusEl.textContent = mode === 'llm' ? '姝ｅ湪鍒嗘瀽鏈€鏂板仴搴锋暟鎹€?' : '姝ｅ湪鐢熸垚鏅€氳鍒欑増鎶ュ憡鈥?';

  try {
    renderBaseReport({ reveal: mode === 'local' });
    const baseReportContext = buildBaseReportContext();
    const userContext = buildUserContext();
    const cacheSignature = getCurrentReportCacheSignature(baseReportContext, userContext);

    if (mode === 'local') {
      setAiReportState(false);
      setReportSource('local');
      updateReportButtons('local_ready');
      toast('鏅€氬仴搴锋姤鍛婂凡鐢熸垚 馃搳');
      return;
    }

    const cachedReport = loadCachedAiReport(cacheSignature);
    if (cachedReport) {
      setAiReportState(false);
      applyEnhancedReportToBase(cachedReport.reportText);
      revealReportContent();
      setReportSource('llm', cachedReport.fallbackUsed);
      updateReportButtons(cachedReport.fallbackUsed ? 'llm_fallback' : 'llm_ready', cachedReport.fallbackUsed);
      const remaining = formatCacheRemaining(getCachedAiReportRemainingMs(cacheSignature));
      if (statusEl) statusEl.textContent = `褰撳墠灞曠ず缂撳瓨涓撳睘鎶ュ憡锛?{remaining}鍚庡彲閲嶆柊鐢熸垚`;
      scheduleReportCacheRefresh(cacheSignature);
      toast(`宸插姞杞界紦瀛樹笓灞炴姤鍛婏紝${remaining}鍚庡彲閲嶆柊鐢熸垚`);
      return;
    }

    const response = await fetch('http://localhost:8000/ai-health-report', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        user_id: 'default',
        detailed: true,
        user_context: userContext,
        metrics: getCurrentProfilePayload(),
        base_report: baseReportContext
      })
    });

    if (!response.ok) {
      throw new Error('Backend status ' + response.status);
    }
    const data = await response.json();
    if (!data.success || !data.report) {
      throw new Error('Empty AI report');
    }

    setAiReportState(false);
    applyEnhancedReportToBase(data.report);
    saveCachedAiReport(cacheSignature, data.report, false);
    scheduleReportCacheRefresh(cacheSignature);
    revealReportContent();
    setReportSource('llm');
    updateReportButtons('llm_ready');
    toast('涓撳睘鍋ュ悍鎶ュ憡宸茬敓鎴?馃');
  } catch (err) {
    console.warn('AI report unavailable, falling back to local report:', err.message);
    const localDeepReport = buildLocalDeepReportText(err.message);
    setAiReportState(false);
    applyEnhancedReportToBase(localDeepReport);
    saveCachedAiReport(cacheSignature, localDeepReport, true);
    scheduleReportCacheRefresh(cacheSignature);
    revealReportContent();
    setReportSource('llm', true);
    updateReportButtons('llm_fallback', true);
    toast('宸茬敓鎴愭湰鍦颁笓灞炴姤鍛?');
  } finally {
    aiBtn.disabled = false;
    localBtn.disabled = false;
    if (statusEl && mode === 'llm' && aiBtn.textContent.includes('姝ｅ湪')) {
      updateReportButtons('initial');
    }
  }
}

/* 鈹€鈹€鈹€ EXERCISE DETAIL DATA 鈹€鈹€鈹€ */
const exDetails = {
  mon: { title:'鍛ㄤ竴 路 蹇蛋/鎱㈣窇鏈夋哀', color:'var(--blue)', desc:'閫傚悎涓婄彮鏃忚捣姝ョ殑涓瓑寮哄害鏈夋哀锛屽揩璧般€佸潯璧般€侀€氬嫟楠戣溅鎴栬交鎱㈣窇閮藉彲浠ワ紝閲嶇偣鏄ǔ瀹氬畬鎴愩€?', steps:['鐑韩锛氬揩璧?5 鍒嗛挓 + 楂嬭啙韪濆姩鎬佹椿鍔?','涓昏缁冿細蹇蛋鎴栨參璺?35 鍒嗛挓锛岃兘璇磋瘽浣嗙暐鍠?','鍙€夛細璺戞鏈哄潯璧般€佸叕鍥揩璧般€侀€氬嫟楠戣溅銆佹き鍦嗘満','鍐烽潤锛氭參璧?5 鍒嗛挓 + 灏忚吙鍜屽ぇ鑵挎媺浼?'], kcal:330, duration:'45 min', hr:'125鈥?40 bpm' },
  tue: { title:'鍛ㄤ簩 路 鍏ㄨ韩鍔涢噺', color:'var(--accent)', desc:'鍔涢噺璁粌涓嶆槸鍙负澧炶倢锛岃€屾槸甯姪鍑忚剛鏈熶繚浣忚倢鑲夊拰鍩虹浠ｈ阿銆傚仴韬埧鍜屽眳瀹跺脊鍔涘甫閮藉彲鎵ц銆?', steps:['鐑韩锛氳偐棰堛€侀珛閮ㄣ€佽啙韪濇縺娲?5 鍒嗛挓','娣辫共 4脳12锛堝眳瀹跺彲鍋氭瀛愯捣绔嬶級','楂嬮摪閾?纭媺 3脳10锛堝搼閾冦€佸６閾冩垨寮瑰姏甯︼級','璺Э淇崸鎾戞垨鍗ф帹 4脳10','寮瑰姏甯﹀垝鑸规垨鍣ㄦ鍒掕埞 3脳12','骞虫澘鏀拺 3脳40 绉?','缁勯棿浼戞伅 60鈥?0 绉?'], kcal:260, duration:'45 min', hr:'115鈥?35 bpm' },
  wed: { title:'鍛ㄤ笁 路 浣庡啿鍑婚棿姝?', color:'var(--amber)', desc:'鐢ㄤ綆鍐插嚮闂存瓏鏇夸唬纭牳璺宠穬鐗?HIIT锛屾洿閫傚悎浣撻噸杈冨ぇ鎴栦箙鍧愮敤鎴枫€傚績鐜囦笂鏉ュ嵆鍙紝涓嶈拷姹傚姩浣滅偒銆?', steps:['鐑韩锛氬師鍦拌笍姝?+ 鍔ㄦ€佹媺浼?5 鍒嗛挓','绗?杞細浣庡啿鍑诲紑鍚堟 20s 脳 8缁?','绗?杞細鍘熷湴楂樻姮鑵胯蛋 20s 脳 8缁?','绗?杞細娣辫共鎺ㄤ妇鎴栭潬澧欑櫥灞?20s 脳 8缁?','姣忚疆闂翠紤鎭?1 鍒嗛挓锛岃啙韪濅笉閫傜珛鍒婚檷绾?','缁撴潫锛氭媺浼?5鈥? 鍒嗛挓'], kcal:320, duration:'30 min', hr:'145鈥?65 bpm' },
  thu: { title:'鍛ㄥ洓 路 鏈夋哀鎭㈠', color:'var(--blue)', desc:'鎭㈠鏃ョ户缁繚鎸佹椿鍔ㄩ噺锛屼紭鍏堥€夋嫨鍏宠妭鍙嬪ソ鐨勯」鐩紝鍑忓皯鈥滅粌涓€澶╄汉涓ゅぉ鈥濈殑鏂。銆?', steps:['鏂规A锛氶獞琛?40 鍒嗛挓锛堝鍐?鎴峰锛屽績鐜?120鈥?35 bpm锛?','鏂规B锛氭父娉?35 鍒嗛挓锛堝叏韬€э紝鍏宠妭鍘嬪姏灏忥級','鏂规C锛氭き鍦嗘満鎴栫埇妤?30鈥?0 鍒嗛挓','楗悗鏁ｆ 10鈥?5 鍒嗛挓涔熷彲璁″叆娲诲姩閲?'], kcal:320, duration:'40 min', hr:'120鈥?35 bpm' },
  fri: { title:'鍛ㄤ簲 路 涓婂崐韬姏閲?', color:'var(--accent)', desc:'鏈懆绗簩娆″姏閲忚缁冿紝閲嶇偣鏀惧湪鑳歌儗鑲╁拰鏍稿績锛屾敼鍠勪綋鎬侊紝涔熻鍑忛噸鍚庣殑绾挎潯鏇村ソ鐪嬨€?', steps:['鐑韩锛氬脊鍔涘甫鑲╅儴鐑韩 5 鍒嗛挓','鍝戦搩鎺ㄤ妇/鍗ф帹 4脳10','楂樹綅涓嬫媺鎴栧脊鍔涘甫涓嬫媺 3脳12','鍧愬Э鍒掕埞鎴栧脊鍔涘甫鍒掕埞 3脳12','渚у钩涓?3脳12','浜屽ご寮妇 + 涓夊ご涓嬪帇 鍚?脳12','鍗疯吂 3脳15 + 渚у钩鏉挎敮鎾?2脳30s'], kcal:260, duration:'45 min', hr:'110鈥?35 bpm' },
  sat: { title:'鍛ㄥ叚 路 鎷変几 + 闀挎琛?', color:'var(--green)', desc:'鍛ㄦ湯涓嶄竴瀹氳鍘诲仴韬埧锛岄暱姝ヨ銆侀€涘叕鍥€佺埇缂撳潯閮藉緢閫傚悎涓浗鍩庡競鐢熸椿鍦烘櫙銆?', steps:['杞绘澗姝ヨ 40鈥?0 鍒嗛挓锛岀疮璁?6000鈥?000 姝?','鐚墰寮?脳 10缁勶紙鑴婃煴婵€娲伙級','涓嬬姮寮忔垨闈犲灏忚吙鎷変几 60 绉?','楂嬮儴鎷変几 60 绉?渚?','鑳告鏃嬭浆 60 绉?渚?','鐫″墠鍙仛娉℃搏杞存斁鏉?10 鍒嗛挓'], kcal:180, duration:'60 min', hr:'90鈥?20 bpm' },
  sun: { title:'鍛ㄦ棩 路 浼戞伅鏃?', color:'var(--text3)', desc:'浼戞伅鏃ョ殑鐩爣鏄仮澶嶅拰鍑嗗锛岃€屼笉鏄畬鍏ㄤ笉鍔ㄣ€傝交鏉炬暎姝ャ€佽ˉ姘村拰鐫＄湢浼氬奖鍝嶄笅涓€鍛ㄦ墽琛岃川閲忋€?', steps:['淇濊瘉 7鈥? 灏忔椂鐫＄湢锛屽敖閲忓浐瀹氬叆鐫℃椂闂?','杞绘澗鏁ｆ 20鈥?0 鍒嗛挓','鎸夊彛娓村拰杩愬姩閲忚ˉ姘达紝鍩虹 1500鈥?700ml锛岃繍鍔ㄦ棩鍙洿楂?','鏁寸悊涓嬪懆椋熸潗锛氶浮铔嬨€佽眴鑵愩€侀浮鑳搞€佽敩鑿溿€佺矖绮?','鍙仛绠€鍗曟媺浼告垨娉℃搏杞?10 鍒嗛挓'], kcal:80, duration:'鏁ｆ', hr:'鑷劧' },
};
function showExDetail(day, el) {
  document.querySelectorAll('.day-cal-card').forEach(c => c.classList.remove('active-day'));
  if (el) el.classList.add('active-day');
  const d = exDetails[day];
  document.getElementById('exDetailPanel').innerHTML = `
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:12px;flex-wrap:wrap;">
      <div style="font-size:15px;font-weight:600;color:${d.color};">${d.title}</div>
      <span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:${d.color}18;color:${d.color};">${d.duration}</span>
      <span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:var(--surface2);color:var(--text2);">绾?${d.kcal} kcal</span>
      <span style="padding:3px 10px;border-radius:20px;font-size:11px;background:var(--surface2);color:var(--text2);">蹇冪巼 ${d.hr}</span>
    </div>
    <div style="font-size:13px;color:var(--text2);line-height:1.6;margin-bottom:12px;">${d.desc}</div>
    <div style="display:flex;flex-direction:column;gap:6px;">
      ${d.steps.map((s,i) => `<div style="display:flex;gap:10px;align-items:flex-start;padding:8px 12px;background:white;border-radius:8px;font-size:13px;color:var(--text2);">
        <span style="color:${d.color};font-weight:600;min-width:18px;">${i+1}.</span><span>${s}</span>
      </div>`).join('')}
    </div>
  `;
}
// init deferred to DOMContentLoaded


function generateLegacyReport() {
  return generateReport('local');
  const btn = document.getElementById('genBtn');
  btn.disabled = true;
  btn.textContent = '姝ｅ湪鍒嗘瀽鏁版嵁鈥?';

  setTimeout(() => {
    const now = new Date();
    document.getElementById('reportDate').textContent = now.toLocaleDateString('zh-CN');
    document.getElementById('reportMonth').textContent = (now.getMonth()+1) + '鏈堟姤鍛?';
    document.getElementById('reportName').textContent = state.name + ' 鐨勫仴搴锋姤鍛?';
    document.getElementById('reportAvatar').textContent = state.name.slice(0,2).toUpperCase();

    // Metrics
    const startW = getStartWeight();
    const curW = getCurrentWeight();
    const goalW = state.goalWeight;
    const weeklyLoss = getWeeklyLossTarget();
    const lost = +(startW - curW).toFixed(1);
    const remaining = +(curW - goalW).toFixed(1);
    const totalNeed = startW - goalW;
    const pct = Math.min(100, Math.round((lost / totalNeed) * 100));
    const weeksLeft = Math.max(0, Math.ceil(remaining / weeklyLoss));
    const bmi = +(curW / ((state.height/100)**2)).toFixed(1);
    const bmiLabel = bmi < 18.5 ? '鍋忕槮' : bmi < 24 ? '姝ｅ父' : bmi < 28 ? '杞诲害瓒呴噸' : '鑲ヨ儢';
    const tdeeText = document.getElementById('tdee_val')?.textContent || '0 kcal';
    const intakeText = document.getElementById('intake_val')?.textContent || '0 kcal';
    const intake = parseInt(intakeText.replace(/[^\d]/g, ''), 10) || 0;
    const tdee = parseInt(tdeeText.replace(/[^\d]/g, ''), 10) || 0;
    const deficit = Math.max(0, tdee - intake);
    const targets = getNutritionTargets(intake || 1600);
    const todayTotals = getTodayNutritionTotals();
    const score = calculateHealthScore({ lost, pct, bmi, todayTotals, targets });
    const waterPct = targets.water ? Math.round(todayTotals.water / targets.water * 100) : 0;

    document.getElementById('rpt_lost').innerHTML = lost + '<span class="unit">kg</span>';
    document.getElementById('rpt_lost_sub').textContent = lost >= 2 ? '浼樼杩涘害 馃帀' : lost > 0 ? '绋虫鍑忛噸涓?' : '闇€瑕佸姞鎶婂姴';
    document.getElementById('rpt_bmi').textContent = bmi;
    document.getElementById('rpt_bmi_sub').textContent = bmiLabel;
    document.getElementById('rpt_days').innerHTML = weightLog.length + '<span class="unit">娆?/span>';
    document.getElementById('rpt_weeks').innerHTML = weeksLeft + '<span class="unit">鍛?/span>';
    document.getElementById('rpt_weeks_sub').textContent = `鎸?{weeklyLoss}kg/鍛ㄩ€熷害`;
    document.getElementById('rpt_start_w').textContent = startW;
    document.getElementById('rpt_cur_w').textContent = curW.toFixed(1);
    document.getElementById('rpt_goal_w').textContent = goalW;
    document.getElementById('rpt_remaining').textContent = Math.max(0, remaining).toFixed(1);
    document.getElementById('scoreNum').textContent = score;

    setTimeout(() => {
      document.getElementById('rpt_progress_bar').style.width = pct + '%';
      document.getElementById('rpt_pct').textContent = pct + '%';
    }, 300);

    // Score label
    const [stitle, stext] = getScoreCopy(score, { lost, pct, bmi, bmiLabel });
    document.getElementById('scoreTitle').textContent = stitle;
    document.getElementById('scoreText').textContent = stext;

    // Weight insights
    const hasRebound = weightLog.some((r,i,a) => i > 0 && r.w > a[i-1].w);
    document.getElementById('insightWeight').innerHTML = `
      <div class="report-insight-row">
        <div class="report-insight" style="background:var(--blue-xlight);">
          <div class="insight-icon" style="background:var(--blue-light);">馃搲</div>
          <div class="insight-body">
            <div class="insight-title">鍑忛噸瓒嬪娍${lost > 0 ? '鑹ソ' : '闇€鏀瑰杽'}</div>
            <div class="insight-text">鍏辫褰?${weightLog.length} 娆★紝绱鍑忛噸 ${lost}kg锛屽钩鍧囨瘡鍛ㄧ害 ${(lost / Math.max(1, weightLog.length / 2)).toFixed(2)}kg锛?{lost >= weeklyLoss ? '澶勪簬褰撳墠鐩爣鑺傚鍐?' : '閫熷害鍋忔參锛屽缓璁鏌ョ儹閲忚丹瀛楁墽琛屾儏鍐?'}銆?/div>
          </div>
        </div>
        ${hasRebound ? '<div class="report-insight" style="background:#FEF3C7;"><div class="insight-icon" style="background:#FDE68A;">鈿狅笍</div><div class="insight-body"><div class="insight-title">妫€娴嬪埌浣撻噸鍙嶅脊</div><div class="insight-text">璁板綍涓嚭鐜颁綋閲嶅洖鍗囷紝鍙兘涓庡懆鏈ギ椋熸斁鏉炬垨姘村垎娉㈠姩鏈夊叧銆傚缓璁懆鏈繚鎸佽褰曚範鎯紝閬垮厤鏆撮銆?/div></div></div>' : '<div class="report-insight" style="background:#DCFCE7;"><div class="insight-icon" style="background:#BBF7D0;">鉁?/div><div class="insight-body"><div class="insight-title">浣撻噸鏃犳槑鏄惧弽寮?/div><div class="insight-text">璁板綍鏈熼棿浣撻噸绋冲畾涓嬮檷锛屾棤鏄庢樉娉㈠姩锛岃鏄庨ギ椋熷拰杩愬姩璁″垝鎵ц绋冲畾锛岀户缁繚鎸侊紒</div></div></div>'}
      </div>
    `;

    document.getElementById('insightNutrition').innerHTML = `
      <div class="report-insight" style="background:#DCFCE7;">
        <div class="insight-icon" style="background:#BBF7D0;">鉁?/div>
        <div class="insight-body">
          <div class="insight-title">鐑噺涓庡畯閲忚惀鍏?/div>
          <div class="insight-text">褰撳墠姣忔棩鎺ㄨ崘鎽勫叆绾?${intake.toLocaleString()} kcal锛岃丹瀛楃害 ${deficit.toLocaleString()} kcal銆備粖鏃ュ凡璁板綍 ${todayTotals.kcal.toLocaleString()} kcal锛岃泲鐧借川 ${todayTotals.protein}g / ${targets.protein}g锛岀⒊姘?${todayTotals.carbs}g / ${targets.carbs}g锛岃剛鑲?${todayTotals.fat}g / ${targets.fat}g銆備紭鍏堜繚璇佽泲鐧借川鍜岃敩鑿滐紝鍐嶆牴鎹缁冩棩瀹夋帓涓婚銆?/div>
        </div>
      </div>
      <div class="report-insight" style="background:var(--blue-xlight);margin-bottom:10px;">
        <div class="insight-icon" style="background:var(--blue-light);">馃嵄</div>
        <div class="insight-body">
          <div class="insight-title">椁愭缁撴瀯涓庡亸濂芥墽琛?/div>
          <div class="insight-text">鏃╅瀹堜綇铔嬬櫧璐紝鍗堥鎺у埗澶栧崠娌硅剛鍜屼富椋熶唤閲忥紝鏅氶浠ヨ敩鑿?浼樿川铔嬬櫧鏀跺彛銆傝嫢宸插～鍐欏繉鍙ｃ€佸枩娆㈢殑椋熺墿鎴栦骇鍝佸亸濂斤紝鍚庣画寤鸿浼氫紭鍏堝洿缁曡繖浜涗俊鎭畨鎺掋€?/div>
        </div>
      </div>
      <div class="report-insight" style="background:#FEF3C7;margin-bottom:10px;">
        <div class="insight-icon" style="background:#FDE68A;">馃挧</div>
        <div class="insight-body">
          <div class="insight-title">姘村垎鎽勫叆${waterPct >= 90 ? '宸叉帴杩戣揪鏍?' : '寤鸿鍔犲己'}</div>
          <div class="insight-text">浠婃棩楗按 ${todayTotals.water}ml / ${targets.water}ml锛?{waterPct}%锛夈€傝繍鍔ㄣ€佸嚭姹椼€佸鍗栧亸鍜告垨鐫＄湢涓嶈冻鏃讹紝鐭湡浣撻噸娉㈠姩甯稿拰姘村垎鏈夊叧锛屽厛澶嶆牳璁板綍锛屼笉寤鸿绔嬪埢鐢ㄦ瀬绔妭椋熻ˉ鍋裤€?/div>
        </div>
      </div>
      <div class="report-insight" style="background:#F0FDF4;">
        <div class="insight-icon" style="background:#BBF7D0;">馃洅</div>
        <div class="insight-body">
          <div class="insight-title">浜у搧涓庢墽琛岃ˉ鍏?/div>
          <div class="insight-text">浠ｉ銆佽泲鐧芥銆侀浮鑳歌倝銆佺嚂楹﹀拰琛ュ墏鏇撮€傚悎瑙ｅ喅鈥滄潵涓嶅強鍚冦€佽泲鐧戒笉瓒炽€佸鍗栧け鎺р€濈殑鎵ц闂锛涙牳蹇冧粛鏄€荤儹閲忋€佽泲鐧借川銆佽敩鑿溿€佹按鍒嗗拰绋冲畾璁板綍銆?/div>
        </div>
      </div>
    `;

    // Chart
    if (reportChartInst) { reportChartInst.destroy(); }
    reportChartInst = new Chart(document.getElementById('reportChart'), {
      type: 'line',
      data: {
        labels: weightLog.map(r => r.date.slice(5)),
        datasets: [{
          label: '浣撻噸', data: weightLog.map(r => r.w),
          borderColor: '#3B82F6', backgroundColor: 'rgba(59,130,246,0.08)',
          borderWidth: 2.5, pointRadius: 4, pointBackgroundColor: '#3B82F6',
          tension: 0.4, fill: true
        }]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { display: false }, ticks: { font: { size: 11 }, color: '#7B95B4' } },
          y: { ticks: { font: { size: 11 }, color: '#7B95B4', callback: v => formatWeightTick(v) }, grid: { color: 'rgba(59,130,246,0.05)' } }
        }
      }
    });

  document.getElementById('reportGenArea').style.display = 'block';
  document.getElementById('reportContent').style.display = 'block';
    btn.disabled = false;
    btn.textContent = '閲嶆柊鐢熸垚鎶ュ憡';
    toast('鍋ュ悍鎶ュ憡宸茬敓鎴?馃搳');
  }, 1400);
}

function resetReport() {
  document.getElementById('reportContent').style.display = 'none';
  document.getElementById('reportGenArea').style.display = 'block';
  document.getElementById('rpt_progress_bar').style.width = '0%';
  setAiReportState(false);
  const statusEl = document.getElementById('reportGenStatus');
  if (statusEl) statusEl.textContent = '涓撳睘澧炲己涓嶅彲鐢ㄦ椂浼氳嚜鍔ㄤ娇鐢ㄦ湰鍦板寮虹増';
  updateReportButtons('initial');
}


/* 鈹€鈹€鈹€ PROFILE GOAL SLIDER 鈹€鈹€鈹€ */
function syncPGoalSlider() {
  const input = document.getElementById('p_goal');
  const slider = document.getElementById('p_goal_slider');
  const tip = document.getElementById('pGoalTip');
  if (!slider || !tip) return;
  if (state.isEmptyProfile && !String(input.value || '').trim()) {
    slider.value = 70;
    tip.textContent = '鐩爣浣撻噸锛氬緟濉啓';
    return;
  }
  let val = parseFloat(input.value) || 70;
  val = Math.max(40, Math.min(200, val));
  slider.value = val;
  input.value = val.toFixed(1);
  tip.textContent = `鐩爣浣撻噸锛?{val.toFixed(1)} kg`;
}
function syncPGoalInput() {
  const input = document.getElementById('p_goal');
  const slider = document.getElementById('p_goal_slider');
  const tip = document.getElementById('pGoalTip');
  if (!input || !tip) return;
  const val = parseFloat(slider.value) || 70;
  input.value = val.toFixed(1);
  tip.textContent = `鐩爣浣撻噸锛?{val.toFixed(1)} kg`;
}

/* 鈹€鈹€鈹€ SYNC PROFILE TO BACKEND 鈹€鈹€鈹€ */
async function syncProfileToBackend(options = {}) {
  const statusEl = document.getElementById('profileSyncStatus');
  if (!options.silent) {
    statusEl.textContent = '鈴?姝ｅ湪鍚屾鍒颁簯绔€?';
    statusEl.style.color = 'var(--text3)';
  }

  const data = getCurrentProfilePayload();
  
  try {
    const res = await fetch('http://localhost:8000/profile', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: 'default', data })
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const result = await res.json();
    if (result.success) {
      if (!options.silent) {
        statusEl.textContent = '鉁? + new Date().toLocaleTimeString() + ' 宸插悓姝ュ埌浜戠';
        statusEl.style.color = 'var(--green)';
      }
    } else {
      throw new Error('Server returned failure');
    }
  } catch (err) {
    if (!options.silent) {
      statusEl.textContent = '鉂?鍚屾澶辫触锛? + err.message + '锛堣纭繚鍚庣宸插惎鍔級';
      statusEl.style.color = 'var(--red)';
    }
  }
  if (!options.silent) {
    setTimeout(() => { statusEl.textContent = ''; }, 5000);
  }
}

/* 鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺?'
   CHAT 鈥?DeepSeek API (with local fallback)
鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺?*/

/* 鈹€鈹€鈹€ Local fallback responses 鈹€鈹€鈹€ */
function getLocalResponse(userText) {
  const text = userText.toLowerCase();
  const w = getCurrentWeight();
  const goal = state.goalWeight;
  const diff = Math.max(0, w - goal);
  const bmi = (w / ((state.height/100)**2)).toFixed(1);
  const bmiMeta = getBmiMeta(parseFloat(bmi));
  const demoMode = localStorage.getItem('slimtrack.demo.loaded');
  const isDemo = demoMode === 'true' || demoMode === 'demo1' || demoMode === 'demo2';
  const isDemo2 = demoMode === 'demo2';
  const deltaInfo = parseWeightDeltaFromText(userText);

  if (deltaInfo) {
    const direction = deltaInfo.deltaKg > 0 ? '涓婂崌' : '涓嬮檷';
    const absDelta = Math.abs(deltaInfo.deltaKg).toFixed(1);
    return `鈿栵笍 <b>浣撻噸璁板綍宸叉洿鏂?/b><br><br>
浣犲垰鍒氳浣撻噸${deltaInfo.changeWord}${deltaInfo.amount}${deltaInfo.unit}锛屾垜宸叉寜 <b>${absDelta} kg${direction}</b> 璁板綍鍒颁粖澶╋紝褰撳墠鏈€鏂颁綋閲嶆槸 <b>${w.toFixed(1)} kg</b>銆?br><br>
馃挕 <b>鍏堝埆鎬ョ潃涓嬬粨璁?/b><br>
鍗曟棩娑?1-2kg 鏇村父瑙佺殑鏄洂鍒嗐€佺⒊姘淬€侀ギ姘淬€佺潯鐪犮€佹帓渚垮拰绉伴噸鏃剁偣鍙樺寲锛屼笉涓€瀹氭槸闀夸簡鍚岀瓑鑴傝偑銆傚缓璁繛缁湅 3-7 澶╄秼鍔匡紱濡傛灉鐭湡蹇€熸定閲嶅苟浼撮殢娴偪銆佹皵鐭€佽兏闂凤紝鍐嶅強鏃跺氨鍖汇€俙;
  }

  if (isDemo2 && (text.includes('涓轰粈涔?') || text.includes('鍋滄粸') || text.includes('娌℃€庝箞鍑?') || text.includes('鎵惧嚭') || text.includes('闂'))) {
    return `馃搲 <b>Demo2 鍋滄粸鍘熷洜澶嶇洏</b><br><br>
鏉庡涓や釜鏈堜粠 ${getStartWeight().toFixed(1)}kg 鍒?${w.toFixed(1)}kg锛屽嚑涔庢病鏈夊疄璐ㄤ笅闄嶃€傛洿鍍忔槸 <b>鎵ц婕忔礊鍙犲姞</b>锛屼笉鏄绉樹唬璋㈠潖鎺夛細<br><br>
1锔忊儯 <b>鐑噺缂哄彛涓嶇ǔ瀹?/b>锛氬伐浣滄棩澶栧崠銆佹櫄椁愬亸澶氥€佸ザ鑼跺拰闆堕鎶婃湰鏉ヤ笉澶х殑鐑噺璧ゅ瓧鍚冨洖鍘讳簡銆?br>
2锔忊儯 <b>铔嬬櫧璐ㄥ拰楗按鎵ц涓€鑸?/b>锛氶ケ鑵规劅鍜屾仮澶嶄笉澶熺ǔ锛屾洿瀹规槗鏅氫笂琛ュ伩鎬ц繘椋熴€?br>
3锔忊儯 <b>杩愬姩棰戠巼鍋忎綆</b>锛氭椿鍔ㄩ噺涓嶈冻锛屽懆鏈斁鏉惧悗浣撻噸瀹规槗鏉ュ洖娉㈠姩銆?br><br>
寤鸿鍏堝埆鏋佺鑺傞锛屽厛鎶婇ギ鏂欍€佸鍗栨补鑴傘€佹櫄椁愪唤閲忓拰姣忓懆杩愬姩棰戠巼杩欏嚑涓叧閿偣鏀剁揣銆俙;
  }

  if (!isDemo2 && isDemo && (text.includes('涓轰粈涔堢槮') || text.includes('鎬荤粨') || text.includes('澶嶇洏') || text.includes('鐦︿笅鏉?'))) {
    const lost = (getStartWeight() - w).toFixed(1);
    return `馃搲 <b>Demo 澶嶇洏锛氫粠鑳栧埌鐦︾殑鍏抽敭璺緞</b><br><br>
闄堟槑浠?${getStartWeight().toFixed(1)}kg 闄嶅埌 ${w.toFixed(1)}kg锛岀疮璁′笅闄?<b>${lost}kg</b>銆傜湡姝ｈ捣浣滅敤鐨勪笉鏄崟鐐规妧宸э紝鑰屾槸涓変欢浜嬫寔缁仈鍔細<br><br>
1锔忊儯 <b>鐑噺璧ゅ瓧绋冲畾</b>锛氭病鏈夋瀬绔妭椋燂紝鑰屾槸鎶婃瘡鏃ユ憚鍏ョǔ瀹氬湪鍙潥鎸佸尯闂淬€?br>
2锔忊儯 <b>铔嬬櫧璐ㄨ冻澶?/b>锛氶浮鑳歌倝銆侀奔銆佽泲銆佽眴鑵愬拰铔嬬櫧妫掓敮鎾戦ケ鑵规劅锛屼篃淇濇姢鑲岃倝銆?br>
3锔忊儯 <b>杩愬姩浠庢秷鑰楄浆鍚戜範鎯?/b>锛氬厛鏈夋哀寤虹珛娑堣€楋紝鍐嶅姞鍏ュ姏閲忚缁冿紝璁╁悗鏈熸洿涓嶅鏄撳弽寮广€?br><br>
涓嬩竴闃舵寤鸿涓嶅彧鐩綋閲嶏紝寮€濮嬬湅鑵板洿銆佷綋鑳藉拰鍔涢噺琛ㄧ幇銆俙;
  }

  if (isDemo && (text.includes('涓嬪懆') || text.includes('缁х画鍑忚剛') || text.includes('瀹夋帓'))) {
    return `馃棑锔?<b>Demo 涓嬪懆鎵ц鏂规</b><br><br>
鐩爣锛氱户缁粠 ${w.toFixed(1)}kg 鍚?${goal.toFixed(1)}kg 璧帮紝浣嗚妭濂忎粠鈥滃揩閫熶笅闄嶁€濆垏鍒扳€滅ǔ浣忎綋鑴傘€佷繚鑲岃倝鈥濄€?br><br>
馃 <b>楗</b>锛氬伐浣滄棩淇濇寔 1800-1900 kcal锛涙瘡椁愬厛瀹氳泲鐧借川锛屽崍椁愬鍗栭€夋嫨楦¤兏/鐗涜倝/楸?+ 鍗婁唤涓婚 + 鍙屼唤钄彍锛岄夯杈ｇ儷閫夋竻姹ゅ皯閰便€?br>
馃弸锔?<b>杩愬姩</b>锛氬懆涓€/涓夊姏閲忚缁冿紝鍛ㄤ簩/浜旈獞琛屾垨蹇蛋 40 鍒嗛挓锛屽懆鏈竴娆￠暱璺濈浣庡己搴︽湁姘ф垨 8000 姝ュ煄甯傛琛屻€?br>
馃挧 <b>涔犳儻</b>锛氬熀纭€楗按 1500-1700ml锛岃繍鍔ㄦ棩鎻愰珮鍒扮害 2000-2400ml锛涙棭璧风┖鑵圭О閲嶏紝鐪嬪埌 1-2kg 娉㈠姩鍏堢湅鐩愬垎銆佺⒊姘村拰鐫＄湢銆俙;
  }

  // 楗璇勪及
  if (text.includes('鍚冧簡') || text.includes('鍚?') || text.includes('鏃╅') || text.includes('鍗堥') || text.includes('鏅氶') || text.includes('鍠?')) {
    let reply = `馃 <b>楗璇勪及 & 寤鸿</b><br><br>`;
    if (text.includes('娌欐媺')) reply += `鉁?娌欐媺鏄緢濂界殑閫夋嫨锛佸缓璁惌閰嶄紭璐ㄨ泲鐧斤紙楦¤兏鑲?楦¤泲/璞嗚厫锛夛紝涓婚鏀逛负鏉傜伯楗€俙;
    if (text.includes('楦¤兏鑲?')) reply += `鉁?楦¤兏鑲夋槸浣庤剛楂樿泲鐧界殑浼樿川閫夋嫨锛岀害 100g 鍚?22g 铔嬬櫧璐紝浠?100 kcal銆俙;
    if (text.includes('绫抽キ') || text.includes('绫?')) reply += `鉁?绫抽キ鍙互鍚冿紝寤鸿鎺у埗鍦?100g锛堜竴鎷冲ご澶у皬锛夛紝浼樺厛閫夋嫨鏉傜伯楗€俙;
    if (text.includes('姘?')) {
      const match = text.match(/([\d.]+)\s*l/);
      if (match) {
        const liters = parseFloat(match[1]);
        if (liters < 1.5) reply += `鈿狅笍 楗按 ${liters}L 鍋忓皯锛屽厛琛ュ埌 1.5-1.7L 鍩虹鑼冨洿锛涜繍鍔ㄦ垨澶╃儹鏃跺啀鎻愰珮銆?br>`;
        else if (liters >= 2) reply += `鉁?楗按 ${liters}L锛岃繍鍔ㄦ棩鎴栧嚭姹楀鏃跺緢鍚堥€傦紱鏅€氭棩涓嶅繀纭亴銆?br>`;
        else reply += `鉁?楗按 ${liters}L锛屽凡鎺ヨ繎鎴愪汉鍩虹鎺ㄨ崘鑼冨洿锛岃繍鍔ㄦ棩鍐嶅姞 300-700ml銆?br>`;
      } else {
        reply += `馃挧 楗按寤鸿锛氬熀纭€ 1500-1700ml锛涜繍鍔ㄦ棩鍙埌绾?2000ml銆傛棭璧?300ml銆侀鍓嶅皯閲忋€佷笅鍗堟浛浠ｅ惈绯栭ギ鏂欙紝鐫″墠鍒枬澶銆?br>`;
      }
    }
    reply += `<br>馃搳 <b>浣犵殑鏁版嵁鍙傝€冿細</b><br>褰撳墠浣撻噸锛?{w.toFixed(1)} kg 路 BMI锛?{bmi}锛?{bmiMeta.label}锛?br>鎺ㄨ崘鎽勫叆锛?{document.getElementById('intake_val')?.textContent || '鈥?'}`;
    return reply;
  }

  // 杩愬姩鎺ㄨ崘
  if (text.includes('杩愬姩') || text.includes('璺戞') || text.includes('鍋ヨ韩') || text.includes('璁粌') || text.includes('娑堣€?') || text.includes('浠婂ぉ鍋氫粈涔?')) {
    const bmiFloat = parseFloat(bmi);
    let exerciseNote = '';
    if (bmiFloat >= 28) {
      exerciseNote = '鈿狅笍 褰撳墠 BMI 杈冮珮锛屽缓璁粠蹇蛋銆佹父娉炽€侀獞琛屻€佹き鍦嗘満绛変綆鍐插嚮杩愬姩寮€濮嬶紝鍏堥伩鍏嶈窇姝ャ€佽烦缁冲拰楂樿烦璺?HIIT銆?';
    } else {
      exerciseNote = '鉁?褰撳墠 BMI 閫傚悎澶氱杩愬姩锛屾湁姘?鍔涢噺缁撳悎鏁堟灉鏇寸ǔ锛屽眳瀹跺脊鍔涘甫璁粌涔熷彲浠ョ畻鏁般€?';
    }
    return `馃弮 <b>浠婃棩杩愬姩鎺ㄨ崘</b><br><br>
${exerciseNote}<br><br>
馃搵 <b>鎺ㄨ崘鏂规锛?/b><br>
鈥?馃敟 鐑韩 5-10 鍒嗛挓锛堝姩鎬佹媺浼革級<br>
鈥?馃弸锔?鍔涢噺璁粌 20-30 鍒嗛挓锛堟繁韫?妞呭瓙璧风珛 + 淇崸鎾?+ 寮瑰姏甯﹀垝鑸癸級<br>
鈥?馃弮 鏈夋哀 30 鍒嗛挓锛堝揩璧?楠戣/妞渾鏈猴紝蹇冪巼 125-140锛?br>
鈥?馃 鎷変几 5-10 鍒嗛挓<br><br>
馃搳 浣犵殑鏁版嵁锛氫綋閲?${w.toFixed(1)} kg 路 BMI ${bmi} 路 鐩爣姣忓懆鍑?${getWeeklyLossTarget().toFixed(1)} kg`;
  }

  // 浜у搧/浠ｉ鎺ㄨ崘
  if (text.includes('浠ｉ') || text.includes('浜у搧') || text.includes('濂舵様') || text.includes('铔嬬櫧') || text.includes('鎺ㄨ崘') || text.includes('涔?')) {
    return `馃洅 <b>椋熷搧 & 浠ｉ鎺ㄨ崘</b><br><br>
鏍规嵁浣犵殑鎯呭喌锛堢洰鏍囧噺鑷?${goal} kg锛夛紝鎺ㄨ崘浠ヤ笅浜у搧锛?br><br>
<b>馃イ 浠ｉ濂舵様</b><br>
鈥?Optislim VLCD Classic 鈥?杩涘彛浠ｉ鎰熷己锛岄€傚悎鏃╅/鏅氶鏍囧噯鍖栨浛鎹?br>
鈥?OPTIFAST VLCD ProteinPlus 鈥?楂樿泲鐧姐€佷复搴婂畾浣嶆洿寮猴紝閫傚悎缁撴瀯鍖栨浛椁愪汉缇?br>
鈥?WonderLab/钖勮嵎鍋ュ悍 鈥?鍙ｅ懗鏇磋创杩戜腑鍥界敤鎴凤紝閫傚悎浠庡ザ鑼剁敎鍝佽繃娓?br><br>
<b>馃崼 浠ｉ妫?/b><br>
鈥?ffit8 铔嬬櫧妫?鈥?涓嬪崍鍔犻鏇夸唬楗煎共铔嬬硶锛屼笉寤鸿棰濆鍙犲姞<br>
鈥?OPTIFAST/Optislim 浠ｉ妫?鈥?鍑哄樊銆佸紑浼氥€侀€氬嫟鏃舵洿渚挎惡<br><br>
<b>馃崡 鍗抽铔嬬櫧璐?/b><br>
鈥?椴ㄩ奔鑿茬壒鍗抽楦¤兏鑲?鈥?椋熷爞澶栧崠琛ヨ泲鐧斤紝鎼厤鍗婁唤涓婚鍜屽弻浠借敩鑿?br>
鈥?鐜嬮ケ楗?鐕曢害绫?鈥?鏃╅涓婚鍗囩骇锛屾敞鎰忔帶鍒朵唤閲忓拰娣诲姞绯?br><br>
馃挕 寤鸿鍓嶅線銆屼骇鍝併€嶉〉闈㈡煡鐪嬫洿澶氳鎯咃紒`;
  }

  // 娉ㄦ剰浜嬮」/瀹夊叏鎻愰啋
  if (text.includes('娉ㄦ剰') || text.includes('瀹夊叏') || text.includes('鍋ュ悍') || text.includes('鍙嶅脊') || text.includes('骞冲彴')) {
    return `鈿狅笍 <b>鍑忛噸娉ㄦ剰浜嬮」</b><br><br>
1锔忊儯 <b>鍚堢悊閫熷害</b>锛氭瘡鍛ㄥ噺閲?0.5-1.0 kg 涓哄畨鍏ㄨ寖鍥达紝杩囧揩鍙兘娴佸け鑲岃倝<br>
2锔忊儯 <b>铔嬬櫧璐ㄥ厖瓒?/b>锛氭瘡鏃ヨ嚦灏?1.2g/kg 浣撻噸锛屼繚鎶ゅ噺鑴傛湡鑲岃倝<br>
3锔忊儯 <b>楗按鍏呰冻</b>锛氬熀纭€ 1500-1700ml锛岃繍鍔ㄥ拰鍑烘睏鏃ユ彁楂樺埌绾?2000ml 浠ヤ笂<br>
4锔忊儯 <b>鐫＄湢閲嶈</b>锛?3鐐瑰墠鍏ョ潯锛?-8 灏忔椂锛岀潯鐪犱笉瓒充細鍗囬珮鐨川閱囬樆纰嶅噺鑴?br>
5锔忊儯 <b>閬垮厤鏋佺</b>锛氫笉瑕佷綆浜?1200 kcal/澶╋紝浼氶€犳垚浠ｈ阿閫傚簲鎬ч檷浣?br>
6锔忊儯 <b>骞冲彴鏈?/b>锛氭甯哥幇璞★紝鍙皾璇曡皟鏁撮ギ椋熺粨鏋勬垨澧炲姞杩愬姩寮哄害<br><br>
馃搳 褰撳墠锛氫綋閲?${w.toFixed(1)} kg 路 鐩爣 ${goal} kg 路 杩橀渶鍑?${diff.toFixed(1)} kg`;
  }

  // 鍋ュ悍鍒嗘瀽
  if (text.includes('鍒嗘瀽') || text.includes('鎶ュ憡') || text.includes('璇勪及') || text.includes('鎬庝箞鏍?') || text.includes('鐘舵€?')) {
    const lost = (getStartWeight() - w).toFixed(1);
    const bmiLabel = bmiMeta.label;
    let status = '';
    if (parseFloat(bmi) < 24) status = '鉁?浣撻噸绠＄悊鏁堟灉鑹ソ锛?';
    else if (parseFloat(bmi) < 28) status = '馃搱 姝ｅ湪绋虫涓嬮檷涓紝缁х画鍧氭寔锛?';
    else status = '馃挭 宸插紑濮嬭鍔ㄥ氨鏄儨鍒╋紝淇濇寔鑺傚锛?';
    return `馃搳 <b>涓汉鍋ュ悍缁煎悎鍒嗘瀽</b><br><br>
${status}<br><br>
<b>鏍稿績鎸囨爣锛?/b><br>
鈥?浣撻噸锛?{w.toFixed(1)} kg<br>
鈥?BMI锛?{bmi}锛?{bmiLabel}锛?br>
鈥?鐩爣锛?{goal} kg<br>
鈥?宸插噺锛?{lost} kg<br>
鈥?杩橀渶锛?{diff.toFixed(1)} kg<br>
鈥?棰勮杩橀渶 ${Math.ceil(diff / getWeeklyLossTarget())} 鍛?br><br>
<b>寤鸿锛?/b><br>
馃 澧炲姞钄彍鑷?500g/澶╋紝鍏ㄨ胺鐗╁崰涓婚 50%<br>
馃弮 姣忓懆杩愬姩 4-5 娆★紝鏈夋哀+鍔涢噺缁撳悎<br>
馃挧 鍩虹楗按 1500-1700ml锛岃繍鍔ㄦ棩绾?2000ml<br>
馃槾 淇濊瘉 7-8 灏忔椂鐫＄湢<br><br>
馃挕 浣犱篃鍙互鍒般€屽仴搴锋姤鍛娿€嶉〉闈㈢敓鎴愭湰鏈堣缁嗘姤鍛婏紒`;
  }

  // 榛樿鍥炲
  return `浣犲ソ锛佹垜鏄綘鐨?SlimTrack 鍋ュ悍鍔╂墜 馃<br><br>
鎴戝彲浠ュ府浣狅細<br>
馃 <b>楗璇勪及</b> 鈥?鍛婅瘔鎴戜綘浠婂ぉ鍚冧簡浠€涔堬紝鎴戜細鍒嗘瀽鐑噺鍜屽缓璁?br>
馃弮 <b>杩愬姩鎺ㄨ崘</b> 鈥?鏍规嵁浣犵殑韬綋鏁版嵁鎺ㄨ崘杩愬姩鏂规<br>
馃嵔锔?<b>浠ｉ鎸囧</b> 鈥?鎺ㄨ崘閫傚悎鐨勪唬椁愪骇鍝佸拰浣跨敤鏂规硶<br>
馃洅 <b>椋熷搧鎺ㄨ崘</b> 鈥?鎺ㄨ崘鍋ュ悍椋熷搧/浠ｉ浜у搧<br>
鈿狅笍 <b>娉ㄦ剰浜嬮」</b> 鈥?鍑忛噸鍋ュ悍鎻愰啋<br>
馃搳 <b>鍋ュ悍鍒嗘瀽</b> 鈥?缁煎悎鍒嗘瀽褰撳墠鐘舵€?br><br>
馃挕 <b>璇曡瘯闂垜锛?/b><br>
鈥?"鎴戜粖澶╁悆浜嗘矙鎷夊拰楦¤兏鑲夛紝鍠濅簡1.5L姘?<br>
鈥?"缁欐垜涓€涓繍鍔ㄨ鍒?<br>
鈥?"鎴戦€傚悎鐢ㄤ粈涔堜唬椁愪骇鍝侊紵"<br>
鈥?"甯垜鍒嗘瀽涓€涓嬫垜鐨勭姸鎬?`;
}


function toggleChat() {
  document.getElementById('chatPanel').classList.toggle('open');
  document.getElementById('chatBadge').style.display = 'none';
  if (document.getElementById('chatPanel').classList.contains('open')) {
    setTimeout(() => {
      document.getElementById('chatMessages').scrollTop = document.getElementById('chatMessages').scrollHeight;
    }, 100);
  }
}

function toggleChatFullscreen() {
  const panel = document.getElementById('chatPanel');
  panel.classList.toggle('fullscreen');
  localStorage.setItem('slimtrack.chat.fullscreen', panel.classList.contains('fullscreen'));
  setTimeout(() => {
    document.getElementById('chatMessages').scrollTop = document.getElementById('chatMessages').scrollHeight;
  }, 50);
}

// Restore persisted chat size
document.addEventListener('DOMContentLoaded', function() {
  const panel = document.getElementById('chatPanel');
  const savedW = localStorage.getItem('slimtrack.chat.width');
  const savedH = localStorage.getItem('slimtrack.chat.height');
  const savedR = localStorage.getItem('slimtrack.chat.right');
  const savedB = localStorage.getItem('slimtrack.chat.bottom');
  if (savedW) panel.style.width = savedW;
  if (savedH) panel.style.height = savedH;
  if (savedR) panel.style.right = savedR;
  if (savedB) panel.style.bottom = savedB;
  if (localStorage.getItem('slimtrack.chat.fullscreen') === 'true') {
    panel.classList.add('fullscreen');
  }
});

// 鈹€鈹€鈹€ Edge-drag resize for chat panel 鈹€鈹€鈹€
function initChatResize() {
  const panel = document.getElementById('chatPanel');
  let resizeTimer;

  // Persist size changes
  const persist = () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (!panel.classList.contains('fullscreen')) {
        localStorage.setItem('slimtrack.chat.width', panel.style.width || panel.offsetWidth + 'px');
        localStorage.setItem('slimtrack.chat.height', panel.style.height || panel.offsetHeight + 'px');
        localStorage.setItem('slimtrack.chat.right', panel.style.right || '24px');
        localStorage.setItem('slimtrack.chat.bottom', panel.style.bottom || '160px');
      }
    }, 300);
  };

  // Observe native-resize (browser window / fullscreen)
  new ResizeObserver(persist).observe(panel);

  // Edge-drag resize logic
  const minW = 300, minH = 360;
  let resizeDir = false, moveMode = false;
  let startX, startY, startW, startH, startR, startB;

  const handles = panel.querySelectorAll('.chat-resize-handle');
  handles.forEach(h => {
    h.addEventListener('mousedown', e => {
      if (panel.classList.contains('fullscreen')) return;
      e.preventDefault();
      e.stopPropagation();
      const rect = panel.getBoundingClientRect();
      resizeDir = h.dataset.dir;
      startX = e.clientX; startY = e.clientY;
      startW = rect.width; startH = rect.height;
      startR = parseInt(panel.style.right) || 24;
      startB = parseInt(panel.style.bottom) || 160;
      document.body.style.cursor = getComputedStyle(h).cursor;
      document.body.style.userSelect = 'none';
    });
  });

  // Header drag to move the entire panel
  const header = panel.querySelector('.chat-header');
  header.addEventListener('mousedown', e => {
    if (panel.classList.contains('fullscreen')) return;
    if (e.target.tagName === 'BUTTON') return; // ignore button clicks
    moveMode = true;
    startX = e.clientX; startY = e.clientY;
    startR = parseInt(panel.style.right) || 24;
    startB = parseInt(panel.style.bottom) || 160;
    document.body.style.cursor = 'move';
    document.body.style.userSelect = 'none';
  });

  document.addEventListener('mousemove', e => {
    if (!resizeDir && !moveMode) return;
    const dx = e.clientX - startX;
    const dy = e.clientY - startY;

    if (moveMode) {
      // Move: adjust right and bottom so the panel follows the cursor
      let newR = startR - dx;
      let newB = startB - dy;

      // Clamp within viewport
      const pw = panel.offsetWidth, ph = panel.offsetHeight;
      const vw = window.innerWidth, vh = window.innerHeight;
      newR = Math.max(24, Math.min(vw - pw - 24, newR));
      newB = Math.max(24, Math.min(vh - ph - 60, newB));

      panel.style.right = newR + 'px';
      panel.style.bottom = newB + 'px';
      return;
    }

    // Resize
    const dir = resizeDir;
    let newW = startW, newH = startH, newR = startR, newB = startB;

    if (dir.includes('e')) newW = Math.max(minW, startW + dx);
    if (dir.includes('w')) newW = Math.max(minW, startW - dx);
    if (dir.includes('s')) newH = Math.max(minH, startH + dy);
    if (dir.includes('n')) newH = Math.max(minH, startH - dy);

    // Clamp to viewport
    const vw = window.innerWidth, vh = window.innerHeight;
    newW = Math.min(newW, vw - newR - 24);
    newH = Math.min(newH, vh - newB - 60);

    panel.style.width = newW + 'px';
    panel.style.height = newH + 'px';
  });

  document.addEventListener('mouseup', () => {
    if (!resizeDir && !moveMode) return;
    resizeDir = false;
    moveMode = false;
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
    persist();
  });
}
document.addEventListener('DOMContentLoaded', initChatResize);

function getNowTime() {
  const d = new Date();
  return d.getHours().toString().padStart(2,'0') + ':' + d.getMinutes().toString().padStart(2,'0');
}

function addChatMsg(text, role) {
  const container = document.getElementById('chatMessages');
  const div = document.createElement('div');
  div.className = `chat-msg ${role}`;
  div.innerHTML = text + `<span class="time">${getNowTime()}</span>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function buildWeightUpdateReply(deltaInfo, weightVal, weightDate, plausibility = null) {
  if (!deltaInfo) return '';
  const direction = deltaInfo.deltaKg > 0 ? '涓婂崌' : '涓嬮檷';
  const absDelta = Math.abs(deltaInfo.deltaKg).toFixed(1);
  const reviewText = plausibility?.severity === 'warn'
    ? `<br><br>鈿狅笍 ${escapeHtml(plausibility.reason)}`
    : '';
  return `鈿栵笍 <b>浣撻噸鍙樺寲宸茶褰?/b><br><br>
浣犺浣撻噸${escapeHtml(deltaInfo.changeWord)}${escapeHtml(deltaInfo.amount)}${escapeHtml(deltaInfo.unit)}锛屾垜宸叉寜 <b>${absDelta} kg${direction}</b> 璁＄畻锛屽苟鎶?${weightDate} 鐨勪綋閲嶆洿鏂颁负 <b>${weightVal.toFixed(1)} kg</b>銆?{reviewText}<br><br>
鍗曟棩 1-2kg 娉㈠姩甯稿拰鐩愬垎銆佺⒊姘淬€侀ギ姘淬€佺潯鐪犮€佹帓渚裤€佺О閲嶆椂闂存湁鍏筹紝寤鸿鐪?3-7 澶╄繛缁秼鍔匡紝涓嶈绔嬪埢鐢ㄦ瀬绔妭椋熻ˉ鍋裤€俙;
}

function showTyping() {
  const container = document.getElementById('chatMessages');
  const typing = document.createElement('div');
  typing.className = 'chat-typing';
  typing.id = 'chatTyping';
  typing.innerHTML = '<span></span><span></span><span></span>';
  container.appendChild(typing);
  container.scrollTop = container.scrollHeight;
}

function hideTyping() {
  const el = document.getElementById('chatTyping');
  if (el) el.remove();
}

function applyBackendAction(action) {
  if (!action || !action.type) return false;
  const value = parseFloat(action.value);
  if (!Number.isFinite(value)) return false;

  if (action.type === 'set_goal' && value >= 40 && value <= 200) {
    state.goalWeight = Math.round(value * 10) / 10;
    refreshAllDerivedUI({ syncBackend: true });
    toast(`鏅鸿兘寤鸿宸插簲鐢細鐩爣浣撻噸 ${state.goalWeight.toFixed(1)} kg`);
    return true;
  }

  if (action.type === 'set_intake' && value >= 1200 && value <= 5000) {
    state.manualDailyIntake = Math.round(value);
    recalcTDEE();
    persistData();
    queueProfileSync();
    toast(`鏅鸿兘寤鸿宸插簲鐢細姣忔棩鎽勫叆 ${state.manualDailyIntake.toLocaleString()} kcal`);
    return true;
  }

  return false;
}

function buildUserContext() {
  collectProfileStateFromForm();
  const w = getCurrentWeight();
  const startW = getStartWeight();
  const lost = (startW - w).toFixed(1);
  const bmi = (w / ((state.height/100)**2)).toFixed(1);
  const tdee = document.getElementById('tdee_val')?.textContent || '鈥?';
  const intake = document.getElementById('intake_val')?.textContent || '鈥?';
  const weeklyLoss = getWeeklyLossTarget();

  const exPrefs = state.exercisePreferences || [];
  const prodPrefs = state.productPreferences || [];
  const dietaryPref = state.dietaryPreferences || '';
  const favFoods = state.favoriteFoods || '';
  const cautionNotes = buildUserCautionNotes();

  // === Build today's water log summary ===
  const today = getTodayLocalDate();
  const totalWaterMl = waterLog[today] || 0;
  const waterGoal = state.waterGoal || 2000;
  const waterPct = Math.round((totalWaterMl / waterGoal) * 100);

  // === Build today's diet log summary ===
  const todayDiets = dietLog[today] || [];
  let mealSummary = '';
  let totalKcal = 0;
  let totalProtein = 0;
  let totalCarbs = 0;
  let totalFat = 0;
  todayDiets.forEach(entry => {
    const foods = entry.foods || [];
    const mealKcal = foods.reduce((s, f) => s + (f.kcal || 0), 0);
    totalKcal += mealKcal;
    totalProtein += foods.reduce((s, f) => s + (f.protein || 0), 0);
    totalCarbs += foods.reduce((s, f) => s + (f.carbs || 0), 0);
    totalFat += foods.reduce((s, f) => s + (f.fat || 0), 0);
    mealSummary += `  ${entry.mealType}锛?{foods.map(f => `${f.name}${f.amount || ''}${f.unit || ''}`).join('銆?')}锛? ${mealKcal}kcal\n`;
  });
  const demoModeForPrompt = localStorage.getItem('slimtrack.demo.loaded');
  const demoNote = demoModeForPrompt === 'demo1' || demoModeForPrompt === 'true'
    ? '\n銆怐emo1鍙欎簨閲嶇偣銆慭n鐢ㄦ埛浠?96.8kg 鍑忚嚦 78.6kg锛岀疮璁′笅闄嶇害18kg锛涙紨绀烘椂璇风獊鍑衡€滈暱鏈熻秼鍔裤€侀ギ椋熸墽琛屻€佽繍鍔ㄤ範鎯€佸紓甯告尝鍔ㄦ彁閱掋€佷笅涓€闃舵濉戝舰鈥濄€俓n'
    : demoModeForPrompt === 'demo2'
      ? '\n銆怐emo2鍙欎簨閲嶇偣銆慭n鐢ㄦ埛涓や釜鏈堜綋閲嶅嚑涔庡仠婊烇紝闇€閲嶇偣璇嗗埆鐑噺缂哄彛涓嶇ǔ瀹氥€侀ギ鏂欓浂椋熴€佸鍗栨补鑴傘€佽泲鐧戒笌楗按涓嶈冻銆佽繍鍔ㄩ鐜囧亸浣庣瓑鎵ц闂锛屽苟缁欏嚭鍙惤鍦扮殑閲嶅惎鏂规銆俓n'
      : '';

  return `銆愬綋鍓嶇敤鎴锋。妗堛€?濮撳悕锛?{state.name}
韬珮锛?{state.height} cm
褰撳墠浣撻噸锛?{w.toFixed(1)} kg
鐩爣浣撻噸锛?{state.goalWeight} kg
宸插噺閲嶏細${lost} kg
BMI锛?{bmi}
姣忔棩鎬绘秷鑰?TDEE)锛?{tdee}
鎺ㄨ崘姣忔棩鎽勫叆锛?{intake}kcal
鍑忛噸閫熷害鐩爣锛氭瘡鍛?${weeklyLoss.toFixed(1)} kg
娲诲姩姘村钩锛?{getActivityLabel(state.activityIdx)}
杩愬姩鍠滃ソ锛?{exPrefs.join('銆?') || '鏈缃?'}
浠ｉ/椋熷搧鍠滃ソ锛?{prodPrefs.join('銆?') || '鏈缃?'}
楗鍋忓ソ/绂佸繉锛?{dietaryPref || '鏃?'}
鍠滄鐨勯鐗╋細${favFoods || '鏈缃?'}
娉ㄦ剰浜嬮」/鍒ゆ柇绾︽潫锛?{cautionNotes || '鏃犵壒娈婏紱浠嶉渶閬垮厤鏋佺鑺傞銆佽繃搴﹁繍鍔ㄥ拰澶稿ぇ浜у搧鏁堟灉'}
鍘嗗彶浣撻噸璁板綍锛氬叡 ${weightLog.length} 鏉¤褰?'
銆愪粖鏃ラギ姘淬€?'
宸查ギ姘达細${totalWaterMl}ml / ${waterGoal}ml锛?{waterPct}%锛?'
銆愪粖鏃ラギ椋熴€?'
${mealSummary || '  鏆傛棤璁板綍'}
浠婃棩鎽勫叆鎬昏锛?{totalKcal}kcal锛堣泲鐧借川${totalProtein}g / 纰虫按${totalCarbs}g / 鑴傝偑${totalFat}g锛?'
銆愪粖鏃ヨ繍鍔ㄣ€?  鏆傛棤璁板綍${demoNote}`;
}



// 鈹€鈹€鈹€ Food database (common Chinese foods, per 100g) 鈹€鈹€鈹€
const FOOD_DB = {
  '楦¤兏鑲?': { kcal: 167, protein: 31, carbs: 0, fat: 3.6, defaultG: 100 },
  '楦¤吙': { kcal: 181, protein: 20, carbs: 0, fat: 11, defaultG: 100 },
  '楦＄繀': { kcal: 222, protein: 18, carbs: 0, fat: 16, defaultG: 100 },
  '楦¤泲': { kcal: 155, protein: 13, carbs: 1.1, fat: 11, defaultG: 50 },
  '鐗涜倝': { kcal: 125, protein: 20.2, carbs: 0.2, fat: 4.5, defaultG: 100 },
  '鐚倝': { kcal: 242, protein: 17, carbs: 0, fat: 19, defaultG: 100 },
  '楸?': { kcal: 100, protein: 18, carbs: 0, fat: 3, defaultG: 100 },
  '铏?': { kcal: 84, protein: 18, carbs: 0, fat: 0.6, defaultG: 100 },
  '璞嗚厫': { kcal: 76, protein: 8, carbs: 2, fat: 4.2, defaultG: 150 },
  '鐗涘ザ': { kcal: 54, protein: 3, carbs: 5, fat: 3.2, defaultG: 250 },
  '閰稿ザ': { kcal: 61, protein: 3.5, carbs: 7, fat: 1.5, defaultG: 200 },
  '绫抽キ': { kcal: 116, protein: 2.6, carbs: 25.9, fat: 0.3, defaultG: 150 },
  '闈㈡潯': { kcal: 110, protein: 3.4, carbs: 22, fat: 0.4, defaultG: 150 },
  '鍏ㄩ害闈㈠寘': { kcal: 246, protein: 8.5, carbs: 44, fat: 3.4, defaultG: 100 },
  '闈㈠寘': { kcal: 266, protein: 8, carbs: 49, fat: 3.4, defaultG: 100 },
  '棣掑ご': { kcal: 223, protein: 7, carbs: 45, fat: 1.1, defaultG: 100 },
  '鐕曢害': { kcal: 389, protein: 16.9, carbs: 66.3, fat: 6.9, defaultG: 40 },
  '绾㈣柉': { kcal: 86, protein: 1.6, carbs: 20.1, fat: 0.1, defaultG: 150 },
  '鐜夌背': { kcal: 96, protein: 3.4, carbs: 19, fat: 1.2, defaultG: 150 },
  '娌欐媺': { kcal: 30, protein: 1, carbs: 5, fat: 0.5, defaultG: 200 },
  '瑗垮叞鑺?': { kcal: 34, protein: 2.8, carbs: 6.6, fat: 0.4, defaultG: 150 },
  '钄彍': { kcal: 25, protein: 1.5, carbs: 4, fat: 0.3, defaultG: 200 },
  '棣欒晧': { kcal: 89, protein: 1.1, carbs: 22.8, fat: 0.3, defaultG: 100 },
  '鑻规灉': { kcal: 52, protein: 0.3, carbs: 14, fat: 0.2, defaultG: 150 },
  '鍧氭灉': { kcal: 553, protein: 15, carbs: 16, fat: 49, defaultG: 30 },
  '鐗涙补鏋?': { kcal: 160, protein: 2, carbs: 8.5, fat: 14.7, defaultG: 100 },
  '鎶惃': { kcal: 266, protein: 12, carbs: 33, fat: 10, defaultG: 150 },
  '姹夊牎': { kcal: 250, protein: 13, carbs: 28, fat: 10, defaultG: 200 },
  '楗哄瓙': { kcal: 220, protein: 8, carbs: 28, fat: 9, defaultG: 200 },
  '鍖呭瓙': { kcal: 200, protein: 7, carbs: 30, fat: 6, defaultG: 150 },
  '铔嬬硶': { kcal: 320, protein: 4, carbs: 38, fat: 18, defaultG: 100 },
  '宸у厠鍔?': { kcal: 546, protein: 5, carbs: 60, fat: 31, defaultG: 30 },
  '钖墖': { kcal: 536, protein: 7, carbs: 49, fat: 34, defaultG: 50 },
  '鍐版穱娣?': { kcal: 200, protein: 4, carbs: 24, fat: 11, defaultG: 100 },
  '鐏攨': { kcal: 80, protein: 6, carbs: 4, fat: 4, defaultG: 500 },
  '鐑х儰': { kcal: 180, protein: 15, carbs: 5, fat: 12, defaultG: 200 },
  '瀵垮徃': { kcal: 200, protein: 8, carbs: 35, fat: 3, defaultG: 150 },
  '鎰忛潰': { kcal: 130, protein: 5, carbs: 25, fat: 1.5, defaultG: 200 },
  '鐗涙帓': { kcal: 250, protein: 25, carbs: 0, fat: 17, defaultG: 200 },
  '涓夋槑娌?': { kcal: 220, protein: 11, carbs: 27, fat: 8, defaultG: 180 },
  '姹?': { kcal: 40, protein: 2, carbs: 5, fat: 1.5, defaultG: 300 },
  '绮?': { kcal: 50, protein: 1.5, carbs: 10, fat: 0.3, defaultG: 300 },
  '楹昏荆鐑?': { kcal: 70, protein: 4, carbs: 6, fat: 3, defaultG: 400 },
  '鐑ら腑': { kcal: 240, protein: 18, carbs: 2, fat: 18, defaultG: 150 },
  '灏忛緳铏?': { kcal: 90, protein: 15, carbs: 0, fat: 3.5, defaultG: 300 },
};

// 鈹€鈹€鈹€ Fallback cuisine estimates (for common foods not in FOOD_DB) 鈹€鈹€鈹€
const FOOD_FALLBACK = {
  '澶栧崠': 500, '鐐归': 500, '澶ч': 800, '鑷姪': 1000, '濂楅': 600,
  '闆堕': 200, '鐐瑰績': 250, '灏忓悆': 300, '澶滃': 400, '鍔犻': 200,
  '鐢滅偣': 300, '姘存灉': 100, '楗枡': 120, '鏋滄眮': 120, '濂惰尪': 350,
  '楗煎共': 200, '闈㈠寘': 250,
};

// 鈹€鈹€鈹€ Parse food/water from chat text and update logs 鈹€鈹€鈹€
function logNutritionFromChat(text) {
  const today = getTodayLocalDate();
  const matchedFoods = [];
  let totalWaterMl = 0;
  let waterDetected = false;

  // Check for reset commands
  if (/閲嶇疆浠婃棩|閲嶇疆浠婂ぉ|娓呯┖浠婃棩|娓呯┖浠婂ぉ|閲嶆柊褰曞叆|閲嶆潵/.test(text)) {
    delete dietLog[today];
    delete waterLog[today];
    persistData();
    recalcTDEE();
    toast('宸查噸缃粖鏃ヨ惀鍏绘暟鎹?');
    return { logged: 'reset', skipped: [] };
  }

  // Check for force-set commands (exact value, not additive)
  // Water set: "浠婃棩姘村垎鏀规垚500ml" / "姘村垎鏀逛负1L"
  const waterSetRe = /姘??':鍒唡)(?:鏀规垚|鏀逛负|璁惧畾涓簗璁剧疆涓簗璋冧负|璋冩垚|璁句负)\s*(\d+)\s*(ml|ML|姣崌|鍗噟L)/;
  const ws = text.match(waterSetRe);
  if (ws) {
    waterLog[today] = ws[2] === '鍗?' || ws[2] === 'L' ? parseInt(ws[1]) * 1000 : parseInt(ws[1]);
    persistData();
    recalcTDEE();
    toast('浠婃棩姘村垎宸茶涓? + waterLog[today] + 'ml');
    return { logged: 'water_set', skipped: [] };
  }

  // Macro set: "铔嬬櫧璐ㄦ敼鎴?0g" / "纰虫按璁句负200g" / "鑴傝偑璋冧负30g" (set word adjacent to macro)
  let setProtein = null, setCarbs = null, setFat = null;
  const m1 = text.match(/铔嬬櫧璐╘s*(?:鏀规垚|鏀逛负|璁句负|璋冧负|璋冩暣涓?\s*(\d+)/);
  const m2 = text.match(/纰虫按\s*(?:鏀规垚|鏀逛负|璁句负|璋冧负|璋冩暣涓?\s*(\d+)/);
  const m3 = text.match(/鑴傝偑\s*(?:鏀规垚|鏀逛负|璁句负|璋冧负|璋冩暣涓?\s*(\d+)/);
  const m4 = text.match(/(?:鏀规垚|鏀逛负|璁句负|璋冧负|璋冩暣涓?\s*铔嬬櫧璐╘s*(\d+)/);
  const m5 = text.match(/(?:鏀规垚|鏀逛负|璁句负|璋冧负|璋冩暣涓?\s*纰虫按\s*(\d+)/);
  const m6 = text.match(/(?:鏀规垚|鏀逛负|璁句负|璋冧负|璋冩暣涓?\s*鑴傝偑\s*(\d+)/);
  if (m1) setProtein = parseFloat(m1[1]); if (m4) setProtein = parseFloat(m4[1]);
  if (m2) setCarbs  = parseFloat(m2[1]); if (m5) setCarbs  = parseFloat(m5[1]);
  if (m3) setFat    = parseFloat(m3[1]); if (m6) setFat    = parseFloat(m6[1]);
  if (setProtein !== null || setCarbs !== null || setFat !== null) {
    const p = setProtein || 0, c = setCarbs || 0, f = setFat || 0;
    delete dietLog[today];
    dietLog[today] = [{
      mealType: 'snack',
      foods: [{
        name: '鎵嬪姩淇',
        amount: 1, unit: '浠?',
        kcal: Math.round(p * 4 + c * 4 + f * 9),
        protein: Math.round(p * 10) / 10,
        carbs: Math.round(c * 10) / 10,
        fat: Math.round(f * 10) / 10,
      }],
      time: new Date().toISOString()
    }];
    persistData();
    recalcTDEE();
    toast('宸插己鍒惰缃粖鏃ヨ惀鍏绘暟鎹?');
    return { logged: 'macro_set', skipped: [] };
  }

  // Parse water: "鍠濅簡1.5L姘? / "鍠濇按500ml" / "鍠濅簡1.5鍗? / "鎴戝枬姘翠簡" (default 250ml)
  const waterRe = /(?:鍠??':浜??')?\s*([\d.]+)\s*(鍗噟l|L|ml|ML|姣崌)/;
  const waterMatch = text.match(waterRe);
  if (waterMatch) {
    const val = parseFloat(waterMatch[1]);
    totalWaterMl = (waterMatch[2] === '鍗?' || waterMatch[2] === 'l' || waterMatch[2] === 'L') ? val * 1000 : val;
    waterDetected = true;
  } else if (/(?:鍠??':浜??姘磡鍠濇按|楗按閲弢姘存澂)/.test(text)) {
    // Mentioned drinking water without specific amount 鈥?default to 1 glass
    totalWaterMl = 250;
    waterDetected = true;
  }

  // Detect meal type
  let mealType = 'snack';
  if (/鏃╅|鏃╅キ|鏃╀笂/.test(text)) mealType = 'breakfast';
  else if (/鍗堥|鍗堥キ|涓|涓崍/.test(text)) mealType = 'lunch';
  else if (/鏅氶|鏅氶キ|鏅氫笂/.test(text)) mealType = 'dinner';

  // Parse food mentions 鈥?longest match first to avoid partial matching
  const sortedFoods = Object.keys(FOOD_DB).sort((a, b) => b.length - a.length);
  for (const foodName of sortedFoods) {
    if (!text.includes(foodName)) continue;
    let amount = FOOD_DB[foodName].defaultG;
    let matchedUnit = 'g';
    const esc = foodName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const afterMatch = text.match(new RegExp(esc + '\\s*([\\d.]+)\\s*(g|G|鍏媩涓獆鐗噟纰梶鏍箌鍖厊浠絴鏉瘄鍕?'));
    if (afterMatch) {
      amount = parseFloat(afterMatch[1]);
      matchedUnit = afterMatch[2];
    } else {
      const beforeMatch = text.match(new RegExp('([\\d.]+)\\s*(g|G|鍏媩涓獆浠絴纰梶鍧梶鐗噟鏉瘄琚媩鐩?\\s*(?:鐨?? + esc));
      if (beforeMatch) {
        amount = parseFloat(beforeMatch[1]);
        matchedUnit = beforeMatch[2];
      }
    }
    // Convert count units (涓?浠?纰?鏉?琚?etc.) to grams using the food's default serving
    let displayUnit = 'g';
    let displayAmount = amount;
    let ratio = amount / 100;
    if (/涓獆浠絴纰梶鍧梶鐗噟鏉瘄琚媩鐩抾鏍箌鍖厊寮爘鍙獆鏉鐩?.test(matchedUnit)) {
      displayUnit = matchedUnit;
      displayAmount = amount;
      ratio = (amount * FOOD_DB[foodName].defaultG) / 100;
    }
    matchedFoods.push({
      name: foodName,
      amount: Math.round(displayAmount * 10) / 10,
      unit: displayUnit,
      kcal: Math.round(FOOD_DB[foodName].kcal * ratio),
      protein: Math.round(FOOD_DB[foodName].protein * ratio * 10) / 10,
      carbs: Math.round(FOOD_DB[foodName].carbs * ratio * 10) / 10,
      fat: Math.round(FOOD_DB[foodName].fat * ratio * 10) / 10,
    });
  }

  // --- Fallback: FOOD_DB matched nothing, but text is clearly about eating ---
  // Skip entirely if only water was mentioned (waterDetected without food context)
  if (matchedFoods.length === 0 && !waterDetected) {
    const strongSignal = /鍚冧簡|鍚冪殑|鍚冮キ|鍚冪偣|鏃╅|鍗堥キ|鏅氶|鍔犻|闆堕|澶滃|澶栧崠|鐐归|鏉ヤ唤|鏉ョ|鍙|璁㈤|鍚冧釜|鍚冪|鍚冭彍/.test(text);
    const weakSignal = /[楗彍姹ょ儰鑲夌叜鐐掔偢钂告媽鐓嶿/.test(text) && text.length > 5;
    if (strongSignal || weakSignal) {
      // Detect portion count: "3涓?', "涓ょ", "涓€浠?', "2鍧?'
      let portionCount = 1;
      const portionMatch = text.match(/(\d+)[\s]*(涓獆浠絴纰梶鍧梶鐗噟寮爘鍙獆鏉鏍箌鐩抾琚媩鐩榺鏉瘄鐡?/);
      if (portionMatch) portionCount = parseInt(portionMatch[1]);

      // Estimate from fallback keywords (澶栧崠/闆堕/澶ч etc.)
      let fallbackKcal = 0;
      let fallbackName = '';
      for (const [kw, kcal] of Object.entries(FOOD_FALLBACK)) {
        if (text.includes(kw)) { fallbackKcal = kcal; fallbackName = kw; break; }
      }
      if (!fallbackKcal) {
        if (/闆堕|澶滃/.test(text)) { fallbackKcal = 250; fallbackName = '闆堕'; }
        else { fallbackKcal = 500; fallbackName = '姝ｉ'; }
      }

      matchedFoods.push({
        name: fallbackName,
        amount: portionCount,
        unit: '浠?',
        kcal: Math.round(fallbackKcal * portionCount),
        protein: Math.round(fallbackKcal * portionCount * 0.15 / 4 * 10) / 10,
        carbs: Math.round(fallbackKcal * portionCount * 0.5 / 4 * 10) / 10,
        fat: Math.round(fallbackKcal * portionCount * 0.3 / 9 * 10) / 10,
      });
    }
  }

  // --- Check for duplicates: skip only if same food + same meal type ---
  const todayExisting = dietLog[today] || [];
  const existingInThisMeal = new Set();
  todayExisting.forEach(entry => {
    if (entry.mealType === mealType) {
      (entry.foods || []).forEach(f => existingInThisMeal.add(f.name));
    }
  });

  const newFoods = matchedFoods.filter(f => !existingInThisMeal.has(f.name));
  const skippedFoods = matchedFoods.filter(f => existingInThisMeal.has(f.name));

  // Update dietLog (only new foods)
  if (newFoods.length > 0) {
    if (!dietLog[today]) dietLog[today] = [];
    dietLog[today].push({
      mealType: mealType,
      foods: newFoods,
      time: new Date().toISOString()
    });
  }

  // Update waterLog
  if (totalWaterMl > 0) {
    waterLog[today] = (waterLog[today] || 0) + totalWaterMl;
  }

  // Persist & refresh display
  if (newFoods.length > 0 || totalWaterMl > 0) {
    persistData();
    recalcTDEE();
    return { logged: true, skipped: skippedFoods.map(f => f.name) };
  }
  return { logged: false, skipped: [] };
}


async function sendChat() {
  const input = document.getElementById('chatInput');
  const text = input.value.trim();
  if (!text) return;

  input.value = '';
  addChatMsg(text, 'user');

  // Auto-log nutrition data from chat text
  const logResult = logNutritionFromChat(text);

  // 鈹€鈹€鈹€ Chat-based history editing: modify/delete weight records 鈹€鈹€鈹€
  let historyNote = '';

  // Parse relative dates: 鏄ㄥぉ, 鍓嶅ぉ
  function parseRelativeDate(word) {
    return parseChatDateLabel(word);
  }

  // Modify: 鎶?026-03-21浣撻噸鏀规垚83.0 / 淇敼鏄ㄥぉ浣撻噸涓?60鏂?  let m = text.match(/(?:淇敼|缂栬緫|鏇存敼|鏀箌鎶?\s*(\d{4}-\d{2}-\d{2}|鏄ㄥぉ|鍓嶅ぉ)\s*(?:鐨剕)浣撻噸\s*(?:鏀规垚?涓?|璁句负?|璋冧负?|璋冩暣涓?')\s*(\d{2,3}(?:\.\d)?')\s*(鏂kg|KG|鍏枻|鍗冨厠)?/);
  let editDate = m?.[1];
  let editValue = m?.[2];
  let editUnit = m?.[3];
  if (!m) {
    m = text.match(/(?:淇敼|缂栬緫|鏇存敼|鏀?\s*浣撻噸\s*(?:涓簗鎴恷鍒?\s*(\d{2,3}(?:\.\d)?')\s*(鏂kg|KG|鍏枻|鍗冨厠)?\s*[锛?']\s*(\d{4}-\d{2}-\d{2}|鏄ㄥぉ|鍓嶅ぉ)\s*[锛?']/);
    editValue = m?.[1];
    editUnit = m?.[2];
    editDate = m?.[3];
  }
  if (m) {
    let dateStr = editDate;
    if (dateStr === '鏄ㄥぉ' || dateStr === '鍓嶅ぉ') dateStr = parseRelativeDate(dateStr);
      if (dateStr && weightLog.find(r => r.date === dateStr)) {
        const val = normalizeWeightToKg(editValue, editUnit);
        const plausibility = validateWeightPlausibility(val, { date: dateStr, compareWithPrevious: false });
        if (plausibility.ok) {
          upsertWeightEntry(dateStr, val);
          refreshAllDerivedUI({ syncBackend: true });
          historyNote = `[绯荤粺锛氬凡淇敼 ${dateStr} 浣撻噸涓?${val.toFixed(1)} kg銆俔`;
          if (plausibility.severity === 'warn') {
            historyNote += `\n[绯荤粺锛氫綋閲嶈褰曟湁澶嶆牳鎻愰啋锛?{plausibility.reason} 璇锋俯鍜屾彁閱掔敤鎴风‘璁ゃ€俔`;
          }
        } else {
          historyNote = `[绯荤粺锛氱枒浼间綋閲嶆暟鎹紓甯革紝${plausibility.reason} 鏈慨鏀逛綋閲嶆棩蹇椼€傝鎻愰啋鐢ㄦ埛纭鍗曚綅鍜屾暟鍊笺€俔`;
        }
      }
  }

  // Delete: 鍒犻櫎2026-03-21鐨勮褰?/ 鍒犳帀鏄ㄥぉ浣撻噸
  if (!historyNote) {
    const dRe = /(?:鍒犻櫎|鍒犳帀|绉婚櫎|鍘绘帀)\s*(\d{4}-\d{2}-\d{2}|鏄ㄥぉ|鍓嶅ぉ)\s*(?:鐨剕)浣撻噸|璁板綍/;
    const dm = text.match(dRe);
    if (dm) {
      let dateStr = dm[1];
      if (dateStr === '鏄ㄥぉ' || dateStr === '鍓嶅ぉ') dateStr = parseRelativeDate(dateStr);
      if (dateStr) {
        const idx = weightLog.findIndex(r => r.date === dateStr);
        if (idx !== -1) {
          weightLog.splice(idx, 1);
          refreshAllDerivedUI({ syncBackend: true });
          historyNote = `[绯荤粺锛氬凡鍒犻櫎 ${dateStr} 鐨勪綋閲嶈褰曘€俔`;
        }
      }
    }
  }

  // Auto-log weight from chat: 浣撻噸81.5kg, 160鏂? 绉颁簡81.5, 浣撻噸娑ㄤ簡2鏂?  // (skip if a history edit was already performed)
  let weightVal = null;
  let weightDate = getTodayLocalDate();
  let weightDeltaKg = null;
  let weightDeltaMeta = null;
  let weightRejectNote = '';
  let immediateWeightReply = '';
  if (!historyNote) {
    weightDate = extractChatDateFromText(text, weightDate);

    const deltaInfo = parseWeightDeltaFromText(text);
    if (deltaInfo && !/(浣撻噸|绉伴噸|绉颁簡|绉?\s*(?:鏄瘄涓簗鍒??\s*[\d涓€浜屼笁鍥涗簲鍏竷鍏節鍗佷袱淇/.test(text)) {
      const baseWeight = getCurrentWeight();
      weightDeltaKg = deltaInfo.deltaKg;
      weightDeltaMeta = deltaInfo;
      weightVal = Math.round((baseWeight + deltaInfo.deltaKg) * 10) / 10;
    }

    if (weightVal === null) {
      const absoluteRe = /(?:(?:浣撻噸|绉伴噸|绉??':浜唡閲??|鏄?\s*(?:鏄瘄涓簗鍒??\s*(\d{2,3}(?:\.\d)?')\s*(鏂kg|KG|鍏枻|鍗冨厠)?|\b(\d{2,3}(?:\.\d)?')\s*(鏂kg|KG|鍏枻|鍗冨厠)\b)/i;
      const wm = text.match(absoluteRe);
      if (wm) {
        weightVal = normalizeWeightToKg(wm[1] || wm[3], wm[2] || wm[4]);
      }
    }

    if (weightVal !== null) {
      const plausibility = validateWeightPlausibility(weightVal, {
        date: weightDate,
        deltaKg: weightDeltaKg ?? undefined,
      });
      if (plausibility.ok) {
        upsertWeightEntry(weightDate, weightVal);
        refreshAllDerivedUI({ syncBackend: true });
        if (weightDeltaMeta) {
          immediateWeightReply = buildWeightUpdateReply(weightDeltaMeta, weightVal, weightDate, plausibility);
        }
        if (plausibility.severity === 'warn') {
          weightRejectNote = `[绯荤粺锛氫綋閲嶅凡璁板綍锛屼絾鏈夊鏍告彁閱掞細${plausibility.reason} 璇锋俯鍜屾彁閱掔敤鎴风‘璁わ紝鑻ヤ即闅忔诞鑲裤€佹皵鐭€佽兏闂风瓑鐥囩姸寤鸿鍜ㄨ鍖荤敓銆俔`;
        }
      } else {
        weightRejectNote = `[绯荤粺锛氱枒浼间綋閲嶆暟鎹紓甯革紝${plausibility.reason} 鏈啓鍏ヤ綋閲嶆棩蹇椼€傝鎻愰啋鐢ㄦ埛纭鍗曚綅鍜屾暟鍊笺€俔`;
        weightVal = null;
      }
    }
  }

  // Build system notes for AI context
  let systemNote = '';
  if (logResult && logResult.skipped && logResult.skipped.length > 0) {
    systemNote = `[绯荤粺锛氫綘鎻愬埌鐨?${logResult.skipped.join('銆?')} 浠婃棩宸茶褰曡繃浜嗭紝鏈噸澶嶆坊鍔犮€俔`;
  }
  if (weightVal) {
    const deltaText = weightDeltaMeta
      ? `鐢ㄦ埛璇翠綋閲?{weightDeltaMeta.changeWord}${weightDeltaMeta.amount}${weightDeltaMeta.unit}锛屽凡鎸?${Math.abs(weightDeltaKg).toFixed(1)}kg 鍙樺寲璁＄畻锛沗
      : '';
    systemNote = (systemNote ? systemNote + '\n' : '') + `[绯荤粺锛?{deltaText}宸茶褰?${weightDate} 浣撻噸 ${weightVal.toFixed(1)} kg銆傝鏄庣‘鍥炲簲鐢ㄦ埛锛氬凡鏇存柊浣撻噸璁板綍锛屽苟璇存槑鍗曟棩浣撻噸涓婂崌/涓嬮檷閫氬父鍏堢湅鐩愬垎銆佺⒊姘淬€侀ギ姘淬€佺潯鐪犲拰鎺掍究锛屽叧娉ㄨ繛缁秼鍔裤€俔`;
  }
  if (weightRejectNote) {
    systemNote = (systemNote ? systemNote + '\n' : '') + weightRejectNote;
  }
  if (historyNote) {
    systemNote = (systemNote ? systemNote + '\n' : '') + historyNote;
  }

  if (immediateWeightReply) {
    addChatMsg(immediateWeightReply, 'bot');
    return;
  }

  showTyping();

  // Build the same user context to send to the backend
  const userContext = buildUserContext();
  const augmentedMessage = systemNote ? systemNote + '\n' + text : text;

  try {
    // Try the local LangChain backend first
    const response = await fetch('http://localhost:8000/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        user_id: 'default',
        message: augmentedMessage,
        user_context: userContext,
        metrics: getCurrentProfilePayload()
      })
    });

    hideTyping();

    if (!response.ok) {
      throw new Error('Backend status ' + response.status);
    }

    const data = await response.json();
    const reply = data.reply || data.response;
    if (!reply) throw new Error('Empty response from backend');
    addChatMsg(reply.replace(/\n/g, '<br>'), 'bot');
    applyBackendAction(data.action);

  } catch (err) {
    hideTyping();
    console.warn('LangChain backend unavailable, using local fallback:', err.message);
    // Fallback to local response when backend is offline
    const localReply = getLocalResponse(text);
    addChatMsg(localReply, 'bot');
  }
}

/* 鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺?'
   DATA BACKUP
鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺愨晲鈺?*/
function getAllData() {
  const raw = localStorage.getItem(STORAGE_KEY);
  let saved = raw ? JSON.parse(raw) : {};
  return {
    version: '1.0.0',
    exportDate: new Date().toISOString(),
    state: state,
    weightLog: weightLog,
    waterLog: waterLog,
    dietLog: dietLog,
    storageData: saved
  };
}

function exportBackup() {
  try {
    const data = getAllData();
    const json = JSON.stringify(data, null, 2);
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `SlimTrack_Backup_${getTodayLocalDate()}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    toast('鉁?鏁版嵁宸插鍑哄埌 ' + a.download);
  } catch (err) {
    console.error('Export error:', err);
    toast('瀵煎嚭澶辫触锛岃閲嶈瘯');
  }
}

function importBackup(event) {
  const file = event.target.files[0];
  if (!file) return;

  const reader = new FileReader();
  reader.onload = function(e) {
    try {
      const data = JSON.parse(e.target.result);

      // Validate
      if (!data.state || !data.weightLog) {
        toast('鉂?鏃犳晥鐨勫浠芥枃浠舵牸寮?');
        return;
      }

      // Restore
      if (data.state && typeof data.state === 'object') {
        Object.assign(state, data.state);
      }
      if (Array.isArray(data.weightLog)) {
        weightLog.splice(0, weightLog.length, ...data.weightLog);
      }
      if (data.waterLog && typeof data.waterLog === 'object') {
        waterLog = data.waterLog;
      } else if (data.storageData?.waterLog && typeof data.storageData.waterLog === 'object') {
        waterLog = data.storageData.waterLog;
      } else {
        waterLog = {};
      }
      if (data.dietLog && typeof data.dietLog === 'object') {
        dietLog = data.dietLog;
      } else if (data.storageData?.dietLog && typeof data.storageData.dietLog === 'object') {
        dietLog = data.storageData.dietLog;
      } else {
        dietLog = {};
      }

      // Write to localStorage
      if (data.storageData && typeof data.storageData === 'object') {
        data.storageData.state = state;
        data.storageData.weightLog = weightLog;
        data.storageData.waterLog = waterLog;
        data.storageData.dietLog = dietLog;
      }
      persistData();

      refreshAllDerivedUI({ syncBackend: true });

      toast('鉁?鏁版嵁鎭㈠鎴愬姛锛佸叡 ' + data.weightLog.length + ' 鏉′綋閲嶈褰?');
    } catch (err) {
      console.error('Import error:', err);
      toast('鉂?瀵煎叆澶辫触锛屾枃浠舵牸寮忔湁璇?');
    }
  };
  reader.readAsText(file);
  event.target.value = '';
}

function clearAllData() {
  const firstConfirm = window.confirm('杩欎細娓呴櫎褰撳墠娴忚鍣ㄩ噷鐨勬。妗堛€佷綋閲嶈褰曘€侀ギ椋熻褰曘€侀ギ姘磋褰曞拰鎶ュ憡缂撳瓨銆傛鎿嶄綔涓嶅彲鎾ら攢锛岀‘瀹氱户缁悧锛?');
  if (!firstConfirm) return;
  const secondConfirm = window.confirm('璇峰啀娆＄‘璁わ細娓呴櫎鍚庝細鍥炲埌鍒濆璁剧疆椤碉紝Demo 鍦烘櫙銆佷笓灞炴姤鍛婄紦瀛樺拰鏈湴鑱婂ぉ灏哄璁剧疆涔熶細琚竻绌恒€傜‘瀹氬交搴曢噸缃悧锛?');
  if (!secondConfirm) return;

  localStorage.removeItem(STORAGE_KEY);
  resetToEmptyState({ syncBackend: true, clearChatLayout: true });

  showInitialOnboarding();
  persistData();
  toast('宸叉竻绌烘墍鏈夋暟鎹紱闇€瑕佹紨绀烘椂璇风偣鍑?Demo 鍦烘櫙');
}


/* 鈹€鈹€鈹€ DOM READY INIT 鈹€鈹€鈹€ */
document.addEventListener('DOMContentLoaded', function() {
  const hasSavedData = loadPersistedData();
  rebuildPredChart();
  syncProfileForm();
  syncOnboardingForm();

  const navAvatar = document.getElementById('navAvatar');
  if (navAvatar) {
    navAvatar.addEventListener('click', () => openOnboarding(1));
  }

  // Init meal plan (diet page)
  const firstDayTab = document.querySelector('.day-tab');
  if (firstDayTab) switchDay(0, firstDayTab);

  // Init exercise detail panel
  const exPanel = document.getElementById('exDetailPanel');
  if (exPanel) {
    const fakeEvent = { currentTarget: document.querySelector('.day-cal-card') };
    if (fakeEvent.currentTarget) {
      document.querySelectorAll('.day-cal-card').forEach(c => c.classList.remove('active-day'));
      fakeEvent.currentTarget.classList.add('active-day');
    }
    const d = exDetails['mon'];
    exPanel.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:12px;flex-wrap:wrap;">
        <div style="font-size:15px;font-weight:600;color:${d.color};">${d.title}</div>
        <span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:${d.color}18;color:${d.color};">${d.duration}</span>
        <span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:var(--surface2);color:var(--text2);">绾?${d.kcal} kcal</span>
        <span style="padding:3px 10px;border-radius:20px;font-size:11px;background:var(--surface2);color:var(--text2);">蹇冪巼 ${d.hr}</span>
      </div>
      <div style="font-size:13px;color:var(--text2);line-height:1.6;margin-bottom:12px;">${d.desc}</div>
      <div style="display:flex;flex-direction:column;gap:6px;">
        ${d.steps.map((s,i) => `<div style="display:flex;gap:10px;align-items:flex-start;padding:8px 12px;background:white;border-radius:8px;font-size:13px;color:var(--text2);">
          <span style="color:${d.color};font-weight:600;min-width:18px;">${i+1}.</span><span>${s}</span>
        </div>`).join('')}
      </div>
    `;
  }

  // Reset today's nutrition data
  document.getElementById('resetTodayBtn').addEventListener('click', function() {
    if (confirm('纭畾瑕侀噸缃粖鏃ヨ惀鍏绘憚鍏ユ暟鎹悧锛?')) {
      const today = getTodayLocalDate();
      delete dietLog[today];
      delete waterLog[today];
      persistData();
      recalcTDEE();
      queueProfileSync();
      toast('宸查噸缃粖鏃ヨ惀鍏绘暟鎹?');
    }
  });

  // Safe derived-state update
  refreshAllDerivedUI({ persist: false, resetReport: false });
  document.getElementById('dateInput').value = getTodayLocalDate();
  if (!hasSavedData || document.getElementById('onboarding').style.display !== 'none') {
    showInitialOnboarding();
  } else {
    suppressOnboardingPersist = false;
  }
  persistData();
});

