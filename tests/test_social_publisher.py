from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.config import load_config
from integrations.social_publisher import (
    BRAND_INFO,
    InstagramPublisher,
    SocialPublisher,
    TikTokPublisher,
    YouTubePublisher,
    build_publish_pack,
    find_latest_app_videos,
)


def test_build_publish_pack_all_apps() -> None:
    expected_repos = {
        "clipcut": "github.com/NTMatias/clipcut",
        "safetune": "github.com/NTMatias/safetune",
        "streamlite": "github.com/NTMatias/streamlite",
        "video_engine": "github.com/NTMatias/NTM-Video-Engine",
    }
    for app, repo in expected_repos.items():
        pack = build_publish_pack(app, Path(f"output/{app}_test.mp4"))
        assert pack["brand"] == BRAND_INFO["name"]
        assert pack["handle"] == "@ntmsoft"
        assert pack["app_key"] == app
        assert len(pack["youtube"]["title"]) <= 95
        assert "#Shorts" in pack["youtube"]["title"]
        assert repo in pack["youtube"]["description"]
        assert len(pack["tiktok"]["caption"]) > 40
        assert len(pack["instagram"]["caption"]) > 60
        assert pack["youtube"]["pinned_comment"]


def test_build_publish_pack_rejects_unknown_app() -> None:
    with pytest.raises(ValueError):
        build_publish_pack("unknown_app")


def test_find_latest_app_videos(tmp_path: Path) -> None:
    import os
    old_cc = tmp_path / "clipcut_joya_interactiva_vertical_20261222_000001.mp4"
    new_cc = tmp_path / "clipcut_joya_interactiva_vertical_20261222_000002.mp4"
    st = tmp_path / "safetune_pulso_editorial_vertical_20261222_000001.mp4"
    old_cc.write_bytes(b"old")
    new_cc.write_bytes(b"new")
    st.write_bytes(b"st")
    os.utime(old_cc, (1000, 1000))
    os.utime(new_cc, (2000, 2000))
    latest = find_latest_app_videos(tmp_path)
    assert latest["clipcut"] == new_cc
    assert latest["safetune"] == st
    assert "streamlite" not in latest


def test_dry_run_publish_all_platforms(tmp_path: Path) -> None:
    cfg = load_config()
    video = tmp_path / "clipcut_demo.mp4"
    video.write_bytes(b"0" * 128)
    pub = SocialPublisher(cfg)
    res = pub.publish_video("clipcut", video, ["youtube", "tiktok", "instagram"], dry_run=True)
    assert res["dry_run"] is True
    assert res["results"]["youtube"]["status"] == "dry_run"
    assert res["results"]["tiktok"]["status"] == "dry_run"
    assert res["results"]["instagram"]["status"] == "dry_run"


def test_missing_tokens_return_clean_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config()
    video = tmp_path / "clipcut_demo.mp4"
    video.write_bytes(b"0" * 128)
    monkeypatch.delenv("TIKTOK_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("INSTAGRAM_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("INSTAGRAM_USER_ID", raising=False)

    tt = TikTokPublisher(cfg)
    tt.access_token = ""
    with pytest.raises(RuntimeError, match="TIKTOK_ACCESS_TOKEN"):
        tt.upload(video, build_publish_pack("clipcut", video), dry_run=False)

    ig = InstagramPublisher(cfg)
    ig.access_token = ""
    ig.ig_user_id = ""
    with pytest.raises(RuntimeError, match="INSTAGRAM_ACCESS_TOKEN"):
        ig.upload(video, build_publish_pack("clipcut", video), dry_run=False)

    yt = YouTubePublisher(cfg)
    yt.token_file = tmp_path / "missing_token.json"
    with pytest.raises(FileNotFoundError, match="--auth-youtube"):
        yt.upload(video, build_publish_pack("clipcut", video), dry_run=False)


def test_tiktok_upload_mocked(tmp_path: Path) -> None:
    cfg = load_config()
    video = tmp_path / "clipcut_demo.mp4"
    video.write_bytes(b"abcd" * 64)
    tt = TikTokPublisher(cfg)
    tt.access_token = "fake_token"
    tt.publish_mode = "inbox"

    init_resp = MagicMock(status_code=200, content=b"{}")
    init_resp.json.return_value = {"data": {"publish_id": "pub_123", "upload_url": "https://upload.example/put"}}
    put_resp = MagicMock(status_code=201, text="")
    st_resp = MagicMock(status_code=200, content=b"{}")
    st_resp.json.return_value = {"data": {"status": "SEND_TO_USER_INBOX"}}

    with patch("integrations.social_publisher.requests.post", side_effect=[init_resp, st_resp]), patch(
        "integrations.social_publisher.requests.put", return_value=put_resp
    ):
        res = tt.upload(video, build_publish_pack("clipcut", video), dry_run=False)
    assert res["status"] == "sent_to_inbox_draft"
    assert res["publish_id"] == "pub_123"


def test_instagram_upload_mocked(tmp_path: Path) -> None:
    cfg = load_config()
    video = tmp_path / "safetune_demo.mp4"
    video.write_bytes(b"abcd" * 64)
    ig = InstagramPublisher(cfg)
    ig.access_token = "fake_ig_token"
    ig.ig_user_id = "178414000000"

    r_create = MagicMock(status_code=200, content=b"{}")
    r_create.json.return_value = {"id": "cont_999"}
    r_up = MagicMock(status_code=200, text="ok")
    r_status = MagicMock(status_code=200, content=b"{}")
    r_status.json.return_value = {"status_code": "FINISHED"}
    r_pub = MagicMock(status_code=200, content=b"{}")
    r_pub.json.return_value = {"id": "media_777"}

    with patch("integrations.social_publisher.requests.post", side_effect=[r_create, r_up, r_pub]), patch(
        "integrations.social_publisher.requests.get", return_value=r_status
    ):
        res = ig.upload(video, build_publish_pack("safetune", video), dry_run=False)
    assert res["status"] == "uploaded"
    assert res["media_id"] == "media_777"
