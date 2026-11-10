"""Real-browser checks for saved Edit state ownership."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

MODULE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "saved-edit-state.js"
)


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makeSavedEditState=()=>{
              const identity=()=>[[0,0],[1,1]];
              const defaults=()=>({
                curves:{red:identity(),green:identity(),blue:identity()},
                matrix:[[1,0,0],[0,1,0],[0,0,1]],analysis_rect:null,
                output:{curves:{master:identity(),red:identity(),green:identity(),blue:identity()},
                  brightness:0,lch:{hue:[]}},
                grading_set:{shadows:false,midtones:false,highlights:false},
                cms:true,highlight_recovery:false,
                geometry:{quarter_turns:0,rotation:0,crop:[0,0,1,1],debug_crop:false},
              });
              const state=defaults();
              const controller=new NkcolorSavedEditState.SavedEditState({
                state,defaults,
                cleanGeometry:value=>{const result=JSON.parse(JSON.stringify(value));delete result.debug_crop;return result},
                debugCrop:()=>true,
              });
              return {controller,state,identity};
            };
            """
        )
        yield page


def test_keys_and_snapshots_are_exact_deep_copies(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const {controller,state}=makeSavedEditState();
          state.curves.red=[[0,0],[.4,.3],[1,1]];
          state.output.brightness=.25;
          state.geometry.debug_crop=true;
          const snapshot=controller.snapshot(),frame=controller.frameSnapshot();
          snapshot.output.brightness=.9;snapshot.geometry.crop[0]=.8;
          const encoded=JSON.stringify(frame);
          const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(encoded));
          return {keys:[controller.keyFor({id:'cap'}),controller.keyFor({frame:0}),
              controller.keyFor({frame:3}),controller.keyFor({})],
            frameKeys:Object.keys(frame),frameHasDebug:'debug_crop' in frame.geometry,
            stateBrightness:state.output.brightness,stateCrop:state.geometry.crop,
            digest:[...new Uint8Array(digest)].map(value=>value.toString(16).padStart(2,'0')).join('')};
        })()
        """
    )

    assert result["keys"] == ["capture:cap", "pending-frame:0", "pending-frame:3", None]
    assert result["frameKeys"] == [
        "analysis_rect", "output", "grading_set", "cms", "highlight_recovery",
        "geometry",
    ]
    assert result["frameHasDebug"] is False
    assert result["stateBrightness"] == 0.25
    assert result["stateCrop"] == [0, 0, 1, 1]
    assert result["digest"] == "58eed33b0ede1f8992795c15ef0e8de586c4d4e000a6183fa1d740978ebcf5dd"


def test_restore_keeps_state_identity_and_preserves_fallback_rules(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller,state}=makeSavedEditState(),original=state;
          const curves=state.curves,matrix=state.matrix;
          controller.restore({cms:false,highlight_recovery:true,
            output:{brightness:.4,lch:{hue:[[0,0],[1,1]]}},
            geometry:{rotation:1,crop:[.1,.2,.8,.9]}},true,3);
          const first={same:state===original,curvesSame:state.curves===curves,matrixSame:state.matrix===matrix,
            cms:state.cms,highlight:state.highlight_recovery,brightness:state.output.brightness,
            hue:state.output.lch.hue,geometry:state.geometry};
          controller.restore({geometry:{quarter_turns:2}},true,1);
          return {first,second:{cms:state.cms,turns:state.geometry.quarter_turns,
            debug:state.geometry.debug_crop}};
        })()
        """
    )

    assert result == {
        "first": {
            "same": True,
            "curvesSame": True,
            "matrixSame": True,
            "cms": False,
            "highlight": True,
            "brightness": 0.4,
            "hue": [],
            "geometry": {
                "quarter_turns": 3,
                "rotation": 1,
                "crop": [0.1, 0.2, 0.8, 0.9],
                "debug_crop": True,
            },
        },
        "second": {"cms": True, "turns": 2, "debug": True},
    }


def test_enhancement_and_infrared_dust_survive_saved_edit_round_trip(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller,state}=makeSavedEditState();
          controller.setActive('capture:rgbi');
          state.enhancement={gem:2,roc:6,dee:{enabled:true,shadow:15,highlight:20,threshold:4}};
          state.infrared_dust='fine';
          controller.saveCurrent();
          state.enhancement={gem:0,roc:0,dee:{enabled:false,shadow:0,highlight:0,threshold:0}};
          state.infrared_dust='off';
          controller.restore(controller.read('capture:rgbi'),true,0);
          return {enhancement:state.enhancement,infraredDust:state.infrared_dust};
        })()
        """
    )

    assert result == {
        "enhancement": {
            "gem": 2,
            "roc": 6,
            "dee": {"enabled": True, "shadow": 15, "highlight": 20, "threshold": 4},
        },
        "infraredDust": "fine",
    }


def test_save_batch_replace_and_reads_do_not_share_persisted_objects(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller,state}=makeSavedEditState();
          controller.setActive('capture:a');
          controller.setSelection(['capture:b','capture:c'],true);
          state.output.brightness=.3;
          const committed=controller.commitBatch();
          const firstRead=controller.read('capture:b');firstRead.output.brightness=.9;
          const afterRead=controller.read('capture:b').output.brightness;
          const changed=controller.read('capture:b');changed.geometry.rotation=8;
          controller.write('capture:b',changed);
          const independent=controller.read('capture:c').geometry.rotation;
          state.output.brightness=.6;
          const afterState=controller.read('capture:a').output.brightness;
          const replacement={'capture:z':{output:{brightness:.7}}};
          controller.replaceAll(replacement);replacement['capture:z'].output.brightness=.1;
          const afterReplace=controller.read('capture:z').output.brightness;
          controller.setActive(null);
          return {committed,afterRead,independent,afterState,afterReplace,
            noActive:controller.saveCurrent(),saved:controller.serializeFrameEdits()};
        })()
        """
    )

    assert result == {
        "committed": True,
        "afterRead": 0.3,
        "independent": 0,
        "afterState": 0.3,
        "afterReplace": 0.7,
        "noActive": False,
        "saved": {"capture:z": {"output": {"brightness": 0.7}}},
    }


def test_geometry_commits_report_changes_and_strip_shared_fields(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller}=makeSavedEditState();
          controller.replaceAll({
            'capture:a':{geometry:{quarter_turns:0,rotation:0,crop:[0,0,1,1]},
              curves:{red:[[0,0],[1,1]]},matrix:[[2,0,0],[0,1,0],[0,0,1]]},
            'capture:b':{geometry:{quarter_turns:0,rotation:0,crop:[0,0,1,1]}},
          });
          const supplied={quarter_turns:0,rotation:2,crop:[.1,.1,.9,.9],debug_crop:true};
          const changed=controller.commitGeometries([
            {key:'capture:a',geometry:{quarter_turns:0,rotation:0,crop:[0,0,1,1]}},
            {key:'capture:b',geometry:supplied},
          ]);
          supplied.crop[0]=.8;
          const saved=controller.serializeFrameEdits();
          const missing=controller.geometry('capture:missing');
          return {changed,saved,missing};
        })()
        """
    )

    assert result["changed"] == ["capture:b"]
    assert "curves" not in result["saved"]["capture:a"]
    assert "matrix" not in result["saved"]["capture:a"]
    assert result["saved"]["capture:b"]["geometry"] == {
        "quarter_turns": 0,
        "rotation": 2,
        "crop": [0.1, 0.1, 0.9, 0.9],
    }
    assert result["missing"] == {
        "quarter_turns": 0,
        "rotation": 0,
        "crop": [0, 0, 1, 1],
        "debug_crop": False,
    }


def test_document_restore_copies_shared_edit_and_reports_density_change(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller,state}=makeSavedEditState(),original=state;
          const saved={curves:{red:[[0,0],[.3,.2],[1,1]]},matrix:[[1,.1,0],[0,1,0],[0,0,1]],
            output:{brightness:.5,lch:{hue:[[0,0],[1,1]]}},cms:false,
            geometry:{quarter_turns:2,rotation:4,crop:[0,0,1,1]},highlight_recovery:true};
          const changed=controller.restoreDocument(saved);saved.curves.red[1][1]=.9;
          const unchanged=controller.restoreDocument(controller.snapshot());
          return {changed,unchanged,same:state===original,red:state.curves.red,
            hue:state.output.lch.hue,cms:state.cms,highlight:state.highlight_recovery,
            debug:state.geometry.debug_crop};
        })()
        """
    )

    assert result == {
        "changed": True,
        "unchanged": False,
        "same": True,
        "red": [[0, 0], [0.3, 0.2], [1, 1]],
        "hue": [],
        "cms": False,
        "highlight": True,
        "debug": True,
    }


def test_a_color_commit_never_puts_back_an_older_crop(browser):
    """Reported defect: Auto black shortly after a crop reset the crop.

    A shared-state answer that started before the crop commit can put the old
    crop back into the working state. A color commit and the shared-state
    snapshot must still keep the committed crop.
    """
    result = browser.evaluate(
        """
        (async()=>{
          const {controller,state}=makeSavedEditState();
          controller.setActive('capture:a');
          controller.commitBatch();
          controller.commitGeometries([{key:'capture:a',geometry:{quarter_turns:0,rotation:0,crop:[.1,.2,.8,.9]}}]);
          const liveAfterCommit=JSON.parse(JSON.stringify(state.geometry.crop));
          // a late answer restores the old crop into the working state
          state.geometry.crop=[0,0,1,1];
          // Auto black: a color change and its commit
          state.output.curves.red[0]=[.05,0];
          controller.commitBatch();
          const snapshot=controller.snapshot();
          return {
            liveAfterCommit,
            stored:controller.read('capture:a').geometry.crop,
            document:snapshot.geometry.crop,
            color:controller.read('capture:a').output.curves.red[0],
          };
        })()
        """
    )

    assert result == {
        "liveAfterCommit": [0.1, 0.2, 0.8, 0.9],
        "stored": [0.1, 0.2, 0.8, 0.9],
        "document": [0.1, 0.2, 0.8, 0.9],
        "color": [0.05, 0],
    }


def test_a_batch_color_edit_keeps_each_frames_own_crop(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const {controller,state}=makeSavedEditState();
          controller.commitGeometries([
            {key:'capture:a',geometry:{quarter_turns:0,rotation:0,crop:[.1,.1,.9,.9]}},
            {key:'capture:b',geometry:{quarter_turns:1,rotation:0,crop:[.2,.3,.7,.8]}},
          ]);
          controller.setActive('capture:a');
          controller.setSelection(['capture:a','capture:b'], true);
          state.output.brightness=.25;
          controller.commitBatch();
          return {
            a:controller.read('capture:a').geometry,
            b:controller.read('capture:b').geometry,
            bBrightness:controller.read('capture:b').output.brightness,
          };
        })()
        """
    )

    assert result["a"]["crop"] == [0.1, 0.1, 0.9, 0.9]
    assert result["b"] == {"quarter_turns": 1, "rotation": 0, "crop": [0.2, 0.3, 0.7, 0.8]}
    assert result["bBrightness"] == 0.25


def test_a_shared_document_keeps_the_open_frames_own_edits(browser):
    """User report 2026-10-30: a shared document (another page's open frame,
    or a restarted server with no frame fields) replaced the open frame's
    live edits, and the next save wrote them over that frame."""
    result = browser.evaluate(
        """
        (()=>{
          const {controller,state}=makeSavedEditState();
          const own={output:{brightness:.4,lch:{hue:[]}},highlight_recovery:true,cms:false,
            geometry:{quarter_turns:1,rotation:2,crop:[.1,.1,.9,.9]}};
          controller.replaceAll({'capture:a':own});
          controller.setActive('capture:a');
          controller.restore(controller.read('capture:a'),true,0);
          // A restarted server keeps only the roll's shared fields.
          const restarted={curves:{red:[[0,0],[.4,.5],[1,1]]},matrix:[[1,0,0],[0,1,0],[0,0,1]]};
          controller.restoreDocument(restarted);
          controller.saveCurrent();
          const afterRestart={red:state.curves.red,brightness:state.output.brightness,
            highlight:state.highlight_recovery,cms:state.cms,turns:state.geometry.quarter_turns,
            saved:controller.read('capture:a').output.brightness};
          // Another page saved while it had frame b open.
          controller.replaceAll({'capture:a':{...own,output:{brightness:.6,lch:{hue:[]}}},
            'capture:b':{output:{brightness:-.3,lch:{hue:[]}}}});
          controller.restoreDocument({...restarted,output:{brightness:-.3,lch:{hue:[]}},
            highlight_recovery:false,cms:true,geometry:{quarter_turns:0,rotation:0,crop:[0,0,1,1]}});
          const otherPage={brightness:state.output.brightness,highlight:state.highlight_recovery,
            turns:state.geometry.quarter_turns,rotation:state.geometry.rotation};
          return {afterRestart,otherPage};
        })()
        """
    )

    assert result == {
        "afterRestart": {
            "red": [[0, 0], [0.4, 0.5], [1, 1]],
            "brightness": 0.4,
            "highlight": True,
            "cms": False,
            "turns": 1,
            "saved": 0.4,
        },
        "otherPage": {"brightness": 0.6, "highlight": True, "turns": 1, "rotation": 2},
    }


def test_activate_saves_the_old_frame_and_brings_in_the_new_one(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller,state}=makeSavedEditState();
          controller.replaceAll({'capture:b':{output:{brightness:.7,lch:{hue:[]}},highlight_recovery:true}});
          controller.setActive('capture:a');
          state.output.brightness=.2;
          const same=controller.activate({id:'a'},true,0);
          const changed=controller.activate({id:'b'},true,2);
          const answer={same,changed,key:controller.activeKey,brightness:state.output.brightness,
            highlight:state.highlight_recovery,turns:state.geometry.quarter_turns,
            savedA:controller.read('capture:a').output.brightness};
          return answer;
        })()
        """
    )

    assert result == {
        "same": False,
        "changed": True,
        "key": "capture:b",
        "brightness": 0.7,
        "highlight": True,
        "turns": 2,
        "savedA": 0.2,
    }


def test_each_frame_keeps_its_own_ls5000_black_choice(browser):
    """User request, 2026-11-10: a frame with a saved choice keeps it; a frame
    without one takes the default edit's value (the Defaults preference)."""
    result = browser.evaluate(
        """
        (()=>{
          const identity=()=>[[0,0],[1,1]];
          const defaults=()=>({
            curves:{red:identity(),green:identity(),blue:identity()},
            matrix:[[1,0,0],[0,1,0],[0,0,1]],analysis_rect:null,
            output:{curves:{master:identity()},brightness:0,lch:{hue:[]}},
            cms:true,highlight_recovery:false,ls5000_black:{clip:true,channel_mix:false},
            geometry:{quarter_turns:0,rotation:0,crop:[0,0,1,1],debug_crop:false},
          });
          const state=defaults();
          const controller=new NkcolorSavedEditState.SavedEditState({
            state,defaults,cleanGeometry:value=>value,
            frameEdits:{'capture:saved':{ls5000_black:{clip:false,channel_mix:true}}},
          });
          controller.activate({id:'saved'},true);
          const saved=JSON.parse(JSON.stringify(state.ls5000_black));
          state.ls5000_black={clip:true,channel_mix:true};
          controller.commitBatch();
          const snapshot=controller.frameSnapshot().ls5000_black;
          controller.activate({id:'new'},true);
          const fresh=JSON.parse(JSON.stringify(state.ls5000_black));
          controller.activate({id:'saved'},true);
          return {saved,snapshot,fresh,back:state.ls5000_black,
            stored:controller.serializeFrameEdits()['capture:saved'].ls5000_black};
        })()
        """
    )

    assert result["saved"] == {"clip": False, "channel_mix": True}
    assert result["snapshot"] == {"clip": True, "channel_mix": True}
    assert result["fresh"] == {"clip": True, "channel_mix": False}
    assert result["back"] == {"clip": True, "channel_mix": True}
    assert result["stored"] == {"clip": True, "channel_mix": True}
