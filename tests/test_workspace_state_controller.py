"""Real-browser checks for the canonical non-frame workspace state."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "workspace-state.js"


@pytest.fixture(scope="module")
def browser():
    sources = [STATIC / "browser-state.js", MODULE]
    with running_browser(wait_for_app=False) as page:
        page.call("Page.navigate", {"url": "about:blank"})
        page.wait_for("document.readyState === 'complete'")
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        page.evaluate(
            """
            globalThis.makeWorkspaceState=(initial={})=>{
              const normalizations=[];
              class InjectedStore extends NkcolorBrowserState.AppStore {
                constructor(value){super(value);this.injected=true;this.initialNames=[...this.names()]}
              }
              const controller=new NkcolorWorkspaceState.WorkspaceStateController({
                components:{AppStore:InjectedStore},
                initial,
                normalizePreferences:value=>{
                  normalizations.push(structuredClone(value));
                  return {memoryLimitMb:1024,modules:['nikon'],...value};
                },
              });
              return {controller,normalizations};
            };
            """
        )
        yield page


def test_injected_store_defaults_and_preference_normalization(browser):
    result = browser.evaluate(
        """
        (()=>{
          const initial={project:{path:'/roll',library:[{id:'a',name:'A'}]},
            scannerJob:{state:'idle',items:[]},exportFormats:{tiff:true},
            preferences:{memoryLimitMb:512,quickActions:['rotate-cw']}};
          const made=makeWorkspaceState(initial),controller=made.controller;
          initial.project.path='/changed';initial.project.library[0].name='Changed';
          initial.scannerJob.state='failed';initial.exportFormats.tiff=false;
          initial.preferences.memoryLimitMb=1;
          const answer={snapshot:controller.snapshot(),normalizations:made.normalizations,
            injected:controller.store.injected,names:controller.store.initialNames};
          controller.dispose();return answer;
        })()
        """
    )

    assert result == {
        "snapshot": {
            "project": {"path": "/roll", "library": [{"id": "a", "name": "A"}]},
            "scannerJob": {"state": "idle", "items": []},
            "exportFormats": {"tiff": True},
            "preferences": {
                "memoryLimitMb": 512,
                "modules": ["nikon"],
                "quickActions": ["rotate-cw"],
            },
        },
        "normalizations": [{"memoryLimitMb": 512, "quickActions": ["rotate-cw"]}],
        "injected": True,
        "names": ["project", "scannerJob", "exportFormats", "preferences"],
    }


def test_project_updates_are_atomic_detached_and_skip_equal_values(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller}=makeWorkspaceState({project:{path:'/first',library:[{id:'a'}]}});
          const calls=[];
          controller.subscribeProject((next,previous,details)=>{
            calls.push({next,previous,details});
            next.library[0].id='listener-change';
          });
          const incoming={path:'/second',library:[{id:'b'}]};
          controller.setProject(incoming);
          incoming.path='/caller-change';incoming.library[0].id='caller-change';
          controller.setProject({path:'/second',library:[{id:'b'}]});
          controller.setProjectPath('/third');
          controller.setLibrary([{id:'c'}]);
          const answer={calls,current:controller.getProject()};
          controller.dispose();return answer;
        })()
        """
    )

    assert result["current"] == {"path": "/third", "library": [{"id": "c"}]}
    assert len(result["calls"]) == 3
    assert result["calls"][0]["next"] == {"path": "/second", "library": [{"id": "b"}]}
    assert result["calls"][0]["previous"] == {"path": "/first", "library": [{"id": "a"}]}
    assert result["calls"][0]["details"] == {"section": "project", "version": 1}
    assert result["calls"][1]["next"] == {"path": "/third", "library": [{"id": "b"}]}
    assert result["calls"][2]["next"] == {"path": "/third", "library": [{"id": "c"}]}


def test_scanner_job_is_separate_and_does_not_notify_other_sections(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller}=makeWorkspaceState();
          const calls={project:0,scannerJob:0,exportFormats:0,preferences:0};
          for(const section of Object.keys(calls))controller.subscribe(section,()=>{calls[section]++});
          const job={state:'scanning',items:[{frame:2,progress:.5}]};
          controller.setScannerJob(job);job.items[0].progress=1;
          controller.setScannerJob({state:'scanning',items:[{frame:2,progress:.5}]});
          const current=controller.getScannerJob();current.items[0].progress=.9;
          const stored=controller.getScannerJob();
          controller.setScannerJob(null);
          const answer={calls,stored,final:controller.getScannerJob()};
          controller.dispose();return answer;
        })()
        """
    )

    assert result == {
        "calls": {"project": 0, "scannerJob": 2, "exportFormats": 0, "preferences": 0},
        "stored": {"state": "scanning", "items": [{"frame": 2, "progress": 0.5}]},
        "final": None,
    }


def test_export_and_preferences_notify_only_their_sections(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller,normalizations}=makeWorkspaceState();
          const calls={exportFormats:[],preferences:[]};
          controller.subscribeExportFormats(value=>calls.exportFormats.push(value));
          controller.subscribePreferences(value=>calls.preferences.push(value));
          const formats={tiff:true,png:false,jxl:true};controller.setExportFormats(formats);
          formats.tiff=false;
          const preferences={memoryLimitMb:2048,quickActions:['auto-black']};
          controller.setPreferences(preferences);preferences.memoryLimitMb=1;
          controller.setPreferences({memoryLimitMb:2048,quickActions:['auto-black']});
          const answer={calls,normalizations,snapshot:controller.snapshot()};
          controller.dispose();return answer;
        })()
        """
    )

    assert result["calls"] == {
        "exportFormats": [{"tiff": True, "png": False, "jxl": True}],
        "preferences": [
            {"memoryLimitMb": 2048, "modules": ["nikon"], "quickActions": ["auto-black"]}
        ],
    }
    assert result["normalizations"] == [
        {},
        {"memoryLimitMb": 2048, "quickActions": ["auto-black"]},
        {"memoryLimitMb": 2048, "quickActions": ["auto-black"]},
    ]
    assert result["snapshot"]["exportFormats"] == {"tiff": True, "png": False, "jxl": True}
    assert result["snapshot"]["preferences"] == {
        "memoryLimitMb": 2048,
        "modules": ["nikon"],
        "quickActions": ["auto-black"],
    }


def test_immediate_subscription_unsubscribe_and_dispose_are_idempotent(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller}=makeWorkspaceState({project:{path:'/roll',library:[]}});
          const calls=[];
          const stop=controller.subscribeProject((next,previous,details)=>calls.push({next,previous,details}),
            {immediate:true});
          controller.setProjectPath('/two');stop();stop();controller.setProjectPath('/three');
          const late=[];controller.subscribeScannerJob(value=>late.push(value));
          controller.dispose();controller.dispose();
          const afterProject=controller.setProjectPath('/four');
          const afterJob=controller.setScannerJob({state:'idle'});
          let subscribeError='';try{controller.subscribeProject(()=>{})}catch(error){subscribeError=error.message}
          return{calls,late,afterProject,afterJob,subscribeError,project:controller.getProject(),
            disposed:controller.disposed};
        })()
        """
    )

    assert result == {
        "calls": [
            {
                "next": {"path": "/roll", "library": []},
                "details": {"section": "project", "version": 0},
            },
            {
                "next": {"path": "/two", "library": []},
                "previous": {"path": "/roll", "library": []},
                "details": {"section": "project", "version": 1},
            },
        ],
        "late": [],
        "afterProject": False,
        "afterJob": False,
        "subscribeError": "WorkspaceStateController is disposed.",
        "project": {"path": "/three", "library": []},
        "disposed": True,
    }


def test_snapshot_outputs_are_independent_and_exclude_scanner_frames(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {controller}=makeWorkspaceState({project:{path:'/roll',library:[{id:'a'}]},
            scannerJob:{state:'idle'},exportFormats:{png:true},preferences:{memoryLimitMb:768}});
          const first=controller.snapshot();first.project.library[0].id='changed';
          first.scannerJob.state='changed';first.exportFormats.png=false;first.preferences.memoryLimitMb=1;
          const second=controller.snapshot();
          const answer={second,keys:Object.keys(second),hasFrames:'scannerFrames' in second};
          controller.dispose();return answer;
        })()
        """
    )

    assert result["second"] == {
        "project": {"path": "/roll", "library": [{"id": "a"}]},
        "scannerJob": {"state": "idle"},
        "exportFormats": {"png": True},
        "preferences": {"memoryLimitMb": 768, "modules": ["nikon"]},
    }
    assert result["keys"] == ["project", "scannerJob", "exportFormats", "preferences"]
    assert result["hasFrames"] is False


@pytest.mark.parametrize(
    "expression,error",
    [
        ("makeWorkspaceState().controller.setProject({path:'/x',library:{}})", "library"),
        ("makeWorkspaceState().controller.setLibrary(null)", "library"),
        ("makeWorkspaceState().controller.setExportFormats([])", "export formats"),
        ("makeWorkspaceState().controller.setPreferences([])", "preferences"),
        ("makeWorkspaceState().controller.subscribe('scannerFrames',()=>{})", "section"),
    ],
)
def test_invalid_state_is_rejected(browser, expression, error):
    result = browser.evaluate(
        f"""
        (()=>{{try{{{expression};return''}}catch(caught){{return caught.message}}}})()
        """
    )

    assert error in result.lower()
