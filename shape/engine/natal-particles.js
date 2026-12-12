// Assign the existing natal orbit's samples to their visible and hidden stem sources.
(() => {
  'use strict';
  const stems='甲乙丙丁戊己庚辛壬癸', branches='子丑寅卯辰巳午未申酉戌亥';
  const elements=['木','火','土','金','水'];
  const branchElements='水土木木土火火土金金土水';
  const perSlot=100, hiddenBudget=25, repeats=3, total=8*perSlot*repeats;

  function build(flat, pillars, hiddenStems) {
    if(!flat || flat.length<6 || flat.length%3 || !flat.every(Number.isFinite) ||
       !Array.isArray(pillars) || pillars.length!==4 || !Array.isArray(hiddenStems) || hiddenStems.length!==4) return null;

    const sources=Object.fromEntries(elements.map(e=>[e,{visible:[],hidden:[]}]));
    const slots=[];
    const stemElement=s=>elements[Math.floor(stems.indexOf(s)/2)];
    for(let pillar=0;pillar<4;pillar++) {
      const pair=pillars[pillar], hidden=hiddenStems[pillar];
      if(typeof pair!=='string' || pair.length!==2 || !stems.includes(pair[0]) || !branches.includes(pair[1]) ||
         !Array.isArray(hidden) || hidden.length<1 || hidden.length>3 ||
         !hidden.every(s=>typeof s==='string' && s.length===1 && stems.includes(s))) return null;
      const [stem,branch]=pair;
      const stemSource={pillar,slot:2*pillar,element:stemElement(stem),kind:'visible',symbol:stem,branch:''};
      const branchSource={pillar,slot:2*pillar+1,element:branchElements[branches.indexOf(branch)],kind:'visible',symbol:branch,branch};
      const latent=hidden.map(symbol=>({pillar,slot:branchSource.slot,element:stemElement(symbol),kind:'hidden',symbol,branch}));
      for(const source of [stemSource,branchSource,...latent]) sources[source.element][source.kind].push(source);
      slots.push([stemSource],[branchSource,...latent]);
    }

    const owners=[],spans=[],byElement=Object.fromEntries(elements.map(e=>[e,[]]));
    function append(source,count) {
      const start=owners.length, end=start+count-1;
      spans.push({...source,start,end});
      for(let i=start;i<=end;i++){
        owners.push(source.element);
        byElement[source.element].push(i);
      }
    }
    for(let pass=0;pass<repeats;pass++){
      for(const [visible,...hidden] of slots){
        if(!hidden.length){ append(visible,perSlot); continue; }
        // Keep the central sample explicitly owned by the branch: flow links land there.
        append(visible,perSlot-hiddenBudget);
        // Rotate the indivisible extra seed across repeats. A three-stem branch
        // gives each stem 25 seeds in all; a two-stem branch gives 38 and 37.
        const base=Math.floor(hiddenBudget/hidden.length), remainder=hiddenBudget%hidden.length;
        hidden.forEach((source,index)=>{
          const rank=(index-pass%hidden.length+hidden.length)%hidden.length;
          append(source,base+(rank<remainder?1:0));
        });
      }
    }
    const points=owners.map((_,i)=>{
      const pos=((i+.5)/total)*(flat.length/3-1), base=Math.floor(pos)*3, rem=pos%1;
      return [0,1,2].map(k=>flat[base+k]+rem*(flat[base+3+k]-flat[base+k]));
    });
    return {points,owners,byElement,spans,sources};
  }
  globalThis.NatalParticles=Object.freeze({build});
})();
