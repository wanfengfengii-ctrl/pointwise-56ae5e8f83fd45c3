from concurrent.futures import ThreadPoolExecutor

from tests.fixtures import HttpCase, body, http, manuscript


class IntegrationTests(HttpCase):
    def test_unissued_open_and_bad_request(self):
        opening = {'score': 'river', 'version': 'V1', 'session': self.session}
        self.assertEqual(self.call('/open', opening, 404)['error']['code'], 'edition_not_found')
        self.assertEqual(self.call('/next', {'session': self.session}, 422)['error']['code'], 'invalid_fields')
        self.assertEqual(self.call('/book?book=1&book=2', status=400)['error']['code'], 'duplicate_query_parameter')
        self.prepare()
        self.assertEqual(self.call('/open', opening, 409)['error']['code'], 'session_exists')
        self.assertEqual(self.advance()['seq'], 1)

    def test_parallel_same_request(self):
        self.prepare()
        payload = {'session': self.session, 'request': 'parallel', 'role': 'lead'}
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(lambda _: http(self.port, '/next', payload), range(4)))
        for status, reply in results:
            self.assertEqual(status, 200)
            self.assertEqual(reply, results[0][1])
            self.assertEqual((reply['seq'], reply['text']), (1, '沿河开场'))
        self.enter()
        self.assertEqual(self.advance()['seq'], 2)

    def test_reinitialization_preserves_revisions(self):
        initial = self.prepare()
        revised = manuscript()
        revised['version'] = 'V2'
        body(revised, 'bank')[0]['text'] = '领读员的新开头'
        expected = self.submit(revised)
        current = self.sign('V2')
        self.restart()
        self.assertEqual(self.submit(manuscript())['proof'], initial['proof'])
        self.assertEqual(self.submit(revised), expected)
        modified = manuscript()
        body(modified, 'bank')[0]['text'] = '不能覆盖的同版内容'
        self.assertEqual(self.submit(modified, 409)['error']['code'], 'draft_conflict')
        self.assertEqual(self.sign('V1'), initial)
        self.assertEqual(self.get('/publish', score='river')['issuance'], current['issuance'])
        self.assertEqual(self.advance()['text'], '领读员的新开头')
