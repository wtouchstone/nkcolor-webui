"""The hidden attribute must win over every display rule in the stylesheet.

Reported defect: every negative in the Edit pane showed the "no Nikon data"
mark, with empty hover text. The card hid the mark with the `hidden`
attribute, but `.edit-frame-card span{display:block}` overrode the browser's
own `[hidden]` rule, so the empty mark still drew.
"""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


def test_an_edit_card_without_a_warning_draws_no_mark():
    with running_browser() as page:
        result = page.evaluate(
            """
            (async()=>{
              const adapter={mode:'edit',action:()=>{},className:()=>'edit-frame-card',
                createMedia:()=>document.createElement('img'),loadImage:()=>{},releaseImage:()=>{},dispose:()=>{}};
              const make=warning=>{
                const card=new NkcolorFrameCard.FrameCard(adapter,{key:`capture:${warning||'none'}`,
                  captureId:'x',interactive:true,selectable:true,caption:'Frame',warning,title:warning,
                  image:{source:'data:image/gif;base64,R0lGODlhAQABAAAAACw=',alt:''}});
                card.element.classList.add('edit-frame-card');
                const host=document.createElement('div');
                host.style.cssText='position:fixed;left:20px;top:20px;width:200px';
                document.body.append(host);host.append(card.element);
                const mark=card.element.querySelector('.nikon-warning');
                return {display:getComputedStyle(mark).display,title:mark.title};
              };
              return {none:make(''),some:make('No complete Nikon capture evidence.')};
            })()
            """
        )

    assert result["none"]["display"] == "none"
    assert result["some"]["display"] != "none"
    assert result["some"]["title"] == "No complete Nikon capture evidence."
