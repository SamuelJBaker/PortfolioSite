from tastemap.cli import STAGES, build_parser
from tastemap.config import DEFAULT_CONFIG_PATH, load_config


def test_defaults_match_the_spec():
    cfg = load_config(env={})
    assert cfg.timezone == "America/New_York"
    assert cfg.listenbrainz.user == "Bobcat908"
    assert cfg.sessions.session_gap_minutes == 30
    assert cfg.embed.min_artist_plays == 3
    assert (cfg.embed.behavior_dim, cfg.embed.content_dim) == (32, 32)
    assert cfg.embed.alpha == 0.65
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


def test_env_overrides_user_and_changes_hash():
    base = load_config(env={})
    other = load_config(env={"LISTENBRAINZ_USER": "someone"})
    assert other.listenbrainz.user == "someone"
    assert base.config_hash != other.config_hash
    assert base.config_hash == load_config(env={}).config_hash


def test_cli_stages():
    assert STAGES == ("fetch", "enrich", "build", "preview", "all")
    assert build_parser().parse_args(["build", "--behavior", "sgns"]).behavior == "sgns"
