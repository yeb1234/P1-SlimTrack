/* ═══════════════════════════════════════
   RESILIENCE · 请求超时 + 全局错误兜底
   原先 15 处 fetch 只有 2 处带超时，其余在服务端卡住时会一直挂着；
   JS 抛错也没有任何提示，页面静默失效。
═══════════════════════════════════════ */
(function initResilience() {
  const DEFAULT_TIMEOUT_MS = 15000;
  const nativeFetch = window.fetch.bind(window);

  // 没有显式 signal 的请求，超时自动中止。
  // 聊天和报告自己带更长的 signal（60–260s），不会被这里覆盖。
  window.fetch = function patchedFetch(input, init) {
    const opts = init || {};
    if (opts.signal) return nativeFetch(input, opts);

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
    return nativeFetch(input, { ...opts, signal: controller.signal })
      .finally(() => clearTimeout(timer));
  };

  // 出错只记控制台；不再弹提示条。
  // 这类提示多来自可自愈的异步请求或浏览器资源事件，用户看到「遇到一点问题」
  // 却找不到问题在哪，反而像是产品坏了。排查信息保留在 console 里。
  function notice(kind, detail) {
    console.error('[client:' + kind + ']', detail);
  }

  window.addEventListener('error', function (e) {
    notice('error', e.message || (e.target && e.target.src) || 'unknown');
  });

  window.addEventListener('unhandledrejection', function (e) {
    const reason = e.reason;
    // 主动取消是正常流程，不算故障
    if (reason && (reason.name === 'AbortError' || String(reason).indexOf('aborted') >= 0)) return;
    notice('rejection', (reason && reason.message) || String(reason));
  });
})();

/* ─── STATE ─── */
const state = {
  name: '',
  gender: '男',
  weight: null,
  goalWeight: null,
  height: null,
  age: null,
  activityIdx: 1, // 0=久坐, 1=极少, 2=轻度, 3=中度, 4=活跃, 5=非常活跃, 6=高强度
  speedIdx: 1, // 0=极温和, 1=温和, 2=标准, 3=积极, 4=强化
  exercisePreferences: [],
  productPreferences: [],
  dietaryPreferences: '',
  favoriteFoods: '',
  foodDislikes: '',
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
// 报告缓存按“当天”有效：同一天内刷新 / 切回报告页直接复用，不重新生成；跨天自动失效。
function reportCacheKey() {
  return REPORT_CACHE_KEY + '.' + getApiUserId();
}

// ─── 饮水 / 饮食日志 ───
let waterLog = {};   // { 'YYYY-MM-DD': ml }
let dietLog = {};    // { 'YYYY-MM-DD': [{ meal:'breakfast', foods:[...], kcal:0 }] }
let sleepLog = {};   // { 'YYYY-MM-DD': { hours, quality, bed_time, wake_time } }
let onboardingDraftSnapshot = null;
let suppressOnboardingPersist = false;
let onboardingResetOnFinish = false;

const EMPTY_STATE_TEMPLATE = Object.freeze({
  name: '',
  gender: '男',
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
  foodDislikes: '',
  cautionNotes: '',
  manualDailyIntake: null,
  hasOldGoal: false,
  hasManualGoalOverride: false,
  waterGoal: 2000,
  isEmptyProfile: true,
});

/* ═══════════════════════════════════════
   DEMO DATA BUILDERS · 两份演示数据共用
   日期全部相对“今天”生成，演示不会过期
═══════════════════════════════════════ */
function demoFood(name, amount, unit, kcal, protein, carbs, fat) {
  return { name, amount, unit, kcal, protein, carbs, fat };
}
function demoFoods(rows) {
  return rows.map((r) => demoFood(...r));
}
function demoMeal(date, mealType, foods, hour) {
  return {
    mealType,
    foods: demoFoods(foods),
    time: `${date}T${String(hour).padStart(2, '0')}:00:00+08:00`,
  };
}
function demoLogDays(days, buildDay) {
  const out = {};
  for (let ago = days - 1; ago >= 0; ago--) {
    const date = getRelativeLocalDate(-ago);
    out[date] = buildDay(ago, date);
  }
  return out;
}
function demoWeeklyWeights(values) {
  const n = values.length;
  return values.map((w, i) => ({ date: getRelativeLocalDate(-(n - 1 - i) * 7), w }));
}

// Demo weight stories are the source of truth. Keeping the values here means
// a demo reload and a page reload both rebuild the same shape instead of
// inheriting whatever dates happened to be saved last week.
const DEMO_WEIGHT_SERIES = {
  demo1: [96.8, 96.1, 95.2, 94.4, 93.8, 93.0, 92.4, 91.2, 90.6, 89.4,
          88.6, 87.9, 86.8, 85.9, 84.7, 83.6, 82.1, 80.2, 79.1, 78.6],
  demo2: [83.6, 83.4, 83.8, 83.3, 83.5, 83.2, 83.6, 83.1, 83.0, 82.8],
};

function buildDemoWeightLog(demoId) {
  const values = DEMO_WEIGHT_SERIES[demoId] || DEMO_WEIGHT_SERIES.demo1;
  return demoWeeklyWeights(values);
}

function shiftLocalDate(dateStr, deltaDays) {
  const date = new Date(`${dateStr}T12:00:00`);
  if (Number.isNaN(date.getTime())) return dateStr;
  date.setDate(date.getDate() + deltaDays);
  return formatLocalDate(date);
}

// A demo is a rolling sample. If it was loaded days ago, its last weight is
// also days ago, which leaves the actual line short of today while the
// prediction line continues into the future. Rebase the saved demo history
// whenever the demo is reopened so "nearby" weights are near today again.
function shiftWeightLogToToday(log) {
  if (!Array.isArray(log) || !log.length) return false;
  const today = getTodayLocalDate();
  const last = log[log.length - 1];
  if (!last || !last.date || last.date >= today) return false;
  const lastDate = new Date(`${last.date}T12:00:00`);
  const todayDate = new Date(`${today}T12:00:00`);
  if (Number.isNaN(lastDate.getTime()) || Number.isNaN(todayDate.getTime())) return false;
  const deltaDays = Math.round((todayDate - lastDate) / 86400000);
  if (deltaDays <= 0) return false;
  log.forEach((row) => {
    if (row && row.date) row.date = shiftLocalDate(row.date, deltaDays);
  });
  log.sort((a, b) => a.date.localeCompare(b.date));
  return true;
}

function refreshDemoWeightWindow(demoId = getDemoFlag()) {
  if (demoId !== 'true' && demoId !== 'demo1' && demoId !== 'demo2') return false;
  if (!weightLog.length) {
    weightLog.push(...buildDemoWeightLog(demoId === 'demo2' ? 'demo2' : 'demo1'));
    normalizeWeightLog();
    return true;
  }
  if (!shiftWeightLogToToday(weightLog)) return false;
  normalizeWeightLog();
  return true;
}
function demoIsWeekend(date) {
  const day = new Date(`${date}T12:00:00`).getDay();
  return day === 0 || day === 6;
}
function demoDietLog(menus, days = 14) {
  return demoLogDays(days, (ago, date) => {
    const menu = menus[ago % menus.length];
    return menu.map((meal) => demoMeal(date, meal.type, meal.foods, meal.hour));
  });
}

const DEMO1_DAY_A = [
  { type: 'breakfast', hour: 8, foods: [
    ['鸡蛋', 2, '个', 155, 13, 1.1, 11],
    ['燕麦', 50, 'g', 195, 8.5, 33.2, 3.5],
    ['牛奶', 250, 'ml', 135, 7.5, 12.5, 8],
  ]},
  { type: 'lunch', hour: 12, foods: [
    ['鸡胸肉', 180, 'g', 301, 55.8, 0, 6.5],
    ['米饭', 120, 'g', 139, 3.1, 31.1, 0.4],
    ['西兰花', 250, 'g', 85, 7, 16.5, 1],
    ['橄榄油', 5, 'ml', 45, 0, 0, 5],
  ]},
  { type: 'snack', hour: 16, foods: [
    ['无糖酸奶', 200, 'g', 120, 7, 12, 3],
    ['ffit8蛋白棒', 1, '根', 180, 15, 18, 6],
  ]},
  { type: 'dinner', hour: 19, foods: [
    ['豆腐', 200, 'g', 152, 16, 4, 8.4],
    ['鱼', 160, 'g', 160, 28.8, 0, 4.8],
    ['红薯', 120, 'g', 103, 1.9, 24.1, 0.1],
  ]},
];

const DEMO1_DAY_B = [
  { type: 'breakfast', hour: 8, foods: [
    ['全麦面包', 2, '片', 260, 8, 46, 4],
    ['鸡蛋', 2, '个', 155, 13, 1.1, 11],
    ['无糖豆浆', 300, 'ml', 78, 6, 2.4, 4.2],
  ]},
  { type: 'lunch', hour: 12, foods: [
    ['牛肉', 150, 'g', 188, 30.3, 0.3, 6.8],
    ['米饭', 200, 'g', 232, 5.2, 52, 0.6],
    ['西兰花', 200, 'g', 68, 5.6, 13.2, 0.8],
    ['橄榄油', 5, 'ml', 45, 0, 0, 5],
  ]},
  { type: 'snack', hour: 16, foods: [
    ['无糖酸奶', 200, 'g', 120, 7, 12, 3],
    ['混合坚果', 20, 'g', 120, 2, 4, 10],
    ['蛋白粉', 30, 'g', 120, 24, 3, 1],
  ]},
  { type: 'dinner', hour: 19, foods: [
    ['虾仁', 150, 'g', 126, 27, 3, 0.9],
    ['豆腐', 150, 'g', 114, 12, 3, 6.3],
    ['玉米', 150, 'g', 144, 5.1, 28.5, 1.8],
    ['炒时蔬', 200, 'g', 50, 3, 8, 4],
  ]},
];

const DEMO2_DAY_A = [
  { type: 'breakfast', hour: 8, foods: [
    ['鸡蛋', 1, '个', 78, 6.5, 0.6, 5.5],
    ['牛奶', 250, 'ml', 135, 7.5, 12.5, 8],
    ['全麦吐司', 1, '片', 130, 4, 23, 2],
  ]},
  { type: 'lunch', hour: 12, foods: [
    ['米饭', 220, 'g', 255, 5.7, 57, 0.7],
    ['鸡胸肉', 90, 'g', 150, 27.9, 0, 3.2],
    ['橄榄油', 12, 'ml', 108, 0, 0, 12],
    ['炒青菜', 200, 'g', 50, 3, 8, 4],
  ]},
  { type: 'snack', hour: 16, foods: [
    ['奶茶', 1, '杯', 420, 5, 68, 14],
    ['蛋白棒', 1, '根', 210, 12, 24, 8],
  ]},
  { type: 'dinner', hour: 19, foods: [
    ['米饭', 180, 'g', 209, 4.7, 46.6, 0.5],
    ['豆腐', 120, 'g', 91, 9.6, 2.4, 5],
    ['橄榄油', 15, 'ml', 135, 0, 0, 15],
    ['炒青菜', 200, 'g', 50, 3, 8, 4],
  ]},
];

const DEMO2_DAY_B = [
  { type: 'breakfast', hour: 8, foods: [
    ['包子', 1, '个', 220, 6, 38, 4],
    ['无糖豆浆', 300, 'ml', 78, 6, 2.4, 4.2],
  ]},
  { type: 'lunch', hour: 12, foods: [
    ['牛肉面', 1, '碗', 480, 20, 70, 12],
    ['凉拌黄瓜', 100, 'g', 16, 0.8, 3, 0.2],
  ]},
  { type: 'snack', hour: 16, foods: [
    ['奶茶', 1, '杯', 420, 5, 68, 14],
    ['蛋糕', 1, '块', 350, 4, 45, 17],
  ]},
  { type: 'dinner', hour: 20, foods: [
    ['外卖麻辣烫', 1, '份', 650, 25, 60, 30],
  ]},
];

function getDemoScenarioData() {
  const demo1WaterLog = demoLogDays(14, (ago) => [2400, 2500, 2300, 2600, 2450][ago % 5]);
  const demo1SleepLog = demoLogDays(14, (ago, date) => {
    const weekend = demoIsWeekend(date);
    const hours = weekend ? 8.1 : [7.4, 7.6, 7.2, 7.8, 7.5][ago % 5];
    return {
      hours,
      quality: hours >= 7.4 ? 'good' : 'fair',
      bed_time: weekend ? '23:40' : '23:10',
      wake_time: weekend ? '07:50' : '06:50',
    };
  });
  const demo1DietLog = demoDietLog([DEMO1_DAY_A, DEMO1_DAY_B]);

  return {
    state: {
      name: '陈明',
      gender: '男',
      weight: 78.6,
      goalWeight: 72.0,
      height: 176,
      age: 34,
      activityIdx: 3,
      speedIdx: 2,
      exercisePreferences: ['有氧', '力量', '骑行'],
      productPreferences: ['ffit8', '鲨鱼菲特', 'Optislim', '薄荷健康'],
      dietaryPreferences: '工作日午餐多外卖，晚餐希望清淡；不喜欢太甜的代餐',
      favoriteFoods: '鸡胸肉、牛肉、鸡蛋、豆腐、红薯、西兰花、无糖酸奶',
      foodDislikes: '三文鱼，香菜，苦瓜',
      cautionNotes: '大体重阶段先避免高冲击跑跳；工作日久坐，注意晚间暴食和补水不足；如出现连续快速涨重、浮肿、气短，先复核记录并及时就医。',
      manualDailyIntake: 1850,
      hasOldGoal: true,
      waterGoal: 2400,
      isEmptyProfile: false
    },
    weightLog: buildDemoWeightLog('demo1'),
    waterLog: demo1WaterLog,
    sleepLog: demo1SleepLog,
    dietLog: demo1DietLog
  };
}

function getDemoScenarioData2() {
  const demo2WaterLog = demoLogDays(14, (ago) => [1300, 1100, 1500, 900, 1200][ago % 5]);
  const demo2SleepLog = demoLogDays(14, (ago, date) => {
    const weekend = demoIsWeekend(date);
    const hours = weekend ? 7.2 : [6.2, 5.8, 6.5, 5.5, 6.0][ago % 5];
    return {
      hours,
      quality: hours >= 6.5 ? 'fair' : 'poor',
      bed_time: weekend ? '00:30' : '01:00',
      wake_time: '07:00',
    };
  });
  const demo2DietLog = demoDietLog([DEMO2_DAY_A, DEMO2_DAY_B]);

  return {
    state: {
      name: '李娜',
      gender: '女',
      weight: 82.8,
      goalWeight: 68.0,
      height: 165,
      age: 31,
      activityIdx: 1,
      speedIdx: 2,
      exercisePreferences: ['有氧', '瑜伽'],
      productPreferences: ['WonderLab', '鲨鱼菲特', '薄荷健康'],
      dietaryPreferences: '工作日压力大，经常外卖；喜欢奶茶和甜口零食，晚餐容易吃多；不太能接受太粉感的代餐',
      favoriteFoods: '米饭、面条、奶茶、鸡肉、鸡蛋、番茄、酸奶',
      foodDislikes: '三文鱼，苦瓜',
      cautionNotes: '两个月体重几乎没有下降，先复核热量记录准确性、周末饮食、饮料热量和运动频率；避免用极低热量报复性节食。',
      manualDailyIntake: 1650,
      hasOldGoal: true,
      hasManualGoalOverride: true,
      waterGoal: 2200,
      isEmptyProfile: false
    },
    weightLog: buildDemoWeightLog('demo2'),
    waterLog: demo2WaterLog,
    sleepLog: demo2SleepLog,
    dietLog: demo2DietLog
  };
}

function applyDataSnapshot(snapshot, options = {}) {
  Object.assign(state, snapshot.state || {});
  if (Array.isArray(snapshot.weightLog)) {
    weightLog.splice(0, weightLog.length, ...snapshot.weightLog);
  }

  // Keep the full history. Demo data is generated relative to today, so there
  // is no need to collapse every series onto a single date.
  const srcWater = snapshot.waterLog && typeof snapshot.waterLog === 'object' ? snapshot.waterLog : {};
  const srcDiet = snapshot.dietLog && typeof snapshot.dietLog === 'object' ? snapshot.dietLog : {};
  const srcSleep = snapshot.sleepLog && typeof snapshot.sleepLog === 'object' ? snapshot.sleepLog : {};

  waterLog = { ...srcWater };
  dietLog = { ...srcDiet };
  sleepLog = { ...srcSleep };

  if (options.closeOnboarding !== false) {
    document.getElementById('onboarding').style.display = 'none';
  }
  refreshAllDerivedUI({
    syncBackend: options.syncBackend !== false,
    resetReport: options.resetReport !== false,
    persist: options.persist !== false
  });
}

function showDemoLoadedChat(demoId) {
  const chatMessages = document.getElementById('chatMessages');
  if (!chatMessages) return;
  if (demoId === 'demo2') {
    chatMessages.innerHTML = `
      <div class="chat-msg bot">
        李娜的示例已经载入：两个月从 83.6kg 到 82.8kg，基本没动。饮水偏少，奶茶、外卖和运动量也都能对得上。<br><br>
        可以接着问：<br>
        • 为什么我两个月没怎么瘦<br>
        • 帮我找出体重卡住的主要原因<br>
        • 给我一份不极端、能重新开始的计划<br>
        • 生成一份健康报告看看问题在哪
        <span class="time">刚刚</span>
      </div>`;
  } else {
    chatMessages.innerHTML = `
      <div class="chat-msg bot">
        陈明的示例已经载入：96.8kg → 78.6kg，20 周降了 18.2kg。记录比较完整，适合看长期趋势。<br><br>
        可以接着问：<br>
        • 根据我这几个月的数据，帮我总结为什么瘦下来了<br>
        • 今天体重涨了2斤，要不要担心<br>
        • 给我一份下周的饮食和运动安排<br>
        • 生成一份适合给教练看的健康报告
        <span class="time">刚刚</span>
      </div>`;
  }
}

function loadDemoQuick(which) {
  // 首页「演示数据」一键入口：跳过确认弹窗，载入后直接回到概览
  if (which === 'demo2') return loadDemoScenario2({ skipConfirm: true });
  return loadDemoScenario({ skipConfirm: true });
}

function startDemoFromOnboarding(which) {
  // 欢迎页第 3/4 条：先关掉引导，再载入演示数据
  try { skipOnboarding(); } catch (e) {}
  return loadDemoQuick(which);
}

async function loadDemoScenario(opts) {
  if (!(opts && opts.skipConfirm)) {
    const ok = confirm('载入陈明的减重示例会覆盖当前浏览器里的本地数据。建议先导出备份。确定继续吗？');
    if (!ok) return;
  }
  return applyDemoScenarioToAccount(getDemoScenarioData(), 'demo1');
}

async function loadDemoScenario2(opts) {
  if (!(opts && opts.skipConfirm)) {
    const ok = confirm('载入李娜的平台期示例会覆盖当前浏览器里的本地数据。建议先导出备份。确定继续吗？');
    if (!ok) return;
  }
  return applyDemoScenarioToAccount(getDemoScenarioData2(), 'demo2');
}

// 统一路径：写本地 →（已登录）写云端 → 重载页面。
// 后端场景库（glp1 / cgm / recomp / sleep_stress）走的是「POST load + reload」，
// 这里让 Demo1/2 走同一条渲染路径。热替换（applyDataSnapshot 不重载）会让图表、
// 报告、里程碑停留在旧数据上，页面看起来像「两个版本」。
async function applyDemoScenarioToAccount(snapshot, demoId) {
  applyDataSnapshot(snapshot, { syncBackend: false, resetReport: true, persist: true });
  setDemoFlag(demoId);
  // The snapshot is generated relative to today; this no-ops on the first
  // click and repairs a stale local cache if one is still around.
  refreshDemoWeightWindow(demoId);

  if (authState.token) {
    try {
      await syncProfileToBackend({ silent: true });
      await restoreBackupToBackend({
        weightLog: weightLog, waterLog: waterLog, dietLog: dietLog, sleepLog: sleepLog
      });
    } catch (err) {
      console.warn('Demo server sync failed:', err.message);
      alert('演示数据已载入本地，但写入云端失败：' + err.message + '\n刷新后会被云端旧数据覆盖，请先确认后端在运行。');
      return;
    }
  }

  const meta = demoId === 'demo2'
    ? { scenario: 'plateau_low_score', start_weight_kg: 83.6, current_weight_kg: 82.8, goal_weight_kg: 68.0 }
    : { scenario: 'success_weight_loss', start_weight_kg: 96.8, current_weight_kg: 78.6, goal_weight_kg: 72.0 };
  try { await appendStructuredEvent('demo_loaded', { demo_id: demoId, ...meta }); } catch (e) {}

  try { sessionStorage.setItem('slimtrack.demo.pendingChat', demoId); } catch (e) {}
  toast(demoId === 'demo2' ? '已切换到李娜的示例' : '已切换到陈明的示例');
  showPage('dashboard', true);
  setTimeout(() => location.reload(), 800);
}

// reload 之后再补演示对话开场白（热替换时不重载，这段不生效是正常的）。
function replayPendingDemoChat() {
  let pending = null;
  try { pending = sessionStorage.getItem('slimtrack.demo.pendingChat'); } catch (e) {}
  if (!pending) return;
  try { sessionStorage.removeItem('slimtrack.demo.pendingChat'); } catch (e) {}
  setTimeout(() => { try { showDemoLoadedChat(pending); } catch (e) {} }, 260);
}

function persistData() {
  localStorage.setItem(storageKey(), JSON.stringify({
    state,
    weightLog,
    waterLog,
    dietLog,
    sleepLog,
    onboardingDone: suppressOnboardingPersist ? false : document.getElementById('onboarding').style.display === 'none'
  }));
}

function loadPersistedData() {
  let raw = localStorage.getItem(storageKey());
  if (!raw && getApiUserId() === 'default') {
    // 旧版本只有一个共享 key；把演示账号的历史数据接过来（只迁移未登录场景，
    // 已登录账号不应继承别人的数据）。
    const legacy = localStorage.getItem(STORAGE_KEY);
    if (legacy) {
      raw = legacy;
      try { localStorage.setItem(storageKey(), legacy); } catch (e) {}
    }
  }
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
    if (parsed.sleepLog && typeof parsed.sleepLog === 'object') {
      sleepLog = parsed.sleepLog;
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
  return ['久坐不动', '极少活动', '轻度活动', '中等活动', '活跃生活', '非常活跃', '高强度训练'][idx] || '轻度活动';
}

function getSpeedLabel(idx) {
  return ['极温和', '温和', '标准', '积极', '强化'][idx] || '标准';
}

function getBmiMeta(bmiVal) {
  // 空数据 / 只填了一半时 BMI 可能是 NaN 或 0；NaN 会让后面三个比较全部为 false，
  // 直接落到「肥胖」，把没填资料的访客标成肥胖。这里先兜住无效值。
  if (!Number.isFinite(bmiVal) || bmiVal <= 0) return { label: '待填写', cls: 'neutral' };
  if (bmiVal < 18.5) return { label: '偏瘦', cls: 'neutral' };
  if (bmiVal < 24) return { label: '正常', cls: 'good' };
  if (bmiVal < 28) return { label: '轻度超重', cls: 'warn' };
  return { label: '肥胖', cls: 'bad' };
}

function getWeeklyLossDisplay() {
  if (weightLog.length < 2) return { value: 0, cls: 'neutral', text: '记录不足，继续追踪' };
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
      text: weeklyLoss >= target ? '按计划在走' : '比目标慢一点'
    };
  }
  if (weeklyLoss < 0) return { value: weeklyLoss, cls: 'bad', text: '比上周重了' };
  return { value: 0, cls: 'neutral', text: '和上周差不多' };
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
  if (label === '今天') return getTodayLocalDate();
  if (label === '昨天') return getRelativeLocalDate(-1);
  if (label === '前天') return getRelativeLocalDate(-2);
  if (label === '明天') return getRelativeLocalDate(1);
  return null;
}

function extractChatDateFromText(text, defaultDate = getTodayLocalDate()) {
  const label = text.match(/今天|明天|昨天|前天/)?.[0];
  if (label) return parseChatDateLabel(label) || defaultDate;

  const fullDate = text.match(/(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?/);
  if (fullDate) return makeLocalDateString(fullDate[1], fullDate[2], fullDate[3]) || defaultDate;

  const monthDate = text.match(/(\d{1,2})月(\d{1,2})(?:号|日)?/);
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
  const kg = normalizedUnit === '斤' ? num / 2 : num;
  return Math.round(kg * 10) / 10;
}

function parseChineseNumber(raw) {
  const text = String(raw || '').trim();
  if (!text) return null;
  if (/^\d+(?:\.\d+)?$/.test(text)) return parseFloat(text);
  if (text === '半') return 0.5;
  const normalized = text
    .replace(/两/g, '二')
    .replace(/俩/g, '二')
    .replace(/點/g, '.')
    .replace(/点/g, '.');
  if (/^[一二三四五六七八九十百千万零.半]+$/.test(normalized) === false) return null;

  if (normalized.includes('.')) {
    const [intPartRaw, fracPartRaw] = normalized.split('.');
    const intPart = intPartRaw ? parseChineseNumber(intPartRaw) : 0;
    if (intPart === null) return null;
    let fracDigits = '';
    for (const ch of fracPartRaw) {
      if (ch === '半') {
        fracDigits += '5';
      } else {
        const map = { 零:'0', 一:'1', 二:'2', 三:'3', 四:'4', 五:'5', 六:'6', 七:'7', 八:'8', 九:'9' };
        if (!(ch in map)) return null;
        fracDigits += map[ch];
      }
    }
    return parseFloat(`${intPart}.${fracDigits}`);
  }

  const digitMap = { 零:0, 一:1, 二:2, 三:3, 四:4, 五:5, 六:6, 七:7, 八:8, 九:9 };
  const unitMap = { 十:10, 百:100, 千:1000, 万:10000 };
  let total = 0;
  let section = 0;
  let number = 0;

  for (const ch of normalized) {
    if (ch === '半') {
      number += 0.5;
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
  const deltaRe = /(?:体重|称重|称了|称|最近|这两天|这几天|今天|昨天)?[^0-9一二三四五六七八九十两俩半零]{0,8}?(涨了?|涨|上升了?|增加了?|增了?|多了?|胖了?|重了?|瘦了?|轻了?|掉了?|掉|降了?|下降了?|减少了?|减了?)\s*([零一二三四五六七八九十百千万两俩半\d]+(?:[点\.][零一二三四五六七八九十两俩半\d]+)?)\s*(斤|kg|KG|公斤|千克)\s*(半)?/;
  const match = String(text || '').match(deltaRe);
  if (!match) return null;
  const changeWord = match[1];
  let amount = parseLocalizedWeightNumber(match[2]);
  if (!Number.isFinite(amount)) return null;
  if (match[4]) amount += 0.5;
  const unit = match[3];
  const deltaKg = normalizeWeightToKg(amount, unit);
  if (!Number.isFinite(deltaKg)) return null;
  const sign = /瘦|轻|掉|降|下降|减少|减/.test(changeWord) ? -1 : 1;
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

  // 服务器回传的 caution_notes 可能已含多次同步拼接的历史内容；按分句拆开再做
  // Set 去重，避免每次保存都把同一段建议重复追加。
  if (state.cautionNotes) {
    String(state.cautionNotes)
      .split(/[；;]/)
      .map((note) => note.trim())
      .filter(Boolean)
      .forEach((note) => notes.push(note));
  }
  if (bmi >= 28) {
    notes.push('BMI >= 28：运动建议优先低冲击项目，如快走、骑行、游泳、椭圆机；暂缓跑步、跳绳和高跳跃 HIIT。');
  } else if (bmi >= 24) {
    notes.push('BMI 处于超重区间：建议有氧结合力量训练，优先稳定执行，不追求极端热量赤字。');
  }
  if (weeklyLoss >= 0.8) {
    notes.push('当前减重速度目标偏积极：需关注疲劳、睡眠、饥饿感和蛋白质摄入，不建议低于 1200 kcal/天。');
  }
  if (/乳糖|牛奶|奶/.test(dietary)) {
    notes.push('饮食偏好提到乳糖/奶类相关限制：推荐产品时优先提醒查看乳糖、奶源和配料表。');
  }
  if (/海鲜|虾|鱼|过敏/.test(dietary)) {
    notes.push('饮食偏好提到海鲜或过敏风险：涉及鱼虾、鱼油、海产品补剂时必须先提醒确认过敏情况。');
  }
  if (/不吃辣|少辣|胃|肠/.test(dietary)) {
    notes.push('饮食偏好提到口味或肠胃限制：外卖建议优先清汤、少辣、少油，避免重口味刺激。');
  }
  if (!prodPrefs.length) {
    notes.push('用户未设置产品喜好：推荐产品前先询问预算、口味、是否接受代餐和是否有过敏/禁忌。');
  }
  if (prodPrefs.includes('艾多美')) {
    notes.push('用户偏好艾多美：只按营养支持表达，不承诺治疗、免疫治疗或直接减脂效果。');
  }
  if (prodPrefs.includes('OPTIFAST') || prodPrefs.includes('Optislim')) {
    notes.push('用户偏好海外 VLCD 代餐：建议作为短期一餐替换或结构化方案，长期或慢病人群应咨询医生/营养师。');
  }
  if (exPrefs.includes('HIIT') && bmi >= 24) {
    notes.push('用户喜欢 HIIT 但体重仍偏高：优先推荐低冲击间歇版本，避免高跳跃动作。');
  }

  return [...new Set(notes)].join('；');
}

function validateWeightPlausibility(value, options = {}) {
  if (!Number.isFinite(value)) {
    return { ok: false, severity: 'block', reason: '体重数值无法识别，请重新输入。' };
  }
  if (value < 20 || value > 350) {
    return { ok: false, severity: 'block', reason: `识别到 ${value.toFixed(1)}kg，明显超出人体体重范围，请确认单位或数值。` };
  }

  const warnings = [];
  if (value < 35 || value > 250) {
    warnings.push(`识别到 ${value.toFixed(1)}kg，属于非常规成人体重范围，建议确认单位和数值。`);
  }

  const current = getCurrentWeight();
  if (options.deltaKg !== undefined) {
    const absDelta = Math.abs(options.deltaKg);
    if (absDelta > Math.max(80, current * 0.75)) {
      return { ok: false, severity: 'block', reason: `这次变化约 ${absDelta.toFixed(1)}kg，极可能是单位或语义识别错误。` };
    }
    if (absDelta >= 5) {
      warnings.push(`单次变化约 ${absDelta.toFixed(1)}kg，可能与水分、盐分、糖原、排便、称重条件或水肿有关，建议同一条件下复称。`);
    } else if (absDelta >= 2) {
      warnings.push(`短期变化约 ${absDelta.toFixed(1)}kg，通常更可能是水分/肠道内容物波动，建议看连续趋势。`);
    }
  }

  if (options.compareWithPrevious !== false && options.date) {
    const previous = getWeightEntryBefore(options.date) || getLatestWeightEntry();
    if (previous && previous.date !== options.date) {
      const days = Math.max(1, Math.abs((new Date(options.date) - new Date(previous.date)) / 86400000));
      const diff = Math.abs(value - previous.w);
      const gain = value - previous.w;
      if (diff > Math.max(80, previous.w * 0.75)) {
        return { ok: false, severity: 'block', reason: `和上一条记录相差 ${diff.toFixed(1)}kg，极可能是单位或语义识别错误。` };
      }
      if (days <= 2 && diff >= 5) {
        warnings.push(`和上一条记录 ${previous.w.toFixed(1)}kg 相差 ${diff.toFixed(1)}kg；1-2天内 5kg 级变化建议复称，若伴随浮肿或气短应咨询医生。`);
      } else if (days <= 3 && gain >= 2) {
        warnings.push(`近 ${days} 天上升 ${gain.toFixed(1)}kg，快速涨重可能提示水分潴留，建议关注脚踝/腿部浮肿、气短等症状。`);
      } else if (days <= 7 && gain >= 5) {
        warnings.push(`一周内上升 ${gain.toFixed(1)}kg，建议复核称重条件并关注水肿相关症状。`);
      } else if (days <= 30 && diff >= 10) {
        warnings.push(`近 ${days} 天变化 ${diff.toFixed(1)}kg，幅度较大，建议确认记录是否准确。`);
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

/* ═══════════════════════════════════════
   AUTH · v2 多租户
   未登录：沿用演示账号 default，功能不变。
   已登录：所有请求的 user_id 来自 token；聊天改走 v2（带真鉴权）。
   说明：其余数据接口仍是 v1（兼容旧 demo），但 user_id 已按账号隔离。
═══════════════════════════════════════ */
const AUTH_KEY = 'slimtrack.auth';

// Recover identity immediately, not on DOMContentLoaded: getApiUserId() is read
// while choosing the local-cache key, which can happen before the DOM is ready.
// 只解 payload 里的 exp，用来在本地判断登录态是否还活着。
// 不校验签名 —— 真正的校验由后端做，这里只为了避免「显示已登录、接口全 401」。
function decodeJwtExpMs(token) {
  try {
    const part = String(token).split('.')[1];
    if (!part) return 0;
    const b64 = part.replace(/-/g, '+').replace(/_/g, '/');
    const pad = b64 + '='.repeat((4 - (b64.length % 4)) % 4);
    const json = JSON.parse(atob(pad));
    return typeof json.exp === 'number' ? json.exp * 1000 : 0;
  } catch (e) { return 0; }
}

let authState = (function () {
  try {
    const raw = localStorage.getItem(AUTH_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    if (parsed && parsed.token && parsed.userId) {
      const expMs = decodeJwtExpMs(parsed.token);
      if (expMs && expMs < Date.now()) {
        // 已过期：当作未登录，并把这个死 token 清掉，别让它冒充登录态。
        try { localStorage.removeItem(AUTH_KEY); } catch (e) {}
        return { token: '', userId: '', username: '' };
      }
      return { token: parsed.token, userId: parsed.userId, username: parsed.username || '' };
    }
  } catch (e) { /* 本地数据损坏 → 视为未登录 */ }
  return { token: '', userId: '', username: '' };
})();

// 匿名演示不再让 v1 裸传 user_id：先换一枚 demo-scoped JWT，身份固定为
// 后端配置的演示租户。它不能调用 v2 账号面，只用于 v1 的演示读写。
const DEMO_TOKEN_KEY = 'slimtrack.demo.token';
let demoToken = (function () {
  try {
    const saved = sessionStorage.getItem(DEMO_TOKEN_KEY) || '';
    const expMs = decodeJwtExpMs(saved);
    if (saved && (!expMs || expMs > Date.now())) return saved;
    sessionStorage.removeItem(DEMO_TOKEN_KEY);
  } catch (e) { /* 隐私模式 */ }
  return '';
})();
let demoTokenPromise = null;
async function ensureDemoToken() {
  if (authState.token || demoToken) return demoToken;
  if (!demoTokenPromise) {
    demoTokenPromise = fetch('/api/v2/auth/demo', { method: 'POST' })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        const token = data && data.access_token ? data.access_token : '';
        if (token) {
          demoToken = token;
          try { sessionStorage.setItem(DEMO_TOKEN_KEY, token); } catch (e) { /* 隐私模式 */ }
        }
        return token;
      })
      .catch(() => '')
      .finally(() => { demoTokenPromise = null; });
  }
  return demoTokenPromise;
}
// Start the handshake now; the DOMContentLoaded bootstrap also awaits it before
// issuing any v1 call, so a slow network cannot race the first read.
if (!authState.token) ensureDemoToken();

/* ═══════════════════════════════════════
   THEME + LANGUAGE
   主题走 [data-theme="dark"] 覆盖 CSS 变量；语言走 data-i18n 字典替换。
   两者都在 <head> 的首帧脚本里预置，这里负责运行时切换与文案刷新。
═══════════════════════════════════════ */
const I18N = {
  zh: {
    'nav.dashboard': '概览', 'nav.profile': '档案', 'nav.log': '记录', 'nav.sleep': '睡眠',
    'nav.diet': '饮食', 'nav.exercise': '运动', 'nav.products': '产品', 'nav.report': '健康报告',
    'nav.scenarios': '场景', 'nav.login': '登录', 'nav.home': '首页', 'nav.logout': '注销',
    'theme.toDark': '深色', 'theme.toLight': '浅色', 'lang.toZh': '中文', 'lang.toEn': 'EN',
    'ob.demoLabel': '或者直接看两个示例',
    'ob.welcomeTitle': '先填一下基本情况',
    'ob.welcomeSub': 'SlimTrack 会按你的体重、饮食和睡眠记录，估算每天能吃多少、大概多久到目标。填完大约 2 分钟。',
    'ob.startSetup': '开始填写 →',
    'ob.skip': '已有账号，直接进入',
    'ob.accountTitle': '登录演示账号',
    'ob.accountDemo1': '陈明，96.8 → 78.6 kg，20 周记录',
    'ob.accountDemo2': '李娜，82.8 kg 卡了两个月',
    'ob.accountNote': '用户名与密码同名。也可以点右上角「登录」注册自己的账号，注册后会预置一份 Demo1 数据。',
    'ob.demo1Name': '查看 Demo 1 · 陈明',
    'ob.demo2Name': '查看 Demo 2 · 李娜',
    'ob.demo2Desc': '82.8 kg 卡了两个月',
    'auth.demoTitle': '现成演示账号',
    'auth.demo1': '陈明（减重示例）',
    'auth.demo2': '李娜（平台期示例）',
    'auth.demoNote': '用户名和密码同名。新注册账号自动预置一份 Demo1 数据。',
    'auth.login': '登录', 'auth.register': '注册新账号', 'auth.cancel': '取消',
    'auth.title': '登录，或先看示例',
    'auth.sub': '登录后记录只在自己的账号里。没有账号就注册，注册完会带你填一遍基础信息。'
  },
  en: {
    'nav.dashboard': 'Overview', 'nav.profile': 'Profile', 'nav.log': 'Records', 'nav.sleep': 'Sleep',
    'nav.diet': 'Diet', 'nav.exercise': 'Exercise', 'nav.products': 'Products', 'nav.report': 'Report',
    'nav.scenarios': 'Scenarios', 'nav.login': 'Sign in', 'nav.home': 'Home', 'nav.logout': 'Sign out',
    'theme.toDark': 'Dark', 'theme.toLight': 'Light', 'lang.toZh': '中文', 'lang.toEn': 'EN',
    'ob.demoLabel': 'Or skip ahead and open a sample',
    'ob.welcomeTitle': 'A few basics first',
    'ob.welcomeSub': 'SlimTrack uses your weight, meals and sleep to estimate a daily calorie target and a rough timeline. About two minutes.',
    'ob.startSetup': 'Start →',
    'ob.skip': 'I already have an account',
    'ob.accountTitle': 'Demo accounts',
    'ob.accountDemo1': 'Chen Ming — 96.8 → 78.6 kg over 20 weeks',
    'ob.accountDemo2': 'Li Na — stuck at 82.8 kg for two months',
    'ob.accountNote': 'Username equals password. You can also register your own account from "Sign in"; it comes preloaded with Demo1 data.',
    'ob.demo1Name': 'View Demo 1 · Chen Ming',
    'ob.demo2Name': 'View Demo 2 · Li Na',
    'ob.demo2Desc': 'Stuck at 82.8 kg for two months',
    'auth.demoTitle': 'Demo accounts',
    'auth.demo1': 'Chen Ming (weight-loss sample)',
    'auth.demo2': 'Li Na (plateau sample)',
    'auth.demoNote': 'Username equals password. A newly registered account is preloaded with Demo1 data.',
    'auth.login': 'Sign in', 'auth.register': 'Create account', 'auth.cancel': 'Cancel',
    'auth.title': 'Sign in, or look at a sample',
    'auth.sub': 'Your records stay in your own account. New here? Register and we will walk you through the basics.'
  }
};

function currentLang() {
  return document.documentElement.getAttribute('data-lang') === 'en' ? 'en' : 'zh';
}
function currentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
}
function t(key) {
  const dict = I18N[currentLang()] || I18N.zh;
  return dict[key] != null ? dict[key] : (I18N.zh[key] != null ? I18N.zh[key] : key);
}

function applyTheme(theme, opts) {
  const next = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', next);
  if (!(opts && opts.silent)) {
    try { localStorage.setItem('slimtrack.theme', next); } catch (e) {}
  }
  const txt = next === 'dark' ? t('theme.toLight') : t('theme.toDark');
  // 导航栏和欢迎页各有一组开关，两处都要跟着变
  document.querySelectorAll('.theme-label').forEach((el) => { el.textContent = txt; });
  const btn = document.getElementById('themeToggle');
  if (btn) btn.title = next === 'dark' ? 'Switch to light theme' : '切换深色主题';
}

function toggleTheme() {
  applyTheme(currentTheme() === 'dark' ? 'light' : 'dark');
}

function applyLang(lang, opts) {
  const next = lang === 'en' ? 'en' : 'zh';
  document.documentElement.setAttribute('data-lang', next);
  document.documentElement.setAttribute('lang', next === 'en' ? 'en' : 'zh-CN');
  if (!(opts && opts.silent)) {
    try { localStorage.setItem('slimtrack.lang', next); } catch (e) {}
  }
  const dict = I18N[next] || I18N.zh;
  document.querySelectorAll('[data-i18n]').forEach((el) => {
    const key = el.getAttribute('data-i18n');
    if (dict[key] != null) el.textContent = dict[key];
  });
  // 登录弹窗的标题/副标题没有走 data-i18n（原文案较长且随身份变化），单独刷。
  const title = document.getElementById('authTitle');
  if (title) title.textContent = t('auth.title');
  const sub = document.getElementById('authSub');
  if (sub) sub.textContent = t('auth.sub');
  const langTxt = next === 'en' ? '中文' : 'EN';
  document.querySelectorAll('.lang-label').forEach((el) => { el.textContent = langTxt; });
  const langBtn = document.getElementById('langToggle');
  if (langBtn) langBtn.title = next === 'en' ? '切回中文界面' : 'Switch UI to English';
  // 主题按钮文案本身也是可翻译的
  applyTheme(currentTheme(), { silent: true });
  // 最后再刷登录按钮：它的文案取决于「已登录 / 演示身份 / 访客」，不能被静态字典盖掉。
  try { renderAuthUI(); } catch (e) {}
}

function toggleLang() {
  applyLang(currentLang() === 'en' ? 'zh' : 'en');
}

function loadAuthState() {
  renderAuthUI();
}

function persistAuth() {
  try { localStorage.setItem(AUTH_KEY, JSON.stringify(authState)); } catch (e) {}
  renderAuthUI();
}

function renderAuthUI() {
  const btn = document.getElementById('authBtn');
  if (!btn) return;
  const demoMode = getDemoFlag();
  if (authState.token) {
    btn.textContent = t('nav.logout');
    btn.title = `已登录 ${authState.username || authState.userId}，点击退出并回到欢迎页`;
    btn.onclick = logout;
  } else if (demoMode) {
    // 未登录但载入了演示数据：这也是一种「身份」，按钮必须给出口，
    // 否则看起来像是没登录却已经在用别人数据。
    btn.textContent = t('nav.logout');
    btn.title = `当前是演示身份（${demoMode === 'demo2' ? '李娜 · Demo2' : '陈明 · Demo1'}），点击退出回到欢迎页`;
    btn.onclick = exitDemoSession;
  } else {
    btn.textContent = t('nav.login');
    btn.title = '登录后你的记录归属自己的账号';
    btn.onclick = openAuthDialog;
  }
}

// 退出演示身份：清掉这份演示数据，回到欢迎页。
function exitDemoSession() {
  const title = '退出演示';
  const msg = '当前浏览的是演示数据，退出后会回到欢迎页（本机这份演示记录会被清掉，云端不受影响）。继续吗？';
  if (typeof confirm === 'function' && !confirm(msg)) return;
  setDemoFlag('');
  try { localStorage.removeItem(storageKey()); } catch (e) {}
  try { sessionStorage.clear(); } catch (e) {}
  try { clearAllReportCaches(); } catch (e) {}
  location.reload();
}

// 入口页就是登录页。访客只有这一道门，所以它是页面而不是可关的弹窗。
function showEntryPage() {
  const onboarding = document.getElementById('onboarding');
  if (onboarding) onboarding.style.display = 'none';
  const modal = document.getElementById('authModal');
  if (modal) modal.style.display = 'flex';
}

function openAuthDialog() {
  const msg = document.getElementById('authMsg');
  if (msg) msg.textContent = '';
  showEntryPage();
  const user = document.getElementById('authUser');
  if (user) user.focus();
}

function closeAuthDialog() {
  // 只有已经进站（有登录态或演示身份）才收起入口页；
  // 否则访客会落在一个四壁皆空的画面上，连登录框都没有。
  const modal = document.getElementById('authModal');
  if (modal && (authState.token || getDemoFlag())) modal.style.display = 'none';
  const pass = document.getElementById('authPass');
  if (pass) pass.value = '';
}

function authHeaders() {
  // Logged-in token wins; guest demo uses its own signed, demo-scoped token.
  const token = authState.token || demoToken;
  return token ? { 'Authorization': 'Bearer ' + token } : {};
}

// 后端 Pydantic 的 422 detail 是数组，直接塞进弹窗会显示 [object Object]。
// 这里翻译成能看懂的一句话，并顺手提示演示账号怎么登。
function explainAuthError(data, status, action) {
  const detail = data && data.detail;
  if (Array.isArray(detail)) {
    const fields = detail.map((item) => {
      const loc = (item.loc || []).join('.');
      const msg = item.msg || '';
      if (loc.indexOf('password') !== -1 && /at least/i.test(msg)) {
        return '密码至少 6 位（demo1 / demo2 这两个演示账号是 5 位，请直接点「登录」）';
      }
      if (loc.indexOf('username') !== -1 && /at least/i.test(msg)) {
        return '用户名至少 3 个字符';
      }
      return msg || (loc + ' 不合法');
    });
    return fields.join('；');
  }
  if (typeof detail === 'string' && detail) {
    if (/already exists/i.test(detail)) return '这个用户名已经被注册了，换个名字，或者直接点「登录」';
    if (/invalid credentials/i.test(detail)) return '用户名或密码不对。演示账号是 demo1 / demo1、demo2 / demo2';
    return detail;
  }
  if (status === 401) return '用户名或密码不对。演示账号是 demo1 / demo1、demo2 / demo2';
  if (status === 409) return '这个用户名已经被注册了';
  return `请求失败（${status}${action ? ' / ' + action : ''}）`;
}

async function doAuth(action) {
  const userEl = document.getElementById('authUser');
  const passEl = document.getElementById('authPass');
  const msgEl = document.getElementById('authMsg');
  const username = ((userEl && userEl.value) || '').trim();
  const password = (passEl && passEl.value) || '';

  if (!username || !password) {
    if (msgEl) msgEl.textContent = '请填写用户名和密码';
    return;
  }
  if (msgEl) msgEl.textContent = '处理中…';

  try {
    const res = await fetch(`/api/v2/auth/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (msgEl) msgEl.textContent = explainAuthError(data, res.status, action);
      return;
    }
    authState = { token: data.access_token, userId: data.user_id, username };
    persistAuth();
    closeAuthDialog();
    // 注册不再预置 Demo1。新账号可能是空的，需求是「注册完先走一遍设置」，
    // 让他自己填身高体重目标，比塞一份别人的数据干净。
    if (action === 'register') {
      try { sessionStorage.setItem('slimtrack.justRegistered', '1'); } catch (e) {}
    }
    if (typeof toast === 'function') {
      toast(action === 'register'
        ? `已注册并登录：${username}，接着走一遍设置`
        : `已登录：${username}`);
    }
    // 不要在这里 persistData()：当前视图可能属于上一位用户/默认演示数据，
    // 写进新账号 key 就成了“登录即继承别人的数据”。重载后由
    // hydrateAccountData() 从 /api/v2/snapshot 拉取该账号自己的数据。
    setTimeout(() => location.reload(), 600);
  } catch (err) {
    if (msgEl) msgEl.textContent = '网络错误：' + err.message;
  }
}

async function logout() {
  // 先记下上一位用户的 key，退出时连他那份本地副本一起清掉，
  // 否则 reload 后又被旧缓存顶回仪表盘，进不了欢迎页。
  const prevUid = getApiUserId();
  const prevKey = storageKey();
  if (authState.token) {
    try {
      await fetch('/api/v2/auth/logout', { method: 'POST', headers: authHeaders() });
    } catch (e) { /* 服务端失败也要清掉本地凭证 */ }
  }
  authState = { token: '', userId: '', username: '' };
  try { localStorage.removeItem(AUTH_KEY); } catch (e) {}
  try { localStorage.removeItem(prevKey); } catch (e) {}
  try { localStorage.removeItem('slimtrack.demo.loaded.' + prevUid); } catch (e) {}
  // 清掉上一个账号留在本机的报告副本，避免退出后被默认演示身份看到串号内容。
  try { clearAllReportCaches(); } catch (e) {}
  // 关键：先把登录页顶到最前面，任何一步失败都不能把用户留在仪表盘上。
  try { showEntryPage(); } catch (e) {}
  try { renderAuthUI(); } catch (e) {}
  try { if (typeof toast === 'function') toast('已退出登录'); } catch (e) {}
  setTimeout(() => { try { location.reload(); } catch (e) {} }, 500);
}

function getApiUserId() {
  return authState.userId || 'default';
}

// 本地缓存按账号分 key：否则登录/切换账号后会看到上一个账号的档案与记录。
function storageKey() {
  return STORAGE_KEY + '.' + getApiUserId();
}

// Demo 标记也必须按账号分 key。这个 key 会改变聊天的叙事口吻和本地回答，
// 全局共用会让 admin 的 Demo1 口吻串到别的账号。
function demoFlagKey() {
  return 'slimtrack.demo.loaded.' + getApiUserId();
}

function getDemoFlag() {
  try { return localStorage.getItem(demoFlagKey()) || ''; } catch (e) { return ''; }
}

function setDemoFlag(value) {
  try {
    if (value) localStorage.setItem(demoFlagKey(), value);
    else localStorage.removeItem(demoFlagKey());
  } catch (e) { /* 隐私模式可能禁用 localStorage */ }
}

// 登录后以后端为准恢复这个租户的历史。只读本地缓存会让换设备/清缓存后
// 看起来像“账号没数据”，也会让浏览器缓存成为唯一事实来源。
async function hydrateAccountData() {
  if (!authState.token) return false;
  try {
    const res = await fetch('/api/v2/snapshot', { headers: authHeaders() });
    if (res.status === 401) {
      // token 过期或被服务端吊销。这里必须把本地登录态一起清掉，
      // 否则界面显示「已登录」而所有接口 401，看起来像账号数据丢了。
      authState = { token: '', userId: '', username: '' };
      try { localStorage.removeItem(AUTH_KEY); } catch (e) {}
      try { localStorage.removeItem(storageKey()); } catch (e) {}
      return false;
    }
    if (!res.ok) return false;
    const payload = await res.json();
    const data = payload.data || {};
    const profile = data.profile || {};
    const hasProfile = !!(profile.name || profile.weight);
    const hasLogs = (data.weightLog || []).length
      || Object.keys(data.sleepLog || {}).length
      || Object.keys(data.dietLog || {}).length;
    if (!hasProfile && !hasLogs) return false;

    applyProfileSnapshot(profile);
    applyDataSnapshot({
      state: {},
      weightLog: data.weightLog || [],
      dietLog: data.dietLog || {},
      waterLog: data.waterLog || {},
      sleepLog: data.sleepLog || {}
    }, { syncBackend: false, persist: true, resetReport: false });
    if (data.demoId) {
      setDemoFlag(data.demoId);
      // A demo account can come back after days/weeks. Move its saved weight
      // window forward before the chart is built, then persist the same shift
      // to the tenant so another device sees recent weights too.
      if (refreshDemoWeightWindow(data.demoId)) {
        try {
          await restoreBackupToBackend({
            weightLog: weightLog, waterLog: waterLog,
            dietLog: dietLog, sleepLog: sleepLog
          });
        } catch (err) {
          console.warn('Demo weight refresh sync failed:', err);
        }
      }
    }
    return true;
  } catch (err) {
    console.warn('Account hydration skipped:', err);
    return false;
  }
}

/* ═══════════════════════════════════════
   SCENARIOS · 后端场景库
   场景数据写在数据库里（不是前端假数据），加载后 Agent 与报告都能读到。
═══════════════════════════════════════ */
async function openScenarioPicker() {
  const modal = document.getElementById('scenarioModal');
  const list = document.getElementById('scenarioList');
  if (!modal || !list) return;
  list.innerHTML = '<div class="auth-sub">加载中…</div>';
  modal.style.display = 'flex';
  try {
    const res = await fetch('/api/v1/demos');
    const data = await res.json();
    const demos = data.demos || [];
    if (!demos.length) {
      list.innerHTML = '<div class="auth-sub">暂时没有可用的示例</div>';
      return;
    }
    const localDemos = [
      { key: 'demo1', title: 'Demo 1 · 陈明',
        one_liner: '96.8 → 78.6 kg，20 周慢慢降下来；最近两周睡眠 7.4h、饮水 2.4L，记录比较完整。',
        tags: ['本地', '长期记录', '减重示例'] },
      { key: 'demo2', title: 'Demo 2 · 李娜',
        one_liner: '82.8 kg，两个月只掉了 0.8 kg；睡眠大多 6 小时出头、饮水 1.2L 左右，记录断断续续。',
        tags: ['本地', '平台期', '记录偏少'] }
    ];
    const localHtml = localDemos.map((d) => `
      <div class="scenario-item" onclick="loadScenarioLocal('${d.key}')">
        <div class="scenario-name">${d.title}</div>
        <div class="scenario-line">${d.one_liner}</div>
        <div class="scenario-tags">${d.tags.map((t) => `<span>${t}</span>`).join('')}</div>
      </div>`).join('');
    list.innerHTML = localHtml + demos.map((d) => `
      <div class="scenario-item" onclick="loadScenario('${d.id}')">
        <div class="scenario-name">${d.title}</div>
        <div class="scenario-line">${d.one_liner || ''}</div>
        <div class="scenario-tags">${(d.tags || []).map((t) => `<span>${t}</span>`).join('')}</div>
      </div>`).join('');
  } catch (err) {
    list.innerHTML = '<div class="auth-sub">加载失败，请确认后端在运行</div>';
  }
}

function closeScenarioPicker() {
  const modal = document.getElementById('scenarioModal');
  if (modal) modal.style.display = 'none';
}

function loadScenarioLocal(which) {
  closeScenarioPicker();
  return loadDemoQuick(which);
}

function applyProfileSnapshot(p) {
  if (!p) return;
  const toNum = (v) => {
    if (v === null || v === undefined || v === '') return null;
    const n = parseFloat(String(v).replace(/[^\d.\-]/g, ''));
    return Number.isFinite(n) ? n : null;
  };
  if (p.name) state.name = p.name;
  if (p.gender) state.gender = p.gender;
  const h = toNum(p.height); if (h) state.height = h;
  const w = toNum(p.weight); if (w) state.weight = w;
  const g = toNum(p.goal_weight); if (g) state.goalWeight = g;
  const a = toNum(p.age); if (a) state.age = a;
  const intake = toNum(p.daily_intake); if (intake) state.manualDailyIntake = intake;
  const activityMap = { '久坐': 0, '极少': 1, '轻度': 2, '中等活动': 3, '活跃': 4, '非常活跃': 5, '高强度': 6, '中度': 3 };
  if (p.activity_level && activityMap[p.activity_level] !== undefined) {
    state.activityIdx = activityMap[p.activity_level];
  }
  const weekly = toNum(p.weekly_loss_target);
  if (weekly !== null) {
    state.speedIdx = weekly <= 0.25 ? 0 : weekly <= 0.4 ? 1 : weekly <= 0.6 ? 2 : weekly <= 0.8 ? 3 : 4;
  }
  const waterGoal = toNum(p.water_goal_ml); if (waterGoal) state.waterGoal = waterGoal;
  if (g) {
    state.hasOldGoal = true;
    state.hasManualGoalOverride = true;
  }
  if (Array.isArray(p.exercise_preferences)) state.exercisePreferences = p.exercise_preferences;
  if (Array.isArray(p.product_preferences)) state.productPreferences = p.product_preferences;
  if (p.dietary_preferences) state.dietaryPreferences = p.dietary_preferences;
  if (p.favorite_foods) state.favoriteFoods = p.favorite_foods;
  if (p.caution_notes) state.cautionNotes = p.caution_notes;
  if (Array.isArray(p.food_dislikes)) {
    state.foodDislikes = p.food_dislikes
      .map((d) => (typeof d === 'string' ? d : d && d.food))
      .filter(Boolean).join('、');
  }
  state.isEmptyProfile = false;
}

async function loadScenario(demoId) {
  if (!confirm('加载场景会覆盖当前账号的饮食 / 睡眠 / 记录数据，确定继续？')) return;
  try {
    const useV2 = !!authState.token;
    const res = await fetch(useV2 ? `/api/v2/demos/${demoId}/load` : `/api/v1/demos/${demoId}/load`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(useV2 ? { confirm: true } : { user_id: getApiUserId(), confirm: true })
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      alert(err.detail || `加载失败（${res.status}）`);
      return;
    }
    const loaded = await res.json();
    // 把画像同步到本地视图，聊天和报告就能立刻用上新数据
    try {
      const p = await fetch(useV2 ? '/api/v2/profile' : `/profile/${encodeURIComponent(getApiUserId())}`, {
        headers: authHeaders()
      }).then((r) => r.json());
      applyProfileSnapshot(p.profile);
      persistData();
    } catch (e) { /* 画像同步失败不影响场景本身 */ }

    closeScenarioPicker();
    toast(`场景已加载：${loaded.title}`);
    setTimeout(() => location.reload(), 900);
  } catch (err) {
    alert('网络错误：' + err.message);
  }
}

async function bootstrapAuth() {
  // Guest reads/writes are v1; make sure the demo JWT exists before the first
  // call. Logged-in state already carries a real token.
  if (!authState.token) await ensureDemoToken();
  loadAuthState();
  replayPendingDemoChat();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', bootstrapAuth);
} else {
  bootstrapAuth();
}

function buildIsoFromLocalDate(dateStr) {
  return dateStr ? `${dateStr}T12:00:00+08:00` : new Date().toISOString();
}

let _lastSyncWarnAt = 0;
function notifySyncFailure(label) {
  // Local state is already saved, so this is a warning, not an error.
  // Throttled: a flaky network shouldn't spam a toast per keystroke.
  const now = Date.now();
  if (now - _lastSyncWarnAt < 8000) return;
  _lastSyncWarnAt = now;
  if (typeof toast === 'function') {
    toast(`${label}未同步到服务器，本地记录已保留`);
  }
}

async function appendStructuredEvent(eventType, payload, options = {}) {
  const body = {
    event_type: eventType,
    event_time: options.eventTime || new Date().toISOString(),
    source: options.source || 'frontend',
    payload: payload || {}
  };
  if (options.confidence !== undefined) body.confidence = options.confidence;
  if (options.warnings) body.warnings = options.warnings;
  const useV2 = !!authState.token;
  if (!useV2) body.user_id = options.userId || getApiUserId();
  try {
    const res = await fetch(useV2 ? '/api/v2/events' : '/api/v1/users/events', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(body)
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
  } catch (err) {
    console.warn('Structured event sync skipped:', eventType, err);
    notifySyncFailure('健康事件');
  }
}

async function syncSleepToBackend(date, hours, quality, bedTime, wakeTime) {
  try {
    const useV2 = !!authState.token;
    const body = {
      date: date,
      sleep_hours: hours,
      quality: quality || '',
      bed_time: bedTime || '',
      wake_time: wakeTime || ''
    };
    if (!useV2) body.user_id = getApiUserId();
    const res = await fetch(useV2 ? '/api/v2/sleep-log' : '/sleep-log', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(body)
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
  } catch (err) {
    console.warn('Sleep backend sync skipped:', err);
    notifySyncFailure('睡眠记录');
  }
}

async function syncFoodDislikesToBackend() {
  const raw = state.foodDislikes || '';
  // Empty list MUST also be pushed: otherwise clearing a dislike never reaches
  // the backend and the old entry keeps influencing AI advice.
  const items = raw.split(/[,，、;；\n]+/).map(s => s.trim()).filter(Boolean);
  try {
    const useV2 = !!authState.token;
    const headers = { 'Content-Type': 'application/json', ...authHeaders() };
    const res = useV2
      ? await fetch('/api/v2/profile', {
          method: 'PUT',
          headers,
          body: JSON.stringify({ data: { food_dislikes: items } })
        })
      : await fetch('/api/v1/users/dietary-preferences', {
          method: 'PUT',
          headers,
          body: JSON.stringify({
            user_id: getApiUserId(),
            food_dislikes: items.map(food => ({ food, substitute: '', reason: '' }))
          })
        });
    if (!res.ok) throw new Error('HTTP ' + res.status);
  } catch (err) {
    console.warn('Food dislikes sync skipped:', err);
    notifySyncFailure('饮食偏好');
  }
}

async function syncNutritionToBackend(date, mealType, foods, waterMl) {
  try {
    const useV2 = !!authState.token;
    const body = {
      date: date,
      meal_type: mealType,
      foods: foods,
      water_ml: waterMl || 0
    };
    if (!useV2) body.user_id = getApiUserId();
    const res = await fetch(useV2 ? '/api/v2/nutrition-log' : '/nutrition-log', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(body)
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
  } catch (err) {
    console.warn('Nutrition backend sync skipped:', err);
    notifySyncFailure('饮食记录');
  }
}

function syncStructuredProfileSections() {
  // 登录态走 v2：身份从 token 推导，不再把 user_id 交给客户端拼。
  // 三个 v1 分节接口是未登录/default 演示态的兼容路径。
  if (authState.token) {
    syncProfileToBackend({ silent: true });
    return;
  }
  const payload = getCurrentProfilePayload();
  Promise.all([
    fetch('/api/v1/users/profile', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({
        user_id: getApiUserId(),
        data: {
          name: payload.name,
          gender: payload.gender,
          age: payload.age,
          height_cm: payload.height
        }
      })
    }),
    fetch('/api/v1/users/body-state', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({
        user_id: getApiUserId(),
        data: {
          current_weight_kg: payload.weight,
          goal_weight_kg: payload.goal_weight,
          bmi: payload.bmi,
          activity_level: payload.activity_level,
          tdee_kcal: payload.tdee,
          daily_intake_kcal: payload.daily_intake,
          weekly_loss_target_kg: payload.weekly_loss_target
        }
      })
    }),
    fetch('/api/v1/users/habits', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({
        user_id: getApiUserId(),
        data: {
          exercise_preferences: payload.exercise_preferences,
          product_preferences: payload.product_preferences,
          dietary_preferences: payload.dietary_preferences,
          favorite_foods: payload.favorite_foods,
          caution_notes: payload.caution_notes,
          water_goal_ml: state.waterGoal || 2000
        }
      })
    })
  ]).catch(err => {
    console.warn('Structured profile sync skipped:', err);
  });
}

function resetReportView() {
  const content = document.getElementById('reportContent');
  const genArea = document.getElementById('reportGenArea');
  if (content) content.style.display = 'none';
  if (genArea) genArea.style.display = 'block';
  const bar = document.getElementById('rpt_progress_bar');
  if (bar) bar.style.width = '0%';
  setAiReportState(false);
  setReportStaleBanner(false);
  const statusEl = document.getElementById('reportGenStatus');
  if (statusEl) statusEl.textContent = '详细服务不可用时会自动生成本地版';
  updateReportButtons('initial');
}

// 进入报告页 / 刷新后：只读恢复当天已有报告；任何分支都不调用生成接口。
function restoreReportView() {
  // 先用当前数据重建普通报告基底：签名里的 baseReportContext 读取报告页 DOM 文本，
  // 必须在算签名之前渲染，否则会把“数据没变”误判成过期。
  renderBaseReport({ reveal: false });
  const baseCtx = buildBaseReportContext();
  const userCtx = buildUserContext();
  const signature = getCurrentReportCacheSignature(baseCtx, userCtx);
  const cache = loadCachedAiReport(signature);

  if (!cache) {
    resetReportView();
    return;
  }

  applyEnhancedReportToBase(cache.reportText);
  if (cache.fallbackUsed) {
    setAiReportState(false);
  } else {
    setAiReportState(true, renderAiReportMarkdown(cache.reportText));
  }
  revealReportContent();
  setReportSource('llm', !!cache.fallbackUsed);
  setReportStaleBanner(!!cache.stale);
  updateReportButtons(cache.fallbackUsed ? 'llm_fallback' : 'llm_ready', !!cache.fallbackUsed);
  const statusEl = document.getElementById('reportGenStatus');
  if (statusEl) {
    statusEl.textContent = cache.stale
      ? '数据已变更，建议重新生成下方报告'
      : '当前展示本月报告';
  }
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
  if (window.sleepInited) refreshSleepView();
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
  // 这张卡的标签是「建议摄入」，主数字必须是建议值 intake；
  // 之前写成了 actualKcal，于是新建账号时出现「建议摄入 0 kcal」这种自相矛盾的读数。
  document.getElementById('dash_intake').innerHTML = intake > 0
    ? `${intake.toLocaleString()}<span class="unit">kcal</span>`
    : `—<span class="unit">kcal</span>`;
  document.getElementById('dash_intake_sub').textContent = intake > 0
    ? `今日已摄入 ${actualKcal.toLocaleString()} kcal`
    : '填写档案后生成建议摄入';
  document.getElementById('dash_deficit').innerHTML = `${dailyDeficit.toLocaleString()}<span class="unit">kcal</span>`;
  document.getElementById('dash_deficit_sub').textContent = dailyDeficit >= 700 ? '缺口偏大，留意恢复' : dailyDeficit >= 400 ? '缺口合适' : '缺口偏小，进度会慢些';
  document.getElementById('dash_deficit_sub').className = `metric-sub ${dailyDeficit >= 700 ? 'warn' : 'good'}`;
  document.getElementById('dash_bmi_sub').textContent = bmiMeta.label;
  document.getElementById('dash_bmi_sub').className = `metric-sub ${bmiMeta.cls}`;

  document.getElementById('cal_intake').textContent = actualKcal.toLocaleString();
  document.getElementById('cal_target').textContent = intake.toLocaleString();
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
  // 「赤字」本身是正的缺口，前面再挂负号会变成「赤字 -1,239」这种读不通的表述。
  document.getElementById('diet_deficit_text').textContent = `计划赤字 ${dailyDeficit.toLocaleString()} kcal · 今日已摄入 ${actualKcal.toLocaleString()} kcal`;

  document.getElementById('macro_protein_g').textContent = `${actualProtein}g / ${proteinTargetG}g`;
  document.getElementById('macro_protein_kcal').textContent = `= ${Math.round(actualProtein * 4)} kcal`;
  document.getElementById('macro_protein_fill').style.width = `${pPct}%`;

  document.getElementById('macro_carbs_g').textContent = `${actualCarbs}g / ${carbsTargetG}g`;
  document.getElementById('macro_carbs_kcal').textContent = `= ${Math.round(actualCarbs * 4)} kcal · 全谷物为主`;
  document.getElementById('macro_carbs_fill').style.width = `${cPct}%`;

  document.getElementById('macro_fat_g').textContent = `${actualFat}g / ${fatTargetG}g`;
  document.getElementById('macro_fat_kcal').textContent = `= ${Math.round(actualFat * 9)} kcal · 优先不饱和`;
  document.getElementById('macro_fat_fill').style.width = `${fPct}%`;

  // Sleep card
  const today = getTodayLocalDate();
  const todaySleep = sleepLog[today] || {};
  const sleepHours = todaySleep.hours || 0;
  const sleepTarget = 8;
  const sleepPct = Math.min(100, Math.round(sleepHours / sleepTarget * 100));
  const sleepQualityMap = { good: '好', fair: '一般', poor: '差' };
  const sleepQuality = sleepQualityMap[todaySleep.quality] || todaySleep.quality || '';
  const sleepEl = document.getElementById('dash_sleep');
  const sleepSubEl = document.getElementById('dash_sleep_sub');
  if (sleepEl) {
    sleepEl.innerHTML = `${sleepHours}<span class="unit">h</span>`;
  }
  if (sleepSubEl) {
    if (sleepHours > 0) {
      const qualityText = sleepQuality ? ` · ${sleepQuality}` : '';
      const timeText = todaySleep.bed_time ? ` · ${todaySleep.bed_time}-${todaySleep.wake_time || '?'}` : '';
      sleepSubEl.textContent = `目标 ${sleepTarget}h${qualityText}${timeText}`;
      sleepSubEl.className = `metric-sub ${sleepHours >= 7 ? 'good' : sleepHours >= 6 ? 'warn' : 'warn'}`;
    } else {
      sleepSubEl.textContent = '暂未记录';
      sleepSubEl.className = 'metric-sub';
    }
  }
}

function syncProfileForm() {
  if (state.isEmptyProfile) {
    document.getElementById('p_name').value = '';
    document.getElementById('p_gender').value = state.gender || '男';
    document.getElementById('p_weight').value = '';
    document.getElementById('p_goal').value = '';
    document.getElementById('p_height').value = '';
    document.getElementById('p_age').value = '';
    document.getElementById('p_activity').selectedIndex = state.activityIdx || 1;
    document.getElementById('p_speed').selectedIndex = state.speedIdx || 1;
    document.getElementById('p_dietary').value = '';
    document.getElementById('p_fav_foods').value = '';
    document.getElementById('p_food_dislikes').value = '';
    setCheckedValuesInProfileGroup('运动喜好', []);
    setCheckedValuesInProfileGroup('代餐/食品喜好', []);
    autoSuggestProfileGoal();
    return;
  }
  document.getElementById('p_name').value = state.name;
  document.getElementById('p_gender').value = state.gender || '男';
  document.getElementById('p_weight').value = getCurrentWeight();
  document.getElementById('p_goal').value = state.goalWeight;
  document.getElementById('p_height').value = state.height;
  document.getElementById('p_age').value = state.age;
  document.getElementById('p_activity').selectedIndex = state.activityIdx;
  document.getElementById('p_speed').selectedIndex = state.speedIdx;
  document.getElementById('p_dietary').value = state.dietaryPreferences || '';
  document.getElementById('p_fav_foods').value = state.favoriteFoods || '';
  document.getElementById('p_food_dislikes').value = state.foodDislikes || '';
  // 目标体重输入框已经写进 state.goalWeight，滑块和下面那行提示必须跟着走，
  // 否则档案里明明是 79.2 kg，页面还写着「目标体重：待填写」。
  if (typeof syncPGoalSlider === 'function') syncPGoalSlider();
  setCheckedValuesInProfileGroup('运动喜好', state.exercisePreferences);
  setCheckedValuesInProfileGroup('代餐/食品喜好', state.productPreferences);
  autoSuggestProfileGoal();
}

function syncOnboardingForm() {
  applyOnboardingPlaceholders();
  if (state.isEmptyProfile) {
    document.getElementById('ob_name').value = '';
    document.getElementById('ob_gender').value = state.gender || '男';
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
  document.getElementById('ob_gender').value = state.gender || '男';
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
  state.gender = document.getElementById('p_gender').value || state.gender || '男';
  state.exercisePreferences = getCheckedValuesFromProfileGroup('运动喜好');
  state.productPreferences = getCheckedValuesFromProfileGroup('代餐/食品喜好');
  state.dietaryPreferences = document.getElementById('p_dietary')?.value?.trim() || '';
  state.favoriteFoods = document.getElementById('p_fav_foods')?.value?.trim() || '';
  state.foodDislikes = document.getElementById('p_food_dislikes')?.value?.trim() || '';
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
    tdee: document.getElementById('tdee_val')?.textContent?.replace(' kcal','') || '—',
    daily_intake: document.getElementById('intake_val')?.textContent?.replace(' kcal','') || '—',
    weekly_loss_target: getWeeklyLossTarget(),
    bmi,
    exercise_preferences: [...state.exercisePreferences],
    product_preferences: [...state.productPreferences],
    dietary_preferences: state.dietaryPreferences,
    favorite_foods: state.favoriteFoods,
    caution_notes: buildUserCautionNotes(),
    demo_scenario: getDemoFlag()
  };
}

/* ─── ONBOARDING ─── */
let obActivityIdx = 1, obSpeedIdx = 1;
let onboardingReentry = false;
const ONBOARDING_RECOMMENDED_PLACEHOLDER = Object.freeze({
  name: '李娜',
  age: 28,
  height: 165,
  weight: 68.0,
  goalWeight: 56.0
});

function applyOnboardingPlaceholders() {
  const rec = ONBOARDING_RECOMMENDED_PLACEHOLDER;
  const fields = {
    ob_name: `推荐：${rec.name}`,
    ob_age: `推荐：${rec.age}`,
    ob_height: `推荐：${rec.height}`,
    ob_weight: `推荐：${rec.weight.toFixed(1)}`,
    ob_goal: `推荐：${rec.goalWeight.toFixed(1)}`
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
    const confirmed = window.confirm('保存新的初始设置会清除当前档案、体重记录、饮食饮水记录和报告缓存，并用刚填写的信息重新开始。确定重置并保存吗？');
    if (!confirmed) return;
  }

  const name = document.getElementById('ob_name').value.trim() || '用户';
  const gender = document.getElementById('ob_gender').value || state.gender || '男';
  const w = parseFloat(document.getElementById('ob_weight').value) || 82.4;
  const g = parseFloat(document.getElementById('ob_goal').value) || 70;
  const h = parseFloat(document.getElementById('ob_height').value) || 175;
  const age = parseInt(document.getElementById('ob_age').value) || 28;
  const weightCheck = validateWeightPlausibility(w, { date: getTodayLocalDate(), compareWithPrevious: false });
  if (!weightCheck.ok) { toast(weightCheck.reason); return; }
  if (!Number.isFinite(h) || h < 120 || h > 230) { toast('身高建议填写 120–230cm 之间的数值。'); return; }
  if (!Number.isFinite(g) || g < 30 || g > 250) { toast('目标体重建议填写 30–250kg 之间的数值。'); return; }
  if (!Number.isFinite(age) || age < 10 || age > 100) { toast('年龄建议填写 10–100 岁之间的数值。'); return; }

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
  syncStructuredProfileSections();
  appendStructuredEvent('profile_updated', {
    profile: { name: state.name, gender: state.gender, age: state.age, height_cm: state.height },
    body_state: {
      current_weight_kg: profileWeight,
      goal_weight_kg: state.goalWeight,
      activity_level: getActivityLabel(state.activityIdx),
      weekly_loss_target_kg: getWeeklyLossTarget()
    },
    habits: {
      exercise_preferences: [...state.exercisePreferences],
      product_preferences: [...state.productPreferences],
      dietary_preferences: state.dietaryPreferences,
      favorite_foods: state.favoriteFoods,
      caution_notes: buildUserCautionNotes()
    }
  });
  toast('欢迎，' + name + '！你的目标已设置好 🎉');
}
function skipOnboarding() {
  document.getElementById('onboarding').style.display = 'none';
  onboardingReentry = false;
  onboardingResetOnFinish = false;
  onboardingDraftSnapshot = null;
  suppressOnboardingPersist = false;
  // 没有任何身体数据时直接进仪表盘会是一屏「—」。这里用 Demo1 顶上，
  // 并明确标成演示身份——右上角会显示「注销」，用户随时能退回欢迎页。
  const hasBody = Number.isFinite(Number(state.weight)) && Number(state.weight) > 0;
  if (!hasBody && weightLog.length === 0) {
    applyDataSnapshot(getDemoScenarioData(), { syncBackend: false, resetReport: false, persist: false });
    setDemoFlag('demo1');
    try { renderAuthUI(); } catch (e) {}
  }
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
  toast('已取消修改，保留原设置');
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
  sleepLog = {};
}

function clearChatMessages() {
  const chatMessages = document.getElementById('chatMessages');
  if (chatMessages) chatMessages.innerHTML = '';
}

function clearTransientLocalState(options = {}) {
  clearCachedAiReport();
  setDemoFlag('');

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
  const bmiTarget = gender === '女' ? 21.2 : 22.0;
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
  const gender = document.getElementById('ob_gender')?.value || state.gender || '男';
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
  const gender = document.getElementById('p_gender')?.value || state.gender || '男';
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
  toast('已按当前信息重新预测目标体重');
}

/* ─── ONBOARDING GOAL SLIDER ─── */
function syncObGoalSlider() {
  const input = document.getElementById('ob_goal');
  const slider = document.getElementById('ob_goal_slider');
  const tip = document.getElementById('obGoalTip');
  if (state.isEmptyProfile && !String(input.value || '').trim()) {
    slider.value = ONBOARDING_RECOMMENDED_PLACEHOLDER.goalWeight;
    tip.textContent = `推荐：${ONBOARDING_RECOMMENDED_PLACEHOLDER.goalWeight.toFixed(1)} kg`;
    return;
  }
  let val = parseFloat(input.value) || 70;
  val = Math.max(40, Math.min(200, val));
  slider.value = val;
  input.value = val.toFixed(1);
  tip.textContent = `目标体重：${val.toFixed(1)} kg`;
}
function syncObGoalInput() {
  const input = document.getElementById('ob_goal');
  const slider = document.getElementById('ob_goal_slider');
  const tip = document.getElementById('obGoalTip');
  const val = parseFloat(slider.value) || 70;
  input.value = val.toFixed(1);
  tip.textContent = `目标体重：${val.toFixed(1)} kg`;
}
function cycleObGoalMode() {
  applyObGoalSuggestion();
}

/* ─── PAGE NAV ─── */
const pages = ['dashboard','profile','log','sleep','diet','exercise','products','report'];

function currentPageStorageKey() {
  return 'slimtrack.current.page.' + getApiUserId();
}

function savedCurrentPage() {
  try {
    const saved = localStorage.getItem(currentPageStorageKey());
    return pages.includes(saved) ? saved : 'dashboard';
  } catch (e) {
    return 'dashboard';
  }
}

function showPage(id, persist = true, animate = null) {
  if (!pages.includes(id)) id = 'dashboard';
  // animate 缺省时跟随 persist：内联 onclick（用户主动切页）播动画；
  // 刷新恢复路径显式传 false，不播进入动画、不产生跳动。
  if (animate === null) animate = persist;
  pages.forEach(p => {
    const el = document.getElementById(p);
    if (!el) return;
    el.classList.toggle('active', p === id);
    el.classList.toggle('anim-in', animate && p === id);
  });
  document.querySelectorAll('.nav-btn').forEach((b,i) => b.classList.toggle('active', pages[i] === id));
  document.querySelectorAll('.bn-item').forEach((b,i) => b.classList.toggle('active', ['dashboard','log','sleep','diet','exercise','products','profile','report'][i] === id));
  if (id === 'log' && !window.logInited) { initLogChart(); window.logInited = true; }
  if (id === 'sleep' && !window.sleepInited) { initSleepPage(); window.sleepInited = true; }
  if (id === 'diet' && !window.dietInited) { initMacroChart(); window.dietInited = true; }
  if (id === 'exercise' && !window.exInited) { initExChart(); window.exInited = true; }
  if (id === 'report') { refreshReportQueueStatus(); restoreReportView(); }
  if (persist) {
    try { localStorage.setItem(currentPageStorageKey(), id); } catch (e) {}
  }
}

/* ─── SLEEP PAGE ─── */
let selectedSleepQuality = 'good';

function updateSleepHoursLabel() {
  const val = document.getElementById('sleep_hours_slider').value;
  document.getElementById('sleep_hours_label').textContent = `${parseFloat(val).toFixed(1)} 小时`;
}

function selectSleepQuality(q) {
  selectedSleepQuality = q;
  document.querySelectorAll('#sleep_quality_btns button').forEach(b => {
    const bq = b.dataset.quality;
    if (bq === q) {
      b.className = 'btn btn-primary';
    } else {
      b.className = 'btn btn-ghost';
    }
  });
}

function saveSleepRecord() {
  const bedTime = document.getElementById('sleep_bed_time').value;
  const wakeTime = document.getElementById('sleep_wake_time').value;
  const hours = parseFloat(document.getElementById('sleep_hours_slider').value);
  const today = getTodayLocalDate();

  sleepLog[today] = { hours, quality: selectedSleepQuality, bed_time: bedTime, wake_time: wakeTime };
  persistData();
  recalcTDEE();
  syncSleepToBackend(today, hours, selectedSleepQuality, bedTime, wakeTime);
  appendStructuredEvent('sleep_logged', { date: today, sleep_hours: hours, quality: selectedSleepQuality, bed_time: bedTime, wake_time: wakeTime });
  refreshAllDerivedUI({ syncBackend: false });
  renderSleepHistory();
  toast(`已记录睡眠 ${hours}h ✓`);
}

function calcSleepHoursFromTimes() {
  const bed = document.getElementById('sleep_bed_time').value;
  const wake = document.getElementById('sleep_wake_time').value;
  if (!bed || !wake) return;
  const [bh, bm] = bed.split(':').map(Number);
  const [wh, wm] = wake.split(':').map(Number);
  let mins = (wh * 60 + wm) - (bh * 60 + bm);
  if (mins <= 0) mins += 24 * 60; // crossed midnight
  const hours = Math.round(mins / 60 * 2) / 2; // round to 0.5
  const slider = document.getElementById('sleep_hours_slider');
  slider.value = Math.max(3, Math.min(12, hours));
  updateSleepHoursLabel();
}

function initSleepPage() {
  // Load today's data into form
  const today = getTodayLocalDate();
  const todaySleep = sleepLog[today];
  if (todaySleep) {
    if (todaySleep.bed_time) document.getElementById('sleep_bed_time').value = todaySleep.bed_time;
    if (todaySleep.wake_time) document.getElementById('sleep_wake_time').value = todaySleep.wake_time;
    document.getElementById('sleep_hours_slider').value = todaySleep.hours || 8;
    selectSleepQuality(todaySleep.quality || 'good');
  }
  updateSleepHoursLabel();

  // Auto-calc hours when times change
  document.getElementById('sleep_bed_time').addEventListener('change', calcSleepHoursFromTimes);
  document.getElementById('sleep_wake_time').addEventListener('change', calcSleepHoursFromTimes);

  initSleepStageChart();
  initSleepTrendChart();
  renderSleepHistory();
}

function renderSleepHistory() {
  const el = document.getElementById('sleepLogList');
  const dates = Object.keys(sleepLog).sort().reverse();
  if (dates.length === 0) {
    el.innerHTML = '暂无记录';
    return;
  }
  const qualityMap = { good: '😊 好', fair: '😐 一般', poor: '😴 差' };
  el.innerHTML = dates.slice(0, 14).map(d => {
    const s = sleepLog[d];
    const q = qualityMap[s.quality] || s.quality || '';
    const time = s.bed_time && s.wake_time ? `${s.bed_time}-${s.wake_time}` : '';
    return `<div style="display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid var(--border);">
      <span>${d}</span>
      <span>${s.hours}h ${q} ${time}</span>
    </div>`;
  }).join('');
}

function refreshSleepView() {
  const today = getTodayLocalDate();
  const todaySleep = sleepLog[today];
  if (todaySleep) {
    if (todaySleep.bed_time) document.getElementById('sleep_bed_time').value = todaySleep.bed_time;
    if (todaySleep.wake_time) document.getElementById('sleep_wake_time').value = todaySleep.wake_time;
    document.getElementById('sleep_hours_slider').value = todaySleep.hours || 8;
    selectSleepQuality(todaySleep.quality || 'good');
    updateSleepHoursLabel();
  }
  renderSleepHistory();
  initSleepTrendChart();
}

function initSleepStageChart() {
  const canvas = document.getElementById('sleepStageChart');
  if (!canvas || !window.Chart) return;
  // 同一 canvas 重复 new Chart 会抛 "Canvas is already in use"，先销毁旧实例
  if (window.sleepStageChartInst) { try { window.sleepStageChartInst.destroy(); } catch (e) {} }
  const ctx = canvas.getContext('2d');

  // Generate fake sleep stages data (22:00 - 07:00, every 15 min)
  const labels = [];
  const data = [];
  const colors = [];
  // 0=清醒, 1=REM, 2=浅睡, 3=深睡
  const stages = [
    // 入睡期
    0,0,2,2,3,3,3,2,2,1,1,2,2,3,3,3,2,1,1,1,2,2,3,3,3,2,2,1,1,2,2,2,3,3,2,2
  ];
  for (let h = 22; h <= 30; h++) {
    for (let m = 0; m < 60; m += 15) {
      const hh = h >= 24 ? h - 24 : h;
      labels.push(`${String(hh).padStart(2,'0')}:${String(m).padStart(2,'0')}`);
    }
  }
  stages.forEach(s => {
    data.push(s);
    colors.push(['#fbbf24','#a5b4fc','#60a5fa','#2563eb'][s]);
  });

  window.sleepStageChartInst = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: labels.slice(0, data.length),
      datasets: [{
        data: data,
        backgroundColor: colors,
        borderRadius: 2,
        barPercentage: 0.9,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { display: true, ticks: { font: { size: 9 }, maxTicksLimit: 10, color: '#999' }, grid: { display: false } },
        y: { display: false, min: -0.5, max: 3.5 }
      }
    }
  });
}

function initSleepTrendChart() {
  const canvas = document.getElementById('sleepTrendChart');
  if (!canvas || !window.Chart) return;
  const ctx = canvas.getContext('2d');

  // Get last 7 days
  const labels = [];
  const data = [];
  const targetLine = [];
  for (let i = 6; i >= 0; i--) {
    const d = new Date();
    d.setDate(d.getDate() - i);
    const dateStr = formatLocalDate(d);
    labels.push(dateStr.slice(5)); // MM-DD
    const entry = sleepLog[dateStr];
    data.push(entry ? entry.hours : 0);
    targetLine.push(8);
  }

  if (window.sleepTrendChartInst) window.sleepTrendChartInst.destroy();
  window.sleepTrendChartInst = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: '睡眠时长',
          data,
          borderColor: '#6366f1',
          backgroundColor: 'rgba(99,102,241,0.1)',
          fill: true,
          tension: 0.3,
          pointRadius: 4,
          pointBackgroundColor: '#6366f1',
        },
        {
          label: '推荐目标',
          data: targetLine,
          borderColor: '#38bdf8',
          borderDash: [6, 4],
          pointRadius: 0,
          fill: false,
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: true, position: 'bottom', labels: { font: { size: 11 } } } },
      scales: {
        x: { ticks: { font: { size: 10 }, color: '#999' }, grid: { display: false } },
        y: { min: 0, max: 12, ticks: { font: { size: 10 }, color: '#999', callback: v => v + 'h' } }
      }
    }
  });
}

/* ─── TOAST ─── */
var toastTimer = null;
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

/* ─── TDEE CALC ─── */
function recalcTDEE() {
  if (state.isEmptyProfile) {
    document.getElementById('bmr_val').textContent = '— kcal';
    document.getElementById('tdee_val').textContent = '— kcal';
    document.getElementById('intake_val').textContent = '— kcal';
    document.getElementById('intake_desc').textContent = '请先填写基本信息以生成热量建议';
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
    ? `建议摄入 ${intake.toLocaleString()} kcal，当前赤字约 ${actualDeficit} kcal`
    : `热量赤字 ${dailyDeficit} kcal，预计每周减重 ${weeklyLoss.toFixed(1)} kg`;
  updateNutritionSummary(tdee, intake, actualDeficit);
}

/* ─── SAVE PROFILE ─── */
function saveProfile() {
  state.name = document.getElementById('p_name').value;
  const profileWeight = parseFloat(document.getElementById('p_weight').value) || getCurrentWeight();
  const goalWeight = parseFloat(document.getElementById('p_goal').value) || state.goalWeight;
  const height = parseFloat(document.getElementById('p_height').value) || state.height;
  const age = parseInt(document.getElementById('p_age').value) || state.age;
  const weightCheck = validateWeightPlausibility(profileWeight, { date: getTodayLocalDate(), compareWithPrevious: false });
  if (!weightCheck.ok) { toast(weightCheck.reason); return; }
  if (!Number.isFinite(goalWeight) || goalWeight < 30 || goalWeight > 250) { toast('目标体重建议填写 30–250kg 之间的数值。'); return; }
  if (!Number.isFinite(height) || height < 120 || height > 230) { toast('身高建议填写 120–230cm 之间的数值。'); return; }
  if (!Number.isFinite(age) || age < 10 || age > 100) { toast('年龄建议填写 10–100 岁之间的数值。'); return; }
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
  // Sync food dislikes to structured backend API
  syncFoodDislikesToBackend();
  toast('档案已保存，预测曲线已更新 ✓');
}

/* ─── UPDATE HERO ─── */
function renderEmptyHero() {
  document.getElementById('heroGreeting').textContent = getGreeting() + '欢迎开始设置 👋';
  document.getElementById('heroLost').textContent = '—';
  document.getElementById('heroLeft').textContent = '—';
  document.getElementById('h_cw').textContent = '—';
  document.getElementById('h_gw').textContent = '—';
  document.getElementById('h_bmi').textContent = '—';
  document.getElementById('h_eta').textContent = '—';
  document.getElementById('heroDay').textContent = '—';
  document.getElementById('dash_bmi').textContent = '—';
  // 空档案时五个里程碑一起清成「—」，不要漏掉某格留下 demo 数值。
  ['ms_start','ms_q1','ms_q2','ms_q3','ms_gw'].forEach(function (id) {
    const el = document.getElementById(id);
    if (el) el.textContent = '—';
  });
  ['ms_start','ms_q1','ms_q2','ms_q3','ms_gw'].forEach(function (id) {
    const dot = document.getElementById(`${id}_dot`);
    if (dot) { dot.className = 'm-dot future'; dot.textContent = '○'; }
  });
  document.getElementById('navAvatar').textContent = 'ST';
  document.getElementById('reportAvatar').textContent = 'ST';
  document.getElementById('reportName').textContent = '你的健康报告';
  document.getElementById('bmi_label').textContent = '待填写';
  document.getElementById('bmiNeedle').style.left = '50%';
}

function updateHeroFromState() {
  if (state.isEmptyProfile) {
    renderEmptyHero();
    return;
  }
  const currentWeight = Number(getCurrentWeight());
  const startWeight = Number(getStartWeight());
  const goalWeight = Number(state.goalWeight);
  const height = Number(state.height);
  if (!Number.isFinite(currentWeight) || currentWeight <= 0
      || !Number.isFinite(startWeight) || startWeight <= 0
      || !Number.isFinite(goalWeight) || goalWeight <= 0
      || !Number.isFinite(height) || height <= 0) {
    renderEmptyHero();
    return;
  }
  const weeklyLoss = getWeeklyLossTarget();
  const bmi = (currentWeight / ((height/100)**2)).toFixed(1);
  const lost = (startWeight - currentWeight).toFixed(1);
  const left = (currentWeight - goalWeight).toFixed(1);
  const weeksLeft = Math.max(0, left) / weeklyLoss;
  const eta = new Date(); eta.setDate(eta.getDate() + weeksLeft*7);
  const etaYear = eta.getFullYear();
  // 没有任何体重记录时不该给出达标日期：那只是拿「目标 ÷ 默认速度」硬推出来的，
  // 会把 110→79.2 算成 2029 年达标，看着像系统坏了。
  const etaStr = weightLog.length === 0
    ? '—'
    : (etaYear === new Date().getFullYear()
        ? `${eta.getMonth()+1}/${eta.getDate()}`
        : `${etaYear}/${eta.getMonth()+1}/${eta.getDate()}`);

  // 有档案就算已经开始，哪怕还没称过体重也应该是第 1 天，不能显示「第 — 天」。
  const firstDate = weightLog[0] && weightLog[0].date;
  let dayCount = 1;
  if (firstDate) {
    const start = new Date(`${firstDate}T00:00:00`);
    const today = new Date(`${getTodayLocalDate()}T00:00:00`);
    const diff = Math.floor((today - start) / 86400000);
    if (Number.isFinite(diff)) dayCount = Math.max(1, diff + 1);
  }
  document.getElementById('heroDay').textContent = dayCount;

  document.getElementById('heroGreeting').textContent = getGreeting() + state.name + ' 👋';
  document.getElementById('heroLost').textContent = Math.max(0, lost);
  document.getElementById('heroLeft').textContent = Math.max(0, left);
  document.getElementById('h_cw').textContent = currentWeight.toFixed(1);
  document.getElementById('h_gw').textContent = state.goalWeight.toFixed(1);
  document.getElementById('h_bmi').textContent = bmi;
  document.getElementById('h_eta').textContent = etaStr;
  document.getElementById('dash_bmi').textContent = bmi;
  document.getElementById('ms_gw').textContent = state.goalWeight.toFixed(1);

  const span = Math.max(0.1, startWeight - state.goalWeight);
  const q1 = startWeight - span * 0.25;
  const q2 = startWeight - span * 0.5;
  const q3 = startWeight - span * 0.75;
  // 里程碑按 0/25/50/75/100 排，是否到达用圆点状态表示；
  // 之前把「当前」单独塞成一格，进度 0% 时它反而排在 25% 之后，读起来像已经超额。
  const marks = [
    ['start', startWeight, true],
    ['q1', q1, currentWeight <= q1],
    ['q2', q2, currentWeight <= q2],
    ['q3', q3, currentWeight <= q3],
    ['gw', state.goalWeight, currentWeight <= state.goalWeight]
  ];
  marks.forEach(([id, value, reached]) => {
    const weightEl = document.getElementById(`ms_${id}`);
    const dotEl = document.getElementById(`ms_${id}_dot`);
    if (weightEl) weightEl.textContent = value.toFixed(1);
    if (dotEl) {
      dotEl.className = `m-dot ${reached ? 'done' : 'future'}`;
      dotEl.textContent = reached ? '✓' : '○';
    }
  });
  // 第一个还没到达的节点就是「当前所处阶段」，只标这一个，避免多点抢焦点。
  const nextMark = marks.find(([, , reached]) => !reached);
  if (nextMark) {
    const dotEl = document.getElementById(`ms_${nextMark[0]}_dot`);
    if (dotEl) { dotEl.className = 'm-dot now'; dotEl.textContent = '●'; }
  }
  document.getElementById('navAvatar').textContent = state.name.slice(0,2).toUpperCase();
  document.getElementById('reportAvatar').textContent = state.name.slice(0,2).toUpperCase();
  document.getElementById('reportName').textContent = state.name + ' 的健康报告';

  // BMI needle
  const bmiVal = parseFloat(bmi);
  const bmiMeta = getBmiMeta(bmiVal);
  const bmiPct = Math.min(95, Math.max(5, ((bmiVal - 14) / (40 - 14)) * 100));
  document.getElementById('bmiNeedle').style.left = bmiPct + '%';
  let bmiText = bmiVal + ' — ' + bmiMeta.label;
  document.getElementById('bmi_label').textContent = bmiText;
}

function getGreeting() {
  const h = new Date().getHours();
  return h < 12 ? '早上好，' : h < 18 ? '下午好，' : '晚上好，';
}

/* ─── WEIGHT LOG ─── */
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
        <button onclick="editWeight('${dateStr}')" title="编辑">✏️</button>
        <button class="del-btn" onclick="deleteWeight('${dateStr}')" title="删除">🗑️</button>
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
    <button onclick="saveWeight('${dateStr}')" style="background:none;border:none;cursor:pointer;padding:2px 6px;color:var(--blue-mid);font-size:13px;">✓</button>
    <button onclick="renderLog()" style="background:none;border:none;cursor:pointer;padding:2px 6px;color:var(--red);font-size:13px;">✕</button>`;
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
  appendStructuredEvent('weight_recorded', {
    value_kg: val,
    date: dateStr,
    source_action: 'edit_weight'
  }, { eventTime: buildIsoFromLocalDate(dateStr), warnings: plausibility.severity === 'warn' ? [plausibility.reason] : [] });
  toast(plausibility.severity === 'warn' ? `已更新，建议复核：${val.toFixed(1)} kg` : `✓ 已更新 ${dateStr} 体重为 ${val.toFixed(1)} kg`);
}

function deleteWeight(dateStr) {
  if (!confirm(`确定要删除 ${dateStr} 的体重记录吗？`)) return;
  const idx = weightLog.findIndex(r => r.date === dateStr);
  if (idx === -1) return;
  weightLog.splice(idx, 1);
  if (weightLog.length > 0) state.weight = weightLog[weightLog.length - 1].w;
  else state.weight = null;
  refreshAfterWeightChange();
  appendStructuredEvent('weight_deleted', {
    date: dateStr,
    source_action: 'delete_weight'
  }, { eventTime: buildIsoFromLocalDate(dateStr) });
  toast(`已删除 ${dateStr} 的记录`);
}

function clearWeightLogOnly() {
  const ok = window.confirm('确定清空所有体重记录吗？档案基本信息会保留，预测曲线会重置。');
  if (!ok) return;
  clearWeightRecords();
  refreshAllDerivedUI({ syncBackend: true });
  appendStructuredEvent('weight_log_cleared', { source_action: 'clear_weight_log' });
  toast('已清空体重记录');
}

function addWeight() {
  const w = parseFloat(document.getElementById('weightInput').value);
  const d = document.getElementById('dateInput').value;
  if (!w || !d) { toast('请填写体重和日期'); return; }
  const plausibility = validateWeightPlausibility(w, { date: d });
  if (!plausibility.ok) { toast(plausibility.reason); return; }
  upsertWeightEntry(d, w);
  refreshAfterWeightChange();
  document.getElementById('weightInput').value = '';
  appendStructuredEvent('weight_recorded', {
    value_kg: w,
    date: d,
    source_action: 'add_weight'
  }, { eventTime: buildIsoFromLocalDate(d), warnings: plausibility.severity === 'warn' ? [plausibility.reason] : [] });
  toast(plausibility.severity === 'warn' ? `已记录，建议复核：${w.toFixed(1)} kg` : `✓ 已记录 ${w.toFixed(1)} kg`);
}

/* ─── PREDICTION CHART ─── */
let predChartInst = null;

function buildPredData() {
  const labels = [], actual = [], predicted = [], dates = [];
  const startW = getStartWeight();
  const startDate = weightLog[0]
    ? new Date(`${weightLog[0].date}T12:00:00`)
    : new Date('2025-12-20T12:00:00');
  const weeklyLoss = getWeeklyLossTarget();
  const totalDays = Math.ceil((startW - state.goalWeight) / weeklyLoss) * 7 + 28;
  const totalPts = Math.min(Math.round(totalDays / 3), 60);
  const today = getTodayLocalDate();

  for (let i = 0; i <= totalPts; i++) {
    const d = new Date(startDate); d.setDate(d.getDate() + i*3);
    const dateStr = formatLocalDate(d);
    labels.push((d.getMonth()+1)+'/'+d.getDate());
    dates.push(dateStr);
    const pval = Math.max(state.goalWeight, startW - i * (weeklyLoss * 3/7));
    predicted.push(+pval.toFixed(1));

    // match actual log data. Compare calendar strings, not a noon timestamp:
    // before noon, `d <= new Date()` would hide today's weigh-in.
    const latest = weightLog.filter(r => r.date <= dateStr).pop();
    actual.push(latest && dateStr <= today ? latest.w : null);
  }

  // The 3-day sampling grid can miss the newest weigh-in by a day or two.
  // Insert it at its chronological slot so the actual line reaches today
  // without moving the prediction horizon.
  const latest = weightLog[weightLog.length - 1];
  if (latest && latest.date && latest.date <= today && !dates.includes(latest.date)) {
    let insertAt = dates.findIndex((day) => day > latest.date);
    if (insertAt === -1) insertAt = labels.length;
    const latestDay = new Date(`${latest.date}T12:00:00`);
    const daysFromStart = Math.max(0, Math.round((latestDay - startDate) / 86400000));
    labels.splice(insertAt, 0, `${latestDay.getMonth()+1}/${latestDay.getDate()}`);
    dates.splice(insertAt, 0, latest.date);
    actual.splice(insertAt, 0, latest.w);
    predicted.splice(insertAt, 0, +Math.max(
      state.goalWeight, startW - daysFromStart * (weeklyLoss / 7)
    ).toFixed(1));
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
      { label:'实际体重', data:actual, borderColor:'#3B82F6', backgroundColor:'rgba(59,130,246,0.08)', borderWidth:2.5, pointRadius:3, pointBackgroundColor:'#3B82F6', tension:0.4, fill:true },
      { label:'预测轨迹', data:predicted, borderColor:'#38BDF8', borderWidth:1.5, borderDash:[6,4], pointRadius:0, tension:0.4 }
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

/* ─── LOG CHART ─── */
let logChartInst = null;
function initLogChart() {
  if (logChartInst) { try { logChartInst.destroy(); } catch (e) {} }
  const logScale = getWeightChartScale(weightLog.map(r => r.w));
  logChartInst = new Chart(document.getElementById('logChart'), {
    type:'line',
    data:{
      labels: weightLog.map(r=>r.date.slice(5)),
      datasets:[{ label:'体重', data:weightLog.map(r=>r.w), borderColor:'#3B82F6', backgroundColor:'rgba(59,130,246,0.07)', borderWidth:2.5, pointRadius:5, pointBackgroundColor:'#3B82F6', tension:0.35, fill:true }]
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

/* ─── MACRO CHART ─── */
function initMacroChart() {
  const macroChartEl = document.getElementById('macroChart');
  if (!macroChartEl) return;
  if (window.macroChartInst) { try { window.macroChartInst.destroy(); } catch (e) {} }
  window.macroChartInst = new Chart(macroChartEl, {
    type:'doughnut',
    data:{ labels:['蛋白质 30%','碳水 40%','脂肪 30%'], datasets:[{ data:[30,40,30], backgroundColor:['#3B82F6','#F59E0B','#38BDF8'], borderWidth:0, hoverOffset:6 }] },
    options:{ responsive:true, maintainAspectRatio:false, plugins:{ legend:{ display:false } }, cutout:'68%' }
  });
}

/* ─── EXERCISE CHART ─── */
function initExChart() {
  if (window.exChartInst) { try { window.exChartInst.destroy(); } catch (e) {} }
  window.exChartInst = new Chart(document.getElementById('exChart'), {
    type:'bar',
    data:{
      labels:['周一','周二','周三','周四','周五','周六','周日'],
      datasets:[{ label:'消耗 kcal', data:[320,280,350,320,280,150,80], backgroundColor:['#3B82F6','#60A5FA','#F59E0B','#3B82F6','#60A5FA','#38BDF8','#BFDBFE'], borderRadius:8 }]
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

/* ─── REPORT ─── */
let reportChartInst = null;


/* ─── PRODUCTS ─── */
function addToCart(name) { toast('✓ 已加入购物车：' + name); }

/* ─── INIT ─── */
// moved to DOMContentLoaded

/* ─── PRODUCT FILTER ─── */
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

/* ─── MEAL PLAN DATA ─── */
const mealPlans = [
  { // 周一
    label: "周一 · 家常高蛋白",
    breakfast: { name:"豆浆鸡蛋杂粮早餐", kcal:430, items:["无糖豆浆 300ml","水煮蛋 2个（蛋白质约13g）","玉米/红薯 150g（二选一）","无糖酸奶 100g","黄瓜或小番茄 1份"] },
    lunch: { name:"食堂鸡腿杂粮定食", kcal:590, items:["杂粮饭/半份米饭 120g","去皮鸡腿或鸡胸 150g","清炒绿叶菜 250g（少油）","番茄蛋花汤 1碗","酱汁另放，少喝汤底"] },
    dinner: { name:"清蒸鱼豆腐晚餐", kcal:450, items:["清蒸鱼 150g（少酱油）","嫩豆腐 150g","蒜蓉娃娃菜/菠菜 250g","紫薯 80g 或玉米半根","晚餐建议 17:00-19:00 完成"] },
    snack: { name:"无糖酸奶/蛋白棒二选一", kcal:160, tip:"十点半或下午四点饿的时候吃；奶茶和甜食尽量别放在这个位置" },
  },
  { // 周二
    label: "周二 · 练力量",
    breakfast: { name:"训练前中式早餐", kcal:470, items:["全麦馒头 1个或全麦吐司 2片","鸡蛋 2个","无糖豆浆 300ml","香蕉半根","训练前 1-2 小时吃完"] },
    lunch: { name:"瘦牛肉双菜午餐", kcal:620, items:["杂粮饭 100g","瘦牛肉 120g","凉拌黄瓜 + 生菜 2份","豆腐汤/紫菜汤 1碗","少油少酱"] },
    dinner: { name:"训练后恢复晚餐", kcal:450, items:["虾仁/鸡胸 140g","蒸红薯 100g","清炒菠菜或西兰花 250g","番茄豆腐汤","训练后 1-2 小时内进食"] },
    snack: { name:"牛奶/乳清蛋白", kcal:150, tip:"练完补一份就够，不用再叠零食" },
  },
  { // 周三
    label: "周三 · HIIT 日",
    breakfast: { name:"轻量控糖早餐", kcal:380, items:["燕麦粥 50g","水煮蛋 1个","低脂牛奶 200ml","草莓/苹果 1份"] },
    lunch: { name:"麻辣烫清汤版", kcal:540, items:["清汤底 + 绿叶菜/菌菇/海带","豆腐 150g + 虾/鸡肉 120g","粉面减半或不加","少蘸料，避免麻酱和宽粉"] },
    dinner: { name:"清淡收口晚餐", kcal:430, items:["清炒虾仁 100g","杂粮饭 80g","蒸西葫芦+香菇","冬瓜汤或番茄汤"] },
    snack: { name:"代餐奶昔（HIIT 前可选）", kcal:200, tip:"空腹练才需要，别把它当成每次训练前的固定动作" },
  },
  { // 周四
    label: "周四 · 有氧后",
    breakfast: { name:"燕麦牛奶早餐", kcal:430, items:["燕麦 40g","低脂牛奶 250ml","鸡蛋 2个","小番茄 1份","黑咖啡/清茶可选"] },
    lunch: { name:"三文鱼或鳕鱼套餐", kcal:600, items:["清蒸三文鱼/鳕鱼 130g","杂粮饭 100g","西兰花 + 胡萝卜 250g","清汤 1碗"] },
    dinner: { name:"豆腐虾仁轻食", kcal:420, items:["嫩豆腐 200g","白灼虾仁 80g","蒜蓉菠菜 200g","萝卜或冬瓜清汤"] },
    snack: { name:"无糖酸奶 + 坚果", kcal:180, tip:"下午三四点吃，坚果抓一小把就停" },
  },
  { // 周五
    label: "周五 · 再练一次力量",
    breakfast: { name:"高蛋白卷饼早餐", kcal:460, items:["鸡蛋卷 2个蛋 + 全麦饼 1张","无糖豆浆 250ml","黄瓜条/生菜","低脂奶酪少量"] },
    lunch: { name:"鸡腿米饭双菜餐", kcal:590, items:["去皮鸡腿肉 130g","糙米饭 100g","凉拌木耳 + 青菜","紫菜蛋花汤"] },
    dinner: { name:"鱼类清淡晚餐", kcal:450, items:["清蒸鱼 150g","玉米 100g","炒西兰花+蘑菇","豆腐汤"] },
    snack: { name:"蛋白棒/牛奶二选一", kcal:180, tip:"饿了再补；别因为写着高蛋白就多吃一根" },
  },
  { // 周六 弹性日
    label: "周六 · 外食留点余地（+200 kcal）",
    breakfast: { name:"周末家常早餐", kcal:520, items:["全麦面包/馒头 2份","鸡蛋 2个","牛奶 250ml","水果 1份","坚果少量"] },
    lunch: { name:"聚餐/外卖应对方案", kcal:700, items:["先点鱼虾、鸡肉、豆腐和青菜","主食半份即可，不抢第一口","火锅优先清汤、瘦肉、豆制品","避免油炸甜口和酒精叠加","吃到七八分饱就停"] },
    dinner: { name:"轻补晚餐", kcal:380, items:["若午餐超标，晚餐回到豆腐+蔬菜+汤","可以用代餐替换其中一餐","温水 500ml，少喝含糖饮料"] },
    snack: { name:"水果 200g（低糖优先）", kcal:100, tip:"优先草莓、蓝莓、苹果；榴莲、荔枝尝两口就行" },
  },
  { // 周日
    label: "周日 · 收一收",
    breakfast: { name:"温和恢复早餐", kcal:400, items:["燕麦粥 60g","低脂牛奶 200ml","鸡蛋 1个","苹果/橙子 1份"] },
    lunch: { name:"家常均衡午餐", kcal:560, items:["杂粮饭 100g","清炒豆角+瘦肉片 80g","凉拌黄瓜","蛋花汤"] },
    dinner: { name:"轻量恢复晚餐", kcal:400, items:["蔬菜豆腐汤（大量）","荞麦面 60g","蒸鸡蛋羹 1个","清炒绿叶菜"] },
    snack: { name:"代餐奶昔（可选）", kcal:200, tip:"休息日不用非得喝代餐，全天别吃超就行" },
  },
];

function switchDay(idx, btn) {
  document.querySelectorAll('.day-tab').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  const d = mealPlans[idx];
  document.getElementById('mealPlanContainer').innerHTML = `
    <div style="font-size:14px;font-weight:600;color:var(--text);margin-bottom:14px;">${d.label}</div>
    <div class="meal-plan-grid">
      ${renderMeal('🌅 早餐', d.breakfast, '#3B82F6')}
      ${renderMeal('☀️ 午餐', d.lunch, '#6366F1')}
      ${renderMeal('🌙 晚餐', d.dinner, '#0EA5E9')}
    </div>
    <div style="padding:12px 16px;background:linear-gradient(135deg,var(--blue-xlight),#EEF2FF);border-radius:var(--radius);display:flex;align-items:center;gap:12px;">
      <div style="font-size:20px;">🌿</div>
      <div>
        <div style="font-size:13px;font-weight:500;color:var(--text);">加餐建议 · ${d.snack.name} <span style="color:var(--blue);">${d.snack.kcal} kcal</span></div>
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
    <div style="font-size:12px;color:var(--text2);line-height:2;">${meal.items.map(i=>`• ${i}`).join('<br>')}</div>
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
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`(.+?)`/g, '<code>$1</code>');
}

function renderAiReportText(text) {
  return escapeHtml(text || '').replace(/\n/g, '<br>');
}

function renderAiReportMarkdown(text) {
  const sections = parseMarkdownSections(text || '');
  if (!sections.length) return renderAiReportText(text);
  const html = sections.map(section => {
    const title = escapeHtml(section.title || '');
    const items = (section.items || [])
      .filter(isUsefulReportLine)
      .map(line => {
        const cleaned = normalizeMarkdownLine(line);
        if (!cleaned) return '';
        const isBullet = /^[-*•]\s+/.test(String(line || '').trim());
        return isBullet
          ? `<div class="ai-bullet">${markdownInline(cleaned)}</div>`
          : `<p>${markdownInline(cleaned)}</p>`;
      })
      .join('');
    return `<h2>${title}</h2>${items}`;
  }).join('');
  return html || renderAiReportText(text);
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
    const scoped = localStorage.getItem(reportCacheKey());
    const raw = scoped || (getApiUserId() === 'default' ? localStorage.getItem(REPORT_CACHE_KEY) : null);
    if (!raw) return null;
    const cache = JSON.parse(raw);
    if (!cache || !cache.savedAt || !cache.reportText) return null;
    // 只保留当天生成的报告；跨天视为无缓存，回到生成引导页（不会自动 POST）。
    if (cache.savedDate !== getTodayLocalDate()) return null;
    // 签名不一致不丢弃旧报告：仍展示当日旧报告，但打 stale 标记提示数据已变更。
    cache.stale = cache.signature !== signature;
    return cache;
  } catch {
    return null;
  }
}

function saveCachedAiReport(signature, reportText, fallbackUsed = false, reportId = '') {
  const payload = {
    signature,
    reportText,
    fallbackUsed,
    reportId: reportId || '',
    savedDate: getTodayLocalDate(),
    savedAt: Date.now()
  };
  localStorage.setItem(reportCacheKey(), JSON.stringify(payload));
}

function clearCachedAiReport() {
  localStorage.removeItem(reportCacheKey());
  if (getApiUserId() === 'default') localStorage.removeItem(REPORT_CACHE_KEY);
}

function clearAllReportCaches() {
  // 退出登录 / 切换账号时清掉所有账号的本地报告副本，避免上一个账号的报告串号展示。
  try {
    Object.keys(localStorage)
      .filter((k) => k === REPORT_CACHE_KEY || k.startsWith(REPORT_CACHE_KEY + '.'))
      .forEach((k) => localStorage.removeItem(k));
  } catch (e) {}
}

function setReportStaleBanner(show) {
  const el = document.getElementById('reportStaleBanner');
  if (el) el.style.display = show ? 'flex' : 'none';
}

function setReportSource(mode, fallbackUsed = false) {
  const monthEl = document.getElementById('reportMonth');
  const statusEl = document.getElementById('reportGenStatus');
  if (monthEl) {
    const month = new Date().getMonth() + 1;
    monthEl.textContent = mode === 'llm'
      ? `${month}月报告${fallbackUsed ? ' · 本地版' : ''}`
      : `${month}月本地版`;
  }
  if (statusEl) {
    statusEl.textContent = mode === 'llm'
      ? (fallbackUsed ? '详细服务暂不可用，先看本地版' : '当前展示本月报告')
      : '当前展示本地版';
  }
}

function updateReportButtons(mode = 'initial', fallbackUsed = false) {
  const primaryBtn = document.getElementById('genAiBtn');
  const secondaryBtn = document.getElementById('genLocalBtn');
  if (!primaryBtn || !secondaryBtn) return;

  const statusEl = document.getElementById('reportGenStatus');
  const readiness = getReportReadiness();
  if (!readiness.ok && mode === 'initial') {
    primaryBtn.textContent = '记录满 7 天后生成';
    primaryBtn.onclick = () => showReportNotReadyMessage(readiness);
    secondaryBtn.textContent = '记录满 7 天后生成';
    secondaryBtn.onclick = () => showReportNotReadyMessage(readiness);
    if (statusEl) {
      statusEl.textContent = `健康报告需要至少 7 天数据；当前约 ${readiness.days || 0} 天，还差 ${readiness.missingDays || 7} 天`;
    }
    return;
  }

  const signature = getCurrentReportCacheSignature(buildBaseReportContext(), buildUserContext());
  const hasCache = !!loadCachedAiReport(signature);

  if (mode === 'llm_ready') {
    primaryBtn.textContent = '查看本月报告';
    primaryBtn.onclick = () => viewCurrentReport();
    secondaryBtn.textContent = '快速生成本地版';
    secondaryBtn.onclick = () => generateReport('local');
    return;
  }

  if (mode === 'llm_fallback') {
    primaryBtn.textContent = '查看本月报告';
    primaryBtn.onclick = () => viewCurrentReport();
    secondaryBtn.textContent = '快速生成本地版';
    secondaryBtn.onclick = () => generateReport('local');
    return;
  }

  if (mode === 'local_ready') {
    primaryBtn.textContent = hasCache ? '查看本月报告' : '生成报告';
    primaryBtn.onclick = () => generateReport('llm');
    secondaryBtn.textContent = '查看本地版';
    secondaryBtn.onclick = () => viewCurrentReport();
    return;
  }

  primaryBtn.textContent = hasCache ? '查看本月报告' : '生成报告';
  primaryBtn.onclick = () => generateReport('llm');
  secondaryBtn.textContent = '快速生成本地版';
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
  const demoMode = getDemoFlag();
  const isDemo = demoMode === 'true' || demoMode === 'demo1' || demoMode === 'demo2';
  const isDemo2 = demoMode === 'demo2';
  const productPrefs = (state.productPreferences || []).slice(0, 4);
  const productLine = productPrefs.length
    ? `你之前勾选过：${productPrefs.join('、')}。这些东西只解决“忙的时候怎么吃”，不负责让你掉秤。先挑一个最常出问题的场景用起来，比如早餐来不及、下午总想点奶茶，或外卖缺蛋白。`
    : '1. 正餐先补蛋白：鸡胸肉、鱼虾、鸡蛋、豆腐、无糖酸奶。\n2. 代餐只替一餐：早餐或加班晚餐缺口明显时再用，别连续几餐都靠它。\n3. 记录比产品重要：饮食、饮水和体重记清楚，才知道问题出在哪。';
  const demoLine = isDemo2
    ? '这是一份平台期复盘：两个月体重基本没动，先看饮料、周末外卖、蛋白质和运动量这几个地方。'
    : isDemo
    ? '这是一份 20 周的减重复盘，重点看长期趋势和习惯能不能维持。'
    : '下面是根据你目前记录生成的分析。数据不多的地方，我会说得保守一些。';
  const stateTone = isDemo2
    ? '更像执行上的停滞，不像生理平台。下一阶段先抓饮料、周末外卖、蛋白和运动频率。'
    : '方向没问题，下一步把注意力放到体脂、腰围、体能和力量。';

  return [
    '# 本月健康报告',
    '## 当前状态',
    `${demoLine} 当前体重 **${curW.toFixed(1)}kg**，BMI **${bmi}**，累计下降 **${lost}kg**，距离目标还差 **${remaining.toFixed(1)}kg**。${stateTone}`,
    '## 体重趋势',
    lost > 0
      ? `- 从记录看，体重整体在往下走。\n- 单日涨 1–2kg 多半和盐分、碳水、睡眠、水分有关，不用因为一天的数字就大幅节食。\n- 看 7 日均值，比盯单点更准。`
      : `- 目前下降趋势还不明显。\n- 先把称重、饮食和运动记录连续做满 7 天，再判断真实变化。`,
    '## 饮食与饮水',
    `- 今天记了 **${todayTotals.kcal.toLocaleString()} kcal**。\n- 蛋白质 **${todayTotals.protein}g / ${targets.protein}g**。\n- 饮水 **${todayTotals.water}ml / ${targets.water}ml**（${waterPct}%）。\n- ${proteinGap > 0 ? `还差约 **${proteinGap}g** 蛋白质，可以用鸡蛋、鱼虾、豆腐、牛奶或即食鸡胸肉补上。` : '蛋白质完成得不错，晚餐少油少盐就行。'}`,
    '## 运动与恢复',
    '- 每周 150–300 分钟中等强度活动，再加 2–3 次力量训练。\n- 体重较大或膝踝不舒服时，优先快走、骑行、椭圆机、游泳和弹力带。\n- 低冲击能坚持，比硬撑着跑跳更有用。',
    '## 产品怎么用',
    productLine,
    '## 接下来先做 3 件事',
    '1. 工作日午餐固定成“半份主食 + 一掌心蛋白 + 两份蔬菜”。\n2. 每周两次力量训练，记一下深蹲、推、拉和核心做了多少。\n3. 每天同一时间称重，看 7 日均值，别被单日波动带跑。',
    '## 风险提醒',
    errorMessage ? `> 这次报告用了本地规则增强，原因：${errorMessage}` : '> 报告基于本地记录生成。如果出现快速涨重、浮肿、气短、胸闷，先复核记录，并及时咨询医生。'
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
    return title ? `${title}${desc ? '：' + desc : ''}` : '';
  }).filter(Boolean);

  return `【本地报告基础，事实和数字都要保留】
报告标题：${getPlainTextById('reportName')}
综合评分：${getPlainTextById('scoreNum')}；评分结论：${getPlainTextById('scoreTitle')}；说明：${getPlainTextById('scoreText')}
累计减重：${getPlainTextById('rpt_lost')}（${getPlainTextById('rpt_lost_sub')}）
当前 BMI：${getPlainTextById('rpt_bmi')}（${getPlainTextById('rpt_bmi_sub')}）
记录次数：${getPlainTextById('rpt_days')}
预计还需：${getPlainTextById('rpt_weeks')}（${getPlainTextById('rpt_weeks_sub')}）
目标进度：起始 ${getPlainTextById('rpt_start_w')}kg；当前 ${getPlainTextById('rpt_cur_w')}kg；目标 ${getPlainTextById('rpt_goal_w')}kg；已完成 ${getPlainTextById('rpt_pct')}；还差 ${getPlainTextById('rpt_remaining')}kg
体重趋势：${getPlainTextById('insightWeight')}
饮食与营养：${getPlainTextById('insightNutrition')}
下月行动建议：守住蛋白质底线；从减重转向塑形；稳定称重和水分
产品推荐：${productCards.join('；') || '暂无'}

【改写要求】
1. 以本地报告为基础扩写，不要改数字、日期和结论，也不要编造没记录过的数据。
2. 可以合并重复表达，但要覆盖评分、体重趋势、BMI、记录次数、目标进度、饮食饮水、行动建议和产品建议。
3. 按 Markdown 二级标题分区。写得具体、平实，像给本人做复盘；少用口号、排比和“显著提升”“全面改善”这类词。`;
}

function normalizeMarkdownLine(line) {
  return String(line || '')
    .replace(/^#{1,6}\s*/, '')
    .replace(/^[-*•]\s+/, '')
    .replace(/^\d+[.)、]\s+/, '')
    .replace(/^>\s*/, '')
    .replace(/\|/g, ' · ')
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/`(.+?)`/g, '$1')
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
    if (!current) current = { title: '报告摘要', items: [] };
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
    .filter(line => !/^[-·\s]+$/.test(line));
}

function buildReportInsightBlock({ icon, iconBg, background, title, lines, limit = 3 }) {
  if (!lines || !lines.length) return '';
  const displayLines = lines
    .filter(Boolean)
    .slice(0, limit)
    .map(line => line.length > 86 ? `${line.slice(0, 84)}…` : line);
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
    return ['这段时间做得不错', `累计减了 ${lost}kg，BMI 到 ${bmi}（${bmiLabel}），总进度 ${pct}%。接下来别急着加码，把现在的吃、练、睡守住。`];
  }
  if (score >= 70) {
    return ['整体在往好的方向走', `累计减重 ${lost}kg，BMI ${bmi}（${bmiLabel}），进度 ${pct}%。还能再稳一点：饮食记录别断，每周保住两次力量，水喝够。`];
  }
  if (score >= 55) {
    return ['进度有点慢', `目前减了 ${lost}kg，进度 ${pct}%。先别极端节食，查一下外卖的油、饮料零食、周末吃多和运动次数，通常问题在这几个地方。`];
  }
  return ['先重新开始，不用推倒重来', `目前减重效果还不明显，BMI ${bmi}（${bmiLabel}）。先把 7 天的饮食、饮水、运动和体重记完整，再定一个小目标。`];
}

function getDefaultReportActionCards() {
  return [
    {
      icon: '🥗',
      background: 'var(--blue-xlight)',
      title: '先把蛋白质吃够',
      text: '工作日优先保证鸡胸肉、鱼、蛋、豆腐，晚餐清淡但别空腹，减脂期先保住肌肉。'
    },
    {
      icon: '🏃',
      background: 'var(--sky-light)',
      title: '加一点力量训练',
      text: '每周 3 次有氧，再加 2 次力量；下一阶段看腰围和体能，不只看体重。'
    },
    {
      icon: '😴',
      background: '#eaf3ff',
      title: '称重和喝水固定下来',
      text: '每天早起空腹称重；平时喝水 1500–1700ml，运动或天热到 2000–2400ml；单日 1–2kg 波动先看水分和盐分。'
    }
  ];
}

function getDefaultReportProductCards() {
  return [
    {
      icon: '🥤',
      title: 'Optislim VLCD Classic 奶昔',
      text: '一袋 165 kcal，适合固定早餐或晚餐'
    },
    {
      icon: '💊',
      title: '薄荷健康 每日燃代餐奶昔',
      text: '先记录，再决定要不要替一餐'
    },
    {
      icon: '🍗',
      title: '鲨鱼菲特 即食鸡胸肉',
      text: '食堂外卖缺蛋白时补一包'
    },
    {
      icon: '🌿',
      title: 'OPTIFAST VLCD ProteinPlus 奶昔',
      text: '蛋白 28g；严格替餐前先问医生'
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
        <div style="font-size:12px;color:var(--blue);margin-top:4px;">→ 查看产品</div>
      </div>
    </div>
  `).join('');
}

function parseLabeledLine(line, fallbackTitle) {
  const cleaned = normalizeMarkdownLine(line);
  const match = cleaned.match(/^([^：:]{2,24})[：:]\s*(.+)$/);
  if (match) {
    return { title: match[1].trim(), text: match[2].trim() };
  }
  return { title: fallbackTitle, text: cleaned };
}

function pickActionIcon(title, text, index) {
  const source = `${title} ${text}`;
  if (/蛋白|饮食|早餐|午餐|晚餐|外卖|饮水/.test(source)) return '🥗';
  if (/运动|力量|步行|骑行|有氧|训练|恢复/.test(source)) return '🏃';
  if (/睡眠|作息|称重|复盘|记录|水分/.test(source)) return '😴';
  return ['🥗', '🏃', '😴'][index % 3];
}

function pickProductIcon(title, text, index) {
  const source = `${title} ${text}`;
  if (/鸡胸|蛋白|牛肉|酸奶|豆腐/.test(source)) return '🍗';
  if (/奶昔|代餐|冲泡/.test(source)) return '🥤';
  if (/维生素|矿物质|补剂/.test(source)) return '💊';
  if (/轻食|沙拉|谷物|植物/.test(source)) return '🌿';
  return ['🥤', '💊', '🍗', '🌿'][index % 4];
}

function applyEnhancedReportToBase(text) {
  const sections = parseMarkdownSections(text);
  if (!sections.length) return false;

  const summarySection = findReportSection(sections, [/一句话结论/, /当前状态/, /总结/, /概览/]);
  const weightSection = findReportSection(sections, [/主要发现/, /体重/, /趋势/]);
  const dataQualitySection = findReportSection(sections, [/数据质量/]);
  const dietSection = findReportSection(sections, [/饮食/, /饮水/, /营养/]);
  const moveSection = findReportSection(sections, [/运动/, /恢复/]);
  const productSection = findReportSection(sections, [/产品/, /工具/, /代餐/]);
  const riskSection = findReportSection(sections, [/需要留意/, /风险/, /提醒/, /注意/]);
  const actionSection = findReportSection(sections, [/下一步/, /动作/, /计划/, /建议/]);

  const summaryLines = getSectionLines(summarySection);
  const weightLines = getSectionLines(weightSection);
  const dataQualityLines = getSectionLines(dataQualitySection);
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
        icon: '✅',
        iconBg: '#dbeafe',
        background: '#eaf3ff',
        title: '整体状态',
        lines: summaryLines.length > 1 ? summaryLines : summaryLines.slice(0, 1)
      }),
      buildReportInsightBlock({
        icon: '🧭',
        iconBg: 'var(--blue-light)',
        background: 'var(--blue-xlight)',
        title: '趋势明细',
        lines: weightLines
      }),
      buildReportInsightBlock({
        icon: '⚠️',
        iconBg: '#dbeafe',
        background: '#eef5ff',
        title: '风险与数据质量',
        lines: [...dataQualityLines, ...riskLines]
      })
    ]);
    if (extraWeight) weightEl.innerHTML += extraWeight;
  }

  const nutritionEl = document.getElementById('insightNutrition');
  if (nutritionEl) {
    const extraNutrition = buildReportInsightRow([
      buildReportInsightBlock({
        icon: '🥗',
        iconBg: '#dbeafe',
        background: '#eaf3ff',
        title: '饮食明细',
        lines: dietLines
      }),
      buildReportInsightBlock({
        icon: '🏃',
        iconBg: '#BFDBFE',
        background: 'var(--sky-light)',
        title: '运动与恢复',
        lines: moveLines
      })
    ]);
    if (extraNutrition) nutritionEl.innerHTML += extraNutrition;
  }

  const defaultActionCards = getDefaultReportActionCards();
  const enhancedActionCards = actionLines.slice(0, 3).map((line, index) => {
    const parsed = parseLabeledLine(line, `重点动作 ${index + 1}`);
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
    const parsed = parseLabeledLine(line, `推荐方案 ${index + 1}`);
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
  const genArea = document.getElementById('reportGenArea');
  if (contentEl) contentEl.style.display = 'block';
  // 报告已经出来后，顶部那张“生成报告”空态卡就不再占一整屏；
  // 需要重新生成时走报告底部的“重新生成报告”。
  if (genArea) genArea.style.display = 'none';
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
      reason: '记录天数不足'
    };
  }
  const first = new Date(validDates[0]);
  const last = new Date(validDates[validDates.length - 1]);
  const spanDays = Math.floor((last - first) / 86400000) + 1;
  return {
    ok: spanDays >= 7,
    days: spanDays,
    missingDays: Math.max(0, 7 - spanDays),
    reason: spanDays >= 7 ? '' : '数据周期不足'
  };
}

function showReportNotReadyMessage(readiness) {
  const statusEl = document.getElementById('reportGenStatus');
  const contentEl = document.getElementById('reportContent');
  if (contentEl) contentEl.style.display = 'none';
  const days = readiness.days || 0;
  const missing = readiness.missingDays || 7;
  const msg = `暂时还不能生成健康报告：当前有效数据周期约 ${days} 天，至少需要连续 7 天。`;
  if (statusEl) {
    statusEl.innerHTML = `
      <div style="max-width:520px;margin:0 auto;line-height:1.7;color:var(--text2);">
        <strong style="color:var(--text);">先记满 7 天，再生成报告。</strong><br>
        当前有效数据周期约 <strong>${days}</strong> 天，还差 <strong>${missing}</strong> 天。7 天内才能看到基础趋势，避免把盐分、饮水、睡眠或单次称重误差当成真实变化。
        <br>这几天可以继续记录体重、饮食、饮水和运动；满 7 天后再生成，报告会更准确也更像一份真正的健康总结。
      </div>`;
  }
  toast(msg);
}

function renderBaseReport(options = {}) {
  const reveal = options.reveal !== false;
  const now = new Date();
  document.getElementById('reportDate').textContent = now.toLocaleDateString('zh-CN');
  const reportPeriodEl = document.getElementById('reportPeriod');
  if (reportPeriodEl) {
    if (weightLog.length && weightLog[0].date) {
      const start = new Date(`${weightLog[0].date}T00:00:00`);
      const diff = Math.floor((new Date(`${getTodayLocalDate()}T00:00:00`) - start) / 86400000);
      reportPeriodEl.textContent = `${Math.max(1, diff + 1)} 天`;
    } else {
      reportPeriodEl.textContent = '—';
    }
  }
  const displayName = state.name || '你';
  document.getElementById('reportName').textContent = displayName + ' 的健康报告';
  document.getElementById('reportAvatar').textContent = displayName.slice(0,2).toUpperCase();

  // 空账号也会走到这里（刚注册、还没填身高体重）：所有体重一律按数字兜底。
  // 否则 curW 是 null 时 curW.toFixed 会抛错，把整段报告渲染打断，
  // 表现就是页面上弹「遇到一点问题」而看不出哪里坏了。
  const toNum = (v) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : 0; };
  const startW = toNum(getStartWeight());
  const curW = toNum(getCurrentWeight());
  const goalW = toNum(state.goalWeight) || curW;
  const weeklyLoss = getWeeklyLossTarget() || 0.5;
  const lost = +(startW - curW).toFixed(1);
  const remaining = +(curW - goalW).toFixed(1);
  const totalNeed = Math.max(0.1, startW - goalW);
  const pct = Math.max(0, Math.min(100, Math.round((lost / totalNeed) * 100)));
  const weeksLeft = Math.max(0, Math.ceil(Math.max(0, remaining) / Math.max(0.1, weeklyLoss)));
  const heightM = toNum(state.height) / 100;
  const bmi = heightM > 0 ? +(curW / (heightM ** 2)).toFixed(1) : 0;
  const bmiLabel = bmi === 0 ? '待填写' : bmi < 18.5 ? '偏瘦' : bmi < 24 ? '正常' : bmi < 28 ? '轻度超重' : '肥胖';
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
  const favoriteFoodText = state.favoriteFoods ? `常吃的有 ${escapeHtml(state.favoriteFoods)}。做法上少油少糖，先把蛋白质吃够。` : '鸡蛋、鱼虾、鸡胸肉、牛肉、豆腐、无糖酸奶，挑几样常备。';
  const dietaryText = state.dietaryPreferences ? `你填过的饮食偏好：${escapeHtml(state.dietaryPreferences)}。` : '还没填忌口和外卖习惯，可以到档案里补一下。';
  const productText = state.productPreferences?.length
    ? `你勾过 ${escapeHtml(state.productPreferences.slice(0, 4).join('、'))}。它们只解决忙的时候怎么吃，不负责让你掉秤。`
    : '要买代餐或轻食，先看蛋白质、糖和份量，别只看包装上的“低脂”。';

  document.getElementById('rpt_lost').innerHTML = lost + '<span class="unit">kg</span>';
  document.getElementById('rpt_lost_sub').textContent = lost > 0
    ? `比起点少了 ${lost.toFixed(1)}kg`
    : lost < 0 ? `比起点重了 ${Math.abs(lost).toFixed(1)}kg` : '和起点差不多';
  document.getElementById('rpt_bmi').textContent = bmi;
  document.getElementById('rpt_bmi_sub').textContent = bmiLabel;
  document.getElementById('rpt_days').innerHTML = weightLog.length + '<span class="unit">次</span>';
  // 没有体重记录时，「还需要 154 周」只是拿默认速度硬除出来的，说明不了任何事。
  document.getElementById('rpt_weeks').innerHTML = weightLog.length === 0
    ? '—<span class="unit">周</span>'
    : weeksLeft + '<span class="unit">周</span>';
  document.getElementById('rpt_weeks_sub').textContent = weightLog.length === 0
    ? '记录体重后预估'
    : `按${weeklyLoss}kg/周速度`;
  document.getElementById('rpt_start_w').textContent = startW;
  document.getElementById('rpt_cur_w').textContent = curW.toFixed(1);
  document.getElementById('rpt_goal_w').textContent = goalW;
  document.getElementById('rpt_remaining').textContent = Math.max(0, remaining).toFixed(1);
  document.getElementById('scoreNum').textContent = score;

  document.getElementById('rpt_progress_bar').style.width = pct + '%';
  document.getElementById('rpt_pct').textContent = pct + '%';

  const [stitle, stext] = getScoreCopy(score, { lost, pct, bmi, bmiLabel });
  document.getElementById('scoreTitle').textContent = stitle;
  document.getElementById('scoreText').textContent = stext;

  const hasRebound = weightLog.some((r,i,a) => i > 0 && r.w > a[i-1].w);
  let avgWeekly = 0;
  if (weightLog.length > 1 && weightLog[0].date) {
    const first = new Date(`${weightLog[0].date}T00:00:00`);
    const last = new Date(`${weightLog[weightLog.length - 1].date}T00:00:00`);
    const weeks = Math.max(1, (last - first) / (7 * 86400000));
    avgWeekly = lost / weeks;
  }
  const trendTitle = lost <= 0
    ? '基本没动'
    : avgWeekly < weeklyLoss * 0.5 ? '掉得有点慢' : '在按计划往下走';
  const trendText = lost <= 0
    ? `共记录 ${weightLog.length} 次，体重和起点差不多。先别急着节食，把最近两周的饮食和饮水记完整，再看问题出在哪。`
    : avgWeekly < weeklyLoss * 0.5
      ? `共记录 ${weightLog.length} 次，累计减重 ${lost}kg，平均每周约 ${avgWeekly.toFixed(2)}kg，低于目标的 ${weeklyLoss}kg。先查饮食记录有没有漏、周末有没有吃超，再决定要不要加运动。`
      : `共记录 ${weightLog.length} 次，累计减重 ${lost}kg，平均每周约 ${avgWeekly.toFixed(2)}kg，接近目标的 ${weeklyLoss}kg。按这个节奏走就行，不用再加码。`;
  document.getElementById('insightWeight').innerHTML = `
    <div class="report-insight-row">
      <div class="report-insight" style="background:var(--blue-xlight);">
        <div class="insight-icon" style="background:var(--blue-light);">📉</div>
        <div class="insight-body">
          <div class="insight-title">${trendTitle}</div>
          <div class="insight-text">${trendText}</div>
        </div>
      </div>
      ${hasRebound ? '<div class="report-insight" style="background:#eef5ff;"><div class="insight-icon" style="background:#dbeafe;">⚠️</div><div class="insight-body"><div class="insight-title">中间有回升</div><div class="insight-text">记录里体重有回升，先看是不是周末吃多、盐分或水分；继续记，别因为一两天的数字就大幅节食。</div></div></div>' : '<div class="report-insight" style="background:#eaf3ff;"><div class="insight-icon" style="background:#dbeafe;">✅</div><div class="insight-body"><div class="insight-title">没有明显回升</div><div class="insight-text">整段记录基本在往下走。继续保持称重和记录，不用天天盯小数点。</div></div></div>'}
    </div>
  `;

  const calorieLine = calorieGap > 0
    ? `今天还能安排约 ${calorieGap.toLocaleString()} kcal`
    : `今天已经超出约 ${Math.abs((intake || 0) - todayTotals.kcal).toLocaleString()} kcal`;
  document.getElementById('insightNutrition').innerHTML = `
    <div class="report-insight" style="background:#eaf3ff;">
      <div class="insight-icon" style="background:#dbeafe;">✅</div>
      <div class="insight-body">
        <div class="insight-title">热量和三大营养素</div>
        <div class="insight-text">每日推荐摄入约 ${intake.toLocaleString()} kcal，赤字约 ${deficit.toLocaleString()} kcal。今天记了 ${todayTotals.kcal.toLocaleString()} kcal，${calorieLine}；蛋白质 ${todayTotals.protein}g / ${targets.protein}g（${proteinPct}%），碳水 ${todayTotals.carbs}g / ${targets.carbs}g，脂肪 ${todayTotals.fat}g / ${targets.fat}g。</div>
      </div>
    </div>
    <div class="report-insight" style="background:var(--blue-xlight);margin-bottom:10px;">
      <div class="insight-icon" style="background:var(--blue-light);">🍱</div>
      <div class="insight-body">
        <div class="insight-title">吃了什么，偏好是什么</div>
        <div class="insight-text">${dietaryText} ${favoriteFoodText} 早餐先把蛋白质吃够；午餐主食半份、少油；晚餐用蔬菜和蛋白收口，别白天饿着、晚上补回来。</div>
      </div>
    </div>
    <div class="report-insight" style="background:#eef5ff;margin-bottom:10px;">
      <div class="insight-icon" style="background:#dbeafe;">💧</div>
      <div class="insight-body">
        <div class="insight-title">水喝得${waterPct >= 90 ? '差不多' : '少了点'}</div>
        <div class="insight-text">今天饮水 ${todayTotals.water}ml / ${targets.water}ml（${waterPct}%）。如果运动、出汗、外卖偏咸，或者体重短期上浮，先看盐分、饮水、睡眠和排便，别立刻断食或加练补回来。</div>
      </div>
    </div>
    <div class="report-insight" style="background:#eaf3ff;">
      <div class="insight-icon" style="background:#dbeafe;">🛒</div>
      <div class="insight-body">
        <div class="insight-title">产品怎么用</div>
        <div class="insight-text">${productText}</div>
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
        label: '体重', data: weightLog.map(r => r.w),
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

function reportSleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function renderReportQueueStatus(queue = {}) {
  const el = document.getElementById('reportQueueStatus');
  if (!el) return;
  const queued = Math.max(0, Number(queue.queued) || 0);
  const running = Math.max(0, Number(queue.running) || 0);
  if (queued > 0) {
    el.innerHTML = `<span class="queue-dot busy"></span>当前积压 <strong>${queued}</strong> 份报告，正在生成 <strong>${running}</strong> 份`;
  } else if (running > 0) {
    el.innerHTML = `<span class="queue-dot"></span>当前无积压，正在生成 <strong>${running}</strong> 份报告`;
  } else {
    // 队列空闲不等于现在就能生成：记录天数不够时按钮是禁用态，
    // 这里再说「可直接生成」就和按钮自相矛盾了。
    const readiness = (typeof getReportReadiness === 'function') ? getReportReadiness() : { ok: true };
    el.innerHTML = readiness.ok
      ? '<span class="queue-dot idle"></span>当前队列空闲，可直接生成'
      : '<span class="queue-dot idle"></span>当前队列空闲；记录满 7 天后即可生成';
  }
}

async function refreshReportQueueStatus() {
  const el = document.getElementById('reportQueueStatus');
  if (!el) return;
  if (!(authState && authState.token)) {
    el.innerHTML = '<span class="queue-dot idle"></span>未登录演示模式：生成时显示排队进度';
    return;
  }
  try {
    const resp = await fetch('/api/v2/ai-health-report/stats', {
      headers: { ...authHeaders() },
      cache: 'no-store'
    });
    if (!resp.ok) throw new Error('queue stats ' + resp.status);
    const data = await resp.json();
    renderReportQueueStatus(data.concurrency || {});
  } catch (err) {
    el.innerHTML = '<span class="queue-dot idle"></span>队列状态暂时不可用，生成请求仍会正常排队';
  }
}

async function pollReportJob(reportId, useV2, statusEl) {
  const base = useV2 ? '/api/v2' : '';
  const deadline = Date.now() + 240000;
  while (Date.now() < deadline) {
    await reportSleep(1500);
    let job;
    try {
      const resp = await fetch(`${base}/ai-health-report/${encodeURIComponent(reportId)}`, {
        headers: { ...authHeaders() }
      });
      job = await resp.json();
      if (!resp.ok) {
        throw new Error(job.detail || `报告状态查询失败（${resp.status}）`);
      }
    } catch (err) {
      // A transient poll failure should not throw away the running job.
      if (Date.now() >= deadline) throw err;
      continue;
    }
    if (job.status === 'done' && job.report) return job;
    if (job.status === 'failed') {
      throw new Error(job.error || '报告生成失败');
    }
    if (job.queue) renderReportQueueStatus(job.queue);
    if (statusEl) {
      statusEl.textContent = job.status === 'queued'
        ? `已进入队列${job.position ? `，前面还有 ${job.position} 份` : ''}，请稍候…`
        : '正在生成报告…';
    }
  }
  throw new Error('报告生成超时（240秒）');
}

async function requestDeepReport(payload, statusEl) {
  const useV2 = !!(authState && authState.token);
  const base = useV2 ? '/api/v2' : '';
  // The global fetch wrapper aborts signal-less requests after 15s. A report
  // can wait in the server queue, so give this one an explicit long signal.
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 260000);
  let response;
  try {
    response = await fetch(`${base}/ai-health-report`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(payload),
      signal: controller.signal
    });
  } finally {
    clearTimeout(timer);
  }

  let data = {};
  try { data = await response.json(); } catch (_) { /* non-JSON edge */ }

  if (response.status === 202 && data.report_id) {
    if (data.queue) renderReportQueueStatus(data.queue);
    if (statusEl) {
      statusEl.textContent = data.status === 'queued'
        ? `已进入队列${data.position ? `，前面还有 ${data.position} 份` : ''}，请稍候…`
        : '正在生成报告…';
    }
    return await pollReportJob(data.report_id, useV2, statusEl);
  }
  if (!response.ok) {
    throw new Error(data.detail || data.error || `Backend status ${response.status}`);
  }
  return data;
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
  aiBtn.textContent = mode === 'llm' ? '正在生成报告…' : '生成报告';
  localBtn.textContent = mode === 'local' ? '正在生成本地版…' : '快速生成本地版';
  if (statusEl) statusEl.textContent = mode === 'llm' ? '正在整理最新数据…' : '正在生成本地版…';
  if (mode === 'llm') refreshReportQueueStatus();

  let cacheSignature;
  try {
    renderBaseReport({ reveal: mode === 'local' });
    const baseReportContext = buildBaseReportContext();
    const userContext = buildUserContext();
    cacheSignature = getCurrentReportCacheSignature(baseReportContext, userContext);

    if (mode === 'local') {
      setAiReportState(false);
      setReportSource('local');
      updateReportButtons('local_ready');
      appendStructuredEvent('report_generated', { mode: 'local', readiness_days: readiness.days, cached: false, fallback_used: false });
      toast('本地版报告生成好了');
      return;
    }

    const cachedReport = loadCachedAiReport(cacheSignature);
    if (cachedReport) {
      if (cachedReport.fallbackUsed) {
        setAiReportState(false);
      } else {
        setAiReportState(true, renderAiReportMarkdown(cachedReport.reportText));
      }
      applyEnhancedReportToBase(cachedReport.reportText);
      revealReportContent();
      setReportSource('llm', cachedReport.fallbackUsed);
      setReportStaleBanner(!!cachedReport.stale);
      updateReportButtons(cachedReport.fallbackUsed ? 'llm_fallback' : 'llm_ready', cachedReport.fallbackUsed);
      if (statusEl) statusEl.textContent = cachedReport.stale
        ? '数据已变更，建议重新生成下方报告'
        : '当前展示本月报告';
      appendStructuredEvent('report_generated', { mode: 'llm', readiness_days: readiness.days, cached: true, fallback_used: !!cachedReport.fallbackUsed });
      toast(cachedReport.stale ? '已加载旧报告，数据有更新' : '已加载今天生成的报告');
      return;
    }

    const data = await requestDeepReport({
      user_id: getApiUserId(),
      detailed: true,
      user_context: userContext,
      metrics: getCurrentProfilePayload(),
      base_report: baseReportContext
    }, statusEl);

    if (!data.success && data.status !== 'done') {
      throw new Error(data.error || 'Empty deep report');
    }
    if (!data.report) {
      throw new Error('Empty deep report');
    }

    setAiReportState(true, renderAiReportMarkdown(data.report));
    applyEnhancedReportToBase(data.report);
    saveCachedAiReport(cacheSignature, data.report, false, data.report_id || '');
    setReportStaleBanner(false);
    revealReportContent();
    setReportSource('llm');
    updateReportButtons('llm_ready');
    appendStructuredEvent('report_generated', { mode: 'llm', readiness_days: readiness.days, cached: !!data.cached, fallback_used: false });
    toast(data.cached ? '已加载上次生成的报告' : '报告生成好了');
  } catch (err) {
    const isTimeout = err.name === 'AbortError' || err.message.includes('超时');
    console.warn('Deep report unavailable, falling back to local report:', err.message);
    const localDeepReport = buildLocalDeepReportText(isTimeout ? '请求超时（240秒），AI 响应较慢' : err.message);
    setAiReportState(false);
    applyEnhancedReportToBase(localDeepReport);
    saveCachedAiReport(cacheSignature, localDeepReport, true, '');
    setReportStaleBanner(false);
    revealReportContent();
    setReportSource('llm', true);
    // 立即解锁按钮，不等 finally
    aiBtn.disabled = false;
    localBtn.disabled = false;
    updateReportButtons('llm_fallback', true);
    appendStructuredEvent('report_generated', { mode: 'llm', readiness_days: readiness.days, cached: false, fallback_used: true });
    toast(isTimeout ? '详细分析等太久了，先给你本地版' : '已生成本地版');
  } finally {
    aiBtn.disabled = false;
    localBtn.disabled = false;
    if (statusEl && mode === 'llm' && aiBtn.textContent.includes('正在')) {
      updateReportButtons('initial');
    }
    if (mode === 'llm') refreshReportQueueStatus();
  }
}

/* ─── EXERCISE DETAIL DATA ─── */
const exDetails = {
  mon: { title:'周一 · 快走/慢跑有氧', color:'var(--blue)', desc:'适合上班族起步的中等强度有氧，快走、坡走、通勤骑车或轻慢跑都可以，重点是稳定完成。', steps:['热身：快走 5 分钟 + 髋膝踝动态活动','主训练：快走或慢跑 35 分钟，能说话但略喘','可选：跑步机坡走、公园快走、通勤骑车、椭圆机','冷静：慢走 5 分钟 + 小腿和大腿拉伸'], kcal:350, duration:'45 min', hr:'125–140 bpm' },
  tue: { title:'周二 · 全身力量', color:'var(--accent)', desc:'力量训练不是只为增肌，而是帮助减脂期保住肌肉和基础代谢。健身房和居家弹力带都可执行。', steps:['热身：肩颈、髋部、膝踝激活 5 分钟','深蹲 4×12（居家可做椅子起立）','髋铰链/硬拉 3×10（哑铃、壶铃或弹力带）','跪姿俯卧撑或卧推 4×10','弹力带划船或器械划船 3×12','平板支撑 3×40 秒','组间休息 60–90 秒'], kcal:280, duration:'45 min', hr:'115–135 bpm' },
  wed: { title:'周三 · 低冲击间歇', color:'var(--amber)', desc:'用低冲击间歇替代硬核跳跃版 HIIT，更适合体重较大或久坐用户。心率上来即可，不追求动作炫。', steps:['热身：原地踏步 + 动态拉伸 5 分钟','第1轮：低冲击开合步 20s × 8组','第2轮：原地高抬腿走 20s × 8组','第3轮：深蹲推举或靠墙登山 20s × 8组','每轮间休息 1 分钟，膝踝不适立刻降级','结束：拉伸 5–8 分钟'], kcal:400, duration:'30 min', hr:'145–165 bpm' },
  thu: { title:'周四 · 有氧恢复', color:'var(--blue)', desc:'恢复日继续保持活动量，优先选择关节友好的项目，减少“练一天躺两天”的断档。', steps:['方案A：骑行 40 分钟（室内/户外，心率 120–135 bpm）','方案B：游泳 35 分钟（全身性，关节压力小）','方案C：椭圆机或爬楼 30–40 分钟','饭后散步 10–15 分钟也可计入活动量'], kcal:350, duration:'40 min', hr:'120–135 bpm' },
  fri: { title:'周五 · 上半身力量', color:'var(--accent)', desc:'本周第二次力量训练，重点放在胸背肩和核心，改善体态，也让减重后的线条更好看。', steps:['热身：弹力带肩部热身 5 分钟','哑铃推举/卧推 4×10','高位下拉或弹力带下拉 3×12','坐姿划船或弹力带划船 3×12','侧平举 3×12','二头弯举 + 三头下压 各3×12','卷腹 3×15 + 侧平板支撑 2×30s'], kcal:280, duration:'45 min', hr:'110–135 bpm' },
  sat: { title:'周六 · 拉伸 + 长步行', color:'var(--sky)', desc:'周末不一定要去健身房，长步行、逛公园、爬缓坡都很适合中国城市生活场景。', steps:['轻松步行 40–60 分钟，累计 6000–9000 步','猫牛式 × 10组（脊柱激活）','下犬式或靠墙小腿拉伸 60 秒','髋部拉伸 60 秒/侧','胸椎旋转 60 秒/侧','睡前可做泡沫轴放松 10 分钟'], kcal:120, duration:'60 min', hr:'90–120 bpm' },
  sun: { title:'周日 · 休息日', color:'var(--text3)', desc:'休息日的目标是恢复和准备，而不是完全不动。轻松散步、补水和睡眠会影响下一周执行质量。', steps:['保证 7–8 小时睡眠，尽量固定入睡时间','轻松散步 20–30 分钟','按口渴和运动量补水，基础 1500–1700ml，运动日可更高','整理下周食材：鸡蛋、豆腐、鸡胸、蔬菜、粗粮','可做简单拉伸或泡沫轴 10 分钟'], kcal:80, duration:'散步', hr:'自然' },
};
function showExDetail(day, el) {
  document.querySelectorAll('.day-cal-card').forEach(c => c.classList.remove('active-day'));
  if (el) el.classList.add('active-day');
  const d = exDetails[day];
  document.getElementById('exDetailPanel').innerHTML = `
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:12px;flex-wrap:wrap;">
      <div style="font-size:15px;font-weight:600;color:${d.color};">${d.title}</div>
      <span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:${d.color}18;color:${d.color};">${d.duration}</span>
      <span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:var(--surface2);color:var(--text2);">约 ${d.kcal} kcal</span>
      <span style="padding:3px 10px;border-radius:20px;font-size:11px;background:var(--surface2);color:var(--text2);">心率 ${d.hr}</span>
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
}

function resetReport() {
  // 用户在报告详情页主动点「重新生成」：清掉当日缓存，下一次点击生成按钮才会真正调用生成接口。
  clearCachedAiReport();
  document.getElementById('reportContent').style.display = 'none';
  document.getElementById('reportGenArea').style.display = 'block';
  document.getElementById('rpt_progress_bar').style.width = '0%';
  setAiReportState(false);
  setReportStaleBanner(false);
  const statusEl = document.getElementById('reportGenStatus');
  if (statusEl) statusEl.textContent = '详细服务不可用时会自动生成本地版';
  updateReportButtons('initial');
}


/* ─── PROFILE GOAL SLIDER ─── */
function syncPGoalSlider() {
  const input = document.getElementById('p_goal');
  const slider = document.getElementById('p_goal_slider');
  const tip = document.getElementById('pGoalTip');
  if (!slider || !tip) return;
  if (state.isEmptyProfile && !String(input.value || '').trim()) {
    slider.value = 70;
    tip.textContent = '目标体重：待填写';
    return;
  }
  let val = parseFloat(input.value) || 70;
  val = Math.max(40, Math.min(200, val));
  slider.value = val;
  input.value = val.toFixed(1);
  tip.textContent = `目标体重：${val.toFixed(1)} kg`;
}
function syncPGoalInput() {
  const input = document.getElementById('p_goal');
  const slider = document.getElementById('p_goal_slider');
  const tip = document.getElementById('pGoalTip');
  if (!input || !tip) return;
  const val = parseFloat(slider.value) || 70;
  input.value = val.toFixed(1);
  tip.textContent = `目标体重：${val.toFixed(1)} kg`;
}

/* ─── SYNC PROFILE TO BACKEND ─── */
async function syncProfileToBackend(options = {}) {
  const statusEl = document.getElementById('profileSyncStatus');
  if (!options.silent) {
    statusEl.textContent = '⏳ 正在同步到云端…';
    statusEl.style.color = 'var(--text3)';
  }

  const data = getCurrentProfilePayload();
  
  try {
    const useV2 = !!authState.token;
    const res = await fetch(useV2 ? '/api/v2/profile' : '/profile', {
      method: useV2 ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(useV2 ? { data } : { user_id: getApiUserId(), data })
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const result = await res.json();
    if (result.success) {
      if (!options.silent) {
        statusEl.textContent = '✅ ' + new Date().toLocaleTimeString() + ' 已同步到云端';
        statusEl.style.color = 'var(--blue-mid)';
      }
    } else {
      throw new Error('Server returned failure');
    }
  } catch (err) {
    if (!options.silent) {
      statusEl.textContent = '❌ 同步失败：' + err.message + '（请确保后端已启动）';
      statusEl.style.color = 'var(--red)';
    }
  }
  if (!options.silent) {
    setTimeout(() => { statusEl.textContent = ''; }, 5000);
  }
}

/* ═══════════════════════════════════════
   CHAT — Health assistant service with local fallback
═══════════════════════════════════════ */

/* ─── Local fallback responses ─── */
function getLocalResponse(userText) {
  const text = userText.toLowerCase();
  const w = getCurrentWeight();
  const goal = state.goalWeight;
  const diff = Math.max(0, w - goal);
  const bmi = (w / ((state.height/100)**2)).toFixed(1);
  const bmiMeta = getBmiMeta(parseFloat(bmi));
  const demoMode = getDemoFlag();
  const isDemo = demoMode === 'true' || demoMode === 'demo1' || demoMode === 'demo2';
  const isDemo2 = demoMode === 'demo2';
  const deltaInfo = parseWeightDeltaFromText(userText);

  if (deltaInfo) {
    const direction = deltaInfo.deltaKg > 0 ? '上升' : '下降';
    const absDelta = Math.abs(deltaInfo.deltaKg).toFixed(1);
    return `⚖️ <b>体重记录已更新</b><br><br>
你刚刚说体重${deltaInfo.changeWord}${deltaInfo.amount}${deltaInfo.unit}，我已按 <b>${absDelta} kg${direction}</b> 记录到今天，当前最新体重是 <b>${w.toFixed(1)} kg</b>。<br><br>
💡 <b>先别急着下结论</b><br>
单日涨 1-2kg 更常见的是盐分、碳水、饮水、睡眠、排便和称重时点变化，不一定是长了同等脂肪。建议连续看 3-7 天趋势；如果短期快速涨重并伴随浮肿、气短、胸闷，再及时就医。`;
  }

  if (isDemo2 && (text.includes('为什么') || text.includes('停滞') || text.includes('没怎么减') || text.includes('找出') || text.includes('问题'))) {
    return `📉 <b>李娜的停滞复盘</b><br><br>
李娜两个月从 ${getStartWeight().toFixed(1)}kg 到 ${w.toFixed(1)}kg，基本没动。看起来不是代谢突然坏了，更像是几个小口子一起漏：<br><br>
1️⃣ <b>热量缺口不稳定</b>：工作日能控制，晚上和周末又吃回来，平均下来缺口很小。<br>
2️⃣ <b>蛋白质和饮水不够</b>：饱腹感差，晚上更容易补一顿。<br>
3️⃣ <b>活动量偏少</b>：周末吃多后体重来回晃，很难形成下降趋势。<br><br>
先别急着极端节食。把饮料、外卖油、晚餐份量和每周运动次数这几件事收紧，观察两周。`;
  }

  if (!isDemo2 && isDemo && (text.includes('为什么瘦') || text.includes('总结') || text.includes('复盘') || text.includes('瘦下来'))) {
    const lost = (getStartWeight() - w).toFixed(1);
    return `📉 <b>陈明的减重复盘</b><br><br>
陈明从 ${getStartWeight().toFixed(1)}kg 降到 ${w.toFixed(1)}kg，累计下降 <b>${lost}kg</b>。能降下来，靠的不是某个技巧，主要是三件事一直没断：<br><br>
1️⃣ <b>每天留一点缺口</b>：大概 500–700 kcal，没有饿到失控。<br>
2️⃣ <b>蛋白质吃够</b>：鸡胸肉、鱼、蛋、豆腐轮着来，饱腹感稳。<br>
3️⃣ <b>运动变成习惯</b>：先快走，后来加力量，慢慢不用靠意志力硬撑。<br><br>
下一阶段别只盯体重，腰围、体能和力量都值得记。`;
  }

  if (isDemo && (text.includes('下周') || text.includes('继续减脂') || text.includes('安排'))) {
    return `🗓️ <b>陈明下周的安排</b><br><br>
目标还是从 ${w.toFixed(1)}kg 往 ${goal.toFixed(1)}kg 走，但节奏放稳一点，先把体脂和力量守住。<br><br>
🥗 <b>吃</b>：工作日 1800–1900 kcal。每餐先定蛋白质，外卖选鸡胸、牛肉或鱼，主食半份，蔬菜两份；麻辣烫选清汤、少酱。<br>
🏋️ <b>练</b>：周一、周三力量；周二、周五骑行或快走 40 分钟；周末挑一天走够 8000 步。<br>
💧 <b>习惯</b>：平时喝水 1500–1700ml，运动日到 2000–2400ml。早起空腹称重，看到 1–2kg 波动先看盐、碳水和睡眠。`;
  }

  // 饮食评估
  if (text.includes('吃了') || text.includes('吃') || text.includes('早餐') || text.includes('午餐') || text.includes('晚餐') || text.includes('喝')) {
    let reply = `🥗 <b>这顿吃得怎么样</b><br><br>`;
    if (text.includes('沙拉')) reply += `沙拉可以，但别只吃草。加一份鸡胸、鸡蛋或豆腐，主食来半份杂粮饭，晚上不容易饿。<br>`;
    if (text.includes('鸡胸肉')) reply += `鸡胸肉没问题，100g 大约 22g 蛋白质、100 kcal；别煎得太油，酱汁另放。<br>`;
    if (text.includes('米饭') || text.includes('米')) reply += `米饭不用戒，先盛半碗；能换杂粮饭更好。<br>`;
    if (text.includes('水')) {
      const match = text.match(/([\d.]+)\s*l/);
      if (match) {
        const liters = parseFloat(match[1]);
        if (liters < 1.5) reply += `⚠️ 饮水 ${liters}L 偏少，先补到 1.5-1.7L 基础范围；运动或天热时再提高。<br>`;
        else if (liters >= 2) reply += `✅ 饮水 ${liters}L，运动日或出汗多时很合适；普通日不必硬灌。<br>`;
        else reply += `✅ 饮水 ${liters}L，已接近成人基础推荐范围，运动日再加 300-700ml。<br>`;
      } else {
        reply += `💧 饮水建议：基础 1500-1700ml；运动日可到约 2000ml。早起 300ml、餐前少量、下午替代含糖饮料，睡前别喝太多。<br>`;
      }
    }
    reply += `<br>📊 <b>你的数据参考：</b><br>当前体重：${w.toFixed(1)} kg · BMI：${bmi}（${bmiMeta.label}）<br>推荐摄入：${document.getElementById('intake_val')?.textContent || '—'}`;
    return reply;
  }

  // 运动推荐
  if (text.includes('运动') || text.includes('跑步') || text.includes('健身') || text.includes('训练') || text.includes('消耗') || text.includes('今天做什么')) {
    const bmiFloat = parseFloat(bmi);
    let exerciseNote = '';
    if (bmiFloat >= 28) {
      exerciseNote = '⚠️ 这个 BMI 先别急着跑跳。快走、游泳、骑行、椭圆机更稳，等体重下来一点再加跑步和 HIIT。';
    } else {
      exerciseNote = '✅ 这个体重可以练的项目不少。有氧加力量，比只跑步更稳；在家用弹力带也算。';
    }
    return `🏃 <b>今天怎么练</b><br><br>
${exerciseNote}<br><br>
📋 <b>可以照这个来：</b><br>
• 🔥 热身 5–10 分钟（动态拉伸）<br>
• 🏋️ 力量 20–30 分钟（深蹲/椅子起立 + 俯卧撑 + 弹力带划船）<br>
• 🏃 有氧 30 分钟（快走/骑行/椭圆机，心率 125–140）<br>
• 🧘 拉伸 5–10 分钟<br><br>
📊 你现在的数据：体重 ${w.toFixed(1)} kg · BMI ${bmi} · 每周目标减 ${getWeeklyLossTarget().toFixed(1)} kg`;
  }

  // 产品/代餐推荐
  if (text.includes('代餐') || text.includes('产品') || text.includes('奶昔') || text.includes('蛋白') || text.includes('推荐') || text.includes('买')) {
    return `🛒 <b>代餐和食品，怎么选</b><br><br>
你现在目标是 ${goal} kg。先说结论：代餐只是替一餐，不是额外加餐，也别天天三顿都靠它。<br><br>
<b>🥤 想替早餐或晚餐</b><br>
• Optislim Classic — 一袋 165 kcal，便宜、分量固定，口味多<br>
• OPTIFAST ProteinPlus — 蛋白 28g，热量固定；BMI 较高或有慢病先问医生<br>
• WonderLab / 薄荷健康 — 口味更像奶茶，适合从甜饮料过渡<br><br>
<b>🍫 下午饿了或出差</b><br>
• ffit8 蛋白棒 — 替饼干蛋糕可以，一天最多一根<br>
• Optislim / OPTIFAST 代餐棒 — 带着方便，一条就是一餐的量<br><br>
<b>🍗 正餐补蛋白</b><br>
• 鲨鱼菲特鸡胸肉 — 食堂外卖缺蛋白时补一包<br>
• 王饱饱燕麦 — 当早餐主食，抓一小把，别当零食吃<br><br>
💡 详细价格和份量在「产品」页。`;
  }

  // 注意事项/安全提醒
  if (text.includes('注意') || text.includes('安全') || text.includes('健康') || text.includes('反弹') || text.includes('平台')) {
    return `⚠️ <b>减重时先守住这几条</b><br><br>
1️⃣ <b>速度</b>：每周 0.5–1.0 kg 比较稳，掉太快容易掉肌肉。<br>
2️⃣ <b>蛋白质</b>：每天大约 1.2g/kg 体重，肉、蛋、奶、豆换着吃。<br>
3️⃣ <b>水</b>：平时 1500–1700ml，运动或出汗多时到 2000ml 左右。<br>
4️⃣ <b>睡眠</b>：尽量睡 7–8 小时。睡不够，第二天更容易饿，也更难坚持。<br>
5️⃣ <b>别压太低</b>：不要长期低于 1200 kcal/天，容易反弹，也可能影响身体状态。<br>
6️⃣ <b>平台期</b>：先看两周趋势，再决定要不要调饮食或运动。<br><br>
📊 当前：体重 ${w.toFixed(1)} kg · 目标 ${goal} kg · 还需减 ${diff.toFixed(1)} kg`;
  }

  // 健康分析
  if (text.includes('分析') || text.includes('报告') || text.includes('评估') || text.includes('怎么样') || text.includes('状态')) {
    const lost = (getStartWeight() - w).toFixed(1);
    const bmiLabel = bmiMeta.label;
    let status = '';
    if (parseFloat(bmi) < 24) status = '体重在正常范围内，接下来重点是稳住。';
    else if (parseFloat(bmi) < 28) status = '体重在往下走，先把现在的节奏守住。';
    else status = '先把能做的做起来：吃够蛋白质、少喝含糖饮料、每天走一走。';
    return `📊 <b>你现在的状态</b><br><br>
${status}<br><br>
<b>几个数字：</b><br>
• 体重：${w.toFixed(1)} kg<br>
• BMI：${bmi}（${bmiLabel}）<br>
• 目标：${goal} kg<br>
• 已减：${lost} kg<br>
• 还需：${diff.toFixed(1)} kg<br>
• 按现在的速度，大约还要 ${Math.ceil(diff / getWeeklyLossTarget())} 周<br><br>
<b>接下来先做这几件：</b><br>
🥗 每天蔬菜吃到 500g 左右，主食里有一半换成全谷物<br>
🏃 每周动 4–5 次，有氧加两次力量<br>
💧 平时喝水 1500–1700ml，运动日加到 2000ml 左右<br>
😴 尽量睡 7–8 小时<br><br>
💡 想看完整分析，去「健康报告」生成本月报告。`;
  }

  // 默认回复
  return `你好，我是 SlimTrack 的健康助手。<br><br>
你可以直接问我：<br>
🥗 <b>这顿吃得怎么样</b> — 告诉我今天吃了什么，我帮你看看热量和蛋白质够不够<br>
🏃 <b>今天怎么练</b> — 按你的体重和 BMI 给一个能做的方案<br>
🍽️ <b>代餐怎么选</b> — 什么时候替、替哪一餐、别怎么吃<br>
📊 <b>看看最近状态</b> — 体重、BMI、进度一起过一遍<br><br>
💡 <b>不知道怎么问，可以试试：</b><br>
• "我今天吃了沙拉和鸡胸肉，喝了1.5L水"<br>
• "给我一个今天能做完的运动计划"<br>
• "代餐替哪一餐比较合适"<br>
• "帮我看看这个月的状态"`;
}


const CHAT_MIN_WIDTH = 320;
const CHAT_MIN_HEIGHT = 420;

function isMobileChatViewport() {
  return window.matchMedia('(max-width: 768px)').matches;
}

function chatPxValue(raw) {
  const n = parseFloat(raw);
  return Number.isFinite(n) ? n : 0;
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

  // The old layout wrote 0×0 when the panel was closed, and the CSS
  // min-size then showed a 300×360 box. Ignore that stale value and the
  // previous 380×560 default so existing browsers pick up the new size.
  if (!isMobileChatViewport()) {
    const w = chatPxValue(savedW);
    const h = chatPxValue(savedH);
    const legacyDefault = Math.abs(w - 380) <= 1 && Math.abs(h - 560) <= 1;
    if (w > 0 && h > 0 && !legacyDefault) {
      panel.style.width = `${w}px`;
      panel.style.height = `${h}px`;
    } else {
      localStorage.removeItem('slimtrack.chat.width');
      localStorage.removeItem('slimtrack.chat.height');
      panel.style.width = '';
      panel.style.height = '';
    }
    if (savedR) panel.style.right = savedR;
    if (savedB) panel.style.bottom = savedB;
  }

  if (localStorage.getItem('slimtrack.chat.fullscreen') === 'true') {
    panel.classList.add('fullscreen');
  }
});

// ─── Edge-drag resize for chat panel ───
function initChatResize() {
  const panel = document.getElementById('chatPanel');
  let resizeTimer;

  // Persist size changes. Never store a closed/fullscreen/mobile panel:
  // the old code saved 0×0 while hidden, which became a tiny 300×360 box
  // as soon as the CSS minimum kicked in.
  const persist = () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (panel.classList.contains('fullscreen')) return;
      if (isMobileChatViewport()) return;
      if (!panel.classList.contains('open')) return;
      if (!panel.offsetWidth || !panel.offsetHeight) return;
      localStorage.setItem('slimtrack.chat.width', panel.style.width || panel.offsetWidth + 'px');
      localStorage.setItem('slimtrack.chat.height', panel.style.height || panel.offsetHeight + 'px');
      localStorage.setItem('slimtrack.chat.right', panel.style.right || '24px');
      localStorage.setItem('slimtrack.chat.bottom', panel.style.bottom || '160px');
    }, 300);
  };

  // Observe native-resize (browser window / fullscreen)
  new ResizeObserver(persist).observe(panel);

  // Edge-drag resize logic
  const minW = CHAT_MIN_WIDTH, minH = CHAT_MIN_HEIGHT;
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

function safeExternalUrl(url) {
  try {
    const parsed = new URL(String(url));
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') return parsed.href;
  } catch (e) {}
  return '';
}

function renderChatSources(sources) {
  if (!Array.isArray(sources) || !sources.length) return '';
  const links = sources.slice(0, 5).map(source => {
    const href = safeExternalUrl(source && source.url);
    if (!href) return '';
    const label = String((source && (source.title || source.hostname)) || '来源');
    return `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`;
  }).filter(Boolean);
  if (!links.length) return '';
  return `<div class="chat-sources"><span class="chat-sources-label">来源</span>${links.join('<span class="chat-sources-sep">·</span>')}</div>`;
}

function addChatMsg(text, role, sources) {
  const container = document.getElementById('chatMessages');
  const div = document.createElement('div');
  div.className = `chat-msg ${role}`;
  div.innerHTML = text + renderChatSources(sources) + `<span class="time">${getNowTime()}</span>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function buildWeightUpdateReply(deltaInfo, weightVal, weightDate, plausibility = null) {
  if (!deltaInfo) return '';
  const direction = deltaInfo.deltaKg > 0 ? '上升' : '下降';
  const absDelta = Math.abs(deltaInfo.deltaKg).toFixed(1);
  const reviewText = plausibility?.severity === 'warn'
    ? `<br><br>⚠️ ${escapeHtml(plausibility.reason)}`
    : '';
  return `⚖️ <b>体重变化已记录</b><br><br>
你说体重${escapeHtml(deltaInfo.changeWord)}${escapeHtml(deltaInfo.amount)}${escapeHtml(deltaInfo.unit)}，我已按 <b>${absDelta} kg${direction}</b> 计算，并把 ${weightDate} 的体重更新为 <b>${weightVal.toFixed(1)} kg</b>。${reviewText}<br><br>
单日 1-2kg 波动常和盐分、碳水、饮水、睡眠、排便、称重时间有关，建议看 3-7 天连续趋势，不要立刻用极端节食补偿。`;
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
    toast(`已把目标体重改成 ${state.goalWeight.toFixed(1)} kg`);
    return true;
  }

  if (action.type === 'set_intake' && value >= 1200 && value <= 5000) {
    state.manualDailyIntake = Math.round(value);
    recalcTDEE();
    persistData();
    queueProfileSync();
    toast(`已把每日摄入改成 ${state.manualDailyIntake.toLocaleString()} kcal`);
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
  const tdee = document.getElementById('tdee_val')?.textContent || '—';
  const intake = document.getElementById('intake_val')?.textContent || '—';
  const weeklyLoss = getWeeklyLossTarget();

  const exPrefs = state.exercisePreferences || [];
  const prodPrefs = state.productPreferences || [];
  const dietaryPref = state.dietaryPreferences || '';
  const favFoods = state.favoriteFoods || '';
  const foodDislikes = state.foodDislikes || '';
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
    mealSummary += `  ${entry.mealType}（${foods.map(f => `${f.name}${f.amount || ''}${f.unit || ''}`).join('、')}）- ${mealKcal}kcal\n`;
  });
  const demoModeForPrompt = getDemoFlag();
  const demoNote = demoModeForPrompt === 'demo1' || demoModeForPrompt === 'true'
    ? '\n【Demo1叙事重点】\n用户从 96.8kg 减至 78.6kg，累计下降约18kg；演示时请突出“长期趋势、饮食执行、运动习惯、异常波动提醒、下一阶段塑形”。\n'
    : demoModeForPrompt === 'demo2'
      ? '\n【Demo2叙事重点】\n用户两个月体重几乎停滞，需重点识别热量缺口不稳定、饮料零食、外卖油脂、蛋白与饮水不足、运动频率偏低等执行问题，并给出可落地的重启方案。\n'
      : '';

  return `【当前用户档案】
姓名：${state.name}
身高：${state.height} cm
当前体重：${w.toFixed(1)} kg
目标体重：${state.goalWeight} kg
已减重：${lost} kg
BMI：${bmi}
每日总消耗(TDEE)：${tdee}
推荐每日摄入：${intake}kcal
减重速度目标：每周 ${weeklyLoss.toFixed(1)} kg
活动水平：${getActivityLabel(state.activityIdx)}
运动喜好：${exPrefs.join('、') || '未设置'}
代餐/食品喜好：${prodPrefs.join('、') || '未设置'}
饮食偏好/禁忌：${dietaryPref || '无'}
喜欢的食物：${favFoods || '未设置'}
不喜欢的食物：${foodDislikes || '无'}
注意事项/判断约束：${cautionNotes || '无特殊；仍需避免极端节食、过度运动和夸大产品效果'}
历史体重记录：共 ${weightLog.length} 条记录

【今日饮水】
已饮水：${totalWaterMl}ml / ${waterGoal}ml（${waterPct}%）

【今日饮食】
${mealSummary || '  暂无记录'}
今日摄入总计：${totalKcal}kcal（蛋白质${totalProtein}g / 碳水${totalCarbs}g / 脂肪${totalFat}g）

【今日运动】
  暂无记录
【今日睡眠】
${(() => { const sl = sleepLog[today]; if (!sl || !sl.hours) return '  暂无记录'; const q = {good:'好',fair:'一般',poor:'差'}[sl.quality] || sl.quality || ''; return `  睡眠时长：${sl.hours}h${q ? ' · 质量：'+q : ''}${sl.bed_time ? ' · 入睡：'+sl.bed_time+' · 起床：'+(sl.wake_time||'?') : ''}`; })()}
${demoNote}`;
}



// ─── Food database (common Chinese foods, per 100g) ───
const FOOD_DB = {
  '鸡胸肉': { kcal: 167, protein: 31, carbs: 0, fat: 3.6, defaultG: 100 },
  '鸡腿': { kcal: 181, protein: 20, carbs: 0, fat: 11, defaultG: 100 },
  '鸡翅': { kcal: 222, protein: 18, carbs: 0, fat: 16, defaultG: 100 },
  '鸡蛋': { kcal: 155, protein: 13, carbs: 1.1, fat: 11, defaultG: 50 },
  '牛肉': { kcal: 125, protein: 20.2, carbs: 0.2, fat: 4.5, defaultG: 100 },
  '猪肉': { kcal: 242, protein: 17, carbs: 0, fat: 19, defaultG: 100 },
  '鱼': { kcal: 100, protein: 18, carbs: 0, fat: 3, defaultG: 100 },
  '虾': { kcal: 84, protein: 18, carbs: 0, fat: 0.6, defaultG: 100 },
  '豆腐': { kcal: 76, protein: 8, carbs: 2, fat: 4.2, defaultG: 150 },
  '牛奶': { kcal: 54, protein: 3, carbs: 5, fat: 3.2, defaultG: 250 },
  '酸奶': { kcal: 61, protein: 3.5, carbs: 7, fat: 1.5, defaultG: 200 },
  '米饭': { kcal: 116, protein: 2.6, carbs: 25.9, fat: 0.3, defaultG: 150 },
  '面条': { kcal: 110, protein: 3.4, carbs: 22, fat: 0.4, defaultG: 150 },
  '全麦面包': { kcal: 246, protein: 8.5, carbs: 44, fat: 3.4, defaultG: 100 },
  '面包': { kcal: 266, protein: 8, carbs: 49, fat: 3.4, defaultG: 100 },
  '馒头': { kcal: 223, protein: 7, carbs: 45, fat: 1.1, defaultG: 100 },
  '燕麦': { kcal: 389, protein: 16.9, carbs: 66.3, fat: 6.9, defaultG: 40 },
  '红薯': { kcal: 86, protein: 1.6, carbs: 20.1, fat: 0.1, defaultG: 150 },
  '玉米': { kcal: 96, protein: 3.4, carbs: 19, fat: 1.2, defaultG: 150 },
  '沙拉': { kcal: 30, protein: 1, carbs: 5, fat: 0.5, defaultG: 200 },
  '西兰花': { kcal: 34, protein: 2.8, carbs: 6.6, fat: 0.4, defaultG: 150 },
  '蔬菜': { kcal: 25, protein: 1.5, carbs: 4, fat: 0.3, defaultG: 200 },
  '香蕉': { kcal: 89, protein: 1.1, carbs: 22.8, fat: 0.3, defaultG: 100 },
  '苹果': { kcal: 52, protein: 0.3, carbs: 14, fat: 0.2, defaultG: 150 },
  '坚果': { kcal: 553, protein: 15, carbs: 16, fat: 49, defaultG: 30 },
  '牛油果': { kcal: 160, protein: 2, carbs: 8.5, fat: 14.7, defaultG: 100 },
  '披萨': { kcal: 266, protein: 12, carbs: 33, fat: 10, defaultG: 150 },
  '汉堡': { kcal: 250, protein: 13, carbs: 28, fat: 10, defaultG: 200 },
  '饺子': { kcal: 220, protein: 8, carbs: 28, fat: 9, defaultG: 200 },
  '包子': { kcal: 200, protein: 7, carbs: 30, fat: 6, defaultG: 150 },
  '蛋糕': { kcal: 320, protein: 4, carbs: 38, fat: 18, defaultG: 100 },
  '巧克力': { kcal: 546, protein: 5, carbs: 60, fat: 31, defaultG: 30 },
  '薯片': { kcal: 536, protein: 7, carbs: 49, fat: 34, defaultG: 50 },
  '冰淇淋': { kcal: 200, protein: 4, carbs: 24, fat: 11, defaultG: 100 },
  '火锅': { kcal: 80, protein: 6, carbs: 4, fat: 4, defaultG: 500 },
  '烧烤': { kcal: 180, protein: 15, carbs: 5, fat: 12, defaultG: 200 },
  '寿司': { kcal: 200, protein: 8, carbs: 35, fat: 3, defaultG: 150 },
  '意面': { kcal: 130, protein: 5, carbs: 25, fat: 1.5, defaultG: 200 },
  '牛排': { kcal: 250, protein: 25, carbs: 0, fat: 17, defaultG: 200 },
  '三明治': { kcal: 220, protein: 11, carbs: 27, fat: 8, defaultG: 180 },
  '汤': { kcal: 40, protein: 2, carbs: 5, fat: 1.5, defaultG: 300 },
  '粥': { kcal: 50, protein: 1.5, carbs: 10, fat: 0.3, defaultG: 300 },
  '麻辣烫': { kcal: 70, protein: 4, carbs: 6, fat: 3, defaultG: 400 },
  '烤鸭': { kcal: 240, protein: 18, carbs: 2, fat: 18, defaultG: 150 },
  '小龙虾': { kcal: 90, protein: 15, carbs: 0, fat: 3.5, defaultG: 300 },
};

// ─── Fallback cuisine estimates (for common foods not in FOOD_DB) ───
const FOOD_FALLBACK = {
  '外卖': 500, '点餐': 500, '大餐': 800, '自助': 1000, '套餐': 600,
  '零食': 200, '点心': 250, '小吃': 300, '夜宵': 400, '加餐': 200,
  '甜点': 300, '水果': 100, '饮料': 120, '果汁': 120, '奶茶': 350,
  '饼干': 200, '面包': 250,
};

function isFoodLoggingIntent(text) {
  const raw = String(text || '').trim();
  if (!raw) return false;

  const explicitFoodIntent = /吃了|吃的|吃饭|吃点|喝了|喝的|早餐|早饭|午餐|午饭|晚餐|晚饭|加餐|零食|夜宵|外卖|点餐|叫餐|订餐|来份|来碗|来点|喝水|饮水/.test(raw);
  if (explicitFoodIntent) return true;

  const weightOrBodyIntent = /体重|称重|斤|kg|KG|公斤|千克|胖了|瘦了|增了|减了|掉了|涨了|降了|长了|轻了|重了|肉|脂肪/.test(raw);
  const changeVerb = /掉了|掉|瘦了|减了|降了|轻了|涨了|增了|胖了|重了|长了/.test(raw);
  const bodyCompositionPhrase = /掉了.*肉|长了.*肉|减了.*肉|瘦了.*肉|掉秤|掉体重|长体重/.test(raw);
  if ((weightOrBodyIntent && changeVerb) || bodyCompositionPhrase) return false;

  const standaloneFoodMention = Object.keys(FOOD_DB).some(foodName => raw.includes(foodName));
  if (!standaloneFoodMention) return false;

  const mealContext = /份|个|碗|杯|盒|包|片|块|根|盘|克|g|G/.test(raw);
  return mealContext;
}

// ─── Parse food/water from chat text and update logs ───
function logNutritionFromChat(text) {
  const today = getTodayLocalDate();
  const matchedFoods = [];
  let totalWaterMl = 0;
  let waterDetected = false;
  const allowFoodLogging = isFoodLoggingIntent(text);

  // Check for reset commands
  if (/重置今日|重置今天|清空今日|清空今天|重新录入|重来/.test(text)) {
    delete dietLog[today];
    delete waterLog[today];
    persistData();
    recalcTDEE();
    toast('已重置今日营养数据');
    return { logged: 'reset', skipped: [] };
  }

  // Parse sleep: "睡了7小时" "昨晚睡眠8个钟" "sleep 7.5h"
  const sleepRe = /(?:睡(?:了|眠)?|sleep)\s*([\d.]+)\s*(?:小时|个?小时|个?钟|h|H)/i;
  const sleepMatch = text.match(sleepRe);
  if (sleepMatch) {
    const hours = parseFloat(sleepMatch[1]);
    if (hours > 0 && hours <= 24) {
      const today = getTodayLocalDate();
      // Detect quality
      let quality = '';
      if (/好|棒|香|踏实|深/.test(text)) quality = 'good';
      else if (/差|糟|浅|醒|失眠|难入睡/.test(text)) quality = 'poor';
      else if (/一般|还行|凑合/.test(text)) quality = 'fair';
      // Detect bed/wake time
      let bedTime = '', wakeTime = '';
      const timeRe = /(\d{1,2})[:\s：]?(\d{2})?\s*(?:睡|躺|上床)/;
      const wakeRe = /(?:起|醒|起床|起来)\s*(?:了)?\s*(\d{1,2})[:\s：]?(\d{2})?/;
      const bedMatch = text.match(timeRe);
      const wakeMatch = text.match(wakeRe);
      if (bedMatch) bedTime = `${bedMatch[1].padStart(2,'0')}:${(bedMatch[2]||'00').padStart(2,'0')}`;
      if (wakeMatch) wakeTime = `${wakeMatch[1].padStart(2,'0')}:${(wakeMatch[2]||'00').padStart(2,'0')}`;

      sleepLog[today] = { hours, quality, bed_time: bedTime, wake_time: wakeTime };
      persistData();
      recalcTDEE();
      syncSleepToBackend(today, hours, quality, bedTime, wakeTime);
      appendStructuredEvent('sleep_logged', { date: today, sleep_hours: hours, quality, bed_time: bedTime, wake_time: wakeTime });

      const qualityText = {good:'质量好 👍', fair:'质量一般', poor:'质量欠佳 😴'}[quality] || '';
      toast(`已记录睡眠 ${hours}h${qualityText ? ' · ' + qualityText : ''}`);
      return { logged: 'sleep', skipped: [] };
    }
  }

  // Check for force-set commands (exact value, not additive)
  // Water set: "今日水分改成500ml" / "水分改为1L"
  const waterSetRe = /水(?:分|)(?:改成|改为|设定为|设置为|调为|调成|设为)\s*(\d+)\s*(ml|ML|毫升|升|L)/;
  const ws = text.match(waterSetRe);
  if (ws) {
    waterLog[today] = ws[2] === '升' || ws[2] === 'L' ? parseInt(ws[1]) * 1000 : parseInt(ws[1]);
    persistData();
    recalcTDEE();
    toast('今日水分已设为 ' + waterLog[today] + 'ml');
    return { logged: 'water_set', skipped: [] };
  }

  // Macro set: "蛋白质改成50g" / "碳水设为200g" / "脂肪调为30g" (set word adjacent to macro)
  let setProtein = null, setCarbs = null, setFat = null;
  const m1 = text.match(/蛋白质\s*(?:改成|改为|设为|调为|调整为)\s*(\d+)/);
  const m2 = text.match(/碳水\s*(?:改成|改为|设为|调为|调整为)\s*(\d+)/);
  const m3 = text.match(/脂肪\s*(?:改成|改为|设为|调为|调整为)\s*(\d+)/);
  const m4 = text.match(/(?:改成|改为|设为|调为|调整为)\s*蛋白质\s*(\d+)/);
  const m5 = text.match(/(?:改成|改为|设为|调为|调整为)\s*碳水\s*(\d+)/);
  const m6 = text.match(/(?:改成|改为|设为|调为|调整为)\s*脂肪\s*(\d+)/);
  if (m1) setProtein = parseFloat(m1[1]); if (m4) setProtein = parseFloat(m4[1]);
  if (m2) setCarbs  = parseFloat(m2[1]); if (m5) setCarbs  = parseFloat(m5[1]);
  if (m3) setFat    = parseFloat(m3[1]); if (m6) setFat    = parseFloat(m6[1]);
  if (setProtein !== null || setCarbs !== null || setFat !== null) {
    const p = setProtein || 0, c = setCarbs || 0, f = setFat || 0;
    delete dietLog[today];
    dietLog[today] = [{
      mealType: 'snack',
      foods: [{
        name: '手动修正',
        amount: 1, unit: '份',
        kcal: Math.round(p * 4 + c * 4 + f * 9),
        protein: Math.round(p * 10) / 10,
        carbs: Math.round(c * 10) / 10,
        fat: Math.round(f * 10) / 10,
      }],
      time: new Date().toISOString()
    }];
    persistData();
    recalcTDEE();
    toast('已强制设置今日营养数据');
    return { logged: 'macro_set', skipped: [] };
  }

  // Parse water: "喝了1.5L水" / "喝水500ml" / "喝了1.5升" / "我喝水了" (default 250ml)
  const waterRe = /(?:喝(?:了)?)?\s*([\d.]+)\s*(升|l|L|ml|ML|毫升)/;
  const waterMatch = text.match(waterRe);
  if (waterMatch) {
    const val = parseFloat(waterMatch[1]);
    totalWaterMl = (waterMatch[2] === '升' || waterMatch[2] === 'l' || waterMatch[2] === 'L') ? val * 1000 : val;
    waterDetected = true;
  } else if (/(?:喝(?:了)?水|喝水|饮水量|水杯)/.test(text)) {
    // Mentioned drinking water without specific amount — default to 1 glass
    totalWaterMl = 250;
    waterDetected = true;
  }

  // Detect meal type
  let mealType = 'snack';
  if (/早餐|早饭|早上/.test(text)) mealType = 'breakfast';
  else if (/午餐|午饭|中餐|中午/.test(text)) mealType = 'lunch';
  else if (/晚餐|晚饭|晚上/.test(text)) mealType = 'dinner';

  // Parse food mentions — longest match first to avoid partial matching
  if (allowFoodLogging) {
    const sortedFoods = Object.keys(FOOD_DB).sort((a, b) => b.length - a.length);
    for (const foodName of sortedFoods) {
      if (!text.includes(foodName)) continue;
      let amount = FOOD_DB[foodName].defaultG;
      let matchedUnit = 'g';
      const esc = foodName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const afterMatch = text.match(new RegExp(esc + '\\s*([\\d.]+)\\s*(g|G|克|个|片|碗|根|包|份|杯|勺)'));
      if (afterMatch) {
        amount = parseFloat(afterMatch[1]);
        matchedUnit = afterMatch[2];
      } else {
        const beforeMatch = text.match(new RegExp('([\\d.]+)\\s*(g|G|克|个|份|碗|块|片|杯|袋|盒)\\s*(?:的)?' + esc));
        if (beforeMatch) {
          amount = parseFloat(beforeMatch[1]);
          matchedUnit = beforeMatch[2];
        }
      }
      // Convert count units (个/份/碗/杯/袋 etc.) to grams using the food's default serving
      let displayUnit = 'g';
      let displayAmount = amount;
      let ratio = amount / 100;
      if (/个|份|碗|块|片|杯|袋|盒|根|包|张|只|条|盘/.test(matchedUnit)) {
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
  }

  // --- Fallback: FOOD_DB matched nothing, but text is clearly about eating ---
  // Skip entirely if only water was mentioned (waterDetected without food context)
  if (allowFoodLogging && matchedFoods.length === 0 && !waterDetected) {
    const strongSignal = /吃了|吃的|吃饭|吃点|早餐|午饭|晚餐|加餐|零食|夜宵|外卖|点餐|来份|来碗|叫餐|订餐|吃个|吃碗|吃菜/.test(text);
    const weakSignal = /[饭菜汤烤肉煮炒炸蒸拌煎]/.test(text) && text.length > 5;
    if (strongSignal || weakSignal) {
      // Detect portion count: "3个", "两碗", "一份", "2块"
      let portionCount = 1;
      const portionMatch = text.match(/(\d+)[\s]*(个|份|碗|块|片|张|只|条|根|盒|袋|盘|杯|瓶)/);
      if (portionMatch) portionCount = parseInt(portionMatch[1]);

      // Estimate from fallback keywords (外卖/零食/大餐 etc.)
      let fallbackKcal = 0;
      let fallbackName = '';
      for (const [kw, kcal] of Object.entries(FOOD_FALLBACK)) {
        if (text.includes(kw)) { fallbackKcal = kcal; fallbackName = kw; break; }
      }
      if (!fallbackKcal) {
        if (/零食|夜宵/.test(text)) { fallbackKcal = 250; fallbackName = '零食'; }
        else { fallbackKcal = 500; fallbackName = '正餐'; }
      }

      matchedFoods.push({
        name: fallbackName,
        amount: portionCount,
        unit: '份',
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
    if (newFoods.length > 0) {
      appendStructuredEvent('nutrition_logged', { date: today, meal_type: mealType, foods: newFoods, skipped_foods: skippedFoods.map(f => f.name) });
      syncNutritionToBackend(today, mealType, newFoods, 0);
    }
    if (totalWaterMl > 0) {
      appendStructuredEvent('water_logged', { date: today, amount_ml: totalWaterMl, total_ml_today: waterLog[today] || totalWaterMl });
      syncNutritionToBackend(today, 'snack', [], totalWaterMl);
    }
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

  // ─── Chat-based history editing: modify/delete weight records ───
  let historyNote = '';

  // Parse relative dates: 昨天, 前天
  function parseRelativeDate(word) {
    return parseChatDateLabel(word);
  }

  // Modify: 把2026-03-21体重改成83.0 / 修改昨天体重为160斤
  let m = text.match(/(?:修改|编辑|更改|改|把)\s*(\d{4}-\d{2}-\d{2}|昨天|前天)\s*(?:的|)体重\s*(?:改成?为?|设为?|调为?|调整为?)\s*(\d{2,3}(?:\.\d)?)\s*(斤|kg|KG|公斤|千克)?/);
  let editDate = m?.[1];
  let editValue = m?.[2];
  let editUnit = m?.[3];
  if (!m) {
    m = text.match(/(?:修改|编辑|更改|改)\s*体重\s*(?:为|成|到)\s*(\d{2,3}(?:\.\d)?)\s*(斤|kg|KG|公斤|千克)?\s*[（(]\s*(\d{4}-\d{2}-\d{2}|昨天|前天)\s*[）)]/);
    editValue = m?.[1];
    editUnit = m?.[2];
    editDate = m?.[3];
  }
  if (m) {
    let dateStr = editDate;
    if (dateStr === '昨天' || dateStr === '前天') dateStr = parseRelativeDate(dateStr);
      if (dateStr && weightLog.find(r => r.date === dateStr)) {
        const val = normalizeWeightToKg(editValue, editUnit);
        const plausibility = validateWeightPlausibility(val, { date: dateStr, compareWithPrevious: false });
        if (plausibility.ok) {
          upsertWeightEntry(dateStr, val);
          refreshAllDerivedUI({ syncBackend: true });
          appendStructuredEvent('weight_recorded', { value_kg: val, date: dateStr, source_action: 'chat_edit_weight' }, { eventTime: buildIsoFromLocalDate(dateStr), warnings: plausibility.severity === 'warn' ? [plausibility.reason] : [] });
          historyNote = `[系统：已修改 ${dateStr} 体重为 ${val.toFixed(1)} kg。]`;
          if (plausibility.severity === 'warn') {
            historyNote += `\n[系统：体重记录有复核提醒：${plausibility.reason} 请温和提醒用户确认。]`;
          }
        } else {
          historyNote = `[系统：疑似体重数据异常，${plausibility.reason} 未修改体重日志。请提醒用户确认单位和数值。]`;
        }
      }
  }

  // Delete: 删除2026-03-21的记录 / 删掉昨天体重
  if (!historyNote) {
    const dRe = /(?:删除|删掉|移除|去掉)\s*(\d{4}-\d{2}-\d{2}|昨天|前天)\s*(?:的|)体重|记录/;
    const dm = text.match(dRe);
    if (dm) {
      let dateStr = dm[1];
      if (dateStr === '昨天' || dateStr === '前天') dateStr = parseRelativeDate(dateStr);
      if (dateStr) {
        const idx = weightLog.findIndex(r => r.date === dateStr);
        if (idx !== -1) {
          weightLog.splice(idx, 1);
          refreshAllDerivedUI({ syncBackend: true });
          appendStructuredEvent('weight_deleted', { date: dateStr, source_action: 'chat_delete_weight' }, { eventTime: buildIsoFromLocalDate(dateStr) });
          historyNote = `[系统：已删除 ${dateStr} 的体重记录。]`;
        }
      }
    }
  }

  // Auto-log weight from chat: 体重81.5kg, 160斤, 称了81.5, 体重涨了2斤
  // (skip if a history edit was already performed)
  let weightVal = null;
  let weightDate = getTodayLocalDate();
  let weightDeltaKg = null;
  let weightDeltaMeta = null;
  let weightRejectNote = '';
  let immediateWeightReply = '';
  if (!historyNote) {
    weightDate = extractChatDateFromText(text, weightDate);

    const deltaInfo = parseWeightDeltaFromText(text);
    if (deltaInfo && !/(体重|称重|称了|称)\s*(?:是|为|到)?\s*[\d一二三四五六七八九十两俩]/.test(text)) {
      const baseWeight = getCurrentWeight();
      weightDeltaKg = deltaInfo.deltaKg;
      weightDeltaMeta = deltaInfo;
      weightVal = Math.round((baseWeight + deltaInfo.deltaKg) * 10) / 10;
    }

    if (weightVal === null) {
      const absoluteRe = /(?:(?:体重|称重|称(?:了|重)?|是)\s*(?:是|为|到)?\s*(\d{2,3}(?:\.\d)?)\s*(斤|kg|KG|公斤|千克)?|\b(\d{2,3}(?:\.\d)?)\s*(斤|kg|KG|公斤|千克)\b)/i;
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
        appendStructuredEvent('weight_recorded', { value_kg: weightVal, date: weightDate, delta_kg: weightDeltaKg, source_action: 'chat_weight_update' }, { eventTime: buildIsoFromLocalDate(weightDate), warnings: plausibility.severity === 'warn' ? [plausibility.reason] : [] });
        if (weightDeltaMeta) {
          immediateWeightReply = buildWeightUpdateReply(weightDeltaMeta, weightVal, weightDate, plausibility);
        }
        if (plausibility.severity === 'warn') {
          weightRejectNote = `[系统：体重已记录，但有复核提醒：${plausibility.reason} 请温和提醒用户确认，若伴随浮肿、气短、胸闷等症状建议咨询医生。]`;
        }
      } else {
        weightRejectNote = `[系统：疑似体重数据异常，${plausibility.reason} 未写入体重日志。请提醒用户确认单位和数值。]`;
        weightVal = null;
      }
    }
  }

  // Build system notes for the assistant context
  let systemNote = '';
  if (logResult && logResult.skipped && logResult.skipped.length > 0) {
    systemNote = `[系统：你提到的 ${logResult.skipped.join('、')} 今日已记录过了，未重复添加。]`;
  }
  if (weightVal) {
    const deltaText = weightDeltaMeta
      ? `用户说体重${weightDeltaMeta.changeWord}${weightDeltaMeta.amount}${weightDeltaMeta.unit}，已按 ${Math.abs(weightDeltaKg).toFixed(1)}kg 变化计算；`
      : '';
    systemNote = (systemNote ? systemNote + '\n' : '') + `[系统：${deltaText}已记录 ${weightDate} 体重 ${weightVal.toFixed(1)} kg。请明确回应用户：已更新体重记录，并说明单日体重上升/下降通常先看盐分、碳水、饮水、睡眠和排便，关注连续趋势。]`;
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
    const chatController = new AbortController();
    // Web search is a server-side hop before the model call; keep the client
    // budget wider than the old 30s so a slow free model can still answer.
    const chatTimeout = setTimeout(() => chatController.abort(), 45000);
    // 已登录走 v2（身份来自 token，客户端无法伪造 user_id）；未登录沿用 v1 演示路径。
    const loggedIn = !!authState.token;
    const chatBody = loggedIn
      ? { message: augmentedMessage, user_context: userContext }
      : {
          user_id: getApiUserId(),
          message: augmentedMessage,
          user_context: userContext,
          metrics: getCurrentProfilePayload()
        };
    const response = await fetch(loggedIn ? '/api/v2/chat' : '/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(chatBody),
      signal: chatController.signal
    });
    clearTimeout(chatTimeout);

    hideTyping();

    if (!response.ok) {
      throw new Error('Backend status ' + response.status);
    }

    const data = await response.json();
    const reply = data.reply || data.response;
    if (!reply) throw new Error('Empty response from backend');
    addChatMsg(reply.replace(/\n/g, '<br>'), 'bot', data.sources);
    applyBackendAction(data.action);
    // HITL: the bot asked a safety/clarification question and expects the next
    // message to be an answer. Keep it as a hint only; normal chat still works.
    input.placeholder = data.awaiting_reply
      ? '补充上面的信息，或回复“取消”'
      : '问健康、记录，或让我联网查最新信息...';

  } catch (err) {
    hideTyping();
    const isTimeout = err.name === 'AbortError';
    console.warn('LangChain backend unavailable, using local fallback:', err.message);
    // Fallback to local response when backend is offline
    const localReply = isTimeout ? 'AI 响应超时了，请稍后再试 😅' : getLocalResponse(text);
    addChatMsg(localReply, 'bot');
  }
}

/* ═══════════════════════════════════════
   DATA BACKUP
═══════════════════════════════════════ */
function getAllData() {
  const raw = localStorage.getItem(storageKey());
  let saved = {};
  try { saved = raw ? JSON.parse(raw) : {}; } catch (e) { saved = {}; }
  return {
    version: '1.1.0',
    exportDate: new Date().toISOString(),
    state: state,
    weightLog: weightLog,
    waterLog: waterLog,
    dietLog: dietLog,
    sleepLog: sleepLog,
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
    toast('✅ 数据已导出到 ' + a.download);
  } catch (err) {
    console.error('Export error:', err);
    toast('导出失败，请重试');
  }
}

async function restoreBackupToBackend(data) {
  if (!authState.token) return { localOnly: true };
  const res = await fetch('/api/v2/me/restore', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({
      weightLog: data.weightLog || [],
      waterLog: data.waterLog || data.storageData?.waterLog || {},
      dietLog: data.dietLog || data.storageData?.dietLog || {},
      sleepLog: data.sleepLog || data.storageData?.sleepLog || {}
    })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || ('HTTP ' + res.status));
  }
  return await res.json();
}

function importBackup(event) {
  const file = event.target.files[0];
  if (!file) return;

  const reader = new FileReader();
  reader.onload = async function(e) {
    try {
      const data = JSON.parse(e.target.result);

      // Validate
      if (!data.state || !Array.isArray(data.weightLog)) {
        toast('❌ 无效的备份文件格式');
        return;
      }

      // Restore
      if (data.state && typeof data.state === 'object') {
        Object.assign(state, data.state);
      }
      weightLog.splice(0, weightLog.length, ...data.weightLog);
      const srcSleep = data.sleepLog || data.storageData?.sleepLog || {};
      const srcWater = data.waterLog || data.storageData?.waterLog || {};
      const srcDiet = data.dietLog || data.storageData?.dietLog || {};
      sleepLog = srcSleep && typeof srcSleep === 'object' ? { ...srcSleep } : {};
      waterLog = srcWater && typeof srcWater === 'object' ? { ...srcWater } : {};
      dietLog = srcDiet && typeof srcDiet === 'object' ? { ...srcDiet } : {};

      // Imported data is a completed profile unless the file is explicitly empty.
      const importedEmpty = state.isEmptyProfile === true;
      document.getElementById('onboarding').style.display = importedEmpty ? 'flex' : 'none';
      suppressOnboardingPersist = importedEmpty;

      // Write to localStorage
      if (data.storageData && typeof data.storageData === 'object') {
        data.storageData.state = state;
        data.storageData.weightLog = weightLog;
        data.storageData.waterLog = waterLog;
        data.storageData.dietLog = dietLog;
        data.storageData.sleepLog = sleepLog;
      }
      persistData();
      refreshAllDerivedUI({ syncBackend: true });

      // A signed-in account hydrates from the backend on refresh, so a local
      // import alone would disappear. Push the history series explicitly.
      try {
        await restoreBackupToBackend(data);
        toast(`✅ 数据恢复成功：${data.weightLog.length} 条体重、${Object.keys(dietLog).length} 天饮食、${Object.keys(sleepLog).length} 天睡眠`);
      } catch (syncErr) {
        console.error('Import server sync error:', syncErr);
        toast('⚠️ 本地已恢复，但云端同步失败：' + syncErr.message);
      }
    } catch (err) {
      console.error('Import error:', err);
      toast('❌ 导入失败，文件格式有误');
    }
  };
  reader.readAsText(file);
  event.target.value = '';
}

async function clearAllData() {
  const firstConfirm = window.confirm('这会清除当前浏览器里的档案、体重记录、饮食记录、饮水记录、睡眠记录和报告缓存。此操作不可撤销，确定继续吗？');
  if (!firstConfirm) return;
  const secondConfirm = window.confirm('请再次确认：清除后会回到初始设置页，Demo 场景、报告缓存和本地聊天尺寸设置也会被清空。确定彻底重置吗？');
  if (!secondConfirm) return;

  // A signed-in account hydrates from the backend on the next refresh. Reset
  // the tenant first, otherwise the UI would show an empty state only briefly.
  if (authState.token) {
    try {
      const res = await fetch('/api/v2/me/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() }
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
    } catch (err) {
      toast('❌ 云端数据清理失败：' + err.message);
      return;
    }
  }

  // 清掉所有账号的本地缓存（含旧版共享 key、报告缓存、页面记录和 demo 标记），但保留登录凭证。
  Object.keys(localStorage)
    .filter((k) => k === STORAGE_KEY
      || k.startsWith(STORAGE_KEY + '.')
      || k === REPORT_CACHE_KEY
      || k.startsWith(REPORT_CACHE_KEY + '.')
      || k.startsWith('slimtrack.demo.loaded.')
      || k.startsWith('slimtrack.current.page.'))
    .forEach((k) => localStorage.removeItem(k));
  resetToEmptyState({ syncBackend: false, clearChatLayout: true });

  showInitialOnboarding();
  persistData();
  toast('已清空所有数据；需要演示时请点击 Demo 场景');
}


/* ─── DOM READY INIT ─── */
document.addEventListener('DOMContentLoaded', async function() {
  let hasSavedData = loadPersistedData();
  let tokenRejected = false;
  if (authState.token) {
    const hydrated = await hydrateAccountData();
    if (hydrated) hasSavedData = true;
    else if (!authState.token) tokenRejected = true; // hydrate 里判定 401 并清掉了 token
  }
  if (tokenRejected || (!authState.token && !getDemoFlag())) {
    // 只要没有有效登录态、也没有演示身份，就停在第一页（账号密码 + 两条演示）。
    // 不能拿「本地有缓存」当进站理由：旧版共享 key 里可能留着别人的数据，
    // 那种情况下继续初始化只会渲染出空壳，还会抛 null.toFixed 把整段打断。
    showEntryPage();
    document.documentElement.removeAttribute('data-init-page');
    return;
  }
  // Demo data is a rolling window: a sample saved last week would otherwise
  // draw its actual line only up to last week. Rebase it to today on reopen.
  if (refreshDemoWeightWindow()) persistData();
  // 没有任何数据：首页就是欢迎页，由用户自己选择「开始设置 / 载入 Demo / 登录」。
  // 不再自动灌 Demo1 —— 自动灌会让人以为「这账号本来就有数据」，
  // 也分不清自己到底是登录了还是只是在看演示。
  rebuildPredChart();
  syncProfileForm();
  syncOnboardingForm();

  const navAvatar = document.getElementById('navAvatar');
  if (navAvatar) {
    navAvatar.addEventListener('click', () => { showPage('profile'); });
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
        <span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:var(--surface2);color:var(--text2);">约 ${d.kcal} kcal</span>
        <span style="padding:3px 10px;border-radius:20px;font-size:11px;background:var(--surface2);color:var(--text2);">心率 ${d.hr}</span>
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
    if (confirm('确定要重置今日营养摄入数据吗？')) {
      const today = getTodayLocalDate();
      delete dietLog[today];
      delete waterLog[today];
      persistData();
      recalcTDEE();
      queueProfileSync();
      toast('已重置今日营养数据');
    }
  });

  // Safe derived-state update。不在此处重置报告视图：刷新后要保留当天已有报告。
  refreshAllDerivedUI({ persist: false, resetReport: false });
  document.getElementById('dateInput').value = getTodayLocalDate();
  // 入口页（#authModal）在 HTML 里默认显示，进站的人必须把它收起来。
  const entryModal = document.getElementById('authModal');
  const inSession = !!authState.token || !!getDemoFlag() || (hasSavedData && !tokenRejected);
  if (entryModal && inSession) entryModal.style.display = 'none';

  let justRegistered = false;
  try {
    justRegistered = sessionStorage.getItem('slimtrack.justRegistered') === '1';
    if (justRegistered) sessionStorage.removeItem('slimtrack.justRegistered');
  } catch (e) {}

  if (justRegistered) {
    // 刚注册：进第二页，也就是原来那个「你好，欢迎使用」引导。
    suppressOnboardingPersist = false;
    showInitialOnboarding();
  } else if (!inSession) {
    // 纯访客：第一页，账号密码 + 两条演示。
    showEntryPage();
  } else if (!hasSavedData) {
    // 已登录或演示身份，但手里没有数据。不退回入口页，也不退回引导页，
    // 用 Demo1 样本撑住界面并说明这是样本。
    suppressOnboardingPersist = false;
    applyDataSnapshot(getDemoScenarioData(), { syncBackend: false, persist: false, resetReport: false });
    if (typeof toast === 'function') {
      toast('这个账号还没有数据，当前显示的是演示样本；到「档案」填写你自己的信息就会替换');
    }
    restoreReportView();
  } else {
    suppressOnboardingPersist = false;
    // 只读恢复当天已有 AI 报告；没有缓存则回到生成引导页，不自动 POST。
    restoreReportView();
  }
  // token 过期时不写回去：此时 getApiUserId() 已经回落成 default，
  // 一写就把上一位用户的旧副本塞进访客默认槽里。
  if (!tokenRejected) persistData();
  // Restore the tab the user was on before refresh. Do this after data/profile
  // hydration so page init (charts, sleep/diet/exercise panels) sees real data.
  // 恢复路径不播进入动画；首帧 CSS 定位已完成，释放 data-init-page。
  showPage(savedCurrentPage(), false, false);
  document.documentElement.removeAttribute('data-init-page');
  // 恢复上次的主题 / 语言，并把开关按钮和登录按钮的文案对齐到当前状态。
  applyLang(currentLang(), { silent: true });
});
