/* Native bridge only: computation remains in the versioned model bundle. */
(function () {
    'use strict';
    // Foundation supplies historical offsets for the observation zone. Cache the
    // interval so the inner RK integration touches native code only at a seek
    // or clock change, never per sample. A DST jump is itself a boundary.
    let zone, offset, from = Infinity, until = -Infinity;
    function offsetAt(ms) {
        if (ms < from || ms >= until) {
            const interval = nativeClock(zone, ms);
            from = ms;
            offset = interval[0];
            until = interval[1];
        }
        return offset;
    }
    globalThis.GuiguiOrbitClock = {
        offsetAt,
        nextBoundary(ms) {
            const local = ms + offsetAt(ms);
            const nextDoubleHour = (Math.floor((local - 3600000) / 7200000) + 1) * 7200000 + 3600000;
            return Math.min(nextDoubleHour - offset, until);
        }
    };
    let generation = 0, chart = null, seed = null, stream = null, horizonMs = null, currentEpochMs = null, dayunPeriods = [];
    function periodsFor(nextChart, horizon) {
        const periods = [], first = nextChart.dayun.firstStartMs;
        if (first > nextChart.birthMs) periods.push({step: 0, pillar: '未起运', startMs: nextChart.birthMs, endMs: first});
        for (let step = 1; ; step++) {
            const start = TaoModel.addYears(first, (step - 1) * 10);
            if (start > horizon) break;
            const period = TaoModel.dayunAt(nextChart, start);
            periods.push({step: period.step, pillar: period.pillar, startMs: period.startMs, endMs: period.endMs});
        }
        return periods;
    }
    function frame(result) {
        const temporal = result.temporal;
        return {
            birthPillars: chart.pillars.slice(),
            hiddenStems: chart.pillars.map(pair => LunarUtil.ZHI_HIDE_GAN[pair[1]]),
            flowPillars: temporal.flowPillars.slice(),
            dayun: temporal.dayun.pillar || '未起运',
            dayunPeriods,
            epochMs: temporal.epochMs,
            birthMs: chart.birthMs,
            nowMs: horizonMs,
            seedPointsRemaining: result.seedPointsRemaining === undefined ? 9001 : result.seedPointsRemaining,
            profileLabel: (result.profile || chart.profile).label || (result.profile || chart.profile).id,
            mode: result.points ? 'continuous' : 'frozen-seed'
        };
    }
    function send(id, ok, value, includeNatal) {
        if (ok) nativeResult(JSON.stringify({id, ok, frame: frame(value)}),
            value.points || value.custom, includeNatal ? value.baseline : null);
        else nativeResult(JSON.stringify({id, ok, error: String(value)}), null, null);
    }
    // A dedicated native OrbitEngine instance runs these fixed-instant views.
    // Each path uses exactly one drive switch and the original RK4 protocol.
    let lastLayerInput = null, layerChart = null;
    function layerSnapshot(input, epochMs, index, expectedPillar) {
        const key = JSON.stringify(input);
        if (key !== lastLayerInput) {
            zone = input.observationZone;
            from = Infinity; until = -Infinity;
            layerChart = TaoModel.chart(input);
            lastLayerInput = key;
        }
        const enabled = [0, 1, 2, 3, 4].map(i => i === index);
        const evaluation = TaoModel.evaluate({chart: layerChart, epochMs, enabled});
        const layer = evaluation.temporal.layers[index];
        if (!layer || !layer.active || layer.pillar !== expectedPillar)
            throw Error('干支已更新，请重新读取此层。');
        const points = FlowExperiment.integrateSync(evaluation.params, 600, 90).points;
        // The complete 9,001-point orbit is sampled at every sixth point for display.
        const samples = new Float64Array(1501 * 3);
        for (let i = 0; i < 1501; i++) {
            for (let axis = 0; axis < 3; axis++) samples[3*i+axis] = points[18*i+axis];
        }
        const elements = ['木','火','土','金','水'];
        const names = ['年','月','日','时'];
        const natal = layerChart.pillars;
        const raw = BaziEncodingV05.rawChannels8(natal, Array(4).fill(layer.pillar))[0];
        const symbolElement = (p, i) => i ? LunarUtil.WU_XING_ZHI[p[1]] : LunarUtil.WU_XING_GAN[p[0]];
        const sourceElements = [0,1].map(i => symbolElement(layer.pillar, i));
        const links = sourceElements.map((element,i) => {
            let slot = i;
            for (let k = i + 2; k < 8; k += 2) if (Math.abs(raw[k]) > Math.abs(raw[slot])) slot = k;
            const pi = Math.floor(slot / 2), kind = i ? '支' : '干';
            const targetElement = symbolElement(natal[pi], i);
            const relation = ['同气','生','克','受克于','受生于'][(elements.indexOf(targetElement)-elements.indexOf(element)+5)%5];
            return {
                source: layer.label+kind+' '+layer.pillar[i]+element,
                target: names[pi]+kind+' '+natal[pi][i]+targetElement,
                element, relation, channel: i ? 'branch' : 'stem', targetSlot: slot, strength: Math.abs(raw[slot]),
                layerFraction: (((index+i+1)%3)*2+i+.5)/6,
                natalFraction: (((index+i)%3)*8+slot+.5)/24
            };
        }).sort((a,b) => b.strength-a.strength);
        return {points: samples, metadata: JSON.stringify({elements: sourceElements, links})};
    }
    globalThis.TaoNative = {
        layerSnapshot,
        invalidate() { generation++; chart = null; seed = null; stream = null; horizonMs = null; currentEpochMs = null; dayunPeriods = []; },
        async request(id, operation, payload) {
            const token = generation;
            const cancelled = () => token !== generation;
            try {
                let result;
                if (operation === 'generate') {
                    zone = payload.input.observationZone;
                    from = Infinity;
                    until = -Infinity;
                    const nextChart = TaoModel.chart(payload.input);
                    const nextHorizon = Math.max(nextChart.birthMs, Date.now());
                    const selectedEpoch = payload.epochMs == null ? nextChart.birthMs : payload.epochMs;
                    if (!Number.isSafeInteger(selectedEpoch) || selectedEpoch < nextChart.birthMs || selectedEpoch > nextHorizon)
                        throw Error('观测时刻须位于出生至本次生成时的当前时间之间。');
                    result = await TaoModel.compute({chart: nextChart, epochMs: selectedEpoch}, {shouldCancel: cancelled});
                    if (cancelled()) throw Error('Cancelled');
                    chart = nextChart; seed = result; stream = null;
                    horizonMs = nextHorizon; currentEpochMs = selectedEpoch; dayunPeriods = periodsFor(nextChart, nextHorizon);
                    send(id, true, result, true);
                    return;
                }
                if (!chart || !seed) throw Error('请先生成生辰轨迹。');
                if (operation === 'start') {
                    if (!stream) stream = TaoContinuous.create({sessionId: 'native-' + generation, chart,
                        epochMs: seed.temporal.epochMs, profile: seed.profile, seedPoints: seed.custom,
                        seedParameters: seed.parameters, seedProvenance: seed.temporal.epochMs === chart.birthMs ? 'frozen-birth-window' : 'frozen-date-window'});
                    result = stream.snapshot();
                } else if (operation === 'advance') {
                    if (!stream) throw Error('请先开始连续演化。');
                    if (currentEpochMs + payload.civilMilliseconds > horizonMs) throw Error('演化不能超过本次生成时的当前时间。');
                    result = await stream.advance({civilDurationMs: payload.civilMilliseconds}, {shouldCancel: cancelled});
                } else throw Error('未知的轨迹操作。');
                if (cancelled()) throw Error('Cancelled');
                currentEpochMs = result.epochMs;
                send(id, true, result, false);
            } catch (error) { send(id, false, error.message || error); }
        }
    };
})();
