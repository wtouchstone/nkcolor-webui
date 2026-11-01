import pytest

from nkcolor_webui.dust import nkscan_dust_supported, prepare_scan_options, selected_mode


def test_built_in_dust_is_available_for_both_medium_format_scanners():
    assert nkscan_dust_supported("LS-9000 ED")
    assert nkscan_dust_supported("LS-8000 ED")
    assert nkscan_dust_supported("SUPER COOLSCAN 8000 ED")


def test_built_in_dust_selection_sets_required_nkscan_flags():
    assert selected_mode({"ir_dust_removal": "during_scan"}) == "during_scan"
    assert selected_mode({"ir_dust_removal": "after_scan"}) == "after_scan"
    assert selected_mode({"ir_dust_removal": "none"}) == "none"

    enabled = prepare_scan_options({"ir_dust_removal": "during_scan"})
    assert enabled["infrared"] is False
    assert enabled["clean"] is True

    retained = prepare_scan_options({"ir_dust_removal": "after_scan"})
    assert retained["infrared"] is True
    assert retained["clean"] is False

    disabled = prepare_scan_options({"ir_dust_removal": "none"})
    assert disabled["infrared"] is False
    assert disabled["clean"] is False


def test_unknown_ir_dust_mode_is_rejected():
    with pytest.raises(ValueError, match="unknown IR dust-removal mode"):
        selected_mode({"ir_dust_removal": "openice"})
