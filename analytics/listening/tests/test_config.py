from tastemap.cli import STAGES, build_parser
from tastemap.config import DEFAULT_CONFIG_PATH, load_config


def test_defaults_match_the_spec():
    cfg = load_config(env={})
    assert cfg.timezone == "America/New_York"
    assert cfg.listenbrainz.user == "Bobcat908"
    assert cfg.sessions.session_gap_minutes == 30
    assert cfg.embed.min_artist_plays == 3
    assert (cfg.embed.behavior_dim, cfg.embed.content_dim) == (32, 32)
    assert cfg.embed.alpha == 0.8
    assert cfg.embed.behavior_method == "sgns" and cfg.embed.sppmi_shift_k == 1
    assert cfg.embed.impute_k == 10
    assert cfg.project.max_map_artists == 600
    assert (cfg.project.min_cluster_size, cfg.project.min_samples) == (12, 1)
    assert cfg.project.attach_k == 5
    assert cfg.eras.min_window_listens == 60
    assert cfg.eras.max_eras == 12
    assert cfg.profile.half_life_days == 90
    assert cfg.profile.discovery_lookback_days == 30 and cfg.profile.replay_lookback_days == 7
    assert cfg.profile.min_eligible_listens == 150
    assert cfg.root == DEFAULT_CONFIG_PATH.parent


def test_history_start_is_local_midnight_and_validated(tmp_path):
    cfg = load_config(env={})
    assert cfg.history_start.isoformat() == "2022-01-01"
    # Midnight in America/New_York on 2022-01-01 is 05:00 UTC.
    assert cfg.history_start_ts == 1641013200

    text = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")
    line = 'history_start = "2022-01-01"'
    assert line in text
    empty = tmp_path / "empty.toml"
    empty.write_text(text.replace(line, 'history_start = ""'), encoding="utf-8")
    assert load_config(empty, env={}).history_start_ts is None
    assert load_config(empty, env={}).config_hash != cfg.config_hash
    bad = tmp_path / "bad.toml"
    bad.write_text(text.replace(line, 'history_start = "2022"'), encoding="utf-8")
    try:
        load_config(bad, env={})
    except ValueError as exc:
        assert "history_start" in str(exc)
    else:
        raise AssertionError("expected a history_start error")


def test_env_overrides_user_and_changes_hash():
    base = load_config(env={})
    other = load_config(env={"LISTENBRAINZ_USER": "someone"})
    assert other.listenbrainz.user == "someone"
    assert base.config_hash != other.config_hash
    assert base.config_hash == load_config(env={}).config_hash


def test_cli_stages():
    assert STAGES == ("fetch", "enrich", "build", "preview", "all")
    assert build_parser().parse_args(["build", "--behavior", "sgns"]).behavior == "sgns"
