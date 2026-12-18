// node shape/test_ripple.cjs
// GUIGUI_IOS=/path/to/Luis_ios/Guigui node shape/test_ripple.cjs also checks the shipping JS.
'use strict';
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function engine(folder) {
  const read = name => fs.readFileSync(path.join(folder, name), 'utf8');
  const context = vm.createContext({});
  if (folder === bundled) context.TAO_DATA = JSON.parse(read('model-parameters.json'));
  for (const name of ['taoniq-engine.js', 'core-ripple.js'])
    vm.runInContext(read(name), context, {filename: name});
  return context.CoreRipple;
}

const bundled = path.join(__dirname, 'engine');
const engines = [engine(bundled)];
if (process.env.GUIGUI_IOS)
  engines.push(engine(path.join(process.env.GUIGUI_IOS, 'Shape', 'Resources')));

// Include a repeated-pillar stress case with many tied slots.
const charts = ['庚辰 戊子 甲寅 己巳', '己卯 丙子 己未 丙寅', '甲子 甲子 甲子 甲子',
                '辛酉 丁酉 辛酉 丁酉', '壬申 丙午 甲子 甲戌', '癸亥 乙卯 甲午 乙丑'].map(s => s.split(' '));
const values = JSON.parse(execFileSync('python3', ['-B', '-c', `
import json, sys
from ripple_score import calculate
from luck_periods import CYCLE
def cycle(chart):
    pillars = dict(zip(('year', 'month', 'day', 'hour'), chart))
    for i in range(720):
        result = calculate(pillars, CYCLE[i//12], CYCLE[i%60])
        yield [result['rank'], result['settle'], result['clarity']]
print(json.dumps([list(cycle(c)) for c in json.load(sys.stdin)], ensure_ascii=False))
`], {cwd:path.join(__dirname, '../server'), input:JSON.stringify(charts), encoding:'utf8'}));

for (const model of engines) {
  for (const [c, chart] of charts.entries()) {
    const ranks = model.rankCycle(chart);
    assert.equal(ranks.length, 720);
    for (const [slot, rank] of ranks.entries()) {
      assert.deepEqual(values[c][slot], [rank, model.settle(rank), model.clarityText(rank)],
                       chart.join(' ') + ' slot ' + slot);
    }
  }
}
console.log('清浊复算一致，' + (charts.length * 720) + ' 个日时样本 × ' + engines.length + ' 套 JS 资源');
