def test_immobilienuebersicht_unter_immobilien_erreichbar(client):
    from tests.test_app import post
    post(client, '/immobilien/neu', {'bezeichnung': 'Testhaus Ahornweg', 'strasse': 'Ahornweg 7',
                                     'plz': '12345', 'ort': 'Musterstadt'})
    r = client.get('/immobilien')
    assert r.status_code == 200
    assert 'Testhaus Ahornweg' in r.get_data(as_text=True)
