"""A late answer about the old folder must not replace the new one.

Reported defect: after Open Folder the header switched back and forth between
the old folder and the new one, so the user could not tell which folder the
application was using.
"""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture
def browser():
    with running_browser() as page:
        yield page


SETUP = """
  sessionFeature.stopPolling();scanFeature.stopMediaPolling();
  const original=apiClient.request.bind(apiClient);
  let releaseOpen=null;
  apiClient.request=(path,body,options)=>{
    if(path==='/api/project/open'){
      return new Promise(resolve=>{releaseOpen=()=>resolve({
        project_path:'/roll/new',project_generation:5,library:[]})});
    }
    if(path.startsWith('/api/'))return Promise.resolve({});
    return original(path,body,options);
  };
  const envelope=(path,generation)=>({
    server_id:'race',revision:1,author:'other',state:null,
    project_path:path,project_generation:generation,
    active_capture_id:null,library:[],job:null,
  });
  const header=()=>document.getElementById('projectName').textContent;
"""


def test_a_stale_answer_during_and_after_an_open_never_shows_the_old_folder(browser):
    result = browser.evaluate(
        """
        (async()=>{
        """ + SETUP + """
          const steps={};
          await observeSessionEnvelope(envelope('/roll/old',4));
          steps.start=header();

          projectFeature._mode='project';
          projectFeature._browserPath='/roll/new';
          const opening=projectFeature._chooseFolder();
          await new Promise(resolve=>setTimeout(resolve,0));
          steps.opening=header();

          // A poll that ran during the open still answers with the old folder.
          await observeSessionEnvelope(envelope('/roll/old',4));
          steps.duringOpen=header();

          releaseOpen();
          await opening;
          steps.opened=header();

          // A poll that started before the open lands after it.
          await observeSessionEnvelope(envelope('/roll/old',4));
          steps.lateOld=header();

          await observeSessionEnvelope(envelope('/roll/new',5));
          steps.fresh=header();

          // Another browser opens a third folder. That answer is newer.
          await observeSessionEnvelope(envelope('/roll/third',6));
          steps.other=header();

          apiClient.request=original;
          return steps;
        })()
        """
    )

    assert result["start"] == "/roll/old"
    assert result["opening"] == "Opening /roll/new…"
    assert result["duringOpen"] == "Opening /roll/new…"
    assert result["opened"] == "/roll/new"
    assert result["lateOld"] == "/roll/new"
    assert result["fresh"] == "/roll/new"
    assert result["other"] == "/roll/third"


def test_a_failed_open_lets_the_next_answer_through(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const original=apiClient.request.bind(apiClient);
          apiClient.request=(path,body,options)=>{
            if(path==='/api/project/open')return Promise.reject(new Error('no folder'));
            if(path.startsWith('/api/'))return Promise.resolve({});
            return original(path,body,options);
          };
          const envelope=(path,generation)=>({
            server_id:'race',revision:1,author:'other',state:null,
            project_path:path,project_generation:generation,
            active_capture_id:null,library:[],job:null,
          });
          const header=()=>document.getElementById('projectName').textContent;
          const steps={};
          projectFeature._mode='project';
          projectFeature._browserPath='/roll/broken';
          await projectFeature._chooseFolder();
          steps.failed=header();
          await observeSessionEnvelope(envelope('/roll/old',7));
          steps.recovered=header();
          apiClient.request=original;
          return steps;
        })()
        """
    )

    assert result["failed"] == "Folder open failed"
    assert result["recovered"] == "/roll/old"
