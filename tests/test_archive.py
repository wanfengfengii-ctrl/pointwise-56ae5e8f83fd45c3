from tests.fixtures import HttpCase, amend, body, manuscript


class ArchiveTests(HttpCase):
    def test_open_talk_prevents_close(self):
        data = manuscript()
        bank = next(scene for scene in data['scenes'] if scene['id'] == 'bank')
        data['scenes'] = [bank]
        data['scene_order'] = ['bank']
        data['breaks'] = {}
        bank['segments'] = bank['segments'][:2]
        body(data, 'bank')[1]['call']['return_to'] = None
        self.prepare(data)
        a = self.begin_a()
        failure = self.close(409)
        self.assertEqual(failure['error']['detail']['active_invocations'], [a])
        self.assertNotIn('book', failure)
        self.assertEqual(self.get('/book', status=404, book=1)['error']['code'], 'book_not_found')
        self.advance()
        self.assertEqual(self.finish(a)['text'], '回到河岸')
        self.assertEqual(self.advance()['kind'], 'finished')
        closed = self.close()
        self.assertEqual(closed['book'], 1)
        self.assertEqual([entry['text'] for entry in closed['entries']], ['沿河开场', '河桥导赏', '回到河岸'])

    def test_body_unfinished(self):
        self.prepare()
        failed = self.close(409)
        self.assertEqual(failed['error']['code'], 'performance_unfinished')
        self.assertEqual(failed['error']['detail'], {'body_finished': False, 'active_invocations': []})
        self.assertEqual(self.advance()['seq'], 1)

    def perform(self):
        a = self.begin_a()
        self.advance()
        original = self.finish(a, request='return-original')
        self.advance()
        self.finish_after_a()
        return self.close(), original

    def test_read_after_new_edition(self):
        issued = self.prepare()
        volume, original = self.perform()
        self.submit(amend())
        self.sign('V2')
        self.restart()
        self.assertEqual(self.get('/publish', score='river')['version'], 'V2')
        reopened = self.get('/book', book=volume['book'])
        self.assertEqual(reopened, {key: value for key, value in volume.items() if key != 'kind'})
        entry = self.get('/book', book=volume['book'], seq=3)
        expected = {key: value for key, value in original.items() if key != 'kind'}
        expected['origin'] = {**expected['origin'], 'proof': issued['proof']}
        self.assertEqual(entry, expected)
        self.assertEqual(self.get('/receipt', session=self.session, request='return-original'), original)
        self.assertEqual(self.close(request='other-close'), volume)

    def test_broadcast_order(self):
        self.prepare()
        volume, _ = self.perform()
        observed = [(item['seq'], item['origin']['segment'], item['text']) for item in volume['entries']]
        self.assertEqual(observed, [(1, 30, '沿河开场'), (2, 4, '河桥导赏'), (3, 'call-a', '回到河岸'),
                                    (4, 10, '再看河岸'), (5, 4, '河桥导赏'), (6, 'call-b', '回到石桥'),
                                    (7, 4, '桥下收束')])
        for item in volume['entries']:
            self.assertEqual(self.get('/book', book=volume['book'], seq=item['seq']), item)

    def test_origin_after_reopen(self):
        initial = self.prepare()
        volume, original = self.perform()
        revision = manuscript()
        revision['version'] = 'amended'
        body(revision, 'bank')[1]['call']['return_text'] = '河岸的新词'
        revised = self.submit(revision)
        self.sign(revision['version'])
        self.restart()
        old = self.get('/book', book=volume['book'], seq=original['seq'])
        self.assertEqual(old['origin'], {**original['origin'], 'proof': initial['proof']})
        self.assertNotEqual(old['origin']['proof'], revised['proof'])
        self.assertEqual(old['text'], '回到河岸')

    def test_unknown_key(self):
        self.prepare()
        self.assertEqual(self.get('/book', status=404, book=99)['error']['code'], 'book_not_found')
        volume, _ = self.perform()
        self.assertEqual(self.get('/book', status=404, book=volume['book'], seq=99)['error']['code'],
                         'entry_not_found')
