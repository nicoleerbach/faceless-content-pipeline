import subprocess

from faceless_pipeline.infrastructure import private_media
from faceless_pipeline.infrastructure.private_media import (
    LocalStore,
    PrivateMediaConfig,
    R2Store,
    build_store,
    load_config,
    pull_all,
    push_all,
)


def test_repo_config_uses_r2_and_never_pulls_runs(repo_root):
    config = load_config(repo_root)
    assert config.backend == "r2"
    by_local = {folder.local: folder for folder in config.folders}
    assert by_local["library/music/packs"].pull and not by_local["library/music/packs"].push
    assert by_local["library/broll"].pull and by_local["library/broll"].push
    assert not by_local["runs"].pull and by_local["runs"].push


def test_r2_is_skipped_until_its_secrets_are_set(repo_root, monkeypatch):
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.delenv(name, raising=False)
    assert build_store(load_config(repo_root)) is None
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.setenv(name, "x")
    assert isinstance(build_store(load_config(repo_root)), R2Store)


def test_local_store_round_trip_with_excludes(tmp_path):
    repo = tmp_path / "repo"
    (repo / "runs" / "r1" / "ffmpeg_work").mkdir(parents=True)
    (repo / "runs" / "r1" / "video.mp4").write_bytes(b"v")
    (repo / "runs" / "r1" / "ffmpeg_work" / "pack_music.wav").write_bytes(b"w")
    store = LocalStore(tmp_path / "private")
    (tmp_path / "private" / "music" / "packs").mkdir(parents=True)
    (tmp_path / "private" / "music" / "packs" / "t.mp3").write_bytes(b"m")
    config = PrivateMediaConfig(
        backend="local",
        folders=(
            private_media.FolderMapping("library/music/packs", "music/packs", pull=True, push=False),
            private_media.FolderMapping("runs", "runs", pull=False, push=True, exclude=("*.wav",)),
        ),
        settings={},
    )
    assert pull_all(repo, store, config) == ["library/music/packs"]
    assert (repo / "library" / "music" / "packs" / "t.mp3").read_bytes() == b"m"
    assert push_all(repo, store, config) == ["runs"]
    assert (tmp_path / "private" / "runs" / "r1" / "video.mp4").exists()
    assert not (tmp_path / "private" / "runs" / "r1" / "ffmpeg_work" / "pack_music.wav").exists()
    assert "local folder is writable" in store.check()


def test_r2_syncs_through_the_s3_api_at_the_account_endpoint(monkeypatch, tmp_path):
    calls = []

    def fake_run(args, env, **_kwargs):
        calls.append((args, env))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(private_media.subprocess, "run", fake_run)
    store = R2Store(account_id="acct", access_key_id="kid", secret_access_key="sec", bucket="media")
    (tmp_path / "broll").mkdir()
    store.push(tmp_path / "broll", "broll", ("*.wav",))
    args, env = calls[0]
    assert args[:3] == ["aws", "s3", "sync"]
    assert "s3://media/broll" in args
    assert args[args.index("--endpoint-url") + 1] == "https://acct.r2.cloudflarestorage.com"
    assert "*.wav" in args and "*.gitkeep" in args
    assert env["AWS_ACCESS_KEY_ID"] == "kid" and env["AWS_DEFAULT_REGION"] == "auto"
    assert "sec" not in " ".join(args)  # the secret goes in the environment, never the command line
