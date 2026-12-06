from fastapi.testclient import TestClient


def test_local_workpad_is_explicit_and_does_not_start_collection_or_native_execution(tmp_path):
    from getinfo.core import build_app
    assets = tmp_path / 'assets'
    assets.mkdir()
    (assets / 'index.html').write_text('<title>Local workpad</title>')
    app = build_app(tmp_path / 'state', assets, local_workpad=True)
    assert app.state.runner.investigator is None
    with TestClient(app, base_url='http://127.0.0.1') as client:
        redirect = client.get('/?event=test', follow_redirects=False)
        assert redirect.headers['location'] == '/?event=test&mode=local'
        assert client.get('/api/v1/workbench/workpad/capabilities').json()['modelCalls'] is False
        assert client.get('/api/v1/workbench/timeline').status_code == 200
        session = client.get('/api/v1/workbench/session').json()['token']
        headers = {'origin': 'http://127.0.0.1', 'x-workbench-token': session}
        blocked = client.post('/api/v1/workbench/imports', json={'url': 'https://example.org'}, headers=headers)
        assert blocked.status_code == 403
        assert client.post('/api/v1/workbench/refresh', headers=headers).status_code == 403
        assert client.post('/api/v1/workbench/investigations', json={'question': 'Do not run'}, headers=headers).status_code == 403
        assert app.state.workbench.jobs() == []


def test_local_mode_cannot_be_combined_with_network_bootstrap(tmp_path):
    import pytest
    from getinfo.core import build_app
    assets = tmp_path / 'assets'
    assets.mkdir()
    (assets / 'index.html').write_text('UI')
    with pytest.raises(ValueError, match='collection'):
        build_app(tmp_path / 'state', assets, local_workpad=True, collection=True)
