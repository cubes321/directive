"""The headless runner's dispatch printing.

`play_turn` returns a dispatch stream whose "commander" is *usually* a dossier
id - but "staff" (every turn) and "okh" (on an objective event) are in there too,
and neither has a dossier. Indexing `campaign.dossiers` directly crashed the
runner on turn 1 of every game.
"""

from commanders.runlog import resolve_log_dir
from play_campaign import create_run_dirs, dispatch_label
from verify_turn import clean_log_dir


class FakeDossier:
    def __init__(self, name, side):
        self.name = name
        self.side = side


DOSSIERS = {"guderian": FakeDossier("Generaloberst Heinz Guderian", "axis")}


def test_commander_dispatch_is_labelled_with_name_and_side():
    assert dispatch_label(DOSSIERS, "guderian") == "Generaloberst Heinz Guderian (axis)"


def test_staff_dispatch_does_not_need_a_dossier():
    assert dispatch_label(DOSSIERS, "staff") == "STAFF"


def test_okh_dispatch_does_not_need_a_dossier():
    assert dispatch_label(DOSSIERS, "okh") == "OKH"


def test_create_run_dirs_creates_scoped_campaign_and_turns_dirs(tmp_path):
    run_dir, campaign_dir, turns_dir = create_run_dirs(tmp_path)
    assert run_dir.name.startswith("run-")
    assert campaign_dir.is_dir()
    assert turns_dir.is_dir()
    assert resolve_log_dir(None, tmp_path) == campaign_dir


def test_verify_clean_log_dir_removes_transcripts_and_tokens(tmp_path):
    (tmp_path / "turn01_guderian.json").write_text("{}", encoding="utf-8")
    (tmp_path / "tokens.jsonl").write_text("{}\n", encoding="utf-8")
    clean_log_dir(tmp_path)
    assert not (tmp_path / "turn01_guderian.json").exists()
    assert not (tmp_path / "tokens.jsonl").exists()
