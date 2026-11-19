"""Real-browser behavior checks for the Preferences feature module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


PREFERENCES = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "preferences.js"
)

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    source = (PREFERENCES.parents[1] / "glyphs.js").read_text() + "\n" + PREFERENCES.read_text()
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(source)})")
        yield page


def test_normalization_clamps_preview_filters_ids_and_removes_old_memory_limit(browser):
    result = browser.evaluate(
        """
        (() => {
          const {normalizePreferences, orderedModuleIds} =
            globalThis.NkcolorPreferencesFeature;
          const defaults = {
            editPreviewPixels: 1800,
            memoryLimitMb: 1024,
            modules: ['histogram', 'crop', 'curves'],
            quickActions: ['left', 'right'],
          };
          const value = {
            editPreviewPixels: '99999',
            memoryLimitMb: '-5',
            modules: ['curves', 'curves', 'missing', 'histogram'],
            quickActions: ['right', 'missing', 'right'],
            future: {enabled: true},
          };
          const before = JSON.stringify(value);
          const normalized = normalizePreferences(value, {
            defaults,
            modules: [['histogram', 'Histogram'], ['crop', 'Crop'], ['curves', 'Curves']],
            quickActions: [['left', 'Left'], ['right', 'Right']],
          });
          return {
            normalized,
            order: orderedModuleIds(normalized, [
              ['histogram', 'Histogram'], ['crop', 'Crop'], ['curves', 'Curves'],
            ]),
            unchanged: JSON.stringify(value) === before,
          };
        })()
        """
    )

    assert result == {
        "normalized": {
            "defaults": {"highlightRecovery": False, "bandingCorrection": True, "ls5000BlackClip": False, "ls5000ChannelMix": False},
        "experimental": {"precalibration": False},
            "experimental": {"precalibration": False},
            "editPreviewPixels": 2400,
            "openZoom": "buffer",
            "showHistogram": True,
            "histogramScale": "log",
            "hotkeys": {},
            "modules": ["curves", "histogram"],
            "quickActions": ["right"],
            "future": {"enabled": True},
        },
        "order": ["curves", "histogram", "crop"],
        "unchanged": True,
    }


def test_open_renders_current_values_and_complete_module_order(browser):
    result = browser.evaluate(
        """
        (() => {
          const {PreferencesFeature} = globalThis.NkcolorPreferencesFeature;
          const make = tag => document.createElement(tag);
          const elements = {
            dialog: make('dialog'),
            fileMenu: make('div'),
            previewPixels: make('select'),
            memoryMb: make('input'),
            memorySummary: make('p'),
            moduleList: make('div'),
            quickList: make('div'),
            saveButton: make('button'),
          };
          for (const value of ['600', '1000', '1800', '2400']) {
            const option = make('option');
            option.value = value;
            elements.previewPixels.append(option);
          }
          let opened = 0;
          elements.dialog.showModal = () => { opened += 1; };
          elements.fileMenu.className = 'file-menu-popup';
          const feature = new PreferencesFeature({
            elements,
            defaults: {
              editPreviewPixels: 1800, memoryLimitMb: 1024,
              modules: ['histogram', 'crop', 'curves'],
              quickActions: ['left', 'right'],
            },
            modules: [['histogram', 'Histogram'], ['crop', 'Crop'], ['curves', 'Curves']],
            quickActions: [['left', 'Rotate left'], ['right', 'Rotate right']],
            onSave: () => {},
          });
          const openedValue = feature.open({
            editPreviewPixels: 1000,
            memoryLimitMb: 512,
            modules: ['curves', 'histogram'],
            quickActions: ['right'],
          });
          const rows = list => [...list.children].map(row => ({
            id: row.dataset.preferenceId,
            label: row.querySelector('label').textContent,
            checked: row.querySelector('input').checked,
            buttons: row.querySelectorAll('button').length,
          }));
          const answer = {
            opened,
            menuHidden: elements.fileMenu.classList.contains('hidden'),
            previewPixels: elements.previewPixels.value,
            memoryMb: elements.memoryMb.value,
            summary: elements.memorySummary.textContent,
            modules: rows(elements.moduleList),
            quick: rows(elements.quickList),
            openedValue,
          };
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result == {
        "opened": 1,
        "menuHidden": True,
        "previewPixels": "1000",
            "memoryMb": "",
            "summary": "",
        "modules": [
            {"id": "curves", "label": "Curves", "checked": True, "buttons": 2},
            {"id": "histogram", "label": "Histogram", "checked": True, "buttons": 2},
            {"id": "crop", "label": "Crop", "checked": False, "buttons": 2},
        ],
        "quick": [
            {"id": "left", "label": "Rotate left", "checked": False, "buttons": 0},
            {"id": "right", "label": "Rotate right", "checked": True, "buttons": 0},
        ],
        "openedValue": {
            "defaults": {"highlightRecovery": False, "bandingCorrection": True, "ls5000BlackClip": False, "ls5000ChannelMix": False},
        "experimental": {"precalibration": False},
            "experimental": {"precalibration": False},
            "editPreviewPixels": 1000,
            "openZoom": "buffer",
            "showHistogram": True,
            "histogramScale": "log",
            "hotkeys": {},
            "modules": ["curves", "histogram"],
            "quickActions": ["right"],
        },
    }


def test_row_moves_and_save_preserve_visible_order_without_old_memory_limit(browser):
    result = browser.evaluate(
        """
        (() => {
          const {PreferencesFeature} = globalThis.NkcolorPreferencesFeature;
          const make = tag => document.createElement(tag);
          const elements = {
            dialog: make('dialog'),
            fileMenu: null,
            previewPixels: make('input'),
            memoryMb: make('input'),
            memorySummary: make('p'),
            moduleList: make('div'),
            quickList: make('div'),
            saveButton: make('button'),
          };
          let closed = 0;
          elements.dialog.showModal = () => {};
          elements.dialog.close = () => { closed += 1; };
          const saved = [];
          const feature = new PreferencesFeature({
            elements,
            defaults: {
              editPreviewPixels: 1800, memoryLimitMb: 1024,
              modules: ['histogram', 'crop', 'curves'], quickActions: ['left'],
            },
            modules: [['histogram', 'Histogram'], ['crop', 'Crop'], ['curves', 'Curves']],
            quickActions: [['left', 'Rotate left'], ['auto-black', 'Auto black']],
            onSave: value => saved.push(value),
          });
          feature.open({
            editPreviewPixels: 1800, memoryLimitMb: 1024,
            modules: ['histogram', 'curves'], quickActions: ['left'],
          });
          const histogram = elements.moduleList.querySelector('[data-preference-id="histogram"]');
          histogram.querySelectorAll('button')[1].click();
          histogram.querySelector('input').checked = false;
          elements.moduleList.querySelector('[data-preference-id="crop"] input').checked = true;
          elements.quickList.querySelector('[data-preference-id="auto-black"] input').checked = true;
          elements.previewPixels.value = '600';
          elements.memoryMb.value = '768';
          elements.memoryMb.dispatchEvent(new Event('input'));
          const liveSummary = elements.memorySummary.textContent;
          elements.saveButton.click();
          const current = feature.preferences;
          feature.dispose();
          elements.memoryMb.value = '4096';
          elements.memoryMb.dispatchEvent(new Event('input'));
          elements.saveButton.click();
          return {saved, current, closed, liveSummary, summaryAfterDispose: elements.memorySummary.textContent};
        })()
        """
    )

    expected = {
        "defaults": {"highlightRecovery": False, "bandingCorrection": True, "ls5000BlackClip": False, "ls5000ChannelMix": False},
        "experimental": {"precalibration": False},
        "editPreviewPixels": 600,
        "openZoom": "buffer",
        "showHistogram": True,
        "histogramScale": "log",
        "hotkeys": {},
        "modules": ["curves", "crop"],
        "quickActions": ["left", "auto-black"],
    }
    assert result == {
        "saved": [expected],
        "current": expected,
        "closed": 1,
        "liveSummary": "",
        "summaryAfterDispose": "",
    }


def test_real_catalog_keeps_the_histogram_first_then_quick_actions_then_modules(browser):
    """User direction, 2026-11-04: the main histogram "ALWAYS ALWAYS ALWAYS sits at the top of the bar"."""
    result = browser.evaluate(
        """
        (() => {
          const api = globalThis.NkcolorPreferencesFeature;
          const catalog = api.DEFAULT_MODULES.map(entry => entry[0]);
          const make = (tag, module, id) => {
            const element = document.createElement(tag);
            if (module) element.dataset.controlModule = module;
            if (id) element.id = id;
            return element;
          };
          const editPanel = make('div');
          const quick = make('div');
          const histogram = make('section');
          const inversion = make('details');
          const geometry = make('details', 'crop-rotate');
          const color = make('div');
          const curves = make('details', 'curves');
          const output = make('section', 'output');
          color.append(curves);
          editPanel.append(quick, inversion, histogram, geometry, color, output);
          const elements = {
            dialog: make('dialog'),
            fileMenu: null,
            previewPixels: make('select'),
            moduleList: make('div'),
            quickList: make('div'),
            saveButton: make('button'),
            editPanel,
            quickActionsHost: quick,
            histogram,
            colorSection: color,
            moduleRoots: [geometry, color, curves, output],
            topModuleRoots: [geometry, color, output],
          };
          const feature = new api.PreferencesFeature({
            elements,
            defaults: api.DEFAULTS,
            modules: api.DEFAULT_MODULES,
            quickActions: api.DEFAULT_QUICK_ACTIONS,
            quickActionSpecs: [],
            onSave: () => {},
          });
          feature.apply({
            editPreviewPixels: 1800,
            modules: [
              'output', 'crop-rotate', 'curves',
              'color-balance', 'lch', 'basic-adjustments', 'color-grading',
              'output',
            ],
            quickActions: [],
          });
          const top = [...editPanel.children].map(element => (
            element.dataset.controlModule
              || (element === quick ? 'quick' : element === histogram ? 'histogram' : element === inversion ? 'inversion' : '?')
          ));
          const nested = [...color.children].map(element => element.dataset.controlModule);
          feature.dispose();
          return {catalog, top, nested};
        })()
        """
    )

    assert "enhancement" not in result["catalog"]
    assert "histogram" not in result["catalog"]
    assert result["top"] == ["histogram", "quick", "inversion", "output", "crop-rotate", "?"]
    assert result["nested"] == ["curves"]


def test_constructor_rejects_incomplete_dependencies(browser):
    result = browser.evaluate(
        """
        (() => {
          const {PreferencesFeature} = globalThis.NkcolorPreferencesFeature;
          try {
            new PreferencesFeature({elements: {}, modules: [], quickActions: [], onSave() {}});
          } catch (error) {
            return {name: error.name, message: error.message};
          }
          return null;
        })()
        """
    )

    assert result == {
        "name": "TypeError",
        "message": "PreferencesFeature needs the dialog element.",
    }


def test_apply_owns_stable_layout_quick_actions_open_buttons_and_cleanup(browser):
    result = browser.evaluate(
        """
        (async()=>{
          document.body.replaceChildren();
          const make=(tag,id='')=>{const element=document.createElement(tag);element.id=id;return element};
          const dialog=make('dialog'),fileMenu=make('div'),previewPixels=make('input'),
            memoryMb=make('input'),memorySummary=make('p'),moduleList=make('div'),
            quickList=make('div'),saveButton=make('button'),openOne=make('button'),openTwo=make('button'),
            editPanel=make('aside'),quickActionsHost=make('section','quick-actions'),
            histogram=make('section','histogram'),geometry=make('section','geometry'),
            color=make('section','color'),curves=make('div','curves'),balance=make('div','balance'),
            basic=make('div','basic'),lch=make('div','lch'),grading=make('div','grading'),
            output=make('section','output');
          for(const [element,id] of [[histogram,'histogram'],[geometry,'crop-rotate'],
            [curves,'curves'],[balance,'color-balance'],[basic,'basic-adjustments'],
            [lch,'lch'],[grading,'color-grading'],[output,'output']])element.dataset.controlModule=id;
          color.append(curves,balance,basic,lch,grading);editPanel.append(histogram,geometry,color,output);
          editPanel.style.cssText='height:40px;overflow:auto';output.style.height='400px';
          document.body.append(openOne,openTwo,fileMenu,editPanel,dialog);
          let opens=0,available=false;dialog.showModal=()=>{opens++};dialog.close=()=>{};
          const actions=[],memory=[];
          const feature=new NkcolorPreferencesFeature.PreferencesFeature({
            elements:{dialog,fileMenu,previewPixels,memoryMb,memorySummary,moduleList,quickList,
              saveButton,openButtons:[openOne,openTwo],editPanel,quickActionsHost,colorSection:color,
              moduleRoots:[histogram,geometry,curves,balance,basic,lch,grading,output],
              topModuleRoots:[histogram,geometry,color,output]},
            defaults:{editPreviewPixels:1800,memoryLimitMb:1024,
              modules:['histogram','crop-rotate','curves','color-balance','lch','basic-adjustments','color-grading','output'],
              quickActions:['rotate-ccw','rotate-cw','auto-black']},
            modules:[['histogram','Histogram'],['crop-rotate','Crop'],['curves','Curves'],
              ['color-balance','Balance'],['lch','LCH'],['basic-adjustments','Basic'],
              ['color-grading','Grading'],['output','Output']],
            quickActions:[['rotate-ccw','Rotate counterclockwise'],['rotate-cw','Rotate clockwise'],['auto-black','Auto black']],
            quickActionSpecs:[
              {id:'rotate-ccw',glyph:'rotateLeft',title:'Rotate counterclockwise',run:()=>actions.push('ccw')},
              {id:'rotate-cw',glyph:'rotateRight',title:'Rotate clockwise',run:()=>actions.push('cw')},
              {id:'auto-black',label:'Auto black',title:'Set all channel black points from the active crop',run:()=>actions.push('black')},
            ],
            isAvailable:()=>available,
            onMemoryLimit:value=>memory.push(value),
          });
          editPanel.scrollTop=29;
          const value={editPreviewPixels:1000,memoryLimitMb:512,
            modules:['lch','histogram','output'],quickActions:['rotate-cw','auto-black']};
          feature.apply(value);
          const nodes=[histogram,geometry,color,curves,balance,basic,lch,grading,output];
          const quickNodes=[...quickActionsHost.children];
          const first={scroll:editPanel.scrollTop,
            top:[...editPanel.children].map(item=>item.id),nested:[...color.children].map(item=>item.id),
            hidden:Object.fromEntries(nodes.filter(item=>item.dataset.controlModule)
              .map(item=>[item.id,item.classList.contains('module-hidden')])),
            quick:quickNodes.map(item=>({id:item.dataset.quickAction,title:item.title,
              label:item.textContent,disabled:item.disabled,glyph:item.dataset.glyph||''}))};
          feature.apply(value);
          const stable={host:editPanel.firstElementChild===quickActionsHost,
            modules:nodes.every(item=>document.getElementById(item.id)===item),
            quick:quickNodes.every((item,index)=>quickActionsHost.children[index]===item),
            scroll:editPanel.scrollTop};
          openOne.click();openTwo.click();
          available=true;feature.apply(value);quickActionsHost.children[0].click();quickActionsHost.children[1].click();
          const snapshot=JSON.stringify(first);
          const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(snapshot));
          feature.dispose();openOne.click();openTwo.click();quickActionsHost.children[0].click();
          return {first,stable,opens,actions,memory,digest:[...new Uint8Array(digest)]
            .map(number=>number.toString(16).padStart(2,'0')).join('')};
        })()
        """
    )

    assert result["first"]["scroll"] == 29
    assert result["first"]["top"] == ["quick-actions", "color", "histogram", "output", "geometry"]
    assert result["first"]["nested"] == ["lch", "curves", "balance", "basic", "grading"]
    assert result["first"]["hidden"] == {
        "histogram": False,
        "geometry": True,
        "curves": True,
        "balance": True,
        "basic": True,
        "lch": False,
        "grading": True,
        "output": False,
    }
    assert result["first"]["quick"] == [
        {
            "id": "rotate-cw",
            "title": "Rotate clockwise",
            # Rotation is drawn, so the button holds an outline, not a word.
            "label": "",
            "disabled": True,
            "glyph": "rotateRight",
        },
        {
            "id": "auto-black",
            "title": "Set all channel black points from the active crop",
            "label": "Auto black",
            "disabled": True,
            "glyph": "",
        },
    ]
    assert result["stable"] == {"host": True, "modules": True, "quick": True, "scroll": 29}
    assert result["opens"] == 2
    assert result["actions"] == ["cw", "black"]
    assert result["memory"] == []
    assert len(result["digest"]) == 64


def test_reapplying_the_same_layout_keeps_the_active_slider_mounted(browser):
    result = browser.evaluate(
        """
        (()=>{
          document.body.replaceChildren();
          const make=tag=>document.createElement(tag);
          const dialog=make('dialog'),previewPixels=make('select'),moduleList=make('div'),
            quickList=make('div'),saveButton=make('button'),editPanel=make('aside'),
            quickActionsHost=make('section'),color=make('details'),balance=make('details'),
            slider=make('input');
          slider.type='range';color.open=true;balance.open=true;
          balance.dataset.controlModule='color-balance';
          balance.append(slider);color.append(balance);editPanel.append(quickActionsHost,color);
          document.body.append(editPanel,dialog);
          const feature=new NkcolorPreferencesFeature.PreferencesFeature({
            elements:{dialog,previewPixels,moduleList,quickList,saveButton,editPanel,
              quickActionsHost,colorSection:color,moduleRoots:[balance],topModuleRoots:[color]},
            defaults:{editPreviewPixels:1800,modules:['color-balance'],quickActions:[]},
            modules:[['color-balance','Color balance']],quickActions:[],quickActionSpecs:[],
          });
          const value={editPreviewPixels:1800,modules:['color-balance'],quickActions:[]};
          feature.apply(value);
          slider.focus();
          const before=document.activeElement===slider;
          const parent=slider.parentElement;
          feature.apply(value);
          const answer={before,after:document.activeElement===slider,
            sameParent:slider.parentElement===parent};
          feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "before": True,
        "after": True,
        "sameParent": True,
    }


def test_the_ls5000_black_defaults_open_and_save(browser):
    """User request, 2026-11-10: the LS-5000 black setting has a default."""
    result = browser.evaluate(
        """
        (() => {
          const {PreferencesFeature} = globalThis.NkcolorPreferencesFeature;
          const make = tag => document.createElement(tag);
          const checkbox = () => { const input = make('input'); input.type = 'checkbox'; return input; };
          const elements = {
            dialog: make('dialog'), fileMenu: null, previewPixels: make('input'),
            moduleList: make('div'), quickList: make('div'), saveButton: make('button'),
            defaultLs5000BlackClip: checkbox(), defaultLs5000ChannelMix: checkbox(),
          };
          elements.dialog.showModal = () => {};
          elements.dialog.close = () => {};
          const saved = [];
          const feature = new PreferencesFeature({
            elements, modules: [], quickActions: [], onSave: value => saved.push(value),
          });
          feature.open({defaults: {ls5000BlackClip: true}});
          const opened = [elements.defaultLs5000BlackClip.checked, elements.defaultLs5000ChannelMix.checked];
          elements.defaultLs5000ChannelMix.checked = true;
          elements.saveButton.click();
          feature.dispose();
          return {opened, saved: saved.map(value => value.defaults)};
        })()
        """
    )

    assert result["opened"] == [True, False]
    assert result["saved"] == [{
        "highlightRecovery": False,
        "bandingCorrection": True,
        "ls5000BlackClip": True,
        "ls5000ChannelMix": True,
    }]
