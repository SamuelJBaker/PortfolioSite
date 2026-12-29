from tastemap import pipeline, preview

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_previews_render_from_the_exported_json(synthetic_cfg, tmp_path):
    pipeline.build(synthetic_cfg)
    docs = tmp_path / "docs-copy"
    written = preview.run(synthetic_cfg, docs_dir=docs)
    assert [path.name for path in written] == ["tsne_map.png", "polar_eras.png", "drift.png"]
    for path in written:
        data = path.read_bytes()
        assert data.startswith(PNG_MAGIC) and len(data) > 5000
        assert (docs / path.name).read_bytes() == data


def test_cluster_styles_fall_back_to_muted():
    assert preview._cluster_style(0, "#a3a3a3") == ("#3987e5", "o")
    assert preview._cluster_style(-1, "#a3a3a3") == ("#a3a3a3", "o")
    assert preview._cluster_style(99, "#a3a3a3") == ("#a3a3a3", "o")
    assert len(preview.CLUSTER_COLORS) == len(preview.CLUSTER_MARKERS) == 8
