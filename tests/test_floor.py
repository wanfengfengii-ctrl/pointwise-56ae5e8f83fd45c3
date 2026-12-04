from tests.fixtures import HttpCase, direct, manuscript


class FloorTests(HttpCase):
    def test_reader_handoff(self):
        self.prepare(direct())
        bank = [self.advance(), self.advance(), self.advance()]
        self.assertEqual([entry['text'] for entry in bank], ['沿河开场', '未选读', '再看河岸'])
        self.assertEqual(self.advance(status=409)['error']['code'], 'wrong_role')
        paused = self.advance('relay', request='pause')
        self.assertEqual((paused['kind'], paused['break'], paused['point']), ('pause', 'handoff', 'RB'))
        self.assertEqual(self.advance('relay', request='pause'), paused)
        following = self.advance('relay')
        self.assertEqual((following['text'], following['seq'], following['reader']), ('桥下收束', 4, '周桥'))

    def test_pause_resume(self):
        self.prepare(direct())
        for _ in range(3):
            self.advance()
        paused = self.advance('relay')
        self.assertEqual(paused['point'], 'RB')
        self.restart()
        self.assertEqual(self.advance(request='continue', status=409)['error']['code'], 'wrong_role')
        following = self.advance('relay', request='continue')
        self.assertEqual((following['origin']['point'], following['seq']), ('RB', 4))

    def test_direct_read(self):
        self.prepare(direct())
        entries = [self.advance() for _ in range(3)]
        self.assertEqual(self.advance('relay')['kind'], 'pause')
        entries.append(self.advance('relay'))
        self.assertEqual(self.advance('relay')['kind'], 'finished')
        self.assertEqual([item['invocation'] for item in entries], [None] * 4)
        self.assertEqual([item['seq'] for item in entries], [1, 2, 3, 4])
        self.assertEqual([item['text'] for item in self.close()['entries']],
                         ['沿河开场', '未选读', '再看河岸', '桥下收束'])

    def test_nested_return(self):
        self.prepare(manuscript(nested=True))
        outer = self.begin_a()
        self.assertEqual(self.advance()['invocation'], outer)
        inner = self.enter('N')['invocation']
        self.assertEqual(self.advance()['invocation'], inner)
        one = self.finish(inner)
        self.assertEqual((one['text'], one['invocation'], one['origin']['owner'], one['seq']),
                         ('回到导赏', inner, 'H', 4))
        self.assertEqual((self.advance()['text']), '外层续读')
        two = self.finish(outer)
        self.assertEqual((two['text'], two['invocation'], two['origin']['point'], two['seq']),
                         ('回到河岸', outer, 'A', 6))
        self.assertEqual(self.advance()['text'], '再看河岸')

    def test_call_order(self):
        self.prepare(manuscript(nested=True))
        self.advance()
        self.assertEqual(self.enter('B', status=409)['error']['code'], 'wrong_call')
        self.assertEqual(self.advance()['call'], 'A')
        outer = self.enter()['invocation']
        self.assertEqual(self.finish(outer, status=409)['error']['code'], 'talk_unfinished')
        self.advance()
        inner = self.enter('N')['invocation']
        self.advance()
        self.assertEqual(self.finish(outer, status=409)['error']['code'], 'wrong_invocation')
        self.assertEqual(self.advance()['invocation'], inner)
        self.assertEqual(self.finish(inner)['seq'], 4)
        self.assertEqual(self.finish(outer, status=409)['error']['code'], 'talk_unfinished')
        self.assertEqual(self.advance()['invocation'], outer)
        self.assertEqual(self.finish(outer)['seq'], 6)
