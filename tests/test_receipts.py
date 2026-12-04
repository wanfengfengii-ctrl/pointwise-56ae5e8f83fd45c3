from tests.fixtures import HttpCase, finish_data


class ReceiptTests(HttpCase):
    def test_return_after_restart(self):
        issued = self.prepare()
        a = self.begin_a()
        self.advance()
        request = finish_data(a)
        committed = self.discard_reply('/invoke', request)
        self.assertEqual((committed['text'], committed['seq'], committed['invocation']), ('回到河岸', 3, a))
        self.assertEqual(committed['origin']['issuance'], issued['issuance'])
        self.restart()
        queried = self.get('/receipt', session=self.session, request='a-out')
        self.assertEqual(queried, committed)
        self.assertEqual(self.call('/invoke', request), committed)
        changed = {**request, 'role': 'relay'}
        self.assertEqual(self.call('/invoke', changed, 409)['error']['code'], 'request_conflict')
        self.assertEqual(self.advance()['seq'], 4)
        self.finish_after_a()
        entries = self.close()['entries']
        self.assertEqual([entry['seq'] for entry in entries], list(range(1, 8)))
        self.assertEqual([entry['seq'] for entry in entries if entry['text'] == '回到河岸'], [3])

    def test_request_conflict(self):
        self.prepare()
        first = self.advance(request='used')
        self.restart()
        self.assertEqual(self.advance(request='used'), first)
        self.assertEqual(self.advance('relay', request='used', status=409)['error']['code'], 'request_conflict')
        self.assertEqual(self.enter(request='used', status=409)['error']['code'], 'request_conflict')
        self.assertEqual(self.close(409, request='used')['error']['code'], 'request_conflict')
        a = self.enter()['invocation']
        self.assertEqual(self.advance()['invocation'], a)
        self.assertEqual(self.finish(a)['seq'], 3)

    def test_no_first_receipt(self):
        self.prepare()
        self.advance()
        preview = self.advance(request='preview')
        self.assertEqual(preview['kind'], 'call')
        a = self.enter(request='entry')['invocation']
        for request in ['preview', 'entry', 'unknown']:
            missing = self.get('/receipt', status=404, session=self.session, request=request)
            self.assertEqual(missing['error']['code'], 'receipt_not_spoken')
        self.assertEqual(self.enter(request='entry')['invocation'], a)
        self.assertEqual(self.advance()['seq'], 2)
        self.assertEqual(self.finish(a)['seq'], 3)
