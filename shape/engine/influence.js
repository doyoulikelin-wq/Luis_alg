/* Map an observed flow-to-natal pairing to the actual direction of 生 or 克. */
(() => {
  const cycle = ['木','火','土','金','水'];
  function describe(layer, link) {
    if (!layer?.active || !link) return null;
    const source = link.element;
    const target = link.targetElement ?? link.target?.slice(-1);
    const si = cycle.indexOf(source), ti = cycle.indexOf(target);
    if (si < 0 || ti < 0) return null;
    const difference = (ti - si + 5) % 5;
    const reverse = difference === 3 || difference === 4;
    const from = reverse ? target : source, to = reverse ? source : target;
    const kind = ['same','generate','control','control','generate'][difference];
    const verb = kind === 'generate' ? '生' : '克';
    const actor = link.source.replace(/\s+/g, ''), natal = '本命' + link.target.replace(/\s+/g, '');
    const sentence = kind === 'same' ? actor+'与'+natal+'同气。' :
      reverse ? natal+verb+actor+'。' : actor+verb+natal+'。';
    const caption = kind === 'same' ? source+'与'+target+'同气' : from+verb+to;
    return { from, to, target, source, element:source, kind, sentence, caption };
  }
  globalThis.ShapeInfluence = Object.freeze({
    describe,
    of(layer,index=0) { return describe(layer,layer?.links?.[index]); }
  });
})();
