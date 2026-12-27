"""Real-browser behavior checks for the Project feature controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


PROJECT_FEATURE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "project.js"
)

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    source = PROJECT_FEATURE.read_text()
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(source)})")
        page.evaluate(
            """
            (() => {
              globalThis.makeProjectElements = () => {
                const make = tag => document.createElement(tag);
                const elements = {
                  fileMenuButton: make('button'), fileMenu: make('span'),
                  openFolderButton: make('button'), scanFolderBrowse: make('button'),
                  exportFolderBrowse: make('button'), dialog: make('dialog'),
                  title: make('strong'), path: make('input'), up: make('button'),
                  go: make('button'), places: make('aside'), breadcrumbs: make('div'),
                  list: make('div'), newFolderName: make('input'),
                  createFolder: make('button'), chooseFolder: make('button'),
                  scanFolder: make('input'), exportFolder: make('input'),
                  connection: make('span'), projectName: make('span'),
                  emptyPreview: make('div'), viewerProcessing: make('div'),
                };
                elements.fileMenu.className = 'file-menu-popup hidden';
                elements.fileMenuButton.setAttribute('aria-expanded', 'false');
                elements.viewerProcessing.className = 'viewer-processing hidden';
                let open = false, closeCount = 0;
                elements.dialog.showModal = () => { open = true; };
                elements.dialog.close = () => { open = false; closeCount += 1; };
                elements.dialogState = () => ({open, closeCount});
                return elements;
              };
              globalThis.folderReply = (path, folders = []) => ({
                path,
                parent: path === '/' ? null : '/',
                writable: path !== '/readonly',
                places: [{name: 'Pictures', path: '/pictures'}, {name: 'Current', path}],
                breadcrumbs: [{name: 'Root', path: '/'}, {name: path.split('/').at(-1), path}],
                folders: folders.map(entry => (
                  typeof entry === 'string'
                    ? {name: entry, path: `${path}/${entry}`}
                    : {name: entry.name, path: `${path}/${entry.name}`, created_at: entry.created_at}
                )),
              });
              globalThis.flushProjectEvents = async () => {
                await Promise.resolve();
                await Promise.resolve();
                await new Promise(resolve => setTimeout(resolve, 0));
              };
            })()
            """
        )
        yield page


def test_dialog_lists_places_breadcrumbs_folders_and_empty_state(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const calls = [];
          const feature = new ProjectFeature({
            elements,
            request: async path => {
              calls.push(path);
              return path.includes('%2Fempty')
                ? folderReply('/empty')
                : folderReply('/start path', ['one', 'two']);
            },
            serializers: {openFolder: value => value, createFolder: value => value},
            readStartPath: () => '/start path',
          });
          feature.bind();
          await feature.open('project');
          const populated = {
            calls: calls.slice(),
            title: elements.title.textContent,
            path: elements.path.value,
            upDisabled: elements.up.disabled,
            upPath: elements.up.dataset.path,
            createDisabled: elements.createFolder.disabled,
            places: [...elements.places.children].map(item => [
              item.textContent, item.title, item.classList.contains('active'),
            ]),
            crumbs: [...elements.breadcrumbs.children].map(item => [item.textContent, item.title]),
            headers: [...elements.list.querySelectorAll('.folder-sort-button')].map(item => [
              item.textContent, item.dataset.sortKey, item.getAttribute('aria-sort'),
            ]),
            folders: [...elements.list.querySelectorAll('button.folder-entry')].map(item => [
              item.querySelector('.folder-entry-label').textContent,
              item.title,
              item.className,
            ]),
          };
          await feature.browse('/empty');
          const empty = {
            path: elements.path.value,
            text: elements.list.textContent,
            className: elements.list.firstElementChild.className,
          };
          feature.dispose();
          return {populated, empty};
        })()
        """
    )

    assert result == {
        "populated": {
            "calls": ["/api/folders?path=%2Fstart%20path"],
            "title": "Open folder",
            "path": "/start path",
            "upDisabled": False,
            "upPath": "/",
            "createDisabled": False,
            "places": [
                ["Pictures", "/pictures", False],
                ["Current", "/start path", True],
            ],
            "crumbs": [["Root", "/"], ["start path", "/start path"]],
            "headers": [
                ["Name", "name", "ascending"],
                ["Date created", "created_at", "none"],
            ],
            "folders": [
                ["one", "/start path/one", "folder-entry"],
                ["two", "/start path/two", "folder-entry"],
            ],
        },
        "empty": {"path": "/empty", "text": "No folders here", "className": "folder-empty"},
    }


def test_project_open_closes_and_emits_provisional_library_before_reply(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const events = [], requestChecks = [];
          let finishOpen;
          const feature = new ProjectFeature({
            elements,
            request: async (path, body) => {
              if (path.startsWith('/api/folders?')) return folderReply('/roll');
              requestChecks.push({path, body, dialog: elements.dialogState(), events: events.slice()});
              return new Promise(resolve => { finishOpen = resolve; });
            },
            serializers: {openFolder: value => ({open: value}), createFolder: value => value},
            readStartPath: () => '/roll',
            notify: (type, detail) => events.push([type, detail]),
          });
          feature.bind();
          await feature.open('project');
          elements.chooseFolder.click();
          // Choose first settles the dialog's folder, then sends the open.
          for (let i = 0; i < 20 && !finishOpen; i += 1) await Promise.resolve();
          const beforeReply = {
            dialog: elements.dialogState(),
            projectName: elements.projectName.textContent,
            empty: elements.emptyPreview.textContent,
            processing: !elements.viewerProcessing.classList.contains('hidden'),
            requestChecks: JSON.parse(JSON.stringify(requestChecks)),
          };
          finishOpen({project_path: '/roll/canonical', library: [{id: 'one'}, {id: 'two'}]});
          await flushProjectEvents();
          const answer = {
            beforeReply,
            projectPath: feature.projectPath,
            library: feature.library,
            scanFolder: elements.scanFolder.value,
            projectName: elements.projectName.textContent,
            empty: elements.emptyPreview.textContent,
            processing: !elements.viewerProcessing.classList.contains('hidden'),
            events,
          };
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result["beforeReply"] == {
        "dialog": {"open": False, "closeCount": 1},
        "projectName": "Opening /roll…",
        "empty": "Opening folder…",
        "processing": True,
        "requestChecks": [
            {
                "path": "/api/project/open",
                "body": {"open": {"path": "/roll"}},
                "dialog": {"open": False, "closeCount": 1},
                "events": [["opening", {"mode": "project", "path": "/roll", "library": []}]],
            }
        ],
    }
    assert result["projectPath"] == "/roll/canonical"
    assert result["library"] == [{"id": "one"}, {"id": "two"}]
    assert result["scanFolder"] == "/roll/canonical"
    assert result["projectName"] == "/roll/canonical"
    assert result["empty"] == "Preparing scans…"
    assert result["processing"] is True
    assert result["events"] == [
        ["opening", {"mode": "project", "path": "/roll", "library": []}],
        [
            "opened",
            {
                "mode": "project",
                "path": "/roll/canonical",
                "selectedPath": "/roll",
                "library": [{"id": "one"}, {"id": "two"}],
                "generation": None,
                "createdName": None,
            },
        ],
    ]


def test_scan_and_export_modes_update_only_their_required_paths(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const calls = [], events = [];
          const feature = new ProjectFeature({
            elements,
            request: async (path, body) => {
              calls.push([path, body ?? null]);
              if (path.startsWith('/api/folders?')) {
                const requested = decodeURIComponent(path.split('path=')[1]);
                return folderReply(requested);
              }
              return {project_path: '/scan/canonical', library: [{id: 'scan-one'}]};
            },
            serializers: {openFolder: value => value, createFolder: value => value},
            readStartPath: mode => mode === 'scan' ? '/scan' : '/exports',
            notify: (type, detail) => events.push([type, detail]),
          });
          feature.bind();
          await feature.open('export');
          elements.chooseFolder.click();
          await flushProjectEvents();
          const afterExport = {
            exportFolder: elements.exportFolder.value,
            scanFolder: elements.scanFolder.value,
            projectPath: feature.projectPath,
          };
          await feature.open('scan');
          elements.chooseFolder.click();
          await flushProjectEvents();
          const afterScan = {
            exportFolder: elements.exportFolder.value,
            scanFolder: elements.scanFolder.value,
            projectPath: feature.projectPath,
            library: feature.library,
          };
          feature.dispose();
          return {
            afterExport,
            afterScan,
            projectCalls: calls.filter(item => item[0] === '/api/project/open'),
            events,
          };
        })()
        """
    )

    assert result["afterExport"] == {
        "exportFolder": "/exports",
        "scanFolder": "",
        "projectPath": "",
    }
    assert result["afterScan"] == {
        "exportFolder": "/exports",
        "scanFolder": "/scan",
        "projectPath": "/scan/canonical",
        "library": [{"id": "scan-one"}],
    }
    assert result["projectCalls"] == [["/api/project/open", {"path": "/scan"}]]
    assert [event[0] for event in result["events"]] == ["opened", "opening", "opened"]
    assert result["events"][0][1] == {
        "mode": "export", "path": "/exports", "selectedPath": "/exports", "library": None
    }


def test_create_folder_uses_serializer_and_refreshes_new_path(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const calls = [];
          const feature = new ProjectFeature({
            elements,
            request: async (path, body) => {
              calls.push([path, body ?? null]);
              if (path === '/api/folders/create') return {path: '/parent/new roll'};
              const requested = decodeURIComponent(path.split('path=')[1]);
              return folderReply(requested);
            },
            serializers: {
              openFolder: value => value,
              createFolder: value => ({create: value}),
            },
            readStartPath: () => '/parent',
          });
          feature.bind();
          await feature.open('project');
          elements.newFolderName.value = ' new roll ';
          elements.createFolder.click();
          await flushProjectEvents();
          const answer = {
            calls,
            path: elements.path.value,
            name: elements.newFolderName.value,
            browserPath: feature.browserPath,
          };
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result == {
        "calls": [
            ["/api/folders?path=%2Fparent", None],
            [
                "/api/folders/create",
                {"create": {"parent": "/parent", "name": "new roll"}},
            ],
            ["/api/folders?path=%2Fparent%2Fnew%20roll", None],
        ],
        "path": "/parent/new roll",
        "name": "",
        "browserPath": "/parent/new roll",
    }


def test_opening_a_folder_made_with_new_folder_gives_its_name(browser):
    """User direction, 2026-11-02: a new folder's name becomes the scan prefix."""
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const events = [];
          const feature = new ProjectFeature({
            elements,
            request: async (path, body) => {
              if (path === '/api/folders/create') return {path: '/parent/new roll'};
              if (path === '/api/project/open') return {project_path: body.path, library: []};
              const requested = decodeURIComponent(path.split('path=')[1]);
              return folderReply(requested);
            },
            serializers: {openFolder: value => value, createFolder: value => value},
            readStartPath: () => '/parent',
            notify: (type, detail) => events.push([type, detail.createdName]),
          });
          feature.bind();
          await feature.open('project');
          elements.newFolderName.value = ' new roll ';
          elements.createFolder.click();
          await flushProjectEvents();
          elements.chooseFolder.click();
          await flushProjectEvents();
          await feature.open('project');
          await feature.browse('/parent');
          elements.chooseFolder.click();
          await flushProjectEvents();
          feature.dispose();
          return events.filter(([type]) => type === 'opened');
        })()
        """
    )

    assert result == [["opened", "new roll"], ["opened", None]]


def test_failed_packed_tiff_open_reports_exact_server_error(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const events = [];
          const message = 'frame-03.tiff: the packed TIFF file list does not match its manifest';
          const feature = new ProjectFeature({
            elements,
            request: async path => {
              if (path.startsWith('/api/folders?')) return folderReply('/bad-roll');
              throw new Error(message);
            },
            serializers: {openFolder: value => value, createFolder: value => value},
            readStartPath: () => '/bad-roll',
            notify: (type, detail) => events.push([type, {
              mode: detail.mode, path: detail.path, message: detail.message,
              library: detail.library,
            }]),
          });
          feature.bind();
          await feature.open('project');
          elements.chooseFolder.click();
          await flushProjectEvents();
          const answer = {
            dialog: elements.dialogState(),
            connection: elements.connection.textContent,
            projectName: elements.projectName.textContent,
            empty: elements.emptyPreview.textContent,
            processing: !elements.viewerProcessing.classList.contains('hidden'),
            events,
          };
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result == {
        "dialog": {"open": False, "closeCount": 1},
        "connection": "frame-03.tiff: the packed TIFF file list does not match its manifest",
        "projectName": "Folder open failed",
        "empty": "Could not open folder.",
        "processing": False,
        "events": [
            ["opening", {"mode": "project", "path": "/bad-roll", "library": []}],
            [
                "error",
                {
                    "mode": "project",
                    "path": "/bad-roll",
                    "message": "frame-03.tiff: the packed TIFF file list does not match its manifest",
                },
            ],
        ],
    }


def test_a_busy_scanner_names_the_folder_its_work_keeps(browser):
    """Opening a folder must say where running and queued scans still save."""
    result = browser.evaluate(
        """
        (async()=>{
          const {ProjectFeature}=globalThis.NkcolorProjectFeature;
          const elements=makeProjectElements();
          const prompts=[],events=[],requests=[];
          const feature=new ProjectFeature({
            elements,
            request:async(path,body)=>{requests.push([path,body]);
              return path.startsWith('/api/folders')
                ? folderReply('/roll/new')
                : {project_path:'/roll/new',project_generation:2,library:[]}},
            readStartPath:()=>'/roll/old',
            scannerHold:()=>({frames:3,folders:['/roll/old']}),
            confirmScannerHold:message=>{prompts.push(message);return false},
            notify:(type,detail)=>events.push([type,detail&&detail.mode]),
          }).bind();
          await feature.open('project');
          feature._browserPath='/roll/new';
          const declined=await feature._chooseFolder();
          await flushProjectEvents();
          return {declined,prompts,events,requests:requests.map(item=>item[0]),
            dialog:elements.dialogState(),projectName:elements.projectName.textContent};
        })()
        """
    )

    assert result["declined"] is None
    assert len(result["prompts"]) == 1
    message = result["prompts"][0]
    assert "The scanner is still working." in message
    assert "3 frames are scanning or waiting in the scanner queue." in message
    assert "/roll/old" in message
    assert "does not move it" in message
    assert "Open /roll/new now?" in message
    # A declined open leaves the picker open and sends no request.
    assert result["requests"] == ["/api/folders?path=%2Froll%2Fold"]
    assert result["dialog"]["open"] is True
    assert result["events"][-1] == ["open-declined", "project"]


def test_an_accepted_open_during_scanner_work_still_opens(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const {ProjectFeature}=globalThis.NkcolorProjectFeature;
          const elements=makeProjectElements();
          const prompts=[];
          const feature=new ProjectFeature({
            elements,
            request:async path=>(path.startsWith('/api/folders')
              ? folderReply('/roll/new')
              : {project_path:'/roll/new',project_generation:2,library:[]}),
            readStartPath:()=>'/roll/old',
            scannerHold:()=>({frames:1,folders:[]}),
            confirmScannerHold:message=>{prompts.push(message);return true},
          }).bind();
          feature._mode='project';
          feature._browserPath='/roll/new';
          const opened=await feature._chooseFolder();
          await flushProjectEvents();
          return {path:opened&&opened.path,prompts,
            projectName:elements.projectName.textContent};
        })()
        """
    )

    assert result["path"] == "/roll/new"
    assert result["projectName"] == "/roll/new"
    assert "1 frame is scanning or waiting in the scanner queue." in result["prompts"][0]
    # No folder is known for a thumbnail pass, so it promises nothing about one.
    assert "saves into" not in result["prompts"][0]
    assert "Opening another folder does not stop it." in result["prompts"][0]


def test_an_idle_scanner_opens_a_folder_without_a_question(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const {ProjectFeature}=globalThis.NkcolorProjectFeature;
          const elements=makeProjectElements();
          const prompts=[];
          const feature=new ProjectFeature({
            elements,
            request:async path=>(path.startsWith('/api/folders')
              ? folderReply('/roll/new')
              : {project_path:'/roll/new',project_generation:2,library:[]}),
            readStartPath:()=>'/roll/old',
            scannerHold:()=>null,
            confirmScannerHold:message=>{prompts.push(message);return true},
          }).bind();
          feature._mode='project';
          feature._browserPath='/roll/new';
          const opened=await feature._chooseFolder();
          await flushProjectEvents();
          return {path:opened&&opened.path,prompts};
        })()
        """
    )

    assert result["path"] == "/roll/new"
    assert result["prompts"] == []


def test_an_export_folder_never_asks_about_the_scanner(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const {ProjectFeature}=globalThis.NkcolorProjectFeature;
          const elements=makeProjectElements();
          const prompts=[];
          const feature=new ProjectFeature({
            elements,
            request:async path=>folderReply('/exports'),
            readStartPath:()=>'/roll/old',
            scannerHold:()=>({frames:2,folders:['/roll/old']}),
            confirmScannerHold:message=>{prompts.push(message);return false},
          }).bind();
          feature._mode='export';
          feature._browserPath='/exports';
          const chosen=await feature._chooseFolder();
          return {path:chosen&&chosen.path,prompts,
            exportFolder:elements.exportFolder.value};
        })()
        """
    )

    assert result["path"] == "/exports"
    assert result["prompts"] == []
    assert result["exportFolder"] == "/exports"


def test_choose_waits_for_the_folder_the_user_just_clicked(browser):
    """Reported defect: Choose right after a click opened the previous folder."""
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const opened = [];
          const answers = {};
          const feature = new ProjectFeature({
            elements,
            request: (path, body) => {
              if (path.startsWith('/api/folders?')) {
                const folder = decodeURIComponent(path.split('path=')[1]);
                if (folder === '/roll/new') return new Promise(resolve => { answers.slow = () => resolve(folderReply('/roll/new')); });
                return Promise.resolve(folderReply(folder || '/roll', ['new']));
              }
              opened.push(body.path);
              return Promise.resolve({project_path: body.path, library: []});
            },
            readStartPath: () => '/roll',
          });
          feature.bind();
          await feature.open('project');
          elements.list.querySelector('button[data-folder-path]').click();
          elements.chooseFolder.click();
          await flushProjectEvents();
          const beforeAnswer = opened.slice();
          answers.slow();
          await flushProjectEvents();
          const answer = {beforeAnswer, opened, projectPath: feature.projectPath};
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result == {"beforeAnswer": [], "opened": ["/roll/new"], "projectPath": "/roll/new"}


def test_choose_opens_a_typed_path_without_go(browser):
    """Reported defect: a typed path was ignored and the shown folder opened."""
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const opened = [];
          const feature = new ProjectFeature({
            elements,
            request: async (path, body) => {
              if (path.startsWith('/api/folders?')) {
                return folderReply(decodeURIComponent(path.split('path=')[1]) || '/roll');
              }
              opened.push(body.path);
              return {project_path: body.path, library: []};
            },
            readStartPath: () => '/roll/old',
          });
          feature.bind();
          await feature.open('project');
          elements.path.value = '/roll/typed';
          elements.chooseFolder.click();
          await flushProjectEvents();
          await flushProjectEvents();
          const answer = {opened, projectPath: feature.projectPath, shown: elements.path.value};
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result == {"opened": ["/roll/typed"], "projectPath": "/roll/typed", "shown": "/roll/typed"}


def test_a_late_answer_about_an_earlier_click_does_not_replace_the_newer_folder(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const waiting = {};
          const feature = new ProjectFeature({
            elements,
            request: path => {
              const folder = decodeURIComponent(path.split('path=')[1]);
              if (folder === '/roll/first') return new Promise(resolve => { waiting.first = () => resolve(folderReply('/roll/first')); });
              return Promise.resolve(folderReply(folder || '/roll'));
            },
            readStartPath: () => '/roll',
          });
          await feature.open('project');
          const first = feature.browse('/roll/first');
          await feature.browse('/roll/second');
          waiting.first();
          await first;
          const answer = {browserPath: feature.browserPath, shown: elements.path.value};
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result == {"browserPath": "/roll/second", "shown": "/roll/second"}


def test_open_folder_keeps_the_dialog_and_shows_why_when_the_server_does_not_answer(browser):
    # 2026-10-09 regression: with the server down, Open Folder showed the
    # dialog for one frame and closed it. The only report was the header text.
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const errors = [];
          let down = true;
          const feature = new ProjectFeature({
            elements,
            request: async path => {
              if (down) throw new TypeError('Failed to fetch');
              return folderReply('/roll', ['one']);
            },
            readStartPath: () => '/roll',
            notify: (type, detail) => { if (type === 'error') errors.push(detail.message); },
          });
          feature.bind();
          await feature.open('project');
          const failed = {
            dialog: elements.dialogState(),
            list: elements.list.textContent,
            className: elements.list.firstElementChild.className,
            role: elements.list.firstElementChild.getAttribute('role'),
            connection: elements.connection.textContent,
            errors: errors.slice(),
          };
          down = false;
          await feature.browse('/roll');
          const recovered = {
            dialog: elements.dialogState(),
            folders: [...elements.list.querySelectorAll('.folder-entry-label')].map(item => item.textContent),
          };
          feature.dispose();
          return {failed, recovered};
        })()
        """
    )

    assert result == {
        "failed": {
            "dialog": {"open": True, "closeCount": 0},
            "list": "Could not list folders. Failed to fetch",
            "className": "folder-empty folder-error",
            "role": "alert",
            "connection": "Failed to fetch",
            "errors": ["Failed to fetch"],
        },
        "recovered": {"dialog": {"open": True, "closeCount": 0}, "folders": ["one"]},
    }


def test_folder_list_sorts_by_name_and_date_created(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const feature = new ProjectFeature({
            elements,
            request: async path => {
              if (path.includes('%2Fsecond')) {
                return folderReply('/second', [
                  {name: 'Alpha', created_at: 1700000100},
                  {name: 'Beta', created_at: 1700000300},
                ]);
              }
              return folderReply('/rolls', [
                {name: 'Roll 10', created_at: 1700000200},
                {name: 'Roll 2', created_at: 1700000500},
                {name: 'No date'},
                {name: 'Roll 1', created_at: 1700000100},
              ]);
            },
            serializers: {openFolder: value => value, createFolder: value => value},
            readStartPath: () => '/rolls',
          });
          feature.bind();
          await feature.open('project');
          const snapshot = () => ({
            headers: [...elements.list.querySelectorAll('.folder-sort-button')].map(item => [
              item.dataset.sortKey,
              item.dataset.sortDirection || null,
              item.getAttribute('aria-sort'),
            ]),
            rows: [...elements.list.querySelectorAll('button.folder-entry')].map(item => [
              item.querySelector('.folder-entry-label').textContent,
              item.querySelector('.folder-entry-date').textContent,
            ]),
          });
          const initial = snapshot();
          elements.list.querySelector('[data-sort-key="name"]').click();
          const nameDesc = snapshot();
          elements.list.querySelector('[data-sort-key="created_at"]').click();
          const dateDesc = snapshot();
          elements.list.querySelector('[data-sort-key="created_at"]').click();
          const dateAsc = snapshot();
          await feature.browse('/second');
          const persisted = snapshot();
          elements.list.querySelector('[data-sort-key="name"]').click();
          const nameAsc = snapshot();
          feature.dispose();
          return {initial, nameDesc, dateDesc, dateAsc, persisted, nameAsc};
        })()
        """
    )

    assert result["initial"]["headers"] == [
        ["name", "asc", "ascending"],
        ["created_at", None, "none"],
    ]
    assert [row[0] for row in result["initial"]["rows"]] == [
        "No date",
        "Roll 1",
        "Roll 2",
        "Roll 10",
    ]
    assert result["initial"]["rows"][0][1] == ""
    assert result["initial"]["rows"][1][1] != ""

    assert result["nameDesc"]["headers"] == [
        ["name", "desc", "descending"],
        ["created_at", None, "none"],
    ]
    assert [row[0] for row in result["nameDesc"]["rows"]] == [
        "Roll 10",
        "Roll 2",
        "Roll 1",
        "No date",
    ]

    assert result["dateDesc"]["headers"] == [
        ["name", None, "none"],
        ["created_at", "desc", "descending"],
    ]
    assert [row[0] for row in result["dateDesc"]["rows"]] == [
        "Roll 2",
        "Roll 10",
        "Roll 1",
        "No date",
    ]

    assert result["dateAsc"]["headers"] == [
        ["name", None, "none"],
        ["created_at", "asc", "ascending"],
    ]
    assert [row[0] for row in result["dateAsc"]["rows"]] == [
        "Roll 1",
        "Roll 10",
        "Roll 2",
        "No date",
    ]

    assert result["persisted"]["headers"] == [
        ["name", None, "none"],
        ["created_at", "asc", "ascending"],
    ]
    assert [row[0] for row in result["persisted"]["rows"]] == ["Alpha", "Beta"]

    assert result["nameAsc"]["headers"] == [
        ["name", "asc", "ascending"],
        ["created_at", None, "none"],
    ]
    assert [row[0] for row in result["nameAsc"]["rows"]] == ["Alpha", "Beta"]


def test_export_folder_follows_the_open_project_folder(browser):
    # Each row: the Export folder field, the previous project folder, the new
    # project folder, and the field that the user must see afterwards.
    cases = [
        # The field holds the previous folder or a folder inside it: it moves.
        ["/scans/old", "/scans/old", "/scans/new", "/scans/new"],
        ["/scans/old/exports", "/scans/old", "/scans/new", "/scans/new/exports"],
        ["/scans/old/exports/web", "/scans/old", "/scans/new", "/scans/new/exports/web"],
        ["/scans/old/exports/", "/scans/old/", "/scans/new/", "/scans/new/exports"],
        # An empty field gets the default folder under the new project folder.
        ["", "/scans/old", "/scans/new", "/scans/new/exports"],
        ["", "", "/scans/new", "/scans/new/exports"],
        # A folder outside the previous project folder belongs to the user.
        ["/pictures", "/scans/old", "/scans/new", "/pictures"],
        ["/Users/x/Pictures", "/scans/old", "/scans/new", "/Users/x/Pictures"],
        ["/scans", "/scans/old", "/scans/new", "/scans"],
        # A sibling that only shares the name prefix is not inside the folder.
        ["/scans/old2/exports", "/scans/old", "/scans/new", "/scans/old2/exports"],
        ["/scans/old-exports", "/scans/old", "/scans/new", "/scans/old-exports"],
        # The first folder of a session leaves a typed folder alone.
        ["/pictures", "", "/scans/new", "/pictures"],
        # Windows paths: backslashes, a trailing backslash, and letter case.
        ["C:\\scans\\old\\exports", "C:\\scans\\old", "C:\\scans\\new",
         "C:\\scans\\new\\exports"],
        ["c:\\SCANS\\Old\\exports\\", "C:\\scans\\old\\", "D:\\film\\new\\",
         "D:\\film\\new\\exports"],
        ["C:/scans/old/exports", "C:\\scans\\old", "C:\\scans\\new", "C:\\scans\\new\\exports"],
        ["C:\\scans\\old2\\exports", "C:\\scans\\old", "C:\\scans\\new", "C:\\scans\\old2\\exports"],
        ["C:\\Pictures", "C:\\scans\\old", "C:\\scans\\new", "C:\\Pictures"],
        ["", "C:\\scans\\old", "C:\\scans\\new", "C:\\scans\\new\\exports"],
        # A path on another case-sensitive tree does not fold letter case.
        ["/scans/OLD/exports", "/scans/old", "/scans/new", "/scans/OLD/exports"],
    ]
    result = browser.evaluate(
        f"""
        (async () => {{
          const {{ProjectFeature, exportFolderAfterProjectChange}} = globalThis.NkcolorProjectFeature;
          const cases = {json.dumps(cases)};
          const pure = cases.map(([field, previous, next]) =>
            exportFolderAfterProjectChange(field, previous, next));
          // The same rule runs when the feature takes a new project folder.
          const viaFeature = cases.map(([field, previous, next]) => {{
            const elements = makeProjectElements();
            const feature = new ProjectFeature({{
              elements, request: async () => ({{}}), readStartPath: () => '',
            }});
            feature.setProject(previous, []);
            elements.exportFolder.value = field;
            feature.setProject(next, []);
            return elements.exportFolder.value;
          }});
          // Taking the same folder again must not touch an empty field.
          const elements = makeProjectElements();
          const feature = new ProjectFeature({{
            elements, request: async () => ({{}}), readStartPath: () => '',
          }});
          feature.setProject('/scans/new', []);
          elements.exportFolder.value = '';
          feature.setProject('/scans/new', [{{id: 'one'}}]);
          return {{pure, viaFeature, unchangedFolder: elements.exportFolder.value}};
        }})()
        """
    )

    expected = [case[3] for case in cases]
    assert result["pure"] == expected
    assert result["viaFeature"] == expected
    assert result["unchangedFolder"] == ""


def test_the_file_menu_closes_on_a_press_outside_it_and_on_escape(browser):
    """User report (2026-12-04): "the file menu does not soft dismiss"."""
    result = browser.evaluate(
        """
        (() => {
          const {ProjectFeature} = globalThis.NkcolorProjectFeature;
          const elements = makeProjectElements();
          const menu = document.createElement('span');
          menu.append(elements.fileMenuButton, elements.fileMenu);
          const item = document.createElement('button');
          elements.fileMenu.append(item);
          const outside = document.createElement('div');
          document.body.append(menu, outside);
          const feature = new ProjectFeature({
            elements, request: async () => folderReply('/'),
            serializers: {openFolder: value => value, createFolder: value => value},
            readStartPath: () => '/',
          });
          feature.bind();
          const press = target => target.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
          const state = () => [elements.fileMenu.classList.contains('hidden'),
                               elements.fileMenuButton.getAttribute('aria-expanded')];
          elements.fileMenuButton.click();
          const opened = state();
          press(item);
          const insidePress = state();
          press(outside);
          const outsidePress = state();
          elements.fileMenuButton.click();
          document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          const escaped = state();
          const focused = document.activeElement === elements.fileMenuButton;
          feature.dispose();
          menu.remove(); outside.remove();
          return {opened, insidePress, outsidePress, escaped, focused};
        })()
        """
    )

    assert result == {
        "opened": [False, "true"],
        "insidePress": [False, "true"],
        "outsidePress": [True, "false"],
        "escaped": [True, "false"],
        "focused": True,
    }
