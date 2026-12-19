from datetime import UTC, datetime, timedelta

from a11y_engine import cli
from a11y_engine.jobs import JobStore
from a11y_engine.storage import LocalStorage


def test_purge(settings, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    src = tmp_path / "f.pdf"
    src.write_bytes(b"%PDF-1.7")
    storage.put_file("outputs/oldoutput1.pdf", src)
    old = store.create("uploads/olduploads1.pdf")
    store.update(old.id, status="approved", output_key="outputs/oldoutput1.pdf")
    with store.engine.begin() as conn:
        from a11y_engine.jobs import jobs_table

        conn.execute(jobs_table.update().values(updated_at=datetime.now(UTC) - timedelta(days=8)))
    new = store.create("uploads/newupload1.pdf")
    store.update(new.id, status="approved")
    assert cli.main(["purge"]) == 0
    assert store.get(old.id).status == "expired"
    assert store.get(new.id).status == "approved"
    assert not storage.exists("outputs/oldoutput1.pdf")


def test_run_command(untagged_pdf, settings, monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    out = tmp_path / "fixed.pdf"
    assert cli.main(["run", str(untagged_pdf), "--out", str(out)]) == 0
    assert out.read_bytes().startswith(b"%PDF")
    assert '"stage": "validate"' in capsys.readouterr().out
