def test_salud_indica_la_version(app, monkeypatch):
    monkeypatch.setenv("VERSION_CRM", "abc1234")
    assert app.test_client().get("/salud").json == {"estado": "correcto", "version": "abc1234"}
