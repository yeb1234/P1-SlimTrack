import re
from pathlib import Path

p = Path(r"C:\ProjectYeb\P1D\SlimTrack_files\app.js")
text = p.read_text(encoding="utf-8")

demo1 = '''function getDemoScenarioData() {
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
    weightLog: demoWeeklyWeights([
      96.8, 96.1, 95.2, 94.4, 93.8, 93.0, 92.4, 91.2, 90.6, 89.4,
      88.6, 87.9, 86.8, 85.9, 84.7, 83.6, 82.1, 80.2, 79.1, 78.6
    ]),
    waterLog: demo1WaterLog,
    sleepLog: demo1SleepLog,
    dietLog: demo1DietLog
  };
}
'''

demo2 = '''function getDemoScenarioData2() {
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
    weightLog: demoWeeklyWeights([83.6, 83.4, 83.8, 83.3, 83.5, 83.2, 83.6, 83.1, 83.0, 82.8]),
    waterLog: demo2WaterLog,
    sleepLog: demo2SleepLog,
    dietLog: demo2DietLog
  };
}
'''

start = text.index("function getDemoScenarioData() {")
end = text.index("function applyDataSnapshot(")
replacement = demo1 + "\n" + demo2 + "\n"
text = text[:start] + replacement + text[end:]
p.write_text(text, encoding="utf-8")
print("patched demo functions")
