"""The shortcuts must drive the real page, not only the isolated feature."""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        yield page


def test_shortcuts_drive_the_open_edit_workspace(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const item={id:'hotkey-a',name:'A',process:'ready',cache_ready:true,
            nikon_available:true,frame_rotation:0};
          workspaceState.setLibrary([item]);libraryItems=workspaceState.getProject().library;
          editWorkspace.hydrate({available:true,activeId:item.id,libraryItems},{render:false});
          await shellFeature.activate('edit');
          const press=(key,extra={})=>{
            const event=new KeyboardEvent('keydown',{key,bubbles:true,cancelable:true,...extra});
            window.dispatchEvent(event);return event.defaultPrevented};
          const out={tab:shellFeature.activeTab,cropBefore:$('geometrySection').open};
          out.cPrevented=press('c');
          out.cropAfter=$('geometrySection').open;
          press('c');
          out.cropBack=$('geometrySection').open;
          $('colorSection').open=true;
          out.channelBefore=$('toneCurveChannel').value;
          press('1',{ctrlKey:true});out.channelRed=$('toneCurveChannel').value;
          press('2',{ctrlKey:true});out.channelGreen=$('toneCurveChannel').value;
          press('3',{ctrlKey:true});out.channelBlue=$('toneCurveChannel').value;
          press('`',{ctrlKey:true});out.channelRgb=$('toneCurveChannel').value;
          $('colorSection').open=false;
          press('1',{ctrlKey:true});out.channelAfterClose=$('toneCurveChannel').value;
          out.background=[editViewportFeature.background];
          press('b');out.background.push(editViewportFeature.background);
          press('4',{altKey:true});out.tabAfter=shellFeature.activeTab;
          await shellFeature.activate('edit');
          return out;
        })()
        """
    )

    assert result["tab"] == "edit"
    assert [result["cropBefore"], result["cropAfter"], result["cropBack"]] == [False, True, False]
    assert result["cPrevented"] is True
    assert result["channelBefore"] == "master"
    assert result["channelRed"] == "red"
    assert result["channelGreen"] == "green"
    assert result["channelBlue"] == "blue"
    assert result["channelRgb"] == "master"
    # A closed Color section keeps the curve shortcut quiet.
    assert result["channelAfterClose"] == "master"
    assert result["background"] == ["black", "dark"]
    assert result["tabAfter"] == "export"


def test_preferences_shows_the_shortcut_list_and_the_open_zoom_choice(browser):
    result = browser.evaluate(
        """
        (()=>{
          preferencesFeature.render();
          const rows=[...$('preferenceHotkeyList').children];
          return {
            count:rows.length,
            first:rows[0].dataset.hotkeyId,
            firstChord:rows[0].dataset.hotkeyChord,
            crop:rows.find(row=>row.dataset.hotkeyId==='crop-rotate')?.dataset.hotkeyChord,
            openZoom:$('preferenceOpenZoom')?.value,
            saved:workspaceState.getPreferences().openZoom,
          };
        })()
        """
    )

    assert result["count"] == 15
    assert result["first"] == "tab-scan"
    assert result["firstChord"] == "alt+1"
    assert result["crop"] == "c"
    assert result["openZoom"] == "buffer"
    assert result["saved"] == "buffer"


def test_a_saved_shortcut_change_reaches_the_running_page(browser):
    result = browser.evaluate(
        """
        (async()=>{
          await shellFeature.activate('edit');
          const item={id:'hotkey-b',name:'B',process:'ready',cache_ready:true,
            nikon_available:true,frame_rotation:0};
          workspaceState.setLibrary([item]);libraryItems=workspaceState.getProject().library;
          editWorkspace.hydrate({available:true,activeId:item.id,libraryItems},{render:false});
          const press=key=>{
            const event=new KeyboardEvent('keydown',{key,bubbles:true,cancelable:true});
            window.dispatchEvent(event);return event.defaultPrevented};
          const saved=workspaceState.getPreferences();
          preferencesFeature.apply({...saved,hotkeys:{'crop-rotate':'k'}});
          hotkeysFeature.apply({...saved,hotkeys:{'crop-rotate':'k'}});
          $('geometrySection').open=false;
          const oldKey=press('c');
          const oldOpen=$('geometrySection').open;
          press('k');
          const newOpen=$('geometrySection').open;
          $('geometrySection').open=false;
          hotkeysFeature.apply(saved);
          return {oldKey,oldOpen,newOpen};
        })()
        """
    )

    assert result["oldKey"] is False
    assert result["oldOpen"] is False
    assert result["newOpen"] is True
