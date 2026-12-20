(function (root) {
  'use strict';

  const CHANNELS = Object.freeze(['red', 'green', 'blue']);

  function noAction() {}

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditPixelsFeature needs a ${name} function.`);
    }
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function requireCanvas(value, name) {
    if (!value || typeof value.getContext !== 'function') {
      throw new TypeError(`EditPixelsFeature needs the ${name} canvas.`);
    }
    return value;
  }

  function clamp01(value) {
    return Math.max(0, Math.min(1, value));
  }

  function imageWidth(value) {
    return Number(value?.naturalWidth || value?.width || 0);
  }

  function imageHeight(value) {
    return Number(value?.naturalHeight || value?.height || 0);
  }

  function emptyLchHistograms() {
    return {
      lightness: new Array(256).fill(0),
      chroma: new Array(256).fill(0),
      hue: new Array(256).fill(0),
    };
  }

  // Per-color hue, saturation, and luminance, as in Lightroom's HSL panel.
  // The server twin is nkcolor_webui/output_edit/hsl.py.
  //
  // Each color centre is the angle of its reference RGB in the same luma
  // plane as the global controls (u = R - Y, v = B - Y). Going round the
  // circle in the order below, the angle falls, so position = -angle. A pixel
  // blends the two centres on each side of it with a cosine weight, so the
  // weights always add to 1. A full hue value moves a color half way to its
  // neighbour, so two colors never cross. Luminance multiplies luma by up to
  // 2 or 0.5. Hue and luminance fade out below a chroma of 0.12, so greys
  // keep their tone.
  const HSL_COLORS = Object.freeze(['red', 'orange', 'yellow', 'green', 'aqua', 'blue', 'purple', 'magenta']);
  const HSL_REFERENCES = [[1, 0, 0], [1, 0.5, 0], [1, 1, 0], [0, 1, 0], [0, 1, 1], [0, 0, 1], [0.5, 0, 1], [1, 0, 1]];
  const TAU = Math.PI * 2;
  const HSL_CENTERS = HSL_REFERENCES.map(([r, g, b]) => {
    const luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    return (((-Math.atan2(b - luma, r - luma)) % TAU) + TAU) % TAU;
  });
  const HSL_GAPS = HSL_CENTERS.map((center, index) => {
    const next = HSL_CENTERS[(index + 1) % HSL_CENTERS.length];
    return (((next - center) % TAU) + TAU) % TAU;
  });
  const HSL_CHROMA_FADE = 0.12;

  // The 24 values (hue, saturation, luminance for each color), or null when
  // all are zero.
  function hslValues(output) {
    const source = output?.hsl;
    if (!source || typeof source !== 'object') return null;
    const values = new Float64Array(24);
    let any = false;
    HSL_COLORS.forEach((name, index) => {
      const item = Array.isArray(source[name]) ? source[name] : [];
      for (let part = 0; part < 3; part += 1) {
        const value = Math.max(-1, Math.min(1, Number(item[part]) || 0));
        values[index * 3 + part] = value;
        if (value) any = true;
      }
    });
    return any ? values : null;
  }

  function hslMix(values, luma, chroma, angle) {
    const count = HSL_CENTERS.length;
    const position = (((-angle) % TAU) + TAU) % TAU;
    let low = count - 1;
    for (let index = 0; index < count; index += 1) {
      if (HSL_CENTERS[index] <= position) low = index;
    }
    const high = (low + 1) % count;
    const t = ((((position - HSL_CENTERS[low]) % TAU) + TAU) % TAU) / HSL_GAPS[low];
    const weightHigh = (1 - Math.cos(Math.PI * Math.min(1, t))) / 2;
    const weightLow = 1 - weightHigh;
    const shift = index => {
      const value = values[index * 3];
      const gap = value >= 0 ? HSL_GAPS[index] : HSL_GAPS[(index + count - 1) % count];
      return value * gap * 0.5;
    };
    const x = Math.max(0, Math.min(1, chroma / HSL_CHROMA_FADE));
    const fade = x * x * (3 - 2 * x);
    const hue = (weightLow * shift(low) + weightHigh * shift(high)) * fade;
    const saturation = weightLow * values[low * 3 + 1] + weightHigh * values[high * 3 + 1];
    const luminance = (weightLow * values[low * 3 + 2] + weightHigh * values[high * 3 + 2]) * fade;
    return [
      clamp01(luma * Math.pow(2, luminance)),
      chroma * Math.max(0, 1 + saturation),
      angle - hue,
    ];
  }

  // Nikon Scan's Curves gamma limits (NikonScan4.ds, Curves dialog).
  const GAMMA_MIN = 0.45;
  const GAMMA_MAX = 3;

  // The grey triangle sits at P0.x + (Plast.x - P0.x) * 0.5^g
  // (NikonScan4.ds 0x1010cd40), so it moves with the black and white points.
  function toneMidpointInput(points, gamma = 1) {
    const low = points[0][0];
    const high = points[points.length - 1][0];
    return low + (high - low) * Math.pow(0.5, gamma);
  }

  // A triangle drag sets g = ln(m) / ln(0.5), with m the triangle's fraction
  // between the black and white points (NikonScan4.ds 0x10110bd0).
  function toneGammaForMidpoint(points, x) {
    const low = points[0][0];
    const high = points[points.length - 1][0];
    const fraction = Math.min(
      Math.pow(0.5, GAMMA_MIN),
      Math.max(Math.pow(0.5, GAMMA_MAX), (x - low) / (high - low)),
    );
    return Math.min(GAMMA_MAX, Math.max(GAMMA_MIN, Math.log(fraction) / Math.log(0.5)));
  }

  // Where a curve point is drawn and how a drag stores it when the Curves
  // gamma is not 1. Nikon Scan draws an interior point at its stored value
  // plus the gamma term, n^(1/g) - n (NikonScan4.ds 0x1010cc67 to
  // 0x1010ccb6), and a drag stores the pointer value minus that term
  // (0x10111e29 to 0x10111e62). The end points take no term. So the point
  // stays on the drawn curve, and the curve goes through a dragged point.
  // Here the term acts between the output black and white points (P0.y and
  // Plast.y), as in toneCurveValue.
  function toneGammaTerm(points, gamma, x) {
    if (gamma === undefined || gamma === 1) return 0;
    const low = points[0][0];
    const high = points[points.length - 1][0];
    if (!(x > low && x < high)) return 0;
    const n = (x - low) / (high - low);
    return (points[points.length - 1][1] - points[0][1]) * (Math.pow(n, 1 / gamma) - n);
  }

  function tonePointShown(points, gamma, index) {
    const last = points.length - 1;
    const [x, y] = points[index];
    if (index === 0 || index === last || gamma === undefined || gamma === 1) return y;
    const bottom = points[0][1];
    const top = points[last][1];
    if (top === bottom) return clamp01(y);
    const low = Math.min(bottom, top);
    const high = Math.max(bottom, top);
    return clamp01(Math.max(low, Math.min(high, y + toneGammaTerm(points, gamma, x))));
  }

  function tonePointStored(points, gamma, index, x, shown) {
    if (index === 0 || index === points.length - 1) return shown;
    return shown - toneGammaTerm(points, gamma, x);
  }

  function createPixelMath(options = {}) {
    const evaluate = requireFunction(options.evaluate, 'curve evaluate');
    const curveIsIdentity = requireFunction(options.curveIsIdentity, 'curve identity');
    const hueCurveIsIdentity = requireFunction(
      options.hueCurveIsIdentity,
      'hue curve identity',
    );

    function smoothstep(low, high, value) {
      const x = clamp01((value - low) / (high - low));
      return x * x * (3 - 2 * x);
    }

    // Nikon Scan's Curves gamma (NikonScan4.ds MakeLut 0x10112cc5). For x
    // strictly between the black and white points, n = (x - P0.x) /
    // (Plast.x - P0.x) and the gamma adds n^(1/g) - n to the curve value.
    // Nikon adds it between the output black and white points: it clamps
    // the value to 0..1 and then applies the output range (0x10112d5f to
    // 0x10112db5). Here the output black and white points are P0.y and
    // Plast.y, so the value is scaled into that range and back. With the
    // output points at 0 and 1 this is spline(x) + n^(1/g) - n, clamped to
    // 0..1. A gamma of 1 returns the spline value unchanged. The server twin
    // is nkcolor_webui/output_edit/curves.py apply_curve_gamma, and the
    // WebAssembly twin is browser-native/src/edit.rs.
    function toneCurveValue(points, gamma, x) {
      const value = evaluate(points, x);
      if (gamma === undefined || gamma === 1) return value;
      const low = points[0][0];
      const high = points[points.length - 1][0];
      if (!(x > low && x < high)) return clamp01(value);
      const n = (x - low) / (high - low);
      const bottom = points[0][1];
      const top = points[points.length - 1][1];
      if (top === bottom) return clamp01(value);
      const normal = (value - bottom) / (top - bottom);
      return clamp01(bottom + (top - bottom) * clamp01(normal + Math.pow(n, 1 / gamma) - n));
    }

    function curveGamma(output, channel) {
      const gamma = output.curve_gamma?.[channel];
      return typeof gamma === 'number' && Number.isFinite(gamma) ? gamma : 1;
    }

    // The quick tone sliders (features/edit-quick-tones.js) run last, as on
    // the server (output_edit/tones.py). With every slider at 0 the step is
    // skipped and the tables stay exactly as before.
    function quickTones(output) {
      if (!output?.quick_tones) return null;
      const module = root.NkcolorEditQuickTones;
      if (!module) throw new Error('The quick tone sliders need features/edit-quick-tones.js.');
      const tones = module.values(output);
      return tones ? value => module.apply(tones, clamp01(value)) : null;
    }

    function outputLuts(output) {
      const result=CHANNELS.map(()=>new Uint8Array(256)),master=output.curves.master,masterGamma=curveGamma(output,'master'),temp=output.temperature,effective=[output.balance[0]+.35*temp,output.balance[1],output.balance[2]-.35*temp],tones=quickTones(output);
      for(let channel=0;channel<3;channel++)for(let code=0;code<256;code++){
        let value=toneCurveValue(output.curves[CHANNELS[channel]],curveGamma(output,CHANNELS[channel]),code/255);
        value=Math.pow(clamp01(value),Math.pow(2,-effective[channel]));
        value=toneCurveValue(master,masterGamma,value);
        if(output.contrast!==0)value=Math.min((value-.5)*(1+output.contrast)+.5,.1*value+.9);
        if(output.brightness!==0)value=Math.pow(clamp01(value),Math.pow(2,-output.brightness));
        if(tones)value=tones(value);
        result[channel][code]=Math.round(clamp01(value)*255);
      }
      return result;
    }

    function gradingOffsets(output) {
      const lumaWeights=[.2126,.7152,.0722],offsets=[new Float32Array(256),new Float32Array(256),new Float32Array(256)],grades=['shadows','midtones','highlights'].map(name=>{const [hue,amount]=output.grading[name],angle=hue*Math.PI/180,tint=[Math.cos(angle),Math.cos(angle-2*Math.PI/3),Math.cos(angle-4*Math.PI/3)],neutral=tint[0]*lumaWeights[0]+tint[1]*lumaWeights[1]+tint[2]*lumaWeights[2];return{delta:tint.map(value=>value-neutral),amount}});
      for(let code=0;code<256;code++){const luma=code/255,weights=[1-smoothstep(0,.55,luma),smoothstep(0,.5,luma)*(1-smoothstep(.5,1,luma)),smoothstep(.45,1,luma)];for(let grade=0;grade<3;grade++){const strength=grades[grade].amount*weights[grade]*.22*255;offsets[0][code]+=grades[grade].delta[0]*strength;offsets[1][code]+=grades[grade].delta[1]*strength;offsets[2][code]+=grades[grade].delta[2]*strength}}
      return offsets;
    }

    function circularDistance(a, b) {
      const distance = Math.abs(a - b);
      return Math.min(distance, 1 - distance);
    }

    const hueModule = globalThis.NkcolorHueCurve;

    function hueCurveShift(points, x) {
      return hueModule.hueCurveShift(points, x);
    }

    function applyColorControls(red, green, blue, output) {
      const lch=output.lch,hsl=hslValues(output),lchActive=!curveIsIdentity(lch.lightness)||!curveIsIdentity(lch.chroma)||!hueCurveIsIdentity(lch.hue)||!!lch.hue_offset,active=output.luminance||output.saturation||output.vibrance||output.hue||hsl||lchActive;if(!active)return[red,green,blue];let r=red/255,g=green/255,b=blue/255,luma=.2126*r+.7152*g+.0722*b,u=r-luma,v=b-luma,chroma=Math.hypot(u,v),angle=Math.atan2(v,u)+Math.PI*output.hue,scale=Math.max(0,1+output.saturation);scale*=Math.max(0,1+output.vibrance*(1-Math.min(1,chroma*2)));chroma*=scale;luma=clamp01(luma+.25*output.luminance);if(hsl)[luma,chroma,angle]=hslMix(hsl,luma,chroma,angle);luma=evaluate(lch.lightness,luma);chroma=evaluate(lch.chroma,Math.min(1,chroma/Math.SQRT2))*Math.SQRT2;r=luma+Math.cos(angle)*chroma;b=luma+Math.sin(angle)*chroma;g=(luma-.2126*r-.0722*b)/.7152;r=clamp01(r);g=clamp01(g);b=clamp01(b);if(!hueCurveIsIdentity(lch.hue)||lch.hue_offset)[r,g,b]=hueModule.applyHueCurve(r,g,b,lch.hue,lch.hue_offset||0);return[Math.round(clamp01(r)*255),Math.round(clamp01(g)*255),Math.round(clamp01(b)*255)];
    }

    // A table from a 24-bit colour to one 32-bit result. Open addressing,
    // linear probing. It stops taking new entries at 70 percent full.
    function createColorMemo(bits) {
      const size = 1 << bits;
      return {
        shift: 32 - bits,
        mask: size - 1,
        limit: Math.floor(size * 0.7),
        count: 0,
        keys: new Int32Array(size).fill(-1),
        values: new Int32Array(size),
        clear() {
          if (this.count) this.keys.fill(-1);
          this.count = 0;
        },
      };
    }

    // The colour controls (Basic and LCH) are a function of one 8-bit colour
    // and these output values only. A tone curve or grading drag keeps them.
    // The hue curve has its own key: a hue drag keeps every earlier step.
    function colorControlKeys(output) {
      const lch = output.lch;
      const hueOn = !hueCurveIsIdentity(lch.hue) || !!lch.hue_offset;
      return {
        base: JSON.stringify([output.luminance, output.saturation, output.vibrance, output.hue, lch.lightness, lch.chroma, hueOn, Array.from(hslValues(output) || [])]),
        hue: hueOn ? JSON.stringify([lch.hue, lch.hue_offset]) : '',
        hueOn,
      };
    }

    // applyColorControls up to the hue curve, for one fixed set of output
    // values, with the same arithmetic step for step. Returns null when the
    // controls do nothing; else a function that writes the clamped r, g, b.
    function colorControlBase(output) {
      const lch=output.lch,hsl=hslValues(output),lchActive=!curveIsIdentity(lch.lightness)||!curveIsIdentity(lch.chroma)||!hueCurveIsIdentity(lch.hue)||!!lch.hue_offset,active=output.luminance||output.saturation||output.vibrance||output.hue||hsl||lchActive;if(!active)return null;
      const lightness=lch.lightness.map(point=>point.slice()),chromaCurve=lch.chroma.map(point=>point.slice()),hueTurn=output.hue,saturation=output.saturation,vibrance=output.vibrance,luminance=output.luminance;
      return function base(red,green,blue,out){let r=red/255,g=green/255,b=blue/255,luma=.2126*r+.7152*g+.0722*b,u=r-luma,v=b-luma,chroma=Math.hypot(u,v),angle=Math.atan2(v,u)+Math.PI*hueTurn,scale=Math.max(0,1+saturation);scale*=Math.max(0,1+vibrance*(1-Math.min(1,chroma*2)));chroma*=scale;luma=clamp01(luma+.25*luminance);if(hsl)[luma,chroma,angle]=hslMix(hsl,luma,chroma,angle);luma=evaluate(lightness,luma);chroma=evaluate(chromaCurve,Math.min(1,chroma/Math.SQRT2))*Math.SQRT2;r=luma+Math.cos(angle)*chroma;b=luma+Math.sin(angle)*chroma;g=(luma-.2126*r-.0722*b)/.7152;out[0]=clamp01(r);out[1]=clamp01(g);out[2]=clamp01(b);return out};
    }

    function packRgb(rgb) {
      return (Math.round(clamp01(rgb[0])*255)<<16)|(Math.round(clamp01(rgb[1])*255)<<8)|Math.round(clamp01(rgb[2])*255);
    }

    // The prepared colour-control stage. Its table remembers, for each colour
    // already seen, the result and (with a hue curve) the hue-step input.
    // When only the hue curve changes, a colour whose hue table entry did not
    // change keeps its result.
    let controlStage = null;
    let controlMemo = null;
    const SMALL_IMAGE = 1024;
    const MEMO_BITS = 20;

    function prepareColorControls(output) {
      const keys = colorControlKeys(output);
      const current = controlStage;
      if (current?.baseKey === keys.base) {
        if (!current.base || !current.hueOn || current.hueKey === keys.hue) return current;
        const lch = output.lch, table = hueModule.hueTable(lch.hue.map(point => point.slice()), lch.hue_offset || 0);
        const same = new Uint8Array(65536);
        for (let code = 0; code < 65536; code += 1) {
          same[code] = table.cosine[code] === current.cosine[code] && table.sine[code] === current.sine[code] ? 1 : 0;
        }
        controlStage = {...current, hueKey: keys.hue, cosine: table.cosine, sine: table.sine, same, generation: current.generation + 1};
        return controlStage;
      }
      const base = colorControlBase(output);
      let table = null;
      if (base) {
        controlMemo ||= createColorMemo(MEMO_BITS);
        controlMemo.clear();
        if (keys.hueOn) {
          const lch = output.lch;
          table = hueModule.hueTable(lch.hue.map(point => point.slice()), lch.hue_offset || 0);
          controlMemo.lightness ||= new Float64Array(1 << MEMO_BITS);
          controlMemo.chroma ||= new Float64Array(1 << MEMO_BITS);
          controlMemo.code ||= new Uint16Array(1 << MEMO_BITS);
          controlMemo.generation ||= new Int32Array(1 << MEMO_BITS);
        }
      }
      controlStage = {
        baseKey: keys.base,
        hueKey: keys.hue,
        hueOn: keys.hueOn,
        base,
        cosine: table?.cosine || null,
        sine: table?.sine || null,
        same: null,
        generation: 1,
      };
      return controlStage;
    }

    function editPixels(source, target, luts, gradeOffsets, output, histogramCounts = null) {
      // A few pixels (a pointer probe) use the reference path; it gives the
      // same bytes and does not replace the prepared stage of the live image.
      if (source.length < SMALL_IMAGE * 4) {
        for(let index=0;index<source.length;index+=4){
          if(source[index+3]===0){target[index]=target[index+1]=target[index+2]=0;target[index+3]=0;continue}
          let red=luts[0][source[index]],green=luts[1][source[index+1]],blue=luts[2][source[index+2]],luma=Math.max(0,Math.min(255,Math.round(.2126*red+.7152*green+.0722*blue)));
          let r=Math.max(0,Math.min(255,Math.round(red+gradeOffsets[0][luma]))),g=Math.max(0,Math.min(255,Math.round(green+gradeOffsets[1][luma]))),b=Math.max(0,Math.min(255,Math.round(blue+gradeOffsets[2][luma])));[r,g,b]=applyColorControls(r,g,b,output);target[index]=r;target[index+1]=g;target[index+2]=b;target[index+3]=255;
          if(histogramCounts){histogramCounts[0][r]++;histogramCounts[1][g]++;histogramCounts[2][b]++;histogramCounts[3][Math.max(0,Math.min(255,Math.round(.2126*r+.7152*g+.0722*b)))]++}
        }
        return target;
      }
      const stage=prepareColorControls(output),base=stage.base,hueOn=!!base&&stage.hueOn,memo=base?controlMemo:null;
      const keys=memo?.keys,values=memo?.values,mask=memo?.mask,shift=memo?.shift,lightnessStore=memo?.lightness,chromaStore=memo?.chroma,codeStore=memo?.code,generationStore=memo?.generation;
      const cosine=stage.cosine,sine=stage.sine,same=stage.same,generation=stage.generation,rgb=[0,0,0],lab=[0,0,0];
      const lutRed=luts[0],lutGreen=luts[1],lutBlue=luts[2],offsetRed=gradeOffsets[0],offsetGreen=gradeOffsets[1],offsetBlue=gradeOffsets[2];
      for(let index=0;index<source.length;index+=4){
        if(source[index+3]===0){target[index]=target[index+1]=target[index+2]=0;target[index+3]=0;continue}
        const red=lutRed[source[index]],green=lutGreen[source[index+1]],blue=lutBlue[source[index+2]],luma=Math.max(0,Math.min(255,Math.round(.2126*red+.7152*green+.0722*blue)));
        let r=Math.max(0,Math.min(255,Math.round(red+offsetRed[luma]))),g=Math.max(0,Math.min(255,Math.round(green+offsetGreen[luma]))),b=Math.max(0,Math.min(255,Math.round(blue+offsetBlue[luma])));
        if(base){
          const color=(r<<16)|(g<<8)|b;let slot=Math.imul(color,-1640531535)>>>shift,packed=-1;
          while(keys[slot]!==-1){if(keys[slot]===color)break;slot=(slot+1)&mask}
          if(keys[slot]===color){
            if(!hueOn||generationStore[slot]===generation)packed=values[slot];
            else if(same&&generationStore[slot]===generation-1&&same[codeStore[slot]]){generationStore[slot]=generation;packed=values[slot]}
            else{const code=codeStore[slot];packed=hueModule.hueOutputPacked(lightnessStore[slot],chromaStore[slot],cosine[code],sine[code]);values[slot]=packed;generationStore[slot]=generation}
          }else{
            base(r,g,b,rgb);
            if(hueOn){hueModule.hueInput(rgb[0],rgb[1],rgb[2],lab);const code=lab[2];packed=hueModule.hueOutputPacked(lab[0],lab[1],cosine[code],sine[code])}
            else packed=packRgb(rgb);
            if(memo.count>=memo.limit){memo.clear();slot=Math.imul(color,-1640531535)>>>shift}
            keys[slot]=color;values[slot]=packed;memo.count++;
            if(hueOn){lightnessStore[slot]=lab[0];chromaStore[slot]=lab[1];codeStore[slot]=lab[2];generationStore[slot]=generation}
          }
          r=packed>>>16;g=(packed>>>8)&255;b=packed&255;
        }
        target[index]=r;target[index+1]=g;target[index+2]=b;target[index+3]=255;
        if(histogramCounts){histogramCounts[0][r]++;histogramCounts[1][g]++;histogramCounts[2][b]++;histogramCounts[3][Math.max(0,Math.min(255,Math.round(.2126*r+.7152*g+.0722*b)))]++}
      }
      return target;
    }

    function measureClipping(pixels) {
      const result={total:0,shadows:[0,0,0],highlights:[0,0,0],anyShadows:0,anyHighlights:0};for(let index=0;index<pixels.length;index+=4){if(pixels[index+3]===0)continue;result.total++;let shadow=false,highlight=false;for(let channel=0;channel<3;channel++){const value=pixels[index+channel];if(value===0){result.shadows[channel]++;shadow=true}if(value===255){result.highlights[channel]++;highlight=true}}if(shadow)result.anyShadows++;if(highlight)result.anyHighlights++}return result;
    }

    function countRgbHistograms(pixels) {
      const counts=[0,1,2,3].map(()=>new Uint32Array(256));for(let index=0;index<pixels.length;index+=4){if(pixels[index+3]===0)continue;const red=pixels[index],green=pixels[index+1],blue=pixels[index+2];counts[0][red]++;counts[1][green]++;counts[2][blue]++;counts[3][Math.max(0,Math.min(255,Math.round(.2126*red+.7152*green+.0722*blue)))]++}return Object.fromEntries(['red','green','blue','white'].map((name,index)=>[name,Array.from(counts[index])]));
    }

    // The three LCH histogram buckets of one 8-bit colour never change, so a
    // table keeps them for every later histogram.
    let lchBucketMemo = null;

    function lchBuckets(red, green, blue) {
      const r=red/255,g=green/255,b=blue/255,luma=.2126*r+.7152*g+.0722*b,u=r-luma,v=b-luma,chroma=Math.min(1,Math.hypot(u,v)/Math.SQRT2),hue=hueModule.byteHueTurns(red,green,blue);
      return (Math.round(luma*255)<<16)|(Math.round(chroma*255)<<8)|Math.round(hue*255);
    }

    function countLchHistograms(pixels) {
      const result=emptyLchHistograms(),lightness=result.lightness,chroma=result.chroma,hue=result.hue;
      lchBucketMemo ||= createColorMemo(18);
      const memo=lchBucketMemo,keys=memo.keys,values=memo.values,mask=memo.mask,shift=memo.shift;
      for(let index=0;index<pixels.length;index+=4){
        if(pixels[index+3]===0)continue;
        const color=(pixels[index]<<16)|(pixels[index+1]<<8)|pixels[index+2];let slot=Math.imul(color,-1640531535)>>>shift,packed=-1;
        while(keys[slot]!==-1){if(keys[slot]===color){packed=values[slot];break}slot=(slot+1)&mask}
        if(packed<0){packed=lchBuckets(pixels[index],pixels[index+1],pixels[index+2]);if(memo.count>=memo.limit){memo.clear();slot=Math.imul(color,-1640531535)>>>shift}keys[slot]=color;values[slot]=packed;memo.count++}
        lightness[packed>>>16]++;chroma[(packed>>>8)&255]++;hue[packed&255]++;
      }
      return result;
    }

    // Source histograms depend on the crop pixels only. Keep them per array.
    const sourceHistogramCache = new WeakMap();

    function sourceHistogramsFor(pixels) {
      let histograms = sourceHistogramCache.get(pixels);
      if (!histograms) {
        histograms = countRgbHistograms(pixels);
        sourceHistogramCache.set(pixels, histograms);
      }
      return histograms;
    }

    function analyze(pixels, output) {
      const sourceHistograms=sourceHistogramsFor(pixels),edited=new Uint8ClampedArray(pixels.length);editPixels(pixels,edited,outputLuts(output),gradingOffsets(output),output);return{sourceHistograms,liveHistograms:countRgbHistograms(edited),lchHistograms:countLchHistograms(edited),clipping:measureClipping(edited)};
    }

    function sample(pixels, width, height, point, output) {
      if (!pixels || !width || !height) return null;
      const x=Math.min(width-1,Math.max(0,Math.floor(point[0]*width))),y=Math.min(height-1,Math.max(0,Math.floor(point[1]*height))),index=(y*width+x)*4,source=[pixels[index],pixels[index+1],pixels[index+2]],input=Uint8ClampedArray.of(source[0],source[1],source[2],255),edited=new Uint8ClampedArray(4);editPixels(input,edited,outputLuts(output),gradingOffsets(output),output);const noHue={...output,lch:{...output.lch,hue:[],hue_offset:0}},beforeHue=new Uint8ClampedArray(4);editPixels(input,beforeHue,outputLuts(noHue),gradingOffsets(noHue),noHue);return{source,live:[edited[0],edited[1],edited[2]],beforeHue:[beforeHue[0],beforeHue[1],beforeHue[2]]};
    }

    return Object.freeze({
      toneCurveValue,
      toneMidpointInput,
      toneGammaForMidpoint,
      tonePointShown,
      tonePointStored,
      outputLuts,
      gradingOffsets,
      hueCurveShift,
      applyColorControls,
      editPixels,
      measureClipping,
      countRgbHistograms,
      countLchHistograms,
      analyze,
      sample,
    });
  }

  class EditPixelsFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditPixelsFeature options must be an object.');
      }
      const elements = options.elements || {};
      this.liveCanvas = requireCanvas(elements.liveCanvas, 'live preview');
      this.liveContainer = elements.liveContainer || null;
      const services = options.services || {};
      if (services.baseImage === undefined && services.createBaseImage === undefined) {
        requireFunction(undefined, 'baseImage');
      }
      this._externalBaseImage = services.baseImage === undefined
        ? null
        : requireFunction(services.baseImage, 'baseImage');
      this._createBaseImage = services.createBaseImage === undefined
        ? null
        : requireFunction(services.createBaseImage, 'createBaseImage');
      const hasBasePayload = services.basePayload !== undefined;
      const hasBaseRequest = services.requestBase !== undefined;
      if (hasBasePayload !== hasBaseRequest) {
        throw new TypeError('EditPixelsFeature base loading needs both basePayload and requestBase.');
      }
      this._basePayload = hasBasePayload
        ? requireFunction(services.basePayload, 'basePayload')
        : null;
      this._requestBase = hasBaseRequest
        ? requireFunction(services.requestBase, 'requestBase')
        : null;
      this._objectUrls = options.objectUrls || null;
      if (this._basePayload && (
        !this._objectUrls
        || typeof this._objectUrls.set !== 'function'
        || typeof this._objectUrls.delete !== 'function'
      )) {
        throw new TypeError('EditPixelsFeature base loading needs an ObjectUrlStore.');
      }
      const externalBaseKey = services.baseKey === undefined
        ? null
        : requireFunction(services.baseKey, 'baseKey');
      this.services = Object.freeze({
        baseImage: () => this.baseImage,
        baseKey: () => this.baseKey ?? externalBaseKey?.(),
        output: requireFunction(services.output, 'output'),
        highlightRecovery: optionalFunction(services.highlightRecovery, 'highlightRecovery', () => false),
        highlightRecoveryKnee: optionalFunction(services.highlightRecoveryKnee, 'highlightRecoveryKnee', () => 0.90),
        geometry: requireFunction(services.geometry, 'geometry'),
        cropGeometry: requireFunction(services.cropGeometry, 'cropGeometry'),
        outputSize: requireFunction(services.outputSize, 'outputSize'),
        createCanvas: requireFunction(services.createCanvas, 'createCanvas'),
        activeId: requireFunction(services.activeId, 'activeId'),
        // The open frame's scan pixels, for the base key (2026-12-02)
        pixelsKey: optionalFunction(services.pixelsKey, 'pixelsKey', () => null),
        densityBounds: requireFunction(services.densityBounds, 'densityBounds'),
        requestProbe: requireFunction(services.requestProbe, 'requestProbe'),
        setHistograms: optionalFunction(services.setHistograms, 'setHistograms'),
        clearHistograms: optionalFunction(services.clearHistograms, 'clearHistograms'),
        setToneProbe: optionalFunction(services.setToneProbe, 'setToneProbe'),
        setDensityProbe: optionalFunction(services.setDensityProbe, 'setDensityProbe'),
        recordTiming: optionalFunction(services.recordTiming, 'recordTiming'),
        onOpticalDustPending: optionalFunction(services.onOpticalDustPending, 'onOpticalDustPending'),
        // A fast GPU image of the live edit, or null when there is none
        // (user direction, 2026-11-03). The exact image replaces it.
        gpuRender: optionalFunction(services.gpuRender, 'gpuRender', () => null),
        now: optionalFunction(
          services.now,
          'now',
          () => (root.performance ? root.performance.now() : Date.now()),
        ),
        schedule: optionalFunction(
          services.schedule,
          'schedule',
          callback => root.requestAnimationFrame(callback),
        ),
      });
      this.math = createPixelMath(options.curves || {});
      this.liveLimit = Math.max(1, Number(options.liveLimit) || 1200);
      // The exact image follows a GPU image when the edits pause this long.
      this.settleMs = Math.max(0, Number(options.settleMs ?? 120));
      // Render requests carry a time stamp (user direction, 2026-11-03). A
      // GPU image shows only when its request is newer than the image on
      // screen; an exact image from the same or a later request always
      // shows. One record for the base, one for the live image.
      this._lastStamp = -Infinity;
      this._baseShown = {stamp: -Infinity, exact: true};
      this._liveShown = {stamp: -Infinity, exact: true};
      this._lastLiveRequest = -Infinity;
      this._gpuInFlight = false;
      this._gpuWanted = false;
      this._exactTimer = null;
      this.histogramLimit = Math.max(1, Number(options.histogramLimit) || 512);
      this.basePixels = null;
      this.baseHighlightScale = null;
      this._liveHdrKey = null;
      this._hdrPeakKey = null;
      this._hdrPeakValue = 0;
      this._hdrSourceCanvas = null;
      this._hdrSourceKey = null;
      this._hdrSourceCropPixels = null;
      this._hdrSourceCropKey = null;
      this.liveImageData = null;
      this.cropBasePixels = null;
      this.cropBaseWidth = 0;
      this.cropBaseHeight = 0;
      this.cropKey = null;
      this.livePending = false;
      this.histogramPending = false;
      this.probePending = null;
      this.probeActive = false;
      this.probeSequence = 0;
      this._baseImage = null;
      this._baseCacheKey = null;
      this._baseCache = new Map();
      this._baseFull = false;
      this._baseUrl = null;
      this._baseGeneration = 0;
      this._basePending = null;
      this._baseController = null;
      this._viewer = null;
      this._viewerMove = null;
      this._viewerLeave = null;
      this.disposed = false;
    }

    get baseImage() {
      return this._baseImage || this._externalBaseImage?.() || null;
    }

    get baseKey() {
      return this._baseCacheKey;
    }

    get baseUrl() {
      return this._baseUrl;
    }

    // The base image is everything before the output edits: inversion,
    // enhancements and CMS. Its key holds every setting of those stages and
    // no output edit, so an output edit never fetches a new base.
    _baseRequestKey(payload, original) {
      return JSON.stringify({
        // The open frame's scan pixels: a rescan keeps the frame's ID and
        // changes this (2026-12-02)
        pixels: this.services.pixelsKey(),
        curves: payload.curves,
        density_curves: payload.density_curves,
        matrix: payload.matrix,
        shadow_rolloff: payload.shadow_rolloff === true,
        analysis_rect: payload.analysis_rect ?? null,
        density_bounds: payload.density_bounds,
        cms: payload.cms,
        highlight_recovery: payload.highlight_recovery,
        enhancement: payload.enhancement ?? null,
        infrared_dust: payload.infrared_dust ?? null,
        ...(payload.optical_dust_detect === true ? {optical_dust_detect: true} : {}),
        ...(payload.optical_dust_model && payload.optical_dust_model !== 'ml'
          ? {optical_dust_model: payload.optical_dust_model} : {}),
        ...(Array.isArray(payload.dust_strokes) && payload.dust_strokes.length
          ? {dust_strokes: payload.dust_strokes} : {}),
        inversion_balance: payload.inversion_balance ?? null,
        ls5000_black: payload.ls5000_black ?? null,
        edit_preview_pixels: payload.edit_preview_pixels ?? null,
        // Full detail renders the whole scan in the browser: its own base.
        ...(payload.preview_resolution === 'full' ? {full: true} : {}),
        // The color fringe correction changes the base; the key holds it only
        // when it is on, so every other key stays as it was.
        ...(payload.fringe_correction === true ? {fringe_correction: true} : {}),
        original,
      });
    }

    baseKeyFor(payload, original = false) {
      return this._baseRequestKey(payload, original);
    }

    async ensureBase(original = false) {
      if (this.disposed || !this._basePayload || !this._requestBase) return false;
      const payload = this._basePayload(original);
      const key = this._baseRequestKey(payload, original);
      const current = this.baseImage;
      // A fetched base is an image; a browser-rendered base is a canvas.
      if (
        this._baseCacheKey === key
        && current
        && current.complete !== false
        && imageWidth(current)
      ) return true;
      const cached = this._baseCache.get(key);
      if (cached && cached.image && imageWidth(cached.image)) {
        // Move to most-recently-used and restore immediately (0 ms toggle).
        this._baseCache.delete(key);
        this._baseCache.set(key, cached);
        const restoredAt = this.requestStamp();
        this._baseShown = {stamp: restoredAt, exact: cached.exact};
        this._baseImage = cached.image;
        this._baseUrl = null;
        this._baseCacheKey = key;
        this._baseFull = cached.full;
        this.liveCanvas.width = cached.width;
        this.liveCanvas.height = cached.height;
        this.basePixels = cached.pixels;
        this.baseHighlightScale = cached.highlightScale;
        this._liveHdrKey = null;
        this._hdrSourceCanvas = null;
        this._hdrSourceKey = null;
        this.liveImageData = this.liveCanvas.getContext('2d').createImageData(cached.width, cached.height);
        this.invalidateCrop();
        this.queueHistograms();
        return true;
      }
      if (this._basePending?.key === key) return this._basePending.promise;

      const captureId = this.services.activeId();
      const generation = ++this._baseGeneration;
      if (this._baseController) this._baseController.abort();
      const controller = typeof root.AbortController === 'function' ? new root.AbortController() : null;
      this._baseController = controller;
      const promise = (async () => {
        const started = this.services.now(), requestedAt = this.requestStamp();
        // A fast GPU image of the base may arrive first; the exact base
        // replaces it below.
        const onPreview = preview => {
          if (this.disposed || generation !== this._baseGeneration || !preview?.rgba) return;
          if (this.acceptClientBase(preview, key, {requestedAt, exact: false, full: payload.preview_resolution === 'full'})) this.renderLive();
        };
        let response;
        try {
          response = await this._requestBase(payload, {onPreview, signal: controller?.signal});
        } catch (error) {
          if (this.disposed || generation !== this._baseGeneration || error?.name === 'AbortError') return false;
          throw error;
        }
        if (response?.clientPixels) {
          if (this.disposed || generation !== this._baseGeneration) return false;
          if (!this.acceptClientBase(response.clientPixels, key, {requestedAt, exact: true, full: payload.preview_resolution === 'full'})) return false;
          this.services.recordTiming(
            'editor client base',
            this.services.now() - started,
            response.clientPixels.rgba.byteLength,
          );
          return true;
        }
        const responseCaptureId = response?.headers?.get?.('X-Nkcolor-Capture-Id');
        if (responseCaptureId && captureId && responseCaptureId !== captureId) return false;
        const opticalDustPending = response?.headers?.get?.('X-Nkcolor-Optical-Dust-Pending') === '1';
        const blob = await response.blob();
        if (this.disposed || generation !== this._baseGeneration || this.services.activeId() !== captureId) return false;
        const url = this._objectUrls.set('editor-base', blob);
        const image = this._createBaseImage
          ? this._createBaseImage()
          : this._externalBaseImage();
        image.src = url;
        try {
          await image.decode();
        } catch (error) {
          if (this.disposed || generation !== this._baseGeneration) return false;
          throw error;
        }
        if (this.disposed || generation !== this._baseGeneration) return false;
        if (!EditPixelsFeature.supersedes(this._baseShown, requestedAt, true)) return false;
        this._baseShown = {stamp: requestedAt, exact: true};
        this._baseImage = image;
        this._baseUrl = url;
        this._baseCacheKey = opticalDustPending ? null : key;
        this._baseFull = payload.preview_resolution === 'full';
        this.services.recordTiming(
          'editor base fetch and decode',
          this.services.now() - started,
          blob.size,
        );
        this.prepareLiveBase();
        if (opticalDustPending) {
          this.services.onOpticalDustPending(captureId);
        }
        return true;
      })();
      this._basePending = {key, promise};
      try {
        return await promise;
      } finally {
        if (this._basePending?.promise === promise) this._basePending = null;
        if (this._baseController === controller) this._baseController = null;
      }
    }

    invalidateBase() {
      this._baseGeneration += 1;
      this._baseCacheKey = null;
      this._baseCache.clear();
      this._basePending = null;
      if (this._baseController) {
        this._baseController.abort();
        this._baseController = null;
      }
      return true;
    }

    bindViewer(viewer, pointForEvent) {
      if (!viewer || typeof viewer.addEventListener !== 'function') {
        throw new TypeError('EditPixelsFeature needs a viewer element.');
      }
      requireFunction(pointForEvent, 'pointForEvent');
      this.unbindViewer();
      this._viewer = viewer;
      this._viewerMove = event => {
        const point = pointForEvent(event);
        if (point) this.queueProbe(point);
        else this.clearProbe();
      };
      this._viewerLeave = () => this.clearProbe();
      viewer.addEventListener('pointermove', this._viewerMove);
      viewer.addEventListener('pointerleave', this._viewerLeave);
      return this;
    }

    unbindViewer() {
      if (!this._viewer) return false;
      this._viewer.removeEventListener('pointermove', this._viewerMove);
      this._viewer.removeEventListener('pointerleave', this._viewerLeave);
      this._viewer = null;
      this._viewerMove = null;
      this._viewerLeave = null;
      return true;
    }

    prepareLiveBase() {
      if (this.disposed) return false;
      const image = this.services.baseImage(), width = imageWidth(image), height = imageHeight(image);
      if (!image || !width || !height) return false;
      // Full detail keeps every pixel of the server's base too (user report,
      // 2026-11-21: "full resolution previews are low resolution, but only
      // sometimes": a base from the server was cut to the live limit; a base
      // from the browser never was).
      const limit = this._baseFull ? Infinity : this.liveLimit;
      const scale = Math.min(1, limit / Math.max(width, height));
      const targetW = Math.max(1, Math.round(width * scale));
      const targetH = Math.max(1, Math.round(height * scale));
      // Read the raw base pixels through an offscreen scratch canvas so the
      // visible liveCanvas is never overwritten with un-toned base pixels.
      const scratch = this.services.createCanvas();
      scratch.width = targetW;
      scratch.height = targetH;
      const scratchCtx = scratch.getContext('2d', {willReadFrequently: true});
      scratchCtx.clearRect(0, 0, targetW, targetH);
      scratchCtx.drawImage(image, 0, 0, targetW, targetH);
      this.basePixels = new Uint8ClampedArray(scratchCtx.getImageData(0, 0, targetW, targetH).data);
      this.baseHighlightScale = null;
      this._liveHdrKey = null;
      this._hdrSourceCanvas = null;
      this._hdrSourceKey = null;
      const canvas = this.liveCanvas;
      const wasLive = Boolean(this.liveContainer?.classList.contains('live'));
      canvas.width = targetW;
      canvas.height = targetH;
      const context = canvas.getContext('2d', {willReadFrequently: true});
      this.liveImageData = context.createImageData(targetW, targetH);
      this.invalidateCrop();
      if (wasLive) this.renderLive();
      else this.queueHistograms();
      return true;
    }

    // A strictly rising request time in milliseconds.
    requestStamp() {
      this._lastStamp = Math.max(Number(this.services.now()) || 0, this._lastStamp + 1e-3);
      return this._lastStamp;
    }

    static supersedes(shown, stamp, exact) {
      return exact ? stamp >= shown.stamp : stamp > shown.stamp;
    }

    // `render`: {requestedAt, exact}. Without it the base counts as an exact
    // image requested now.
    acceptClientBase(result, key = '', render = {}) {
      if (this.disposed || !result || !(result.rgba instanceof ArrayBuffer)) return false;
      const stamp = Number.isFinite(render.requestedAt) ? render.requestedAt : this.requestStamp();
      const exact = render.exact !== false;
      if (!EditPixelsFeature.supersedes(this._baseShown, stamp, exact)) return false;
      const width = Number(result.width), height = Number(result.height);
      if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1) {
        throw new RangeError('The client editor base has an invalid shape.');
      }
      const pixels = new Uint8ClampedArray(result.rgba);
      if (pixels.length !== width * height * 4) {
        throw new RangeError('The client editor base has an invalid byte count.');
      }
      const canvas = this.services.createCanvas();
      canvas.width = width;
      canvas.height = height;
      const context = canvas.getContext('2d');
      const imageData = context.createImageData(width, height);
      imageData.data.set(pixels);
      context.putImageData(imageData, 0, 0);
      this._baseShown = {stamp, exact};
      this._baseImage = canvas;
      this._baseUrl = null;
      this._baseCacheKey = String(key);
      if (render.full !== undefined) this._baseFull = Boolean(render.full);
      this.liveCanvas.width = width;
      this.liveCanvas.height = height;
      this.basePixels = pixels;
      this.baseHighlightScale = result.highlightScale instanceof ArrayBuffer
        && result.highlightScale.byteLength === width * height * 4
        ? new Float32Array(result.highlightScale)
        : null;
      if (exact && key) {
        this._baseCache.delete(String(key));
        this._baseCache.set(String(key), {
          image: canvas,
          pixels,
          highlightScale: this.baseHighlightScale,
          width,
          height,
          full: Boolean(this._baseFull),
          exact: true,
        });
        while (this._baseCache.size > 2) {
          const oldest = this._baseCache.keys().next().value;
          this._baseCache.delete(oldest);
        }
      }
      this._liveHdrKey = null;
      this._hdrSourceCanvas = null;
      this._hdrSourceKey = null;
      this.liveImageData = this.liveCanvas.getContext('2d').createImageData(width, height);
      this.invalidateCrop();
      this.queueHistograms();
      return true;
    }

    // The live image. With a GPU, its fast image shows first and the exact
    // image replaces it when the edits pause; without one, the exact image
    // shows at once. One GPU image is in flight at a time. A finished GPU
    // image always shows when it is newer than the image on screen; edits
    // that arrive meanwhile wait, and only the latest one renders next.
    // (2026-11-03: dropping out-of-date GPU images held the view still for
    // the whole drag.)
    _useHdrLive() {
      return Boolean(
        this.services.highlightRecovery()
        && this.baseHighlightScale
        && typeof this.math.editPixelsHdr === 'function'
        && typeof this.math.hdrOutputLuts === 'function'
      );
    }

    _recoveryRawBounds() {
      const cropGeometry = this.services.cropGeometry();
      if (!cropGeometry) return [0, 0, 1, 1];
      const fallbackShape = [
        this.liveCanvas.height || imageHeight(this.services.baseImage()) || 1,
        this.liveCanvas.width || imageWidth(this.services.baseImage()) || 1,
      ];
      if (typeof root.NkcolorCropGeometry?.recoveryRawBounds === 'function') {
        return root.NkcolorCropGeometry.recoveryRawBounds(
          this.services.geometry(),
          cropGeometry,
          fallbackShape,
        );
      }
      return Array.isArray(cropGeometry.real_crop) ? cropGeometry.real_crop : [0, 0, 1, 1];
    }

    _highlightKnee() {
      const value = Number(this.services.highlightRecoveryKnee());
      if (!Number.isFinite(value)) return 0.90;
      return Math.max(0.50, Math.min(0.95, value));
    }

    _outputIsIdentity(output) {
      if (!output || typeof output !== 'object') return true;
      if (
        (Number(output.brightness) || 0) !== 0
        || (Number(output.contrast) || 0) !== 0
        || (Number(output.temperature) || 0) !== 0
        || (Number(output.luminance) || 0) !== 0
        || (Number(output.saturation) || 0) !== 0
        || (Number(output.vibrance) || 0) !== 0
        || (Number(output.hue) || 0) !== 0
      ) return false;
      const balance = output.balance;
      if (Array.isArray(balance) && balance.some(v => (Number(v) || 0) !== 0)) return false;
      const gammas = output.curve_gamma;
      if (gammas && Object.values(gammas).some(v => v !== undefined && Number(v) !== 1)) return false;
      const curves = output.curves;
      if (curves) {
        for (const ch of ['master', 'red', 'green', 'blue']) {
          const pts = curves[ch];
          if (Array.isArray(pts) && (pts.length !== 2 || pts[0][0] !== 0 || pts[0][1] !== 0 || pts[1][0] !== 1 || pts[1][1] !== 1)) {
            return false;
          }
        }
      }
      const grading = output.grading;
      if (grading) {
        for (const band of ['shadows', 'midtones', 'highlights']) {
          if (Array.isArray(grading[band]) && (Number(grading[band][1]) || 0) !== 0) return false;
        }
      }
      const lch = output.lch;
      if (lch) {
        if ((Number(lch.hue_offset) || 0) !== 0) return false;
        if (Array.isArray(lch.hue) && lch.hue.some(p => (Number(p[1]) || 0) !== 0)) return false;
        for (const ch of ['lightness', 'chroma']) {
          const pts = lch[ch];
          if (Array.isArray(pts) && (pts.length !== 2 || pts[0][0] !== 0 || pts[0][1] !== 0 || pts[1][0] !== 1 || pts[1][1] !== 1)) {
            return false;
          }
        }
      }
      if (output.hsl && typeof output.hsl === 'object') {
        for (const entry of Object.values(output.hsl)) {
          if (entry && typeof entry === 'object' && Object.values(entry).some(v => (Number(v) || 0) !== 0)) return false;
        }
      }
      if (output.quick_tones && typeof output.quick_tones === 'object') {
        if (Object.values(output.quick_tones).some(v => (Number(v) || 0) !== 0)) return false;
      }
      return true;
    }

    _liveHdrCacheKey(output, rawBounds, knee = this._highlightKnee()) {
      return JSON.stringify([this.services.baseKey(), rawBounds, knee, output]);
    }

    _hdrSourceImage() {
      if (!this._useHdrLive() || !this.basePixels || !this.liveCanvas.width || !this.liveCanvas.height) {
        return null;
      }
      const rawBounds = this._recoveryRawBounds();
      const knee = this._highlightKnee();
      const key = JSON.stringify([this.services.baseKey(), rawBounds, knee, this.liveCanvas.width, this.liveCanvas.height]);
      if (this._hdrSourceCanvas && this._hdrSourceKey === key) return this._hdrSourceCanvas;
      const canvas = this._hdrSourceCanvas || this.services.createCanvas();
      canvas.width = this.liveCanvas.width;
      canvas.height = this.liveCanvas.height;
      const context = canvas.getContext('2d', {willReadFrequently: true});
      const imageData = context.createImageData(canvas.width, canvas.height);
      const identityOutput = {
        curves: {
          master: [[0, 0], [1, 1]],
          red: [[0, 0], [1, 1]],
          green: [[0, 0], [1, 1]],
          blue: [[0, 0], [1, 1]],
        },
        curve_gamma: {master: 1, red: 1, green: 1, blue: 1},
        brightness: 0,
        contrast: 0,
        balance: [0, 0, 0],
        temperature: 0,
        luminance: 0,
        saturation: 0,
        vibrance: 0,
        hue: 0,
        lch: {
          lightness: [[0, 0], [1, 1]],
          chroma: [[0, 0], [1, 1]],
          hue: [],
          hue_offset: 0,
        },
        grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]},
      };
      this.math.editPixelsHdr(
        this.basePixels,
        this.baseHighlightScale,
        canvas.width,
        canvas.height,
        rawBounds,
        this.math.hdrOutputLuts(identityOutput),
        this.math.gradingOffsets(identityOutput),
        identityOutput,
        imageData.data,
        null,
        knee,
      );
      context.putImageData(imageData, 0, 0);
      this._hdrSourceCanvas = canvas;
      this._hdrSourceKey = key;
      return canvas;
    }

    renderLive() {
      this.livePending = false;
      if (this.disposed || !this.basePixels || !this.liveImageData) return false;
      if (this._gpuInFlight) {
        this._gpuWanted = true;
        return true;
      }
      const started = this.services.now(), output = this.services.output(), base = this.basePixels, imageData = this.liveImageData;
      const stamp = this.requestStamp();
      if (this._useHdrLive()) {
        this._clearExactTimer();
        return this._renderExact(started, stamp);
      }
      const luts = this.math.outputLuts(output), offsets = this.math.gradingOffsets(output);
      const pending = this.services.gpuRender(base, luts, offsets, output);
      if (!pending) {
        if (typeof this.math.editPixelsFast === 'function'
          && typeof this.math.hasColorControls === 'function'
          && this.math.hasColorControls(output)) {
          this._lastLiveRequest = stamp;
          this.math.editPixelsFast(base, imageData.data, luts, offsets, output);
          this.liveCanvas.getContext('2d').putImageData(imageData, 0, 0);
          this.liveContainer?.classList.add('live');
          this._liveShown = {stamp, exact: false};
          this.queueHistograms();
          this._scheduleExact(stamp);
          this.services.recordTiming('live color frame fast', this.services.now() - started, imageData.data.length);
          return true;
        }
        this._clearExactTimer();
        return this._renderExact(started, stamp);
      }
      this._lastLiveRequest = stamp;
      this._gpuInFlight = true;
      const finish = rgba => {
        this._gpuInFlight = false;
        if (this.disposed) return;
        if (rgba && EditPixelsFeature.supersedes(this._liveShown, stamp, false) && base === this.basePixels
          && imageData === this.liveImageData && rgba.length === imageData.data.length) {
          imageData.data.set(rgba);
          this.liveCanvas.getContext('2d').putImageData(imageData, 0, 0);
          this.liveContainer?.classList.add('live');
          this._liveShown = {stamp, exact: false};
          this.services.recordTiming('live color frame GPU', this.services.now() - started, imageData.data.length);
        }
        if (this._gpuWanted) {
          this._gpuWanted = false;
          this.renderLive();
          return;
        }
        this._scheduleExact(this._lastLiveRequest);
      };
      Promise.resolve(pending).then(finish, () => finish(null));
      this.queueHistograms();
      return true;
    }

    _renderExact(started = this.services.now(), stamp = this.requestStamp()) {
      if (this.disposed || !this.basePixels || !this.liveImageData) return false;
      if (!EditPixelsFeature.supersedes(this._liveShown, stamp, true)) return false;
      this._lastLiveRequest = Math.max(this._lastLiveRequest, stamp);
      this._liveShown = {stamp, exact: true};
      const output = this.services.output();
      if (this._useHdrLive()) {
        const rawBounds = this._recoveryRawBounds();
        const knee = this._highlightKnee();
        const expectedKey = this._liveHdrCacheKey(output, rawBounds, knee);
        if (this._liveHdrKey === expectedKey) {
          this.liveContainer?.classList.add('live');
          this.queueHistograms();
          return true;
        }
        const peakKey = JSON.stringify([this.services.baseKey(), rawBounds, output]);
        const cachedPeak = this._hdrPeakKey === peakKey ? this._hdrPeakValue : 0;
        this.math.editPixelsHdr(
          this.basePixels,
          this.baseHighlightScale,
          this.liveCanvas.width,
          this.liveCanvas.height,
          rawBounds,
          this.math.hdrOutputLuts(output),
          this.math.gradingOffsets(output),
          output,
          this.liveImageData.data,
          null,
          knee,
          cachedPeak,
        );
        if (typeof this.math.lastEditHdrPeak === 'function') {
          this._hdrPeakKey = peakKey;
          this._hdrPeakValue = this.math.lastEditHdrPeak();
        }
        this._liveHdrKey = expectedKey;
      } else {
        const luts = this.math.outputLuts(output);
        this.math.editPixels(this.basePixels, this.liveImageData.data, luts, this.math.gradingOffsets(output), output);
        this._liveHdrKey = null;
      }
      this.liveCanvas.getContext('2d').putImageData(this.liveImageData, 0, 0);
      this.liveContainer?.classList.add('live');
      this.queueHistograms();
      this.services.recordTiming('live color frame', this.services.now() - started, this.liveImageData.data.length);
      return true;
    }

    // The exact image after a pause; skipped when a newer request came.
    _scheduleExact(request) {
      this._clearExactTimer();
      this._exactTimer = root.setTimeout(() => {
        this._exactTimer = null;
        if (!this.disposed && request === this._lastLiveRequest) this._renderExact();
      }, this.settleMs);
    }

    _clearExactTimer() {
      if (this._exactTimer !== null) root.clearTimeout(this._exactTimer);
      this._exactTimer = null;
    }

    queueLive() {
      if (this.disposed || this.livePending) return false;
      this.livePending = true;
      this.services.schedule(() => this.renderLive());
      return true;
    }

    _cropImage(image) {
      if (this.disposed) return null;
      const width=imageWidth(image),height=imageHeight(image),cropGeometry=this.services.cropGeometry();if(!image||!width||!height||!cropGeometry)return null;
      const geometry=this.services.geometry(),[outputWidth,outputHeight]=this.services.outputSize(width,height,geometry),crop=cropGeometry.real_crop||[0,0,1,1];
      const cropWidth=Math.max(1,(crop[2]-crop[0])*outputWidth),cropHeight=Math.max(1,(crop[3]-crop[1])*outputHeight),scale=Math.min(1,this.histogramLimit/Math.max(cropWidth,cropHeight)),canvas=this.services.createCanvas();canvas.width=Math.max(1,Math.round(cropWidth*scale));canvas.height=Math.max(1,Math.round(cropHeight*scale));const context=canvas.getContext('2d',{willReadFrequently:true});
      context.translate(-crop[0]*outputWidth*scale,-crop[1]*outputHeight*scale);context.translate(outputWidth*scale/2,outputHeight*scale/2);context.rotate(geometry.rotation*Math.PI/180);context.scale(geometry.flip_horizontal?-1:1,geometry.flip_vertical?-1:1);context.rotate(-geometry.quarter_turns*Math.PI/2);context.drawImage(image,-width*scale/2,-height*scale/2,width*scale,height*scale);
      return{data:context.getImageData(0,0,canvas.width,canvas.height).data,width:canvas.width,height:canvas.height};
    }

    cropPixels() {
      if (this.disposed) return null;
      const image=this.services.baseImage(),width=imageWidth(image),cropGeometry=this.services.cropGeometry();if(!image||!width||!cropGeometry)return null;
      const geometry=this.services.geometry(),crop=cropGeometry.real_crop||[0,0,1,1],key=JSON.stringify([this.services.baseKey(),geometry.quarter_turns,geometry.flip_horizontal,geometry.flip_vertical,geometry.rotation,crop]);if(key===this.cropKey&&this.cropBasePixels)return this.cropBasePixels;
      const cropped=this._cropImage(image);if(!cropped)return null;
      this.cropBasePixels=cropped.data;this.cropBaseWidth=cropped.width;this.cropBaseHeight=cropped.height;this.cropKey=key;return this.cropBasePixels;
    }

    _hdrSourceCrop() {
      const sourceCanvas = this._hdrSourceImage();
      const cropGeometry = this.services.cropGeometry();
      if (!sourceCanvas || !cropGeometry) return null;
      const geometry = this.services.geometry();
      const crop = cropGeometry.real_crop || [0, 0, 1, 1];
      const key = JSON.stringify([this._hdrSourceKey, geometry.quarter_turns, geometry.flip_horizontal, geometry.flip_vertical, geometry.rotation, crop]);
      if (key === this._hdrSourceCropKey && this._hdrSourceCropPixels) return this._hdrSourceCropPixels;
      const cropped = this._cropImage(sourceCanvas);
      if (!cropped) return null;
      this._hdrSourceCropPixels = cropped.data;
      this._hdrSourceCropKey = key;
      return this._hdrSourceCropPixels;
    }

    invalidateCrop() {
      this.cropBasePixels = null;
      this.cropBaseWidth = 0;
      this.cropBaseHeight = 0;
      this.cropKey = null;
      this._hdrSourceCropPixels = null;
      this._hdrSourceCropKey = null;
      this._liveHdrKey = null;
    }

    renderHistograms() {
      this.histogramPending = false;
      if (this.disposed) return false;
      const started = this.services.now();
      if (this._useHdrLive()) {
        const output = this.services.output();
        const rawBounds = this._recoveryRawBounds();
        const knee = this._highlightKnee();
        const expectedKey = this._liveHdrCacheKey(output, rawBounds, knee);
        if (this._liveHdrKey !== expectedKey && this.basePixels && this.liveImageData) {
          this._renderExact();
          this.histogramPending = false;
        }
        const liveCropped = this._cropImage(this.liveCanvas);
        if (!liveCropped) {
          this.services.clearHistograms();
          return false;
        }
        const identity = this._outputIsIdentity(output);
        const sourcePixels = identity ? liveCropped.data : this._hdrSourceCrop();
        if (!sourcePixels) {
          this.services.clearHistograms();
          return false;
        }
        const liveHistograms = this.math.countRgbHistograms(liveCropped.data);
        const lchOpen = typeof document === 'undefined' || document.getElementById('lchSection')?.open !== false;
        this.services.setHistograms({
          sourceHistograms: identity ? liveHistograms : this.math.countRgbHistograms(sourcePixels),
          liveHistograms,
          lchHistograms: lchOpen ? this.math.countLchHistograms(liveCropped.data) : null,
          clipping: this.math.measureClipping(liveCropped.data),
        });
        this.services.recordTiming(
          'histogram render',
          this.services.now() - started,
          liveCropped.data.length,
        );
        return true;
      }
      const pixels = this.cropPixels();
      if (!pixels) {
        this.services.clearHistograms();
        return false;
      }
      this.services.setHistograms(this.math.analyze(pixels, this.services.output()));
      this.services.recordTiming(
        'histogram render',
        this.services.now() - started,
        pixels.length,
      );
      return true;
    }

    queueHistograms() {
      if (this.disposed || this.histogramPending) return false;
      this.histogramPending = true;
      this.services.schedule(() => this.renderHistograms());
      return true;
    }

    async prepareHistograms(original = false) {
      if (this.disposed) return false;
      let ready;
      try {
        ready = await this.ensureBase(original);
      } catch (error) {
        this.services.clearHistograms();
        throw error;
      }
      if (!ready || this.disposed) {
        this.services.clearHistograms();
        return false;
      }
      if (!this.histogramPending) this.queueHistograms();
      return true;
    }

    // The one base-image pixel under ``point`` (0 to 1 across the crop), at
    // the image's own size. The histogram's copy of the crop is cut down to
    // ``histogramLimit`` pixels: on a 4000 pixel scan one of its pixels
    // blends about 8 by 8 scan pixels, and next to a thin film base strip the
    // readout showed the sky (user report, 2026-11-18).
    _pointPixelOn(image, point) {
      if (this.disposed || !Array.isArray(point)) return null;
      const width = imageWidth(image), height = imageHeight(image);
      const cropGeometry = this.services.cropGeometry();
      if (!image || !width || !height || !cropGeometry) return null;
      const geometry = this.services.geometry();
      const [outputWidth, outputHeight] = this.services.outputSize(width, height, geometry);
      const crop = cropGeometry.real_crop || [0, 0, 1, 1];
      const cropWidth = Math.max(1, (crop[2] - crop[0]) * outputWidth);
      const cropHeight = Math.max(1, (crop[3] - crop[1]) * outputHeight);
      const x = Math.floor(crop[0] * outputWidth + Math.min(Math.max(point[0], 0), 1) * cropWidth);
      const y = Math.floor(crop[1] * outputHeight + Math.min(Math.max(point[1], 0), 1) * cropHeight);
      if (!this._pointCanvas) {
        this._pointCanvas = this.services.createCanvas();
        this._pointCanvas.width = 1;
        this._pointCanvas.height = 1;
      }
      const context = this._pointCanvas.getContext('2d', {willReadFrequently: true});
      context.setTransform(1, 0, 0, 1, 0, 0);
      context.clearRect(0, 0, 1, 1);
      context.imageSmoothingEnabled = false;
      // The transform of ``cropPixels`` at full size, moved so the pixel at
      // (x, y) of the turned image lands on the one canvas pixel
      context.translate(-Math.min(x, Math.ceil(outputWidth) - 1), -Math.min(y, Math.ceil(outputHeight) - 1));
      context.translate(outputWidth / 2, outputHeight / 2);
      context.rotate(geometry.rotation * Math.PI / 180);
      context.scale(geometry.flip_horizontal ? -1 : 1, geometry.flip_vertical ? -1 : 1);
      context.rotate(-geometry.quarter_turns * Math.PI / 2);
      context.drawImage(image, -width / 2, -height / 2, width, height);
      const pixel = context.getImageData(0, 0, 1, 1).data;
      return pixel[3] === 0 ? null : pixel;
    }

    pointPixel(point) {
      return this._pointPixelOn(this.services.baseImage(), point);
    }

    sampleTone(point) {
      if (this._useHdrLive()) {
        const output = this.services.output();
        const rawBounds = this._recoveryRawBounds();
        if (this._liveHdrKey !== this._liveHdrCacheKey(output, rawBounds) && this.basePixels && this.liveImageData) {
          this._renderExact();
        }
        const live = this._pointPixelOn(this.liveCanvas, point);
        const source = this._pointPixelOn(this._hdrSourceImage(), point);
        if (!live || !source) return null;
        return {
          source: [source[0], source[1], source[2]],
          live: [live[0], live[1], live[2]],
          beforeHue: [live[0], live[1], live[2]],
        };
      }
      const pixel = this.pointPixel(point);
      if (!pixel) return null;
      return this.math.sample(pixel, 1, 1, [0, 0], this.services.output());
    }

    queueProbe(point) {
      if (this.disposed) return false;
      const sampled = this.sampleTone(point);
      if (!sampled) {
        this.clearProbe();
        return false;
      }
      this.services.setToneProbe(sampled);
      const sequence = ++this.probeSequence;
      const densityBounds = this.services.densityBounds();
      if (!densityBounds) return true;
      this.probePending = {
        sequence,
        captureId: this.services.activeId(),
        payload: {point, geometry: this.services.geometry(), density_bounds: densityBounds},
      };
      this._runProbe();
      return true;
    }

    clearProbe() {
      this.probeSequence++;
      this.probePending = null;
      this.services.setToneProbe(null);
      this.services.setDensityProbe(null);
    }

    toneExtreme(channel, white) {
      const pixels = this._useHdrLive() ? this._hdrSourceCrop() : this.cropPixels();
      if (!pixels) return null;
      let best=white?-1:256;for(let index=0;index<pixels.length;index+=4){if(pixels[index+3]===0)continue;const red=pixels[index],green=pixels[index+1],blue=pixels[index+2],value=channel==='master'?Math.round(.2126*red+.7152*green+.0722*blue):pixels[index+CHANNELS.indexOf(channel)];best=white?Math.max(best,value):Math.min(best,value)}return best<0||best>255?null:best/255;
    }

    clear() {
      if (this.disposed) return false;
      this.invalidateBase();
      if (this._objectUrls) this._objectUrls.delete('editor-base');
      if (this._baseImage) this._baseImage.src = '';
      this._baseImage = null;
      this._baseUrl = null;
      this.basePixels = null;
      this.baseHighlightScale = null;
      this._liveHdrKey = null;
      this._hdrSourceCanvas = null;
      this._hdrSourceKey = null;
      this.liveImageData = null;
      this.livePending = false;
      this.histogramPending = false;
      const clearedAt = this.requestStamp();
      this._baseShown = {stamp: clearedAt, exact: true};
      this._lastLiveRequest = clearedAt;
      this._gpuWanted = false;
      this._clearExactTimer();
      this.liveCanvas.width = 0;
      this.liveCanvas.height = 0;
      this.liveContainer?.classList.remove('live');
      this.invalidateCrop();
      this.clearProbe();
      this.services.clearHistograms();
      return true;
    }

    dispose() {
      if (this.disposed) return;
      this.unbindViewer();
      this.clear();
      this.disposed = true;
    }

    async _runProbe() {
      if (this.probeActive || !this.probePending || this.disposed) return;
      const request = this.probePending;
      this.probePending = null;
      this.probeActive = true;
      try {
        const result = await this.services.requestProbe(request.payload);
        if (
          !this.disposed
          && request.sequence === this.probeSequence
          && request.captureId === this.services.activeId()
          && result.capture_id === this.services.activeId()
        ) {
          this.services.setDensityProbe(result.density);
        }
      } catch (_) {
        // Pixel inspection must not interrupt editing.
      } finally {
        this.probeActive = false;
        if (this.probePending) this._runProbe();
      }
    }
  }

  root.NkcolorEditPixelsFeature = Object.freeze({
    CHANNELS,
    EditPixelsFeature,
    createPixelMath,
    HSL_COLORS,
    hslValues,
    hslMix,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
