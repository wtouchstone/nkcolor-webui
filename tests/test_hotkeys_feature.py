"""Real-browser checks for the configurable keyboard shortcuts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "hotkeys.js"


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-hotkeys-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            r"""
            globalThis.makeHotkeys=(options={})=>{
              document.body.replaceChildren();
              const field=document.createElement('input');
              field.id='field';document.body.append(field);
              const runs=[];
              let editOpen=options.edit===undefined?true:options.edit;
              let colorOpen=options.color===undefined?true:options.color;
              const actions=globalThis.NkcolorHotkeysFeature.HOTKEY_CATALOG.map(([id])=>(
                {id,run:()=>runs.push(id)}));
              const feature=new globalThis.NkcolorHotkeysFeature.HotkeysFeature({
                target:window,actions,
                contexts:{edit:()=>editOpen,color:()=>colorOpen},
              });
              feature.bind();
              const press=(key,extra={},target=window)=>{
                const event=new KeyboardEvent('keydown',
                  {key,bubbles:true,cancelable:true,...extra});
                target.dispatchEvent(event);
                return event.defaultPrevented;
              };
              return {feature,runs,press,field,
                setEdit:value=>{editOpen=value},setColor:value=>{colorOpen=value}};
            };
            """
        )
        yield page


def test_default_shortcuts_run_their_actions(browser):
    result = browser.evaluate(
        """
        (()=>{
          const state=makeHotkeys();
          const prevented=[state.press('c'),state.press('1',{ctrlKey:true}),
            state.press('`',{ctrlKey:true}),state.press('f'),state.press('b')];
          state.feature.dispose();
          return {runs:state.runs,prevented};
        })()
        """
    )

    assert result["runs"] == ["crop-rotate", "curve-red", "curve-rgb", "zoom-fit", "background-cycle"]
    assert result["prevented"] == [True, True, True, True, True]


def test_a_closed_color_section_keeps_the_curve_shortcuts_quiet(browser):
    result = browser.evaluate(
        """
        (()=>{
          const state=makeHotkeys({color:false});
          state.press('2',{ctrlKey:true});
          state.press('c');
          state.setColor(true);
          state.press('2',{ctrlKey:true});
          state.feature.dispose();
          return state.runs;
        })()
        """
    )

    assert result == ["crop-rotate", "curve-green"]


def test_a_closed_edit_workspace_keeps_the_image_shortcuts_quiet(browser):
    result = browser.evaluate(
        """
        (()=>{
          const state=makeHotkeys({edit:false,color:false});
          state.press('c');state.press('d');state.press('1',{altKey:true});
          state.feature.dispose();
          return state.runs;
        })()
        """
    )

    assert result == ["tab-scan"]


def test_typing_in_a_field_keeps_plain_shortcuts_quiet(browser):
    result = browser.evaluate(
        """
        (()=>{
          const state=makeHotkeys();
          state.press('c',{},state.field);
          state.press('1',{ctrlKey:true},state.field);
          state.feature.dispose();
          return state.runs;
        })()
        """
    )

    assert result == ["curve-red"]


def test_a_saved_change_replaces_one_default_and_keeps_the_others(browser):
    result = browser.evaluate(
        """
        (()=>{
          const state=makeHotkeys();
          state.feature.apply({hotkeys:{'crop-rotate':'shift+k','zoom-fit':''}});
          const chords=state.feature.chords;
          state.press('c');state.press('k',{shiftKey:true});state.press('f');state.press('z');
          state.feature.dispose();
          return {runs:state.runs,cropChord:chords['crop-rotate'],
            fitChord:chords['zoom-fit'],zoomChord:chords['zoom-100']};
        })()
        """
    )

    assert result["runs"] == ["crop-rotate", "zoom-100"]
    assert result["cropChord"] == "shift+k"
    assert result["fitChord"] == ""
    assert result["zoomChord"] == "z"


def test_chord_text_reads_back_for_the_preferences_dialog(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {chordFor,chordLabel}=globalThis.NkcolorHotkeysFeature;
          const make=(key,extra)=>chordFor(new KeyboardEvent('keydown',{key,...extra}));
          return {
            plain:make('C',{}),
            control:make('`',{ctrlKey:true}),
            modifierOnly:make('Shift',{shiftKey:true}),
            labels:[chordLabel('ctrl+backquote'),chordLabel('shift+k'),chordLabel('')],
          };
        })()
        """
    )

    assert result == {
        "plain": "c",
        "control": "ctrl+backquote",
        "modifierOnly": "",
        "labels": ["Ctrl + `", "Shift + K", "None"],
    }
