from __future__ import annotations

from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "export.js"
SUPPORT = (STATIC / "range-control.js", STATIC / "api-models.js")
FEATURE_PARTS = (
    "components:{RangeControl:NkcolorRangeControl.RangeControl},"
    "formats:NkcolorApiModels.EXPORT_FORMATS,"
)


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


EXPORT_MARKUP = r"""
document.body.innerHTML = `
  <input id="exportFolder" value=" /roll/exports ">
  <select id="exportFormat">
    <option value="tiff">TIFF</option>
    <option value="png">PNG</option>
    <option value="jxl">JPEG XL</option>
    <option value="jpeg">JPEG</option>
    <option value="webp">WebP</option>
    <option value="avif">AVIF</option>
  </select>
  <select id="exportBitDepth"><option value="16">16</option><option value="8">8</option></select>
  <select id="exportColor"><option value="rgb" selected>RGB</option><option value="gray">Grayscale</option></select>
  <div id="exportEncoding"></div>
  <input id="exportNameTemplate" value="{{original name}}_edited">
  <select id="uploadDestination"><option value="none">None</option><option value="immich">Immich</option></select>
  <div id="immichSettings" class="hidden"></div>
  <input id="immichServerUrl" value=" https://photos.test/api ">
  <input id="immichApiKey" value="secret key">
  <input id="immichUploadRaw" type="checkbox">
  <input id="immichCreateAlbum" type="checkbox">
  <input id="immichAlbumName" value=" Roll 12 ">
  <button id="exportButton">Export</button>
  <p id="exportStatus"></p>
  <p id="exportSelectionSummary"></p>
  <div id="exportResults"></div>
`;
"""


def load_modules(page):
    page.evaluate(EXPORT_MARKUP)
    for path in SUPPORT:
        page.evaluate(path.read_text())
    page.evaluate(MODULE.read_text())


def install_feature(page, *, selection="{selected:[],active:null}", result="{}"):
    load_modules(page)
    page.evaluate(
        f"""
        globalThis.__exportSelection={selection};
        globalThis.__exportCalls=[];
        globalThis.__prepared=[];
        globalThis.__exportResult={result};
        globalThis.__exportFeature=new NkcolorExportFeature.ExportFeature({{
          lookup:id=>document.getElementById(id),
          {FEATURE_PARTS}
          getSelection:()=>globalThis.__exportSelection,
          prepareTargets:items=>{{
            globalThis.__prepared.push(items.map(item=>item.id));
            return items.map(item=>({{id:item.id,edit:{{saved:item.id}}}}));
          }},
          serializeRequest:payload=>({{serialized:true,...payload}}),
          request:async(path,payload)=>{{
            globalThis.__exportCalls.push({{path,payload}});
            if(globalThis.__exportFailure)throw new Error(globalThis.__exportFailure);
            return globalThis.__exportResult;
          }},
        }});
        globalThis.__exportFeature.bind();
        """
    )


def test_export_feature_updates_selection_and_immich_controls_in_a_browser():
    with running_browser() as page:
        install_feature(page, selection="{selected:[],active:{id:'active'}}")

        initial = page.evaluate(
            """({
              summary:document.getElementById('exportSelectionSummary').textContent,
              hidden:document.getElementById('immichSettings').classList.contains('hidden'),
              albumDisabled:document.getElementById('immichAlbumName').disabled,
              button:document.getElementById('exportButton').textContent,
            })"""
        )
        assert initial == {
            "summary": "1 image will export at full resolution.",
            "hidden": True,
            "albumDisabled": True,
            "button": "Export",
        }

        changed = page.evaluate(
            """(() => {
              __exportSelection={selected:[{id:'a'},{id:'b'}],active:{id:'active'}};
              __exportFeature.refreshSelection();
              const destination=document.getElementById('uploadDestination');
              destination.value='immich';destination.dispatchEvent(new Event('change'));
              const create=document.getElementById('immichCreateAlbum');
              create.checked=true;create.dispatchEvent(new Event('change'));
              return {
                summary:document.getElementById('exportSelectionSummary').textContent,
                hidden:document.getElementById('immichSettings').classList.contains('hidden'),
                albumDisabled:document.getElementById('immichAlbumName').disabled,
                button:document.getElementById('exportButton').textContent,
              };
            })()"""
        )
        assert changed == {
            "summary": "2 images will export at full resolution.",
            "hidden": False,
            "albumDisabled": False,
            "button": "Export and upload",
        }

        empty = page.evaluate(
            """(() => {
              __exportSelection={selected:[],active:null};
              __exportFeature.refreshSelection();
              return document.getElementById('exportSelectionSummary').textContent;
            })()"""
        )
        assert empty == "Open or check an image to export it."


def test_export_feature_preserves_payload_results_and_immich_output_in_a_browser():
    result = """{
      folder:'/chosen/exports',
      files:[{path:'/chosen/exports/a.tiff',width:6048,height:4016,bit_depth:16}],
      uploads:[{name:'a.tiff',kind:'export'},{name:'a-raw.tiff',kind:'raw'}],
      album:{id:'album-1'}
    }"""
    with running_browser() as page:
        install_feature(
            page,
            selection="{selected:[{id:'checked'}],active:{id:'active'}}",
            result=result,
        )
        page.evaluate(
            """(() => {
              document.getElementById('exportFormat').value='tiff';
              document.getElementById('exportBitDepth').value='16';
              document.getElementById('uploadDestination').value='immich';
              document.getElementById('immichUploadRaw').checked=true;
              document.getElementById('immichCreateAlbum').checked=true;
              document.getElementById('uploadDestination').dispatchEvent(new Event('change'));
              document.getElementById('exportButton').click();
            })()"""
        )
        page.wait_for("__exportCalls.length===1 && !document.getElementById('exportButton').disabled")

        state = page.evaluate(
            """({
              calls:__exportCalls,
              prepared:__prepared,
              folder:document.getElementById('exportFolder').value,
              status:document.getElementById('exportStatus').textContent,
              rows:[...document.querySelectorAll('#exportResults .export-result')].map(row=>[...row.children].map(item=>item.textContent)),
            })"""
        )
        assert state == {
            "calls": [
                {
                    "path": "/api/export",
                    "payload": {
                        "serialized": True,
                        "folder": "/roll/exports",
                        "format": "tiff",
                        "bit_depth": 16,
                        "color": "rgb",
                        "encoding": {"compression": "deflate"},
                        "name_template": "{{original name}}_edited",
                        "upload": {
                            "destination": "immich",
                            "server_url": "https://photos.test/api",
                            "api_key": "secret key",
                            "raw_scans": True,
                            "create_album": True,
                            "album_name": "Roll 12",
                        },
                        "items": [{"id": "checked", "edit": {"saved": "checked"}}],
                    },
                }
            ],
            "prepared": [["checked"]],
            "folder": "/chosen/exports",
            "status": "Exported 1 image and uploaded 2 files to Immich.",
            "rows": [
                ["/chosen/exports/a.tiff", "6048×4016 · 16-bit"],
                ["a.tiff", "Immich · export"],
                ["a-raw.tiff", "Immich · raw"],
                ["Roll 12", "Immich album"],
            ],
        }


def test_export_feature_keeps_empty_selection_and_failure_messages_in_a_browser():
    with running_browser() as page:
        install_feature(page)
        empty = page.evaluate(
            """(async()=>{
              await __exportFeature.export();
              return {status:document.getElementById('exportStatus').textContent,calls:__exportCalls.length,prepared:__prepared.length};
            })()"""
        )
        assert empty == {
            "status": "Open or check an image first.",
            "calls": 0,
            "prepared": 0,
        }

        failed = page.evaluate(
            """(async()=>{
              __exportSelection={selected:[],active:{id:'active'}};
              __exportFailure='The export stopped.';
              await __exportFeature.export();
              return {
                status:document.getElementById('exportStatus').textContent,
                disabled:document.getElementById('exportButton').disabled,
                resultCount:document.getElementById('exportResults').children.length,
              };
            })()"""
        )
        assert failed == {
            "status": "The export stopped.",
            "disabled": False,
            "resultCount": 0,
        }


def test_export_feature_applies_format_support_and_removes_its_listeners():
    with running_browser() as page:
        install_feature(page)
        state = page.evaluate(
            """(() => {
              const format=document.getElementById('exportFormat');
              format.value='jxl';
              __exportFeature.setFormats({tiff:true,png:true,jxl:false});
              const disabled={value:format.value,jxlDisabled:format.querySelector('[value="jxl"]').disabled,jxlTitle:format.querySelector('[value="jxl"]').title};
              __exportFeature.setFormats({tiff:true,png:true,jxl:true});
              const enabled={jxlDisabled:format.querySelector('[value="jxl"]').disabled,jxlTitle:format.querySelector('[value="jxl"]').title};
              __exportFeature.destroy();
              const destination=document.getElementById('uploadDestination');
              destination.value='immich';destination.dispatchEvent(new Event('change'));
              return {disabled,enabled,afterDestroy:document.getElementById('immichSettings').classList.contains('hidden')};
            })()"""
        )
        assert state == {
            "disabled": {
                "value": "tiff",
                "jxlDisabled": True,
                "jxlTitle": "JPEG XL is not available in this build.",
            },
            "enabled": {
                "jxlDisabled": False,
                "jxlTitle": "",
            },
            "afterDestroy": True,
        }


def test_target_state_preparation_preserves_order_copies_and_exact_payload():
    with running_browser() as page:
        load_modules(page)
        result = page.evaluate(
            """
            (async()=>{
              const items=[{id:'frame-b',name:'B'},{id:'frame-a',name:'A'}];
              const edits={
                'frame-a':{output:{brightness:.1},curves:{old:'a'},matrix:[['a']]},
                'frame-b':{output:{brightness:.2},curves:{old:'b'},matrix:[['b']]},
              };
              const precalibration={curves:{red:[[0,0],[.4,.5],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[1,1]]},
                matrix:[[1,.1,0],[0,1,0],[0,0,1]],densityBounds:[[.1,.9],[.2,.8],[.3,.7]]};
              const before=JSON.stringify({items,edits,precalibration});
              let saves=0;const reads=[];
              const feature=new NkcolorExportFeature.ExportFeature({
                lookup:id=>document.getElementById(id),getSelection:()=>({selected:items,active:null}),
                components:{RangeControl:NkcolorRangeControl.RangeControl},formats:NkcolorApiModels.EXPORT_FORMATS,
                targetState:{
                  saveCurrent:()=>{saves++},
                  readEdit:item=>{reads.push(item.id);return edits[item.id]},
                  completeEdit:saved=>({analysis_rect:null,output:{contrast:0,...saved.output},
                    geometry:{crop:[0,0,1,1]},curves:saved.curves,matrix:saved.matrix}),
                  readPrecalibration:()=>precalibration,
                },
                serializeRequest:value=>value,request:async()=>({}),
              });
              const targets=feature.prepareTargets(items),encoded=JSON.stringify(targets);
              const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(encoded));
              targets[0].edit.curves.red[0][0]=.75;
              targets[0].edit.matrix[0][0]=9;
              targets[0].edit.density_bounds[0][0]=.75;
              return {targets:JSON.parse(encoded),saves,reads,
                unchanged:before===JSON.stringify({items,edits,precalibration}),
                digest:[...new Uint8Array(digest)].map(value=>value.toString(16).padStart(2,'0')).join('')};
            })()
            """
        )

        assert result["saves"] == 1
        assert result["reads"] == ["frame-b", "frame-a"]
        assert [item["id"] for item in result["targets"]] == ["frame-b", "frame-a"]
        assert result["targets"][0]["edit"] == {
            "analysis_rect": None,
            "output": {"contrast": 0, "brightness": 0.2},
            "geometry": {"crop": [0, 0, 1, 1]},
            "curves": {
                "red": [[0, 0], [0.4, 0.5], [1, 1]],
                "green": [[0, 0], [1, 1]],
                "blue": [[0, 0], [1, 1]],
            },
            "matrix": [[1, 0.1, 0], [0, 1, 0], [0, 0, 1]],
            "shadow_rolloff": False,
            "density_bounds": [[0.1, 0.9], [0.2, 0.8], [0.3, 0.7]],
        }
        assert result["targets"][1]["edit"]["output"]["brightness"] == 0.1
        assert result["unchanged"] is True
        assert result["digest"] == "144e71bc4fd934c0291dddac14610372dabe976227534412e9ae5a3c1c5ad229"


def test_export_feature_shows_each_formats_settings_and_sends_them_in_a_browser():
    with running_browser() as page:
        install_feature(page, selection="{selected:[],active:{id:'active'}}")
        state = page.evaluate(
            """(async()=>{
              const format=document.getElementById('exportFormat');
              const depth=document.getElementById('exportBitDepth');
              const host=document.getElementById('exportEncoding');
              const choose=value=>{format.value=value;format.dispatchEvent(new Event('change'))};
              const shown=()=>({
                depths:[...depth.options].map(option=>option.value),
                depth:depth.value,
                depthDisabled:depth.disabled,
                labels:[...host.querySelectorAll('.slider-label, .toggle span, label:not(.toggle):not(.slider-label)')]
                  .map(label=>label.firstChild.textContent.trim()),
              });
              const views={};
              for(const name of ['tiff','png','jxl','jpeg','webp','avif']){choose(name);views[name]=shown()}

              choose('jxl');
              const lossless=document.getElementById('exportEncoding-jxl-lossless');
              const distance=document.getElementById('exportEncoding-jxl-distanceValue');
              const lockedWhileLossless=distance.disabled;
              lossless.checked=false;lossless.dispatchEvent(new Event('change'));
              distance.value='2.5';distance.dispatchEvent(new Event('change'));
              const effort=document.getElementById('exportEncoding-jxl-effortValue');
              effort.value='9';effort.dispatchEvent(new Event('change'));
              await __exportFeature.export();
              const jxl=__exportCalls.at(-1).payload;

              choose('avif');
              depth.value='12';depth.dispatchEvent(new Event('change'));
              document.getElementById('exportEncoding-avif-chroma').value='420';
              document.getElementById('exportEncoding-avif-chroma').dispatchEvent(new Event('change'));
              await __exportFeature.export();
              const avif=__exportCalls.at(-1).payload;

              choose('jxl');
              depth.value='8';depth.dispatchEvent(new Event('change'));
              const kept=__exportFeature.encodingFor('jxl');
              choose('avif');
              const avifDepth=depth.value;
              choose('jxl');
              return {views,lockedWhileLossless,unlocked:distance.disabled,
                jxl:[jxl.format,jxl.bit_depth,jxl.encoding],
                avif:[avif.format,avif.bit_depth,avif.encoding],
                kept,keptDepth:depth.value,avifDepth};
            })()"""
        )
        assert state["views"] == {
            "tiff": {"depths": ["16", "8"], "depth": "16", "depthDisabled": False, "labels": ["Compression"]},
            "png": {"depths": ["16", "8"], "depth": "16", "depthDisabled": False, "labels": ["Compression"]},
            "jxl": {
                "depths": ["16", "8"], "depth": "16", "depthDisabled": False,
                "labels": ["Lossless", "Distance", "Effort"],
            },
            "jpeg": {"depths": ["8"], "depth": "8", "depthDisabled": True, "labels": ["Quality", "Color detail"]},
            "webp": {
                "depths": ["8"], "depth": "8", "depthDisabled": True,
                "labels": ["Lossless", "Quality", "Effort"],
            },
            "avif": {
                "depths": ["10", "12", "8"], "depth": "10", "depthDisabled": False,
                "labels": ["Lossless", "Quality", "Effort", "Color detail"],
            },
        }
        # JPEG XL distance stays live with Lossless on (2026-11-06): it couples instead
        assert state["lockedWhileLossless"] is False
        assert state["unlocked"] is False
        assert state["jxl"] == ["jxl", 16, {"lossless": False, "distance": 2.5, "effort": 9}]
        assert state["avif"] == [
            "avif",
            12,
            {"lossless": False, "quality": 80, "effort": 4, "chroma": "420"},
        ]
        assert state["kept"] == {"lossless": False, "distance": 2.5, "effort": 9}
        assert state["keptDepth"] == "8"
        assert state["avifDepth"] == "12"


def test_jpeg_xl_lossless_and_distance_move_together_in_a_browser():
    """User direction (2026-11-06): Lossless forces distance 0; moving the
    distance off 0 clears Lossless; distance 0 sets it. libjxl distance 0 is
    the lossless file (measured)."""
    with running_browser() as page:
        install_feature(page, selection="{selected:[],active:{id:'active'}}")
        state = page.evaluate(
            """(async()=>{
              const format=document.getElementById('exportFormat');
              format.value='jxl';format.dispatchEvent(new Event('change'));
              const lossless=document.getElementById('exportEncoding-jxl-lossless');
              const value=document.getElementById('exportEncoding-jxl-distanceValue');
              const slider=document.getElementById('exportEncoding-jxl-distance');
              const read=()=>({lossless:lossless.checked,shown:value.value,
                sent:{...__exportFeature.encodingFor('jxl')},slider:slider.disabled});
              const start=read();
              lossless.checked=false;lossless.dispatchEvent(new Event('change'));
              const unticked=read();
              value.value='3';value.dispatchEvent(new Event('change'));
              const moved=read();
              lossless.checked=true;lossless.dispatchEvent(new Event('change'));
              const ticked=read();
              lossless.checked=false;lossless.dispatchEvent(new Event('change'));
              const back=read();
              value.value='0';value.dispatchEvent(new Event('change'));
              const zero=read();
              return {start,unticked,moved,ticked,back,zero};
            })()"""
        )
        assert state["start"]["lossless"] is True and state["start"]["sent"]["distance"] == 0
        assert state["start"]["slider"] is False
        # Unticking Lossless returns to libjxl's default distance, 1.0
        assert state["unticked"]["sent"]["distance"] == 1 and state["unticked"]["lossless"] is False
        assert state["moved"]["sent"] == {"lossless": False, "distance": 3, "effort": 7}
        assert state["ticked"]["sent"]["distance"] == 0 and state["ticked"]["shown"] == "0.0"
        # The last lossy distance comes back
        assert state["back"]["sent"]["distance"] == 3
        assert state["zero"]["lossless"] is True and state["zero"]["sent"]["lossless"] is True
