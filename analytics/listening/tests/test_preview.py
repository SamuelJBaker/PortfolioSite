from tastemap import pipeline, preview

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_previews_render_from_the_exported_json(synthetic_cfg, tmp_path):
    pipeline.build(synthetic_cfg)
    docs = tmp_path / "docs-copy"
    docs.mkdir()
    (docs / "polar_eras.png").write_bytes(b"old image")
    written = preview.run(synthetic_cfg, docs_dir=docs)
    assert not (docs / "polar_eras.png").exists()  # the replaced image is removed
    assert [path.name for path in written] == ["tsne_map.png", "polar_windows.png", "drift.png"]
    for path in written:
        data = path.read_bytes()
        assert data.startswith(PNG_MAGIC) and len(data) > 5000
        assert (docs / path.name).read_bytes() == data


def test_cluster_styles_fall_back_to_muted():
    assert preview._cluster_style(0, "#a3a3a3") == ("#3987e5", "o")
    assert preview._cluster_style(-1, "#a3a3a3") == ("#a3a3a3", "o")
    assert preview._cluster_style(99, "#a3a3a3") == ("#a3a3a3", "o")
    assert len(preview.CLUSTER_COLORS) == len(preview.CLUSTER_MARKERS) == 8


def test_null_axes_render_and_scale_to_the_display_range(synthetic_cfg, tmp_path):
    import json

    pipeline.build(synthetic_cfg)
    path = synthetic_cfg.out_dir / "taste.v1.json"
    doc = json.loads(path.read_bytes())
    doc["windows"][0]["values"]["discovery"] = None
    doc["windows"][1]["values"]["replay"] = None
    preview.draw_polar(doc, synthetic_cfg, tmp_path / "polar.png")
    assert (tmp_path / "polar.png").read_bytes().startswith(PNG_MAGIC)

    axis = {"display_min": 0.2, "display_max": 0.6}
    assert preview._scaled(0.2, axis) == 0.0 and preview._scaled(0.6, axis) == 1.0
    assert abs(preview._scaled(0.4, axis) - 0.5) < 1e-9
    assert preview._scaled(None, axis) != preview._scaled(None, axis)  # NaN
