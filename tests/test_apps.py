"""The table of applications the lab can open."""

import pytest

from apprentice import apps


def test_no_name_means_fibu_as_today():
    assert apps.get(None) == apps.get("fibu")
    assert apps.get("fibu")["exe"] == "dist\\FibuEingang.exe"
    assert apps.get("fibu")["process"] == "FibuEingang"


def test_acme_starts_without_its_login_and_resets_with_it():
    row = apps.get("acme")
    assert row["exe"] == "dist\\AcmeBM2003.exe"
    assert row["process"] == "AcmeBM2003"
    assert apps.launch(row, reset=False)["args"] == ["/nologin"]
    assert apps.launch(row, reset=True)["args"] == ["/nologin", "/reset"]


def test_fibu_launch_is_what_the_worker_did_by_itself():
    row = apps.get("fibu")
    assert apps.launch(row, reset=False) == {
        "exe": "dist\\FibuEingang.exe", "process": "FibuEingang", "reset": False, "args": []}
    assert apps.launch(row, reset=True)["args"] == ["/reset"]


def test_an_unknown_name_is_refused_with_the_known_ones():
    with pytest.raises(apps.UnknownApp) as caught:
        apps.get("sap")
    assert "There is no application called 'sap'." in str(caught.value)
    assert "fibu, acme" in str(caught.value)


def test_a_skill_finds_its_application_by_process():
    taught = {"process": "AcmeBM2003", "exe": "C:\\apprentice\\guest\\dist\\AcmeBM2003.exe"}
    assert apps.name_for("acmebm2003") == "acme"
    assert apps.launch(taught, reset=True) == {
        "exe": "dist\\AcmeBM2003.exe", "process": "AcmeBM2003", "reset": True, "args": ["/nologin", "/reset"]}


def test_an_application_outside_the_table_restarts_from_dist_without_arguments():
    taught = {"process": "OldLedger", "exe": "C:\\apprentice\\guest\\dist\\OldLedger.exe"}
    assert apps.name_for("OldLedger") is None
    assert apps.launch(taught, reset=True) == {
        "exe": "dist\\OldLedger.exe", "process": "OldLedger", "reset": True, "args": []}
