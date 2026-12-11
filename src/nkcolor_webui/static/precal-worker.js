'use strict';

// The shared WebAssembly loader (native-math.js). A test may load it first.
if(typeof importScripts==='function'&&!globalThis.NkcolorNativeMath)importScripts('/static/native-math.js');
// The GPU first image is optional: without gpu-math.js the worker renders exactly only.
if(typeof importScripts==='function'&&!globalThis.NkcolorGpuMath){try{importScripts('/static/gpu-math.js')}catch{}}

const f32=Math.fround;
const FS16=65535;
const DENSITIES=[.316,.737,.886];
const frames=new Map();
const assetsByProfile=new Map();
const cml4ByProfile=new Map();
let gpuStatePromise=null;
const clamp=(value,low,high)=>Math.max(low,Math.min(high,value));

function roundEven(value){
  const floor=Math.floor(value),fraction=value-floor;
  if(fraction<.5)return floor;
  if(fraction>.5)return floor+1;
  return floor%2===0?floor:floor+1;
}

function curveSlopes(points){
  const count=points.length,slopes=new Float32Array(count);
  if(count===2){
    const slope=f32(f32(points[1][1]-points[0][1])/f32(points[1][0]-points[0][0]));
    slopes[0]=slope;slopes[1]=slope;return slopes;
  }
  const widths=new Float32Array(count-1),deltas=new Float32Array(count-1);
  for(let index=0;index<count-1;index++){
    widths[index]=f32(points[index+1][0]-points[index][0]);
    deltas[index]=f32(f32(points[index+1][1]-points[index][1])/widths[index]);
  }
  for(let index=1;index<count-1;index++)if(f32(deltas[index-1]*deltas[index])>0){
    const left=2*widths[index]+widths[index-1];
    const right=widths[index]+2*widths[index-1];
    slopes[index]=f32((left+right)/(left/deltas[index-1]+right/deltas[index]));
  }
  const endpoint=(h0,h1,d0,d1)=>{
    const first=(2*h0+h1)*d0;
    const second=f32(h0*d1),denominator=f32(h0+h1);
    let value=(first-second)/denominator;
    if(Math.sign(value)!==Math.sign(d0))return 0;
    if(Math.sign(d0)!==Math.sign(d1)&&Math.abs(value)>Math.abs(3*d0))value=3*d0;
    return f32(value);
  };
  slopes[0]=endpoint(widths[0],widths[1],deltas[0],deltas[1]);
  slopes[count-1]=endpoint(widths[count-2],widths[count-3],deltas[count-2],deltas[count-3]);
  return slopes;
}

function curveValue(value,points,slopes){
  if(value<=points[0][0])return f32(points[0][1]);
  const last=points[points.length-1];
  if(value>=last[0])return f32(last[1]);
  let segment=0;
  while(segment+1<points.length&&value>=points[segment+1][0])segment++;
  segment=Math.min(segment,points.length-2);
  const x0=f32(points[segment][0]),width=f32(points[segment+1][0]-x0);
  const t=f32(f32(value-x0)/width),t2=f32(t*t),t3=f32(t2*t);
  const first=f32(f32(f32(f32(f32(2*t3)-f32(3*t2))+1)*points[segment][1]));
  const second=f32(f32(f32(f32(f32(t3-f32(2*t2))+t)*width)*slopes[segment]));
  const third=f32(f32(f32(f32(-2*t3)+f32(3*t2))*points[segment+1][1]));
  const fourth=f32(f32(f32(t3-t2)*width)*slopes[segment+1]);
  const firstPair=f32(first+second),firstThree=f32(firstPair+third);
  return f32(firstThree+fourth);
}

function curveIsIdentity(points){return points.length>=2&&points[0][0]===0&&points[0][1]===0&&points[points.length-1][0]===1&&points[points.length-1][1]===1&&points.every(point=>Math.abs(point[0]-point[1])<1e-12)}
function isIdentity(curves,matrix){
  const points=['red','green','blue'].map(name=>curves[name]);
  return points.every(curveIsIdentity)&&matrix.every((row,y)=>row.every((value,x)=>value===(x===y?1:0)));
}

function correctCodes(source,settings,reference,span,bits,output=null,precision64=false){
  if(isIdentity(settings.curves,settings.matrix))return source;
  const points=['red','green','blue'].map(name=>settings.curves[name].map(point=>[f32(point[0]),f32(point[1])]));
  const slopes=points.map(curveSlopes),identity=points.map(curveIsIdentity);
  const bounds=settings.densityBounds;
  const low=bounds?bounds.map(pair=>f32(pair[0])):[0,0,0];
  const width=bounds?bounds.map(pair=>f32(pair[1]-pair[0])):span.map(f32);
  const maximum=(1<<bits)-1,floor=f32(1/maximum),target=output||new Uint16Array(source.length),relative=precision64?[0,0,0]:new Float32Array(3);
  for(let offset=0;offset<source.length;offset+=3){
    for(let channel=0;channel<3;channel++){
      const linear=f32(source[offset+channel]/maximum);
      const density=f32(-Math.log10(Math.max(floor,Math.min(1,linear))));
      const centered=precision64?density-reference[channel]:f32(density-f32(reference[channel]));
      const normalized=precision64?(centered-low[channel])/width[channel]:f32(f32(centered-low[channel])/width[channel]);
      const curved=identity[channel]?normalized:curveValue(f32(normalized),points[channel],slopes[channel]);
      relative[channel]=precision64
        ?(bounds?low[channel]+curved*width[channel]:curved*width[channel])
        :(bounds?f32(low[channel]+f32(curved*width[channel])):f32(curved*width[channel]));
    }
    for(let channel=0;channel<3;channel++){
      const row=settings.matrix[channel];
      const mixed=precision64
        ?f32(row[0])*relative[0]+f32(row[1])*relative[1]+f32(row[2])*relative[2]
        :f32(f32(f32(row[0])*relative[0])+f32(f32(row[1])*relative[1])+f32(f32(row[2])*relative[2]));
      const corrected=precision64
        ?Math.pow(10,-(mixed+reference[channel]))
        :f32(Math.pow(f32(10),f32(-f32(mixed+f32(reference[channel])))));
      const scaled=precision64?clamp(corrected,0,1)*maximum:f32(clamp(corrected,0,1)*maximum);
      target[offset+channel]=clamp(roundEven(scaled),0,maximum);
    }
  }
  return target;
}

function normalizedRectangle(context,value){
  if(!value)return context.analysisRect;
  const [left,top,right,bottom]=value,width=context.width,height=context.height;
  const column0=Math.min(width-1,Math.max(0,Math.floor(left*width)));
  const row0=Math.min(height-1,Math.max(0,Math.floor(top*height)));
  const column1=Math.min(width-1,Math.max(column0,Math.ceil(right*width)-1));
  const row1=Math.min(height-1,Math.max(row0,Math.ceil(bottom*height)-1));
  return[row0,column0,row1,column1];
}

function histogramRange(histogram,threshold){
  let cumulative=0,low=threshold===0?0:65536,high=0;
  for(let code=0;code<65536;code++){
    const count=histogram[code];cumulative+=count;
    if(low===65536&&cumulative>=threshold)low=code;
    if(count!==0)high=code;
  }
  return[Math.min(low,65535),high];
}

function analyzePrescan(pixels,context,rect){
  const [row0,column0,row1,column1]=rect,width=context.width;
  const total=(row1-row0+1)*(column1-column0+1),threshold=Math.trunc(total*.0042);
  const low=new Float64Array(3),high=new Float64Array(3),balancedLow=new Float64Array(3),balancedHigh=new Float64Array(3);
  for(let channel=0;channel<3;channel++){
    const histogram=new Uint16Array(65536);
    for(let row=row0;row<=row1;row++)for(let column=column0;column<=column1;column++){
      const code=pixels[(row*width+column)*3+channel];histogram[code]=(histogram[code]+1)&65535;
    }
    [low[channel],high[channel]]=histogramRange(histogram,threshold);
  }
  const balance=[Math.pow(10,DENSITIES[1]-DENSITIES[0]),Math.pow(10,DENSITIES[2]-DENSITIES[0]),Math.pow(10,DENSITIES[2]-DENSITIES[1])];
  const pairs=[[0,1],[0,2],[1,2]],ratioLow=context.variant===1?.125:1/3,ratioHigh=context.variant===1?8:3;
  for(let channel=0;channel<3;channel++){
    const histogram=new Uint16Array(65536),pair=pairs[channel];let rejected=0,accepted=0;
    for(let row=row0;row<=row1;row++)for(let column=column0;column<=column1;column++){
      const offset=(row*width+column)*3;
      const values=[pixels[offset]*context.analyzerExposure[0],pixels[offset+1]*context.analyzerExposure[1],pixels[offset+2]*context.analyzerExposure[2]];
      const valid=[values[0]/(balance[0]*values[1]),values[0]/(balance[1]*values[2]),values[1]/(balance[2]*values[2])].map(ratio=>ratio>ratioLow&&ratio<ratioHigh);
      const good=context.variant===1?valid[pair[0]]&&valid[pair[1]]:valid[pair[0]]||valid[pair[1]];
      if(!good)rejected++;
      if(good||rejected>.9*total){const code=pixels[offset+channel];histogram[code]=(histogram[code]+1)&65535;accepted++}
    }
    const selectedPopulation=context.variant===1?total:accepted;
    [balancedLow[channel],balancedHigh[channel]]=histogramRange(histogram,Math.trunc(selectedPopulation*.0042));
  }
  return{low,high,balancedLow,balancedHigh};
}

function interpolate(x,y,query){
  let index=0;while(index<32&&x[index]<=query)index++;
  if(index===0)return y[0];if(index>=32)return y[31];
  const x0=x[index-1],x1=x[index],y0=y[index-1],y1=y[index];
  return x1===x0?y0:y0+(query-x0)*(y1-y0)/(x1-x0);
}

function balanceOffsets(low,high,lowY,highY){
  const greenSpan=low[1]-high[1],redPair=Math.pow(10,-Math.abs(high[0]-high[1])),bluePair=Math.pow(10,-Math.abs(high[2]-high[1]));
  const redShape=Math.pow(3,-Math.abs((low[0]-high[0])-greenSpan)),blueShape=Math.pow(3,-Math.abs(greenSpan-(low[2]-high[2])));
  const weight=Math.min(1,Math.pow(10,Math.min(...low)-.8));
  const redMix=((1-redPair)+redShape*redPair)*weight,blueMix=((1-bluePair)+blueShape*bluePair)*weight;
  return[(lowY[0]-lowY[1])*redMix+(highY[0]-highY[1])*(1-redMix)*redPair,(lowY[1]-lowY[2])*blueMix+(highY[1]-highY[2])*(1-blueMix)*bluePair];
}

function deriveParameters(assets,context,ranges){
  const base=context.startupExposures,meter=context.meterExposures,scale=base.map((value,index)=>value/meter[index]);
  const lowCode=Array.from(ranges.low,(value,index)=>Math.max(value*scale[index],1));
  const highCode=Array.from(ranges.high,(value,index)=>Math.max(value*scale[index],1));
  const balancedLowCode=Array.from(ranges.balancedLow,(value,index)=>value*scale[index]);
  const balancedHighCode=Array.from(ranges.balancedHigh,(value,index)=>value*scale[index]);
  if(balancedLowCode.some(value=>value<=0)||balancedHighCode.some(value=>value<=0))throw new Error('Balanced meter ranges must be positive.');
  const codeDensity=value=>Math.log10(FS16/value);
  const balancedLowDensity=balancedLowCode.map(codeDensity),balancedHighDensity=balancedHighCode.map(codeDensity);
  const densities=DENSITIES.map((value,index)=>Math.min(value,balancedHighDensity[index]));
  const controlMaster=Array.from(assets.master),controlX=[0,1,2].map(channel=>{const shift=densities[channel]-assets.templates[channel*32];return Array.from(assets.templates.slice(channel*32,channel*32+32),value=>value+shift)});
  const balancedLowY=controlX.map((x,c)=>interpolate(x,controlMaster,balancedLowDensity[c]));
  const balancedHighY=controlX.map((x,c)=>interpolate(x,controlMaster,balancedHighDensity[c]));
  const anchorY=controlX.map((x,c)=>interpolate(x,controlMaster,densities[c]+.15));
  const [redShift,blueShift]=balanceOffsets(balancedLowY.map((v,c)=>v-anchorY[c]),balancedHighY.map((v,c)=>v-anchorY[c]),balancedLowY,balancedHighY);
  const controlY=[controlMaster.map(value=>value-redShift),controlMaster.slice(),controlMaster.map(value=>value+blueShift)];
  const lowDensity=lowCode.map(codeDensity),highDensity=highCode.map(codeDensity);
  const baseY=controlX.map((x,c)=>interpolate(x,controlY[c],densities[c]+.15));
  const lowDifference=controlX.map((x,c)=>interpolate(x,controlY[c],lowDensity[c])-baseY[c]);
  const highDifference=controlX.map((x,c)=>interpolate(x,controlY[c],highDensity[c])-baseY[c]);
  const lowerSpan=Math.min(...highDifference),upperSpan=Math.max(...lowDifference);
  let top=Math.max(...controlX.map((x,c)=>interpolate(x,controlY[c],Math.min(lowDensity[c],x[31]))));
  const channelEnd=controlX.map((x,c)=>interpolate(x,controlY[c],Math.max(highDensity[c],x[0])));
  let bottom=Math.min(...channelEnd);
  const mixSource=context.variant===1?highDifference:channelEnd;
  const channelMix=mixSource.map(value=>Math.min(1,Math.pow(10,-4*(value+.23))));
  const factor=Math.min(...channelMix),originalWidth=top-bottom;
  if(originalWidth<.6){const previousTop=top;bottom-=(1-factor)*(.6-originalWidth);top=bottom+.6;top=Math.max(top,previousTop+.05)}else top+=.05;
  const width=top-bottom,basePower=context.variant===1?.4:10,offset=context.variant===1?.23:.4;
  const candidate=Math.min(1.9,1.9*Math.pow(basePower,lowerSpan+offset));
  const contrast=width<1.9?Math.max(candidate,width):1.9;
  if(upperSpan<1.2)top+=(1.2-upperSpan)*(width/contrast);
  if(context.variant===1)for(let c=0;c<3;c++)highDensity[c]=interpolate(controlY[c],controlX[c],bottom);
  const densityAtTop=controlX.map((x,c)=>interpolate(controlY[c],x,top));
  const finalExposures=context.variant===1
    ?base.map((value,c)=>Math.trunc(value*Math.pow(10,highDensity[c])))
    :base.map((value,c)=>Math.trunc(Math.pow(10,Math.log10(FS16/(ranges.balancedHigh[c]*value/meter[c])))*value));
  return{controlX,controlY,top,bottom,contrast,channelEnd,channelMix,densityAtTop,highDensity,finalExposures,balanceDebug:{balancedLowDensity,balancedHighDensity,balancedLowY,balancedHighY,anchorY,redShift,blueShift}};
}

function buildRenderedTables(assets,context,parameters){
  const nativeMax=(1<<context.nativeBits)-1,tableLength=nativeMax+1,output=new Uint16Array(3*tableLength);
  for(let channel=0;channel<3;channel++){
    const end=parameters.channelEnd[channel],mix=parameters.channelMix[channel];
    const slope=clamp((parameters.top-((1-mix)*parameters.bottom+end*mix))/parameters.contrast,.01,4);
    const first=Math.min(65536,Math.trunc(FS16*Math.pow(10,-Math.abs(parameters.densityAtTop[channel]-parameters.highDensity[channel])))+1);
    for(let code=0;code<tableLength;code++){
      const sourceCode=code<<(16-context.nativeBits);let preoutput=FS16;
      if(sourceCode>=first){
        const density=Math.log10(FS16/sourceCode)+parameters.highDensity[channel];
        const curve=interpolate(parameters.controlX[channel],parameters.controlY[channel],density);
        preoutput=clamp(Math.trunc(FS16*Math.pow(10,(parameters.top-curve)*(-1/slope))),0,FS16);
      }
      const tableCode=assets.fixed[preoutput]>>(16-context.nativeBits);
      const device16=clamp(roundEven(f32(f32(tableCode)*f32(FS16/nativeMax))),0,FS16);
      output[channel*tableLength+code]=assets.gamma[device16];
    }
  }
  return output;
}

function buildModel(frame,settings){
  const cacheKey=JSON.stringify([settings.curves,settings.matrix,settings.densityBounds,settings.analysisRect]);
  if(frame.model?.key===cacheKey)return frame.model.value;
  const assets=assetsByProfile.get(frame.context.profile);
  if(!assets)throw new Error(`Client Nikon assets are not loaded for ${frame.context.profile}.`);
  const native=nativeModule(),rect=normalizedRectangle(frame.context,settings.analysisRect);
  const corrected=native?correctCodesNative(native,frame.context.pixels,settings,frame.context.reference,frame.context.span,16):correctCodes(frame.context.pixels,settings,frame.context.reference,frame.context.span,16);
  const ranges=native?analyzePrescanNative(native,corrected,frame.context,rect):analyzePrescan(corrected,frame.context,rect);
  const parameters=deriveParameters(assets,frame.context,ranges);
  const renderedTables=native?buildRenderedTablesNative(native,assets,frame.context,parameters):buildRenderedTables(assets,frame.context,parameters);
  const selectedExposures=parameters.finalExposures.map(f32);
  const finalReference=frame.context.reference.map((value,index)=>frame.context.exposureBits===64
    ?value-Math.log10(selectedExposures[index]/frame.context.meterExposures[index])
    :f32(f32(value)-f32(Math.log10(f32(selectedExposures[index]/frame.context.meterExposures[index])))));
  const value={renderedTables,selectedExposures,finalReference,parameters,ranges};
  frame.model={key:cacheKey,value};return value;
}

function cml4Node(table,x,y,z,channel){return table[((x*32+y)*32+z)*4+channel]>>1}
function cml4Lerp(a,b,fraction){return a+((b-a)*fraction>>15)}

function trilinearCml4(table,red,green,blue,target){
  const packedRed=red*0x1f001f+0x10000,packedGreen=green*0x1f001f+0x10000,packedBlue=blue*0x1f001f+0x10000;
  const x=Math.floor(packedRed/0x100000000),y=Math.floor(packedGreen/0x100000000),z=Math.floor(packedBlue/0x100000000);
  const fx=Math.floor((packedRed%0x100000000)/0x20000),fy=Math.floor((packedGreen%0x100000000)/0x20000),fz=Math.floor((packedBlue%0x100000000)/0x20000);
  const x1=Math.min(x+1,31),y1=Math.min(y+1,31),z1=Math.min(z+1,31);
  for(let channel=0;channel<3;channel++){
    const z0=cml4Lerp(
      cml4Lerp(cml4Node(table,x,y,z,channel),cml4Node(table,x1,y,z,channel),fx),
      cml4Lerp(cml4Node(table,x,y1,z,channel),cml4Node(table,x1,y1,z,channel),fx),fy,
    );
    const z1v=cml4Lerp(
      cml4Lerp(cml4Node(table,x,y,z1,channel),cml4Node(table,x1,y,z1,channel),fx),
      cml4Lerp(cml4Node(table,x,y1,z1,channel),cml4Node(table,x1,y1,z1,channel),fx),fy,
    );
    target[channel]=(cml4Lerp(z0,z1v,fz)<<1)&65535;
  }
}

function cml4Rescale(code){
  const product=(code-8192)*65535*87384;
  return Math.floor(product/0x100000000)+Math.floor((product%0x100000000)/0x80000000);
}

function cml4Hue(a,b,atan){
  if(a===0&&b>0)return 16384;
  if(a<0&&b===0)return 32768;
  if(a===0&&b<0)return 49152;
  if(a===0&&b===0)return 0;
  const aa=Math.abs(a),bb=Math.abs(b),high=Math.max(aa,bb),low=Math.min(aa,bb);
  const angle=atan[Math.floor((low*8192)/high)],aMajor=aa>=bb;
  let value=0;
  if(a>0&&b>0)value=aMajor?angle:16384-angle;
  else if(a<0&&b>0)value=aMajor?32768-angle:16384+angle;
  else if(a<0&&b<0)value=aMajor?32768+angle:49152-angle;
  else if(a>0&&b<0)value=aMajor?65536-angle:49152+angle;
  return value&65535;
}

function roundedHypot(a,b){
  const squared=a*a+b*b;let root=Math.floor(Math.sqrt(squared));
  if(root*root>squared)root--;
  if((root+1)*(root+1)<=squared)root++;
  return(root+(squared-root*root>root?1:0))&65535;
}

function truncQ15(product){return product<0?-Math.floor(-product/32768):Math.floor(product/32768)}

function renderCml4(codes,tables,tableLength,cml4,pixelCount){
  const rgba=new Uint8ClampedArray(pixelCount*4),working=new Uint16Array(3);
  const s1Input=cml4.s1Input,s1Output=cml4.s1Output,s2Input=cml4.s2Input,s2Output=cml4.s2Output;
  for(let pixel=0;pixel<pixelCount;pixel++){
    const input=pixel*3,output=pixel*4;
    let red=tables[codes[input]],green=tables[tableLength+codes[input+1]],blue=tables[2*tableLength+codes[input+2]];
    red=s1Input[red];green=s1Input[65536+green];blue=s1Input[131072+blue];
    trilinearCml4(cml4.s1Clut,red,green,blue,working);
    const a=cml4Rescale(working[1])-32768,b=cml4Rescale(working[2])-32768;
    red=s1Output[working[0]];
    green=s1Output[65536+roundedHypot(a,b)];
    blue=s1Output[131072+cml4Hue(a,b,cml4.atan)];
    red=s2Input[red];green=s2Input[65536+green];
    const hue=blue,used=Math.min(green,cml4.reciprocal[hue]);
    const labA=32768+truncQ15(cml4.sincos[hue*2+1]*used);
    const labB=32768+truncQ15(cml4.sincos[hue*2]*used);
    trilinearCml4(cml4.s2Clut,red,labA&65535,labB&65535,working);
    red=s2Output[working[0]];green=s2Output[65536+working[1]];blue=s2Output[131072+working[2]];
    rgba[output]=Math.floor((red+128)/257);
    rgba[output+1]=Math.floor((green+128)/257);
    rgba[output+2]=Math.floor((blue+128)/257);
    rgba[output+3]=255;
  }
  return rgba;
}

function wasmPointers(base,lengths){
  const pointers=[];let offset=base;
  for(const length of lengths){pointers.push(offset);offset+=length}
  return pointers;
}

async function prepareCml4Wasm(cml4,wasmBuffer){
  if(!wasmBuffer||typeof WebAssembly!=='object')return null;
  const instance=(await WebAssembly.instantiate(wasmBuffer,mathImports())).instance;
  const api=instance.exports;
  if(!api.memory||typeof api.allocate!=='function'||typeof api.release!=='function'||typeof api.render_cml4_rgba!=='function')throw new Error('The browser CML4 module has an invalid interface.');
  const length=cml4.buffer.byteLength,pointer=api.allocate(length);
  new Uint8Array(api.memory.buffer,pointer,length).set(new Uint8Array(cml4.buffer));
  return{api,pointer,length,pointers:wasmPointers(pointer,cml4.lengths)};
}

function renderCml4Wasm(codes,tables,tableLength,cml4,pixelCount){
  const wasm=cml4.wasm,codesBytes=codes.byteLength,tableBytes=tables.byteLength,rgbaBytes=pixelCount*4,total=codesBytes+tableBytes+rgbaBytes;
  const pointer=wasm.api.allocate(total),tablePointer=pointer+codesBytes,outputPointer=tablePointer+tableBytes;
  try{
    new Uint16Array(wasm.api.memory.buffer,pointer,codes.length).set(codes);
    new Uint16Array(wasm.api.memory.buffer,tablePointer,tables.length).set(tables);
    const status=wasm.api.render_cml4_rgba(pointer,tablePointer,tableLength,outputPointer,pixelCount,...wasm.pointers);
    if(status!==0)throw new Error('The browser CML4 module rejected its input.');
    return new Uint8ClampedArray(wasm.api.memory.buffer,outputPointer,rgbaBytes).slice();
  }finally{wasm.api.release(pointer,total)}
}

function equalBytes(first,second){
  if(first.byteLength!==second.byteLength)return false;
  for(let index=0;index<first.byteLength;index++)if(first[index]!==second[index])return false;
  return true;
}

function firstByteDifference(first,second){
  const length=Math.min(first.byteLength,second.byteLength);
  for(let index=0;index<length;index++)if(first[index]!==second[index])return{index,javascript:first[index],wasm:second[index]};
  return first.byteLength===second.byteLength?null:{index:length,javascript:null,wasm:null};
}

function benchmarkCml4(cml4,nativeBits){
  if(!cml4.wasm)return{implementation:'javascript',exact:false,jsMs:0,wasmMs:null};
  const pixelCount=32768,tableLength=1<<nativeBits,codes=new Uint16Array(pixelCount*3),tables=new Uint16Array(tableLength*3);
  for(let index=0;index<codes.length;index++)codes[index]=(index*4051+97)&(tableLength-1);
  for(let channel=0;channel<3;channel++)for(let code=0;code<tableLength;code++)tables[channel*tableLength+code]=roundEven(code*FS16/(tableLength-1));
  renderCml4(codes,tables,tableLength,cml4,pixelCount);renderCml4Wasm(codes,tables,tableLength,cml4,pixelCount);
  let started=performance.now(),javascript;
  for(let repeat=0;repeat<2;repeat++)javascript=renderCml4(codes,tables,tableLength,cml4,pixelCount);
  const jsMs=performance.now()-started;
  started=performance.now();let wasm;
  for(let repeat=0;repeat<2;repeat++)wasm=renderCml4Wasm(codes,tables,tableLength,cml4,pixelCount);
  const wasmMs=performance.now()-started,exact=equalBytes(javascript,wasm);
  return{implementation:exact&&wasmMs<jsMs?'wasm':'javascript',exact,jsMs,wasmMs,mismatch:exact?null:firstByteDifference(javascript,wasm)};
}

// The corrected scan codes of the last render. They depend on the source and
// the Nikon model only (the model is cached per pre-calibration setting), so a
// CMS toggle reuses them and runs only the table and CML4 step. Nothing writes
// to a code array after it is made.
let lastCorrectedCodes=null;

// A source larger than this renders in strips of rows (the Full detail
// preview of a whole scan): every step is per pixel, so the strips give the
// same bytes as one pass, and the module's memory stays the size of a strip.
const STRIP_PIXELS=1<<22;
function isLargeSource(source){return source.width*source.height>2*STRIP_PIXELS}

function renderPixelsStrips(source,model,settings,context,light=null){
  const native=nativeModule();
  if(!native)throw new Error('A full-size browser render needs the browser math module.');
  const width=source.width,height=source.height,rows=Math.max(1,Math.floor(STRIP_PIXELS/width));
  const rgba=new Uint8ClampedArray(width*height*4);
  const wantScale=Boolean(model.unclippedHighlight&&model.extended);
  const highlightScale=wantScale?new Float32Array(width*height):null;
  for(let row=0;row<height;row+=rows){
    const stop=Math.min(height,row+rows);
    let strip={...source,pixels:source.pixels.subarray(row*width*3,stop*width*3),height:stop-row,light:null,gpuBuffer:null};
    if(light)strip=lightStrip(native,strip,light);
    const out=renderPixels(strip,model,settings,context,false,true);
    if(wantScale){
      rgba.set(out.rgba,row*width*4);
      highlightScale.set(out.highlightScale,row*width);
    }else{
      rgba.set(out,row*width*4);
    }
  }
  return wantScale?{rgba,highlightScale}:rgba;
}

function renderPixels(source,model,settings,context,returnCodes=false,strip=false){
  if(!strip&&isLargeSource(source))return renderPixelsStrips(source,model,settings,context);
  const nativeMax=(1<<source.nativeBits)-1,tableLength=nativeMax+1,sourceScale=f32(nativeMax/FS16);
  let codes;
  if(strip&&nativeModule())codes=sourceCodesNative(nativeModule(),source,model,settings,context);
  else if(lastCorrectedCodes?.source===source&&lastCorrectedCodes.model===model&&lastCorrectedCodes.context===context)codes=lastCorrectedCodes.codes;
  else if(nativeModule()){
    codes=sourceCodesNative(nativeModule(),source,model,settings,context);
    lastCorrectedCodes={source,model,context,codes};
  }else{
    const ratios=model.selectedExposures.map((value,index)=>f32(value/source.capturedExposures[index]));
    const sourceCodes=new Uint16Array(source.pixels.length);
    for(let offset=0;offset<source.pixels.length;offset+=3)for(let channel=0;channel<3;channel++){
      const value=f32(f32(f32(source.pixels[offset+channel])*sourceScale)*ratios[channel]);
      sourceCodes[offset+channel]=clamp(Math.floor(value),0,nativeMax);
    }
    codes=correctCodes(sourceCodes,settings,model.finalReference,context.span,source.nativeBits,sourceCodes,context.exposureBits===64);
    lastCorrectedCodes={source,model,context,codes};
  }
  const tables=model.renderedTables,pixelCount=source.width*source.height,cml4=settings.cms?cml4ByProfile.get(context.profile):null;
  if(settings.cms&&!cml4)throw new Error(`Client CML4 assets are not loaded for ${context.profile}.`);
  const gray=settings.gray===true&&!cml4;
  if(model.extended){
    if(model.unclippedHighlight){
      const result=highlightUnclippedRgba(nativeModule(),codes,model,pixelCount,cml4,gray);
      return returnCodes?{...result,codes}:result;
    }
    const rgba=highlightRgba(nativeModule(),codes,model,pixelCount,cml4,gray);
    return returnCodes?{rgba,codes}:rgba;
  }
  if(!cml4&&nativeModule()){const rgba=(gray?tableGrayRgbaNative:tableRgbaNative)(nativeModule(),codes,tables,tableLength,pixelCount);return returnCodes?{rgba,codes}:rgba}
  if(gray){const rgba=tableGrayRgba(codes,tables,tableLength,pixelCount);return returnCodes?{rgba,codes}:rgba}
  const rgba=cml4?(cml4.implementation==='wasm'?renderCml4Wasm(codes,tables,tableLength,cml4,pixelCount):renderCml4(codes,tables,tableLength,cml4,pixelCount)):new Uint8ClampedArray(pixelCount*4);
  if(!cml4)for(let pixel=0;pixel<pixelCount;pixel++){
    const input=pixel*3,output=pixel*4;
    rgba[output]=Math.floor((tables[codes[input]]+128)/257);
    rgba[output+1]=Math.floor((tables[tableLength+codes[input+1]]+128)/257);
    rgba[output+2]=Math.floor((tables[2*tableLength+codes[input+2]]+128)/257);
    rgba[output+3]=255;
  }
  return returnCodes?{rgba,codes}:rgba;
}

// Nikon Scan's Grayscale mix of a black and white negative: (2 R + 5 G + B)
// >> 3 on the 16-bit table values (nkcolor gray_from_rgb;
// StdFilters2.dll:0x1001ae91), then 8 bits. The server runs it where a
// colour negative runs Nikon CMS (apply_cms_stage).
function grayLevel(red,green,blue){return Math.floor((((2*red+5*green+blue)>>>3)+128)/257)}

function tableGrayRgba(codes,tables,tableLength,pixelCount){
  const rgba=new Uint8ClampedArray(pixelCount*4);
  for(let pixel=0;pixel<pixelCount;pixel++){
    const input=pixel*3,output=pixel*4;
    const level=grayLevel(tables[codes[input]],tables[tableLength+codes[input+1]],tables[2*tableLength+codes[input+2]]);
    rgba[output]=level;rgba[output+1]=level;rgba[output+2]=level;rgba[output+3]=255;
  }
  return rgba;
}

// The settings of one render: CMS only where the frame's pipeline has Nikon
// CMS, and the Grayscale mix for a black and white negative without it.
function renderSettings(data,context,extra={}){
  const cms=Boolean(data.cms)&&context.cmsSupported!==false;
  return{curves:data.curves,matrix:data.matrix,densityBounds:data.densityBounds,...extra,cms,gray:context.monochrome===true&&!cms};
}

// ---------------------------------------------------------- WebAssembly
// The pixel steps above, built from Rust (browser-native/src/precal.rs;
// user direction, 2026-11-03). The worker uses them only after checkNative
// finds the same bytes as the JavaScript on test inputs.

function mathImports(){return{math:{sin:Math.sin,cos:Math.cos,atan2:Math.atan2,hypot:Math.hypot,pow:Math.pow,cbrt:Math.cbrt,log10:Math.log10}}}

let nativeState=null,nativePromise=null;

function correctionParameters(settings,reference,span,bits,precision64,rolloff=null){
  const bounds=settings.densityBounds,spans=span||[0,0,0];
  const values=[bits,precision64?1:0,bounds?1:0,reference[0],reference[1],reference[2],spans[0],spans[1],spans[2]];
  for(let channel=0;channel<3;channel++)values.push(bounds?bounds[channel][0]:0,bounds?bounds[channel][1]:0);
  for(const row of settings.matrix)values.push(row[0],row[1],row[2]);
  for(const name of ['red','green','blue']){const points=settings.curves[name];values.push(points.length);for(const point of points)values.push(point[0],point[1])}
  // The server's packed shadow colour roll-off (browser-native precal.rs reads it)
  if(rolloff?.length){values.push(rolloff.length);for(const value of rolloff)values.push(value)}
  return Float64Array.from(values);
}

function correctCodesNative(native,source,settings,reference,span,bits,output=null,precision64=false){
  if(isIdentity(settings.curves,settings.matrix))return source;
  const parameters=correctionParameters(settings,reference,span,bits,precision64),pointer=native.put('codes',source);
  native.api.precal_correct_codes(pointer,source.length,native.put('correction',parameters),parameters.length);
  const target=output||new Uint16Array(source.length);target.set(native.view(Uint16Array,pointer,source.length));return target;
}

function analyzePrescanNative(native,pixels,context,rect){
  const pointer=native.put('meter',pixels,pixels),out=native.block('ranges',96).pointer,exposure=context.analyzerExposure;
  native.api.precal_analyze_prescan(pointer,context.width,context.height,rect[0],rect[1],rect[2],rect[3],context.variant===1?1:0,exposure[0],exposure[1],exposure[2],out);
  const values=native.view(Float64Array,out,12).slice();
  return{low:values.slice(0,3),high:values.slice(3,6),balancedLow:values.slice(6,9),balancedHigh:values.slice(9,12)};
}

function buildRenderedTablesNative(native,assets,context,parameters){
  if(assets.fixed.length<65536||assets.gamma.length<65536)return buildRenderedTables(assets,context,parameters);
  const values=[context.nativeBits,parameters.top,parameters.bottom,parameters.contrast];
  for(let channel=0;channel<3;channel++)values.push(parameters.channelEnd[channel],parameters.channelMix[channel],parameters.densityAtTop[channel],parameters.highDensity[channel]);
  for(const rows of [parameters.controlX,parameters.controlY])for(let channel=0;channel<3;channel++)for(let index=0;index<32;index++)values.push(rows[channel][index]);
  const parameterValues=Float64Array.from(values),length=3<<context.nativeBits;
  const fixed=native.put('fixed',assets.fixed,assets.fixed),gamma=native.put('gamma',assets.gamma,assets.gamma),out=native.block('rendered tables',length*2).pointer;
  native.api.precal_rendered_tables(native.put('table parameters',parameterValues),parameterValues.length,fixed,gamma,out);
  return native.view(Uint16Array,out,length).slice();
}

function tableRgbaNative(native,codes,tables,tableLength,pixelCount){
  const codesPointer=native.put('table codes',codes,codes),tablesPointer=native.put('tables',tables,tables),out=native.block('rgba',pixelCount*4).pointer;
  native.api.precal_table_rgba(codesPointer,pixelCount,tablesPointer,tableLength,out);
  return new Uint8ClampedArray(native.view(Uint8Array,out,pixelCount*4));
}

function tableGrayRgbaNative(native,codes,tables,tableLength,pixelCount){
  const codesPointer=native.put('table codes',codes,codes),tablesPointer=native.put('tables',tables,tables),out=native.block('rgba',pixelCount*4).pointer;
  native.api.precal_table_gray_rgba(codesPointer,pixelCount,tablesPointer,tableLength,out);
  return new Uint8ClampedArray(native.view(Uint8Array,out,pixelCount*4));
}

function sourceCodesNative(native,source,model,settings,context){
  const nativeMax=(1<<source.nativeBits)-1,sourceScale=f32(nativeMax/FS16),ratios=model.selectedExposures.map((value,index)=>f32(value/source.capturedExposures[index]));
  const length=source.pixels.length,pointer=native.put('source pixels',source.pixels,source.pixels),codes=native.block('source codes',length*2).pointer;
  native.api.precal_source_codes(pointer,length,sourceScale,ratios[0],ratios[1],ratios[2],nativeMax,codes);
  // A server model brings the span and exposure precision of the frame's
  // converted state (film process correction) and the shadow roll-off.
  const rolloff=model.rolloff||null,span=model.span||context.span,exposureBits=model.exposureBits||context.exposureBits;
  if(rolloff||!isIdentity(settings.curves,settings.matrix)){
    const parameters=correctionParameters(settings,model.finalReference,span,source.nativeBits,exposureBits===64,rolloff);
    native.api.precal_correct_codes(codes,length,native.put('correction',parameters),parameters.length);
  }
  return native.view(Uint16Array,codes,length).slice();
}

// The film process correction of one strip of a large source, not kept.
function lightStrip(native,source,light){
  const length=source.pixels.length,out=native.block('light codes',length*2).pointer;
  native.api.precal_light_codes(native.put('light pixels',source.pixels,source.pixels),length,native.put('light tables',light.tables,light.tables),out);
  return{...source,pixels:native.view(Uint16Array,out,length).slice(),light:null,gpuBuffer:null};
}

// The film process correction on the raw scan (light_conversion.apply_lut on
// the server), once per source and set of tables.
function lightSource(native,source,light){
  if(!light)return source;
  if(source.light?.key===light.key)return source.light.source;
  const length=source.pixels.length,out=native.block('light codes',length*2).pointer;
  native.api.precal_light_codes(native.put('light pixels',source.pixels,source.pixels),length,native.put('light tables',light.tables,light.tables),out);
  const converted={...source,pixels:native.view(Uint16Array,out,length).slice(),light:null,gpuBuffer:null};
  source.light={key:light.key,source:converted};
  return converted;
}

let identityTables=null;
// Unclipped highlight recovery: chroma-preserving output_lut(u/m) + per-pixel
// display-space scale (>= 1.0) so Edit runs ONE final ratio-preserving shoulder
// after output curves, balance, Whites, and grading.
function highlightUnclippedRgba(native,codes,model,pixelCount,cml4,gray=false){
  const entries=model.extended.length/3,out=native.block('highlight codes',codes.length*2).pointer;
  const scalePtr=native.block('highlight scale',pixelCount*4).pointer;
  if(!model.outputLut||model.outputLut.length!==65536)throw new Error('The highlight recovery output table is missing.');
  native.api.precal_highlight_unclipped_codes(
    native.put('highlight input',codes),codes.length,
    native.put('highlight rendered',model.renderedTables,model.renderedTables),
    native.put('extended tables',model.extended,model.extended),
    entries,
    native.put('highlight output lut',model.outputLut,model.outputLut),
    out,scalePtr,
  );
  const inGamut=native.view(Uint16Array,out,codes.length).slice();
  const highlightScale=native.view(Float32Array,scalePtr,pixelCount).slice();
  if(!identityTables){identityTables=new Uint16Array(3*65536);for(let channel=0;channel<3;channel++)for(let code=0;code<65536;code++)identityTables[channel*65536+code]=code}
  const rgba=cml4
    ?(cml4.implementation==='wasm'?renderCml4Wasm(inGamut,identityTables,65536,cml4,pixelCount):renderCml4(inGamut,identityTables,65536,cml4,pixelCount))
    :(gray?tableGrayRgbaNative:tableRgbaNative)(native,inGamut,identityTables,65536,pixelCount);
  return{rgba,highlightScale};
}

// Standalone highlight recovery: chroma-preserving output_lut(u/m)*scale + one
// conservative ratio-preserving peak-adaptive smooth C1 shoulder (k_min=0.80).
function highlightRgba(native,codes,model,pixelCount,cml4,gray=false){
  const entries=model.extended.length/3,out=native.block('highlight codes',codes.length*2).pointer;
  if(!model.outputLut||model.outputLut.length!==65536)throw new Error('The highlight recovery output table is missing.');
  native.api.precal_highlight_codes(
    native.put('highlight input',codes),codes.length,
    native.put('highlight rendered',model.renderedTables,model.renderedTables),
    native.put('extended tables',model.extended,model.extended),
    entries,model.headroom,
    native.put('highlight output lut',model.outputLut,model.outputLut),
    out,
  );
  const recovered=native.view(Uint16Array,out,codes.length).slice();
  if(!identityTables){identityTables=new Uint16Array(3*65536);for(let channel=0;channel<3;channel++)for(let code=0;code<65536;code++)identityTables[channel*65536+code]=code}
  if(cml4)return cml4.implementation==='wasm'?renderCml4Wasm(recovered,identityTables,65536,cml4,pixelCount):renderCml4(recovered,identityTables,65536,cml4,pixelCount);
  return (gray?tableGrayRgbaNative:tableRgbaNative)(native,recovered,identityTables,65536,pixelCount);
}

// Test inputs for checkNative: a fixed pseudo-random sequence.
function checkRandom(seed){let state=seed>>>0;return()=>{state=(Math.imul(state,1664525)+1013904223)>>>0;return state/4294967296}}

function checkSettings(random,bounded,identityChannel){
  const curve=count=>{const points=[[0,random()*.05]];for(let index=1;index<count-1;index++)points.push([index/(count-1)+(random()-.5)*.1,random()]);points.push([1,.95+random()*.05]);return points};
  return{
    curves:{red:curve(3),green:identityChannel?[[0,0],[1,1]]:curve(4),blue:curve(5)},
    matrix:[[1+random()*.1,random()*.1-.05,random()*.06-.03],[random()*.04-.02,1,random()*.04-.02],[random()*.06-.03,random()*.1-.05,1+random()*.08]],
    densityBounds:bounded?[[-.15-random()*.1,1.2+random()*.4],[-.2,1.25+random()*.3],[-.1,1.35]]:null,
  };
}

function firstDifference(name,expected,found){
  if(expected.length!==found.length)return`${name}: length`;
  for(let index=0;index<expected.length;index++)if(!Object.is(expected[index],found[index]))return`${name}: value ${index}`;
  return null;
}

// Null when every WebAssembly step gives the JavaScript result; else the
// first difference.
function checkNative(native){
  const random=checkRandom(29),pixels=4096,codes=new Uint16Array(pixels*3);
  for(let index=0;index<codes.length;index++)codes[index]=Math.floor(random()*65536);
  codes[0]=0;codes[1]=65535;codes[2]=1;
  for(const [bounded,bits,precision64] of [[true,16,false],[false,16,false],[true,14,true],[false,14,true],[true,14,false]]){
    const settings=checkSettings(random,bounded,bits===14),reference=[.1+random()*.2,.12+random()*.2,.2+random()*.2],span=[.9+random()*.6,1.3+random()*.2,1.2+random()*.4];
    const source=bits===16?codes:codes.map(value=>value>>2);
    const difference=firstDifference(`corrected codes ${bounded?'bounded':'span'} ${bits}-bit ${precision64?'float64':'float32'}`,correctCodes(source,settings,reference,span,bits,null,precision64),correctCodesNative(native,source,settings,reference,span,bits,null,precision64));
    if(difference)return difference;
  }
  for(const nativeBits of [14,16]){
    const source={pixels:codes,width:pixels,height:1,nativeBits,capturedExposures:[110000,210000,310000]},model={selectedExposures:[125000,198000,355000].map(f32),finalReference:[.12,.21,.29]};
    const settings=checkSettings(random,true,false),context={span:[1,1,1],exposureBits:32},nativeMax=(1<<nativeBits)-1,sourceScale=f32(nativeMax/FS16);
    const ratios=model.selectedExposures.map((value,index)=>f32(value/source.capturedExposures[index])),expected=new Uint16Array(codes.length);
    for(let offset=0;offset<codes.length;offset++)expected[offset]=clamp(Math.floor(f32(f32(f32(codes[offset])*sourceScale)*ratios[offset%3])),0,nativeMax);
    let difference=firstDifference(`source codes ${nativeBits}-bit`,correctCodes(expected,settings,model.finalReference,context.span,nativeBits,expected,false),sourceCodesNative(native,source,model,settings,context));
    if(difference)return difference;
    const tableLength=nativeMax+1,tables=new Uint16Array(tableLength*3);
    for(let index=0;index<tables.length;index++)tables[index]=Math.floor(random()*65536);
    const tableCodes=codes.map(value=>value&nativeMax),expectedRgba=new Uint8ClampedArray(pixels*4);
    for(let pixel=0;pixel<pixels;pixel++){for(let channel=0;channel<3;channel++)expectedRgba[pixel*4+channel]=Math.floor((tables[channel*tableLength+tableCodes[pixel*3+channel]]+128)/257);expectedRgba[pixel*4+3]=255}
    difference=firstDifference(`table pixels ${nativeBits}-bit`,expectedRgba,tableRgbaNative(native,tableCodes,tables,tableLength,pixels));
    if(difference)return difference;
    if(typeof native.api.precal_table_gray_rgba!=='function')return'Grayscale pixels: the module has no Grayscale step';
    difference=firstDifference(`Grayscale pixels ${nativeBits}-bit`,tableGrayRgba(tableCodes,tables,tableLength,pixels),tableGrayRgbaNative(native,tableCodes,tables,tableLength,pixels));
    if(difference)return difference;
    const fixed=new Uint16Array(65536),gamma=new Uint16Array(65536);
    for(let code=0;code<65536;code++){fixed[code]=Math.min(65535,Math.floor(Math.pow(code/65535,.8)*65535));gamma[code]=Math.floor(random()*65536)}
    const controlX=[0,1,2].map(channel=>Array.from({length:32},(_,index)=>-.4+channel*.05+index*.11+random()*.01));
    const controlY=[0,1,2].map(()=>Array.from({length:32},(_,index)=>3-index*.09-random()*.01));
    const parameters={controlX,controlY,top:2.1+random()*.2,bottom:.3+random()*.1,contrast:1.4+random()*.4,channelEnd:[.21,.18,.25],channelMix:[.8,.7,.9],densityAtTop:[.5,.45,.6],highDensity:[.12,.18,.25]};
    difference=firstDifference(`rendered tables ${nativeBits}-bit`,buildRenderedTables({fixed,gamma},{nativeBits},parameters),buildRenderedTablesNative(native,{fixed,gamma},{nativeBits},parameters));
    if(difference)return difference;
  }
  for(const variant of [0,1]){
    const width=96,height=64,meter=new Uint16Array(width*height*3);
    for(let index=0;index<meter.length;index++)meter[index]=index%7===0?Math.floor(random()*256):Math.floor(4000+random()*30000);
    const context={width,height,variant,analyzerExposure:[1+random(),1+random(),1+random()]};
    for(const rect of [[0,0,height-1,width-1],[5,7,50,80]]){
      const expected=analyzePrescan(meter,context,rect),found=analyzePrescanNative(native,meter,context,rect);
      for(const name of ['low','high','balancedLow','balancedHigh']){const difference=firstDifference(`meter ranges variant ${variant} ${name}`,expected[name],found[name]);if(difference)return difference}
    }
  }
  return null;
}

async function prepareNative(buffer){
  const loader=globalThis.NkcolorNativeMath;
  if(!loader)return{implementation:'javascript',error:'The WebAssembly loader is not loaded.'};
  const started=performance.now(),native=await loader.instantiate(buffer);
  if(!native)return{implementation:'javascript',error:'WebAssembly is unavailable.'};
  const mismatch=checkNative(native),checkMs=performance.now()-started;
  if(mismatch){native.release();return{implementation:'javascript',mismatch,checkMs}}
  return{implementation:'wasm',module:native,checkMs};
}

function settleNative(promise){
  nativePromise=promise.then(state=>{nativeState=state;return state},error=>{nativeState={implementation:'javascript',error:error&&error.message?error.message:String(error)};return nativeState});
  return nativePromise;
}

// The worker loads the module itself the first time a render needs it.
function nativeMath(){
  if(nativePromise)return nativePromise;
  const loader=globalThis.NkcolorNativeMath;
  if(!loader||typeof fetch!=='function')return settleNative(Promise.resolve({implementation:'javascript',error:'WebAssembly loading is unavailable here.'}));
  return settleNative(fetch(loader.WASM_URL).then(response=>{if(!response.ok)throw new Error(`The WebAssembly module did not load (${response.status}).`);return response.arrayBuffer()}).then(prepareNative));
}

function nativeModule(){return nativeState?.module||null}

function nativeStatus(){return{implementation:nativeState?.implementation||'javascript',mismatch:nativeState?.mismatch||null,error:nativeState?.error||null,checkMs:nativeState?.checkMs??null}}

// The fast GPU image of a render (gpu-math.js), sent before the exact one
// (user direction, 2026-11-03). Null when there is no GPU or it failed.
let precalGpuPromise=null;
function precalGpu(){
  if(!globalThis.NkcolorGpuMath)return Promise.resolve(null);
  if(!precalGpuPromise)precalGpuPromise=globalThis.NkcolorGpuMath.createPrecalRenderer().catch(()=>null);
  return precalGpuPromise;
}

async function postGpuPreview(job,source,model,settings,context){
  // The GPU renderer has no Grayscale mix; the exact image is the first one.
  if(settings.gray)return false;
  const gpu=await precalGpu();
  if(!gpu)return false;
  const cml4=settings.cms?cml4ByProfile.get(context.profile):null;
  if(settings.cms&&!cml4)return false;
  try{
    const rgba=await gpu.render({pixels:source.pixels,nativeBits:source.nativeBits,capturedExposures:source.capturedExposures,selectedExposures:model.selectedExposures,
      finalReference:model.finalReference,span:context.span,settings,tables:model.renderedTables,cml4,codesGiven:false,
      identity:isIdentity(settings.curves,settings.matrix),curveSlopes,curveIsIdentity});
    if(!rgba)return false;
    self.postMessage({job,progress:true,width:source.width,height:source.height,rgba:rgba.buffer},[rgba.buffer]);
    return true;
  }catch{precalGpuPromise=null;return false}
}

async function gpuState(){
  if(gpuStatePromise)return gpuStatePromise;
  gpuStatePromise=(async()=>{
    if(!self.navigator?.gpu)throw new Error('WebGPU is unavailable.');
    const adapter=await self.navigator.gpu.requestAdapter();
    if(!adapter)throw new Error('WebGPU has no adapter.');
    const device=await adapter.requestDevice();
    const shader=device.createShaderModule({code:
      'struct Params { pixelCount:u32, tableLength:u32, sourceScale:f32, unused:f32, ratios:vec4<f32> };'+
      '@group(0) @binding(0) var<storage,read> source:array<u32>;'+
      '@group(0) @binding(1) var<storage,read> tables:array<u32>;'+
      '@group(0) @binding(2) var<storage,read_write> output:array<u32>;'+
      '@group(0) @binding(3) var<uniform> params:Params;'+
      'fn word16(values:ptr<storage,array<u32>,read>,index:u32)->u32 {'+
        'let packed=(*values)[index>>1u];return select(packed>>16u,packed&65535u,(index&1u)==0u);'+
      '}'+
      '@compute @workgroup_size(256) fn main(@builtin(global_invocation_id) id:vec3<u32>){'+
        'let pixel=id.x;if(pixel>=params.pixelCount){return;}let base=pixel*3u;'+
        'let r=u32(clamp(floor(f32(word16(&source,base))*params.sourceScale*params.ratios.x),0.0,f32(params.tableLength-1u)));'+
        'let g=u32(clamp(floor(f32(word16(&source,base+1u))*params.sourceScale*params.ratios.y),0.0,f32(params.tableLength-1u)));'+
        'let b=u32(clamp(floor(f32(word16(&source,base+2u))*params.sourceScale*params.ratios.z),0.0,f32(params.tableLength-1u)));'+
        'let rv=(word16(&tables,r)+128u)/257u;let gv=(word16(&tables,params.tableLength+g)+128u)/257u;'+
        'let bv=(word16(&tables,2u*params.tableLength+b)+128u)/257u;output[pixel]=rv|(gv<<8u)|(bv<<16u)|(255u<<24u);'+
      '}'
    });
    const pipeline=await device.createComputePipelineAsync({layout:'auto',compute:{module:shader,entryPoint:'main'}});
    return{device,pipeline};
  })();
  return gpuStatePromise;
}

function alignedU16(value){
  if(value.byteLength%4===0)return value;
  const padded=new Uint16Array(value.length+1);padded.set(value);return padded;
}

async function renderPixelsGpu(source,model){
  const {device,pipeline}=await gpuState(),pixels=source.width*source.height,tableLength=model.renderedTables.length/3;
  const sourceWords=alignedU16(source.pixels),tableWords=alignedU16(model.renderedTables);
  if(!source.gpuBuffer){
    source.gpuBuffer=device.createBuffer({size:sourceWords.byteLength,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
    device.queue.writeBuffer(source.gpuBuffer,0,sourceWords.buffer,sourceWords.byteOffset,sourceWords.byteLength);
  }
  const tableBuffer=device.createBuffer({size:tableWords.byteLength,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_DST});
  const outputBuffer=device.createBuffer({size:pixels*4,usage:GPUBufferUsage.STORAGE|GPUBufferUsage.COPY_SRC});
  const readBuffer=device.createBuffer({size:pixels*4,usage:GPUBufferUsage.COPY_DST|GPUBufferUsage.MAP_READ});
  const paramsBuffer=device.createBuffer({size:32,usage:GPUBufferUsage.UNIFORM|GPUBufferUsage.COPY_DST});
  const params=new ArrayBuffer(32),view=new DataView(params),ratios=model.selectedExposures.map((value,index)=>f32(value/source.capturedExposures[index]));
  view.setUint32(0,pixels,true);view.setUint32(4,tableLength,true);view.setFloat32(8,f32((tableLength-1)/FS16),true);
  for(let channel=0;channel<3;channel++)view.setFloat32(16+channel*4,ratios[channel],true);
  device.queue.writeBuffer(tableBuffer,0,tableWords.buffer,tableWords.byteOffset,tableWords.byteLength);
  device.queue.writeBuffer(paramsBuffer,0,params);
  const bindGroup=device.createBindGroup({layout:pipeline.getBindGroupLayout(0),entries:[
    {binding:0,resource:{buffer:source.gpuBuffer}},{binding:1,resource:{buffer:tableBuffer}},
    {binding:2,resource:{buffer:outputBuffer}},{binding:3,resource:{buffer:paramsBuffer}},
  ]});
  const encoder=device.createCommandEncoder(),pass=encoder.beginComputePass();pass.setPipeline(pipeline);pass.setBindGroup(0,bindGroup);pass.dispatchWorkgroups(Math.ceil(pixels/256));pass.end();encoder.copyBufferToBuffer(outputBuffer,0,readBuffer,0,pixels*4);device.queue.submit([encoder.finish()]);
  await readBuffer.mapAsync(GPUMapMode.READ);const rgba=readBuffer.getMappedRange().slice(0);readBuffer.unmap();
  tableBuffer.destroy();outputBuffer.destroy();readBuffer.destroy();paramsBuffer.destroy();return new Uint8ClampedArray(rgba);
}

function loadAssets(data){
  const lengths=data.lengths.map(Number),buffer=data.assetsBuffer;
  if(lengths.length!==4||lengths.reduce((sum,value)=>sum+value,0)!==buffer.byteLength)throw new Error('The client Nikon asset package is invalid.');
  let offset=0;
  const master=new Float64Array(buffer,offset,lengths[0]/8);offset+=lengths[0];
  const templates=new Float64Array(buffer,offset,lengths[1]/8);offset+=lengths[1];
  const fixed=new Uint16Array(buffer,offset,lengths[2]/2);offset+=lengths[2];
  const gamma=new Uint16Array(buffer,offset,lengths[3]/2);
  assetsByProfile.set(data.profile,{buffer,master,templates,fixed,gamma});
}

async function loadCml4Assets(data){
  const lengths=data.lengths.map(Number),buffer=data.assetsBuffer;
  if(lengths.length!==9||lengths.reduce((sum,value)=>sum+value,0)!==buffer.byteLength)throw new Error('The client CML4 asset package is invalid.');
  let offset=0;
  const take=(Type,length)=>{const value=new Type(buffer,offset,length/Type.BYTES_PER_ELEMENT);offset+=length;return value};
  const atan=take(Uint16Array,lengths[0]),sincos=take(Int16Array,lengths[1]),reciprocal=take(Uint16Array,lengths[2]);
  const s1Input=take(Uint16Array,lengths[3]),s1Clut=take(Uint16Array,lengths[4]),s1Output=take(Uint16Array,lengths[5]);
  const s2Input=take(Uint16Array,lengths[6]),s2Clut=take(Uint16Array,lengths[7]),s2Output=take(Uint16Array,lengths[8]);
  const cml4={buffer,lengths,atan,sincos,reciprocal,s1Input,s1Clut,s1Output,s2Input,s2Clut,s2Output,implementation:'javascript',wasm:null};
  try{cml4.wasm=await prepareCml4Wasm(cml4,data.wasmBuffer)}catch(error){cml4.wasmError=error&&error.message?error.message:String(error)}
  const benchmark=benchmarkCml4(cml4,Number(data.nativeBits)||14);cml4.implementation=benchmark.implementation;
  cml4ByProfile.set(data.profile,cml4);return benchmark;
}

function loadContext(data){
  const metadata=data.context,pixels=new Uint16Array(data.contextBuffer);
  if(pixels.length!==metadata.width*metadata.height*3)throw new Error('The client Nikon meter shape is invalid.');
  const analyzerExposure=metadata.variant===1
    ?metadata.startupExposures.map((value,index)=>value/metadata.meterExposures[index])
    :metadata.startupExposures.slice();
  const frame=frames.get(data.captureKey)||{sources:new Map(),model:null};
  frame.context={...metadata,pixels,buffer:data.contextBuffer,analyzerExposure};frame.model=null;frames.set(data.captureKey,frame);
}

// The film process correction tables of one frame (3 by 65536, uint16).
function loadLight(data){
  const tables=new Uint16Array(data.tablesBuffer);
  if(tables.length!==3*65536)throw new Error('The client film process tables are invalid.');
  const frame=frames.get(data.captureKey)||{sources:new Map(),model:null};
  frame.light={key:data.lightKey,tables};frames.set(data.captureKey,frame);
}

function loadSource(data){
  const pixels=new Uint16Array(data.sourceBuffer);
  if(pixels.length!==data.width*data.height*3)throw new Error('The client source shape is invalid.');
  const frame=frames.get(data.captureKey)||{sources:new Map(),model:null};
  frame.sources.set(data.sourceKey,{pixels,buffer:data.sourceBuffer,width:data.width,height:data.height,nativeBits:data.nativeBits,capturedExposures:data.capturedExposures});frames.set(data.captureKey,frame);
}

function legacyRender(data){
  const source={pixels:new Uint16Array(data.sourceBuffer),width:data.width,height:data.height,nativeBits:data.nativeBits,capturedExposures:data.capturedExposures};
  const model={renderedTables:new Uint16Array(data.tableBuffer),selectedExposures:data.selectedExposures,finalReference:data.finalReference};
  return renderPixels(source,model,{curves:data.curves,matrix:data.matrix,densityBounds:data.densityBounds},{span:[1,1,1]});
}

async function handle(data){
  if(!data.action){const rgba=legacyRender(data);return{job:data.job,width:data.width,height:data.height,rgba:rgba.buffer,transfer:[rgba.buffer]}}
  if(data.action==='load-native'){const state=await settleNative(prepareNative(data.wasmBuffer));return{job:data.job,loaded:'native',...nativeStatus(),module:undefined,implementation:state.implementation}}
  if(data.action==='native-status'){await nativeMath();return{job:data.job,...nativeStatus()}}
  if(data.action==='load-assets'){loadAssets(data);return{job:data.job,loaded:'assets',profile:data.profile}}
  if(data.action==='load-cml4-assets'){const benchmark=await loadCml4Assets(data),cml4=cml4ByProfile.get(data.profile);return{job:data.job,loaded:'cml4-assets',profile:data.profile,...benchmark,wasmError:cml4?.wasmError||null}}
  if(data.action==='load-context'){loadContext(data);return{job:data.job,loaded:'context',captureKey:data.captureKey}}
  if(data.action==='load-source'){loadSource(data);return{job:data.job,loaded:'source',sourceKey:data.sourceKey}}
  if(data.action==='drop-source'){const frame=frames.get(data.captureKey),source=frame?.sources.get(data.sourceKey);if(source){source.gpuBuffer?.destroy();frame.sources.delete(data.sourceKey);if(lastCorrectedCodes?.source===source)lastCorrectedCodes=null}return{job:data.job,dropped:Boolean(source)}}
  if(data.action==='load-light'){loadLight(data);return{job:data.job,loaded:'light',lightKey:data.lightKey}}
  if(data.action==='clear'){lastCorrectedCodes=null;for(const frame of frames.values())for(const source of frame.sources.values())source.gpuBuffer?.destroy();for(const cml4 of cml4ByProfile.values())if(cml4.wasm)cml4.wasm.api.release(cml4.wasm.pointer,cml4.wasm.length);frames.clear();assetsByProfile.clear();cml4ByProfile.clear();return{job:data.job,cleared:true}}
  if(data.action==='render'){
    await nativeMath();
    const frame=frames.get(data.captureKey),source=frame?.sources.get(data.sourceKey);
    if(!frame?.context||!source)throw new Error('The client frame is not loaded.');
    const settings=renderSettings(data,frame.context,{analysisRect:data.analysisRect});
    const buildStarted=performance.now(),model=buildModel(frame,settings),modelMs=performance.now()-buildStarted;
    if(data.progressive&&!isLargeSource(source)&&!(lastCorrectedCodes?.source===source&&lastCorrectedCodes.model===model&&lastCorrectedCodes.context===frame.context))await postGpuPreview(data.job,source,model,settings,frame.context);
    const renderStarted=performance.now(),useGpu=!isLargeSource(source)&&!settings.cms&&!settings.gray&&data.backend==='gpu'&&isIdentity(settings.curves,settings.matrix),rendered=useGpu?await renderPixelsGpu(source,model):renderPixels(source,model,settings,frame.context,Boolean(data.returnCodes)),rgba=rendered.rgba||rendered,renderMs=performance.now()-renderStarted;
    const response={job:data.job,width:source.width,height:source.height,rgba:rgba.buffer,modelMs,renderMs,pixelMath:nativeStatus().implementation};
    const transfer=[rgba.buffer];
    if(data.returnTables){const tables=model.renderedTables.slice();response.tables=tables.buffer;transfer.push(tables.buffer)}
    if(data.returnCodes&&!useGpu){const codes=rendered.codes.slice();response.codes=codes.buffer;transfer.push(codes.buffer)}
    if(data.returnDebug)response.debug={selectedExposures:model.selectedExposures,finalReference:model.finalReference,parameters:model.parameters,ranges:model.ranges};
    return{...response,transfer};
  }
  if(data.action==='render-model'){
    await nativeMath();
    const frame=frames.get(data.captureKey),source=frame?.sources.get(data.sourceKey);
    if(!frame?.context||!source)throw new Error('The client frame is not loaded.');
    const tableBytes=Number(data.tableBytes)||data.tableBuffer.byteLength;
    const hasExtended=tableBytes<data.tableBuffer.byteLength;
    const extendedBytes=hasExtended?tableBytes*4:0;
    const outputLutOffset=tableBytes+extendedBytes;
    const model={
      renderedTables:new Uint16Array(data.tableBuffer,0,tableBytes/2),selectedExposures:data.selectedExposures,finalReference:data.finalReference,
      span:data.span||null,exposureBits:data.exposureBits||null,rolloff:data.rolloff?.length?Float64Array.from(data.rolloff):null,
      extended:hasExtended?new Float64Array(data.tableBuffer.slice(tableBytes,outputLutOffset)):null,
      outputLut:hasExtended&&outputLutOffset<data.tableBuffer.byteLength?new Uint16Array(data.tableBuffer.slice(outputLutOffset)):null,
      headroom:Number(data.headroom)||1,
      unclippedHighlight:Boolean(data.unclippedHighlight),
    };
    // Steps the browser has only in WebAssembly: the film process tables, the
    // shadow roll-off and highlight recovery. Without the module the server renders.
    const serverSteps=Boolean(data.lightKey||model.rolloff||model.extended);
    if(serverSteps&&!nativeModule())throw new Error('The browser math module is not loaded.');
    if(data.lightKey&&frame.light?.key!==data.lightKey)throw new Error('The client film process tables are not loaded.');
    const settings=renderSettings(data,frame.context),large=isLargeSource(source);
    // A large source takes the film process tables strip by strip.
    const pixels=data.lightKey&&!large?lightSource(nativeModule(),source,frame.light):source;
    const started=performance.now(),useGpu=!large&&!serverSteps&&!settings.cms&&!settings.gray&&data.backend==='gpu'&&isIdentity(settings.curves,settings.matrix);
    const rendered=useGpu?await renderPixelsGpu(pixels,model):large?renderPixelsStrips(source,model,settings,frame.context,data.lightKey?frame.light:null):renderPixels(pixels,model,settings,frame.context);
    const rgba=rendered.rgba||rendered;
    const response={job:data.job,width:source.width,height:source.height,rgba:rgba.buffer,modelMs:0,renderMs:performance.now()-started};
    const transfer=[rgba.buffer];
    if(rendered.highlightScale){response.highlightScale=rendered.highlightScale.buffer;transfer.push(rendered.highlightScale.buffer)}
    if(data.returnTables){const tables=model.renderedTables.slice();response.tables=tables.buffer;transfer.push(tables.buffer)}
    return{...response,transfer};
  }
  if(data.action==='benchmark'){
    const pixels=Math.max(1024,Math.min(1048576,Number(data.pixels)||262144)),repeats=Math.max(1,Math.min(16,Number(data.repeats)||1));
    const source=new Uint16Array(pixels*3),tableLength=16384,tables=new Uint16Array(tableLength*3);
    for(let index=0;index<source.length;index++)source[index]=(index*4051+97)&65535;
    for(let channel=0;channel<3;channel++)for(let code=0;code<tableLength;code++)tables[channel*tableLength+code]=roundEven(code*FS16/(tableLength-1));
    const sourceRecord={pixels:source,width:pixels,height:1,nativeBits:14,capturedExposures:[1,1,1]},model={renderedTables:tables,selectedExposures:[1,1,1],finalReference:[0,0,0]},settings={curves:{red:[[0,0],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[1,1]]},matrix:[[1,0,0],[0,1,0],[0,0,1]],densityBounds:[[0,1],[0,1],[0,1]]};
    const started=performance.now();let rgba;
    for(let repeat=0;repeat<repeats;repeat++)rgba=data.backend==='gpu'?await renderPixelsGpu(sourceRecord,model):renderPixels(sourceRecord,model,settings,{span:[1,1,1]});
    let checksum=0;for(let index=0;index<rgba.length;index+=997)checksum=(checksum+rgba[index])>>>0;
    return{job:data.job,backend:data.backend==='gpu'?'gpu':'cpu',elapsedMs:performance.now()-started,checksum};
  }
  throw new Error(`Unknown client processing action: ${data.action}`);
}

// Performance trace (user request, 2026-11-04): when the server's trace is
// on (perf_trace.py), the worker times each job and sends it to /api/trace.
const workerTrace={on:typeof fetch==='function'&&typeof setInterval==='function'&&typeof performance!=='undefined'?null:false,events:[]};
if(workerTrace.on===null){
fetch('/api/trace').then(response=>response.json()).then(value=>{workerTrace.on=Boolean(value&&value.on);if(!workerTrace.on)workerTrace.events.length=0}).catch(()=>{workerTrace.on=false;workerTrace.events.length=0});
setInterval(()=>{if(!workerTrace.on||!workerTrace.events.length)return;const events=workerTrace.events.splice(0,2000);fetch('/api/trace',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({events})}).catch(()=>{})},2000);
}
function traceJob(name,started,data,error){
  if(workerTrace.on===false||workerTrace.events.length>=20000)return;
  workerTrace.events.push({source:'precal-worker',kind:'job',name:String(name),epoch:performance.timeOrigin+started,ms:Math.round((performance.now()-started)*1000)/1000,job:data?.job??null,error:error?String(error&&error.message||error).slice(0,200):undefined});
}
self.onmessage=event=>{
  const started=workerTrace.on===false?0:performance.now();
  if(!event.data?.action){
    try{const rgba=legacyRender(event.data);self.postMessage({job:event.data.job,width:event.data.width,height:event.data.height,rgba:rgba.buffer},[rgba.buffer]);traceJob('legacy render',started,event.data)}
    catch(error){traceJob('legacy render',started,event.data,error);self.postMessage({job:event.data?.job,error:error&&error.message?error.message:String(error)})}
    return;
  }
  Promise.resolve().then(()=>handle(event.data)).then(result=>{
    const transfer=result.transfer||[];delete result.transfer;self.postMessage(result,transfer);traceJob(event.data.action,started,event.data);
  }).catch(error=>{traceJob(event.data.action,started,event.data,error);self.postMessage({job:event.data?.job,error:error&&error.message?error.message:String(error)})});
};
