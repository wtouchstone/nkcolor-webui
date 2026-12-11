(() => {
  'use strict';

  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const copyRect = rect => rect.map(Number);
  const copyState = state => ({...state, rect: copyRect(state.rect)});
  const validRect = (value, fallback) => Array.isArray(value) && value.length === 4
    ? value.map(Number) : copyRect(fallback);

  function resizeRect(start, handle, point, bounds, minimumX, minimumY) {
    const next=copyRect(start), [x,y]=point, [left,top,right,bottom]=bounds;
    if(handle.includes('w')) next[0]=Math.max(left,Math.min(x,next[2]-minimumX));
    if(handle.includes('e')) next[2]=Math.min(right,Math.max(x,next[0]+minimumX));
    if(handle.includes('n')) next[1]=Math.max(top,Math.min(y,next[3]-minimumY));
    if(handle.includes('s')) next[3]=Math.min(bottom,Math.max(y,next[1]+minimumY));
    return next;
  }

  // A start rectangle no larger than the bounds and inside them. A start
  // outside the bounds made the move and resize steps return a rectangle
  // past 0..1 (crop fuzzing, 2026-12-06).
  function fitRect(rect, bounds) {
    const width=Math.min(rect[2]-rect[0],bounds[2]-bounds[0]), height=Math.min(rect[3]-rect[1],bounds[3]-bounds[1]);
    const left=clamp(rect[0],bounds[0],bounds[2]-width), top=clamp(rect[1],bounds[1],bounds[3]-height);
    return [left,top,left+width,top+height];
  }

  function moveRect(start, startPoint, point, bounds) {
    const width=start[2]-start[0], height=start[3]-start[1];
    const left=clamp(start[0]+point[0]-startPoint[0],bounds[0],bounds[2]-width);
    const top=clamp(start[1]+point[1]-startPoint[1],bounds[1],bounds[3]-height);
    return [left,top,left+width,top+height];
  }

  function eventPoint(event, surface) {
    const box=surface.getBoundingClientRect();
    return {
      normalized:[
        clamp((event.clientX-box.left)/Math.max(1,box.width),0,1),
        clamp((event.clientY-box.top)/Math.max(1,box.height),0,1),
      ],
      screen:[event.clientX,event.clientY],
    };
  }

  function createCropRectangleAdapter(options={}) {
    const movementBounds=typeof options.movementBounds === 'function'
      ? options.movementBounds : () => [0,0,1,1];
    const constrainRotation=typeof options.constrainRotation === 'function'
      ? options.constrainRotation : value => value;
    const minimum=Number.isFinite(options.minimum) ? Math.max(0,options.minimum) : .01;
    const rotationEnabled=options.rotationEnabled !== false;
    const enabled=typeof options.enabled === 'function' ? options.enabled : () => true;
    const point=typeof options.point === 'function' ? options.point : eventPoint;
    const bounds=typeof options.bounds === 'function' ? options.bounds : (_state,box) => box;
    return Object.freeze({
      cancelMode:'restore',
      threshold:0,
      point,
      resolveHandle(target){
        if(!enabled()) return null;
        if(!target || typeof target.closest !== 'function') return null;
        const resize=target.closest('[data-crop-handle]');
        if(resize) return {kind:'resize',handle:resize.dataset.cropHandle || ''};
        if(target.closest('[data-crop-move]')) return {kind:'move'};
        if(rotationEnabled && target.closest('[data-crop-rotation]')) return {kind:'rotate'};
        return null;
      },
      begin(handle,state,point,box){
        const startState=copyState(state), rect=startState.rect;
        const frame=bounds(copyState(startState),box) || box;
        const center=[frame.left+(rect[0]+rect[2])*frame.width/2,frame.top+(rect[1]+rect[3])*frame.height/2];
        return {
          handle:{...handle},startState,startPoint:{normalized:[...point.normalized],screen:[...point.screen]},
          center,startAngle:Math.atan2(point.screen[1]-center[1],point.screen[0]-center[0]),
        };
      },
      update(drag,point){
        const state=copyState(drag.startState), kind=drag.handle.kind;
        if(kind === 'rotate'){
          const angle=Math.atan2(point.screen[1]-drag.center[1],point.screen[0]-drag.center[0]);
          const proposed=clamp(state.rotation+(angle-drag.startAngle)*180/Math.PI,-45,45);
          const constrained=Number(constrainRotation(proposed,copyRect(state.rect),copyState(state)));
          state.rotation=clamp(Number.isFinite(constrained)?constrained:proposed,-45,45);
          return state;
        }
        const bounds=validRect(movementBounds(copyState(state),kind),[0,0,1,1]);
        const start=fitRect(state.rect,bounds);
        state.rect=kind === 'move'
          ? moveRect(start,drag.startPoint.normalized,point.normalized,bounds)
          : resizeRect(start,drag.handle.handle,point.normalized,bounds,minimum,minimum);
        state.autocrop=false;
        state.crop_modified=true;
        return state;
      },
      cancel(drag){return copyState(drag.startState)},
    });
  }

  function createAnalysisRectangleAdapter(options={}) {
    const shape=typeof options.shape === 'function' ? options.shape : () => null;
    const point=typeof options.point === 'function' ? options.point : eventPoint;
    return Object.freeze({
      cancelMode:'finish',
      threshold:Number.isFinite(options.threshold) ? Math.max(0,options.threshold) : .002,
      point,
      resolveHandle(target){
        if(!target || typeof target.closest !== 'function') return null;
        const element=target.closest('[data-analysis-handle]');
        if(!element) return null;
        const handle=element.dataset.analysisHandle || '';
        return handle === 'move' ? {kind:'move'} : {kind:'resize',handle};
      },
      begin(handle,state,point){
        return {handle:{...handle},startState:copyState(state),startPoint:{normalized:[...point.normalized],screen:[...point.screen]}};
      },
      update(drag,point){
        const state=copyState(drag.startState), dimensions=shape();
        const minimumX=dimensions ? Math.max(1/Math.max(1,dimensions[1]),.015) : .015;
        const minimumY=dimensions ? Math.max(1/Math.max(1,dimensions[0]),.015) : .015;
        state.rect=drag.handle.kind === 'move'
          ? moveRect(state.rect,drag.startPoint.normalized,point.normalized,[0,0,1,1])
          : resizeRect(state.rect,drag.handle.handle,point.normalized,[0,0,1,1],minimumX,minimumY);
        return state;
      },
      cancel(drag){return copyState(drag.startState)},
    });
  }

  class RectangleTool {
    constructor(options={}) {
      if(!options.surface || !options.adapter || typeof options.read !== 'function' || typeof options.write !== 'function')
        throw new TypeError('RectangleTool requires surface, adapter, read, and write');
      this.surface=options.surface;this.adapter=options.adapter;this.read=options.read;this.write=options.write;
      this.preview=typeof options.preview === 'function' ? options.preview : () => {};
      this.onApply=typeof options.apply === 'function' ? options.apply : () => {};
      this.onCancel=typeof options.cancel === 'function' ? options.cancel : () => {};
      this.onStart=typeof options.start === 'function' ? options.start : () => {};
      this.onEnd=typeof options.end === 'function' ? options.end : () => {};
      this.active=null;this.destroyed=false;
      this.listeners={
        pointerdown:event=>this._down(event),pointermove:event=>this._move(event),
        pointerup:event=>this._finish(event,false),pointercancel:event=>this._finish(event,true),
        lostpointercapture:event=>this._finish(event,true),
      };
      for(const [name,listener] of Object.entries(this.listeners)) this.surface.addEventListener(name,listener);
    }
    _down(event){
      if(this.destroyed || event.button !== 0 || this.active) return;
      const handle=this.adapter.resolveHandle(event.target);if(!handle) return;
      const point=this.adapter.point(event,this.surface),box=this.surface.getBoundingClientRect();
      this.active={pointerId:event.pointerId,drag:this.adapter.begin(handle,this.read(),point,box),startPoint:point,last:null,moved:false};
      this.onStart(this.active.drag,{pointerId:event.pointerId});
      try{this.surface.setPointerCapture(event.pointerId)}catch(_error){}
      event.stopPropagation();event.preventDefault();
    }
    _move(event){
      const active=this.active;if(!active || event.pointerId !== active.pointerId) return;
      const point=this.adapter.point(event,this.surface),dx=point.normalized[0]-active.startPoint.normalized[0],dy=point.normalized[1]-active.startPoint.normalized[1];
      if(!active.moved && Math.hypot(dx,dy) <= Number(this.adapter.threshold || 0)) return;
      active.moved=true;active.last=this.adapter.update(active.drag,point,this.surface.getBoundingClientRect());
      const details={phase:'move',kind:active.drag.handle.kind};
      this.write(active.last,details);this.preview(active.last,details);event.preventDefault();
    }
    _release(pointerId){try{this.surface.releasePointerCapture(pointerId)}catch(_error){}}
    _finish(event,cancelled){
      const active=this.active;if(!active || event && event.pointerId !== undefined && event.pointerId !== active.pointerId) return;
      this.active=null;this._release(active.pointerId);
      if(cancelled && this.adapter.cancelMode === 'restore'){
        const details={phase:'cancel',kind:active.drag.handle.kind};
        const restored=this.adapter.cancel(active.drag);this.write(restored,details);this.preview(restored,details);this.onCancel(restored,{moved:active.moved});this.onEnd(restored,{moved:active.moved,cancelled:true});return;
      }
      if(active.moved) this.onApply(active.last,{cancelled:Boolean(cancelled)});
      this.onEnd(active.last||active.drag.startState,{moved:active.moved,cancelled:Boolean(cancelled)});
    }
    apply(){this._finish(null,false)}
    cancel(){this._finish(null,true)}
    abort(){
      const active=this.active;if(!active) return;
      this.active=null;this._release(active.pointerId);
      this.onEnd(active.drag.startState,{moved:active.moved,cancelled:true,aborted:true});
    }
    destroy(){
      if(this.destroyed) return;if(this.active) this.abort();
      for(const [name,listener] of Object.entries(this.listeners)) this.surface.removeEventListener(name,listener);
      this.destroyed=true;
    }
  }

  globalThis.NkcolorRectangleTool=Object.freeze({RectangleTool,createCropRectangleAdapter,createAnalysisRectangleAdapter});
})();
