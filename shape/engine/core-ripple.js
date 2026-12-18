// Scoring portion of Guigui/Shape/Resources/core-ripple.js. No canvas required.
(() => {
  // Keep the original opposing energy as the primary key. Break ties
  // by day/hour distance, then by the hourly stem/branch contrast on
  // each natal pillar. Quantize only to suppress floating point noise.
  function disagreement(day, hour, slot) {
    let opposed=0, distance=0, contrast=0;
    for(let i=0;i<day.length;i++) {
      if(day[i]*hour[i]<0) opposed+=Math.min(day[i]**2,hour[i]**2);
      distance+=(day[i]-hour[i])**2;
      if(i%2===1) contrast+=(hour[i]-hour[i-1])**2;
    }
    return {slot, opposed:Math.round(opposed*1e9),
            distance:Math.round(distance*1e9), contrast:Math.round(contrast*1e9)};
  }

  function compare(a,b) {
    return a.opposed-b.opposed || a.distance-b.distance || a.contrast-b.contrast;
  }

  function rankCycle(pillars) {
    const channels=Array.from({length:60},(_,i)=>BaziEncodingV05.rawChannels8(pillars,[i,i,i,i])[0]);
    // 60 days x 12 hours. The 子 hour stem repeats every five days.
    const cycle=Array.from({length:720},(_,slot)=>
      disagreement(channels[Math.floor(slot/12)],channels[slot%60],slot)
    ).sort(compare);
    const ranks=new Float64Array(cycle.length);
    for(let i=0;i<cycle.length;) {
      let end=i+1;
      while(end<cycle.length && compare(cycle[i],cycle[end])===0) end++;
      // Exact ties keep their midrank, regardless of chronological order.
      const rank=(i+end)/(2*cycle.length);
      while(i<end) ranks[cycle[i++].slot]=rank;
    }
    return ranks;
  }

  function turbidity(pillars, day, hour) {
    const [d,h]=BaziEncodingV05.indices([day,hour,day,hour]);
    if(Math.floor(h/12)!==d%5) throw Error('Invalid day/hour pair');
    return rankCycle(pillars)[12*d+h%12];
  }

  // Round only the displayed complement. Guidance and motion keep the original rank.
  function clarityText(rank) {
    const tenths=Math.round(10-rank*10);
    return tenths===0 ? '清不足一成' : '清'+'一二三四五六七八九十'[tenths-1]+'成';
  }

  function settle(rank) { return rank>=2/3; }
  globalThis.CoreRipple = {settle, clarityText, turbidity, rankCycle};
})();
