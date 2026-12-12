// Run the model exactly as the native JavaScriptCore host loads it, using a fixed UTC+08 fixture.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = (file) => fs.readFileSync(path.join(__dirname, file), 'utf8');
const engine = vm.createContext({
  TAO_DATA: JSON.parse(read('engine/model-parameters.json')),
  nativeClock(zone) {
    assert.equal(zone, 'Asia/Shanghai');
    return [8 * 3600_000, Infinity]; // The synthetic 2000–2020 observation interval has no DST here.
  },
  setTimeout
});
for (const name of ['vendor/lunar-1.7.7.js', 'engine/taoniq-engine.js',
                    'engine/guigui-orbit-bridge.js', 'engine/natal-particles.js', 'engine/influence.js']) {
  vm.runInContext(read(name), engine, {filename:name});
}
const chart = engine.TaoModel.chart({birth:'2000-01-02T03:04:00', gender:'female'});
const input = {...chart.input, observationZone:'Asia/Shanghai'};
const epoch = Date.parse('2020-06-05T12:00:00+08:00');
// The layerSnapshot bridge normally receives the calendar-authoritative pillar from Swift.
const terms = engine.Solar.fromYmdHms(2020, 6, 5, 12, 0, 0).getLunar().getEightChar();
const expectedYear = terms.getYear();
engine.TaoNative.layerSnapshot(input, epoch, 1, expectedYear);
const temporal = engine.TaoModel.temporal(chart, epoch);
const pathOf = (params) => engine.FlowExperiment.integrateSync(params, 600, 90).points;
const baseline = pathOf(chart.values);
assert.equal(chart.features.length, 8);
assert.equal(chart.structuralFeatures.length, 28);
assert.ok(chart.domainValid);
// Golden mapping obtained independently from the archived Build 16 application bundle.
assert.deepEqual(Array.from(chart.pillars), ['己卯','丙子','己未','丙寅']);
const expected = [0.9127207312825135,0.532929249368209,0.6308196882837495,3.475441144467965,
                  0.6314500962856943,-0.05568812718073022,0.8007661072901656,3.6045186671581857];
assert.ok(chart.values.every((value,k) => Math.abs(value-expected[k]) < 1e-12));

assert.equal(baseline.length, 3 * 9001);
assert.ok(baseline.every(Number.isFinite));
const hidden = Array.from(chart.pillars, pillar => engine.LunarUtil.ZHI_HIDE_GAN[pillar[1]]);
const cloud = engine.NatalParticles.build(baseline, chart.pillars, hidden);
assert.equal(cloud.points.length, 2400);
assert.equal(Object.values(cloud.byElement).reduce((n,group) => n+group.length, 0), 2400);
assert.equal(cloud.spans.filter(s => s.kind === 'hidden').reduce((n,s) => n+s.end-s.start+1, 0), 300);

assert.deepEqual(Object.fromEntries(Object.entries(cloud.byElement).map(([k,v]) => [k,v.length])),
                 {木:575, 火:650, 土:875, 金:0, 水:300});
const matches = [];
for (const [index,layer] of temporal.layers.entries()) {
  assert.ok(layer.active);
  const slice = engine.TaoNative.layerSnapshot(input, epoch, index, layer.pillar);
  assert.equal(slice.points.length, 1501 * 3);
  assert.ok(slice.points.every(Number.isFinite));
  const meta = JSON.parse(slice.metadata);
  assert.equal(meta.links.length, 2);
  assert.deepEqual(meta.links.map(link => link.channel).sort(), ['branch','stem']);
  const mask = temporal.layers.map((_, i) => i === index);
  const driven = engine.TaoModel.evaluate({chart, epochMs:epoch, enabled:mask});
  const full = pathOf(driven.params);
  assert.equal(full.length, baseline.length);
  for (let point=0; point<1501; point++)
    for (let axis=0; axis<3; axis++)
      assert.equal(slice.points[point*3+axis], full[point*18+axis]);
  for (const link of meta.links) {
    const shown = engine.ShapeInfluence.describe(layer, link);
    assert.ok(shown.caption.length);
    matches.push({layer:layer.id, pillar:layer.pillar, channel:link.channel, target_slot:link.targetSlot,
                  sentence:shown.sentence, target:shown.target});
  }
}
const sample = {birth:input.birth, gender:input.gender, timezone:input.observationZone,
  observed_at:new Date(epoch).toISOString(), pillars:Array.from(chart.pillars), matches};
async function verifyContinuation() {
  const ev = engine.TaoModel.evaluate({chart, epochMs:epoch});
  const seed = pathOf(ev.params);
  const stream = engine.TaoContinuous.create({sessionId:'synthetic', chart, epochMs:epoch,
    seedPoints:seed, seedParameters:ev.params, seedProvenance:'frozen-date-window'});
  const next = await stream.advance({civilDurationMs:756000});
  assert.equal(next.seedPointsRemaining, 9000);
  assert.deepEqual(Array.from(next.points.slice(0,-3)), Array.from(seed.slice(3)));
  assert.ok(next.points.every(Number.isFinite));
}
verifyContinuation().then(() => {
  if (process.argv.includes('--json')) console.log(JSON.stringify(sample));
  else console.log('Shape OK: 28 features, 8 parameters, 9,001 points, 2,400 particles, five layers, ten links, continuous advance.');
}).catch(error => { console.error(error); process.exitCode = 1; });
