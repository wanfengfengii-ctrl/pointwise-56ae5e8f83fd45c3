from tests.fixtures import HttpCase, body, manuscript


class ProofTests(HttpCase):
    def test_shared_talk(self):
        checked = self.submit(manuscript())
        self.assertTrue(checked['passed'])
        returns = [(row['call'], row['talk'], row['resume'], row['text'])
                   for row in checked['steps'] if row['kind'] == 'return']
        self.assertEqual(returns, [('A', 'H', 'RA', '回到河岸'), ('B', 'H', 'RB', '回到石桥')])
        issued = self.sign('V1')
        self.assertEqual(issued['proof'], checked['proof'])
        historical = self.get('/publish', score='river', version='V1')
        self.assertEqual(historical['calibration'], checked)
        self.assertEqual(historical['manuscript'], manuscript())

    def test_explicit_routes(self):
        checked = self.submit(manuscript())
        points = [step['point'] for step in checked['steps'] if step['kind'] == 'body']
        self.assertEqual(points, ['intro', 'RA', 'RB'])
        self.assertIn('skipped', checked['body_points'])
        self.assertNotIn('skipped', points)
        self.sign('V1')
        self.call('/open', {'score': 'river', 'version': 'V1', 'session': self.session})
        invocation = self.begin_a()
        self.advance()
        self.finish(invocation)
        self.assertEqual(self.advance()['origin']['point'], 'RA')

    def test_cast_order(self):
        original = manuscript()
        checked = self.submit(original)
        self.assertEqual(checked['plan'], {'scene_order': ['bank', 'bridge'],
                                           'cast': {'lead': '江晴', 'relay': '周桥'},
                                           'breaks': {'bridge': 'handoff'}})
        self.assertEqual(checked['steps'][0]['point'], 'intro')
        original['version'] = 'missing-reader'
        del original['cast']['relay']
        failed = self.submit(original, 422)
        self.assertEqual(failed['error'], {'code': 'missing_role', 'position': {'owner': None, 'point': 'B'},
                                           'detail': 'relay'})

    def test_missing_continuation(self):
        self.submit(manuscript())
        issued = self.sign('V1')
        broken = manuscript()
        broken['version'] = 'bad'
        body(broken, 'bank')[1]['call']['return_to'] = 'no-such-point'
        result = self.submit(broken, 422)
        self.assertFalse(result['passed'])
        self.assertEqual(result['error'], {'code': 'missing_continuation',
                                           'position': {'owner': None, 'point': 'A'},
                                           'detail': {'owner': None, 'point': 'no-such-point'}})
        self.assertEqual(self.get('/proof', score='river', version='bad'), result)
        self.assertEqual(self.sign('bad', 409)['error']['code'], 'proof_required')
        self.assertEqual(self.get('/publish', score='river')['issuance'], issued['issuance'])

    def test_deep_reference(self):
        self.submit(manuscript(nested=True))
        issued = self.sign('V1')
        bad = manuscript(nested=True)
        bad['version'] = 'deep-invalid'
        bad['talks']['H'][1]['call']['return_to'] = 'missing-tail'
        checked = self.submit(bad, 422)
        self.assertEqual(checked['error']['position'], {'owner': 'H', 'point': 'N'})
        self.assertEqual(checked['error']['detail'], {'owner': 'H', 'point': 'missing-tail'})
        self.assertEqual(self.sign(bad['version'], 409)['error']['code'], 'proof_required')
        self.assertEqual(self.get('/publish', score='river')['issuance'], issued['issuance'])

    def test_cycle(self):
        bad = manuscript(nested=True)
        bad['talks']['H'][1]['call']['talk'] = 'H'
        checked = self.submit(bad, 422)
        self.assertEqual(checked['error'], {'code': 'cycle', 'position': {'owner': 'H', 'point': 'N'},
                                            'detail': {'owner': 'H', 'point': 'h'}})
