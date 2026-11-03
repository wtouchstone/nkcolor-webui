"""Real-browser checks for the interface rules of 2026-10-09.

Each test covers one reported defect or request:
- one scroll bar in Preferences,
- Lightness | Chroma | Hue shown at once,
- legible Nikon hue parts,
- hovered-pixel lines and numbers on the top histogram,
- neutral grey styling,
- one single-line slider component with plain-text values.
"""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        page.call("Emulation.setDeviceMetricsOverride", {
            "width": 1440, "height": 700, "deviceScaleFactor": 1, "mobile": False,
        })
        yield page


def test_preferences_has_one_scroll_bar(browser):
    # Before: the form inherited the dialog's border-box height, so it was
    # 2 px taller than the dialog and both of them scrolled.
    result = browser.evaluate(
        """
        (async()=>{
          document.getElementById('fileMenuButton').click();
          document.getElementById('preferencesButton').click();
          await new Promise(resolve=>setTimeout(resolve,100));
          const dialog=document.getElementById('preferencesDialog'),form=dialog.querySelector('form');
          const answer={open:dialog.open,dialogOverflow:getComputedStyle(dialog).overflowY,
            dialogScrolls:dialog.scrollHeight>dialog.clientHeight,
            formScrolls:form.scrollHeight>form.clientHeight,formOverflow:getComputedStyle(form).overflowY};
          dialog.close();return answer;
        })()
        """
    )

    assert result == {
        "open": True, "dialogOverflow": "hidden", "dialogScrolls": False,
        "formScrolls": True, "formOverflow": "auto",
    }


def test_lch_channels_are_all_visible_and_one_click_selects(browser):
    result = browser.evaluate(
        """
        (async()=>{
          document.querySelector('.tab[data-tab="edit"]').click();
          document.getElementById('lchSection').open=true;
          const group=document.getElementById('lchCurveChannel');
          const buttons=[...group.querySelectorAll('button')];
          const visible=buttons.map(button=>[button.textContent,button.title,button.getBoundingClientRect().width>0]);
          buttons[2].click();
          const hue={channel:editColorFeature.lchChannel,checked:buttons.map(b=>b.getAttribute('aria-checked')),
            hueMode:document.getElementById('lchCurvePlot').classList.contains('hue-mode')};
          buttons[1].click();
          const chroma={channel:editColorFeature.lchChannel,
            hueMode:document.getElementById('lchCurvePlot').classList.contains('hue-mode')};
          buttons[0].click();
          return{select:group.localName,role:group.getAttribute('role'),visible,hue,chroma,
            back:editColorFeature.lchChannel};
        })()
        """
    )

    assert result == {
        "select": "div",
        "role": "radiogroup",
        "visible": [
            # No teaching hover text on the buttons (user direction, 2026-10-09).
            ["Lightness", "", True],
            ["Chroma", "", True],
            ["Hue", "", True],
        ],
        "hue": {"channel": "hue", "checked": ["false", "false", "true"], "hueMode": True},
        "chroma": {"channel": "chroma", "hueMode": False},
        "back": "lightness",
    }


def test_nikon_hue_parts_take_theme_colours_from_the_stylesheet(browser):
    # Before: black markers, a black-and-grey groove, and a grey bevel button
    # were drawn on the dark panel and could not be seen.
    result = browser.evaluate(
        """
        (async()=>{
          document.querySelector('.tab[data-tab="edit"]').click();
          document.getElementById('lchSection').open=true;
          editColorFeature.setLchChannel('hue');
          const parts=document.getElementById('lchHueParts');
          const fill=selector=>getComputedStyle(parts.querySelector(selector)).fill;
          const answer={inlineFills:[...parts.querySelectorAll('[fill="#000"],[fill="#c0c0c0"],[stroke="#505050"]')].length,
            marker:fill('[data-hue-part="offset"] .hue-marker'),
            button:fill('.hue-range-button rect'),label:fill('.hue-range-button text'),
            groove:getComputedStyle(parts.querySelector('.hue-groove')).stroke,
            frame:getComputedStyle(parts.querySelector('.hue-frame')).stroke,
            range:parts.querySelector('.hue-range-button text').textContent};
          editColorFeature.setLchChannel('lightness');return answer;
        })()
        """
    )

    assert result == {
        "inlineFills": 0,
        "marker": "rgb(216, 216, 216)",
        "button": "rgb(41, 41, 41)",
        "label": "rgb(239, 239, 239)",
        "groove": "rgb(110, 110, 110)",
        "frame": "rgb(110, 110, 110)",
        "range": "60",
    }


def test_hovered_pixel_draws_dotted_lines_and_numbers_on_the_top_histogram(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const canvas=document.getElementById('histogramCombined'),readout=document.getElementById('histogramReadout');
          const context=canvas.getContext('2d');
          const column=value=>Math.round(4+NkcolorHistogramView.bucketPosition(value,96)*(canvas.width-8));
          const lit=x=>{const data=context.getImageData(x,4,1,canvas.height-8).data;let count=0;
            for(let i=0;i<data.length;i+=4)if(data[i+3]>0)count+=1;return count};
          editColorFeature.setToneProbe(null);
          const before={red:lit(column(200)),text:readout.textContent};
          editColorFeature.setToneProbe({source:[1,2,3],live:[200,100,20],beforeHue:[200,100,20]});
          const during={red:lit(column(200)),green:lit(column(100)),blue:lit(column(20)),
            rgb:lit(column(Math.round(.2126*200+.7152*100+.0722*20))),
            text:[...readout.children].map(item=>[item.textContent,item.className])};
          editColorFeature.setToneProbe(null);
          const after={red:lit(column(200)),text:readout.textContent,height:readout.offsetHeight};
          return{before,during,after};
        })()
        """
    )

    # Only the horizontal grid lines cross a column when no pixel is hovered.
    assert result["before"]["red"] < 10 and result["before"]["text"] == ""
    assert all(result["during"][name] > 20 for name in ("red", "green", "blue", "rgb"))
    assert result["during"]["text"] == [
        ["RGB 115", "probe-value probe-white"],
        ["R 200", "probe-value probe-red"],
        ["G 100", "probe-value probe-green"],
        ["B 20", "probe-value probe-blue"],
    ]
    assert result["after"]["red"] == result["before"]["red"] and result["after"]["text"] == ""
    # The empty readout keeps its line so the sidebar does not move.
    assert result["after"]["height"] == 16


def test_interface_greys_have_no_blue_cast(browser):
    result = browser.evaluate(
        """
        (()=>{
          const root=getComputedStyle(document.documentElement);
          const names=['--bg','--panel','--panel2','--line','--text','--muted'];
          const hex=value=>value.trim().replace('#','');
          return names.map(name=>{const h=hex(root.getPropertyValue(name));return[name,h.slice(0,2)===h.slice(2,4)&&h.slice(2,4)===h.slice(4,6)]});
        })()
        """
    )

    assert all(neutral for _name, neutral in result), result


def test_every_slider_is_one_line_with_a_right_aligned_plain_value(browser):
    # Before: Digital ROC and GEM used two lines and their values were boxed
    # text fields; the matrix and analog gain rows each had their own layout.
    result = browser.evaluate(
        """
        (async()=>{
          document.querySelector('.tab[data-tab="edit"]').click();
          for(const id of ['nikonEnhancementsSection','colorBalanceSection','basicAdjustmentsSection'])document.getElementById(id).open=true;
          await new Promise(resolve=>setTimeout(resolve,50));
          const ranges=[...document.querySelectorAll('#editPanel input[type=range]')];
          const rows=ranges.map(input=>{
            const row=input.closest('.slider-row'),value=row?.querySelector('.slider-value');
            if(!row||!value)return[input.id,'no shared row'];
            const label=row.querySelector('.slider-label').getBoundingClientRect(),track=input.getBoundingClientRect(),
              box=value.getBoundingClientRect(),rowBox=row.getBoundingClientRect(),style=getComputedStyle(value);
            const middle=rect=>rect.top+rect.height/2;
            return[input.id,Math.abs(middle(label)-middle(track))<4&&Math.abs(middle(box)-middle(track))<4,
              Math.abs(box.right-rowBox.right)<1,style.textAlign,style.borderTopColor,style.backgroundColor];
          });
          return rows;
        })()
        """
    )

    assert len(result) >= 15
    for row in result:
        assert row[1:] == [True, True, "right", "rgba(0, 0, 0, 0)", "rgba(0, 0, 0, 0)"], row


def test_disabled_controls_keep_their_reason_in_hover_text(browser):
    # 2026-10-09: ROC and GEM stay disabled with their reason inside the shared
    # slider rows; the DEE sliders are disabled while Digital DEE is off and
    # carry no hover text (user direction); the dust select carries its label's hover text, and
    # a disabled select lets the pointer reach that label.
    result = browser.evaluate(
        """
        (()=>{
          const group=document.getElementById('nikonEnhancementProcessors');
          const style=getComputedStyle(group);
          const ids=['enhancementRoc','enhancementGem','enhancementDeeShadow','enhancementDeeHighlight','enhancementDeeThreshold'];
          const select=document.getElementById('editorDustRemoval'),label=document.getElementById('editorDustRemovalControl');
          return{inline:group.getAttribute('style'),border:style.borderTopWidth,padding:style.paddingTop,
            disabled:ids.every(id=>document.getElementById(id).matches(':disabled')),
            reasons:['enhancementRoc','enhancementGem'].every(id=>document.getElementById(id).title.startsWith('Unavailable.')),
            deeTitles:ids.slice(2).every(id=>!document.getElementById(id).title),
            selectTitle:select.title===label.title&&select.title.length>0,
            selectPointer:getComputedStyle(select).pointerEvents,
            diagnose:document.getElementById('bandingDiagnostics').textContent};
        })()
        """
    )

    assert result == {
        "inline": None, "border": "0px", "padding": "0px", "disabled": True, "reasons": True,
        "deeTitles": True, "selectTitle": True, "selectPointer": "none", "diagnose": "Banding diagnostics",
    }
