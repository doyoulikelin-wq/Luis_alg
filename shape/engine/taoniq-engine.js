// Vendored TAONIQ-iOS ce4e260, numerical modules unchanged. The calendar hooks use Guigui civil pillars and time zones.
(function(){ const module=undefined,define=undefined;
// The host loads model-parameters.json into globalThis.TAO_DATA before this bundle.
// lunar-javascript 1.7.7 is loaded from the existing Guigui calendar resource.
;
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.BaziEncodingV05=factory();})(typeof globalThis!=='undefined'?globalThis:this,function(){
 'use strict';
 const STEMS='甲乙丙丁戊己庚辛壬癸',BRANCHES='子丑寅卯辰巳午未申酉戌亥';
 const W=[.4,.3,.2,.1],RAW_BUDGETS=[1,.3,.09,.027],BUDGETS=RAW_BUDGETS.map(x=>x/1.417),BE=[4,2,0,0,2,1,1,2,3,3,2,4];
 const mod=(a,n)=>(a%n+n)%n;
 function index(p){if(typeof p==='number'){if(!Number.isInteger(p)||p<0||p>=60)throw Error('Invalid Jiazi index');return p;}const s=STEMS.indexOf(p[0]),b=BRANCHES.indexOf(p[1]);for(let n=0;n<60;n++)if(n%10===s&&n%12===b)return n;throw Error('Invalid pillar');}
 const indices=p=>{if(p.length!==4)throw Error('Four ordered pillars required');return p.map(index);};
 function E(b,c){if(b===c)return 0;if((c+1)%5===b)return 1;if((b+1)%5===c)return -1;if((c+2)%5===b)return -.75;if((b+2)%5===c)return .75;throw Error('Invalid element');}
 function components(b,c){b=index(b);c=index(c);const bs=b%10,cs=c%10,bb=b%12,cb=c%12;return [E(Math.floor(bs/2),Math.floor(cs/2)),bs%2===cs%2?1:-1,E(BE[bb],BE[cb]),mod(bb+cb,12)===1?1:mod(bb-cb,12)===6?-1:0];}
 function tensor(birth,current){birth=indices(birth);current=indices(current);return current.map(c=>birth.map(b=>components(b,c)));}
 function layerVectors16(birth,current){return tensor(birth,current).map(layer=>layer.flatMap((comp,j)=>comp.map(x=>Math.sqrt(W[j])*x/2)));}
 function componentMeans(birth,current){return tensor(birth,current).map(layer=>Array.from({length:4},(_,k)=>layer.reduce((s,c,j)=>s+W[j]*c[k],0)));}
 function rawChannels8(birth,current){return tensor(birth,current).map(layer=>layer.flatMap((c,j)=>[Math.sqrt(W[j])*(.8*c[0]+.2*c[1]),Math.sqrt(W[j])*(.75*c[2]+.25*c[3])]));}
 let H=[[1]];while(H.length<8){const old=H;H=old.map(r=>r.concat(r)).concat(old.map(r=>r.concat(r.map(v=>-v))));}H=H.map(r=>r.map(v=>v/Math.sqrt(8)));
 function unitChannels8(birth,current){return rawChannels8(birth,current).map(r=>{const norm=Math.hypot(...r);if(norm<.2-1e-12)throw Error('Channel norm lower bound violated');return H.map(row=>row.reduce((s,a,i)=>s+a*r[i],0)/norm);});}
 function weightedUnitChannels8(birth,current,budgets=BUDGETS){return unitChannels8(birth,current).map((row,s)=>row.map(v=>budgets[s]*v));}
 return {components,tensor,interactionTensor:tensor,layerVectors16,componentMeans,rawChannels8,unitChannels8,weightedUnitChannels8,indices,birthWeights:W.slice(),rawLayerBudgets:RAW_BUDGETS.slice(),layerBudgets:BUDGETS.slice(),componentNames:['stemE','stemPolarity','branchE','branchRelation'],hadamard8:H};
});

;
(function(root,factory){
 if(typeof module==='object'&&module.exports)module.exports=factory(require('./encoding.js'));
 else root.FlowDriveV09=factory(root.BaziEncodingV05);
})(typeof globalThis!=='undefined'?globalThis:this,function(E){
 'use strict';
 const ORDER=['alpha','beta','tau','delta','epsilon','zeta','kappa','eta'];
 function positiveAxisRoot(alpha,tau){
  if(!(alpha>0)||!(tau>0)||!Number.isFinite(alpha)||!Number.isFinite(tau))throw Error('Positive finite alpha and tau required for axis root');
  const q=3*tau/(2*Math.pow(alpha,1.5));
  return 2*Math.sqrt(alpha)*(q<=1?Math.cos(Math.acos(q)/3):Math.cosh(Math.acosh(q)/3));
 }
 function sigmoid(x){return x>=0?1/(1+Math.exp(-x)):Math.exp(x)/(1+Math.exp(x));}
 function negativeAxisCritical(alpha,beta,delta,zeta,q){
  if(q>1)return 0;
  if(!(alpha>0&&q>0))throw Error('Positive alpha and q required for negative axis root');
  const zminus=2*Math.sqrt(alpha)*Math.cos((Math.acos(q)+2*Math.PI)/3);
  return Math.hypot(zminus-beta,delta+zeta*zminus)/Math.abs(zminus);
 }
 function birthKey(pillars,parameters){return JSON.stringify({pillars,params:ORDER.map(k=>parameters[k])});}
 function evaluate(birthPillars,dayunPillar,flowPillars,birthParameters,config){
  let mappingProfile=null;
  if(config&&config.mapping_mode==='birth-calibrated-profile'){
   const key=birthKey(birthPillars,birthParameters),profile=config.birth_profiles&&config.birth_profiles[key];
   if(!profile)throw Error('Birth profile has not been calibrated by the frozen v0.9 protocol; no silent fallback is applied');
   mappingProfile={id:profile.id,label:profile.label,source:'birth-only-calibration',fallback:profile.fallback,eligibleCount:profile.eligibleCount,totalCandidates:9,key,calibrationStats:profile.calibrationStats};
   config=Object.assign({},config,profile.candidate);
  }
  if(config&&config.response_caps&&(!Array.isArray(config.response_caps)||config.response_caps.length!==8||config.response_caps.some(x=>!(x>0)||!Number.isFinite(x))))throw Error('Eight positive finite response_caps required');
  if(config&&config.eta_damping!==undefined&&(!Number.isFinite(config.eta_damping)||config.eta_damping<0))throw Error('Nonnegative finite eta_damping required');
  if(!E)throw Error('Load flow_calendar_bundle.js before drive.js');
  if(!config||typeof config.gain!=='number'||!Number.isFinite(config.gain))throw Error('A frozen numeric config.gain is required');
  const weights=config.weights,amplitudes=config.amplitudes;
  if(!Array.isArray(weights)||weights.length!==5||weights.some(x=>!Number.isFinite(x)||x<0))throw Error('Five nonnegative weights required');
  if(!Array.isArray(amplitudes)||amplitudes.length!==8||amplitudes.some(x=>!Number.isFinite(x)))throw Error('Eight finite amplitudes required');
  if(config.parameter_order&&JSON.stringify(config.parameter_order)!==JSON.stringify(ORDER))throw Error('Parameter order mismatch');
  if(config.additive_indices&&JSON.stringify(config.additive_indices)!=='[5]')throw Error('Only zeta is additive in this frozen driver');
  const birth=ORDER.map(k=>birthParameters[k]);
  if(birth.some(x=>!Number.isFinite(x)))throw Error('Eight finite birth parameters required');
  const disabled=new Set(config.disabled_layers||[]);
  for(const s of disabled)if(!Number.isInteger(s)||s<0||s>4)throw Error('disabled_layers must contain layer indices0..4');
  if(dayunPillar!==null && (typeof dayunPillar!=='string'||dayunPillar.length!==2))throw Error('dayunPillar must be a valid Jiazi string or null before first luck period');
  const dayunActive=dayunPillar!==null;
  if(!dayunActive)disabled.add(0);
  const flowVectors=E.unitChannels8(birthPillars,flowPillars);
  const dayunVector=dayunActive?E.unitChannels8(birthPillars,Array(4).fill(dayunPillar))[0]:Array(8).fill(0);
  const originalVectors=[dayunVector,...flowVectors];
  const matrix=config.direction_matrix;
  if(matrix&&(!Array.isArray(matrix)||matrix.length!==8||matrix.some(v=>!Array.isArray(v)||v.length!==8||v.some(x=>!Number.isFinite(x)))))throw Error('direction_matrix must be finite8x8');
  const vectors=matrix?originalVectors.map(v=>matrix.map(row=>row.reduce((s,x,j)=>s+x*v[j],0))):originalVectors;
  const rawNorms=[dayunActive?Math.hypot(...E.rawChannels8(birthPillars,Array(4).fill(dayunPillar))[0]):0,...E.rawChannels8(birthPillars,flowPillars).map(v=>Math.hypot(...v))];
  const contributions=vectors.map((v,s)=>v.map(x=>disabled.has(s)?0:weights[s]*x));
  const D=Array.from({length:8},(_,j)=>contributions.reduce((s,v)=>s+v[j],0));
  const uncappedChanges=D.map((x,j)=>config.gain*amplitudes[j]*x);
  const changes=config.response_caps?uncappedChanges.map((x,j)=>config.response_caps[j]*Math.tanh(x/config.response_caps[j])):uncappedChanges;
  if(config.eta_damping)changes[7]-=config.eta_damping*(1-Math.exp(-D.reduce((s,x)=>s+x*x,0)));
  if(config.delta_bias)changes[3]+=config.delta_bias*(1-Math.exp(-D.reduce((s,x)=>s+x*x,0)));
  const inactive=config.gain===0||contributions.every(v=>v.every(x=>x===0));
  const params=birth.map((p,j)=>inactive?p:j===5?p+changes[j]:p*Math.exp(changes[j]));
  const tauTransform=config.tau_transform||'exponential';
  const qBirth=3*birth[2]/(2*Math.pow(birth[0],1.5));
  let qCurrent=3*params[2]/(2*Math.pow(params[0],1.5));
  if(tauTransform==='birth-axis-branch'){
   if(!(qBirth>0&&Number.isFinite(qBirth)))throw Error('Positive finite birth q required');
   qCurrent=inactive?qBirth:qBirth>1?1+(qBirth-1)*Math.exp(changes[2]):qBirth<1?sigmoid(Math.log(qBirth/(1-qBirth))+changes[2]):1;
   if(!inactive)params[2]=(2/3)*Math.pow(params[0],1.5)*qCurrent;
  }else if(tauTransform!=='exponential')throw Error('Unknown tau_transform');
  const betaTransform=config.beta_transform||'exponential';
  if(betaTransform==='axis-root-logistic'){
   const cap=config.axis_beta_cap;
   if(!(cap>0&&cap<1))throw Error('axis_beta_cap must be in(0,1)');
   const rootBirth=positiveAxisRoot(birth[0],birth[2]),r0=birth[1]/(cap*rootBirth);
   if(!(r0>0&&r0<1))throw Error('Birth beta must be below axis_beta_cap times positive axis root');
   if(!inactive)params[1]=cap*positiveAxisRoot(params[0],params[2])*sigmoid(Math.log(r0/(1-r0))+changes[1]);
  }else if(betaTransform!=='exponential')throw Error('Unknown beta_transform');
  const kappaTransform=config.kappa_transform||'exponential';
  if(kappaTransform==='negative-axis-gap'){
   const criticalBirth=negativeAxisCritical(birth[0],birth[1],birth[3],birth[5],qBirth);
   const gapBirth=birth[6]-criticalBirth;
   if(!(gapBirth>0))throw Error('Birth kappa must exceed negative-axis critical value');
   if(!inactive){
    const qForThreshold=3*params[2]/(2*Math.pow(params[0],1.5));
    params[6]=negativeAxisCritical(params[0],params[1],params[3],params[5],qForThreshold)+gapBirth*Math.exp(changes[6]);
   }
  }else if(kappaTransform!=='exponential')throw Error('Unknown kappa_transform');
  if(params.some(x=>!Number.isFinite(x)))throw Error('Non-finite driven parameter');
  const scaledContributions=contributions.map(v=>v.map((x,j)=>config.gain*amplitudes[j]*x));
  return {mapping_profile:mappingProfile,params,parameters:Object.fromEntries(ORDER.map((k,j)=>[k,params[j]])),parameter_order:ORDER.slice(),D,original_unit_channels:originalVectors,uncapped_changes:uncappedChanges,unit_channels:vectors,layer_contributions:contributions,standardized_changes:changes,standardized_layer_contributions:scaledContributions,layer_input_norms:contributions.map(v=>Math.hypot(...v)),layer_scaled_norms:scaledContributions.map(v=>Math.hypot(...v)),raw_channel_norms:rawNorms,dayun_pillar:dayunPillar,dayun_active:dayunActive,layer_order:['dayun','year','month','day','hour'],gain:config.gain,response_caps:config.response_caps?config.response_caps.slice():null,eta_damping:config.eta_damping||0,weights:weights.slice(),amplitudes:amplitudes.slice(),disabled_layers:[...disabled],additive_indices:[5],beta_transform:betaTransform,tau_transform:tauTransform,kappa_transform:kappaTransform,axis_q:qCurrent};
 }
 return {evaluate,birthKey,positiveAxisRoot,negativeAxisCritical,parameter_order:ORDER.slice()};
});

;
(function(root,factory){
  if(typeof module==='object'&&module.exports)module.exports=factory(require('./drive.js'));
  else root.FlowExperiment=factory(root.FlowDriveV09);
})(typeof globalThis!=='undefined'?globalThis:this,function(Drive){
  'use strict';
  const ORDER=['alpha','beta','tau','delta','epsilon','zeta','kappa','eta'];
  const INITIAL=[0.1,0,0];
  const MAX_STEP=0.0025, SAMPLE_STEP=0.01, CHUNK=8000;
  function finite(x,name){if(!Number.isFinite(x))throw Error(name+' must be finite');return x;}
  function normalize(request){
    if(!request||!Drive)throw Error('FlowDrive and a request are required');
    const enabled=request.enabled===undefined?[true,true,true,true,true]:request.enabled;
    const multipliers=request.multipliers===undefined?[1,1,1,1,1]:request.multipliers;
    if(!Array.isArray(enabled)||enabled.length!==5||enabled.some(x=>typeof x!=='boolean'))throw Error('Five boolean enabled values required');
    if(!Array.isArray(multipliers)||multipliers.length!==5||multipliers.some(x=>!Number.isFinite(x)||x<0||x>2))throw Error('Five intensity multipliers in [0,2] required');
    const base=request.birthParameters;
    if(!base||ORDER.some(k=>!Number.isFinite(base[k])))throw Error('Eight finite birthParameters required');
    const config=request.driveConfig;
    if(!config||!Array.isArray(config.weights)||config.weights.length!==5)throw Error('A v0.9 driveConfig is required');
    if(request.dayunPillar!==null && (typeof request.dayunPillar!=='string'||request.dayunPillar.length!==2))throw Error('A dayunPillar string or explicit null is required');
    const effective=enabled.map((v,j)=>v&&(j!==0||request.dayunPillar!==null)?multipliers[j]:0);
    const cfg=Object.assign({},config,{weights:config.weights.map((w,j)=>w*effective[j]),disabled_layers:effective.flatMap((v,j)=>v===0?[j]:[])});
    const burnIn=request.burnIn===undefined?600:finite(request.burnIn,'burnIn');
    const windowDays=request.windowDays===undefined?90:finite(request.windowDays,'windowDays');
    if(burnIn<0||burnIn>2000||windowDays<=0||windowDays>365)throw Error('Protocol duration outside supported range');
    for(const d of [burnIn,windowDays])if(Math.abs(d/SAMPLE_STEP-Math.round(d/SAMPLE_STEP))>1e-7)throw Error('Duration must be a multiple of 0.01 model unit');
    const evaluated=Drive.evaluate(request.birthPillars,request.dayunPillar,request.flowPillars,base,cfg);
    const birth=ORDER.map(k=>base[k]);
    const key=JSON.stringify({birth,burnIn,windowDays,maxStep:MAX_STEP,sampleStep:SAMPLE_STEP,initial:INITIAL});
    return {birth,evaluated,enabled:enabled.slice(),multipliers:multipliers.slice(),effective,config:cfg,burnIn,windowDays,key};
  }
  function evaluate(request){
    const n=normalize(request);
    return Object.assign({},n.evaluated,{birthParams:n.birth.slice(),enabled:n.enabled,multipliers:n.multipliers,effectiveMultipliers:n.effective,baselineKey:n.key});
  }
  // Autonomous frozen-date integration. This is an equal-protocol counterfactual
  // shape experiment, not the historically accumulated state at the selected date.
  function integration(parameters,burnIn,windowDays,options){
    options=options||{};
    const h=options.maxStep===undefined?MAX_STEP:finite(options.maxStep,'maxStep');
    const sample=options.sampleStep===undefined?SAMPLE_STEP:finite(options.sampleStep,'sampleStep');
    if(!(h>0&&h<=MAX_STEP&&sample>=h))throw Error('Invalid integration sampling');
    const burnSteps=Math.round(burnIn/h), sampleEvery=Math.round(sample/h), count=Math.round(windowDays/sample)+1;
    if(Math.abs(burnSteps*h-burnIn)>1e-9||Math.abs(sampleEvery*h-sample)>1e-10||Math.abs((count-1)*sample-windowDays)>1e-9)throw Error('Integral step counts required');
    const totalSteps=burnSteps+(count-1)*sampleEvery;
    const p=parameters.slice();if(p.length!==8||p.some(x=>!Number.isFinite(x)))throw Error('Eight finite parameters required');
    const points=new Float64Array(count*3);
    let x=INITIAL[0],y=INITIAL[1],z=INITIAL[2],i=0,out=0,maxAbs=.1,minRadius=.1,axisZeroSteps=0,phaseMax=0;
    function save(){points[out++]=x;points[out++]=y;points[out++]=z;}
    if(burnSteps===0)save();
    function chunk(steps){
      const limit=Math.min(totalSteps,i+steps),a=p[0],b=p[1],tau=p[2],delta=p[3],epsilon=p[4],zeta=p[5],k=p[6],eta=p[7];
      for(;i<limit;){
        let u=x*x+y*y,omega=delta+zeta*z+eta*x,g=z-b;
        const ax=g*x-omega*y+k*y*z,ay=omega*x+g*y+k*x*z,az=tau+a*z-z*z*z/3-u*(1+epsilon*z)-2*k*x*y;
        if(u>1e-20)phaseMax=Math.max(phaseMax,Math.abs(omega+k*z*(x*x-y*y)/u));
        let qx=x+h*ax/2,qy=y+h*ay/2,qz=z+h*az/2;
        u=qx*qx+qy*qy;omega=delta+zeta*qz+eta*qx;g=qz-b;
        const bx=g*qx-omega*qy+k*qy*qz,by=omega*qx+g*qy+k*qx*qz,bz=tau+a*qz-qz*qz*qz/3-u*(1+epsilon*qz)-2*k*qx*qy;
        qx=x+h*bx/2;qy=y+h*by/2;qz=z+h*bz/2;
        u=qx*qx+qy*qy;omega=delta+zeta*qz+eta*qx;g=qz-b;
        const cx=g*qx-omega*qy+k*qy*qz,cy=omega*qx+g*qy+k*qx*qz,cz=tau+a*qz-qz*qz*qz/3-u*(1+epsilon*qz)-2*k*qx*qy;
        qx=x+h*cx;qy=y+h*cy;qz=z+h*cz;
        u=qx*qx+qy*qy;omega=delta+zeta*qz+eta*qx;g=qz-b;
        const dx=g*qx-omega*qy+k*qy*qz,dy=omega*qx+g*qy+k*qx*qz,dz=tau+a*qz-qz*qz*qz/3-u*(1+epsilon*qz)-2*k*qx*qy;
        x+=h*(ax+2*bx+2*cx+dx)/6;y+=h*(ay+2*by+2*cy+dy)/6;z+=h*(az+2*bz+2*cz+dz)/6;i++;
        if(!Number.isFinite(x)||!Number.isFinite(y)||!Number.isFinite(z))throw Error('Numerical trajectory became non-finite; no clipping or replacement was applied');
        maxAbs=Math.max(maxAbs,Math.abs(x),Math.abs(y),Math.abs(z));minRadius=Math.min(minRadius,Math.hypot(x,y));
        if(x===0&&y===0)axisZeroSteps++;
        if(i>=burnSteps&&(i-burnSteps)%sampleEvery===0)save();
      }
      return i/totalSteps;
    }
    function result(){
      if(i!==totalSteps||out!==points.length)throw Error('Incomplete numerical integration');
      let radial2=0,mx=0,my=0,mz=0;
      const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
      for(let j=0;j<points.length;j+=3){const px=points[j],py=points[j+1],pz=points[j+2];radial2+=px*px+py*py;mx+=px;my+=py;mz+=pz;for(let k=0;k<3;k++){lo[k]=Math.min(lo[k],points[j+k]);hi[k]=Math.max(hi[k],points[j+k]);}}
      let variance=0;mx/=count;my/=count;mz/=count;
      for(let j=0;j<points.length;j+=3)variance+=(points[j]-mx)**2+(points[j+1]-my)**2+(points[j+2]-mz)**2;
      return {points,bounds:{min:lo,max:hi},diagnostics:{steps:totalSteps,maxAbs,minRadius,axisZeroSteps,radialRms:Math.sqrt(radial2/count),spreadRms:Math.sqrt(variance/count),maxAngularSpeed:phaseMax,maxPhasePerSample:phaseMax*sample,sampleCount:count,maxStep:h,sampleStep:sample,finite:true}};
    }
    return {chunk,result,totalSteps};
  }
  function integrateSync(parameters,burnIn,windowDays,options){const it=integration(parameters,burnIn,windowDays,options);it.chunk(it.totalSteps);return it.result();}
  function cached(n,c){
    if(!c)return null;
    if(c.key!==n.key||!c.points||c.points.length!==3*(Math.round(n.windowDays/SAMPLE_STEP)+1)||!c.diagnostics||!c.bounds)throw Error('Cached baseline does not match the exact integration protocol');
    return {points:new Float64Array(c.points),diagnostics:Object.assign({},c.diagnostics,{cacheHit:true}),bounds:{min:c.bounds.min.slice(),max:c.bounds.max.slice()}};
  }
  function combine(n,base,custom){
    const min=base.bounds.min.map((v,j)=>Math.min(v,custom.bounds.min[j])),max=base.bounds.max.map((v,j)=>Math.max(v,custom.bounds.max[j]));
    return {params:n.evaluated.params,parameters:n.evaluated.parameters,birthParams:n.birth,evaluation:n.evaluated,enabled:n.enabled,multipliers:n.multipliers,effectiveMultipliers:n.effective,
      baseline:base.points,custom:custom.points,baselineKey:n.key,baselineBounds:base.bounds,baselineDiagnostics:base.diagnostics,
      protocol:{type:'frozen-date-counterfactual',frozenCalendar:true,initial:INITIAL.slice(),burnIn:n.burnIn,windowDays:n.windowDays,maxStep:MAX_STEP,sampleStep:SAMPLE_STEP,sampleCount:base.points.length/3,continuedHistoricalState:false},
      bounds:{min,max},diagnostics:{baseline:base.diagnostics,custom:custom.diagnostics,allOff:n.effective.every(x=>x===0),inputBudgetOrder:n.config.weights.slice()}};
  }
  function sameParams(a,b){return a.every((v,i)=>Object.is(v,b[i]));}
  function computeSync(request,callbacks){
    callbacks=callbacks||{};const n=normalize(request),check=()=>{if(callbacks.shouldCancel&&callbacks.shouldCancel())throw Error('Cancelled');};
    check();let base=cached(n,callbacks.cachedBaseline);if(!base)base=integrateSync(n.birth,n.burnIn,n.windowDays);check();
    const custom=sameParams(n.birth,n.evaluated.params)?{points:base.points.slice(),diagnostics:Object.assign({},base.diagnostics),bounds:base.bounds}:integrateSync(n.evaluated.params,n.burnIn,n.windowDays);check();
    if(callbacks.onProgress)callbacks.onProgress(1);return combine(n,base,custom);
  }
  async function compute(request,callbacks){
    callbacks=callbacks||{};const n=normalize(request),check=()=>{if(callbacks.shouldCancel&&callbacks.shouldCancel())throw Error('Cancelled');};
    async function run(p,offset,scale){
      const it=integration(p,n.burnIn,n.windowDays);let progress=0;
      while(progress<1){check();progress=it.chunk(CHUNK);if(callbacks.onProgress)callbacks.onProgress(offset+scale*progress);await new Promise(resolve=>setTimeout(resolve,0));}
      check();return it.result();
    }
    check();let base=cached(n,callbacks.cachedBaseline);const wasCached=!!base;
    if(!base)base=await run(n.birth,0,.5);
    const custom=sameParams(n.birth,n.evaluated.params)?{points:base.points.slice(),diagnostics:Object.assign({},base.diagnostics),bounds:base.bounds}:await run(n.evaluated.params,wasCached?0:.5,wasCached?1:.5);
    check();if(callbacks.onProgress)callbacks.onProgress(1);return combine(n,base,custom);
  }
  return {evaluate,compute,computeSync,integrateSync,parameterOrder:ORDER.slice(),protocolDefaults:{initial:INITIAL.slice(),burnIn:600,windowDays:90,maxStep:MAX_STEP,sampleStep:SAMPLE_STEP}};
});

;
/* Finite-window 3D recurrence screening, not a chaos/uniqueness classifier.
   FFT autocorrelation + actual separated local minima on 0.1..45 model units.
   Fractional lag uses linear interpolation; quadratic error minimized analytically. */
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.FlowMorphology=factory();})(typeof globalThis!=='undefined'?globalThis:this,function(){
'use strict';
function fft(re,im,inverse){const n=re.length;for(let i=1,j=0;i<n;i++){let b=n>>1;for(;j&b;b>>=1)j^=b;j^=b;if(i<j){let t=re[i];re[i]=re[j];re[j]=t;t=im[i];im[i]=im[j];im[j]=t;}}
 for(let len=2;len<=n;len*=2){const ang=(inverse?2:-2)*Math.PI/len,wr0=Math.cos(ang),wi0=Math.sin(ang);for(let start=0;start<n;start+=len){let wr=1,wi=0;for(let j=0;j<len/2;j++){const a=start+j,b=a+len/2,tr=wr*re[b]-wi*im[b],ti=wr*im[b]+wi*re[b];re[b]=re[a]-tr;im[b]=im[a]-ti;re[a]+=tr;im[a]+=ti;const tmp=wr*wr0-wi*wi0;wi=wr*wi0+wi*wr0;wr=tmp;}}}
 if(inverse)for(let i=0;i<n;i++){re[i]/=n;im[i]/=n;}
}
function metrics(points,dt){dt=dt===undefined?.01:dt;if(!(dt>0)||points.length%3||points.length<9)throw Error('xyz array and positive sample interval required');const n=points.length/3,mean=[0,0,0],min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
 for(let i=0;i<points.length;i++){const x=points[i];if(!Number.isFinite(x))return {finite:false,class:'invalid_nonfinite'};const j=i%3;mean[j]+=x;if(x<min[j])min[j]=x;if(x>max[j])max[j]=x;}for(let j=0;j<3;j++)mean[j]/=n;
 const q=new Float64Array(points.length),cs=new Float64Array(n+1);let variance=0;for(let i=0;i<n;i++){let v=0;for(let j=0;j<3;j++){const x=points[3*i+j]-mean[j];q[3*i+j]=x;v+=x*x;}variance+=v;cs[i+1]=variance;}variance/=n;const rms=Math.sqrt(variance),base={finite:true,rms,span:max.map((x,j)=>x-min[j])};if(rms<1e-6)return Object.assign(base,{class:'near_fixed_point',recurrence:null});
 let size=1;while(size<2*n)size*=2;const ps=new Float64Array(size);for(let j=0;j<3;j++){const re=new Float64Array(size),im=new Float64Array(size);for(let i=0;i<n;i++)re[i]=q[3*i+j];fft(re,im,false);for(let i=0;i<size;i++)ps[i]+=re[i]*re[i]+im[i]*im[i];}const im=new Float64Array(size);fft(ps,im,true);
 const low=Math.max(2,Math.ceil(.1/dt)),high=Math.min(Math.floor(45/dt),Math.floor(n/2)),sq=new Float64Array(high+1);for(let k=0;k<=high;k++)sq[k]=Math.max(0,(cs[n]-cs[k]+cs[n-k]-2*ps[k])/(n-k)/variance);
 const peaks=[];for(let k=1;k<high;k++){if(!(sq[k]<sq[k-1]&&sq[k]<=sq[k+1]))continue;let end=k;while(end+1<=high&&sq[end+1]===sq[k])end++;if(end===high||sq[end]>=sq[end+1]){k=end;continue;}const at=Math.floor((k+end)/2);let left=sq[at],right=sq[at];for(let i=k-1;i>=0;i--){if(sq[i]<sq[at])break;left=Math.max(left,sq[i]);}for(let i=end+1;i<=high;i++){if(sq[i]<sq[at])break;right=Math.max(right,sq[i]);}if(at>=low&&Math.min(left,right)-sq[at]>=.05)peaks.push(at);k=end;}
 const empty={normalized_rmse:null,period:null,block_errors:[],candidate_count:0,lag_range:[.1,high*dt]};if(!peaks.length)return Object.assign(base,{class:'not_flagged_simple',recurrence:empty});
 const chosen=[...new Set([...peaks.slice(0,6),...peaks.slice().sort((a,b)=>sq[a]-sq[b]).slice(0,12)])];
 function errorAt(k,f,blocks){let sum=0;const len=n-k-1,sums=[0,0,0],counts=[0,0,0],quot=Math.floor(len/3),rem=len%3,b1=quot+(rem>0),b2=b1+quot+(rem>1);for(let i=0;i<len;i++){let v=0;for(let j=0;j<3;j++){const a=q[3*(i+k)+j]-q[3*i+j],b=q[3*(i+k+1)+j]-q[3*(i+k)+j],d=a+f*b;v+=d*d;}sum+=v;if(blocks){const b=i<b1?0:i<b2?1:2;sums[b]+=v;counts[b]++;}}return blocks?sums.map((x,j)=>Math.sqrt(x/counts[j]/variance)):Math.sqrt(sum/len/variance);}
 function interval(k){let A=0,B=0,C=0;const len=n-k-1;for(let i=0;i<len;i++)for(let j=0;j<3;j++){const a=q[3*(i+k)+j]-q[3*i+j],b=q[3*(i+k+1)+j]-q[3*(i+k)+j];A+=a*a;B+=a*b;C+=b*b;}const f=Math.max(0,Math.min(1,C>0?-B/C:0)),err=Math.sqrt(Math.max(0,A+2*f*B+f*f*C)/len/variance);return {lag:k+f,err};}
 const refined=[];for(const k of chosen){const pair=[];for(const z of [k-1,k])if(z>=low&&z<high)pair.push(interval(z));if(pair.length)refined.push(pair.reduce((a,b)=>a.err<b.err?a:b));}let best=refined.reduce((a,b)=>a.err<b.err?a:b),eligible=refined.filter(r=>r.err<=Math.max(best.err*1.5,best.err+.001));best=eligible.reduce((a,b)=>a.lag<b.lag?a:b);const k=Math.floor(best.lag),f=best.lag-k,err=errorAt(k,f,false),blocks=errorAt(k,f,true);const recurrence={normalized_rmse:err,period:best.lag*dt,block_errors:blocks,candidate_count:peaks.length,lag_range:[.1,high*dt]};return Object.assign(base,{class:err<.025&&Math.max(...blocks)<.04?'near_periodic':'not_flagged_simple',recurrence});
}
return {metrics};
});

;
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.TaoDistance=factory();})(typeof globalThis!=='undefined'?globalThis:this,function(){'use strict';
const B=96,K=Array.from({length:9},(_,i)=>Math.exp(-.5*(i-4)**2));const ks=K.reduce((s,v)=>s+v,0);for(let i=0;i<K.length;i++)K[i]/=ks;
function reflect(i){while(i<0||i>=B)i=i<0?-i-1:2*B-i-1;return i;}
function descriptor(p,normalize){const n=p.length/3,m=[0,0,0];if(normalize)for(let i=0;i<p.length;i++)m[i%3]+=p[i]/n;let scale=1;if(normalize){let s=0;for(let i=0;i<p.length;i++)s+=(p[i]-m[i%3])**2;scale=Math.max(Math.sqrt(s/n),1e-12);}const extent=normalize?3:6,out=[],pairs=[[0,1],[0,2],[1,2]];let clipped=0;for(let i=0;i<n;i++)if([0,1,2].some(j=>Math.abs((p[3*i+j]-m[j])/scale)>extent))clipped++;
for(const[a,b]of pairs){const h=new Float64Array(B*B);for(let i=0;i<n;i++){const x=(p[3*i+a]-m[a])/scale,y=(p[3*i+b]-m[b])/scale;if(x < -extent||x>extent||y < -extent||y>extent)continue;const j=Math.min(B-1,Math.floor((x+extent)/(2*extent)*B)),k=Math.min(B-1,Math.floor((y+extent)/(2*extent)*B));h[j*B+k]++;}const tmp=new Float64Array(B*B),smooth=new Float64Array(B*B);for(let x=0;x<B;x++)for(let y=0;y<B;y++){let s=0;for(let d=-4;d<=4;d++)s+=K[d+4]*h[reflect(x+d)*B+y];tmp[x*B+y]=s;}let total=0;for(let x=0;x<B;x++)for(let y=0;y<B;y++){let s=0;for(let d=-4;d<=4;d++)s+=K[d+4]*tmp[x*B+reflect(y+d)];smooth[x*B+y]=s;total+=s;}for(let i=0;i<smooth.length;i++)smooth[i]/=Math.max(total,1);out.push(smooth);}return {hist:out,clippedFraction:clipped/n};}
function pair(a,b){let d=0;for(let j=0;j<3;j++){let sum=0;for(let i=0;i<a.hist[j].length;i++)sum+=(Math.sqrt(a.hist[j][i])-Math.sqrt(b.hist[j][i]))**2;d+=Math.sqrt(sum/2)/3;}return {hellinger:d,clipped_fraction:[a.clippedFraction,b.clippedFraction]};}
function distance(a,b){return {world:pair(descriptor(a,false),descriptor(b,false)),centered_rms_normalized:pair(descriptor(a,true),descriptor(b,true))};}
return {descriptor,distance};});

;
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory(require('./atlas-model.json'),require('./drive.js'),require('./examples.json'));else root.TaoMapper=factory(root.TAO_DATA.atlas,root.FlowDriveV09,root.TAO_DATA.examples);})(typeof globalThis!=='undefined'?globalThis:this,function(model,Drive,examples){
'use strict';
const STEMS='甲乙丙丁戊己庚辛壬癸',BRANCHES='子丑寅卯辰巳午未申酉戌亥',ELEMENTS=['木','火','土','金','水'],DISPLAY=['金','木','水','火','土'],BRANCH_ELEMENT=[4,2,0,0,2,1,1,2,3,3,2,4],HIDDEN=['癸','己癸辛','甲丙戊','乙','戊乙癸','丙庚戊','丁己','己丁乙','庚壬戊','辛','戊辛丁','壬甲'],ORDER=Drive.parameter_order;
function compile(pillars,supplied){
 if(!Array.isArray(pillars)||pillars.length!==4)throw Error('需要按年月日时排列的四柱');const ss=[],bb=[],features=[],visible=Object.fromEntries(DISPLAY.map(e=>[e,0])),hidden=Object.fromEntries(DISPLAY.map(e=>[e,0]));
 for(const pair of pillars){if(typeof pair!=='string'||pair.length!==2)throw Error('干支格式错误');const s=STEMS.indexOf(pair[0]),b=BRANCHES.indexOf(pair[1]);if(s<0||b<0||s%2!==b%2)throw Error('不是合法六十甲子');ss.push(s);bb.push(b);const hh=[...HIDDEN[b]].map(h=>STEMS.indexOf(h));for(let j=0;j<2;j++){const trig=j?Math.sin:Math.cos,sv=trig(2*Math.PI*s/10),bv=trig(2*Math.PI*b/12),hv=hh.reduce((a,h)=>a+trig(2*Math.PI*h/10),0)/hh.length;features.push((.5*sv+.375*bv+.125*hv+1)/2);}visible[ELEMENTS[Math.floor(s/2)]]++;visible[ELEMENTS[BRANCH_ELEMENT[b]]]++;hidden[ELEMENTS[Math.floor(s/2)]]++;for(const h of hh)hidden[ELEMENTS[Math.floor(h/2)]]+=1/hh.length;}
 if(ss[1] !== (2*(ss[0]%5)+2+(bb[1]-2+12)%12)%10)throw Error('年月干规则不一致');if(ss[3] !== (2*(ss[2]%5)+bb[3])%10)throw Error('日时干规则不一致');
 if(supplied){if(!Array.isArray(supplied)||supplied.length!==8||supplied.some((v,i)=>!Number.isFinite(v)||Math.abs(v-features[i])>1e-13))throw Error('冻结特征与四柱不一致');features.splice(0,8,...supplied);}
 const v=features.map(f=>2*f-1),structure=[...v,...DISPLAY.map(e=>1.5*(visible[e]/8-.2)),...DISPLAY.map(e=>1.5*(hidden[e]/8-.2)),.35*(v[4]-v[2]),.35*(v[5]-v[3]),.35*(v[6]-v[0]),.35*(v[7]-v[1])];for(let i=0;i<3;i++)structure.push(.35*(v[2*i]*v[2*i+2]+v[2*i+1]*v[2*i+3]),.35*(v[2*i]*v[2*i+3]-v[2*i+1]*v[2*i+2]));return {pillars:pillars.slice(),features,structuralFeatures:structure,visibleWuxing:visible,hiddenWuxing:hidden,chartKey:pillars.join('')};
}
function admissible(values){const[a,b,t,d,,z,k]=values;if(values.some(x=>!Number.isFinite(x))||!(a>0&&t>0&&d>0&&values[4]>0&&values[7]>0))return false;const q=3*t/(2*Math.pow(a,1.5)),r=b/(.8*Drive.positiveAxisRoot(a,t));return r>0&&r<1&&k>Drive.negativeAxisCritical(a,b,d,z,q);}
function map(pillars,options){options=options||{};const c=compile(pillars,options.features),dist=model.structural_prototypes.map((p,i)=>({i,d:Math.sqrt(p.reduce((s,v,j)=>s+(v-c.structuralFeatures[j])**2,0))})).sort((a,b)=>a.d-b.d||a.i-b.i);function mapped(o){const a=model.anchors_by_prototype[o.i],offset=a.halfwidth.map((h,j)=>h*model.global_factor*(2*c.features[j]-1));return {anchor:a,values:a.values.map((v,j)=>v+offset[j]),offset,order:o};}
 const first=mapped(dist[0]);let selected=first;if(options.domainFallback!==false&&!admissible(first.values)){selected=dist.map(mapped).find(x=>admissible(x.values));if(!selected)throw Error('此四柱目前没有满足模型参数域的映射区域；不是出生信息无效');}
 // Frozen examples preserve historical floating point parameter bytes exactly.
 const known=options.preserveKnown===false?null:examples.cases.find(x=>x.pillars.join('')===c.chartKey);if(known&&selected.anchor.id===known.anchorId)selected.values=ORDER.map(k=>known.parameters[k]);
 return {...c,parameters:Object.fromEntries(ORDER.map((k,j)=>[k,selected.values[j]])),values:selected.values,anchorId:selected.anchor.id,prototypeIndex:selected.order.i,originalAnchorId:first.anchor.id,originalPrototypeIndex:first.order.i,domainFallback:selected.order.i!==first.order.i,domainValid:admissible(selected.values),nearestDistance:selected.order.d,regionMargin:dist[1].d-dist[0].d,localOffset:selected.offset,knownCaseId:known?.id||null,parameterSource:known?'frozen-eight-example-floats':'v03-atlas-map',mappingVersion:selected.order.i!==first.order.i?'v0.10-nearest-admissible-domain-adapter':'v0.3-birth-map'};
}
return {compile,map,admissible,parameterOrder:ORDER.slice(),elementOrder:DISPLAY.slice()};
});

;
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory(require('../vendor/lunar-1.7.7.js'),require('./mapper.js'),require('./drive.js'),require('./experiment.js'),require('./morphology.js'),require('./distance.js'),{examples:require('./examples.json'),drive:require('./drive-config.json'),protocol:require('./calibration-protocol.json')});else root.TaoModel=factory(root,root.TaoMapper,root.FlowDriveV09,root.FlowExperiment,root.FlowMorphology,root.TaoDistance,root.TAO_DATA);})(typeof globalThis!=='undefined'?globalThis:this,function(L,Mapper,Drive,Experiment,Morph,Distance,Data){
'use strict';
const OFFSET=28800000,START=Date.UTC(1901,0,1)-OFFSET,ORDER=Drive.parameter_order,STEMS='甲乙丙丁戊己庚辛壬癸',BRANCHES='子丑寅卯辰巳午未申酉戌亥',LABELS=['大运','流年','流月','流日','流时'],PROTOCOL=Data.protocol.id;
const clone=x=>JSON.parse(JSON.stringify(x)),iso=t=>new Date(t+OFFSET).toISOString().slice(0,19),epoch=s=>Date.parse(s.toYmdHms().replace(' ','T')+'+08:00');
function solarAt(t){const d=new Date(t+OFFSET);return L.Solar.fromYmdHms(d.getUTCFullYear(),d.getUTCMonth()+1,d.getUTCDate(),d.getUTCHours(),d.getUTCMinutes(),d.getUTCSeconds());}
function parseBirth(value){if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(value))throw Error('请输入公历 YYYY-MM-DDTHH:mm:ss 生辰');const full=value.length===16?value+':00':value,t=Date.parse(full+'+08:00');if(!Number.isFinite(t)||iso(t)!==full)throw Error('日期或时分秒无效');if(t<START-86400000||t>Date.now())throw Error('生辰范围为1901-01-01至当前时间（UTC+08）');return t;}
function pillarsAt(t){
 const terms=solarAt(t).getLunar().getEightChar();
 terms.setSect(1);
 const offset=GuiguiOrbitClock.offsetAt(t);
 const civil=offset===OFFSET ? terms : solarAt(t+offset-OFFSET).getLunar().getEightChar();
 civil.setSect(1);
 return [terms.getYear(),terms.getMonth(),civil.getDay(),civil.getTime()];
}
function addYears(t,years){const d=new Date(t+OFFSET),y=d.getUTCFullYear()+years,m=d.getUTCMonth(),last=new Date(Date.UTC(y,m+1,0)).getUTCDate();return Date.UTC(y,m,Math.min(d.getUTCDate(),last),d.getUTCHours(),d.getUTCMinutes(),d.getUTCSeconds())-OFFSET;}
function pillarIndex(p){for(let i=0;i<60;i++)if(STEMS[i%10]+BRANCHES[i%12]===p)return i;throw Error('无效干支');}
function chart(input){if(!input||!['male','female'].includes(input.gender))throw Error('请选择传统排运规则 male 或 female');const birthMs=parseBirth(input.birth),s=solarAt(birthMs),l=s.getLunar(),e=l.getEightChar();e.setSect(1);const pillars=input.pillars||[e.getYear(),e.getMonth(),e.getDay(),e.getTime()],mapped=Mapper.map(pillars),yun=e.getYun(input.gender==='male'?1:0,2),directionSign=yun.isForward()?1:-1,jie=directionSign===1?l.getNextJie():l.getPrevJie(),firstStartMs=epoch(yun.getStartSolar());
 const dayun={firstStartMs,firstStart:iso(firstStartMs),direction:directionSign===1?'forward':'reverse',directionSign,monthJiaziIndex:pillarIndex(pillars[1]),startAge:{years:yun.getStartYear(),months:yun.getStartMonth(),days:yun.getStartDay(),hours:yun.getStartHour()},boundaryJie:{name:jie.getName(),ms:epoch(jie.getSolar())}};
 const c={...mapped,key:Drive.birthKey(pillars,mapped.parameters),birth:iso(birthMs),birthMs,gender:input.gender,input:{birth:iso(birthMs),gender:input.gender,pillars},dayMaster:pillars[2][0],dayMasterElement:['木','火','土','金','水'][Math.floor(STEMS.indexOf(pillars[2][0])/2)],dayun,timezone:'UTC+08:00',calendarVersion:'lunar-javascript 1.7.7 / EightChar sect1 / getYun sect2'};c.profile=profileFor(c);return c;
}
function dayunAt(c,t){const d=c.dayun,shared={firstStartMs:d.firstStartMs,direction:d.direction,startAge:d.startAge};if(t<d.firstStartMs)return {...shared,pillar:null,active:false,step:0,status:t<c.birthMs?'before_birth':'before_start',startMs:c.birthMs,endMs:d.firstStartMs};let step=Math.max(1,Math.floor((new Date(t+OFFSET).getUTCFullYear()-new Date(d.firstStartMs+OFFSET).getUTCFullYear())/10)+1);while(t<addYears(d.firstStartMs,10*(step-1)))step--;while(t>=addYears(d.firstStartMs,10*step))step++;const n=(d.monthJiaziIndex+d.directionSign*step+6000)%60;return {...shared,pillar:STEMS[n%10]+BRANCHES[n%12],active:true,step,status:'active',startMs:addYears(d.firstStartMs,10*(step-1)),endMs:addYears(d.firstStartMs,10*step)};}
function temporal(c,t){if(!Number.isSafeInteger(t)||t<c.birthMs||t>Date.now())throw Error('流盘日期须位于出生至现在');const flowPillars=pillarsAt(t),dayun=dayunAt(c,t),pillars=[dayun.pillar,...flowPillars];return {epochMs:t,dateTime:iso(t),flowPillars,dayun,pillars,layers:pillars.map((pillar,j)=>({id:['dayun','year','month','day','hour'][j],label:LABELS[j],pillar,active:j!==0||dayun.active,weight:Data.drive.weights[j]}))};}
function profileFor(c,provided){const known=Data.drive.birth_profiles[c.key];if(provided&&provided.status==='uncalibrated_preview'&&provided.key===c.key&&provided.protocol===PROTOCOL&&provided.id==='v08')return profileFor(c);if(provided){if(provided.key!==c.key||provided.protocol!==PROTOCOL||!Data.protocol.candidates.some(x=>x.id===provided.id)||provided.status==='uncalibrated_preview')throw Error('校准结果与此生辰或协议不匹配');return clone({...provided,candidate:Data.protocol.candidates.find(x=>x.id===provided.id)});}if(known)return {...clone(known),key:c.key,protocol:PROTOCOL,status:known.fallback?'calibrated_fallback_v08':'calibrated',source:'frozen-eight-example-profile'};return {id:'v08',label:'v0.8 未校准预览',candidate:{id:'v08',gain:.15},key:c.key,protocol:PROTOCOL,status:'uncalibrated_preview',fallback:true,eligibleCount:null,source:'explicit-uncalibrated-preview'};}
function requestFor(c,t,options){const flow=temporal(c,t),profile=profileFor(c,options.profile),config={...Data.examples.legacyDrive,...profile.candidate};delete config.mapping_mode;delete config.birth_profiles;return {request:{birthPillars:c.pillars,birthParameters:c.parameters,dayunPillar:flow.dayun.pillar,flowPillars:flow.flowPillars,driveConfig:config,enabled:options.enabled||[true,true,true,true,true],multipliers:options.multipliers||[1,1,1,1,1],windowDays:options.windowDays===undefined?90:options.windowDays,burnIn:600},flow,profile};}
function evaluate(options){const c=chart(options.chart.input),x=requestFor(c,options.epochMs,options);return {...Experiment.evaluate(x.request),profile:x.profile,temporal:x.flow,chart:c};}
let baselineCache=null;
async function compute(options,callbacks){callbacks=callbacks||{};const c=chart(options.chart.input),x=requestFor(c,options.epochMs,options),progress=f=>callbacks.onProgress?.({fraction:f,phase:'轨迹积分'}),result=await Experiment.compute(x.request,{shouldCancel:callbacks.shouldCancel,onProgress:p=>progress(.65*p),cachedBaseline:baselineCache?.key===Experiment.evaluate(x.request).baselineKey?baselineCache:null});baselineCache={key:result.baselineKey,points:result.baseline.slice(),diagnostics:result.baselineDiagnostics,bounds:result.baselineBounds};const offReq={...x.request,enabled:x.request.enabled.map((v,j)=>j===0?false:v)},off=result.effectiveMultipliers[0]===0?{custom:result.custom.slice(),parameters:result.parameters,diagnostics:result.diagnostics}:await Experiment.compute(offReq,{shouldCancel:callbacks.shouldCancel,cachedBaseline:baselineCache,onProgress:p=>progress(.65+.35*p)});if(callbacks.shouldCancel?.())throw Error('Cancelled');const morphology={birth:Morph.metrics(result.baseline,.01),flow:Morph.metrics(result.custom,.01),noDayun:Morph.metrics(off.custom,.01)};progress(1);return {...result,noDayun:off.custom,noDayunParameters:off.parameters,profile:x.profile,temporal:x.flow,chart:c,morphology,projection:clone(Data.examples.projection),version:'TAONIQ v0.10 engineering adapter / v0.9 calibrated driver',calendarDate:iso(options.epochMs)};}
async function calibrate(c,callbacks){callbacks=callbacks||{};c=chart(c.input);let completed=0;const summaries=[],total=Data.protocol.candidates.length*84,check=()=>{if(callbacks.shouldCancel?.())throw Error('Cancelled');};
for(const candidate of Data.protocol.candidates){const stats={candidate:candidate.id,complete:true,count:0,points:0,simple:0,default_simple:0,world:0,shape:0,effects:[]};for(const probe of Data.protocol.canonicalProbes){let off=null;for(const[arm,enabled,multipliers]of Data.protocol.presets){check();const request={birthPillars:c.pillars,birthParameters:c.parameters,dayunPillar:probe.dayun,flowPillars:probe.flowPillars,enabled,multipliers,driveConfig:{...Data.examples.legacyDrive,...candidate}},ev=Experiment.evaluate(request),res=Experiment.integrateSync(ev.params,600,90),m=Morph.metrics(res.points,.01);stats.count++;if(m.class==='near_fixed_point')stats.points++;if(m.class!=='not_flagged_simple'){stats.simple++;if(arm==='default')stats.default_simple++;}if(arm==='noDayun')off=res.points;if(arm==='default'){const distance=Distance.distance(res.points,off);stats.effects.push(distance);stats.world+=distance.world.hellinger/12;stats.shape+=distance.centered_rms_normalized.hellinger/12;}completed++;callbacks.onProgress?.({fraction:completed/total,phase:'出生专属校准',completed,total,candidate:candidate.id,probe:probe.probe,arm});await new Promise(resolve=>setTimeout(resolve,0));}}
 summaries.push(stats);}
check();const baseline=summaries[0];for(const s of summaries){s.world_ratio=s.world/Math.max(baseline.world,1e-8);s.shape_ratio=s.shape/Math.max(baseline.shape,1e-8);s.effect_score=Math.sqrt(s.world_ratio*s.shape_ratio);s.eligible=s.points<=baseline.points&&s.simple<=baseline.simple&&s.default_simple<=baseline.default_simple&&s.world_ratio>=1.05&&s.shape_ratio>=1.05;}
const eligible=summaries.filter(s=>s.eligible),selected=eligible.reduce((a,b)=>!a||b.effect_score>a.effect_score?b:a,null)||baseline,profile={id:selected.candidate,label:selected.candidate==='v08'?'校准后保留 v0.8':'出生专属映射 '+selected.candidate,candidate:clone(Data.protocol.candidates.find(x=>x.id===selected.candidate)),key:c.key,protocol:PROTOCOL,status:eligible.length?'calibrated':'calibrated_fallback_v08',fallback:!eligible.length,eligibleCount:eligible.length,source:'local-756-condition-calibration',calibrationStats:{selected,baseline,canonicalProbes:12,probeNodes:7,protocol:PROTOCOL},domainFallback:c.domainFallback};return {profile,summaries,completed,total,chartKey:c.key,protocol:PROTOCOL};}
// This algorithm package omits the gallery of historical demo birthdays.
return {version:'0.10.0',chart,temporal,compute,calibrate,evaluate,profileFor,projection:clone(Data.examples.projection),parameterOrder:ORDER.slice(),layerLabels:LABELS.slice(),weights:Data.drive.weights.slice(),parseBirth,pillarsAt,addYears,dayunAt,iso,protocol:clone(Data.protocol),limits:{birthMin:'1901-01-01T00:00:00',timezone:'UTC+08:00',modelTimeIsNotCivilTime:true}};
});

;
/* v0.11 causal, non-autonomous continuation. The civil/model clock ratio is
 * fixed: playback speed controls scheduling only, never the numerical path.
 * Canonical RK/sample nodes are anchored at session start. A partial endpoint
 * is integrated for display but never becomes a packet-dependent restart state.
 */
(function(root,factory){
  if(typeof module==='object'&&module.exports)module.exports=factory(require('./model.js'),require('./experiment.js'),require('../vendor/lunar-1.7.7.js'),require('./examples.json'));
  else root.TaoContinuous=factory(root.TaoModel,root.FlowExperiment,root,root.TAO_DATA.examples);
})(typeof globalThis!=='undefined'?globalThis:this,function(Model,Experiment,L,Examples){
  'use strict';
  const DAY=86400000,OFFSET=28800000,MS_PER_MODEL=DAY*7/8,SAMPLE_MS=756000,MAX_STEP=.0025,TAU=1,COUNT=9001;
  const ORDER=Model.parameterOrder.slice(),POSITIVE=[0,1,2,3,4,7];
  const clone=x=>JSON.parse(JSON.stringify(x));
  function finiteParams(p){if(!Array.isArray(p)||p.length!==8||p.some(x=>!Number.isFinite(x))||POSITIVE.some(i=>p[i]<=0))throw Error('Eight finite parameters with positive dissipative coefficients required');return p;}
  function solarAt(t){const d=new Date(t+OFFSET);return L.Solar.fromYmdHms(d.getUTCFullYear(),d.getUTCMonth()+1,d.getUTCDate(),d.getUTCHours(),d.getUTCMinutes(),d.getUTCSeconds());}
  function nextJie(t){const jie=solarAt(t).getLunar().getNextJie(false);if(!jie)throw Error('Next solar-term boundary unavailable');const ms=Date.parse(jie.getSolar().toYmdHms().replace(' ','T')+'+08:00');if(!(ms>t))throw Error('Solar-term boundary did not advance');return ms;}
  function nextHour(t){return GuiguiOrbitClock.nextBoundary(t);}
  function rhs(x,p){const [a,b,t,d,e,z,k,n]=p,[X,Y,Z]=x,u=X*X+Y*Y,w=d+z*Z+n*X,g=Z-b;return [g*X-w*Y+k*Y*Z,w*X+g*Y+k*X*Z,t+a*Z-Z*Z*Z/3-u*(1+e*Z)-2*k*X*Y];}
  function response(p,target,h){const f=Math.exp(-h/TAU);return p.map((v,j)=>target[j]+(v-target[j])*f);}
  function step(x,p,target,h){
    if(!(h>0&&h<=MAX_STEP+1e-12))throw Error('Continuous RK step outside supported range');
    const pm=response(p,target,h/2),pe=response(p,target,h),a=rhs(x,p),b=rhs(x.map((v,j)=>v+h*a[j]/2),pm),c=rhs(x.map((v,j)=>v+h*b[j]/2),pm),d=rhs(x.map((v,j)=>v+h*c[j]),pe);
    const state=x.map((v,j)=>v+h*(a[j]+2*b[j]+2*c[j]+d[j])/6);
    if(state.some(v=>!Number.isFinite(v)))throw Error('Continuous trajectory became non-finite; no replacement or clipping applied');
    finiteParams(pe);return {xyz:state,p:pe};
  }
  function create(options){
    if(!options||typeof options.sessionId!=='string'||!options.sessionId.length)throw Error('A nonempty stream sessionId is required');
    const chart=Model.chart(options.chart.input),epochMs=options.epochMs;
    if(!Number.isSafeInteger(epochMs)||epochMs<chart.birthMs||epochMs>Date.now())throw Error('Stream start must be between birth and now');
    const enabled=options.enabled===undefined?[true,true,true,true,true]:options.enabled.slice(),multipliers=options.multipliers===undefined?[1,1,1,1,1]:options.multipliers.slice();
    const profile=Model.profileFor(chart,options.profile),config={...Examples.legacyDrive,...profile.candidate};delete config.mapping_mode;delete config.birth_profiles;
    const maxStep=options.maxStep===undefined?MAX_STEP:options.maxStep,gridMs=maxStep*MS_PER_MODEL;
    if(![.0025,.00125,.000625].includes(maxStep)||!Number.isSafeInteger(gridMs))throw Error('Supported maxStep is .0025, .00125 or .000625');
    const seed=options.seedPoints;
    if(!seed||seed.length!==COUNT*3||Array.from(seed).some(x=>!Number.isFinite(x)))throw Error('A finite 9001-point seed trajectory is required');
    function targetAt(t){const temporal=Model.temporal(chart,t),ev=Experiment.evaluate({birthPillars:chart.pillars,birthParameters:chart.parameters,dayunPillar:temporal.dayun.pillar,flowPillars:temporal.flowPillars,driveConfig:config,enabled,multipliers});return {temporal,params:finiteParams(ev.params.slice())};}
    const initialTarget=targetAt(epochMs),given=options.seedParameters;
    const initialParams=given?finiteParams(Array.isArray(given)?given.slice():ORDER.map(k=>given[k])):initialTarget.params.slice();
    const start=epochMs,initialPoint=Array.from(seed.slice(-3)),sessionId=options.sessionId;
    let busy=false,state={epochMs,integratedMs:epochMs,xyz:initialPoint.slice(),p:initialParams.slice(),target:initialTarget.params,temporal:initialTarget.temporal,
      ring:new Float64Array(seed),cursor:0,samples:0,steps:0,boundaryCount:0,jieMs:nextJie(epochMs),lastBatch:{events:[],steps:0,newSamples:0}};
    function boundary(s){return Math.min(nextHour(s.integratedMs),s.jieMs,s.temporal.dayun.endMs);}
    function atBoundary(s,t,events){
      const types=[];if(t===nextHour(s.integratedMs-1))types.push('hour/day');if(t===s.jieMs){types.push('solar-term');s.jieMs=nextJie(t);}if(t===s.temporal.dayun.endMs)types.push('dayun');
      const target=targetAt(t);s.target=target.params;s.temporal=target.temporal;s.boundaryCount++;events.push({epochMs:t,types,pillars:target.temporal.pillars.slice()});
    }
    function ordered(s){const result=new Float64Array(COUNT*3),pivot=s.cursor*3;result.set(s.ring.subarray(pivot));result.set(s.ring.subarray(0,pivot),s.ring.length-pivot);return result;}
    function snapshot(){
      let xyz=state.xyz,p=state.p;const dt=(state.epochMs-state.integratedMs)/MS_PER_MODEL;
      if(dt>0){const partial=step(xyz,p,state.target,dt);xyz=partial.xyz;p=partial.p;}
      let points=ordered(state);const lastSampleMs=start+state.samples*SAMPLE_MS;
      if(state.epochMs>lastSampleMs){const withHead=new Float64Array(points.length+3);withHead.set(points);withHead.set(xyz,points.length);points=withHead;}
      const elapsed=(state.epochMs-start)/MS_PER_MODEL,remaining=Math.max(0,COUNT-state.samples),temporal=Model.temporal(chart,state.epochMs);
      const parameters=Object.fromEntries(ORDER.map((k,j)=>[k,p[j]])),targetParameters=Object.fromEntries(ORDER.map((k,j)=>[k,state.target[j]]));
      const protocol={type:'continuous-nonautonomous-continuation',version:'0.11',continuedHistoricalState:true,continuedFromBirth:false,sessionStartMs:start,
        seedType:options.seedProvenance||'frozen-date-window',seedWindowModelUnits:90,rollingWindowModelUnits:90,rollingWindowCivilDays:78.75,windowDays:90,initialSeedPoints:COUNT,seedPointsRemaining:remaining,
        maxStep,sampleStep:.01,modelUnitsPerCivilDay:8/7,civilMillisecondsPerModelUnit:MS_PER_MODEL,responseTimeModelUnits:TAU,
        parameterResponse:'dp/dmodelTime = (calendarTarget - p) / 1; exact exponential response at RK4 stages',
        calendarBoundaries:'every two-hour/day boundary, exact solar jie and personal dayun boundaries',
        playbackSpeedChangesNumericalPath:false,finiteWindowChaosClaim:false,staticCalibrationGuaranteesContinuousComplexity:false,
        positiveParametersPreserved:true,nonlinearAxisConstraintsDuringResponseGuaranteed:false,partialHeadIsActualIntegration:state.epochMs>lastSampleMs};
      return {sessionId,points,parameters,targetParameters,epochMs:state.epochMs,temporal,profile:clone(profile),protocol,modelElapsed:elapsed,seedPointsRemaining:remaining,
        checkpoint:{sessionId,sessionStartMs:start,epochMs:state.epochMs,stateXYZ:xyz.slice(),appliedParameters:p.slice(),targetParameters:state.target.slice(),
          canonicalEpochMs:state.integratedMs,canonicalStateXYZ:state.xyz.slice(),canonicalParameters:state.p.slice(),modelElapsed:elapsed,samplesAppended:state.samples,
          nextSampleMs:lastSampleMs+SAMPLE_MS,nextBoundaryMs:boundary(state),initialPoint:initialPoint.slice(),initialParameters:initialParams.slice(),
          birth:clone(chart.input),enabled:enabled.slice(),multipliers:multipliers.slice(),profile:clone(profile),protocol:clone(protocol)},
        diagnostics:{finite:true,integrationSteps:state.steps,boundaryCount:state.boundaryCount,lastBatch:clone(state.lastBatch),sampleCount:points.length/3,tailSampleCount:COUNT,appendedSamples:state.samples}};
    }
    async function advance(request,callbacks){
      callbacks=callbacks||{};if(busy)throw Error('One stream advance may be in flight');
      const duration=request?.civilDurationMs;
      if(!Number.isSafeInteger(duration)||duration<=0||duration>2*MS_PER_MODEL)throw Error('civilDurationMs must be a positive integer within two model units');
      const modelDuration=duration/MS_PER_MODEL;
      if(request.modelDuration!==undefined&&(!Number.isFinite(request.modelDuration)||Math.abs(request.modelDuration-modelDuration)>1e-10))throw Error('modelDuration must follow fixed 8/7 model units per civil day');
      const targetEpoch=state.epochMs+duration;if(targetEpoch>Date.now())throw Error('Continuous advance cannot pass the current time');
      const check=()=>{if(callbacks.shouldCancel?.())throw Error('Cancelled');};check();busy=true;
      const s={...state,xyz:state.xyz.slice(),p:state.p.slice(),target:state.target.slice(),ring:state.ring.slice(),temporal:clone(state.temporal)},events=[],beforeSteps=s.steps,beforeSamples=s.samples;
      try{
        let work=0;
        for(;;){
          check();const nextGrid=start+(Math.floor((s.integratedMs-start)/gridMs)+1)*gridMs,nextSample=start+(s.samples+1)*SAMPLE_MS,edge=boundary(s),end=Math.min(nextGrid,nextSample,edge);
          if(end>targetEpoch)break;
          const advanced=step(s.xyz,s.p,s.target,(end-s.integratedMs)/MS_PER_MODEL);s.xyz=advanced.xyz;s.p=advanced.p;s.integratedMs=end;s.steps++;
          if(end===nextSample){s.ring.set(s.xyz,s.cursor*3);s.cursor=(s.cursor+1)%COUNT;s.samples++;}
          if(end===edge)atBoundary(s,end,events);
          if(++work%256===0){callbacks.onProgress?.({fraction:Math.max(0,(end-state.epochMs)/duration),phase:'连续积分'});await new Promise(resolve=>setTimeout(resolve,0));}
        }
        check();s.epochMs=targetEpoch;s.lastBatch={events,steps:s.steps-beforeSteps,newSamples:s.samples-beforeSamples};
        if(targetEpoch>s.integratedMs)step(s.xyz,s.p,s.target,(targetEpoch-s.integratedMs)/MS_PER_MODEL);
        state=s;callbacks.onProgress?.({fraction:1,phase:'连续积分'});return snapshot();
      }finally{busy=false;}
    }
    return Object.freeze({sessionId,advance,snapshot});
  }
  return Object.freeze({create,modelUnitsPerCivilDay:8/7,civilMillisecondsPerModelUnit:MS_PER_MODEL,sampleCivilMilliseconds:SAMPLE_MS,maxStep:MAX_STEP,responseTimeModelUnits:TAU});
});

}).call(globalThis);
