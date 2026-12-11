from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        page.evaluate(
            """
            new Promise((resolve, reject) => {
              if (globalThis.NkcolorRangeControl) return resolve();
              const script = document.createElement('script');
              script.src = '/static/range-control.js';
              script.onload = resolve;
              script.onerror = () => reject(new Error('range-control.js did not load'));
              document.head.append(script);
            })
            """
        )
        yield page


def test_range_input_updates_output_write_and_live_preview(browser):
    result = browser.evaluate(
        """
        (() => {
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.min='-100';input.max='100';input.value='0';
          const writes=[],previews=[];
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>0,write:value=>writes.push(value),
            preview:value=>previews.push(value),commit:()=>{},format:value=>`${value}%`,
          });
          input.value='37';input.dispatchEvent(new Event('input'));
          const answer={value:input.value,shown:output.textContent,writes,previews};
          control.destroy();return answer;
        })()
        """
    )

    assert result == {
        "value": "37",
        "shown": "37%",
        "writes": [37],
        "previews": [37],
    }


def test_range_change_commits_one_completed_edit(browser):
    result = browser.evaluate(
        """
        (() => {
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.value='0';const commits=[];
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>0,write:()=>{},preview:()=>{},commit:value=>commits.push(value),
          });
          for(const value of [10,20,30]){input.value=String(value);input.dispatchEvent(new Event('input'))}
          input.dispatchEvent(new Event('change'));
          const answer={commits,shown:output.textContent};control.destroy();return answer;
        })()
        """
    )

    assert result == {"commits": [30], "shown": "30"}


def test_programmatic_sync_reads_state_without_emitting_an_edit(browser):
    result = browser.evaluate(
        """
        (() => {
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.min='-100';input.max='100';input.step='.01';input.value='0';let state=12.5;const calls={write:0,preview:0,commit:0};
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>state,
            write:()=>calls.write++,preview:()=>calls.preview++,commit:()=>calls.commit++,
            format:value=>value.toFixed(1),
          });
          state=-4.25;control.sync();
          const answer={value:input.value,shown:output.textContent,calls};control.destroy();return answer;
        })()
        """
    )

    assert result == {
        "value": "-4.25",
        "shown": "-4.3",
        "calls": {"write": 0, "preview": 0, "commit": 0},
    }


def test_disabled_state_is_reflected_and_blocks_edits(browser):
    result = browser.evaluate(
        """
        (() => {
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.value='3';const calls=[];
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>3,write:()=>calls.push('write'),
            preview:()=>calls.push('preview'),commit:()=>calls.push('commit'),
          });
          control.setDisabled(true);input.value='8';
          input.dispatchEvent(new Event('input'));input.dispatchEvent(new Event('change'));
          const disabled={control:control.disabled,input:input.disabled,output:output.getAttribute('aria-disabled'),calls:[...calls]};
          control.setDisabled(false);
          const enabled={control:control.disabled,input:input.disabled,output:output.hasAttribute('aria-disabled')};
          control.destroy();return {disabled,enabled};
        })()
        """
    )

    assert result == {
        "disabled": {
            "control": True,
            "input": True,
            "output": "true",
            "calls": [],
        },
        "enabled": {"control": False, "input": False, "output": False},
    }


def test_destroy_removes_input_and_change_listeners(browser):
    result = browser.evaluate(
        """
        (() => {
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.value='1';const calls=[];
          const added=[],removed=[],add=input.addEventListener.bind(input),remove=input.removeEventListener.bind(input);
          input.addEventListener=(name,listener,options)=>{added.push(name);add(name,listener,options)};
          input.removeEventListener=(name,listener,options)=>{removed.push(name);remove(name,listener,options)};
          const control=new NkcolorRangeControl.RangeControl({input,output,read:()=>1,write:()=>calls.push('write'),preview:()=>calls.push('preview'),commit:()=>calls.push('commit')});
          control.destroy();control.destroy();input.value='9';input.dispatchEvent(new Event('input'));input.dispatchEvent(new Event('change'));
          return {added,removed,calls,destroyed:control.destroyed};
        })()
        """
    )

    assert result == {
        "added": [
            "input",
            "change",
            "pointerdown",
            "mousedown",
            "pointerup",
            "pointerup",
            "pointercancel",
            "dblclick",
        ],
        "removed": [
            "input",
            "change",
            "pointerdown",
            "mousedown",
            "pointerup",
            "pointerup",
            "pointercancel",
            "dblclick",
        ],
        "calls": [],
        "destroyed": True,
    }


def test_100_event_drag_has_fixed_listeners_and_one_commit(browser):
    result = browser.evaluate(
        """
        (() => {
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.min='0';input.max='100';input.value='0';
          let listeners=0,removed=0,writes=0,previews=0,commits=0;
          const add=input.addEventListener.bind(input),remove=input.removeEventListener.bind(input);
          input.addEventListener=(name,listener,options)=>{listeners++;add(name,listener,options)};
          input.removeEventListener=(name,listener,options)=>{removed++;remove(name,listener,options)};
          const control=new NkcolorRangeControl.RangeControl({input,output,read:()=>0,write:()=>writes++,preview:()=>previews++,commit:()=>commits++});
          for(let index=0;index<100;index++){input.value=String(index%101);input.dispatchEvent(new Event('input'))}
          input.dispatchEvent(new Event('change'));control.destroy();
          return {listeners,removed,writes,previews,commits};
        })()
        """
    )

    assert result == {
        # +1 since 2026-11-06: mousedown stops a double-click from selecting text
        "listeners": 8,
        "removed": 8,
        "writes": 100,
        "previews": 100,
        "commits": 1,
    }


def test_pointer_drag_tracks_release_on_window_without_pointer_capture(browser):
    """Never call setPointerCapture on native <input type='range'>: in Safari,
    capturing the input leaves WebKit's SliderThumbElement stuck in drag mode
    so hovering moves the thumb without a click."""
    result = browser.evaluate(
        """
        (()=>{
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.min='0';input.max='100';input.value='0';document.body.append(input);
          const commits=[],captures=[];
          input.setPointerCapture=id=>{captures.push(['set',id])};
          input.releasePointerCapture=id=>{captures.push(['release',id])};
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>0,write:()=>{},preview:()=>{},commit:value=>commits.push(value),
          });
          input.dispatchEvent(new PointerEvent('pointerdown',{pointerId:7,bubbles:true}));
          input.value='43';input.dispatchEvent(new Event('input'));
          input.dispatchEvent(new Event('change'));
          const during={commits:[...commits],active:control.active};
          // Release outside the slider on window (like dragging off the track).
          window.dispatchEvent(new PointerEvent('pointerup',{pointerId:7,bubbles:true}));
          const after={commits:[...commits],active:control.active};
          control.destroy();input.remove();return{during,after,captures};
        })()
        """
    )

    assert result == {
        "during": {"commits": [], "active": True},
        "after": {"commits": [43], "active": False},
        "captures": [],
    }


def test_sync_does_not_reset_an_active_drag(browser):
    result = browser.evaluate(
        """
        (()=>{
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.value='0';let state=0,captured=null;
          input.setPointerCapture=id=>{captured=id};
          input.hasPointerCapture=id=>captured===id;
          input.releasePointerCapture=id=>{if(captured===id)captured=null};
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>state,write:value=>{state=value},preview:()=>{},commit:()=>{},
          });
          input.dispatchEvent(new PointerEvent('pointerdown',{pointerId:5,button:0}));
          input.value='31';input.dispatchEvent(new Event('input'));
          state=80;control.sync();
          const during={active:control.active,value:input.value,shown:output.textContent};
          input.dispatchEvent(new PointerEvent('pointerup',{pointerId:5,button:0}));
          control.sync();
          const after={active:control.active,value:input.value,shown:output.textContent};
          control.destroy();return{during,after};
        })()
        """
    )

    assert result == {
        "during": {"active": True, "value": "31", "shown": "31"},
        "after": {"active": False, "value": "80", "shown": "80"},
    }


def test_numeric_value_input_sanitizes_clamps_and_commits(browser):
    result = browser.evaluate(
        """
        (()=>{
          const input=document.createElement('input'),output=document.createElement('input');
          input.type='range';input.min='-100';input.max='100';input.step='1';
          output.type='number';let state=0;const events=[];
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>state,write:value=>{state=value;events.push(['write',value])},
            preview:value=>events.push(['preview',value]),commit:value=>events.push(['commit',value]),
            reset:0,
          });
          output.value='37';output.dispatchEvent(new Event('change'));
          const valid={state,slider:input.value,shown:output.value,events:[...events]};
          events.length=0;output.value='999';output.dispatchEvent(new Event('change'));
          const clamped={state,slider:input.value,shown:output.value,events:[...events]};
          events.length=0;output.value='letters';output.dispatchEvent(new Event('change'));
          const invalid={state,slider:input.value,shown:output.value,events:[...events]};
          control.destroy();return{valid,clamped,invalid};
        })()
        """
    )

    assert result == {
        "valid": {
            "state": 37,
            "slider": "37",
            "shown": "37",
            "events": [["write", 37], ["preview", 37], ["commit", 37]],
        },
        "clamped": {
            "state": 100,
            "slider": "100",
            "shown": "100",
            "events": [["write", 100], ["preview", 100], ["commit", 100]],
        },
        "invalid": {
            "state": 100,
            "slider": "100",
            "shown": "100",
            "events": [],
        },
    }


def test_double_click_resets_and_commits_once(browser):
    result = browser.evaluate(
        """
        (()=>{
          const input=document.createElement('input'),output=document.createElement('output');
          input.type='range';input.min='-100';input.max='100';input.value='42';let state=42;
          const events=[];
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>state,write:value=>{state=value;events.push(['write',value])},
            preview:value=>events.push(['preview',value]),commit:value=>events.push(['commit',value]),
            reset:0,
          });
          const event=new MouseEvent('dblclick',{bubbles:true,cancelable:true});
          input.dispatchEvent(event);
          const answer={state,slider:input.value,shown:output.textContent,
            prevented:event.defaultPrevented,events};
          control.destroy();return answer;
        })()
        """
    )

    assert result == {
        "state": 0,
        "slider": "0",
        "shown": "0",
        "prevented": True,
        "events": [["write", 0], ["preview", 0], ["commit", 0]],
    }


def test_a_double_click_on_the_label_resets_the_slider(browser):
    """User direction, 2026-10-29: double-clicking any slider's label resets it."""
    result = browser.evaluate(
        """
        (()=>{
          const label=document.createElement('label'),input=document.createElement('input'),
            output=document.createElement('output');
          input.type='range';input.id='labelResetSlider';input.min='-100';input.max='100';input.value='42';
          label.htmlFor='labelResetSlider';label.textContent='Saturation';
          document.body.append(label,input,output);let state=42;const events=[];
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>state,write:value=>{state=value},
            preview:noop=>{},commit:value=>events.push(['commit',value]),reset:0,
          });
          label.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
          const answer={state,slider:input.value,events};
          control.destroy();state=7;
          label.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
          answer.afterDestroy=state;
          label.remove();input.remove();output.remove();return answer;
        })()
        """
    )

    assert result == {"state": 0, "slider": "0", "events": [["commit", 0]], "afterDestroy": 7}


def test_a_double_click_reset_selects_no_text(browser):
    """User report, 2026-11-06: double-clicking a slider to reset it selected
    text. The second press of a double-click is stopped on the label, and the
    reset clears any selection. On the slider the press is left alone:
    stopping it stops a drag (user report, 2026-11-06), and the slider row
    blocks text selection in CSS."""
    result = browser.evaluate(
        """
        (()=>{
          const label=document.createElement('label'),input=document.createElement('input'),
            output=document.createElement('output');
          input.type='range';input.id='noSelectSlider';input.min='0';input.max='10';input.value='4';
          label.htmlFor='noSelectSlider';label.textContent='Distance';
          document.body.append(label,input,output);let state=4;
          const control=new NkcolorRangeControl.RangeControl({
            input,output,read:()=>state,write:value=>{state=value},preview:()=>{},commit:()=>{},reset:1,
          });
          const press=(target,detail)=>{const event=new MouseEvent('mousedown',{bubbles:true,cancelable:true,detail});
            target.dispatchEvent(event);return event.defaultPrevented};
          const first={input:press(input,1),label:press(label,1)};
          const second={input:press(input,2),label:press(label,2)};
          const range=document.createRange();range.selectNodeContents(label);
          getSelection().removeAllRanges();getSelection().addRange(range);
          input.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
          const answer={first,second,state,selected:getSelection().toString()};
          control.destroy();label.remove();input.remove();output.remove();return answer;
        })()
        """
    )

    assert result == {"first": {"input": False, "label": False}, "second": {"input": False, "label": True},
                      "state": 1, "selected": ""}


def _press(browser, x, y):
    for kind, buttons in (("mousePressed", 1), ("mouseReleased", 0)):
        browser.call("Input.dispatchMouseEvent", {
            "type": kind, "x": x, "y": y, "button": "left", "buttons": buttons, "clickCount": 1,
        })


def _mouse(browser, kind, x, count):
    browser.call("Input.dispatchMouseEvent", {
        "type": kind, "x": x, "y": 107, "button": "left", "buttons": 0 if kind == "mouseReleased" else 1,
        "clickCount": count,
    })


def test_a_quick_second_drag_moves_the_slider_and_does_not_reset_it(browser):
    """User report, 2026-11-06: "preview keeps resetting while i'm dragging".
    A drag that starts within the double-click time is the second click of a
    double-click: it must drag, and the double-click it ends in must not
    reset the slider. A real double-click on the handle still resets."""
    browser.evaluate(
        """
        (() => {
          document.body.style.margin='0';
          const input=document.createElement('input');input.id='dragRange';input.type='range';
          input.min='-100';input.max='100';input.step='1';input.value='0';
          input.style.cssText='position:absolute;left:100px;top:100px;width:200px;height:14px;margin:0;--range-thumb:10px';
          const output=document.createElement('input');output.type='number';document.body.append(input,output);
          let state=0;const commits=[];
          const control=new NkcolorRangeControl.RangeControl({input,output,read:()=>state,
            write:v=>{state=v},preview:()=>{},commit:v=>commits.push(v),reset:0});
          globalThis.dragState=()=>({value:Number(input.value),commits:[...commits]});
          globalThis.dragDone=()=>{control.destroy();input.remove();output.remove()};
        })()
        """
    )

    def drag(x0, x1, count):
        _mouse(browser, "mousePressed", x0, count)
        for x in range(x0, x1 + 1, 5):
            _mouse(browser, "mouseMoved", x, count)
        _mouse(browser, "mouseReleased", x1, count)

    drag(200, 240, 1)
    drag(240, 280, 2)
    dragged = browser.evaluate("dragState()")
    # Handle now near +86: centre x = 105 + 0.93 * 190 = 281.7
    for count in (1, 2):
        _mouse(browser, "mousePressed", 282, count)
        _mouse(browser, "mouseReleased", 282, count)
    clicked = browser.evaluate("dragState()")
    browser.evaluate("dragDone()")

    assert dragged["value"] > 80 and dragged["commits"][-1] == dragged["value"]
    assert clicked["value"] == 0 and clicked["commits"][-1] == 0


def test_a_press_near_the_handle_steps_ten_points_and_commits_once(browser):
    # 2026-10-09 user request: a press within 25 percent of the track width
    # from the handle moves 10 points of a -100 to 100 range toward the press,
    # or the same fraction of any other range. A farther press keeps the
    # browser's jump; a press on the handle starts a drag.
    browser.evaluate(
        """
        (() => {
          document.body.style.margin='0';
          globalThis.stepFixture=(min,max,value)=>{
            document.getElementById('stepRange')?.remove();
            const input=document.createElement('input');input.id='stepRange';input.type='range';
            input.min=String(min);input.max=String(max);input.step='1';input.value=String(value);
            input.style.cssText='position:absolute;left:100px;top:100px;width:200px;height:14px;margin:0;--range-thumb:10px';
            const output=document.createElement('input');output.type='number';document.body.append(input,output);
            const commits=[];let state=value;
            const control=new NkcolorRangeControl.RangeControl({input,output,read:()=>state,
              write:v=>{state=v},preview:()=>{},commit:v=>commits.push(v),reset:0});
            globalThis.stepState=()=>({value:Number(input.value),shown:output.value,commits:[...commits],
              title:input.title,valueTitle:output.title});
            globalThis.stepControl=control;
            return control;
          };
        })()
        """
    )
    # Handle at 0 on -100..100: centre x = 100 + 5 + 0.5 * 190 = 200.
    browser.evaluate("stepFixture(-100,100,0)")
    _press(browser, 230, 107)
    right = browser.evaluate("stepState()")
    _press(browser, 160, 107)
    left = browser.evaluate("stepState()")
    _press(browser, 200, 107)
    on_handle = browser.evaluate("stepState()")
    _press(browser, 290, 107)
    far = browser.evaluate("stepState()")
    browser.evaluate("stepFixture(0,10,0)")
    _press(browser, 140, 107)
    roc = browser.evaluate("stepState()")
    browser.evaluate("stepFixture(0,255,0)")
    _press(browser, 140, 107)
    threshold = browser.evaluate("stepState()")
    browser.evaluate("stepControl.destroy();document.getElementById('stepRange').remove()")

    assert right["value"] == 10 and right["commits"] == [10] and right["shown"] == "10"
    assert left["value"] == 0 and left["commits"] == [10, 0]
    assert on_handle["value"] == 0 and on_handle["commits"] == [10, 0]
    assert far["value"] > 80 and len(far["commits"]) == 3
    assert roc["value"] == 1 and roc["commits"] == [1]
    assert threshold["value"] == 13 and threshold["commits"] == [13]
    # No teaching hover text on sliders (user direction, 2026-10-09).
    assert right["title"] == "" and right["valueTitle"] == ""


def test_shared_row_primitive_builds_one_line_label_track_and_value(browser):
    result = browser.evaluate(
        """
        (() => {
          const {row,label,input,output}=NkcolorRangeControl.createRow(document,
            {id:'rowTest',label:'Red into blue',min:-.5,max:.5,step:'.002',value:0});
          return{row:row.className,children:[...row.children].map(node=>node.localName+'.'+node.className),
            label:[label.htmlFor,label.textContent],input:[input.id,input.type,input.min,input.max,input.step,input.value],
            output:[output.id,output.type,output.getAttribute('aria-label'),output.min,output.max]};
        })()
        """
    )

    assert result == {
        "row": "slider-row",
        "children": ["label.slider-label", "input.", "input.slider-value"],
        "label": ["rowTest", "Red into blue"],
        "input": ["rowTest", "range", "-0.5", "0.5", ".002", "0"],
        "output": ["rowTestValue", "number", "Red into blue value", "-0.5", "0.5"],
    }
