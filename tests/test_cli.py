from pathlib import Path

from jobwatch.cli import main

from conftest import greenhouse_source, make_config


def test_run_then_second_run_output(tmp_path, fixture_server, capsys):
    cfg = make_config(tmp_path, fixture_server, sources=[greenhouse_source(fixture_server)])

    code = main(["--config", str(cfg), "run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Northwind Labs (sample): 6 found, 3 matched, 3 new" in out
    assert "New 3 job(s):" in out
    assert "Digest saved:" in out

    code = main(["--config", str(cfg), "run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "No new matching jobs." in out


def test_run_dry_run_does_not_save(tmp_path, fixture_server, capsys):
    cfg = make_config(tmp_path, fixture_server, sources=[greenhouse_source(fixture_server)])
    code = main(["--config", str(cfg), "run", "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Would add 3 job(s):" in out
    assert "dry run: nothing saved" in out
    assert not (tmp_path / "data" / "jobs.db").exists()


def test_run_unknown_source_is_config_error(tmp_path, fixture_server, capsys):
    cfg = make_config(tmp_path, fixture_server)
    code = main(["--config", str(cfg), "run", "--source", "No Such Company"])
    err = capsys.readouterr().err
    assert code == 2
    assert "unknown source" in err


def test_missing_config_exit_code_2(tmp_path, capsys):
    code = main(["--config", str(tmp_path / "nope.toml"), "run"])
    assert code == 2
    assert "Config error" in capsys.readouterr().err


def test_some_sources_fail_exit_code_1(tmp_path, fixture_server, capsys):
    sources = [
        {"name": "Broken Board", "kind": "json", "url": f"{fixture_server}/missing.json", "url_path": "url"},
        greenhouse_source(fixture_server),
    ]
    cfg = make_config(tmp_path, fixture_server, sources=sources)
    code = main(["--config", str(cfg), "run"])
    out = capsys.readouterr().out
    assert code == 1
    assert "[error] Broken Board" in out
    assert "New 3 job(s):" in out


def test_all_sources_fail_exit_code_3(tmp_path, fixture_server, capsys):
    sources = [
        {"name": "Broken A", "kind": "json", "url": f"{fixture_server}/missing-a.json", "url_path": "url"},
        {"name": "Broken B", "kind": "json", "url": f"{fixture_server}/missing-b.json", "url_path": "url"},
    ]
    cfg = make_config(tmp_path, fixture_server, sources=sources)
    code = main(["--config", str(cfg), "run"])
    captured = capsys.readouterr()
    assert code == 3
    assert "All selected sources failed." in captured.err


def test_list_and_history(tmp_path, fixture_server, capsys):
    cfg = make_config(tmp_path, fixture_server, sources=[greenhouse_source(fixture_server)])
    assert main(["--config", str(cfg), "list"]) == 0
    assert "No saved jobs yet" in capsys.readouterr().out

    assert main(["--config", str(cfg), "run"]) == 0
    capsys.readouterr()

    assert main(["--config", str(cfg), "list", "--keyword", "junior"]) == 0
    out = capsys.readouterr().out
    assert "Junior IT Support Technician" in out
    assert "1 job(s)." in out

    assert main(["--config", str(cfg), "list", "--company", "Acme"]) == 0
    assert "No matching jobs in the database." in capsys.readouterr().out

    assert main(["--config", str(cfg), "history"]) == 0
    out = capsys.readouterr().out
    assert "Northwind Labs (sample): 6 found, 3 matched, 3 new" in out


def test_bad_toml_exit_code_2(tmp_path, capsys):
    path = tmp_path / "bad.toml"
    path.write_text("this is not toml = = =", encoding="utf-8")
    code = main(["--config", str(path), "run"])
    assert code == 2
    assert "Config error" in capsys.readouterr().err


def test_config_validation_errors(tmp_path, capsys):
    cases = {
        "no_sources": '[settings]\ndb_path="x.db"\n',
        "bad_kind": '[[sources]]\nname="A"\nkind="xml"\nurl="https://e.test"\n',
        "html_no_selectors": '[[sources]]\nname="A"\nkind="html"\nurl="https://e.test"\n',
        "bad_url": '[[sources]]\nname="A"\nkind="json"\nurl="ftp://e.test"\n',
    }
    for name, text in cases.items():
        path = tmp_path / f"{name}.toml"
        path.write_text(text, encoding="utf-8")
        code = main(["--config", str(path), "run"])
        err = capsys.readouterr().err
        assert code == 2, name
        assert "Config error" in err, name
