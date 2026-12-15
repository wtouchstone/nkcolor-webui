"""Real-browser checks for shared browser session coordination."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

MODULE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "session.js"
)


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-session-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def test_new_server_identity_resets_revision_and_applies_the_new_session(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let local={edit:{value:0}};const applied=[],reports=[],work=[],renders=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async()=>{},serializeUpdate:value=>value,clientId:'client-a',
            sections:{edit:{snapshot:()=>local,apply:(state,envelope)=>{local=state;applied.push([envelope.server_id,envelope.revision,state.edit.value])}}},
            activity:{renderWork:value=>work.push(value),renderServerRender:value=>renders.push(value)},
            report:(name,detail)=>reports.push([name,detail]),reportError:()=>{},
          });
          const first=await session.apply({server_id:'server-a',revision:8,author:'other',state:{edit:{value:1}},work:{active:['a']},render:{state:'running'}});
          const restarted=await session.apply({server_id:'server-b',revision:1,author:'other',state:{edit:{value:2}},work:{active:[]},render:{state:'idle'}});
          return {first,restarted,serverId:session.serverId,revision:session.revision,change:session.change,
            applied,reports:reports.map(item=>item[0]),work,renders};
        })()
        """
    )

    assert result == {
        "first": "applied",
        "restarted": "applied",
        "serverId": "server-b",
        "revision": 1,
        "change": 1,
        "applied": [["server-a", 8, 1], ["server-b", 1, 2]],
        "reports": ["state.received", "server.changed", "state.received"],
        "work": [{"active": ["a"]}, {"active": []}],
        "renders": [{"state": "running"}, {"state": "idle"}],
    }


def test_stale_and_matching_self_updates_do_not_apply_sections_twice(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let local={edit:{value:1}},applyCount=0,observeCount=0;
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async()=>{},serializeUpdate:value=>value,clientId:'client-a',
            sections:{edit:{snapshot:()=>local,apply:state=>{local=state;applyCount++},observe:()=>{observeCount++}}},
            reportError:()=>{},
          });
          const first=await session.apply({server_id:'server',revision:3,author:'other',state:{edit:{value:2}}});
          const stale=await session.apply({server_id:'server',revision:2,author:'other',state:{edit:{value:9}}});
          const self=await session.apply({server_id:'server',revision:4,author:'client-a',state:{edit:{value:2}}});
          return {first,stale,self,applyCount,observeCount,local,revision:session.revision};
        })()
        """
    )

    assert result == {
        "first": "applied",
        "stale": "stale",
        "self": "self",
        "applyCount": 1,
        "observeCount": 3,
        "local": {"edit": {"value": 2}},
        "revision": 4,
    }


def test_new_local_change_stays_dirty_when_an_older_save_finishes(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let value=0;const requests=[],scheduled=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:(path,payload)=>new Promise(resolve=>requests.push({path,payload,resolve})),
            serializeUpdate:value=>JSON.parse(JSON.stringify(value)),clientId:'client-a',
            sections:{edit:{snapshot:()=>({edit:{value}}),apply:state=>{value=state.edit.value}}},
            reportError:()=>{},schedule:(callback,delay)=>{const task={callback,delay,cancelled:false};scheduled.push(task);return()=>{task.cancelled=true}},
          });
          const hydration=session.hydrate();
          requests[0].resolve({server_id:'server',revision:0,author:'server',state:{edit:{value:0}}});
          await hydration;
          value=1;session.scheduleSave();const first=session.saveNow();
          value=2;session.scheduleSave();
          requests[1].resolve({server_id:'server',revision:1,author:'client-a',state:{edit:{value:1}}});
          const firstResult=await first;
          const afterFirst={dirty:session.dirty,change:session.change,value,revision:session.revision,lastState:session.lastState};
          const second=session.saveNow();
          requests[2].resolve({server_id:'server',revision:2,author:'client-a',state:{edit:{value:2}}});
          const secondResult=await second;
          return {firstResult,secondResult,afterFirst,afterSecond:{dirty:session.dirty,value,revision:session.revision},
            payloads:requests.slice(1).map(item=>item.payload),scheduled:scheduled.map(item=>({delay:item.delay,cancelled:item.cancelled}))};
        })()
        """
    )

    assert result["firstResult"] is True
    assert result["secondResult"] is True
    assert result["afterFirst"] == {
        "dirty": True,
        "change": 2,
        "value": 2,
        # The first answer is this page's own write on the revision it had.
        # It becomes the base, and the newer value 2 stays (2026-10-30).
        "revision": 1,
        "lastState": {"edit": {"value": 1}},
    }
    assert result["afterSecond"] == {"dirty": False, "value": 2, "revision": 2}
    assert result["payloads"] == [
        {
            "server_id": "server",
            "author": "client-a",
            "base_revision": 0,
            "base_state": {"edit": {"value": 0}},
            "state": {"edit": {"value": 1}},
        },
        {
            "server_id": "server",
            "author": "client-a",
            "base_revision": 1,
            "base_state": {"edit": {"value": 1}},
            "state": {"edit": {"value": 2}},
        },
    ]
    assert result["scheduled"] == [
        {"delay": 80, "cancelled": True},
        {"delay": 80, "cancelled": True},
    ]


def test_active_edit_guards_block_remote_state_replacement(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let local={edit:{value:1}},crop=false,precal=false,color=false;const applied=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async()=>{},serializeUpdate:value=>value,clientId:'client-a',
            sections:{edit:{snapshot:()=>local,apply:state=>{local=state;applied.push(state.edit.value)}}},
            guards:{hasGeometryDraft:()=>crop,hasPrecalibrationDrag:()=>precal,
              hasColorInteraction:()=>color},reportError:()=>{},
          });
          await session.apply({server_id:'server',revision:1,author:'other',state:{edit:{value:1}}});
          crop=true;
          const cropResult=await session.apply({server_id:'server',revision:2,author:'other',state:{edit:{value:2}}});
          crop=false;precal=true;
          const precalResult=await session.apply({server_id:'server',revision:3,author:'other',state:{edit:{value:3}}});
          precal=false;color=true;
          const colorResult=await session.apply({server_id:'server',revision:4,author:'other',state:{edit:{value:4}}});
          return {cropResult,precalResult,colorResult,local,applied,revision:session.revision,lastState:session.lastState};
        })()
        """
    )

    assert result == {
        "cropResult": "guarded",
        "precalResult": "guarded",
        "colorResult": "guarded",
        "local": {"edit": {"value": 1}},
        "applied": [1],
        "revision": 1,
        "lastState": {"edit": {"value": 1}},
    }


def test_a_guarded_state_is_applied_later_and_is_never_the_save_base(browser):
    """2026-10-28: the server wrote a new scan's orientation while the page
    was dirty. The page took that state as its base without applying it. Its
    next save lacked the orientation, so the server read it as deleted."""
    result = browser.evaluate(
        """
        (async()=>{
          let local={edits:{a:1}};const requests=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async(path,payload)=>{requests.push(payload);return null},
            serializeUpdate:value=>JSON.parse(JSON.stringify(value)),clientId:'client-a',
            sections:{edit:{snapshot:()=>local,apply:state=>{local=state}}},
            reportError:()=>{},schedule:()=>()=>{},
          });
          session.hydrated=true;
          await session.apply({server_id:'server',revision:1,author:'other',state:{edits:{a:1}}});
          local={edits:{a:2}};session.scheduleSave();
          const guarded=await session.apply({server_id:'server',revision:2,author:'server',state:{edits:{a:1,b:3}}});
          const held={revision:session.revision,lastState:session.lastState};
          await session.saveNow();
          const again=await session.apply({server_id:'server',revision:2,author:'server',state:{edits:{a:1,b:3}}});
          return {guarded,held,base:requests[0].base_state,again,local,revision:session.revision};
        })()
        """
    )

    assert result == {
        "guarded": "guarded",
        "held": {"revision": 1, "lastState": {"edits": {"a": 1}}},
        "base": {"edits": {"a": 1}},
        "again": "applied",
        "local": {"edits": {"a": 1, "b": 3}},
        "revision": 2,
    }


def test_scan_adapter_keeps_queue_local_during_a_card_action(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let scanAction=true;
          let frames=[{frame:1,offset:0,queued:true},{frame:2,offset:0,queued:false}];
          const contexts=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async()=>{},serializeUpdate:value=>value,clientId:'client-a',
            sections:{scan:{
              snapshot:()=>({scan_frames:frames.map(({queued,...item})=>item)}),
              apply:(state,_envelope,context)=>{
                contexts.push(context.scanQueueLocal);
                const queued=new Map(frames.map(item=>[item.frame,item.queued]));
                frames=(state.scan_frames||[]).map(item=>({...item,queued:context.scanQueueLocal?queued.get(item.frame):Boolean(item.queued)}));
              },
            }},
            guards:{hasScanQueueAction:()=>scanAction},reportError:()=>{},
          });
          const during=await session.apply({server_id:'server',revision:1,author:'other',state:{scan_frames:[{frame:1,offset:12,queued:false},{frame:2,offset:8,queued:true}]}});
          const localSnapshot=session.snapshot();
          scanAction=false;
          const after=await session.apply({server_id:'server',revision:2,author:'other',state:{scan_frames:[{frame:1,offset:20,queued:false},{frame:2,offset:16,queued:true}]}});
          return {during,after,contexts,frames,localSnapshot};
        })()
        """
    )

    assert result == {
        "during": "applied",
        "after": "applied",
        "contexts": [True, False],
        "frames": [
            {"frame": 1, "offset": 20, "queued": False},
            {"frame": 2, "offset": 16, "queued": True},
        ],
        "localSnapshot": {
            "scan_frames": [
                {"frame": 1, "offset": 12},
                {"frame": 2, "offset": 8},
            ]
        },
    }


def test_snapshot_excludes_browser_only_state_and_page_hide_uses_latest_edits(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const local={brightness:0,cropDraft:null,tab:'edit',zoom:2,pan:[40,20],panelOpen:true};
          const requests=[],beacons=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async(path,payload)=>{requests.push([path,payload]);return{server_id:'server',revision:7,author:'server',state:{edit:{brightness:0},geometry_drafts:{}}}},
            serializeUpdate:value=>JSON.parse(JSON.stringify(value)),clientId:'client-a',
            sections:{edit:{
              snapshot:()=>({edit:{brightness:local.brightness},geometry_drafts:local.cropDraft?{'capture:a':local.cropDraft}:{}}),
              apply:state=>{local.brightness=state.edit.brightness;local.cropDraft=state.geometry_drafts['capture:a']||null},
            }},
            reportError:()=>{},sendBeacon:(path,body)=>{beacons.push([path,body]);return true},
          });
          await session.hydrate();
          local.brightness=.4;local.cropDraft={crop:[.1,.2,.9,.8]};
          const snapshot=session.snapshot();
          const sent=session.flushOnPageHide();
          const payload=JSON.parse(await beacons[0][1].text());
          return {sent,snapshot,payload,requestCount:requests.length,
            hasBrowserOnly:['tab','zoom','pan','panelOpen'].some(key=>JSON.stringify(snapshot).includes(key))};
        })()
        """
    )

    assert result == {
        "sent": True,
        "snapshot": {
            "edit": {"brightness": 0.4},
            "geometry_drafts": {"capture:a": {"crop": [0.1, 0.2, 0.9, 0.8]}},
        },
        "payload": {
            "server_id": "server",
            "author": "client-a",
            "base_revision": 7,
            "base_state": {"edit": {"brightness": 0}, "geometry_drafts": {}},
            "state": {
                "edit": {"brightness": 0.4},
                "geometry_drafts": {"capture:a": {"crop": [0.1, 0.2, 0.9, 0.8]}},
            },
        },
        "requestCount": 1,
        "hasBrowserOnly": False,
    }


def test_the_answer_to_its_own_save_does_not_overwrite_newer_page_state(browser):
    """User report 2026-10-30: edits dropped on changing images.

    The server answer to a save is the page's own write. The page changed
    its state after it sent the write, without a new save yet (an image
    switch does this). The answer must not put the older state back.
    """
    result = browser.evaluate(
        """
        (async()=>{
          let value=0,applied=0;const requests=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:(path,payload)=>new Promise(resolve=>requests.push({path,payload,resolve})),
            serializeUpdate:value=>JSON.parse(JSON.stringify(value)),clientId:'client-a',
            sections:{edit:{snapshot:()=>({edit:{value}}),apply:state=>{applied++;value=state.edit.value}}},
            reportError:()=>{},schedule:()=>()=>{},
          });
          const hydration=session.hydrate();
          requests[0].resolve({server_id:'server',revision:10,author:'server',state:{edit:{value:0}}});
          await hydration;
          value=1;const save=session.saveNow();
          value=2;
          requests[1].resolve({server_id:'server',revision:11,author:'client-a',state:{edit:{value:1},preferences:{}}});
          await save;
          return {value,applied,revision:session.revision,lastState:session.lastState};
        })()
        """
    )

    assert result == {
        "value": 2,
        "applied": 1,
        "revision": 11,
        "lastState": {"edit": {"value": 1}, "preferences": {}},
    }


def test_a_foreign_write_between_its_base_and_its_save_is_applied(browser):
    """A save answer two revisions on holds another writer's change."""
    result = browser.evaluate(
        """
        (async()=>{
          let value=0,other=0;const requests=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:(path,payload)=>new Promise(resolve=>requests.push({path,payload,resolve})),
            serializeUpdate:value=>JSON.parse(JSON.stringify(value)),clientId:'client-a',
            sections:{edit:{snapshot:()=>({edit:{value,other}}),apply:state=>{value=state.edit.value;other=state.edit.other}}},
            reportError:()=>{},schedule:()=>()=>{},
          });
          const hydration=session.hydrate();
          requests[0].resolve({server_id:'server',revision:10,author:'server',state:{edit:{value:0,other:0}}});
          await hydration;
          value=1;const save=session.saveNow();
          requests[1].resolve({server_id:'server',revision:12,author:'client-a',state:{edit:{value:1,other:5}}});
          return {result:await save,value,other,revision:session.revision};
        })()
        """
    )

    assert result == {"result": True, "value": 1, "other": 5, "revision": 12}


def test_poll_sends_its_revision_and_slows_down_while_hidden(browser):
    """2026-11-12 Windows profile: each poll carried the whole state."""
    result = browser.evaluate(
        """
        (async()=>{
          const urls=[],delays=[],applied=[];let local={edit:{value:0}};let next=null;
          const answers=[
            {server_id:'server-a',revision:8,author:'other',state:{edit:{value:1}}},
            {server_id:'server-a',revision:8,author:'other',state:{}},
            {server_id:'server-a',revision:8,author:'other',state:{}},
          ];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async(url)=>{urls.push(url);return answers.shift();},serializeUpdate:value=>value,clientId:'client-a',
            sections:{edit:{snapshot:()=>local,apply:(state)=>{local=state;applied.push(state.edit.value)}}},
            schedule:(callback,delay)=>{delays.push(delay);next=callback;return ()=>{next=null;};},
            report:()=>{},reportError:()=>{},
          });
          session.pollDelay=750;
          session.startPolling();
          await new Promise(resolve=>setTimeout(resolve,20));
          next();
          await new Promise(resolve=>setTimeout(resolve,20));
          Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
          next();
          await new Promise(resolve=>setTimeout(resolve,20));
          delete document.hidden;
          session.stopPolling();
          return {urls,delays,applied,value:local.edit.value};
        })()
        """
    )

    assert result["urls"] == [
        "/api/ui-state",
        "/api/ui-state?server_id=server-a&revision=8",
        "/api/ui-state?server_id=server-a&revision=8",
    ]
    assert result["delays"] == [750, 750, 5000]
    assert result["applied"] == [1]
    assert result["value"] == 1


def test_a_window_sends_one_save_at_a_time_and_joins_asks_into_one_follow_up(browser):
    """User report, 2026-12-05: "thumbnails are stuck and server is generally
    very slow". Saves took 0.5-1.5 s on the Windows server and overlapped."""
    result = browser.evaluate(
        """
        (async()=>{
          let local={edit:{value:0}},inFlight=0,most=0,revision=0;const sent=[],answers=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:(path,payload)=>{
              if(payload===undefined)return Promise.resolve(null);
              inFlight++;most=Math.max(most,inFlight);sent.push(payload.state.edit.value);
              return new Promise(resolve=>answers.push(()=>{inFlight--;revision++;
                resolve({server_id:'server',revision,author:'client-a',state:payload.state})}));
            },
            serializeUpdate:value=>value,clientId:'client-a',
            sections:{edit:{snapshot:()=>local,apply:state=>{local=state}}},
            reportError:()=>{},
          });
          session.hydrated=true;session.serverId='server';session.revision=0;
          local={edit:{value:1}};const first=session.saveNow();
          local={edit:{value:2}};const second=session.saveNow();
          local={edit:{value:3}};const third=session.saveNow();
          const sameFollowUp=second===third;
          await new Promise(resolve=>setTimeout(resolve,0));
          const beforeAnswer=sent.slice();
          answers.shift()();await first;
          await new Promise(resolve=>setTimeout(resolve,0));
          answers.shift()();const saved=await third;
          return {beforeAnswer,sent,most,sameFollowUp,saved};
        })()
        """
    )

    assert result == {
        "beforeAnswer": [1],
        "sent": [1, 3],
        "most": 1,
        "sameFollowUp": True,
        "saved": True,
    }


def test_guarded_tab_after_server_restart_never_posts_empty_base_state(browser):
    """2026-12-15 Windows bug: a background tab with a stale crop draft hit
    server.changed (revision=-1, _lastState={}), returned guarded, and then
    saved its old scanFolder/namePrefix over the new roll."""
    result = browser.evaluate(
        """
        (async()=>{
          let local={scanner:{scanFolder:'/old-roll',namePrefix:'old ('}};
          let draft=true;
          const posts=[];
          const beacons=[];
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async(path,payload)=>{if(payload!==undefined)posts.push(payload);return null},
            serializeUpdate:value=>value,
            clientId:'stale-tab',
            sections:{doc:{snapshot:()=>local,apply:state=>{local=state}}},
            guards:{hasGeometryDraft:()=>draft},
            sendBeacon:(url,body)=>{beacons.push([url,body]);return true},
            reportError:()=>{},
            schedule:()=>()=>{},
          });
          await session.apply({server_id:'server-a',revision:5,author:'other',state:local});
          session.hydrated=true;
          // Server restarts; stale draft guards the new server's state.
          const afterRestart=await session.apply({
            server_id:'server-b',
            revision:12,
            author:'server',
            state:{scanner:{scanFolder:'/new-roll',namePrefix:'new ('}},
          });
          session.scheduleSave();
          const saveWhileUnsynced=await session.saveNow();
          const beaconWhileUnsynced=session.flushOnPageHide();
          // Once the draft clears, the next poll applies the new server state.
          draft=false;
          const synced=await session.apply({
            server_id:'server-b',
            revision:12,
            author:'server',
            state:{scanner:{scanFolder:'/new-roll',namePrefix:'new ('}},
          });
          return {
            afterRestart,
            saveWhileUnsynced,
            beaconWhileUnsynced,
            postsCount:posts.length,
            beaconsCount:beacons.length,
            synced,
            local,
            revision:session.revision,
          };
        })()
        """
    )

    assert result == {
        "afterRestart": "guarded",
        "saveWhileUnsynced": False,
        "beaconWhileUnsynced": False,
        "postsCount": 0,
        "beaconsCount": 0,
        "synced": "applied",
        "local": {"scanner": {"scanFolder": "/new-roll", "namePrefix": "new ("}},
        "revision": 12,
    }


def test_forced_hydrate_clears_stale_dirty_and_applies_new_folder_state(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let local={scanner:{scanFolder:'/old-roll',namePrefix:'old ('}};
          const session=new NkcolorSessionFeature.SessionFeature({
            request:async()=>({
              server_id:'server-a',
              revision:13,
              author:'server',
              state:{scanner:{scanFolder:'/new-roll',namePrefix:'old ('}},
            }),
            serializeUpdate:value=>value,
            clientId:'active-tab',
            sections:{doc:{snapshot:()=>local,apply:state=>{local=state}}},
            reportError:()=>{},
            schedule:()=>()=>{},
          });
          await session.apply({server_id:'server-a',revision:12,author:'other',state:local});
          session.hydrated=true;
          session.scheduleSave();
          const outcome=await session.hydrate({force:true});
          return {outcome,dirty:session.dirty,local,revision:session.revision};
        })()
        """
    )

    assert result == {
        "outcome": "applied",
        "dirty": False,
        "local": {"scanner": {"scanFolder": "/new-roll", "namePrefix": "old ("}},
        "revision": 13,
    }

