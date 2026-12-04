from tests.fixtures import HttpCase, amend, manuscript


class EditionTests(HttpCase):
    def test_remove_active_continuation(self):
        old = self.prepare()
        invocation = self.begin_a()
        self.advance()
        checked = self.submit(amend(remove_ra=True))
        self.assertTrue(checked['passed'])
        self.assertNotIn('RA', checked['body_points'])
        failed = self.sign('V2', 409)
        self.assertEqual(failed['error'], {'code': 'continuation_conflict',
                                          'position': {'owner': None, 'point': 'RA'},
                                          'detail': {'session': self.session}})
        self.assertEqual(self.get('/publish', score='river')['issuance'], old['issuance'])
        self.assertEqual(self.get('/publish', status=404, score='river', version='V2')['error']['code'],
                         'edition_not_found')
        self.assertEqual(self.finish(invocation)['text'], '回到河岸')
        self.assertEqual(self.advance()['text'], '再看河岸')

    def test_cross_edition_return(self):
        old = self.prepare()
        a = self.begin_a()
        self.advance()
        checked = self.submit(amend())
        self.assertTrue(checked['passed'])
        self.assertIn('RA', checked['body_points'])
        self.assertEqual([step['call'] for step in checked['steps'] if step['kind'] == 'return'], ['B'])
        new = self.sign('V2')
        self.restart()
        first_return = self.finish(a, request='finish-a')
        self.assertEqual((first_return['text'], first_return['origin']['version'],
                          first_return['origin']['issuance'], first_return['invocation'],
                          first_return['origin']['point'], first_return['seq']),
                         ('回到河岸', 'V1', old['issuance'], a, 'A', 3), 'RETURN_CUE_MISMATCH')
        resumed = self.advance()
        self.assertEqual((resumed['text'], resumed['origin']['version'], resumed['origin']['point'],
                          resumed['invocation'], resumed['seq']), ('请看旧照片', 'V2', 'RA', None, 4))
        later = self.finish_after_a()
        self.assertEqual((later['text'], later['origin']['issuance'], later['origin']['point'], later['seq']),
                         ('回到桥下', new['issuance'], 'B', 6))
        self.assertNotEqual(later['invocation'], a)
        self.assertEqual(self.get('/receipt', session=self.session, request='finish-a'), first_return)
        self.assertEqual(self.finish(a, request='finish-a'), first_return)
        sealed = self.close()
        self.assertEqual([entry['text'] for entry in sealed['entries']],
                         ['沿河开场', '河桥导赏', '回到河岸', '请看旧照片', '河桥导赏', '回到桥下', '桥下收束'])

    def test_nested_amendment(self):
        self.prepare(manuscript(nested=True))
        outer = self.begin_a()
        self.advance()
        inner = self.enter('N')['invocation']
        self.advance()
        for candidate, point in [(amend('no-body', nested=True, remove_ra=True), {'owner': None, 'point': 'RA'}),
                                 (amend('no-parent', nested=True, remove_parent_point=True),
                                  {'owner': 'H', 'point': 'h-tail'})]:
            self.assertTrue(self.submit(candidate)['passed'])
            self.assertEqual(self.sign(candidate['version'], 409)['error']['position'], point)
            self.assertEqual(self.get('/publish', score='river')['version'], 'V1')
        new = amend(nested=True)
        new['talks']['H'][2]['text'] = '新版导赏续读'
        new['talks']['H'][1]['call']['return_text'] = '新版内层返场'
        self.assertTrue(self.submit(new)['passed'])
        self.sign('V2')
        one = self.finish(inner)
        self.assertEqual((one['text'], one['origin']['version'], one['invocation']), ('回到导赏', 'V1', inner))
        self.assertEqual(self.finish(outer, status=409)['error']['code'], 'talk_unfinished')
        tail = self.advance()
        self.assertEqual((tail['text'], tail['origin']['version'], tail['invocation']),
                         ('新版导赏续读', 'V2', outer))
        two = self.finish(outer)
        self.assertEqual((two['text'], two['origin']['version'], two['invocation']), ('回到河岸', 'V1', outer))
        self.assertEqual(self.advance()['text'], '请看旧照片')

    def test_nested_call_entered_after_reissue(self):
        self.prepare(manuscript(nested=True))
        outer = self.begin_a()
        self.advance()
        new = amend(nested=True)
        new['talks']['H'][1]['call']['return_text'] = '新版内层返场'
        self.submit(new)
        self.sign('V2')
        inner = self.enter('N')['invocation']
        self.advance()
        returned = self.finish(inner)
        self.assertEqual((returned['text'], returned['origin']['version']), ('新版内层返场', 'V2'))
        self.advance()
        self.assertEqual(self.finish(outer)['origin']['version'], 'V1')

    def test_scoped_issuance_retains_live_override(self):
        self.submit(manuscript())
        general = self.sign('V1')
        override = self.sign('V1', session=self.session)
        self.assertNotEqual(general['issuance'], override['issuance'])
        self.call('/open', {'score': 'river', 'version': 'V1', 'session': self.session})
        a = self.begin_a()
        self.advance()
        self.submit(amend(remove_ra=True))
        self.sign('V2')
        failed = self.sign('V2', 409, session=self.session)
        self.assertEqual(failed['error']['position']['point'], 'RA')
        self.assertEqual(self.get('/publish', score='river')['version'], 'V2')
        active = self.get('/publish', score='river', session=self.session)
        self.assertEqual(active['issuance'], override['issuance'])
        self.assertEqual(self.finish(a)['origin']['issuance'], override['issuance'])
        self.assertEqual(self.advance()['text'], '再看河岸')
